"""The console's simple Discord page: /api/discord/shared (the shared Marquee bot).

The shared bot is off in 1.0.0 (everyone runs their own bot: /api/discord/own,
tests/test_discord_own.py); its code stays for development behind MARQUEE_RELAY_URL.
These drive it through a fake relay: down or up, added to a server or not, channels
Marquee can or can't post in. Without a relay (NoRelay) these calls say not available.
"""
import asyncio
import json
import re

import pytest

from app import discord_shared
from app.discord_shared import DOWN, NOT_YET, TEST_TEXT, RelayDown, SharedDiscord

from test_setup_api import make_client, make_state  # shared fakes (tests/ is on the path)

BANNED = re.compile(r"token|embed|panel|template|permission|intent|server id|guild", re.I)
SERVER = {"id": "123456789012345678", "name": "Home Media", "icon": "https://cdn.discordapp.com/icons/1/a.png"}


def chan(cid, name, category="Text channels", pos=0, **can):
    rights = {"view": True, "send": True, "links": True, "attach": True}
    rights.update(can)
    return {"id": cid, "name": name, "category": category, "position": pos, **rights}


class FakeRelay(discord_shared.Relay):
    def __init__(self):
        self.up = True
        self.added = None
        self.list = [chan("789", "general", pos=0, send=False), chan("456", "marquee", pos=1),
                     chan("555", "pictures-off", pos=2, links=False, attach=False)]
        self.sent = []
        self.left = []
        self.fail_send = False

    async def status(self):
        return (True, "") if self.up else (False, DOWN)

    def add_url(self, marquee_id):
        return f"https://discord.com/oauth2/authorize?client_id=1&state={marquee_id}"

    async def server(self, marquee_id):
        if not self.up:
            raise RelayDown(DOWN)
        return self.added

    async def channels(self, server_id, fresh=False):
        self.fresh_asks = getattr(self, "fresh_asks", 0) + bool(fresh)
        if not self.up:
            raise RelayDown(DOWN)
        assert server_id == self.added["id"]
        return list(reversed(self.list))            # Marquee puts them in Discord's order itself

    async def send(self, channel_id, message):
        if self.fail_send:
            raise RelayDown("Discord didn't take the message. Try again in a moment.")
        self.sent.append((channel_id, message))
        return "m1"

    async def leave(self, server_id):
        if not self.up:
            raise RelayDown(DOWN)
        self.left.append(server_id)
        self.added = None                           # the service takes the bot out
        return "left"

    live = None                                     # slot keys the service has up

    async def panels(self):
        if not self.up:
            raise RelayDown(DOWN)
        return sorted(self.live or [])

    async def panel_remove(self, key):
        self.live = set(self.live or []) - {key}
        return {"deleted": True}

    oneoffs = 0                                     # the bot's test message and heads-ups up there
    clear_plan = None                               # [(deleted, more, skipped)...] to play back
    old_relay = False                               # a relay without messages.clear

    async def clear_messages(self):
        if not self.up:
            raise RelayDown(DOWN)
        if self.old_relay:
            from app.discord_relay import RelayError
            raise RelayError("bad_request")
        if self.clear_plan:
            n, more, skipped = self.clear_plan.pop(0)
            return {"deleted": n, "more": more, "skipped": skipped}
        n = len(self.live or []) + self.oneoffs
        self.live, self.oneoffs = set(), 0
        return {"deleted": n, "more": False, "skipped": []}


@pytest.fixture
def page():
    state = make_state()
    asyncio.run(state.load_identity())
    relay = FakeRelay()
    state.shared_discord = SharedDiscord(state, relay)
    client = make_client(state)
    words = []

    def call(method, path, json_body=None, status=200):
        r = client.request(method, "/api/discord/shared" + path, json=json_body)
        assert r.status_code == status, (method, path, r.status_code, r.text)
        body = r.json()
        collect(body)
        return body

    def collect(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("reason", "fix", "error", "detail", "last_error") and isinstance(v, str):
                    words.append(v)
                else:
                    collect(v)
        elif isinstance(obj, list):
            for v in obj:
                collect(v)

    yield state, relay, call, words
    for w in words:                                  # every sentence shown to people stays plain
        assert not BANNED.search(w), w


def test_without_the_service_the_shared_calls_say_not_available():
    state = make_state()
    asyncio.run(state.load_identity())
    client = make_client(state)                      # the built-in stand-in, NoRelay (1.0.0)
    assert client.get("/api/discord/shared").json() == {"available": False, "configured": False, "mode": "own"}
    r = client.get("/api/discord/shared/channels")
    assert r.status_code == 503 and r.json()["code"] == "unavailable" and r.json()["error"] == NOT_YET
    assert client.post("/api/discord/shared/test").status_code == 503


def test_add_choose_a_channel_test_and_finish(page):
    state, relay, call, _ = page
    v = call("GET", "")
    assert v["available"] is True and v["added"] is False and v["server"] is None and v["channel"] is None
    assert v["configured"] is False and v["setup_done"] is False and v["mode"] == "shared"
    assert v["add_url"].endswith("state=" + state.identity["id"])
    assert [(i["key"], i["on"], i["last_posted"], i["last_error"]) for i in v["items"]] == [
        ("now_playing", False, None, ""), ("server_health", False, None, ""), ("storage", False, None, "")]
    assert call("GET", "/channels", status=409)["code"] == "not_added"

    relay.added = SERVER                             # the person picked their server on Discord's own screen
    v = call("GET", "")
    assert v["added"] is True and v["server"] == SERVER and v["configured"] is True

    chans = call("GET", "/channels")["channels"]
    assert [c["name"] for c in chans] == ["general", "marquee", "pictures-off"]        # Discord's order
    general, marquee, pictures = chans
    assert general == {"id": "789", "name": "general", "category": "Text channels", "can_post": False,
                       "reason": "Marquee can't post in #general yet.",
                       "fix": "In Discord, right-click #general, choose Edit Channel, and let Marquee send messages."}
    assert marquee["can_post"] is True and marquee["reason"] == marquee["fix"] == ""
    assert pictures["can_post"] is False and pictures["fix"].endswith("let Marquee show links and attach files.")

    # a channel it can't post in is a normal answer, and the test message says what to do
    ch = call("POST", "/channel", {"channel_id": "789"})
    assert ch["can_post"] is False and ch["name"] == "general"
    t = call("POST", "/test", status=409)
    assert t["code"] == "cant_post" and t["error"] == general["fix"] and relay.sent == []
    assert call("POST", "/channel", {"channel_id": "nope"}, status=404)["code"] == "channel"

    ch = call("POST", "/channel", {"channel_id": "456"})
    assert ch == {"id": "456", "name": "marquee", "can_post": True, "reason": "", "fix": ""}
    assert call("POST", "/test") == {"ok": True}
    assert relay.sent == [("456", {"content": TEST_TEXT})]
    relay.fail_send = True
    assert call("POST", "/test", status=502)["code"] == "send"

    items = call("POST", "/items", {"key": "now_playing", "on": True})["items"]
    assert [i["on"] for i in items] == [True, False, False]
    call("POST", "/items", {"key": "server_health", "on": True})
    assert call("POST", "/items", {"key": "nope", "on": True}, status=400)["code"] == "item"
    assert call("POST", "/items", {"key": "storage"}, status=400)["code"] == "on"

    v = call("POST", "/finish")
    assert v["setup_done"] is True and v["channel"]["name"] == "marquee"
    assert [i["on"] for i in v["items"]] == [True, True, False]

    # it's all kept: a fresh start reads the same choices back
    again = SharedDiscord(state, relay)
    v2 = asyncio.run(again.view())
    assert v2["setup_done"] is True and v2["channel"]["id"] == "456" and v2["server"] == SERVER


def test_finish_needs_a_channel(page):
    _, relay, call, _ = page
    relay.added = SERVER
    assert call("POST", "/finish", status=409)["code"] == "channel"


def test_a_channel_that_changes_or_goes_away_shows_on_the_page(page):
    _, relay, call, _ = page
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    relay.list[1] = chan("456", "marquee", pos=1, send=False)       # someone took sending away
    discord_shared.CHANNELS_FRESH, keep = 0.0, discord_shared.CHANNELS_FRESH
    try:
        ch = call("GET", "")["channel"]
        assert ch["can_post"] is False and ch["reason"] == "Marquee can't post in #marquee yet."
        relay.list.pop(1)                                            # the channel was deleted
        ch = call("GET", "")["channel"]
        assert ch["can_post"] is False and "isn't in your Discord server any more" in ch["reason"]
        assert ch["fix"] == "Choose another channel for Marquee."
    finally:
        discord_shared.CHANNELS_FRESH = keep


def test_an_outage_keeps_the_everyday_page_with_a_notice(page):
    _, relay, call, _ = page
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    call("POST", "/items", {"key": "storage", "on": True})
    call("POST", "/finish")
    relay.up = False
    v = call("GET", "")
    assert v["available"] is False and v["reason"] == DOWN and v["configured"] is True
    assert v["server"] == SERVER and v["channel"]["name"] == "marquee" and v["channel"]["can_post"] is True
    assert v["add_url"] == "" and v["items"][2]["on"] is True and v["setup_done"] is True
    assert call("GET", "/channels", status=503)["error"] == DOWN


def test_taken_out_of_discord_starts_the_steps_again(page):
    _, relay, call, _ = page
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    call("POST", "/finish")
    relay.added = None                                              # someone removed the bot in Discord
    v = call("GET", "")
    assert v["added"] is False and v["server"] is None and v["channel"] is None and v["setup_done"] is False
    assert v["configured"] is True


def test_own_bot_instead_and_remove_from_discord(page):
    _, relay, call, _ = page
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    call("POST", "/items", {"key": "now_playing", "on": True})
    assert call("POST", "/mode", {"mode": "own"})["mode"] == "own"
    assert call("POST", "/mode", {"mode": "both"}, status=400)["code"] == "mode"
    assert call("POST", "/mode", {"mode": "shared"})["mode"] == "shared"
    v = call("DELETE", "")
    assert relay.left == [SERVER["id"]]
    for v in (v, call("GET", "")):
        assert v["added"] is False and v["channel"] is None and v["configured"] is False and v["setup_done"] is False
        assert [i["on"] for i in v["items"]] == [False, False, False] and v["available"] is True


def test_a_broken_service_client_never_breaks_the_page(page):
    state, relay, call, _ = page

    async def boom(marquee_id):
        raise RuntimeError("socket closed")

    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    relay.server = boom
    v = call("GET", "")
    assert v["available"] is False and v["reason"] == DOWN and v["channel"]["name"] == "marquee"


def test_the_calls_are_behind_the_sign_in():
    from starlette.testclient import TestClient

    from app.main import create_app
    from test_setup_api import PASSWORD

    state = make_state()
    asyncio.run(state.load_identity())
    asyncio.run(state.set_password(PASSWORD))
    app = create_app()
    app.state.marquee = state
    anon = TestClient(app, base_url="http://192.168.1.50:8099")
    for method, path in (("GET", ""), ("GET", "/channels"), ("POST", "/channel"), ("POST", "/test"),
                         ("POST", "/items"), ("POST", "/finish"), ("POST", "/mode"), ("DELETE", "")):
        assert anon.request(method, "/api/discord/shared" + path).status_code == 401, (method, path)
    assert json.dumps(state.shared_discord.meta if getattr(state, "shared_discord", None) else {}) == "{}"


def test_one_bot_posts_at_a_time(monkeypatch):
    """Finishing the shared bot's setup puts your own bot on standby (token kept); switching back restarts it."""
    import test_setup_api as sa
    from app.bot import runner as botrunner

    sa.FakeBot.instances = []
    monkeypatch.setattr("app.bot.client.MarqueeBot", sa.FakeBot)
    monkeypatch.setattr("app.bot.scheduler.PanelScheduler", sa.FakeScheduler)
    monkeypatch.setattr(botrunner, "TRANSPORT", sa.discord_transport())

    state = make_state(token=sa.GOOD_TOKEN)
    asyncio.run(state.load_identity())
    asyncio.run(state.load_discord())

    async def main():
        relay = FakeRelay()
        shared = SharedDiscord(state, relay)
        state.shared_discord = shared
        await state.bot_runner.apply()
        own = sa.FakeBot.instances[-1]
        await asyncio.sleep(0.05)
        assert state.bot_runner.status()["state"] == "online"

        assert shared.mode == "own"                                       # a token is saved: it stays yours
        await shared.set_mode("shared")                                  # the person chooses the shared bot
        assert state.bot_runner.status()["state"] == "online"           # not set up yet: yours keeps posting
        relay.added = SERVER
        await shared.choose_channel("456")
        assert state.bot_runner.status()["state"] == "online"
        await shared.finish()
        assert own.closed and state.bot_runner.status()["state"] == "standby"
        assert state.scheduler is None or not state.scheduler.running
        assert state.discord_token == sa.GOOD_TOKEN                      # the token stays saved
        assert not BANNED.search(state.bot_runner.status()["error"])

        await shared.set_mode("own")                                     # "Use your own bot instead"
        await asyncio.sleep(0.05)
        back = sa.FakeBot.instances[-1]
        assert back is not own and not back.closed and state.bot_runner.status()["state"] == "online"

        await shared.set_mode("shared")
        assert back.closed and state.bot_runner.status()["state"] == "standby"

        relay.added = None                                               # the shared bot was taken out in Discord
        await shared.view()
        await asyncio.sleep(0.05)
        assert state.bot_runner.status()["state"] == "online"
        await state.bot_runner.stop()

    asyncio.run(main())


def test_an_existing_own_bot_stays_the_default():
    """Updating Marquee never moves a working own bot: with a token saved and no choice made, the mode
    is "own". Without a relay (1.0.0) it is always "own". With a dev relay, a new install (no token)
    starts on the shared bot. Choosing is explicit and kept."""
    import test_setup_api as sa

    with_token = make_state(token=sa.GOOD_TOKEN)
    asyncio.run(with_token.load_discord())
    sd = SharedDiscord(with_token)
    assert asyncio.run(sd.view()) == {"available": False, "configured": False, "mode": "own"}
    fresh = make_state()
    assert asyncio.run(SharedDiscord(fresh).view())["mode"] == "own"           # no relay: own
    assert SharedDiscord(make_state(), FakeRelay()).mode == "shared"           # dev relay, no token

    # choosing the shared bot with a token saved is kept, and so is the choice made at Finish
    relay = FakeRelay()
    relay.added = SERVER
    sd = SharedDiscord(with_token, relay)
    asyncio.run(sd.set_mode("shared"))
    assert sd.mode == "shared" and sd.meta["mode"] == "shared"
    plain = make_state()
    asyncio.run(plain.load_identity())
    sd2 = SharedDiscord(plain, relay)
    asyncio.run(sd2.choose_channel("456"))
    asyncio.run(sd2.finish())
    assert sd2.meta["mode"] == "shared"                     # saved: adding a token later doesn't flip it


def test_clear_marquees_messages_keeps_the_bot_and_the_link(page):
    """ "Clear Marquee's messages": its live messages come down and every item turns off, so nothing
    comes back; the bot and the link stay. "Remove Marquee from your Discord" unlinks instead."""
    _, relay, call, _ = page
    assert call("POST", "/clear", status=409)["code"] == "not_added"
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    for key in ("now_playing", "server_health", "storage"):
        call("POST", "/items", {"key": key, "on": True})
    call("POST", "/finish")
    relay.live = {"np:s1", "np:s2", "health"}
    relay.oneoffs = 2                                               # the test message and a heads-up
    v = call("POST", "/clear")
    assert v["cleared"] == 5 and relay.live == set() and relay.oneoffs == 0 and v["more"] is False
    assert v["result"] == "Marquee took its messages down. Turn something on to post again."
    assert [i["on"] for i in v["items"]] == [False, False, False]
    assert v["added"] is True and v["setup_done"] is True and v["channel"]["id"] == "456" and relay.left == []
    again = call("POST", "/clear")
    assert again["cleared"] == 0 and again["result"] == "Marquee had no messages up in your Discord server."
    relay.up = False
    assert call("POST", "/clear", status=503)["code"] == "unavailable"
    # Remove, when the service can't be reached: refused, and nothing is forgotten
    down = call("DELETE", "", status=503)
    assert down["code"] == "unavailable"
    assert down["error"] == "Marquee can't reach Discord right now, so it couldn't leave. Try again in a moment."
    assert relay.left == [] and state_server(page) == SERVER["id"]
    relay.up = True
    gone = call("DELETE", "")
    assert relay.left == [SERVER["id"]] and gone["added"] is False and gone["left"] is True
    assert gone["result"] == "Marquee left your Discord server and took its messages down."


def state_server(page):
    state = page[0]
    return ((state.shared_discord.meta or {}).get("server") or {}).get("id")


def test_clear_says_when_some_are_left(page):
    """More than the relay deletes in one go, a channel it couldn't look in, and an older relay."""
    _, relay, call, _ = page
    relay.added = SERVER
    call("POST", "/channel", {"channel_id": "456"})
    call("POST", "/finish")
    # still more after the client's ten calls (it loops; see test_discord_relay)
    relay.clear_plan = [(400, True, [])]
    v = call("POST", "/clear")
    assert v["cleared"] == 400 and v["more"] is True
    assert v["result"] == "Marquee took 400 of its messages down. Press Clear again for the rest."
    relay.clear_plan = [(3, False, [{"channel_id": "789", "code": "missing_access", "message": "x"}])]
    v = call("POST", "/clear")
    assert v["result"] == ("Marquee took its messages down, but it couldn't look in every channel it used, "
                           "so a few may still be there.")
    # a relay without messages.clear: each live message one by one
    relay.old_relay, relay.live = True, {"np:s1", "health"}
    v = call("POST", "/clear")
    assert v["cleared"] == 2 and relay.live == set()


def test_shared_previews_show_what_discord_really_gets(monkeypatch):
    """POST /api/preview with "shared": true leaves the Jellyfin link out when it's off (as the shared
    bot does) and keeps the pictures; without "shared" (the designer) nothing changes."""
    import json as _json

    from app.jellyfin.client import JellyfinClient
    from app.models import default_spec

    PUB = "https://media.example.com"
    session = {"session_id": "s1", "id": "i1", "headline": "Alice is watching The Film", "subtitle": "2019",
               "playback_line": "TV · Direct play", "state_word": "Now playing", "card_footer": "Jellyfin",
               "link": f"{PUB}/web/#/details?id=i1", "link_label": "Jellyfin",
               "poster": f"{PUB}/Items/i1/Images/Primary?tag=t", "percent": 10,
               "links_short": f"[Jellyfin]({PUB}/web/#/details?id=i1) · [TMDb](https://www.themoviedb.org/movie/1)"}
    ctx = {"server": {"name": "Home", "stream_count": 1, "state": "ok", "verdict": "Home is healthy.",
                      "sentence": "1 person is watching."},
           "library": {}, "storage": {}, "sessions": [session], "last": {"sentence": ""}, "stats": {}}

    async def fake_ctx(app, force=False):
        return ctx

    monkeypatch.setattr("app.web.api.build_context", fake_ctx)
    state = make_state()
    jf = JellyfinClient()
    jf.configure(internal_url="http://jellyfin:8096", public_url=PUB, api_key="k")
    state.jellyfin = jf
    state.shared_discord = SharedDiscord(state, FakeRelay())
    client = make_client(state)
    spec = default_spec("now_playing").model_dump()
    spec["np_layout"] = "fields"
    spec["np_field_value"] = "{{np.links_short}}"
    spec["url"] = "{{np.link}}"

    designer = _json.dumps(client.post("/api/preview", json={"type": "now_playing", "spec": spec}).json())
    assert "/web/#/details" in designer                                    # the designer: unchanged
    shared = client.post("/api/preview", json={"type": "now_playing", "spec": spec, "shared": True}).json()
    text = _json.dumps(shared)
    assert "/web/#/details" not in text and "Jellyfin](" not in text, text  # no Jellyfin link
    assert "[TMDb](https://www.themoviedb.org/movie/1)" in text            # other links stay
    asyncio.run(state.shared_discord.set_jellyfin_link(True))
    on = _json.dumps(client.post("/api/preview", json={"type": "now_playing", "spec": spec, "shared": True}).json())
    assert "/web/#/details" in on                                          # turned on: shown


def test_the_preview_filter_keeps_pictures_and_drops_link_buttons():
    from app.discord_shared_post import strip_jellyfin_links
    from app.jellyfin.client import JellyfinClient

    jf = JellyfinClient()
    jf.configure(internal_url="http://jellyfin:8096", public_url="https://media.example.com", api_key="k")
    res = {"embed": {"title": "x", "url": "https://media.example.com/web/#/details?id=1",
                     "thumbnail": {"url": "https://media.example.com/Items/1/Images/Primary"},
                     "author": {"name": "a", "url": "http://jellyfin:8096/web", "icon_url": "https://media.example.com/Users/u/Images/Primary"},
                     "description": "See https://media.example.com/web or [IMDb](https://www.imdb.com/title/tt1)"},
           "buttons": [{"label": "Open in Jellyfin", "style": "link", "url": "https://media.example.com/web/#/details?id=1"},
                       {"label": "Trailer", "style": "link", "url": "https://www.youtube.com/watch?v=1"}]}
    out = strip_jellyfin_links(res, jf)
    assert "url" not in out["embed"] and "url" not in out["embed"]["author"]
    assert out["embed"]["thumbnail"]["url"].startswith("https://media.example.com/Items/")   # pictures stay
    assert out["embed"]["author"]["icon_url"].endswith("/Images/Primary")
    assert out["embed"]["description"] == "See or [IMDb](https://www.imdb.com/title/tt1)"
    assert [b["label"] for b in out["buttons"]] == ["Trailer"]


class _Msg:
    def __init__(self, deleted, mid):
        self.deleted, self.mid = deleted, mid

    async def delete(self):
        self.deleted.append(self.mid)


class _Channel:
    def __init__(self):
        self.deleted = []

    def send(self, *a, **k):  # a text channel
        raise AssertionError("nothing is posted here")

    def get_partial_message(self, mid):
        return _Msg(self.deleted, mid)


class _Bot:
    def __init__(self, ready=True):
        self.ready, self.channel = ready, _Channel()

    def is_ready(self):
        return self.ready

    def get_channel(self, cid):
        return self.channel


def test_removing_an_own_bot_panel_takes_its_messages_down():
    """(a) In own-bot mode, removing a panel deletes its Discord message(s): the single message and
    every per-stream card. With the bot offline (or on standby) it refuses rather than leave them up."""
    import json as _json

    state = make_state()
    panels = {7: {"id": 7, "channel_id": "222", "message_id": "1001", "messages": _json.dumps({})},
              8: {"id": 8, "channel_id": "222", "message_id": None,
                  "messages": _json.dumps({"s1": {"id": "2001", "hash": "h"}, "s2": {"id": "2002", "hash": "h"}})},
              9: {"id": 9, "channel_id": "222", "message_id": None, "messages": None}}

    async def get_panel(pid):
        return panels.get(int(pid))

    async def delete_panel(pid):
        panels.pop(int(pid), None)

    state.db.get_panel, state.db.delete_panel = get_panel, delete_panel
    client = make_client(state)

    state.bot = _Bot(ready=False)                                   # offline (or on standby: None)
    r = client.delete("/api/panels/7")
    assert r.status_code == 409 and "isn't online" in r.json()["detail"] and 7 in panels
    state.bot = None
    assert client.delete("/api/panels/8").status_code == 409 and 8 in panels
    assert client.delete("/api/panels/9").status_code == 200 and 9 not in panels   # nothing was posted

    bot = _Bot(ready=True)                                          # online: the messages come down
    state.bot = bot
    assert client.delete("/api/panels/7").json() == {"ok": True}
    assert client.delete("/api/panels/8").json() == {"ok": True}
    assert bot.channel.deleted == [1001, 2001, 2002] and not panels

    panels[10] = {"id": 10, "channel_id": "222", "message_id": "3001", "messages": None}
    state.bot = None
    assert client.delete("/api/panels/10?force=true").json() == {"ok": True} and not panels   # anyway
