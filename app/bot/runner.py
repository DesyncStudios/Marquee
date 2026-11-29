"""Starts, stops and restarts the Discord bot while Marquee runs.

The bot used to start once, at boot, only when ``DISCORD_TOKEN`` was set, so a
new token meant restarting the container. Now the token, server and admins can
be changed in Settings and :class:`BotRunner` swaps the bot live: it closes the
old client and its panel scheduler, then starts a fresh client with the new
token. A ``discord.Client`` can't be reused after ``close()``, so every start
is a new one.

The token never appears in a log line, an exception message or an API answer.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.bot")

# Permissions the invite link asks for (314368 = 1024 + 2048 + 16384 + 32768 +
# 262144): View Channels, Send Messages, Embed Links, Attach Files (the
# play-head and storage images) and Use External Emojis. Unchanged from the
# Discord page's link.
INVITE_PERMISSIONS = 314368
DISCORD_API = "https://discord.com/api/v10"
TRANSPORT = None  # tests swap in an httpx.MockTransport
_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")

BAD_TOKEN_TEXT = ("Discord turned your bot's token down. It may have been reset: in the Developer Portal, "
                  "open Bot, press Reset Token, and paste the new token.")
# Discord ends a running bot's connection with this code when its token stops being valid (reset,
# or the bot deleted). discord.py raises it as ConnectionClosed, not LoginFailure.
AUTH_FAILED_CLOSE = 4004


def clean_token(raw: str | None) -> str:
    """The token as pasted, minus spaces, quotes and a leading 'Bot '."""
    t = (raw or "").strip().strip('"').strip("'").strip()
    if t.lower().startswith("bot "):
        t = t[4:].strip()
    return t


def token_problem(token: str) -> str | None:
    """Why this doesn't look like a bot token, or None. Never echoes the token."""
    if not token:
        return "Paste the bot token."
    if token.isdigit():
        return ("That's an ID, not the token. In the Developer Portal open Bot, press Reset Token "
                "and copy what it shows.")
    if len(token) < 50 or not _TOKEN_RE.fullmatch(token):
        return ("That doesn't look like a bot token. In the Developer Portal open Bot, press "
                "Reset Token and copy it again. (The Client Secret is something else.)")
    return None


def clean_id(raw) -> str:
    """A Discord ID (server, user, channel) as digits, or '' for empty. Raises ValueError."""
    s = str(raw if raw is not None else "").strip()
    if not s:
        return ""
    if not s.isdigit() or not 15 <= len(s) <= 21:
        raise ValueError(s)
    return s


def clean_ids(raw) -> list[str]:
    """A list of Discord IDs from a list or a comma/space-separated string. Raises ValueError."""
    if raw is None:
        return []
    parts = raw if isinstance(raw, (list, tuple)) else re.split(r"[\s,;]+", str(raw))
    out: list[str] = []
    for p in parts:
        v = clean_id(p)
        if v and v not in out:
            out.append(v)
    return out


def invite_url(bot_id: str | int | None) -> str | None:
    if not bot_id:
        return None
    from urllib.parse import quote

    return ("https://discord.com/oauth2/authorize?client_id=" + str(bot_id)
            + "&scope=" + quote("bot applications.commands") + f"&permissions={INVITE_PERMISSIONS}")


async def check_token(token: str, timeout: float = 8.0) -> dict:
    """Ask Discord who this token belongs to.

    Returns ``{"ok": True, "id", "name", "avatar"}``, ``{"ok": False, "reason": "bad_token"}``
    or ``{"ok": False, "reason": "unreachable", "error"}`` when Discord didn't
    answer (then the bot is saved anyway and keeps trying on its own).
    """
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout, transport=TRANSPORT) as client:
            r = await client.get(DISCORD_API + "/users/@me", headers={"Authorization": f"Bot {token}"})
    except httpx.HTTPError as exc:
        return {"ok": False, "reason": "unreachable", "error": f"Discord didn't answer ({type(exc).__name__})."}
    if r.status_code in (401, 403):
        return {"ok": False, "reason": "bad_token", "error": BAD_TOKEN_TEXT}
    if r.status_code != 200:
        return {"ok": False, "reason": "unreachable", "error": f"Discord answered HTTP {r.status_code}."}
    try:
        data = r.json()
    except ValueError:
        return {"ok": False, "reason": "unreachable", "error": "Discord sent an answer Marquee couldn't read."}
    if not data.get("bot"):
        return {"ok": False, "reason": "bad_token",
                "error": "That token belongs to a user account, not a bot. Use the token under Bot in the Developer Portal."}
    name = data.get("global_name") or data.get("username") or "your bot"
    bid, pic = str(data.get("id") or ""), str(data.get("avatar") or "")
    avatar = f"https://cdn.discordapp.com/avatars/{bid}/{pic}.png" if (bid and pic) else None
    return {"ok": True, "id": bid, "name": name, "avatar": avatar}


def _fingerprint(token: str, guild_id) -> str | None:
    if not token:
        return None
    return hashlib.sha256(f"{token}|{guild_id or ''}".encode()).hexdigest()


STANDBY_TEXT = "The shared Marquee bot is posting instead. Choose Use your own bot instead to switch back."


def shared_bot_in_use(app) -> bool:
    """One bot posts at a time: the shared Marquee bot, once its setup is finished and it's chosen."""
    shared = getattr(app, "shared_discord", None)
    return bool(shared is not None and shared.mode == "shared" and (shared.meta or {}).get("setup_done"))


class BotRunner:
    """Owns ``state.bot`` and ``state.scheduler``; one bot at a time."""

    STOP_TIMEOUT = 10.0

    def __init__(self, app: "AppState") -> None:
        self.app = app
        self.task: asyncio.Task | None = None
        self.problem = ""          # "bad_token" | "error" | ""
        self.error = ""            # what went wrong, for Settings (never the token)
        self._running_fp: str | None = None
        self._lock = asyncio.Lock()
        self.standby = False       # the shared Marquee bot is posting: this one waits, token kept

    # -------------------------------------------------------------- control
    async def apply(self, force: bool = False) -> bool:
        """Make the running bot match the current token and server.

        Starts, restarts or stops it. Returns True when something changed.
        Does nothing when the same token and server are already running.
        """
        token = self.app.discord_token
        guild = self.app.discord_guild_id
        standby = bool(token) and shared_bot_in_use(self.app)
        fp = _fingerprint(token, guild)
        if standby and fp is not None:
            fp += ":standby"
        async with self._lock:
            alive = self.task is not None and not self.task.done()
            if not force and fp == self._running_fp and (alive or fp is None):
                return False
            await self._stop_locked()
            self._running_fp = fp
            self.problem = self.error = ""
            self.standby = standby
            if not token:
                log.info("Discord bot is off: no token set.")
                return True
            if standby:
                log.info("Your own Discord bot is waiting: the shared Marquee bot is posting instead.")
                return True
            from .client import MarqueeBot
            from .scheduler import PanelScheduler

            bot = MarqueeBot(self.app)
            self.app.bot = bot
            self.app.scheduler = PanelScheduler(self.app)
            self.task = asyncio.create_task(self._run(bot, token), name="marquee-bot")
            self.app.scheduler.start()
            log.info("Discord bot starting (token from %s).", self.app.discord_token_source or "settings")
            return True

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()
            self._running_fp = None

    async def _stop_locked(self) -> None:
        scheduler, bot, task = self.app.scheduler, self.app.bot, self.task
        self.app.scheduler = None
        self.app.bot = None
        self.task = None
        if scheduler is not None:
            try:
                await scheduler.stop()
            except Exception:  # noqa: BLE001 - stopping must not fail
                log.debug("scheduler stop failed", exc_info=True)
        if bot is not None:
            try:
                await bot.close()
            except Exception:  # noqa: BLE001
                log.debug("bot close failed", exc_info=True)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=self.STOP_TIMEOUT)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
            except Exception:  # noqa: BLE001 - its own handler already logged it
                pass

    async def _run(self, bot, token: str) -> None:
        import discord

        try:
            await bot.start(token)
        except asyncio.CancelledError:
            raise
        except discord.LoginFailure:
            self.problem, self.error = "bad_token", BAD_TOKEN_TEXT
            log.warning("Discord didn't accept the bot token. Set a new one in Settings, Discord bot.")
        except discord.PrivilegedIntentsRequired:
            self.problem = "error"
            self.error = "Discord wants a privileged intent turned on for this bot."
            log.warning(self.error)
        except discord.ConnectionClosed as exc:
            if getattr(exc, "code", None) == AUTH_FAILED_CLOSE:   # the token was reset while the bot ran
                self.problem, self.error = "bad_token", BAD_TOKEN_TEXT
                log.warning("Discord stopped accepting the bot token. Set a new one on the Discord page.")
            else:
                self.problem = "error"
                self.error = "The bot lost its connection to Discord."
                log.error("Discord bot stopped unexpectedly (ConnectionClosed, code %s)", getattr(exc, "code", "?"))
        except Exception as exc:  # noqa: BLE001 - keeps a bad token or network from crashing the web app
            self.problem = "error"
            self.error = f"The bot stopped: {type(exc).__name__}."
            log.error("Discord bot stopped unexpectedly (%s)", type(exc).__name__)
        if self.problem:
            try:  # free the HTTP session a failed login leaves open
                await bot.close()
            except Exception:  # noqa: BLE001
                pass

    # --------------------------------------------------------------- status
    def status(self) -> dict:
        """Where the bot is, for Settings and the setup screens. No secrets."""
        bot = self.app.bot
        out = {"state": "off", "user": None, "user_id": None, "guilds": 0, "error": "", "invite_url": None}
        if self.standby:
            out.update(state="standby", error=STANDBY_TEXT)
        elif self.problem:
            out.update(state=self.problem, error=self.error)
        elif bot is not None and bot.is_ready():
            user = bot.user
            out.update(state="online", user=str(user) if user else None,
                       user_id=str(user.id) if user else None, guilds=len(bot.guilds))
        elif self.task is not None and not self.task.done():
            out["state"] = "connecting"
        bot_id = out["user_id"] or (self.app.discord_meta.get("bot_id") if self.app.discord_meta else None)
        out["invite_url"] = invite_url(bot_id)
        if out["user"] is None and self.app.discord_meta.get("bot_name") and out["state"] != "off":
            out["user"] = self.app.discord_meta.get("bot_name")
        return out
