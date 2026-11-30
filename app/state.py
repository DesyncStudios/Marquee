"""Shared application state.

A single :class:`AppState` instance is created at startup and handed to the web
API, the Discord bot and the scheduler so they all read the same settings,
database and Jellyfin client.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from .config import Config
from .db import Database
from .models import Settings

if TYPE_CHECKING:  # avoid import cycles at runtime
    from .jellyfin.client import JellyfinClient
    from .bot.client import MarqueeBot
    from .bot.scheduler import PanelScheduler
    from .stats.recorder import HistoryRecorder
    from .stats.library_sync import LibrarySync


_log = logging.getLogger("marquee")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AppState:
    def __init__(self, config: Config, db: Database) -> None:
        self.config = config
        self.db = db
        self.settings = Settings()
        self.jellyfin: Optional["JellyfinClient"] = None
        self.seerr = None
        self.bot: Optional["MarqueeBot"] = None
        self.scheduler: Optional["PanelScheduler"] = None
        self.recorder: Optional["HistoryRecorder"] = None
        self.library_sync: Optional["LibrarySync"] = None
        self.webhooks = None  # WebhookManager
        self.backup = None    # BackupTask
        self.live = None      # LiveSessions (Jellyfin websocket)
        self.health = None    # HealthMonitor (drives + RAID)
        self._tasks: set[asyncio.Task] = set()
        self.auth_hash: Optional[str] = None    # set => login required
        self.auth_secret: Optional[str] = None  # HMAC key for session cookies
        self.auth_weak = False                  # the current password is shorter than the minimum
        from .web.auth import LoginLimiter
        self.login_limiter = LoginLimiter()
        # Discord token and server saved in Settings (meta "discord"). Never sent
        # out by the API and never logged; see discord_token for which source wins.
        self.discord_meta: dict = {}
        self._token_plain: str | None = None   # the DPAPI-saved token, read once
        self.setup_meta: dict = {}              # first-run setup progress (meta "setup")
        self.identity: dict = {}                # instance id + server name (meta "identity"), no secrets
        self.alerts = None                      # AlertFeed for the desktop app's tray
        self.handoff_codes: dict = {}           # one-time window sign-in codes (POST /api/auth/handoff)
        self.setup_claim: dict = {}             # which device is running setup (token, idle deadline)
        from .bot.runner import BotRunner
        self.bot_runner = BotRunner(self)

    def spawn(self, coro, name: str = "marquee-task") -> asyncio.Task:
        """Fire-and-forget with a kept reference and logged failures.

        A bare ``asyncio.create_task`` can be garbage-collected mid-run, and its
        exception is never seen.
        """
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)

        def _done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                _log.error("Background task %s failed", t.get_name(), exc_info=t.exception())

        task.add_done_callback(_done)
        return task

    async def load_auth(self) -> None:
        """Load the optional password gate + session secret from meta."""
        from .web import auth as _auth

        raw = await self.db.get_meta("auth") or {}
        self.auth_hash = raw.get("hash") or None
        self.auth_secret = raw.get("secret")
        self.auth_weak = bool(raw.get("weak"))
        if not self.auth_secret:
            self.auth_secret = _auth.new_secret()
            await self._save_auth()

    async def _save_auth(self) -> None:
        await self.db.set_meta("auth", {"hash": self.auth_hash or "", "secret": self.auth_secret,
                                        "weak": bool(self.auth_weak)})

    async def mark_password_weak(self, weak: bool) -> None:
        if weak != self.auth_weak:
            self.auth_weak = weak
            await self._save_auth()

    async def set_password(self, password: str | None) -> None:
        """Set (enable), change, or clear (disable) the dashboard password."""
        from .web import auth as _auth

        self.auth_hash = _auth.hash_password(password) if password else None
        # A new secret signs everyone out: a password change also ends any
        # session someone else may have (a stolen cookie stops working).
        self.auth_secret = _auth.new_secret()
        self.auth_weak = False
        await self._save_auth()

    # ------------------------------------------------------------- Discord
    # Which value wins, for the bot token and the Discord server ID:
    #   1. A container (environment) variable, DISCORD_TOKEN / GUILD_ID, when it is set
    #      and not empty. Those were the only way to set them before, so existing
    #      deploys keep working unchanged, and Settings shows them as set by the
    #      container (read-only there).
    #   2. Otherwise the value saved in Settings, which can be changed live.
    # The desktop app (MARQUEE_DESKTOP=1) used to pass its own copy as those variables;
    # while it does, they are managed there. Since 1.0.0 it passes none and hands its
    # copy over once (POST /api/discord/own/token), so Marquee keeps it, as in Docker,
    # except that on this PC the saved token is encrypted with Windows DPAPI (current
    # user) and never kept in plain text in marquee.db ("token_dpapi").
    # Admins (authorized_user_ids) already lived in the settings row: the
    # AUTHORIZED_USER_IDS variable only fills them in on the very first start.
    @property
    def desktop(self) -> bool:
        return os.environ.get("MARQUEE_DESKTOP") == "1"

    @property
    def _env_token(self) -> str:
        return (getattr(self.config, "discord_token", "") or "") if self.config is not None else ""

    @property
    def _env_guild(self):
        return getattr(self.config, "guild_id", None) if self.config is not None else None

    @property
    def discord_token(self) -> str:
        if self._env_token:
            return self._env_token
        return self._saved_token()

    def _dpapi(self) -> bool:
        """Keep the saved token DPAPI-encrypted: the desktop app, on Windows."""
        from . import dpapi

        return self.desktop and dpapi.available()

    def _saved_token(self) -> str:
        if "token_dpapi" in self.discord_meta:
            if self._token_plain is None:
                from . import dpapi

                try:
                    self._token_plain = dpapi.unprotect(str(self.discord_meta["token_dpapi"]))
                except dpapi.DpapiError:
                    _log.warning("The saved Discord bot token can't be read on this PC (it was saved by "
                                "another Windows user or PC). Paste it again on the Discord page.")
                    self._token_plain = ""
            return self._token_plain
        return str(self.discord_meta.get("token") or "")

    @property
    def discord_token_source(self) -> str:
        """'env', 'desktop', 'settings' or '' (no token)."""
        if self._env_token:
            return "desktop" if self.desktop else "env"
        return "settings" if self._saved_token() else ""

    @property
    def discord_guild_id(self) -> int | None:
        if self._env_guild:
            return self._env_guild
        g = str(self.discord_meta.get("guild_id") or "")
        return int(g) if g.isdigit() else None

    @property
    def discord_guild_source(self) -> str:
        if self._env_guild:
            return "desktop" if self.desktop else "env"
        return "settings" if self.discord_meta.get("guild_id") else ""

    def discord_editable(self, field: str) -> bool:
        """Can Settings change this? Not while a variable (or the desktop app's copy) sets it."""
        if field == "token":
            return not self._env_token
        if field == "guild_id":
            return not self._env_guild
        return True

    async def load_discord(self) -> None:
        self.discord_meta = dict(await self.db.get_meta("discord") or {})
        self._token_plain = None
        if self._dpapi() and self.discord_meta.get("token"):
            # A plain token on this PC (saved before DPAPI): encrypt it now, once.
            await self.save_discord(token=str(self.discord_meta["token"]))

    async def save_discord(self, **changes) -> None:
        """Merge changes into the saved Discord settings. ``None`` removes a key.
        On this PC (the desktop app) the token is stored DPAPI-encrypted, never in plain text;
        :class:`app.dpapi.DpapiError` means Windows couldn't protect it, and nothing is saved."""
        meta = dict(self.discord_meta)
        plain = self._token_plain
        for k, v in changes.items():
            if k == "token":
                meta.pop("token", None)
                meta.pop("token_dpapi", None)
                plain = None
                if v:
                    if self._dpapi():
                        from . import dpapi

                        meta["token_dpapi"] = dpapi.protect(str(v))
                        plain = str(v)
                    else:
                        meta["token"] = v
            elif v is None or v == "":
                meta.pop(k, None)
            else:
                meta[k] = v
        await self.db.set_meta("discord", meta)
        self.discord_meta = meta
        self._token_plain = plain

    # --------------------------------------------------------------- setup
    async def load_setup(self) -> None:
        """First-run setup state. An install that was already configured before
        setup existed (a Jellyfin key or a password) counts as set up."""
        raw = await self.db.get_meta("setup")
        if raw is None:
            existing = bool(self.settings.jellyfin_api_key) or bool(self.auth_hash)
            raw = {"done": existing, "steps": {}}
            if existing:
                raw.update(at=_now(), how="existing")
            await self.db.set_meta("setup", raw)
        self.setup_meta = dict(raw)
        self.setup_meta.setdefault("steps", {})

    @property
    def setup_done(self) -> bool:
        # The desktop app runs its own first start before it starts Marquee.
        return self.desktop or bool(self.setup_meta.get("done"))

    async def mark_setup_step(self, step: str, value: str = "done") -> None:
        meta = dict(self.setup_meta)
        steps = dict(meta.get("steps") or {})
        steps[step] = {"state": value, "at": _now()}
        meta["steps"] = steps
        await self.db.set_meta("setup", meta)
        self.setup_meta = meta

    async def finish_setup(self) -> None:
        meta = dict(self.setup_meta)
        meta.update(done=True, at=_now(), how="setup")
        await self.db.set_meta("setup", meta)
        self.setup_meta = meta

    # ------------------------------------------------------------ identity
    async def load_identity(self) -> None:
        raw = dict(await self.db.get_meta("identity") or {})
        if not raw.get("id"):
            raw["id"] = secrets.token_hex(8)
            await self.db.set_meta("identity", raw)
        self.identity = raw

    async def set_server_name(self, name: str) -> None:
        name = (name or "").strip()[:80]
        if name and name != self.identity.get("server_name"):
            self.identity = {**self.identity, "server_name": name}
            await self.db.set_meta("identity", self.identity)

    @property
    def server_name(self) -> str:
        return self.identity.get("server_name") or "Marquee"

    # Settings that are secrets kept DPAPI-encrypted at rest in the desktop app (Windows), as
    # "dpapi:<base64>". Elsewhere they're stored as they are, like every other setting.
    _DPAPI_SETTINGS = ("sonarr_api_key", "radarr_api_key")
    _DPAPI_PREFIX = "dpapi:"

    def secret_codec(self):
        """(encode, decode) for secrets at rest (webhook addresses): DPAPI in the desktop app on
        Windows, else None. Decode passes a plain value through, so older rows still read."""
        if not self._dpapi():
            return None
        from . import dpapi

        prefix = self._DPAPI_PREFIX

        def encode(value: str) -> str:
            return value if value.startswith(prefix) else prefix + dpapi.protect(value)

        def decode(value: str) -> str:
            if not value.startswith(prefix):
                return value
            try:
                return dpapi.unprotect(value[len(prefix):])
            except dpapi.DpapiError:
                _log.warning("A saved webhook address can't be read on this PC; enter it again.")
                return ""

        return encode, decode

    def _settings_to_db(self, settings: Settings) -> dict:
        data = settings.model_dump()
        if self._dpapi():
            from . import dpapi

            for k in self._DPAPI_SETTINGS:
                v = str(data.get(k) or "")
                if v and not v.startswith(self._DPAPI_PREFIX):
                    data[k] = self._DPAPI_PREFIX + dpapi.protect(v)
        return data

    def _settings_from_db(self, raw: dict) -> tuple[dict, bool]:
        """The row as Settings takes it, and whether a secret still needs encrypting."""
        from . import dpapi

        raw, plain = dict(raw), False
        for k in self._DPAPI_SETTINGS:
            v = raw.get(k)
            if isinstance(v, str) and v.startswith(self._DPAPI_PREFIX):
                try:
                    raw[k] = dpapi.unprotect(v[len(self._DPAPI_PREFIX):])
                except dpapi.DpapiError:
                    _log.warning("A saved %s can't be read on this PC; paste it again in Settings.", k)
                    raw[k] = ""
            elif v:
                plain = True
        return raw, plain and self._dpapi()

    async def load_settings(self) -> Settings:
        """Load the settings row, seeding it from env config on first boot."""
        raw = await self.db.get_settings()
        if raw is None:
            self.settings = Settings(
                jellyfin_internal_url=self.config.seed_jellyfin_internal_url,
                jellyfin_public_url=self.config.seed_jellyfin_public_url,
                jellyfin_api_key=self.config.seed_jellyfin_api_key,
                storage_paths=self.config.seed_storage_paths,
                authorized_user_ids=self.config.seed_authorized_users,
                default_interval=self.config.seed_default_interval,
                tz=self.config.tz,
            )
            await self.db.save_settings(self._settings_to_db(self.settings))
        else:
            row, encrypt = self._settings_from_db(raw)
            self.settings = Settings(**row)
            if encrypt:                       # saved before DPAPI: encrypt it now, once
                await self.db.save_settings(self._settings_to_db(self.settings))
        self._apply_settings()
        return self.settings

    async def save_settings(self, settings: Settings) -> Settings:
        self.settings = settings
        await self.db.save_settings(self._settings_to_db(settings))
        self._apply_settings()
        return self.settings

    def _apply_settings(self) -> None:
        if self.jellyfin is not None:
            self.jellyfin.configure(
                internal_url=self.settings.jellyfin_internal_url,
                public_url=self.settings.jellyfin_public_url,
                api_key=self.settings.jellyfin_api_key,
                deep_link_template=self.settings.deep_link_template,
                link_label=self.settings.link_label,
                server_type=self.settings.server_type,
            )
        if self.seerr is not None:
            self.seerr.configure(self.settings.seerr_url, self.settings.seerr_api_key)
        from .render.context import invalidate  # settings changed: drop cached context
        invalidate(self)
