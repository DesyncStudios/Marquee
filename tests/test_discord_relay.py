"""Marquee's client for the shared Discord bot service, against an in-process fake relay.

The fake speaks the shared-bot protocol v1 over real HTTP and a real WebSocket on
127.0.0.1 (no outside network): link start and poll, /v1/connect with the
Bearer credential, ready, requests and results, binary frames, notices,
revoked and close codes.
"""
import asyncio
import json
import re

import aiohttp
from aiohttp import web

from app import discord_relay
from app.discord_relay import SECRET_KEY, UPDATE, RelayClient, pack, unpack
from app.discord_shared import TEST_TEXT, SharedDiscord
from app.discord_shared_post import SharedPoster

from test_setup_api import make_state  # shared fakes (tests/ is on the path)

GUILD = {"id": "123456789012345678", "name": "Movie Night", "icon_url": "https://cdn.discordapp.com/icons/1/a.png"}
CREDENTIAL = "mq1.123456789012345678.secret-part-never-shown"
BACKDROP_BYTES = bytes([0xFF, 0xD8]) + b"backdrop"   # a JPEG's first bytes, then anything
BANNED = re.compile(r"token|embed|panel|template|permission|intent|server id|guild", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅⚠⛔]")


class FakeRelay:
    def __init__(self):
        self.linked = False
        self.frames = []            # what Marquee sent over the socket (decoded)
        self.ws = None
        self.slots = {}             # key -> channel
        self.connects = 0
        self.handshake_status = None
        self.results = {}
        self.unlinked = False
        self.min_edit_ms = 0        # most tests push in quick succession; one checks the real gap
        self.drop_next = 0          # answer nothing to this many panel.updates (a relay restart)
        self.limit_next = None      # answer the next panel.update with rate_limited, retry after this
        self.bot_in = True          # guild.info: is the bot in the server

    def app(self):
        a = web.Application()
        a.router.add_get("/health", self.health)
        a.router.add_post("/v1/link/start", self.start)
        a.router.add_post("/v1/link/poll", self.poll)
        a.router.add_get("/v1/connect", self.connect)
        a.router.add_post("/v1/unlink", self.unlink_http)
        return a

    async def health(self, request):
        self.health_asks = getattr(self, "health_asks", 0) + 1
        return web.json_response({"ok": True, "configured": True})

    async def start(self, request):
        self.starts = getattr(self, "starts", 0) + 1
        body = await request.json()
        assert body["client"] == "marquee"
        return web.json_response({"link_id": "L1", "poll_token": "P1", "add_url": str(request.url.origin()) + "/add/L1",
                                  "expires_at": 9_999_999_999_000, "poll_interval_ms": 2000})

    async def poll(self, request):
        body = await request.json()
        assert body == {"link_id": "L1", "poll_token": "P1"}
        if not self.linked:
            return web.json_response({"status": "waiting"})
        return web.json_response({"status": "linked", "credential": CREDENTIAL, "guild": GUILD})

    async def unlink_http(self, request):
        assert request.headers["Authorization"] == "Bearer " + CREDENTIAL
        if getattr(self, "unlink_status", 200) != 200:
            return web.json_response({"error": {"code": "bad_credential", "message": "x"}}, status=self.unlink_status)
        self.unlinked = True
        return web.json_response({"ok": True})

    async def connect(self, request):
        if self.handshake_status:
            return web.json_response({"error": {"code": "x", "message": "x"}}, status=self.handshake_status)
        assert request.headers["Authorization"] == "Bearer " + CREDENTIAL
        assert request.query["protocol"] == "1"
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.ws = ws
        self.connects += 1
        await ws.send_json({"t": "ready", "protocol": 1, "app_id": "1", "guild": GUILD, "bot_in_server": True,
                            "slots": [{"key": k, "channel_id": c, "message_id": "m-" + k} for k, c in self.slots.items()],
                            "limits": {"min_edit_interval_ms": self.min_edit_ms, "max_slots": 25}})
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                if msg.data == "ping":
                    await ws.send_str("pong")
                    continue
                obj, files = json.loads(msg.data), []
            elif msg.type == aiohttp.WSMsgType.BINARY:
                obj, files = unpack(msg.data)
            else:
                break
            obj = {**obj, "_files": files}
            self.frames.append(obj)
            await self.answer(ws, obj)
        return ws

    async def answer(self, ws, obj):
        t, rid = obj["t"], obj.get("id")
        if t == "result":
            self.results[rid] = obj
            return
        data = {}
        if t == "panel.update" and self.drop_next:
            self.drop_next -= 1
            return                                  # lost: no result ever comes
        if t == "panel.update" and self.limit_next is not None:
            ms, self.limit_next = self.limit_next, None
            await ws.send_json({"t": "result", "id": rid, "ok": False, "error": {
                "code": "rate_limited", "message": "slow down", "retry_after_ms": ms}})
            return
        if t == "panel.update":
            state = "edited" if obj["key"] in self.slots else "posted"
            self.slots[obj["key"]] = obj["channel_id"]
            data = {"state": state, "message_id": "m-" + obj["key"], "channel_id": obj["channel_id"]}
        elif t == "panel.remove":
            self.slots.pop(obj["key"], None)
            data = {"deleted": True}
        elif t == "message.send":
            self.oneoffs = getattr(self, "oneoffs", 0) + 1
            data = {"message_id": "one-off"}
        elif t == "guild.info":
            data = {"guild": GUILD, "bot_in_server": self.bot_in}
        elif t == "messages.clear":
            self.cleared_calls = getattr(self, "cleared_calls", 0) + 1
            backlog = getattr(self, "backlog", 0)               # more than 40: answered in batches
            if backlog:
                n = min(40, backlog)
                self.backlog = backlog - n
                data = {"deleted": n, "more": self.backlog > 0, "skipped_channels": []}
            else:
                n = len(self.slots) + getattr(self, "oneoffs", 0)
                self.slots.clear()
                self.oneoffs = 0
                data = {"deleted": n, "more": False, "skipped_channels": []}
        elif t == "panels.list":
            data = {"slots": [{"key": k, "channel_id": c, "message_id": "m-" + k, "paused_until": None}
                              for k, c in self.slots.items()]}
        elif t == "channels.list":
            data = {"channels": [
                {"id": "222", "name": "now-playing", "type": "text", "category": "Marquee", "position": 1,
                 "can_post": True, "missing": []},
                {"id": "223", "name": "general", "type": "text", "category": None, "position": 0,
                 "can_post": False, "missing": ["Send Messages"]},
                {"id": "224", "name": "pics-off", "type": "text", "category": None, "position": 2,
                 "can_post": False, "missing": ["Embed Links", "Attach Files"]},
                {"id": "225", "name": "Lounge", "type": "voice", "category": None, "position": 3,
                 "can_post": False, "missing": []}]}
        elif t == "unlink":
            await ws.send_json({"t": "result", "id": rid, "ok": True, "data": {}})
            await ws.send_json({"t": "revoked", "code": "unlinked", "message": "Unlinked."})
            self.slots.clear()
            await ws.close(code=4003)
            return
        await ws.send_json({"t": "result", "id": rid, "ok": True, "data": data})

    async def ask(self, obj):
        """The relay asks Marquee something (a slash command or a button)."""
        await self.ws.send_json(obj)
        for _ in range(200):
            if obj["id"] in self.results:
                return self.results.pop(obj["id"])
            await asyncio.sleep(0.01)
        raise AssertionError("Marquee didn't answer")


SESSIONS = [
    {"session_id": "s1", "id": "i1", "headline": "Alice is watching The Film", "subtitle": "2019",
     "playback_line": "Chrome · 1080p H264 · Direct play", "is_paused": False, "ends_unix": 1_764_370_000,
     "state_word": "Now playing", "card_footer": "Jellyfin · ends 21:45", "ends_in": "<t:1764370000:R>",
     "_bd_id": "i1", "backdrop": "",
     "position_h": "0:42:10", "runtime_h": "1:58:00", "link": "https://media.example.com/item/i1",
     "link_label": "Jellyfin", "poster": "https://media.example.com/p.jpg", "user": "Alice"},
    {"session_id": "s2", "id": "i2", "headline": "Bob is watching A Show", "subtitle": "Season 1 · Episode 2 · Pilot",
     "playback_line": "TV · 4K HEVC · Transcoding", "is_paused": False, "ends_unix": 1_764_371_000,
     "state_word": "Now playing", "card_footer": "Jellyfin · ends 22:02",
     "position_h": "0:10:00", "runtime_h": "0:45:00", "link": "", "user": "Bob"},
]


def ctx_with(sessions):
    return {"server": {"name": "Home server", "version": "10.11.5", "online": True, "stream_count": len(sessions),
                       "state": "ok", "verdict": "Home server is healthy.",
                       "sentence": f"{len(sessions)} people are watching, and nothing needs you."},
            "library": {"movies": 1200, "movies_h": "1,200", "series": 80, "series_h": "80", "episodes": 4300,
                        "episodes_h": "4,300"},
            "sessions": [dict(s) for s in sessions]}


async def wait_for(cond, what="", seconds=5.0):
    for _ in range(int(seconds / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out waiting for " + what)


def texts(message):
    out = [message.get("content") or ""]
    for e in message.get("embeds") or []:
        out += [e.get("title") or "", e.get("description") or "", (e.get("author") or {}).get("name") or "",
                (e.get("footer") or {}).get("text") or ""]
        out += [f.get("name", "") + " " + f.get("value", "") for f in e.get("fields") or []]
    return " ".join(out)


def new_state():
    state = make_state()
    asyncio.run(state.load_identity())
    return state


async def setup(monkeypatch, fake, ctx_box, state):
    runner = web.AppRunner(fake.app())
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    async def fast_sleep(_s):
        await asyncio.sleep(0.01)

    class FakeJellyfin:
        async def fetch_image_bytes(self, item_id, tag=None, *, kind="Backdrop", index=0, max_width=1280):
            return BACKDROP_BYTES if item_id == "i1" else None

    state.jellyfin = FakeJellyfin()
    relay = RelayClient(state, f"http://127.0.0.1:{port}", version="1.0.0", sleep=fast_sleep)
    shared = SharedDiscord(state, relay)
    poster = SharedPoster(state, shared, relay)
    notices = []
    relay.on_notice = lambda level, text: notices.append((level, text))

    async def fake_ctx(app, force=False):
        return ctx_box["ctx"]

    monkeypatch.setattr("app.render.context.build_context", fake_ctx)
    return runner, state, relay, shared, poster, notices


def test_frames_pack_and_unpack():
    assert pack({"t": "ping"}) == '{"t":"ping"}'
    frame = pack({"t": "result", "id": "1"}, [("a.png", b"\x89PNG..", "image/png"), ("b.png", b"xyz", "image/png")])
    obj, files = unpack(frame)
    assert obj["files"] == [{"name": "a.png", "size": 6, "content_type": "image/png"},
                            {"name": "b.png", "size": 3, "content_type": "image/png"}]
    assert files == [b"\x89PNG..", b"xyz"]


def test_link_connect_post_on_change_commands_and_unlink(monkeypatch):
    st = new_state()

    async def main():
        fake = FakeRelay()
        box = {"ctx": ctx_with(SESSIONS)}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        words = []
        try:
            # 1. Not linked: the Add to Discord link comes from the relay
            v = await shared.view()
            assert v["available"] is True and v["added"] is False and v["add_url"].endswith("/add/L1")
            # the person picks their server on Discord's screen; the next look finishes the link
            fake.linked = True
            relay._last_poll = 0.0
            v = await shared.view()
            assert v["added"] is True and v["server"] == {"id": GUILD["id"], "name": "Movie Night", "icon": GUILD["icon_url"]}
            assert v["add_url"] == ""
            saved = await state.db.get_meta(SECRET_KEY)
            assert saved["credential"] == CREDENTIAL                       # kept like a password...
            assert CREDENTIAL not in json.dumps(v) and CREDENTIAL not in json.dumps(shared.meta)  # ...never shown
            await wait_for(lambda: relay.connected, "the socket")

            # 2. Channels, in Discord's order, text channels only
            chans = await shared.channels()
            assert [c["name"] for c in chans] == ["general", "now-playing", "pics-off"]
            general, np_ch, pics = chans
            assert general["can_post"] is False and general["reason"] == "Marquee can't post in #general yet."
            assert pics["can_post"] is False and pics["fix"].endswith("let Marquee show links and attach files.")
            words += [c["reason"] + " " + c["fix"] for c in chans]
            await shared.choose_channel("222")
            assert (await shared.test()) == {"ok": True}
            sent = [f for f in fake.frames if f["t"] == "message.send"]
            assert sent[-1]["channel_id"] == "222" and sent[-1]["message"] == {"content": TEST_TEXT}

            # 3. Nothing posts before setup is finished, then only what's on
            await shared.set_item("now_playing", True)
            await shared.set_item("server_health", True)
            assert not poster.active()
            await shared.finish()
            assert poster.active()
            fake.frames.clear()
            await poster.sync()
            ups = {f["key"]: f for f in fake.frames if f["t"] == "panel.update"}
            assert set(ups) == {"np:s1", "np:s2", "health"}
            card = ups["np:s1"]["message"]["embeds"][0]
            # the built-in design, as the own bot draws it: headline, link, "Open in Jellyfin"
            assert card["title"] == SESSIONS[0]["headline"] and card["url"] == SESSIONS[0]["link"]
            assert card["author"]["name"] == "Now playing" and card["footer"]["text"] == "Jellyfin · ends 21:45"
            assert ups["np:s1"]["message"]["components"][0]["components"][0]["url"] == SESSIONS[0]["link"]
            # no moving play-head picture: the plain backdrop, attached in the same frame
            assert card["image"]["url"] == "attachment://backdrop.jpg"
            assert ups["np:s1"]["files"] == [{"name": "backdrop.jpg", "size": len(BACKDROP_BYTES), "content_type": "image/jpeg"}]
            assert ups["np:s1"]["_files"] == [BACKDROP_BYTES]
            assert "image" not in ups["np:s2"]["message"]["embeds"][0]       # no backdrop known: no picture
            for f in ups.values():
                assert not EMOJI.search(texts(f["message"])), texts(f["message"])
            assert [i["last_posted"] is not None for i in shared.items()] == [True, True, False]

            # 4. Push only on change: the same, or the same end give or take the clock, sends nothing
            fake.frames.clear()
            await poster.sync()
            box["ctx"]["sessions"][0]["ends_unix"] += 20
            await poster.sync()
            assert fake.frames == []
            # a pause is a real change: only that stream's message
            box["ctx"]["sessions"][0].update(is_paused=True, state_word="Paused")
            await poster.sync()
            assert [(f["t"], f["key"]) for f in fake.frames] == [("panel.update", "np:s1")]
            assert fake.frames[0]["message"]["embeds"][0]["author"]["name"] == "Paused"
            # a stream ends: its message goes; Server health changed too, but waits out its 5 minutes
            fake.frames.clear()
            box["ctx"] = ctx_with([box["ctx"]["sessions"][0]])
            await poster.sync()
            assert [(f["t"], f["key"]) for f in fake.frames] == [("panel.remove", "np:s2")]
            poster._health_at -= 301
            fake.frames.clear()
            await poster.sync()
            assert [(f["t"], f["key"]) for f in fake.frames] == [("panel.update", "health")]
            # nobody watching: one quiet message instead of the cards
            fake.frames.clear()
            box["ctx"] = ctx_with([])
            poster._health_at -= 301
            await poster.sync()
            kinds = sorted((f["t"], f["key"]) for f in fake.frames)
            assert kinds == [("panel.remove", "np:s1"), ("panel.update", "health"), ("panel.update", "np:idle")]

            # 5. Storage heads-ups only when Storage is on
            fake.frames.clear()
            alert = {"severity": "warn", "title": "sdb is running hot (57°C)", "text": "Check airflow and fans."}
            await poster.alert(alert)
            assert fake.frames == []
            await shared.set_item("storage", True)
            await poster.alert(alert)
            assert [f["t"] for f in fake.frames] == ["message.send"]
            assert fake.frames[0]["message"]["embeds"][0]["author"]["name"] == "Drive health"

            # 6. Slash commands and buttons, answered by Marquee
            box["ctx"] = ctx_with(SESSIONS)
            r = await fake.ask({"t": "command", "id": "c1", "name": "nowplaying", "options": {},
                                "user": {"id": "555", "is_admin": False}, "channel_id": "222"})
            assert r["ok"] and r["data"]["type"] == "message" and r["data"]["ephemeral"] is True
            assert len(r["data"]["message"]["embeds"]) == 2

            class E:
                def to_dict(self):
                    return {"title": "Storage", "image": {"url": "attachment://storage.png"}}

            async def fake_panel(app, kind, tid):
                return E(), None, {"attach_storage": True, "storage_render": {"storage": {}, "opts": {}}}

            monkeypatch.setattr("app.bot.panels.render_panel", fake_panel)
            monkeypatch.setattr("app.render.storage_image.render_storage_image", lambda s, o: b"\x89PNG-storage")
            r = await fake.ask({"t": "command", "id": "c2", "name": "storage", "options": {},
                                "user": {"id": "555", "is_admin": False}, "channel_id": "222"})
            assert r["ok"] and r["files"] == [{"name": "storage.png", "size": 12, "content_type": "image/png"}]
            assert r["_files"] == [b"\x89PNG-storage"]
            r = await fake.ask({"t": "command", "id": "c3", "name": "marquee_refresh", "options": {},
                                "user": {"id": "555", "is_admin": False}, "channel_id": "222"})
            assert r["data"]["message"]["content"] == "Only server admins can do that."
            r = await fake.ask({"t": "command", "id": "c4", "name": "marquee_panel",
                                "options": {"type": "server_status", "channel": "223"},
                                "user": {"id": "1", "is_admin": True}, "channel_id": "222"})
            assert "can't" not in r["data"]["message"]["content"].lower() or "general" in r["data"]["message"]["content"]
            words.append(r["data"]["message"]["content"])
            r = await fake.ask({"t": "component", "id": "c5", "custom_id": "marquee:btn:7",
                                "user": {"id": "1", "is_admin": True}, "channel_id": "222", "message_id": "m"})
            assert r["data"]["message"]["content"] == "That button doesn't do anything any more."
            for res in (r,):
                assert not EMOJI.search(json.dumps(res))

            # 7. A relay restart: reconnect, and push nothing that didn't change
            await shared.choose_channel("222")
            await poster.sync()
            fake.frames.clear()
            first = fake.connects
            await fake.ws.close(code=1011)
            await wait_for(lambda: fake.connects == first + 1 and relay.connected, "the reconnect")
            await asyncio.sleep(0.05)
            await poster.sync()
            assert [f for f in fake.frames if f["t"].startswith("panel.")] == []

            # 8. A notice from the relay reaches the console in Marquee's words
            await fake.ws.send_json({"t": "notice", "level": "warning", "code": "discord_slow",
                                     "message": "Discord asked Marquee to slow down."})
            await wait_for(lambda: notices, "the notice")
            words += [n[1] for n in notices]

            # 9. Remove from Discord (the Advanced button): unlink, forget everything, start again
            fake.linked = False                                            # a new link waits for the person
            v = await shared.forget()
            assert v["added"] is False and v["configured"] is False and v["channel"] is None
            assert any(f["t"] == "unlink" and f["leave_server"] and f["delete_messages"] for f in fake.frames)
            assert (await state.db.get_meta(SECRET_KEY)) == {} and poster.hashes == {}
            await wait_for(lambda: relay._task.done(), "the socket to end")
            assert len(notices) == 1                                       # our own unlink is no news
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()
        for w in words + [shared.meta.get("x", "")]:
            assert not BANNED.search(w), w

    asyncio.run(main())


def test_removed_in_discord_and_dead_credentials(monkeypatch):
    st = new_state()

    async def main():
        fake = FakeRelay()
        box = {"ctx": ctx_with([])}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        try:
            await shared.view()
            fake.linked = True
            relay._last_poll = 0.0
            await shared.view()
            await wait_for(lambda: relay.connected, "the socket")
            await shared.choose_channel("222")
            await shared.finish()
            # a server admin ran /marquee_unlink: revoked, then close 4003
            await fake.ws.send_json({"t": "revoked", "code": "unlinked_from_discord",
                                     "message": "A server admin disconnected this Marquee."})
            await fake.ws.close(code=4003)
            await wait_for(lambda: relay._task.done(), "the socket to end")
            assert notices == [("warn", "Someone removed Marquee in Discord. Add it again to keep posting.")]
            fake.linked = False
            v = await shared.view()
            assert v["added"] is False and v["setup_done"] is False and v["configured"] is True
            assert v["notice"] == "Someone removed Marquee in Discord. Add it again to keep posting."
            assert v["add_url"].endswith("/add/L1")                       # Add to Discord again

            # a credential the relay no longer takes (401 before the upgrade): stop, ask to add again
            await state.db.set_meta(SECRET_KEY, {"credential": CREDENTIAL, "guild": discord_relay._guild(GUILD)})
            await relay.load()
            fake.handshake_status = 401
            await relay.start()
            await wait_for(lambda: relay._task.done(), "the refused connect")
            assert (await state.db.get_meta(SECRET_KEY)) == {} and not relay.linked

            # an older protocol (400): stop for good and say to update Marquee
            await state.db.set_meta(SECRET_KEY, {"credential": CREDENTIAL})
            await relay.load()
            fake.handshake_status = 400
            await relay.start()
            await wait_for(lambda: relay._task.done(), "the refused connect")
            assert (await relay.status()) == (False, UPDATE)
            assert (await shared.view())["reason"] == UPDATE
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()
        for _, text in notices:
            assert not BANNED.search(text), text

    asyncio.run(main())


def test_the_relay_address_and_the_stand_in(monkeypatch):
    from app.discord_shared import NoRelay

    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    state = make_state()
    assert discord_relay.relay_url() == ""                       # 1.0.0: no shared bot, so no address
    assert isinstance(discord_relay.make_relay(state), NoRelay)  # and nothing is ever called
    monkeypatch.setenv("MARQUEE_RELAY_URL", "off")
    assert discord_relay.relay_url() == "" and isinstance(discord_relay.make_relay(state), NoRelay)
    monkeypatch.setenv("MARQUEE_RELAY_URL", "https://relay.example.com/")
    r = discord_relay.make_relay(state)
    assert isinstance(r, RelayClient) and r.url == "https://relay.example.com"
    assert r._ws_url() == "wss://relay.example.com/v1/connect?protocol=1&version=" + r.version
    for code, text in discord_relay.SENTENCES.items():
        assert not BANNED.search(text), (code, text)


async def linked_and_set_up(shared, relay, fake):
    await shared.view()
    fake.linked = True
    relay._last_poll = 0.0
    await shared.view()
    await wait_for(lambda: relay.connected, "the socket")
    await shared.choose_channel("222")
    await shared.finish()


def test_own_designs_post_only_on_real_changes(monkeypatch):
    """A design full of ticking tokens (bar, percent, position, temperatures, the embed's time)
    is frozen between real changes; {{np.ends_in}} is Discord's own live countdown."""
    from app.models import EmbedField, default_spec

    st = new_state()
    np_spec = default_spec("now_playing").model_dump()
    np_spec.update(np_card_body="{{np.bar}} {{np.percent}}% · {{np.position_h}}\nEnds {{np.ends_in}}",
                   show_timestamp=True, np_link_buttons=False)
    np_spec["buttons"] = [{"label": "Request", "style": "primary", "response_title": "Requests",
                           "response": "Ask in #requests.", "row": 1}]
    hs_spec = default_spec("server_status").model_dump()
    hs_spec.update(description="{{server.sentence}} Drives at {{health.temps}}.", show_timestamp=True)
    st.db.templates = {
        5: {"id": 5, "name": "Mine", "type": "now_playing", "spec": np_spec, "updated_at": "2026-11-28T20:00:00"},
        6: {"id": 6, "name": "Stats", "type": "server_status", "spec": hs_spec, "updated_at": "2026-11-28T20:00:00"},
        7: {"id": 7, "name": "Disk", "type": "storage", "spec": default_spec("storage").model_dump(),
            "updated_at": "2026-11-28T20:00:00"},
    }

    async def main():
        fake = FakeRelay()
        live = dict(SESSIONS[0], percent=10, position_h="0:12:00", bar="█░░░░░░░░░")
        ctx = ctx_with([live])
        ctx["health"] = {"temps": "sda 41°C", "short": "md0 · 4 of 4 · 41°C", "status": ""}
        box = {"ctx": ctx}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        try:
            # choosing designs: only one made for that item, and Storage keeps Marquee's look
            assert (await shared.set_design("now_playing", 5))["items"][0]["design"] == 5
            await shared.set_design("server_health", 6)
            for key, tid, code in (("now_playing", 7, "design"), ("now_playing", 99, "design"), ("storage", 7, "item")):
                try:
                    await shared.set_design(key, tid)
                    raise AssertionError("should refuse")
                except Exception as exc:  # noqa: BLE001
                    assert getattr(exc, "code", "") == code, (key, tid, exc)
            await linked_and_set_up(shared, relay, fake)
            await shared.set_item("now_playing", True)
            await shared.set_item("server_health", True)
            fake.frames.clear()
            await poster.sync()
            ups = {f["key"]: f["message"] for f in fake.frames if f["t"] == "panel.update"}
            card = ups["np:s1"]["embeds"][0]
            assert "10% · 0:12:00" in card["description"] and "Ends <t:1764370000:R>" in card["description"]
            assert "Drives at sda 41°C." in ups["health"]["embeds"][0]["description"]
            button = ups["np:s1"]["components"][0]["components"][0]
            assert button["label"] == "Request" and button["custom_id"].startswith("marquee:")

            # the stream plays on: bar, percent, position, temperatures and times tick... nothing is sent
            fake.frames.clear()
            for minute in range(1, 6):
                s = box["ctx"]["sessions"][0]
                s.update(percent=10 + minute, position_h=f"0:{12 + minute}:00", bar="██░░░░░░░░")
                box["ctx"]["health"]["temps"] = f"sda {41 + minute}°C"
                box["ctx"]["health"]["short"] = f"md0 · 4 of 4 · {41 + minute}°C"
                await poster.sync()
            assert fake.frames == []

            # a real change (pause) re-renders that card, with the values of that moment
            box["ctx"]["sessions"][0].update(is_paused=True, state_word="Paused", ends_in="")
            await poster.sync()
            assert [(f["t"], f["key"]) for f in fake.frames] == [("panel.update", "np:s1")]
            assert "15% · 0:17:00" in fake.frames[0]["message"]["embeds"][0]["description"]

            # editing the design in the designer is a real change too (saving it unchanged isn't)
            fake.frames.clear()
            st.db.templates[5] = {**st.db.templates[5], "updated_at": "2026-11-28T21:00:00"}
            await poster.sync()
            assert fake.frames == []
            st.db.templates[5] = {**st.db.templates[5], "spec": {**np_spec, "footer_text": "Movie night at home"},
                                  "updated_at": "2026-11-28T21:05:00"}
            await poster.sync()
            assert [(f["t"], f["key"]) for f in fake.frames] == [("panel.update", "np:s1")]

            # back to the built-in design
            assert (await shared.set_design("now_playing", None))["items"][0]["design"] is None

            # the design's button is answered through the relay, privately
            r = await fake.ask({"t": "component", "id": "b1", "custom_id": button["custom_id"],
                                "user": {"id": "1", "is_admin": False}, "channel_id": "222", "message_id": "m"})
            emb = r["data"]["message"]["embeds"][0]
            assert r["ok"] and r["data"]["ephemeral"] is True and emb["title"] == "Requests"
            assert emb["description"] == "Ask in #requests."
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_pushing_gently_debounce_gap_slow_down_and_lost_requests(monkeypatch):
    """The protocol's section 7: wait 2 s after a change, never edit one message sooner than the relay's
    minimum, after rate_limited send only the latest, and resend a request with no answer in 30 s."""
    from app import discord_shared_post as post

    st = new_state()

    async def main():
        fake = FakeRelay()
        fake.min_edit_ms = 300
        box = {"ctx": ctx_with([dict(SESSIONS[0])])}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        try:
            await linked_and_set_up(shared, relay, fake)
            await shared.set_item("now_playing", True)
            assert relay.min_edit_seconds == 0.3

            def updates():
                return [f for f in fake.frames if f["t"] == "panel.update"]

            # the edit gap: a change right after a post waits, it isn't sent to wait at the relay
            fake.frames.clear()
            await poster.sync()
            assert len(updates()) == 1
            box["ctx"]["sessions"][0].update(is_paused=True, state_word="Paused")
            await poster.sync()
            assert len(updates()) == 1                                  # too soon: held here, not there
            await asyncio.sleep(0.6)
            await poster.sync()
            assert len(updates()) == 2 and updates()[1]["message"]["embeds"][0]["author"]["name"] == "Paused"

            # rate_limited: nothing shown as a problem, and only the latest goes after the wait
            fake.frames.clear()
            await asyncio.sleep(0.6)
            fake.limit_next = 300
            box["ctx"]["sessions"][0].update(is_paused=False, state_word="Now playing")
            await poster.sync()
            assert len(updates()) == 1 and shared.items()[0]["last_error"] == ""
            box["ctx"]["sessions"][0]["headline"] = "Alice is watching The Film (again)"
            await poster.sync()
            assert len(updates()) == 1                                  # still inside the wait
            await asyncio.sleep(0.4)
            await poster.sync()
            assert len(updates()) == 2 and updates()[1]["message"]["embeds"][0]["title"].endswith("(again)")

            # a request with no answer is treated as lost, and the latest is sent again
            fake.frames.clear()
            await asyncio.sleep(0.6)
            relay.request_timeout = 0.2
            fake.drop_next = 1
            box["ctx"]["sessions"][0]["headline"] = "Alice is watching The Film (lost)"
            await poster.sync()
            await asyncio.sleep(0.4)
            await poster.sync()
            assert [u["message"]["embeds"][0]["title"] for u in updates()] == ["Alice is watching The Film (lost)"] * 2
            relay.request_timeout = 30.0

            # debounce: a burst of changes becomes one update with the last state
            monkeypatch.setattr(post, "DEBOUNCE", 0.2)
            monkeypatch.setattr(post, "CHECK_SECONDS", 60)
            await asyncio.sleep(0.6)
            fake.frames.clear()
            poster.start()
            for i in range(5):
                box["ctx"]["sessions"][0]["headline"] = f"Alice is watching part {i}"
                poster.kick()
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.6)
            assert [u["message"]["embeds"][0]["title"] for u in updates()] == ["Alice is watching part 4"]

            # the relay's notices, in Marquee's words; "removed" sends the page back to Add to Discord
            fake.linked = False                                         # nobody has added it again yet
            fake.bot_in = False
            for code in ("paused", "bad_request", "removed_from_server"):
                await fake.ws.send_json({"t": "notice", "level": "warning", "code": code, "message": "x"})
            await wait_for(lambda: len(notices) == 3, "the notices")
            assert [n[1] for n in notices] == [
                "Discord turned down too many of Marquee's messages, so posting waits a few minutes.",
                "Marquee sent the Discord service something it couldn't read. Update Marquee if this keeps happening.",
                "Marquee is no longer in your Discord server. Add it again."]
            v = await shared.view()
            assert v["added"] is False and v["notice"] == "Marquee is no longer in your Discord server. Add it again."
            assert v["add_url"].endswith("/add/L1")                    # Add to Discord puts it back
            # the person adds it again: a new credential, and the old socket's close doesn't wipe it
            fake.linked = True
            relay._last_poll = 0.0
            first = fake.connects
            await shared.view()
            await wait_for(lambda: fake.connects == first + 1 and relay.connected, "the reconnect")
            assert (await state.db.get_meta(SECRET_KEY))["credential"] == CREDENTIAL
            for _, text in notices:
                assert not BANNED.search(text), text
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_messages_the_relay_forgot_are_deleted_before_posting_again(monkeypatch):
    """After the bot is added again (a new link), the relay doesn't know the old messages: Marquee
    deletes them by id, so the channel never ends up with the old card and a new one."""
    st = new_state()

    async def main():
        fake = FakeRelay()
        box = {"ctx": ctx_with([dict(SESSIONS[0])])}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        try:
            await linked_and_set_up(shared, relay, fake)
            await shared.set_item("now_playing", True)
            await poster.sync()
            assert poster.slots["np:s1"]["m"] == "m-np:s1" and poster.slots["np:s1"]["c"] == "222"
            fake.frames.clear()
            fake.slots.clear()                                       # a new link: the relay knows none of them
            first = fake.connects
            await fake.ws.close(code=1000)
            await wait_for(lambda: fake.connects == first + 1 and relay.connected, "the reconnect")
            await wait_for(lambda: any(f["t"] == "message.delete" for f in fake.frames), "the clean-up")
            dels = [(f["channel_id"], f["message_id"]) for f in fake.frames if f["t"] == "message.delete"]
            assert dels == [("222", "m-np:s1")]
            await poster.sync()                                      # then a fresh card
            assert [(f["t"], f["key"]) for f in fake.frames if f["t"].startswith("panel.")] == [("panel.update", "np:s1")]
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_clear_through_the_relay_then_post_fresh(monkeypatch):
    st = new_state()

    async def main():
        fake = FakeRelay()
        box = {"ctx": ctx_with(SESSIONS)}
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        try:
            await linked_and_set_up(shared, relay, fake)
            await shared.set_item("now_playing", True)
            await shared.set_item("server_health", True)
            await poster.sync()
            fake.slots["np:left-over"] = "222"                     # one the relay has but Marquee forgot
            assert (await shared.test()) == {"ok": True}            # a one-off: the test message
            fake.frames.clear()
            v = await shared.clear_messages()
            # one messages.clear: every slot, plus the bot's test message (a one-off) from setup
            assert [f["t"] for f in fake.frames] == ["messages.clear"] and fake.slots == {}
            assert v["cleared"] == 5 and poster.slots == {} and not any(i["on"] for i in v["items"])
            assert relay.connected and v["added"] is True              # the bot and the link stay
            # a big backlog: the client keeps calling while "more" (40 at a time)
            fake.backlog, fake.cleared_calls = 87, 0
            v = await shared.clear_messages()
            assert v["cleared"] == 87 and v["more"] is False and fake.cleared_calls == 3
            fake.frames.clear()
            await poster.sync()
            assert fake.frames == []                                    # nothing comes back on its own
            await shared.set_item("now_playing", True)                  # turned on again: posted fresh
            await poster.sync()
            assert sorted(f["key"] for f in fake.frames if f["t"] == "panel.update") == ["np:s1", "np:s2"]
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_remove_says_left_only_when_it_did(monkeypatch):
    """Remove (unlink) without a live socket goes over HTTP. Unreachable: the credential is kept so
    it can be tried again. A link that had already ended: "already_gone". Otherwise "left"."""
    st = new_state()

    async def main():
        fake = FakeRelay()
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, {"ctx": ctx_with([])}, st)
        try:
            async def linked():
                await state.db.set_meta(SECRET_KEY, {"credential": CREDENTIAL, "guild": discord_relay._guild(GUILD)})
                await relay.load()

            await linked()
            assert (await relay.leave(GUILD["id"])) == "left" and fake.unlinked
            assert (await state.db.get_meta(SECRET_KEY)) == {}
            await linked()
            fake.unlink_status = 401
            assert (await relay.leave(GUILD["id"])) == "already_gone"
            await linked()
            port_less = RelayClient(state, "http://127.0.0.1:9", version="1.0.0")   # nothing listens there
            await port_less.load()
            try:
                await port_less.leave(GUILD["id"])
                raise AssertionError("should not say it left")
            except discord_relay.RelayDown:
                pass
            assert (await state.db.get_meta(SECRET_KEY))["credential"] == CREDENTIAL   # kept: try again
            await port_less.stop()
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_shared_mode_keeps_the_jellyfin_address_out_of_discord(monkeypatch):
    """The user's privacy ask: in shared mode no Discord message shows the Jellyfin server's address.
    Pictures go as files; the Jellyfin link only when turned on (Advanced); nothing else carries it."""
    from app.jellyfin.client import JellyfinClient

    PUB = "https://media.example.com"
    POSTER = b"\x89PNG-poster"

    class JF(JellyfinClient):
        async def fetch_url_bytes(self, url, max_bytes=4 * 1024 * 1024):
            return (POSTER, "image/png") if self.owns_url(url) else None

        async def fetch_image_bytes(self, *a, **k):
            return None

    st = new_state()

    async def main():
        fake = FakeRelay()
        s = dict(SESSIONS[0], poster=f"{PUB}/Items/i1/Images/Primary?tag=t&maxHeight=480&quality=90",
                 link=f"{PUB}/web/#/details?id=i1", _bd_id="",
                 links_short=f"[Jellyfin]({PUB}/web/#/details?id=i1) · [TMDb](https://www.themoviedb.org/movie/1)"
                             f" · [IMDb](https://www.imdb.com/title/tt1)")
        box = {"ctx": ctx_with([s])}
        box["ctx"]["server"]["public_url"] = PUB
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, box, st)
        jf = JF()
        jf.configure(internal_url="http://jellyfin:8096", public_url=PUB, api_key="k")
        state.jellyfin = jf
        try:
            assert (await shared.view())["jellyfin_link"] is False            # off unless chosen
            await linked_and_set_up(shared, relay, fake)
            await shared.set_item("now_playing", True)
            fake.frames.clear()
            await poster.sync()
            up = [f for f in fake.frames if f["t"] == "panel.update"][-1]
            dumped = json.dumps(up["message"])
            assert "media.example.com" not in dumped and "jellyfin:8096" not in dumped, dumped
            card = up["message"]["embeds"][0]
            assert card["thumbnail"]["url"] == "attachment://jf1.png"          # the poster, as a file
            assert up["files"][0]["name"] == "jf1.png" and up["_files"][0] == POSTER
            assert "url" not in card and "components" not in up["message"]   # no Jellyfin link, no button
            assert "[TMDb](https://www.themoviedb.org/movie/1)" in card["description"]   # other links stay
            assert "[IMDb](https://www.imdb.com/title/tt1)" in card["description"] and "Jellyfin](" not in card["description"]

            # the person turns the Jellyfin link on in Advanced: re-posted with it; pictures stay files
            assert (await shared.set_jellyfin_link(True)) == {"ok": True, "jellyfin_link": True}
            fake.frames.clear()
            await poster.sync()
            up2 = [f for f in fake.frames if f["t"] == "panel.update"][-1]
            card2 = up2["message"]["embeds"][0]
            assert card2["url"] == s["link"] and f"[Jellyfin]({PUB}" in card2["description"]
            assert up2["message"]["components"][0]["components"][0]["url"] == s["link"]
            assert card2["thumbnail"]["url"] == "attachment://jf1.png" and "/Images/" not in json.dumps(up2["message"])

            # replies to slash commands are kept private the same way
            await shared.set_jellyfin_link(False)
            r = await fake.ask({"t": "command", "id": "p1", "name": "nowplaying", "options": {},
                                "user": {"id": "5", "is_admin": False}, "channel_id": "222"})
            seen = json.dumps({k: v for k, v in r.items() if k != "_files"})
            assert r["ok"] and "media.example.com" not in seen and "jellyfin:8096" not in seen, seen
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())


def test_the_last_check_catches_an_address_anywhere():
    from app.discord_shared_post import _scrub
    from app.jellyfin.client import JellyfinClient

    jf = JellyfinClient()
    jf.configure(internal_url="http://192.168.1.50:8096", public_url="https://media.example.com/jf", api_key="k")
    msg = {"content": "Watch at https://media.example.com/jf/web/ now", "embeds": [{
        "author": {"name": "x", "url": "https://media.example.com/jf/web/#/home"},
        "footer": {"text": "from http://192.168.1.50:8096/web", "icon_url": "http://192.168.1.50:8096/Users/u/Images/Primary"},
        "fields": [{"name": "Where", "value": "<https://media.example.com/jf/web>"}],
        "description": "[TMDb](https://www.themoviedb.org/movie/1)"}]}
    out = _scrub(msg, jf, allow=False)
    text = json.dumps(out)
    assert "media.example.com" not in text and "192.168.1.50" not in text, text
    assert "https://www.themoviedb.org/movie/1" in text
    assert jf.owns_url("https://MEDIA.example.com/x") and not jf.owns_url("https://www.themoviedb.org/")


def test_opening_the_page_makes_no_link_until_someone_is_about_to_add(monkeypatch):
    """Not linked: availability comes from the relay's read-only /health (at most once a minute). An
    "Add to Discord" link session is made only on the shared bot's Add step, not in own-bot mode."""
    import test_setup_api as sa

    st = sa.make_state(token=sa.GOOD_TOKEN)          # an existing own bot: mode "own"
    asyncio.run(st.load_identity())
    asyncio.run(st.load_discord())

    async def main():
        fake = FakeRelay()
        runner, state, relay, shared, poster, notices = await setup(monkeypatch, fake, {"ctx": ctx_with([])}, st)
        try:
            for _ in range(5):
                v = await shared.view()
            assert v["available"] is True and v["mode"] == "own" and v["add_url"] == ""
            assert getattr(fake, "starts", 0) == 0 and fake.health_asks == 1      # one health check, no link
            await shared.set_mode("shared")                                         # now the Add step
            v = await shared.view()
            assert v["add_url"].endswith("/add/L1") and fake.starts == 1
            await shared.view()
            assert fake.starts == 1                                                 # reused, not remade
        finally:
            await poster.stop()
            await relay.stop()
            await runner.cleanup()

    asyncio.run(main())
