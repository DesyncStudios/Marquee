"""Live sessions over Jellyfin's websocket.

Jellyfin pushes session updates over ``/socket`` once a client sends
``SessionsStart``. This keeps one connection open, holds the latest session
list, and wakes everything that cares the moment playback starts, stops,
pauses or switches item:

* :meth:`JellyfinClient.get_sessions` serves the snapshot instead of polling
  ``/Sessions`` — the recorder, the panels and the dashboard share one stream;
* the history recorder and the Now Playing panels are nudged right away;
* dashboard tabs listening on ``/api/live/stream`` (server-sent events) get the
  new session cards without reloading.

If the socket can't connect, drops, or stops answering keep-alives, the
snapshot is treated as stale and everything falls back to plain HTTP polling —
exactly the old behaviour — while this keeps retrying with backoff in the
background. (A socket that is merely quiet is fine: Jellyfin 12 only pushes
when something changes, so the first list is read over HTTP after subscribing.)
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.live")

SUBSCRIBE = "0,1500"     # SessionsStart data: initial delay ms, push interval ms
# Jellyfin 12 pushes Sessions only when something changes (a session starts,
# stops, pauses, moves on): it sends no first list when we subscribe, and nothing
# at all while the server is quiet. So the starting list comes from GET /Sessions,
# and the socket counts as alive while Jellyfin answers our keep-alives.
STALE_AFTER = 75.0       # nothing at all from Jellyfin (keep-alive answers count) this long → stale
KEEPALIVE = 30.0         # default keep-alive period until the server tells us its own
MIN_KEEPALIVE = 5.0      # never send keep-alives more often than this
VERIFY_EVERY = 300.0     # cross-check the pushed list against GET /Sessions this often


def _ws_url(internal_url: str) -> str:
    base = internal_url.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return f"{base}/socket"   # Jellyfin reads the device id from the header, not the URL


def signature(sessions: list[dict]) -> tuple:
    """What counts as a *major* change: who is playing what, and paused or not.

    Progress ticks don't change it, so they never trigger panel edits or
    recorder writes on their own.
    """
    sig = []
    for s in sessions or []:
        npi = s.get("NowPlayingItem") or {}
        if not npi.get("Id"):
            continue
        ps = s.get("PlayState") or {}
        sig.append((s.get("Id") or "", s.get("UserId") or "", npi.get("Id"), bool(ps.get("IsPaused"))))
    return tuple(sorted(sig))


def playing(sessions: list[dict]) -> set[tuple]:
    """{(user, item)} that are playing — the part both sources must agree on."""
    return {(s.get("UserId") or "", (s.get("NowPlayingItem") or {}).get("Id"))
            for s in sessions or [] if (s.get("NowPlayingItem") or {}).get("Id")}


class LiveSessions:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._sessions: list[dict] | None = None
        self._updated = 0.0          # when the session list last changed hands (seed or push)
        self._heard = 0.0            # when Jellyfin last sent anything on the socket
        self._sig: tuple = ()
        self.connected = False       # socket open and pushing data
        self.trusted = True          # pushed list matched GET /Sessions when checked
        self._mismatches = 0
        self.last_error = ""
        self.connected_since: float | None = None
        self.messages = 0
        self.version = 0             # bumps on every pushed snapshot
        self.major_version = 0       # bumps on start/stop/pause/item change
        self._changed = asyncio.Condition()
        self._reconnect = asyncio.Event()
        self._on_major: list[Callable[[], None]] = []

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-live")
            log.info("Live sessions (websocket) started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self.connected = False

    def reconnect(self) -> None:
        """Settings changed (URL/key): drop the socket and dial again."""
        self._reconnect.set()

    def on_major_change(self, fn: Callable[[], None]) -> None:
        self._on_major.append(fn)

    # ------------------------------------------------------------- snapshot
    def snapshot(self) -> list[dict] | None:
        """A private copy of the latest sessions, or None if stale/offline."""
        if not self.connected or not self.trusted or self._sessions is None:
            return None
        # A quiet socket is fine (nothing changed); a silent one isn't.
        if time.monotonic() - self._heard > STALE_AFTER:
            return None
        return copy.deepcopy(self._sessions)

    def status(self) -> dict:
        return {
            "mode": "websocket" if self.snapshot() is not None else "polling",
            "connected": self.connected,
            "trusted": self.trusted,
            "last_error": self.last_error,
            "messages": self.messages,
            "age_seconds": round(time.monotonic() - self._updated, 1) if self._updated else None,
            "connected_for": round(time.monotonic() - self.connected_since) if self.connected_since else None,
        }

    async def wait_for_change(self, since_version: int, timeout: float) -> int:
        """Block until a newer snapshot than ``since_version`` (or timeout)."""
        async with self._changed:
            try:
                await asyncio.wait_for(
                    self._changed.wait_for(lambda: self.version != since_version), timeout
                )
            except asyncio.TimeoutError:
                pass
            return self.version

    async def _publish(self, sessions: list[dict], pushed: bool = True) -> None:
        self._sessions = sessions
        self._updated = time.monotonic()
        if pushed:
            self.messages += 1
        sig = signature(sessions)
        major = sig != self._sig
        self._sig = sig
        async with self._changed:
            self.version += 1
            if major:
                self.major_version += 1
            self._changed.notify_all()
        if major:
            for fn in list(self._on_major):
                try:
                    fn()
                except Exception:
                    log.exception("live-session listener failed")

    # ---------------------------------------------------------------- loop
    async def _run(self) -> None:
        backoff = 5.0
        while True:
            jf = self.app.jellyfin
            if jf is None or not jf.internal_url or not jf.api_key:
                self.last_error = "Jellyfin URL or API key not set"
                await self._sleep(30)
                continue
            started = time.monotonic()
            try:
                await self._session(jf)
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Exception as exc:  # noqa: BLE001 - any failure → fall back + retry
                self.last_error = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                log.debug("Live sessions socket error: %s", self.last_error)
            if self.connected:
                log.info("Live sessions socket closed — falling back to polling")
            self.connected = False
            self.connected_since = None
            # A connection that lasted a while resets the backoff.
            backoff = 5.0 if time.monotonic() - started > 120 else min(backoff * 2, 120.0)
            await self._sleep(backoff)

    async def _sleep(self, seconds: float) -> None:
        self._reconnect.clear()
        try:
            await asyncio.wait_for(self._reconnect.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    async def _session(self, jf) -> None:
        import aiohttp

        url = _ws_url(jf.internal_url)
        headers = jf._auth_headers()
        timeout = aiohttp.ClientTimeout(total=None, connect=8, sock_connect=8)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            async with http.ws_connect(url, headers=headers, autoping=True, max_msg_size=8 * 1024 * 1024) as ws:
                await ws.send_str(json.dumps({"MessageType": "SessionsStart", "Data": SUBSCRIBE}))
                self._reconnect.clear()
                self.trusted, self._mismatches = True, 0
                self._heard = time.monotonic()
                keepalive = [KEEPALIVE]
                ka_task = asyncio.create_task(self._keepalive(ws, keepalive))
                verify_task: asyncio.Task | None = None
                try:
                    # The starting list, read after subscribing: anything that changes
                    # from here on arrives as a push and replaces it.
                    seed = await jf.get_sessions(allow_live=False)
                    self.connected = True
                    self.connected_since = time.monotonic()
                    self.last_error = ""
                    log.info("Live sessions connected: Jellyfin at %s pushes changes as they happen", jf.internal_url)
                    await self._publish(seed, pushed=False)
                    verify_task = asyncio.create_task(self._verify_loop(jf))
                    while True:
                        if self._reconnect.is_set():
                            return
                        try:
                            # Short waits so a settings change (reconnect) is noticed
                            # quickly. A quiet server is fine: nothing changed.
                            msg = await ws.receive(timeout=5.0)
                        except asyncio.TimeoutError:
                            if time.monotonic() - self._heard > STALE_AFTER:
                                raise RuntimeError("Jellyfin stopped answering on the socket") from None
                            continue
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            self._heard = time.monotonic()
                            data = json.loads(msg.data)
                            mtype = data.get("MessageType")
                            if mtype == "Sessions":
                                sessions = data.get("Data")
                                if isinstance(sessions, list):
                                    await self._publish(sessions)
                            elif mtype == "ForceKeepAlive":
                                try:
                                    keepalive[0] = max(MIN_KEEPALIVE, float(data.get("Data") or 60) / 2)
                                except (TypeError, ValueError):
                                    pass
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                          aiohttp.WSMsgType.CLOSING):
                            raise RuntimeError(f"socket closed by Jellyfin (code {ws.close_code})")
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            raise RuntimeError(f"socket error: {ws.exception()}")
                finally:
                    ka_task.cancel()
                    if verify_task is not None:
                        verify_task.cancel()
                    try:
                        await ws.send_str(json.dumps({"MessageType": "SessionsStop", "Data": ""}))
                    except Exception:
                        pass

    async def _verify_loop(self, jf) -> None:
        """Check the pushed list against a real GET /Sessions.

        Guards against a server that filters what it pushes to an API-key
        connection: if the two disagree twice in a row (a single miss can be a
        session starting between the reads), stop trusting the pushes and let
        everything poll over HTTP until the next reconnect.
        """
        from .client import JellyfinError

        await asyncio.sleep(3)
        proven = False  # pushes matched while something was actually playing
        while True:
            try:
                http = await jf.get_sessions(allow_live=False)
                pushed = self._sessions or []
                if playing(http) != playing(pushed):
                    self._mismatches += 1
                    if self._mismatches >= 2:
                        self.trusted = False
                        self.last_error = ("pushed sessions don't match GET /Sessions "
                                           f"({len(playing(pushed))} vs {len(playing(http))} playing) — using polling")
                        log.warning("Live sessions: %s", self.last_error)
                        return  # stay on polling until the next reconnect
                    await asyncio.sleep(10)
                    continue
                self._mismatches = 0
                proven = proven or bool(playing(http))
            except JellyfinError:
                pass
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("live verify failed", exc_info=True)
            # An empty push can't prove anything (a filtering server sends []), so
            # until a real playback has matched, re-check every minute.
            await asyncio.sleep(VERIFY_EVERY if proven else 60)

    async def _keepalive(self, ws, period: list[float]) -> None:
        """Send KeepAlive every ``period[0]`` seconds. Jellyfin answers each one,
        which is how a quiet socket shows it's still alive. Checks every second,
        so the period Jellyfin asks for (ForceKeepAlive) applies straight away."""
        try:
            last = time.monotonic()
            while True:
                await asyncio.sleep(min(1.0, period[0]))
                if time.monotonic() - last < period[0]:
                    continue
                last = time.monotonic()
                await ws.send_str(json.dumps({"MessageType": "KeepAlive"}))
        except asyncio.CancelledError:
            raise
        except Exception:
            return
