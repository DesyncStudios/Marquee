"""Discord, made simple: the shared Marquee bot (run by Desync Studios).

People press "Add to Discord" instead of making a bot of their own. Then they
choose where Marquee posts and what it posts (Now playing, Server health,
Storage), all in one channel. Running your own bot stays available under
Advanced, through today's calls (``app/web/discord_api.py`` and the designer).

This module keeps what the person chose (meta ``discord_shared``) and turns
what the shared-bot service reports into the plain sentences the console shows.
It talks to the service only through a :class:`Relay`. Until that service and
its protocol (version 1, kept privately with the relay) exist, the relay is :class:`NoRelay`: the
feature reads as not available, and the console keeps today's Discord page.

Every ``reason``, ``fix`` and error here is one plain sentence shown to people
as it is. It never says token, embed, panel, template, permission, intent,
Server ID or guild.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from .web.errors import Problem

log = logging.getLogger("marquee.discord_shared")

META_KEY = "discord_shared"
ITEMS = ("now_playing", "server_health", "storage")
DESIGN_TYPES = {"now_playing": "now_playing", "server_health": "server_status"}   # item -> designer type
MODES = ("shared", "own")
CHANNELS_FRESH = 10.0   # seconds a channel list stays fresh (the page asks every 3 s while waiting)
TEST_TEXT = "Marquee is set up to post here."

DOWN = "Marquee can't reach its Discord service right now. Your messages start again when it's back."
LEAVE_DOWN = "Marquee can't reach Discord right now, so it couldn't leave. Try again in a moment."
NOT_YET = "The shared Marquee bot isn't available yet, so use your own bot under Advanced for now."


class RelayDown(Exception):
    """The shared-bot service didn't answer, or turned the call down. ``str()`` is a plain sentence."""


class Relay:
    """What Marquee needs from the shared-bot service. The real client is app.discord_relay.

    Channel dicts carry: ``id``, ``name``, ``category``, ``position`` (Discord's
    order), and what the bot may do there: ``view``, ``send``, ``links``
    (show links and pictures) and ``attach`` (attach files).
    """

    async def status(self) -> tuple[bool, str]:
        """(is it up, a plain sentence when it isn't). Cheap: the console asks often."""
        raise NotImplementedError

    def add_url(self, marquee_id: str) -> str:
        """The "Add to Discord" link, tied to this Marquee."""
        raise NotImplementedError

    async def prepare_link(self) -> None:
        """Make the "Add to Discord" link now (someone is on the step that shows it)."""
        return None

    async def server(self, marquee_id: str) -> dict | None:
        """The Discord server the bot was added to for this Marquee (``id``, ``name``, ``icon``), or None."""
        raise NotImplementedError

    async def channels(self, server_id: str, fresh: bool = False) -> list[dict]:
        """``fresh`` asks Discord again rather than the service's recent answer (Check again)."""
        raise NotImplementedError

    async def send(self, channel_id: str, message: dict) -> str:
        """Post one message; answers its id. Raises RelayDown with a plain sentence."""
        raise NotImplementedError

    async def leave(self, server_id: str) -> None:
        """Take the bot out of that Discord server."""
        raise NotImplementedError

    async def panels(self) -> list[str]:
        """The keys of this link's live messages (slots), as the service has them."""
        raise NotImplementedError

    async def panel_remove(self, key: str) -> dict:
        """Take one live message down (and forget it)."""
        raise NotImplementedError

    async def clear_messages(self) -> dict:
        """Delete everything the bot posted for this link: ``{"deleted", "more", "skipped"}``."""
        raise NotImplementedError


class NoRelay(Relay):
    """Stands in until the shared-bot service exists: never available."""

    async def status(self) -> tuple[bool, str]:
        return False, NOT_YET

    def add_url(self, marquee_id: str) -> str:
        return ""

    async def server(self, marquee_id: str) -> dict | None:
        return None

    async def channels(self, server_id: str, fresh: bool = False) -> list[dict]:
        raise RelayDown(DOWN)

    async def send(self, channel_id: str, message: dict) -> str:
        raise RelayDown(DOWN)

    async def leave(self, server_id: str) -> None:
        raise RelayDown(DOWN)

    async def panels(self) -> list[str]:
        raise RelayDown(DOWN)

    async def panel_remove(self, key: str) -> dict:
        raise RelayDown(DOWN)

    async def clear_messages(self) -> dict:
        raise RelayDown(DOWN)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def channel_check(ch: dict) -> dict:
    """``can_post`` and, when it can't, a plain ``reason`` and ``fix`` for this channel."""
    name = str(ch.get("name") or "this channel")
    hashname = f"#{name}"
    if not ch.get("view") or not ch.get("send"):
        what = "see the channel and send messages" if not ch.get("view") else "send messages"
        return {"can_post": False, "reason": f"Marquee can't post in {hashname} yet.",
                "fix": f"In Discord, right-click {hashname}, choose Edit Channel, and let Marquee {what}."}
    missing = [w for w, ok in (("show links", ch.get("links")), ("attach files", ch.get("attach"))) if not ok]
    if missing:
        return {"can_post": False, "reason": f"Marquee can post in {hashname}, but not with its pictures.",
                "fix": f"In Discord, right-click {hashname}, choose Edit Channel, and let Marquee "
                       f"{' and '.join(missing)}."}
    return {"can_post": True, "reason": "", "fix": ""}


class SharedDiscord:
    """The shared bot for one Marquee: saved choices plus what the service says now."""

    def __init__(self, state, relay: Relay | None = None) -> None:
        self.state = state
        self.relay: Relay = relay or NoRelay()
        self.meta: dict = {}
        self._loaded = False
        self._channels: tuple[float, str, list[dict]] | None = None  # (when, server id, list)
        self.on_change = None   # the poster: something to post changed
        self.on_forget = None   # the poster: the messages are gone from Discord
        self.on_clear = None    # the poster: take every live message down now (returns how many)

    def _changed(self) -> None:
        if self.on_change:
            self.on_change()

    async def _one_bot(self) -> None:
        """One bot posts at a time: start or stop the own bot to match (its token stays saved)."""
        runner = getattr(self.state, "bot_runner", None)
        if runner is not None:
            try:
                await runner.apply()
            except Exception:  # noqa: BLE001 - the page must answer even if the own bot can't start
                log.exception("Could not switch the own Discord bot")

    # ---------------------------------------------------------- saved state
    async def load(self) -> None:
        raw = await self.state.db.get_meta(META_KEY)
        self.meta = dict(raw) if isinstance(raw, dict) else {}
        self._loaded = True

    async def ensure_loaded(self) -> None:
        if not self._loaded:
            await self.load()

    async def _save(self, **changes) -> None:
        self.meta = {**self.meta, **changes}
        await self.state.db.set_meta(META_KEY, self.meta)

    @property
    def mode(self) -> str:
        """Chosen with /mode. Never chosen: "own" when an own-bot token is already saved (an
        existing setup keeps working after an update), else "shared". Switching is explicit."""
        if isinstance(self.relay, NoRelay):
            return "own"                      # no shared bot (1.0.0): always your own bot
        if self.meta.get("mode") in MODES:
            return self.meta["mode"]
        return "own" if getattr(self.state, "discord_token", "") else "shared"

    def _marquee_id(self) -> str:
        return str((getattr(self.state, "identity", None) or {}).get("id") or "")

    def items(self) -> list[dict]:
        saved = self.meta.get("items") or {}
        out = []
        for key in ITEMS:
            it = saved.get(key) or {}
            out.append({"key": key, "on": bool(it.get("on")), "last_posted": it.get("last_posted"),
                        "last_error": str(it.get("last_error") or ""),
                        "design": (self.design_of(key) if key in DESIGN_TYPES else None)})
        return out

    @property
    def jellyfin_link(self) -> bool:
        """Show the "Open in Jellyfin" link in shared-mode messages (Advanced; off by default, so the
        server's address never reaches Discord unless the person chooses it)."""
        return bool(self.meta.get("jellyfin_link"))

    async def set_jellyfin_link(self, on: bool) -> dict:
        await self.ensure_loaded()
        await self._save(jellyfin_link=bool(on))
        self._changed()
        return {"ok": True, "jellyfin_link": self.jellyfin_link}

    def design_of(self, item: str) -> int | None:
        """The designer template this item uses, or None for Marquee's built-in design."""
        tid = (self.meta.get("designs") or {}).get(item)
        return int(tid) if str(tid or "").isdigit() else None

    async def set_design(self, key: str, template_id) -> dict:
        """Use one of the designer's templates for an item, or the built-in design (None)."""
        await self.ensure_loaded()
        if key not in DESIGN_TYPES:
            raise Problem("Storage heads-ups always use Marquee's own look.", "item", 400)
        designs = dict(self.meta.get("designs") or {})
        if template_id in (None, "", 0):
            designs.pop(key, None)
        else:
            try:
                tmpl = await self.state.db.get_template(int(template_id))
            except (TypeError, ValueError):
                tmpl = None
            if not tmpl:
                raise Problem("That design isn't there any more. Choose another one.", "design", 404)
            if tmpl.get("type") != DESIGN_TYPES[key]:
                raise Problem("That design is for something else. Choose one made for this.", "design", 400)
            designs[key] = int(template_id)
        await self._save(designs=designs)
        self._changed()
        return {"ok": True, "items": self.items()}

    # ------------------------------------------------------------- service
    async def _up(self) -> tuple[bool, str]:
        try:
            ok, reason = await self.relay.status()
        except Exception:  # noqa: BLE001 - a broken client reads as "can't reach it"
            log.debug("shared bot status failed", exc_info=True)
            return False, DOWN
        return bool(ok), ("" if ok else (reason or DOWN))

    async def _channel_list(self, server_id: str, *, fresh: bool = False) -> list[dict]:
        hit = self._channels
        if not fresh and hit and hit[1] == server_id and time.monotonic() - hit[0] < CHANNELS_FRESH:
            return hit[2]
        listed = await self.relay.channels(server_id, fresh=fresh)
        listed = sorted(listed, key=lambda c: (c.get("category_position", 0), c.get("position", 0)))
        self._channels = (time.monotonic(), server_id, listed)
        return listed

    async def _sync_server(self) -> None:
        """Learn the server the bot was added to; notice when it was taken out."""
        server = await self.relay.server(self._marquee_id())
        saved = self.meta.get("server")
        if server and server.get("id"):
            clean = {"id": str(server["id"]), "name": str(server.get("name") or "Discord"),
                     "icon": server.get("icon") or None}
            if clean != saved:
                changes: dict[str, Any] = {"server": clean, "configured": True}
                if saved and saved.get("id") != clean["id"]:   # added to another server: start over there
                    changes.update(channel=None, setup_done=False)
                await self._save(**changes)
                self._channels = None
        elif saved:
            log.info("The shared Marquee bot was taken out of the Discord server")
            await self._save(server=None, channel=None, setup_done=False)
            self._channels = None
            await self._one_bot()          # your own bot, if it has a token, takes over again

    def _channel_view(self, ch: dict | None, listed: list[dict] | None) -> dict | None:
        if not ch:
            return None
        live = next((c for c in (listed or []) if str(c.get("id")) == ch["id"]), None)
        if listed is not None and live is None:
            return {"id": ch["id"], "name": ch.get("name") or "", "can_post": False,
                    "reason": f"#{ch.get('name') or 'that channel'} isn't in your Discord server any more.",
                    "fix": "Choose another channel for Marquee."}
        if live is None:   # the service is down: what we knew last
            return {"id": ch["id"], "name": ch.get("name") or "", "can_post": bool(ch.get("can_post")),
                    "reason": "", "fix": ""}
        return {"id": ch["id"], "name": str(live.get("name") or ch.get("name") or ""), **channel_check(live)}

    async def view(self) -> dict:
        """The GET /api/discord/shared body."""
        await self.ensure_loaded()
        up, reason = await self._up()
        configured = bool(self.meta.get("configured"))
        if not up and not configured:
            return {"available": False, "configured": False, "mode": self.mode}
        listed = None
        if up:
            try:
                await self._sync_server()
                if self.mode == "shared" and not self.meta.get("server"):
                    await self.relay.prepare_link()   # the Add to Discord step: only then a link
                server = self.meta.get("server")
                if server and self.meta.get("channel"):
                    listed = await self._channel_list(server["id"])
            except RelayDown as exc:
                up, reason = False, str(exc) or DOWN
            except Exception:  # noqa: BLE001 - the page asks every 3 s; never answer it with a crash
                log.debug("shared bot view failed", exc_info=True)
                up, reason = False, DOWN
        server = self.meta.get("server")
        channel = self._channel_view(self.meta.get("channel"), listed)
        if channel and listed is not None and bool(channel["can_post"]) != bool((self.meta.get("channel") or {}).get("can_post")):
            await self._save(channel={**self.meta["channel"], "can_post": channel["can_post"]})
        return {
            "available": up,
            "reason": "" if up else reason,
            "configured": bool(self.meta.get("configured")),
            "mode": self.mode,
            "added": bool(server),
            "server": server or None,
            "add_url": self.relay.add_url(self._marquee_id()) if up else "",
            "channel": channel,
            "items": self.items(),
            "setup_done": bool(self.meta.get("setup_done")),
            "notice": str(getattr(self.relay, "last_problem", "") or ""),
            "jellyfin_link": self.jellyfin_link,
        }

    async def _need_server(self) -> dict:
        await self.ensure_loaded()
        up, reason = await self._up()
        if not up:
            raise Problem(reason or DOWN, "unavailable", 503)
        try:
            await self._sync_server()
        except RelayDown as exc:
            raise Problem(str(exc) or DOWN, "unavailable", 503) from None
        server = self.meta.get("server")
        if not server:
            raise Problem("Add Marquee to your Discord server first.", "not_added", 409)
        return server

    # ---------------------------------------------------------------- calls
    async def channels(self) -> list[dict]:
        server = await self._need_server()
        try:
            listed = await self._channel_list(server["id"], fresh=True)
        except RelayDown as exc:
            raise Problem(str(exc) or DOWN, "unavailable", 503) from None
        return [{"id": str(c["id"]), "name": str(c.get("name") or ""), "category": str(c.get("category") or ""),
                 **channel_check(c)} for c in listed]

    async def choose_channel(self, channel_id: str) -> dict:
        channel_id = str(channel_id or "").strip()
        if not channel_id:
            raise Problem("Choose a channel for Marquee.", "channel", 400)
        server = await self._need_server()
        try:
            listed = await self._channel_list(server["id"], fresh=True)
        except RelayDown as exc:
            raise Problem(str(exc) or DOWN, "unavailable", 503) from None
        live = next((c for c in listed if str(c.get("id")) == channel_id), None)
        if live is None:
            raise Problem("That channel isn't in your Discord server any more. Choose another one.", "channel", 404)
        check = channel_check(live)
        await self._save(channel={"id": channel_id, "name": str(live.get("name") or ""), "can_post": check["can_post"]})
        self._changed()
        return {"id": channel_id, "name": str(live.get("name") or ""), **check}

    async def _need_channel(self) -> dict:
        server = await self._need_server()
        ch = self.meta.get("channel")
        if not ch:
            raise Problem("Choose where Marquee posts first.", "channel", 409)
        try:
            listed = await self._channel_list(server["id"], fresh=True)
        except RelayDown as exc:
            raise Problem(str(exc) or DOWN, "unavailable", 503) from None
        view = self._channel_view(ch, listed)
        if not view["can_post"]:
            raise Problem(view["fix"] or view["reason"], "cant_post", 409)
        return view

    async def test(self) -> dict:
        ch = await self._need_channel()
        try:
            await self.relay.send(ch["id"], {"content": TEST_TEXT})
        except RelayDown as exc:
            raise Problem(str(exc) or "Discord didn't take the message. Try again in a moment.", "send", 502) from None
        return {"ok": True}

    async def set_item(self, key: str, on: bool) -> dict:
        await self.ensure_loaded()
        if key not in ITEMS:
            raise Problem("Marquee can post Now playing, Server health or Storage.", "item", 400)
        items = dict(self.meta.get("items") or {})
        items[key] = {**(items.get(key) or {}), "on": bool(on)}
        await self._save(items=items)
        self._changed()
        return {"ok": True, "items": self.items()}

    async def finish(self) -> dict:
        await self._need_server()
        if not self.meta.get("channel"):
            raise Problem("Choose where Marquee posts first.", "channel", 409)
        await self._save(setup_done=True, configured=True, mode=self.mode)   # now an explicit choice
        self._changed()
        await self._one_bot()
        return await self.view()

    async def set_mode(self, mode: str) -> dict:
        await self.ensure_loaded()
        if mode not in MODES:
            raise Problem("Choose the shared Marquee bot or your own bot.", "mode", 400)
        await self._save(mode=mode)
        self._changed()
        await self._one_bot()
        return await self.view()

    async def clear_messages(self) -> dict:
        """Clear Marquee's messages: delete everything the bot posted in the server (its live
        messages, and its test message and heads-ups) and turn every item off, so nothing comes
        back. The bot stays and so does the link; turning an item on again posts fresh."""
        await self._need_server()
        items = {k: {**(v or {}), "on": False} for k, v in (self.meta.get("items") or {}).items()}
        await self._save(items=items)       # first: nothing is posted again while they come down
        try:
            res = await (self.on_clear() if self.on_clear else clear_through(self.relay))
        except RelayDown as exc:
            raise Problem(str(exc) or DOWN, "unavailable", 503) from None
        self._changed()
        out = await self.view()
        gone, more, skipped = int(res.get("deleted") or 0), bool(res.get("more")), res.get("skipped") or []
        out["cleared"] = gone
        out["more"] = more
        if more:
            out["result"] = f"Marquee took {gone} of its messages down. Press Clear again for the rest."
        elif skipped:
            out["result"] = ("Marquee took its messages down, but it couldn't look in every channel it used, "
                             "so a few may still be there.")
        elif gone:
            out["result"] = "Marquee took its messages down. Turn something on to post again."
        else:
            out["result"] = "Marquee had no messages up in your Discord server."
        return out

    async def forget(self) -> dict:
        """Take Marquee out of the Discord server and forget the server, channel and items."""
        await self.ensure_loaded()
        server = self.meta.get("server")
        outcome = ""
        if server:
            try:
                outcome = (await self.relay.leave(server["id"])) or "left"
            except RelayDown:
                # Still in the server with its messages: say so, keep everything, try again later.
                raise Problem(LEAVE_DOWN, "unavailable", 503) from None
        await self._save(server=None, channel=None, items={}, setup_done=False, configured=False)
        self._channels = None
        if self.on_forget:
            await self.on_forget()
        await self._one_bot()
        out = await self.view()
        out["left"] = outcome == "left"
        if outcome == "left":
            out["result"] = "Marquee left your Discord server and took its messages down."
        elif outcome == "already_gone":
            out["result"] = ("Marquee's link to your Discord server had already ended. If the bot is still "
                             "there, remove it in Discord.")
        return out


async def clear_through(relay: Relay) -> dict:
    """messages.clear, or on a relay without it, each live message one by one."""
    try:
        return await relay.clear_messages()
    except RelayDown as exc:
        if getattr(exc, "code", "") not in ("bad_request", "unknown_request"):
            raise
    gone = 0
    for key in await relay.panels():
        try:
            await relay.panel_remove(key)
            gone += 1
        except RelayDown as exc:
            if not getattr(exc, "code", ""):
                raise
    return {"deleted": gone, "more": False, "skipped": []}


def get(state) -> SharedDiscord:
    """The one SharedDiscord for this Marquee (made on first use)."""
    sd = getattr(state, "shared_discord", None)
    if sd is None:
        sd = SharedDiscord(state)
        state.shared_discord = sd
    return sd
