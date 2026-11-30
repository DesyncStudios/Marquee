"""The Discord page with your own bot (1.0.0): /api/discord/own, answered by app.discord_own.

The shared Marquee bot is off (no relay address), so every call here is the own bot's: the token
both ways, Add to Discord, the servers, channels with "can post here", a test message, items on
and off on the existing panels, Finish, Clear Marquee's messages and Remove Marquee. Discord is a
small in-memory fake (a bot, servers, channels, messages) so nothing reaches the internet.
"""
import asyncio
import json
import re
import sys
from types import SimpleNamespace

import pytest

from app import discord_relay, dpapi
from app.discord_own import OFFLINE
from app.discord_shared import TEST_TEXT, NoRelay, SharedDiscord

from app.bot import runner as botrunner
from test_setup_api import (BAD_TOKEN, GOOD_TOKEN, discord_transport, fakes,  # noqa: F401 (fakes: autouse)
                            make_client, make_state)

# Own-bot sentences may say "token" (people paste one), never the rest of Discord's jargon.
BANNED = re.compile(r"embed|panel|template|permission|intent|server id|guild", re.I)
BOT_ID = 999000111222333444


# ------------------------------------------------------------------ fakes
class Perms:
    def __init__(self, view=True, send=True, links=True, attach=True, history=False):   # the invite's 314368
        self.view_channel, self.send_messages, self.embed_links, self.attach_files = view, send, links, attach
        self.read_message_history = history


class Msg:
    def __init__(self, mid, author, channel, content=""):
        self.id, self.author, self.channel, self.content = mid, author, channel, content

    async def delete(self):
        self.channel.messages = [m for m in self.channel.messages if m.id != self.id]
        self.channel.deleted.append(self.id)


class Partial:
    def __init__(self, channel, mid):
        self.channel, self.id = channel, mid

    async def delete(self):
        if self.channel.refuse_deletes:
            import discord
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")
        hit = [m for m in self.channel.messages if m.id == self.id]
        if hit:
            await hit[0].delete()


class Channel:
    ids = 1000

    def __init__(self, guild, cid, name, pos, category=None, history_ok=True, **perms):
        self.guild, self.id, self.name, self.position, self.category = guild, cid, name, pos, category
        self.perms = Perms(**perms)
        self.messages, self.deleted, self.history_ok = [], [], history_ok
        self.refuse_deletes = False

    def permissions_for(self, member):
        assert member is self.guild.me
        return self.perms

    async def send(self, content=None, **kw):
        Channel.ids += 1
        msg = Msg(Channel.ids, self.guild.bot.user, self, content or "")
        self.messages.append(msg)
        return msg

    def get_partial_message(self, mid):
        return Partial(self, int(mid))

    async def history(self, limit=100):
        if not self.history_ok:
            raise RuntimeError("Missing Access")
        for m in list(reversed(self.messages))[:limit]:
            yield m


class Guild:
    def __init__(self, bot, gid, name):
        self.bot, self.id, self.name, self.icon = bot, gid, name, None
        self.me = SimpleNamespace(id=BOT_ID)
        self.text_channels = []
        self.left = False

    def add(self, cid, name, pos, **kw):
        ch = Channel(self, cid, name, pos, **kw)
        self.text_channels.append(ch)
        return ch

    async def leave(self):
        self.left = True
        self.bot.guilds = [g for g in self.bot.guilds if g is not self]


class BotUser:
    id = BOT_ID
    display_avatar = SimpleNamespace(url="https://cdn.discordapp.com/avatars/999/a.png")

    def __str__(self):
        return "Movie Night"


class OwnBot:
    def __init__(self):
        self.user = BotUser()
        self.guilds = []
        self.ready = True

    def is_ready(self):
        return self.ready

    def get_channel(self, cid):
        for g in self.guilds:
            for c in g.text_channels:
                if c.id == int(cid):
                    return c
        return None

    async def fetch_channel(self, cid):
        import discord
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Channel")


async def fake_refresh(app, panel, force=False):
    """What the real panel refresh does, for these tests: post (or keep) the panel's one message."""
    fresh = await app.db.get_panel(panel["id"])
    ch = app.bot.get_channel(int(fresh["channel_id"]))
    if fresh.get("message_id") and any(m.id == int(fresh["message_id"]) for m in ch.messages):
        return {"status": "unchanged"}
    msg = await ch.send(f"[{fresh['type']}]")
    await app.db.update_panel(fresh["id"], message_id=str(msg.id))
    return {"status": "posted"}


@pytest.fixture
def own(monkeypatch):
    o = build(monkeypatch, GOOD_TOKEN)
    yield o
    plain(o.words)


@pytest.fixture
def fresh(monkeypatch):
    o = build(monkeypatch, "")
    yield o
    plain(o.words)


def plain(words):
    for w in words:                                  # every sentence shown to people stays plain
        assert not BANNED.search(w), w


def build(monkeypatch, env_token, guild=None):
    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    monkeypatch.setattr("app.bot.panels.refresh_panel", fake_refresh)
    state = make_state(token=env_token, guild=guild)
    asyncio.run(state.load_identity())
    state.shared_discord = SharedDiscord(state, discord_relay.make_relay(state))   # NoRelay: no address
    bot = OwnBot()
    home = Guild(bot, 123456789012345678, "Home Media")
    general = home.add(789, "general", 0, send=False)
    marquee = home.add(456, "marquee", 1)
    pics = home.add(555, "pictures-off", 2, links=False, attach=False)
    state.bot = bot
    client = make_client(state)
    words = []

    def call(method, path, json_body=None, status=200):
        r = client.request(method, "/api/discord/own" + path, json=json_body)
        assert r.status_code == status, (method, path, r.status_code, r.text)
        body = r.json()
        collect(body)
        return body

    def collect(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("reason", "fix", "error", "detail", "last_error", "result", "notice", "token_where", "channel_reason") \
                        and isinstance(v, str):
                    words.append(v)
                else:
                    collect(v)
        elif isinstance(obj, list):
            for v in obj:
                collect(v)

    return SimpleNamespace(state=state, bot=bot, home=home, general=general, marquee=marquee, pics=pics,
                           call=call, client=client, words=words)


def join(o):
    o.bot.guilds.append(o.home)


# ------------------------------------------------------------------ shared off
def test_the_shared_bot_is_off_and_nothing_calls_the_relay(monkeypatch):
    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    assert discord_relay.DEFAULT_RELAY_URL == "" and discord_relay.relay_url() == ""
    state = make_state()
    relay = discord_relay.make_relay(state)
    assert isinstance(relay, NoRelay)                # no client, so no /health or link calls at all
    shared = SharedDiscord(state, relay)
    assert shared.mode == "own"
    asyncio.run(shared._save(mode="shared"))         # even an old saved choice
    assert shared.mode == "own"
    from app.bot.runner import shared_bot_in_use
    asyncio.run(shared._save(setup_done=True))
    state.shared_discord = shared
    assert shared_bot_in_use(state) is False          # the own bot is never put on standby


def test_a_new_install_starts_at_the_token_step(fresh):
    o = fresh
    o.state.bot = None
    v = o.call("GET", "")
    assert v["configured"] is False and v["token_editable"] is True and v["token_where"] == ""
    assert v["bot"] == {"state": "off", "name": None, "id": None, "avatar": None, "error": ""}
    assert v["invite_url"] == "" and v["guide_url"] == "https://github.com/DesyncStudios/Marquee/blob/main/docs/discord-bot.md"
    assert v["added"] is False and v["servers"] == [] and v["server"] is None and v["channel"] is None
    assert [i["on"] for i in v["items"]] == [False, False, False] and v["setup_done"] is False
    assert v["available"] is False and v["reason"] == "Add your bot's token to start it."
    r = o.call("GET", "/channels", status=503)
    assert r["code"] == "bot_offline" and r["error"] == OFFLINE
    assert o.call("POST", "/test", status=503)["code"] == "bot_offline"
    assert o.client.get("/api/discord/own/mode").status_code in (404, 405)    # no shared-bot switch


# ------------------------------------------------------------------ the token
def test_paste_a_token_checked_with_discord_and_never_shown_back(monkeypatch):
    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    state = make_state()
    state.shared_discord = SharedDiscord(state, NoRelay())
    with make_client(state) as client:
        r = client.post("/api/discord/own/token", json={"token": BAD_TOKEN})
        assert r.status_code == 400 and r.json()["code"] == "bad_token"
        assert "token" not in (state.db.meta.get("discord") or {})
        for pasted in ("  ", "123456789012345678", "not a token"):
            r = client.post("/api/discord/own/token", json={"token": pasted})
            assert r.status_code == 400 and r.json()["code"] == "token", pasted
            assert not BANNED.search(r.json()["error"]) and "oauth" not in r.json()["error"].lower()
        monkeypatch.setattr(botrunner, "TRANSPORT", discord_transport(fail=True))
        r = client.post("/api/discord/own/token", json={"token": GOOD_TOKEN})
        assert r.status_code == 503 and r.json()["code"] == "unreachable"
        assert r.json()["error"] == "Marquee can't reach Discord right now. Try again in a moment."
        assert "token" not in (state.db.meta.get("discord") or {})          # nothing saved
        monkeypatch.setattr(botrunner, "TRANSPORT", discord_transport())
        r = client.post("/api/discord/own/token", json={"token": f"Bot {GOOD_TOKEN}"})
        assert r.status_code == 200, r.text
        v = r.json()
        assert GOOD_TOKEN not in r.text                     # saved, never sent back
        assert state.db.meta["discord"]["token"] == GOOD_TOKEN
        assert v["configured"] is True and v["token_editable"] is True and v["token_where"] == ""
        assert v["bot"]["state"] == "online" and v["bot"]["id"] == str(BOT_ID) and v["added"] is False
        assert v["invite_url"] == ("https://discord.com/oauth2/authorize?client_id=999000111222333444"
                                   "&scope=bot%20applications.commands&permissions=314368")
        assert client.post("/api/discord/config", json={"clear_token": True}).status_code == 200


def test_the_token_check_brings_the_bot_name_and_picture(monkeypatch):
    import httpx

    def handler(request):
        return httpx.Response(200, json={"id": "999000111222333444", "username": "moviebot",
                                         "global_name": "Movie Night", "avatar": "abc123", "bot": True})
    monkeypatch.setattr(botrunner, "TRANSPORT", httpx.MockTransport(handler))
    res = asyncio.run(botrunner.check_token(GOOD_TOKEN))
    assert res == {"ok": True, "id": "999000111222333444", "name": "Movie Night",
                   "avatar": "https://cdn.discordapp.com/avatars/999000111222333444/abc123.png"}


def test_the_container_token_wins_and_is_read_only_here(own):
    o = own
    v = o.call("GET", "")
    assert v["configured"] is True and v["token_editable"] is False
    assert v["token_where"] == ("Your bot's token is set where Marquee's container is set up (DISCORD_TOKEN, "
                                "in Portainer, Unraid or compose). Change it there and restart Marquee.")
    r = o.call("POST", "/token", {"token": GOOD_TOKEN}, status=409)
    assert r["code"] == "locked" and r["error"] == v["token_where"]


# --------------------------------------------------------- add, server, channel
def test_add_to_discord_choose_a_channel_test_and_finish(own):
    o = own
    v = o.call("GET", "")
    assert v["available"] is True and v["reason"] == "" and v["bot"]["name"] == "Movie Night"
    assert v["bot"]["avatar"].endswith("/a.png")
    assert v["added"] is False and v["servers"] == [] and "permissions=314368" in v["invite_url"]
    assert o.call("GET", "/channels", status=409)["code"] == "not_added"

    join(o)                                         # the person added the bot on Discord's own screen
    v = o.call("GET", "")
    assert v["added"] is True and v["server"] == {"id": "123456789012345678", "name": "Home Media", "icon": None}
    chans = o.call("GET", "/channels")["channels"]
    assert [(c["name"], c["can_post"]) for c in chans] == [("general", False), ("marquee", True),
                                                            ("pictures-off", False)]
    assert chans[0]["fix"] == "In Discord, right-click #general, choose Edit Channel, and let Marquee send messages."
    assert "attach files" in chans[2]["fix"] and "show links" in chans[2]["fix"]

    assert o.call("POST", "/test", status=409)["code"] == "channel"
    bad = o.call("POST", "/channel", {"channel_id": "789"})
    assert bad["can_post"] is False and bad["reason"] == "Marquee can't post in #general yet."
    assert o.call("POST", "/test", status=409)["code"] == "cant_post"
    assert o.call("POST", "/channel", {"channel_id": "1"}, status=404)["code"] == "channel"

    good = o.call("POST", "/channel", {"channel_id": "456"})
    assert good == {"id": "456", "name": "marquee", "can_post": True, "reason": "", "fix": ""}
    assert o.call("POST", "/test")["ok"] is True
    assert [m.content for m in o.marquee.messages] == [TEST_TEXT]

    v = o.call("POST", "/finish")
    assert v["setup_done"] is True and v["channel"]["name"] == "marquee"


def test_a_bot_in_two_servers_asks_which_one(own):
    o = own
    join(o)
    other = Guild(o.bot, 222222222222222222, "Friends")
    other.add(1, "chat", 0)
    o.bot.guilds.append(other)
    v = o.call("GET", "")
    assert v["added"] is True and v["server"] is None and [s["name"] for s in v["servers"]] == ["Home Media", "Friends"]
    assert o.call("GET", "/channels", status=409)["code"] == "server"
    assert o.call("POST", "/server", {"server_id": "5"}, status=404)["code"] == "server"
    v = o.call("POST", "/server", {"server_id": "222222222222222222"})
    assert v["server"]["name"] == "Friends"
    assert [c["name"] for c in o.call("GET", "/channels")["channels"]] == ["chat"]


# ------------------------------------------------------------------ the items
def test_items_on_and_off_post_and_take_down(own):
    o = own
    join(o)
    assert o.call("POST", "/items", {"key": "now_playing", "on": True}, status=409)["code"] == "channel"
    o.call("POST", "/channel", {"channel_id": "456"})
    for key in ("now_playing", "server_health", "storage"):
        o.call("POST", "/items", {"key": key, "on": True})
    v = o.call("GET", "")
    assert [(i["key"], i["on"]) for i in v["items"]] == [("now_playing", True), ("server_health", True),
                                                          ("storage", True)]
    assert sorted(m.content for m in o.marquee.messages) == ["[now_playing]", "[server_status]"]
    assert o.state.settings.health_alert_channel_id == "456"
    panels = asyncio.run(o.state.db.list_panels())
    assert [(p["type"], p["channel_id"], p["enabled"]) for p in panels] == [("now_playing", "456", 1),
                                                                           ("server_status", "456", 1)]
    o.call("POST", "/items", {"key": "now_playing", "on": True})      # on twice: still one
    assert len(asyncio.run(o.state.db.list_panels())) == 2

    o.call("POST", "/items", {"key": "now_playing", "on": False})
    assert [m.content for m in o.marquee.messages] == ["[server_status]"]
    np = asyncio.run(o.state.db.list_panels())[0]
    assert np["enabled"] == 0 and np["message_id"] is None            # kept, just off
    o.call("POST", "/items", {"key": "storage", "on": False})
    assert o.state.settings.health_alert_channel_id == ""

    o.call("POST", "/items", {"key": "now_playing", "on": True})      # on again: the same one
    assert [p["id"] for p in asyncio.run(o.state.db.list_panels())] == [1, 2]
    assert sorted(m.content for m in o.marquee.messages) == ["[now_playing]", "[server_status]"]
    assert o.call("POST", "/items", {"key": "weather", "on": True}, status=400)["code"] == "item"
    assert o.call("POST", "/items", {"key": "now_playing"}, status=400)["code"] == "on"


def test_a_new_channel_moves_what_is_already_posted(own):
    o = own
    join(o)
    other = o.home.add(600, "cinema", 3)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    o.call("POST", "/items", {"key": "storage", "on": True})
    o.call("POST", "/channel", {"channel_id": "600"})
    assert o.marquee.messages == [] and [m.content for m in other.messages] == ["[now_playing]"]
    assert o.state.settings.health_alert_channel_id == "600"


def test_designs_follow_the_item(own):
    o = own
    join(o)
    o.state.db.templates = {7: {"id": 7, "type": "now_playing"}, 8: {"id": 8, "type": "server_status"}}
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    v = o.call("POST", "/design", {"key": "now_playing", "template_id": 7})
    assert v["items"][0]["design"] == 7 and asyncio.run(o.state.db.get_panel(1))["template_id"] == 7
    assert o.call("POST", "/design", {"key": "now_playing", "template_id": 8}, status=400)["code"] == "design"
    assert o.call("POST", "/design", {"key": "now_playing", "template_id": 99}, status=404)["code"] == "design"
    assert o.call("POST", "/design", {"key": "storage", "template_id": 7}, status=400)["code"] == "item"
    o.call("POST", "/items", {"key": "server_health", "on": True})
    o.call("POST", "/design", {"key": "server_health", "template_id": 8})
    assert asyncio.run(o.state.db.get_panel(2))["template_id"] == 8
    o.call("POST", "/design", {"key": "now_playing", "template_id": None})
    assert asyncio.run(o.state.db.get_panel(1))["template_id"] is None


# ------------------------------------------------------ an existing setup (stack 36)
def test_an_existing_own_bot_setup_shows_as_already_set_up(own):
    o = own
    join(o)
    db = o.state.db
    for name, kind in (("Server status", "server_status"), ("Now playing", "now_playing")):
        pid = asyncio.run(db.create_panel(name, kind, "456", None, 30, True))
        asyncio.run(db.update_panel(pid, message_id=str(asyncio.run(o.marquee.send("old")).id)))
    v = o.call("GET", "")
    assert v["setup_done"] is True and v["channel"]["id"] == "456" and v["channel"]["can_post"] is True
    assert [(i["key"], i["on"]) for i in v["items"]] == [("now_playing", True), ("server_health", True),
                                                          ("storage", False)]
    assert v["token_editable"] is False and v["configured"] is True
    assert o.state.db.meta.get("discord_own", {}).get("server", {}).get("name") == "Home Media"
    assert len(o.marquee.messages) == 2                       # nothing reposted by looking


# --------------------------------------------------------------- clear, remove
def test_clear_takes_the_messages_down_and_keeps_the_bot(own):
    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/test")
    for key in ("now_playing", "server_health", "storage"):
        o.call("POST", "/items", {"key": key, "on": True})
    someone = Msg(5, SimpleNamespace(id=1), o.marquee, "a person's message")
    o.marquee.messages.insert(0, someone)
    v = o.call("POST", "/clear")
    assert v["cleared"] == 3 and v["more"] is False
    assert v["result"] == "Marquee took its messages down. Turn something on to post again."
    assert o.marquee.messages == [someone]                    # only the bot's own messages
    assert [i["on"] for i in v["items"]] == [False, False, False]
    assert o.state.settings.health_alert_channel_id == ""
    assert [p["enabled"] for p in asyncio.run(o.state.db.list_panels())] == [0, 0]
    assert o.home.left is False and v["added"] is True
    v = o.call("POST", "/clear")
    assert v["cleared"] == 0 and v["result"] == "Marquee had no messages up in your Discord server."


def test_clear_says_when_a_channel_could_not_be_checked(own):
    o = own
    join(o)
    shy = o.home.add(700, "shy", 4, history_ok=False, history=True)
    o.call("POST", "/channel", {"channel_id": "700"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    v = o.call("POST", "/clear")
    assert shy.messages == []                                 # its own message still came down by id
    assert "couldn't look in every channel" in v["result"]


def test_remove_takes_the_messages_down_then_leaves(own):
    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    o.call("POST", "/test")
    v = o.call("DELETE", "")
    assert v["left"] is True and v["result"] == "Marquee left your Discord server and took its messages down."
    assert o.home.left is True and o.marquee.messages == []
    assert v["added"] is False and v["server"] is None and v["channel"] is None and v["setup_done"] is False
    assert v["configured"] is True                            # the bot itself stays yours
    assert o.call("DELETE", "", status=409)["code"] == "not_added"


def test_clear_and_remove_need_the_bot_online(own):
    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.bot.ready = False
    for method, path in (("POST", "/clear"), ("DELETE", ""), ("POST", "/test")):
        r = o.call(method, path, status=503)
        assert r["code"] == "bot_offline" and r["error"] == OFFLINE
    v = o.call("GET", "")
    assert v["available"] is False and v["server"]["name"] == "Home Media"     # last known
    assert v["channel"]["id"] == "456"


def test_guild_id_picks_the_server(monkeypatch):
    o = build(monkeypatch, GOOD_TOKEN, guild=222222222222222222)
    join(o)
    other = Guild(o.bot, 222222222222222222, "Friends")
    other.add(1, "chat", 0)
    o.bot.guilds.append(other)
    v = o.call("GET", "")
    assert v["server"]["name"] == "Friends" and len(v["servers"]) == 2
    assert o.call("POST", "/server", {"server_id": "123456789012345678"}, status=409)["code"] == "locked"
    plain(o.words)


def test_clear_takes_down_heads_ups_it_remembers(own):
    from app.discord_own import remember
    from app.stats.health import HealthMonitor

    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "storage", "on": True})
    monitor = HealthMonitor.__new__(HealthMonitor)           # only the Discord part, no drive scan
    monitor.app, monitor.snapshot = o.state, {"summary": "1 drive needs attention"}
    res = asyncio.run(monitor._post_to_discord({"severity": "warn", "title": "Disk 2", "text": "Getting full"}))
    assert res == {"ok": True} and len(o.marquee.messages) == 1
    asyncio.run(remember(o.state, 456, 1))                   # one Discord no longer has: harmless
    v = o.call("POST", "/clear")
    assert o.marquee.messages == [] and v["result"].startswith("Marquee took its messages down")
    assert o.state.db.meta["discord_own"]["posted"] == {}


def test_clear_looks_back_where_it_may_read_the_history(own):
    o = own
    join(o)
    o.marquee.perms.read_message_history = True
    old = asyncio.run(o.marquee.send("a heads-up from an older Marquee"))
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    v = o.call("POST", "/clear")
    assert o.marquee.messages == [] and old.id in o.marquee.deleted and v["cleared"] == 2


# ------------------------------------------------------------- the desktop app
def test_the_desktop_app_hands_its_token_over(monkeypatch):
    from app.discord_own import OwnDiscord

    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    older = make_state(token=GOOD_TOKEN)              # an app that still passes its own copy
    v = asyncio.run(OwnDiscord(older).view())
    assert v["configured"] is True and v["token_editable"] is False
    assert v["token_where"] == ("Your bot's token is set in the Marquee desktop app. "
                                "Change it there: Settings, Discord bot.")
    current = make_state()                            # 1.0.0's app passes none and hands it over once
    with make_client(current) as client:
        r = client.post("/api/discord/own/token", json={"token": GOOD_TOKEN})
        assert r.status_code == 200, r.text
        assert r.json()["configured"] is True and r.json()["token_editable"] is True
        assert r.json()["token_source"] == "settings" and current.discord_token == GOOD_TOKEN
        assert GOOD_TOKEN not in r.text
        if dpapi.available():                         # on this PC: never in plain text in marquee.db
            saved = current.db.meta["discord"]
            assert "token" not in saved and saved["token_dpapi"] and GOOD_TOKEN not in json.dumps(saved)
        assert client.post("/api/discord/config", json={"clear_token": True}).status_code == 200
        assert {"token", "token_dpapi"}.isdisjoint(current.db.meta["discord"])


def test_the_app_has_the_route_the_desktop_app_looks_for():
    """The desktop app hands its token over once Marquee has this call. (FastAPI 0.141 keeps an
    included router's routes out of ``app.routes``; the schema lists them all.)"""
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    assert {"/api/discord/own", "/api/discord/own/token", "/api/discord/own/server",
            "/api/discord/own/clear"} <= paths


def test_an_older_setup_in_two_channels_shows_the_first(own):
    o = own
    join(o)
    db = o.state.db
    asyncio.run(db.create_panel("Server status", "server_status", "600", None, 30, True))
    asyncio.run(db.create_panel("Now playing", "now_playing", "456", None, 30, True))
    o.home.add(600, "status", 3)
    v = o.call("GET", "")
    assert v["channel"]["id"] == "600" and v["setup_done"] is True
    o.call("POST", "/channel", {"channel_id": "456"})              # choosing one gathers them there
    assert {p["channel_id"] for p in asyncio.run(db.list_panels())} == {"456"}


def test_health_says_whether_a_bot_is_set_up(own, monkeypatch):
    from app.discord_own import _iso

    h = own.client.get("/api/health").json()
    assert h["bot_configured"] is True and "discord_shared" not in h
    bare = make_state()
    assert make_client(bare).get("/api/health").json()["bot_configured"] is False
    assert _iso("2026-11-29T10:02:00+00:00") == "2026-11-29T10:02:00Z"
    assert _iso("2026-11-29 10:02:00") == "2026-11-29T10:02:00Z" and _iso("") is None



# ------------------------------------------------- the token on this PC (DPAPI)
windows = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is only on Windows")


@windows
def test_dpapi_round_trip_and_refusals():
    blob = dpapi.protect(GOOD_TOKEN)
    assert GOOD_TOKEN not in blob and dpapi.unprotect(blob) == GOOD_TOKEN
    raw = bytearray(__import__("base64").b64decode(blob))
    raw[-1] ^= 0xFF                                   # damaged
    with pytest.raises(dpapi.DpapiError):
        dpapi.unprotect(__import__("base64").b64encode(bytes(raw)).decode())
    with pytest.raises(dpapi.DpapiError):
        dpapi.unprotect("not base64 at all!")


@windows
def test_on_this_pc_the_token_is_kept_encrypted_and_read_back(monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    asyncio.run(state.save_discord(token=GOOD_TOKEN, bot_name="Movie Night"))
    saved = state.db.meta["discord"]
    assert "token" not in saved and GOOD_TOKEN not in json.dumps(saved) and saved["bot_name"] == "Movie Night"
    again = make_state()                              # Marquee starts again on the same database
    again.db = state.db
    asyncio.run(again.load_discord())
    assert again.discord_token == GOOD_TOKEN and again.discord_token_source == "settings"


@windows
def test_on_this_pc_a_plain_token_from_before_is_encrypted_once(monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    state.db.meta["discord"] = {"token": GOOD_TOKEN, "bot_id": "999"}
    asyncio.run(state.load_discord())
    saved = state.db.meta["discord"]
    assert "token" not in saved and saved["token_dpapi"] and saved["bot_id"] == "999"
    assert state.discord_token == GOOD_TOKEN


def test_a_token_this_pc_cannot_read_just_means_no_token(monkeypatch, caplog):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    state.db.meta["discord"] = {"token_dpapi": "c29tZW9uZSBlbHNlJ3M="}   # another user's or PC's
    asyncio.run(state.load_discord())
    assert state.discord_token == "" and state.discord_token_source == ""
    assert state.discord_editable("token") is True                    # paste it again


def test_docker_keeps_the_token_as_before(monkeypatch):
    monkeypatch.delenv("MARQUEE_DESKTOP", raising=False)
    state = make_state()
    asyncio.run(state.save_discord(token=GOOD_TOKEN))
    assert state.db.meta["discord"]["token"] == GOOD_TOKEN and "token_dpapi" not in state.db.meta["discord"]



def test_clear_and_remove_say_what_discord_would_not_let_them_delete(own):
    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    o.call("POST", "/test")
    o.marquee.refuse_deletes = True                    # someone took the bot's rights away in Discord
    v = o.call("POST", "/clear")
    assert v["not_deleted"] == 2 and len(o.marquee.messages) == 2
    assert v["result"] == ("Marquee took its other messages down, but Discord didn't let it delete 2 of them. "
                           "Delete those in Discord yourself.")
    assert [i["on"] for i in v["items"]] == [False, False, False]       # still all off

    o.marquee.refuse_deletes = False
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    o.marquee.refuse_deletes = True
    v = o.call("DELETE", "")
    assert v["left"] is True and v["not_deleted"] == 1
    assert v["result"] == ("Marquee left your Discord server, but Discord didn't let it delete 1 of its messages "
                           "first. Delete that one in Discord yourself.")


def test_a_deleted_channel_counts_its_messages_as_gone(own):
    o = own
    join(o)
    gone = o.home.add(800, "old", 5)
    o.call("POST", "/channel", {"channel_id": "800"})
    o.call("POST", "/items", {"key": "now_playing", "on": True})
    o.home.text_channels.remove(gone)                  # deleted in Discord, messages with it
    v = o.call("POST", "/clear")
    assert v["not_deleted"] == 0 and v["cleared"] == 1



# --------------------------------------------- an older database, the channel's name
def test_panels_without_a_token_are_not_a_setup(fresh):
    """Android's emulator case: an older database with panels on a channel, but no token."""
    o = fresh
    o.state.bot = None                                   # no token, so no bot
    db = o.state.db
    asyncio.run(db.create_panel("Now playing", "now_playing", "456", None, 30, True))
    asyncio.run(db.create_panel("Server status", "server_status", "456", None, 30, True))
    v = o.call("GET", "")
    assert v["configured"] is False and v["setup_done"] is False            # ask for the token
    assert v["channel"] is None and v["channel_reason"] == ""
    assert v["reason"] == "Add your bot's token to start it."


def test_stack_36_with_the_bot_offline_still_reads_as_set_up(own):
    from app.discord_own import CHANNEL_LATER

    o = own
    db = o.state.db
    asyncio.run(db.create_panel("Server status", "server_status", "456", None, 30, True))
    asyncio.run(db.create_panel("Now playing", "now_playing", "456", None, 30, True))
    o.state.bot = None                                   # Marquee just started: the bot isn't in yet
    v = o.call("GET", "")
    assert v["configured"] is True and v["setup_done"] is True
    assert v["channel"] is None and v["channel_reason"] == CHANNEL_LATER     # no "#" with an empty name

    o.state.bot = o.bot                                  # online
    join(o)
    v = o.call("GET", "")
    assert v["channel"] == {"id": "456", "name": "marquee", "can_post": True, "reason": "", "fix": ""}
    assert v["channel_reason"] == ""

    o.bot.ready = False                                  # a short disconnect: the name it saw stays
    v = o.call("GET", "")
    assert v["channel"]["name"] == "marquee" and v["setup_done"] is True


def test_a_deleted_channel_reads_as_no_channel(own):
    o = own
    join(o)
    o.call("POST", "/channel", {"channel_id": "456"})
    o.home.text_channels.remove(o.marquee)               # deleted in Discord
    v = o.call("GET", "")
    assert v["channel"] is None
    assert v["channel_reason"] == "#marquee isn't in your Discord server any more. Choose another channel for Marquee."
    v = o.call("POST", "/channel", {"channel_id": "555"})  # the page asks again, and that works
    assert v["name"] == "pictures-off"


def test_a_channel_never_comes_back_without_its_name(own):
    o = own
    join(o)
    asyncio.run(o.state.db.create_panel("Now playing", "now_playing", "999", None, 30, True))   # unknown id
    v = o.call("GET", "")
    assert v["channel"] is None and v["channel_reason"].startswith("The channel Marquee posted in isn't")
    o.bot.ready = False
    v = o.call("GET", "")
    assert v["channel"] is None and v["channel_reason"]


# ----------------------------------------------- a token Discord stops accepting
def _bot_closed_with(code):
    import discord
    from test_setup_api import FakeBot

    class ClosedBot(FakeBot):
        async def start(self, token):
            self.token = token
            raise discord.ConnectionClosed(SimpleNamespace(close_code=code), shard_id=None, code=code)

    return ClosedBot


def _run_until_settled(state):
    async def go():
        await state.bot_runner.apply()
        for _ in range(100):
            if state.bot_runner.status()["state"] != "connecting":
                break
            await asyncio.sleep(0.01)
        st = state.bot_runner.status()
        view = await __import__("app.discord_own", fromlist=["get"]).get(state).view()
        await state.bot_runner.stop()
        return st, view

    return asyncio.run(go())


def test_a_token_reset_while_the_bot_runs_reads_as_bad_token(monkeypatch):
    """Discord ends the gateway with 4004 when the token is reset or the bot deleted: that's the
    token step again, in plain words, not a technical "ConnectionClosed"."""
    from app.bot.runner import BAD_TOKEN_TEXT

    monkeypatch.setattr("app.bot.client.MarqueeBot", _bot_closed_with(4004))
    state = make_state()
    asyncio.run(state.save_discord(token=GOOD_TOKEN))
    st, view = _run_until_settled(state)
    assert st["state"] == "bad_token" and st["error"] == BAD_TOKEN_TEXT
    assert BAD_TOKEN_TEXT.startswith("Discord turned your bot's token down")
    assert view["bot"]["state"] == "bad_token" and view["reason"] == BAD_TOKEN_TEXT and view["available"] is False
    assert GOOD_TOKEN not in json.dumps(view)


def test_other_gateway_closes_stay_a_plain_error(monkeypatch):
    monkeypatch.setattr("app.bot.client.MarqueeBot", _bot_closed_with(4000))
    state = make_state()
    asyncio.run(state.save_discord(token=GOOD_TOKEN))
    st, _ = _run_until_settled(state)
    assert st["state"] == "error" and st["error"] == "The bot lost its connection to Discord."


# --------------------------------------------------- 1.0.3: a channel for every post
def test_each_post_has_its_own_channel(own):
    o = own
    join(o)
    cinema = o.home.add(600, "cinema", 3)
    o.call("POST", "/channel", {"channel_id": "456"})
    for key in ("now_playing", "server_health", "storage"):
        o.call("POST", "/items", {"key": key, "on": True})
    v = o.call("GET", "")
    assert {i["key"]: i["channel"]["name"] for i in v["items"]} == {
        "now_playing": "marquee", "server_health": "marquee", "storage": "marquee"}
    assert all(set(i["channel"]) == {"id", "name", "can_post", "reason", "fix"} for i in v["items"])

    r = o.call("POST", "/items", {"key": "now_playing", "on": True, "channel_id": "600"})   # only this one moves
    assert [m.content for m in cinema.messages] == ["[now_playing]"]
    assert [m.content for m in o.marquee.messages] == ["[server_status]"]
    assert {i["key"]: i["channel"]["id"] for i in r["items"]} == {"now_playing": "600", "server_health": "456",
                                                                   "storage": "456"}
    o.call("POST", "/items", {"key": "storage", "on": True, "channel_id": "600"})
    assert o.state.settings.health_alert_channel_id == "600"
    assert [m.content for m in o.marquee.messages] == ["[server_status]"]

    o.call("POST", "/items", {"key": "server_health", "on": True, "channel_id": "456"})   # where it is: nothing to do
    assert [m.content for m in o.marquee.messages] == ["[server_status]"]
    assert o.call("POST", "/items", {"key": "server_health", "on": True, "channel_id": "424242"},
                  status=404)["code"] == "channel"
    assert o.call("POST", "/items", {"key": "server_health", "on": True, "channel_id": "789"},
                  status=409)["code"] == "cant_post"
    assert [m.content for m in o.marquee.messages] == ["[server_status]"]               # refused: nothing moved

    o.call("POST", "/items", {"key": "now_playing", "on": False})
    items = {i["key"]: i for i in o.call("GET", "")["items"]}
    assert items["now_playing"]["channel"] is None and "channel" in items["now_playing"]   # off: null, key kept
    o.call("POST", "/items", {"key": "now_playing", "on": True, "channel_id": "456"})     # on again, somewhere else
    assert sorted(m.content for m in o.marquee.messages) == ["[now_playing]", "[server_status]"]

    o.bot.ready = False                                                                   # offline: last known names
    items = {i["key"]: i["channel"]["name"] for i in o.call("GET", "")["items"]}
    assert items == {"now_playing": "marquee", "server_health": "marquee", "storage": "cinema"}


def test_a_panel_message_another_bot_posted_is_posted_fresh(caplog):
    import discord
    from app.bot import panels

    def refused(code):
        return discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"),
                                 {"code": code, "message": "Cannot edit a message authored by another user"})

    class OldMessage:
        async def edit(self, **kw):
            raise refused(50005)

        async def delete(self):
            raise refused(50003)

    class TheChannel:
        name = "server-status"

        def __init__(self):
            self.sent = []

        def get_partial_message(self, mid):
            return OldMessage()

        async def send(self, **kw):
            self.sent.append(kw)
            return SimpleNamespace(id=777)

    ch = TheChannel()
    caplog.set_level("INFO")
    assert asyncio.run(panels._upsert(ch, {"id": "111"}, None, None)) == "777"           # the new id is kept
    assert len(ch.sent) == 1 and "isn't this bot's to edit" in caplog.text

    class BadForm(OldMessage):
        async def edit(self, **kw):
            raise discord.HTTPException(SimpleNamespace(status=400, reason="Bad Request"),
                                        {"code": 50035, "message": "Invalid Form Body"})

    ch.get_partial_message = lambda mid: BadForm()
    with pytest.raises(panels.PanelError):                                               # other errors still say so
        asyncio.run(panels._upsert(ch, {"id": "111"}, None, None))
    assert len(ch.sent) == 1
