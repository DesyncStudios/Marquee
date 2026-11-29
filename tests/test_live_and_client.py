"""Live sessions (websocket), the Jellyfin offline window, and the storage probe.

The live test runs the real aiohttp websocket client against a small fake
Jellyfin (``/socket`` + ``/Sessions``) on localhost — no real server needed.
"""
import asyncio
import json
import time

import pytest

from app.jellyfin import live as live_mod
from app.jellyfin.client import JellyfinClient, JellyfinError
from app.jellyfin.live import LiveSessions, playing, signature
from app.stats import storage as storage_mod


def _session(sid, user, item, paused=False, pos=0):
    return {"Id": sid, "UserId": user, "UserName": user, "Client": "Web", "DeviceName": "PC",
            "NowPlayingItem": {"Id": item, "Name": f"Item {item}", "Type": "Movie", "RunTimeTicks": 10 ** 10},
            "PlayState": {"IsPaused": paused, "PositionTicks": pos}}


# ------------------------------------------------------------- pure helpers
def test_signature_ignores_progress():
    a = [_session("s1", "u1", "i1", pos=1)]
    b = [_session("s1", "u1", "i1", pos=999)]
    assert signature(a) == signature(b)
    assert signature(a) != signature([_session("s1", "u1", "i1", paused=True)])
    assert signature(a) != signature([])
    idle = [{"Id": "s9", "UserId": "u9"}]  # connected client, nothing playing
    assert signature(idle) == () and playing(idle) == set()


def test_ws_url():
    assert live_mod._ws_url("http://jellyfin:8096/") == "ws://jellyfin:8096/socket"   # no ignored ?deviceId=
    assert live_mod._ws_url("https://jf.example.com").startswith("wss://jf.example.com/socket")


# ------------------------------------------------------- offline window
def test_offline_window_fails_fast():
    async def run():
        jf = JellyfinClient()
        jf.configure(internal_url="http://127.0.0.1:9", public_url="", api_key="k")  # nothing listens on 9
        t0 = time.monotonic()
        with pytest.raises(JellyfinError):
            await jf.get_sessions()
        first = time.monotonic() - t0
        assert jf.offline
        t1 = time.monotonic()
        with pytest.raises(JellyfinError) as exc:
            await jf.get_system_info()
        assert time.monotonic() - t1 < 0.05, "second call should not retry while offline"
        assert "retrying in" in str(exc.value)
        jf.configure(internal_url="http://127.0.0.1:9", public_url="", api_key="k")  # settings save
        assert not jf.offline
        await jf.close()
        return first
    first = asyncio.run(run())
    assert first < 3.0


# ------------------------------------------------------------ storage probe
def test_storage_probe_times_out_and_serves_stale(monkeypatch):
    calls = {"n": 0}

    def slow(paths):
        calls["n"] += 1
        if calls["n"] == 1:
            return storage_mod._aggregate([storage_mod.path_usage("/")])
        time.sleep(1.5)  # a hung mount
        return storage_mod._aggregate([])

    monkeypatch.setattr(storage_mod, "collect_storage", slow)
    # In Docker "/" is the container's own disk, which Marquee reports as "not mounted";
    # this test is about the time-out, so read it as a real folder.
    monkeypatch.setattr(storage_mod, "_inside_container_only", lambda p: False)
    storage_mod._CACHE.clear()
    storage_mod._INFLIGHT.clear()

    async def run():
        good = await storage_mod.storage_snapshot(["/"], max_age=0, timeout=1)
        assert good["count"] == 1
        t0 = time.monotonic()
        stale = await storage_mod.storage_snapshot(["/"], max_age=0, timeout=0.2)
        assert time.monotonic() - t0 < 0.6
        assert stale.get("stale") is True and stale["count"] == 1
        again = await storage_mod.storage_snapshot(["/"], max_age=0, timeout=0.2)  # still stuck
        assert again.get("stale") is True
        assert calls["n"] == 2, "must not start a second read while one is stuck"
        await asyncio.sleep(1.5)

    asyncio.run(run())


def test_storage_probe_unavailable_without_history(monkeypatch):
    monkeypatch.setattr(storage_mod, "collect_storage", lambda paths: time.sleep(1) or {})
    storage_mod._CACHE.clear()
    storage_mod._INFLIGHT.clear()

    async def run():
        res = await storage_mod.storage_snapshot(["/nowhere"], timeout=0.1)
        assert res["count"] == 0 and res["paths"][0]["available"] is False
        assert "timed out" in res["paths"][0]["error"]
        await asyncio.sleep(1.1)

    asyncio.run(run())


# --------------------------------------------------- live feed end-to-end
class _FakeState:
    def __init__(self, jf):
        self.jellyfin = jf


async def _fake_jellyfin(pushes, http_sessions, seen_headers, quiet=False, trigger=None, echo=True,
                         keepalive_data=60):
    """A tiny Jellyfin. ``quiet`` behaves like Jellyfin 12: it says ForceKeepAlive
    as soon as the socket opens, sends no list on SessionsStart, and pushes only
    what ``trigger`` (a queue) hands it, the way real changes arrive."""
    from aiohttp import web

    async def socket(request):
        seen_headers.append(dict(request.headers))
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if quiet:
            await ws.send_str(json.dumps({"MessageType": "ForceKeepAlive", "Data": keepalive_data}))
        msg = await ws.receive()
        assert json.loads(msg.data)["MessageType"] == "SessionsStart"
        if not quiet:
            await ws.send_str(json.dumps({"MessageType": "ForceKeepAlive", "Data": keepalive_data}))
            for p in pushes:
                await ws.send_str(json.dumps({"MessageType": "Sessions", "Data": p}))
                await asyncio.sleep(0.15)

        async def pusher():
            while True:
                p = await trigger.get()
                await ws.send_str(json.dumps({"MessageType": "Sessions", "Data": p}))

        task = asyncio.create_task(pusher()) if trigger is not None else None
        async for m in ws:  # keep the socket open until the client goes; answer keep-alives
            if echo and m.type.name == "TEXT" and json.loads(m.data).get("MessageType") == "KeepAlive":
                await ws.send_str(json.dumps({"MessageType": "KeepAlive"}))
        if task is not None:
            task.cancel()
        return ws

    async def sessions(request):
        return web.json_response(http_sessions())

    app = web.Application()
    app.router.add_get("/socket", socket)
    app.router.add_get("/Sessions", sessions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, port


def test_live_feed_end_to_end():
    pushes = [
        [],
        [_session("s1", "u1", "i1", pos=1)],
        [_session("s1", "u1", "i1", pos=2)],          # progress only
        [_session("s1", "u1", "i1", paused=True, pos=2)],
    ]
    seen_headers = []

    async def run():
        # GET /Sessions gives the starting list (empty here); the pushes follow.
        runner, port = await _fake_jellyfin(pushes, lambda: [], seen_headers)
        jf = JellyfinClient()
        jf.configure(internal_url=f"http://127.0.0.1:{port}", public_url="", api_key="secret-key")
        live = LiveSessions(_FakeState(jf))
        jf.live = live
        majors = []
        live.on_major_change(lambda: majors.append(live.major_version))
        live.start()
        for _ in range(60):
            if live.messages >= len(pushes):
                break
            await asyncio.sleep(0.05)
        assert live.connected and live.messages == len(pushes)
        assert live.status()["mode"] == "websocket"
        # [] -> playing -> (progress: no major) -> paused
        assert len(majors) == 2
        snap = await jf.get_sessions()  # served from the socket, no HTTP
        assert snap[0]["PlayState"]["IsPaused"] is True
        snap[0]["mutated"] = True        # callers get a private copy
        assert "mutated" not in (await jf.get_sessions())[0]
        assert 'Token="secret-key"' in seen_headers[0].get("Authorization", "")
        assert "api_key" not in str(seen_headers[0])
        await live.stop()
        assert live.snapshot() is None
        await jf.close()
        await runner.cleanup()

    asyncio.run(run())


def test_live_feed_distrusts_filtered_pushes(monkeypatch):
    """A server that pushes [] to API-key sockets while things play → polling."""
    monkeypatch.setattr(live_mod, "VERIFY_EVERY", 0.2)
    real_sleep = asyncio.sleep

    async def quick_sleep(d, *a, **k):
        return await real_sleep(min(d, 0.05), *a, **k)

    async def run():
        runner, port = await _fake_jellyfin([[], [], []], lambda: [_session("s1", "u1", "i1")], [])
        jf = JellyfinClient()
        jf.configure(internal_url=f"http://127.0.0.1:{port}", public_url="", api_key="k")
        live = LiveSessions(_FakeState(jf))
        jf.live = live
        monkeypatch.setattr(live_mod.asyncio, "sleep", quick_sleep)
        live.start()
        for _ in range(200):
            if not live.trusted:
                break
            await real_sleep(0.02)
        assert live.trusted is False
        assert live.snapshot() is None              # falls back to HTTP
        assert live.status()["mode"] == "polling"
        got = await jf.get_sessions()
        assert got and got[0]["NowPlayingItem"]["Id"] == "i1"
        await live.stop()
        await jf.close()
        await runner.cleanup()

    asyncio.run(run())


def test_live_feed_with_a_server_that_only_pushes_changes(monkeypatch):
    """Jellyfin 12: no list on subscribe, nothing while quiet, a push when something changes.
    Found on the real server: 1.0.0 waited for a first push that never came and stayed on polling."""
    monkeypatch.setattr(live_mod, "MIN_KEEPALIVE", 0.05)
    monkeypatch.setattr(live_mod, "STALE_AFTER", 1.0)

    async def run():
        trigger = asyncio.Queue()
        runner, port = await _fake_jellyfin([], lambda: [_session("s1", "u1", "i1")], [], quiet=True,
                                            trigger=trigger, keepalive_data=0.4)
        jf = JellyfinClient()
        jf.configure(internal_url=f"http://127.0.0.1:{port}", public_url="", api_key="k")
        live = LiveSessions(_FakeState(jf))
        jf.live = live
        majors = []
        live.on_major_change(lambda: majors.append(live.major_version))
        live.start()
        for _ in range(60):
            if live.connected:
                break
            await asyncio.sleep(0.05)
        assert live.connected and live.status()["mode"] == "websocket"
        assert live.messages == 0                         # the starting list came from GET /Sessions
        assert (await jf.get_sessions())[0]["NowPlayingItem"]["Id"] == "i1"
        assert len(majors) == 1
        # quiet for longer than STALE_AFTER: the keep-alive answers keep it live
        await asyncio.sleep(1.6)
        assert live.status()["mode"] == "websocket"
        # something changes: Jellyfin pushes, and the change is seen at once
        await trigger.put([_session("s1", "u1", "i1", paused=True)])
        for _ in range(40):
            if live.messages:
                break
            await asyncio.sleep(0.05)
        assert live.messages == 1 and len(majors) == 2
        assert (await jf.get_sessions())[0]["PlayState"]["IsPaused"] is True
        await live.stop()
        await jf.close()
        await runner.cleanup()

    asyncio.run(run())


def test_live_feed_falls_back_when_the_socket_goes_silent(monkeypatch):
    """No keep-alive answers at all: stale after STALE_AFTER, back to polling, and it says why."""
    monkeypatch.setattr(live_mod, "MIN_KEEPALIVE", 0.05)
    monkeypatch.setattr(live_mod, "STALE_AFTER", 0.6)

    async def run():
        runner, port = await _fake_jellyfin([], lambda: [], [], quiet=True, echo=False, keepalive_data=0.4)
        jf = JellyfinClient()
        jf.configure(internal_url=f"http://127.0.0.1:{port}", public_url="", api_key="k")
        live = LiveSessions(_FakeState(jf))
        jf.live = live
        live.start()
        for _ in range(60):
            if live.connected:
                break
            await asyncio.sleep(0.05)
        assert live.connected
        await asyncio.sleep(0.8)
        assert live.snapshot() is None and live.status()["mode"] == "polling"
        for _ in range(80):
            if "stopped answering" in live.last_error:
                break
            await asyncio.sleep(0.1)
        assert "stopped answering" in live.last_error
        await live.stop()
        await jf.close()
        await runner.cleanup()

    asyncio.run(run())
