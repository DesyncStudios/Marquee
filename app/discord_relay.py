"""Marquee's client for the shared Discord bot service (the relay), protocol v1.

The shared-bot protocol, version 1 (kept privately with the relay). In short:

* **Linking.** ``POST /v1/link/start`` gives an "Add to Discord" link. Marquee
  polls ``/v1/link/poll`` while the console's Discord page is open, until the
  person has picked a server. The answer then carries a credential
  (``mq1.<server id>.<secret>``). It is kept in the settings database like a
  password: never logged, never sent to the console.
* **Connecting.** One outbound WebSocket, ``/v1/connect`` with that credential.
  It reconnects with the protocol's backoff and stops for good on a dead
  credential. JSON text frames; binary frames carry pictures.
* **Requests** go both ways and get exactly one ``result``. Marquee asks for
  ``panel.update``, ``message.send``, ``channels.list`` and so on. The relay asks
  Marquee to answer slash commands and button presses; ``handler`` does that.

Relay errors come with a ``code``; :data:`SENTENCES` turns each into Marquee's
own plain sentence for the console. The relay's own messages use words the
console never shows.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import struct
import time
from typing import Any, Awaitable, Callable

import aiohttp

from .discord_shared import DOWN, NOT_YET, Relay, RelayDown

log = logging.getLogger("marquee.relay")

# The shared Marquee bot is off in 1.0.0 (the user's decision, 2026-11-29): everyone runs their own
# Discord bot inside their own Marquee (docs/discord-bot.md). With no address here Marquee makes no
# relay calls at all. The code stays for development: MARQUEE_RELAY_URL turns it on.
DEFAULT_RELAY_URL = ""
SECRET_KEY = "discord_relay"          # meta: {"credential", "guild"} (never in a console answer)
PROTOCOL = 1
BACKOFF = (1, 2, 5, 10, 30, 60)        # seconds, then 60 for good; each ±20%
STEADY_SECONDS = 60                    # a socket open this long resets the backoff
REQUEST_TIMEOUT = 30.0                 # no result by then: treat it as lost and send the latest again
MIN_EDIT_DEFAULT = 5.0                 # seconds between edits of one message, until "ready" says otherwise
CLEAR_TIMEOUT = 120.0                  # one messages.clear may delete up to 40 messages
CLEAR_CALLS = 10                       # at most this many messages.clear calls per Clear (400 deletes)
UPDATE = "Update Marquee to keep using Discord."

# The relay's error codes, in Marquee's words (one plain sentence each).
SENTENCES = {
    "bad_request": "Marquee couldn't post that message. Try again in a moment.",
    "too_large": "That message is too big for Discord.",
    "rate_limited": "Discord asked Marquee to slow down. It catches up on its own in a moment.",
    "paused": "Marquee paused posting here after Discord turned it down, and tries again in a few minutes.",
    "not_in_server": "That channel isn't in your Discord server any more. Choose another one.",
    "unknown_channel": "That channel isn't in your Discord server any more. Choose another one.",
    "not_text_channel": "That isn't a text channel. Choose a text channel for Marquee.",
    "missing_access": "Marquee can't see that channel yet.",
    "missing_permissions": "Marquee can't post in that channel yet.",
    "removed_from_server": "Marquee is no longer in your Discord server. Add it again.",
    "discord_rejected": "Discord didn't take the message. Try again in a moment.",
    "discord_slow": "Discord asked Marquee to slow down. It catches up on its own in a moment.",
    "discord_blocked": "Discord isn't taking Marquee's messages for a moment. They catch up on their own.",
    "discord_unavailable": "Discord isn't answering right now. Marquee tries again on its own.",
    "unknown_message": "That message is gone from Discord.",
    "slot_limit": "Marquee has too many live messages in Discord. Turn one off first.",
    "not_linked": "Marquee isn't in your Discord server any more. Add it again.",
    "internal": DOWN,
    "unlinked_from_discord": "Someone removed Marquee in Discord. Add it again to keep posting.",
    "bad_credential": "Marquee isn't in your Discord server any more. Add it again.",
    "protocol_unsupported": UPDATE,
    "cancelled": "Nothing was added to Discord. Press Add to Discord to try again.",
    "link_failed": "Discord didn't confirm the server. Press Add to Discord to try again.",
}

# What the relay's notices mean, for the console (the codes it actually sends).
NOTICES = {
    "paused": "Discord turned down too many of Marquee's messages, so posting waits a few minutes.",
    "removed_from_server": SENTENCES["removed_from_server"],
    "bad_request": "Marquee sent the Discord service something it couldn't read. Update Marquee if this keeps happening.",
}


def rights(c: dict) -> dict:
    """What the bot may do in a channel, from ``needs`` (stable keys) or ``missing`` (Discord's words)."""
    if c.get("needs") is not None:
        needs = {str(n).lower() for n in c.get("needs") or []}
        names = ("view_channel", "send_messages", "embed_links", "attach_files")
    else:
        needs = {str(m).lower() for m in c.get("missing") or []}
        names = ("view channel", "send messages", "embed links", "attach files")
    return dict(zip(("view", "send", "links", "attach"), (n not in needs for n in names)))


def relay_url() -> str:
    url = (os.environ.get("MARQUEE_RELAY_URL") or DEFAULT_RELAY_URL).strip().rstrip("/")
    return "" if url.lower() in ("off", "none", "0", "false") else url


def sentence(code: str, fallback: str = DOWN) -> str:
    return SENTENCES.get(str(code or ""), fallback)


class RelayLost(RelayDown):
    """No result within REQUEST_TIMEOUT: the request is treated as lost (send the latest again)."""


class RelayError(RelayDown):
    """A ``result`` with ``ok: false``. ``str()`` is Marquee's sentence; ``code`` is the relay's."""

    def __init__(self, code: str, retry_after_ms: int | None = None, error: dict | None = None) -> None:
        text = sentence(code)
        error = error or {}
        if code in ("missing_permissions", "missing_access") and (error.get("needs") is not None or error.get("channel_name")):
            from .discord_shared import channel_check

            check = channel_check({"name": error.get("channel_name") or "", **rights(error)})
            text = check.get("fix") or text
        super().__init__(text)
        self.code = code
        self.retry_after_ms = retry_after_ms


def pack(obj: dict, files: list[tuple[str, bytes, str]] | None = None) -> bytes | str:
    """A text frame, or with files the binary frame: 4-byte length, JSON, the files' bytes."""
    if not files:
        return json.dumps(obj, separators=(",", ":"))
    obj = {**obj, "files": [{"name": n, "size": len(b), "content_type": ct} for n, b, ct in files]}
    head = json.dumps(obj, separators=(",", ":")).encode()
    return struct.pack(">I", len(head)) + head + b"".join(b for _, b, _ in files)


def unpack(data: bytes) -> tuple[dict, list[bytes]]:
    (n,) = struct.unpack(">I", data[:4])
    obj = json.loads(data[4:4 + n].decode())
    rest, files, at = data[4 + n:], [], 0
    for f in obj.get("files") or []:
        size = int(f.get("size") or 0)
        files.append(rest[at:at + size])
        at += size
    return obj, files


Handler = Callable[[dict], Awaitable[dict]]


class RelayClient(Relay):
    """The real relay. ``handler(request)`` answers ``command`` / ``component`` with the result body."""

    def __init__(self, state, url: str, *, version: str = "", session: aiohttp.ClientSession | None = None,
                 sleep=asyncio.sleep) -> None:
        self.state = state
        self.url = url.rstrip("/")
        self.version = version or _version()
        self._session = session
        self._own_session = session is None
        self._sleep = sleep
        self.handler: Handler | None = None
        self.on_ready: Callable[[dict], Awaitable[None]] | None = None
        self.on_notice: Callable[[str, str], None] | None = None
        self._secret: dict = {}           # {"credential", "guild"}
        self._loaded = False
        self._link: dict | None = None    # the open "Add to Discord" link session
        self._last_poll = 0.0
        self._last_start_fail = 0.0
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._seq = 0
        self.ready: dict | None = None
        self.stopped = ""                 # a code that ended reconnecting for good
        self.last_problem = ""            # the latest sentence to show (revoked, update needed...)
        self._revoked = ""                # the code a "revoked" frame gave, for the close that follows
        self._leaving = False             # this Marquee is unlinking itself: its close is no news
        self.request_timeout = REQUEST_TIMEOUT
        self._health: tuple[float, bool] | None = None   # (when, the relay answered /health)
        self._guild_checked = 0.0         # last guild.info while the bot is out of the server
        self._started_at = 0.0

    # --------------------------------------------------------------- setup
    async def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
            self._own_session = True
        return self._session

    async def load(self) -> None:
        raw = await self.state.db.get_meta(SECRET_KEY)
        self._secret = dict(raw) if isinstance(raw, dict) else {}
        self._loaded = True

    async def _save_secret(self, **changes) -> None:
        self._secret = {k: v for k, v in {**self._secret, **changes}.items() if v is not None}
        await self.state.db.set_meta(SECRET_KEY, self._secret)

    @property
    def linked(self) -> bool:
        return bool(self._secret.get("credential")) and not self.stopped

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed and self.ready is not None

    @property
    def bot_out(self) -> bool:
        """Linked and connected, but the bot isn't in the Discord server (removed there)."""
        return self.ready is not None and self.ready.get("bot_in_server") is False

    @property
    def min_edit_seconds(self) -> float:
        """How soon one message may be edited again (ready.limits.min_edit_interval_ms)."""
        ms = ((self.ready or {}).get("limits") or {}).get("min_edit_interval_ms")
        return MIN_EDIT_DEFAULT if ms is None else max(0.0, float(ms) / 1000)

    async def start(self) -> None:
        """Connect if this Marquee is linked (on start-up, and right after linking)."""
        if not self._loaded:
            await self.load()
        if self.linked and (self._task is None or self._task.done()):
            self._started_at = time.monotonic()
            self._task = asyncio.create_task(self._run(), name="marquee-relay")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._own_session and self._session is not None and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------- Relay (pages)
    async def status(self) -> tuple[bool, str]:
        if not self._loaded:
            await self.load()
        if self.stopped == "protocol_unsupported":
            return False, UPDATE
        if self.linked:
            if self.connected or time.monotonic() - self._started_at < 15:
                return True, ""               # connected, or still connecting just after start or linking
            return False, DOWN
        # Not linked: is the service there? Its read-only /health, at most once a minute. No link
        # session is made just because the page was opened (prepare_link does that, when needed).
        return (True, "") if await self._reachable() else (False, DOWN)

    async def prepare_link(self) -> None:
        """An "Add to Discord" link, for the moment someone is about to press it: not linked yet,
        or the bot was taken out of the server."""
        if not self.linked or self.bot_out:
            await self._ensure_link()

    async def _reachable(self) -> bool:
        now = time.monotonic()
        if self._health is not None and now - self._health[0] < 60:
            return self._health[1]
        ok = False
        try:
            http = await self._http()
            async with http.get(self.url + "/health") as r:
                if r.status == 200:
                    body = await r.json()
                    ok = isinstance(body, dict) and body.get("ok") is not False and body.get("configured") is not False
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            ok = False
        self._health = (now, ok)
        return ok

    def add_url(self, marquee_id: str) -> str:
        if self.linked and not self.bot_out:
            return ""
        return (self._link or {}).get("add_url") or ""

    async def server(self, marquee_id: str) -> dict | None:
        if self.linked:
            if self.bot_out:
                await self._poll_link()           # added again through a new link?
                if self.bot_out and time.monotonic() - self._guild_checked >= 10:
                    self._guild_checked = time.monotonic()
                    try:                          # or put back in Discord: ask it fresh
                        info = await self.request("guild.info", fresh=True)
                        if info.get("bot_in_server") is True and self.ready is not None:
                            self.ready = {**self.ready, "bot_in_server": True,
                                          "guild": info.get("guild") or self.ready.get("guild")}
                    except RelayDown:
                        pass
                if self.bot_out:
                    return None
            return _guild((self.ready or {}).get("guild") or self._secret.get("guild"))
        await self._poll_link()
        return _guild(self._secret.get("guild")) if self.linked else None

    async def channels(self, server_id: str, fresh: bool = False) -> list[dict]:
        data = await (self.request("channels.list", fresh=True) if fresh else self.request("channels.list"))
        out = []
        for c in data.get("channels") or []:
            if c.get("type") not in (None, "text", "announcement"):
                continue
            out.append({"id": str(c.get("id")), "name": str(c.get("name") or ""), "category": c.get("category") or "",
                        "position": c.get("position") or 0, **rights(c)})
        return out

    async def send(self, channel_id: str, message: dict, files=None) -> str:
        data = await self.request("message.send", files=files, channel_id=str(channel_id), message=message)
        return str(data.get("message_id") or "")

    async def leave(self, server_id: str) -> str:
        """Unlink: the bot leaves the server and deletes what it posted; the credential dies.

        Answers "left", or "already_gone" when the link had already ended elsewhere (then the
        service can't take the bot out any more). Raises RelayDown, keeping the credential so
        Remove can be tried again, when the service can't be reached.
        """
        self._leaving = True
        try:
            if self.connected:
                try:
                    await self.request("unlink", leave_server=True, delete_messages=True)
                    outcome = "left"
                except RelayError as exc:
                    if exc.code not in ("not_linked", "bad_credential"):
                        raise
                    outcome = "already_gone"
            elif self._secret.get("credential"):
                try:
                    http = await self._http()
                    async with http.post(self.url + "/v1/unlink", json={"leave_server": True, "delete_messages": True},
                                         headers=self._auth()) as r:
                        if r.status == 401:
                            outcome = "already_gone"
                        elif r.status >= 400:
                            raise RelayDown(DOWN)
                        else:
                            outcome = "left"
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                    raise RelayDown(DOWN) from None
            else:
                outcome = "already_gone"
        except BaseException:
            self._leaving = False
            raise
        await self._forget("")
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        self._leaving = False
        return outcome

    # --------------------------------------------------------- panels etc.
    async def panel_update(self, key: str, channel_id: str, message: dict, files=None, force: bool = False) -> dict:
        return await self.request("panel.update", files=files, key=key, channel_id=str(channel_id),
                                  message=message, force=force)

    async def panel_remove(self, key: str) -> dict:
        return await self.request("panel.remove", key=key, delete_message=True)

    async def panels(self) -> list[str]:
        data = await self.request("panels.list")
        return [str(s.get("key")) for s in data.get("slots") or [] if s.get("key")]

    async def clear_messages(self) -> dict:
        """Delete what the bot posted for this link: every slot's message, plus its own one-off
        messages (the test message, heads-ups) among the latest 100 in each channel it used.
        Repeats while the relay says ``more`` (at most 40 deletes per call)."""
        total, skipped, more = 0, [], True
        for _ in range(CLEAR_CALLS):
            data = await self.request("messages.clear", timeout=CLEAR_TIMEOUT)
            total += int(data.get("deleted") or 0)
            skipped += list(data.get("skipped_channels") or [])
            more = bool(data.get("more"))
            if not more:
                break
        return {"deleted": total, "more": more, "skipped": skipped}

    # ------------------------------------------------------------- linking
    async def _ensure_link(self) -> bool:
        """An open link session (made when needed, reused until near its end)."""
        link = self._link
        if link and link.get("expires_at", 0) / 1000 - time.time() > 30:
            return True
        if time.monotonic() - self._last_start_fail < 30:
            return False
        try:
            http = await self._http()
            async with http.post(self.url + "/v1/link/start", json={"client": "marquee", "version": self.version}) as r:
                if r.status == 400:
                    self.stopped = "protocol_unsupported"
                    return False
                if r.status != 200:
                    raise RelayDown(DOWN)
                self._link = await r.json()
                self._last_poll = 0.0
                return True
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, RelayDown):
            self._last_start_fail = time.monotonic()
            self._link = None
            return False

    async def _poll_link(self) -> None:
        link = self._link
        if not link:
            return
        interval = max(1.0, float(link.get("poll_interval_ms") or 2000) / 1000)
        if time.monotonic() - self._last_poll < interval:
            return
        self._last_poll = time.monotonic()
        try:
            http = await self._http()
            async with http.post(self.url + "/v1/link/poll",
                                 json={"link_id": link["link_id"], "poll_token": link["poll_token"]}) as r:
                if r.status == 429:
                    self._last_poll = time.monotonic() + 5
                    return
                if r.status != 200:
                    return
                body = await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return
        status = body.get("status")
        if status == "linked" and body.get("credential"):
            g = body.get("guild") or {}
            self._link = None
            self.stopped, self.last_problem = "", ""
            relink = self.linked
            await self._save_secret(credential=str(body["credential"]), guild=_guild(g))
            log.info("Linked to the Discord server %s", (g or {}).get("name") or "")
            if relink and self._ws is not None and not self._ws.closed:
                await self._ws.close()            # reconnect with the new credential
            await self.start()
        elif status in ("failed", "expired"):
            self._link = None
            if status == "failed":
                self.last_problem = sentence((body.get("error") or {}).get("code"), SENTENCES["cancelled"])

    # ------------------------------------------------------------ the socket
    def _auth(self) -> dict:
        return {"Authorization": "Bearer " + str(self._secret.get("credential") or "")}

    def _ws_url(self) -> str:
        base = "wss://" + self.url[8:] if self.url.startswith("https://") else (
            "ws://" + self.url[7:] if self.url.startswith("http://") else self.url)
        return f"{base}/v1/connect?protocol={PROTOCOL}&version={self.version}"

    async def _run(self) -> None:
        attempt = 0
        while self.linked:
            opened = None
            wait = None
            close_code = None
            used = self._secret.get("credential")
            try:
                http = await self._http()
                async with http.ws_connect(self._ws_url(), headers=self._auth(), heartbeat=20,
                                           max_msg_size=16 * 1024 * 1024) as ws:
                    self._ws = ws
                    opened = time.monotonic()
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            if msg.data == "pong":
                                continue
                            await self._incoming(json.loads(msg.data), [])
                        elif msg.type == aiohttp.WSMsgType.BINARY:
                            obj, files = unpack(msg.data)
                            await self._incoming(obj, files)
                        elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSE):
                            break
                    close_code = ws.close_code
            except aiohttp.WSServerHandshakeError as exc:
                if exc.status == 401:
                    await self._forget("bad_credential")
                    return
                if exc.status == 400:
                    self.stopped, self.last_problem = "protocol_unsupported", UPDATE
                    log.warning("The shared Discord bot needs a newer Marquee")
                    return
                if exc.status == 429:
                    wait = 60.0
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
                log.debug("relay connection failed: %s", exc)
            finally:
                self._ws = None
                self.ready = None
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_exception(RelayDown(DOWN))
                self._pending.clear()
            if not self.linked or self._leaving:
                return                            # unlinked from this Marquee's own Discord page
            if self._secret.get("credential") != used:
                self._revoked = ""
                await self._sleep(0.5)            # re-added: the old link closed; connect with the new one
                continue
            if close_code in (4001, 4003):
                code = self._revoked if self._revoked in SENTENCES else (
                    "bad_credential" if close_code == 4001 else "unlinked_from_discord")
                await self._forget(code)
                return
            if close_code in (4002, 4008):
                wait = 60.0
            if opened is not None and time.monotonic() - opened >= STEADY_SECONDS:
                attempt = 0
            if wait is None:
                wait = BACKOFF[min(attempt, len(BACKOFF) - 1)] * random.uniform(0.8, 1.2)
                attempt += 1
            await self._sleep(wait)

    async def _forget(self, code: str) -> None:
        """The link is over (unlinked here or in Discord, or a dead credential)."""
        self._revoked = ""
        if code:
            self.last_problem = sentence(code)
            log.info("The shared Discord bot link ended (%s)", code)
            if self.on_notice:
                self.on_notice("warn", self.last_problem)
        self.ready = None
        self._secret = {}
        await self.state.db.set_meta(SECRET_KEY, {})

    async def _send_frame(self, frame) -> None:
        ws = self._ws
        if ws is None or ws.closed:
            raise RelayDown(DOWN)
        if isinstance(frame, bytes):
            await ws.send_bytes(frame)
        else:
            await ws.send_str(frame)

    async def request(self, t: str, files=None, timeout: float | None = None, **fields) -> dict:
        if not self.connected:
            raise RelayDown(DOWN if self.linked else NOT_YET)
        self._seq += 1
        rid = str(self._seq)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self._send_frame(pack({"t": t, "id": rid, **fields}, files))
            res = await asyncio.wait_for(fut, timeout or self.request_timeout)
        except asyncio.TimeoutError:
            raise RelayLost(DOWN) from None
        finally:
            self._pending.pop(rid, None)
        if not res.get("ok"):
            err = res.get("error") or {}
            raise RelayError(str(err.get("code") or "internal"), err.get("retry_after_ms"), err)
        return res.get("data") or {}

    async def _incoming(self, obj: dict, files: list[bytes]) -> None:
        t = obj.get("t")
        if t == "result":
            fut = self._pending.get(str(obj.get("id")))
            if fut is not None and not fut.done():
                fut.set_result(obj)
        elif t == "ready":
            if int(obj.get("protocol") or 0) != PROTOCOL:
                log.warning("The shared Discord bot speaks protocol %s", obj.get("protocol"))
            self.ready = obj
            if obj.get("guild"):
                await self._save_secret(guild=_guild(obj["guild"]))
            if obj.get("bot_in_server") is False:
                self.last_problem = SENTENCES["removed_from_server"]
            if self.on_ready:
                asyncio.create_task(self._safe(self.on_ready(obj)))
        elif t in ("command", "component"):
            asyncio.create_task(self._answer(obj))
        elif t == "notice":
            code = str(obj.get("code") or "")
            text = NOTICES.get(code) or sentence(code, "")
            if code == "removed_from_server":
                if self.ready is not None:
                    self.ready = {**self.ready, "bot_in_server": False}
                self.last_problem = text
            if text and self.on_notice:
                self.on_notice("warn" if obj.get("level") in ("warning", "error") else "info", text)
        elif t == "revoked":
            self._revoked = str(obj.get("code") or "unlinked_from_discord")

    async def _safe(self, coro) -> None:
        try:
            await coro
        except Exception:  # noqa: BLE001 - a hook must never take the socket down
            log.exception("relay hook failed")

    async def _answer(self, req: dict) -> None:
        rid = str(req.get("id"))
        try:
            if self.handler is None:
                raise RuntimeError("no handler")
            out = await self.handler(req)
            files = out.pop("_files", None) if isinstance(out, dict) else None
            frame = pack({"t": "result", "id": rid, "ok": True, "data": out}, files)
        except RelayError as exc:
            frame = pack({"t": "result", "id": rid, "ok": False, "error": {"code": exc.code, "message": str(exc)}})
        except Exception:  # noqa: BLE001
            log.exception("answering a Discord %s failed", req.get("t"))
            frame = pack({"t": "result", "id": rid, "ok": False,
                          "error": {"code": "internal", "message": "Marquee couldn't answer that just now."}})
        try:
            await self._send_frame(frame)
        except RelayDown:
            pass


def _guild(g) -> dict | None:
    if not isinstance(g, dict) or not g.get("id"):
        return None
    return {"id": str(g["id"]), "name": str(g.get("name") or "Discord"), "icon": g.get("icon_url") or g.get("icon") or None}


def _version() -> str:
    from . import __version__

    return __version__


def make_relay(state) -> Relay:
    """The real client when a relay address is set, otherwise the stand-in."""
    url = relay_url()
    if not url:
        from .discord_shared import NoRelay

        return NoRelay()
    return RelayClient(state, url)
