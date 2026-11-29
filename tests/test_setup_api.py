"""First-run setup, Discord settings changed live, the identity endpoint, and the setup guard."""
import asyncio
import json
import logging
from types import SimpleNamespace

import discord
import httpx
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.bot import runner as botrunner
from app.jellyfin import setup as jfsetup
from app.models import Settings
from app.state import AppState
from app.web import auth as authmod
from app.web.api import router

GOOD_TOKEN = "TESTTOKENaaaaaaaaaaaaaaaa.TESTbb.TESTcccccccccccccccccccccccccccc"
OTHER_TOKEN = "TESTTOKENdddddddddddddddd.TESTee.TESTffffffffffffffffffffffffffff"
BAD_TOKEN = "TESTTOKENbadbadbadbadbadb.TESTxx.TESTyyyyyyyyyyyyyyyyyyyyyyyyyyyy"
SERVER_ID = "123456789012345678"
ADMIN_A = "234567890123456789"
ADMIN_B = "345678901234567890"
PASSWORD = "velvet curtain 1927"


# ------------------------------------------------------------------ fakes
class FakeDB:
    def __init__(self):
        self.meta = {}
        self.settings = None

    async def get_meta(self, key):
        return self.meta.get(key)

    async def set_meta(self, key, data):
        self.meta[key] = json.loads(json.dumps(data))

    async def get_settings(self):
        return self.settings

    async def save_settings(self, data):
        self.settings = data

    # API keys (device tokens live here too)
    keys = None

    async def create_api_key(self, name, key):
        self.keys = self.keys or []
        kid = len(self.keys) + 1
        self.keys.append({"id": kid, "name": name, "key": key})
        return kid

    async def list_api_keys(self):
        return [dict(k) for k in (self.keys or [])]

    async def delete_api_key(self, kid):
        self.keys = [k for k in (self.keys or []) if k["id"] != kid]

    async def api_key_valid(self, key):
        return any(k["key"] == key for k in (self.keys or []))

    # designer buttons with private replies
    actions = None

    async def upsert_button_actions(self, actions):   # stored the way app/db.py stores them
        rows = {a["custom_id"]: {"custom_id": a["custom_id"], "title": a.get("response_title") or "",
                                 "response": a.get("response") or "",
                                 "response_embeds": json.loads(json.dumps(a.get("response_embeds") or []))}
                for a in actions if a.get("custom_id")}
        self.actions = {**(self.actions or {}), **rows}

    async def get_button_action(self, custom_id):
        return (self.actions or {}).get(custom_id)

    # panels, stored the way app/db.py stores them
    panels = None

    async def list_panels(self):
        return [dict(p) for _, p in sorted((self.panels or {}).items())]

    async def get_panel(self, pid):
        p = (self.panels or {}).get(int(pid))
        return dict(p) if p else None

    async def create_panel(self, name, type_, channel_id, template_id, interval, enabled):
        self.panels = self.panels or {}
        pid = max(self.panels, default=0) + 1
        self.panels[pid] = {"id": pid, "name": name, "type": type_, "channel_id": str(channel_id),
                            "message_id": None, "template_id": template_id, "interval": interval,
                            "enabled": int(bool(enabled)), "last_render_hash": None, "messages": None,
                            "updated_at": "2026-11-29 09:00:00"}
        return pid

    async def update_panel(self, pid, **fields):
        allowed = {"name", "type", "channel_id", "message_id", "template_id", "interval", "enabled",
                   "last_render_hash", "messages"}
        for k, v in fields.items():
            if k in allowed:
                self.panels[int(pid)][k] = int(bool(v)) if k == "enabled" else v

    async def delete_panel(self, pid):
        (self.panels or {}).pop(int(pid), None)

    # designer templates
    templates = None

    async def get_template(self, template_id):
        return (self.templates or {}).get(int(template_id))


class FakeBot:
    instances = []

    def __init__(self, app):
        self.app = app
        self.token = None
        self.closed = False
        self._ready = False
        self._stop = asyncio.Event()
        self.user = SimpleNamespace(id=999000111222333444)
        self.guilds = []
        FakeBot.instances.append(self)

    async def start(self, token):
        self.token = token
        if token == BAD_TOKEN:
            raise discord.LoginFailure("Improper token has been passed.")
        self._ready = True
        await self._stop.wait()

    def is_ready(self):
        return self._ready and not self.closed

    async def close(self):
        self.closed = True
        self._stop.set()


class FakeScheduler:
    def __init__(self, app):
        self.running = False

    def start(self):
        self.running = True

    async def stop(self):
        self.running = False


def discord_transport(seen=None, fail=False):
    def handler(request: httpx.Request):
        auth = request.headers.get("authorization", "")
        if seen is not None:
            seen.append(str(request.url))
        if fail:
            raise httpx.ConnectError("no network")
        if auth in (f"Bot {GOOD_TOKEN}", f"Bot {OTHER_TOKEN}"):
            return httpx.Response(200, json={"id": "999000111222333444", "username": "Marquee Bot", "bot": True})
        return httpx.Response(401, json={"message": "401: Unauthorized"})
    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeBot.instances = []
    monkeypatch.setattr("app.bot.client.MarqueeBot", FakeBot)
    monkeypatch.setattr("app.bot.scheduler.PanelScheduler", FakeScheduler)
    monkeypatch.setattr(botrunner, "TRANSPORT", discord_transport())
    monkeypatch.setattr(jfsetup, "TRANSPORT", None)
    monkeypatch.delenv("MARQUEE_DESKTOP", raising=False)
    yield


def make_state(token="", guild=None, settings=None):
    config = SimpleNamespace(discord_token=token, guild_id=guild, web_host="0.0.0.0", web_port=8099)
    state = AppState(config, FakeDB())
    state.settings = settings or Settings(jellyfin_api_key="")
    asyncio.run(state.load_auth())
    return state


def make_client(state, **kw):
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    kw.setdefault("base_url", "http://192.168.1.50:8099")
    return TestClient(app, **kw)


# --------------------------------------------------------- token helpers
def test_token_cleaning_and_rules():
    assert botrunner.clean_token(f'  "Bot {GOOD_TOKEN}" ') == GOOD_TOKEN
    assert botrunner.token_problem(GOOD_TOKEN) is None
    assert "ID" in botrunner.token_problem("123456789012345678")
    assert botrunner.token_problem("short.one.here") is not None
    assert botrunner.token_problem("") == "Paste the bot token."
    for problem in (botrunner.token_problem("x" * 60), botrunner.token_problem("123456789012345678")):
        assert "x" * 60 not in problem          # never echoes what was pasted
    assert botrunner.clean_ids(f"{ADMIN_A}, {ADMIN_B} {ADMIN_A}") == [ADMIN_A, ADMIN_B]
    with pytest.raises(ValueError):
        botrunner.clean_ids("12, abc")
    assert "client_id=999" in botrunner.invite_url("999")


# ------------------------------------------- Discord settings, changed live
def test_discord_settings_start_change_and_stop_the_bot_live(caplog):
    caplog.set_level(logging.DEBUG)
    state = make_state()
    with make_client(state) as client:
        view = client.get("/api/discord/config").json()
        assert view["has_token"] is False and view["editable"]["token"] is True and view["bot"]["state"] == "off"

        r = client.post("/api/discord/config", json={"token": GOOD_TOKEN, "guild_id": SERVER_ID})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["has_token"] and body["token_source"] == "settings" and body["guild_id"] == SERVER_ID
        assert body["bot"]["state"] == "online" and body["restarted"] is True
        assert "client_id=999000111222333444" in body["bot"]["invite_url"]
        first = FakeBot.instances[-1]
        assert first.token == GOOD_TOKEN and state.bot is first and state.scheduler.running

        # saving the same token again doesn't bounce the bot
        assert client.post("/api/discord/config", json={"guild_id": SERVER_ID}).json()["restarted"] is False

        # a new token: the old bot closes, a new one starts, no restart of Marquee
        r = client.post("/api/discord/config", json={"token": OTHER_TOKEN})
        assert r.status_code == 200 and r.json()["restarted"] is True
        assert first.closed and FakeBot.instances[-1].token == OTHER_TOKEN

        # remove it: bot stops
        r = client.post("/api/discord/config", json={"clear_token": True})
        assert r.json()["has_token"] is False and r.json()["bot"]["state"] == "off"
        assert state.bot is None and FakeBot.instances[-1].closed

        everything = json.dumps(client.get("/api/discord/config").json()) + client.get("/api/discord/overview").text
    for secret in (GOOD_TOKEN, OTHER_TOKEN):
        assert secret not in everything
        assert secret not in r.text
        assert secret not in caplog.text


def test_token_is_saved_in_settings_not_returned():
    state = make_state()
    with make_client(state) as client:
        client.post("/api/discord/config", json={"token": GOOD_TOKEN})
        assert state.db.meta["discord"]["token"] == GOOD_TOKEN
        assert GOOD_TOKEN not in client.get("/api/settings").text


def test_discord_refuses_a_token_discord_turns_down():
    state = make_state()
    with make_client(state) as client:
        r = client.post("/api/discord/config", json={"token": BAD_TOKEN})
        assert r.status_code == 400 and "turned your bot's token down" in r.json()["detail"]
        assert "discord" not in state.db.meta and state.bot is None
        r = client.post("/api/discord/config", json={"token": "not a token"})
        assert r.status_code == 400 and "doesn't look like a bot token" in r.json()["detail"]


def test_discord_unreachable_still_saves(monkeypatch):
    monkeypatch.setattr(botrunner, "TRANSPORT", discord_transport(fail=True))
    state = make_state()
    with make_client(state) as client:
        r = client.post("/api/discord/config", json={"token": GOOD_TOKEN})
        assert r.status_code == 200 and "keeps trying" in r.json()["note"]
        assert state.discord_token == GOOD_TOKEN


def test_bot_that_discord_refuses_at_login_says_so():
    state = make_state()

    async def go():
        await state.save_discord(token=BAD_TOKEN)
        await state.bot_runner.apply()
        for _ in range(50):
            if state.bot_runner.status()["state"] != "connecting":
                break
            await asyncio.sleep(0.01)
        st = state.bot_runner.status()
        await state.bot_runner.stop()
        return st

    st = asyncio.run(go())
    assert st["state"] == "bad_token" and "Reset Token" in st["error"] and BAD_TOKEN not in json.dumps(st)


def test_container_variable_wins_and_is_read_only():
    """Stack 36: DISCORD_TOKEN / GUILD_ID set in Portainer keep working as before."""
    state = make_state(token=GOOD_TOKEN, guild=int(SERVER_ID))
    asyncio.run(state.save_discord(token=OTHER_TOKEN, guild_id="111111111111111111"))  # ignored
    assert state.discord_token == GOOD_TOKEN and state.discord_guild_id == int(SERVER_ID)
    with make_client(state) as client:
        view = client.get("/api/discord/config").json()
        assert view["token_source"] == "env" and view["guild_source"] == "env"
        assert view["editable"] == {"token": False, "guild_id": False, "admins": True}
        r = client.post("/api/discord/config", json={"token": OTHER_TOKEN})
        assert r.status_code == 409 and "DISCORD_TOKEN" in r.json()["detail"]
        assert client.post("/api/discord/config", json={"clear_token": True}).status_code == 409
        r = client.post("/api/discord/config", json={"guild_id": "222222222222222222"})
        assert r.status_code == 409 and "GUILD_ID" in r.json()["detail"]
        # sending back the value it already has is fine, and admins stay editable
        r = client.post("/api/discord/config", json={"guild_id": SERVER_ID, "admins": [ADMIN_A]})
        assert r.status_code == 200 and r.json()["admins"] == [ADMIN_A]


def test_desktop_app_hands_its_token_over(monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    passed = make_state(token=GOOD_TOKEN)        # an app that still passes its own copy: it manages it
    assert passed.discord_token_source == "desktop" and passed.discord_editable("token") is False
    with make_client(passed) as client:
        r = client.post("/api/discord/config", json={"token": OTHER_TOKEN})
        assert r.status_code == 409 and "desktop app" in r.json()["detail"]
    kept = make_state()                          # 1.0.0's app passes none: Marquee keeps it, as in Docker
    assert kept.discord_editable("token") is True and kept.discord_token == ""
    asyncio.run(kept.save_discord(token=GOOD_TOKEN))
    assert kept.discord_token == GOOD_TOKEN and kept.discord_token_source == "settings"


def test_admin_ids_stay_exact():
    state = make_state()
    with make_client(state) as client:
        r = client.post("/api/discord/config", json={"admins": f"{ADMIN_A}, {ADMIN_B}"})
        assert r.json()["admins"] == [ADMIN_A, ADMIN_B]
        assert state.settings.authorized_user_ids == [int(ADMIN_A), int(ADMIN_B)]
        assert client.get("/api/settings").json()["authorized_user_ids"] == [ADMIN_A, ADMIN_B]
        assert client.post("/api/discord/config", json={"admins": "12, x"}).status_code == 400


# --------------------------------------------------------- setup state
def test_existing_install_counts_as_set_up():
    configured = make_state(settings=Settings(jellyfin_api_key="k"))
    asyncio.run(configured.load_setup())
    assert configured.setup_done and configured.setup_meta["how"] == "existing"
    fresh = make_state()
    asyncio.run(fresh.load_setup())
    assert not fresh.setup_done
    # a later key alone doesn't skip the rest of setup on the next start
    fresh.settings = Settings(jellyfin_api_key="k")
    asyncio.run(fresh.load_setup())
    assert not fresh.setup_done


def test_desktop_never_shows_web_setup(monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    asyncio.run(state.load_setup())
    assert state.setup_done


def fresh_client(**kw):
    state = make_state()
    asyncio.run(state.load_setup())
    asyncio.run(state.load_identity())
    return make_client(state, **kw), state


def test_setup_status_and_identity_on_a_fresh_server():
    client, state = fresh_client()
    with client:
        st = client.get("/api/setup").json()
        assert st["done"] is False and st["allowed"] is True and st["next"] == "jellyfin"
        assert st["claimed"] is False and st["mine"] is False
        assert st["steps"]["password"] == {"done": False, "set": False, "skipped": False,
                                           "min_length": authmod.MIN_PASSWORD}
        r = client.get("/api/identity")
        ident = r.json()
        assert r.headers["access-control-allow-origin"] == "*"
        assert ident["app"] == "marquee" and ident["setup_needed"] is True and ident["password"] is False
        assert ident["name"] == "Marquee"
        assert len(ident["id"]) == 16 and set(ident) == {"app", "name", "version", "api", "id", "setup_needed",
                                                         "setup_done", "password", "edition"}


@pytest.mark.parametrize("headers,code", [
    ({"X-Forwarded-For": "203.0.113.7"}, "proxy"),
    ({"CF-Connecting-IP": "203.0.113.7"}, "proxy"),
    ({"Forwarded": "for=192.168.1.20"}, "proxy"),          # even a LAN proxy
    ({"Host": "marquee.example.com"}, "host"),              # DNS rebinding
    ({"Origin": "http://evil.example"}, "origin"),
    ({"Origin": "null"}, "origin"),
])
def test_setup_refuses_proxies_other_sites_and_rebinding(headers, code):
    client, _ = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin/detect", json={}, headers=headers)
        body = r.json()
        assert r.status_code == 403 and body["ok"] is False and body["code"] == code
        assert body["error"] == body["detail"] == authmod.SETUP_REFUSALS[code]
        st = client.get("/api/setup", headers=headers).json()
        assert st["allowed"] is False and st["refusal"]["code"] == code


def test_setup_refuses_an_internet_client():
    client, _ = fresh_client(client=("203.0.113.9", 50000))
    with client:
        r = client.post("/api/setup/jellyfin/detect", json={})
        assert r.status_code == 403 and r.json()["code"] == "public"


def test_setup_allows_local_names_and_same_origin():
    for host in ("tower:8099", "nas.local:8099", "[fd00::5]:8099", "localhost:8099", "192.168.1.50"):
        client, _ = fresh_client()
        with client:
            r = client.post("/api/setup/discord", json={"skip": True},
                            headers={"Host": host, "Origin": f"http://{host}"})
            assert r.status_code == 200, (host, r.text)


def test_setup_wants_json():
    client, _ = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin/detect", content="x", headers={"Content-Type": "text/plain"})
        assert r.status_code == 415 and r.json()["code"] == "json"


# ------------------------------------------------------ Jellyfin step
class FakeJellyfin:
    """Enough of Jellyfin's API for setup: public info, sign-in, API keys."""

    def __init__(self, admin=True, product="Jellyfin Server"):
        self.admin = admin
        self.product = product
        self.keys = []
        self.logged_out = False

    def __call__(self, request: httpx.Request):
        path = request.url.path
        auth = request.headers.get("authorization", "")
        if request.url.host not in ("jf.test", "192.168.1.50"):
            raise httpx.ConnectError("[Errno -2] Name or service not known")
        if request.url.port != 8096:
            raise httpx.ConnectError("[Errno 111] Connection refused")
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Id": "jf-1", "ServerName": "Home server", "Version": "10.11.5",
                                             "ProductName": self.product})
        if path == "/Users/AuthenticateByName":
            body = json.loads(request.content)
            if body != {"Username": "admin", "Pw": "pw"}:
                return httpx.Response(401)
            return httpx.Response(200, json={"AccessToken": "session-token",
                                             "User": {"Policy": {"IsAdministrator": self.admin}}})
        if path == "/Auth/Keys" and request.method == "GET":
            assert 'Token="session-token"' in auth
            return httpx.Response(200, json={"Items": [{"AppName": "Marquee", "AccessToken": k, "DateCreated": str(i)}
                                                       for i, k in enumerate(self.keys)]})
        if path == "/Auth/Keys" and request.method == "POST":
            assert request.url.params.get("app") == "Marquee"
            self.keys.append("made-key")
            return httpx.Response(204)
        if path == "/Sessions/Logout":
            self.logged_out = True
            return httpx.Response(204)
        if path == "/System/Info":
            return httpx.Response(200 if 'Token="made-key"' in auth or 'Token="pasted-key"' in auth else 401, json={})
        return httpx.Response(404)


SIGN_IN = {"url": "http://jf.test:8096", "username": "admin", "password": "pw"}


def test_jellyfin_sign_in_makes_a_key_and_never_returns_it(monkeypatch):
    jf = FakeJellyfin()
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(jf))
    client, state = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin", json={"url": "jf.test:8096/web/#/home", "method": "signin",
                                                     "username": "admin", "password": "pw",
                                                     "public_url": "https://media.example.com/"})
        assert r.status_code == 200, r.text
        body = r.json()
        token = body.pop("setup_token")
        assert len(token) > 20 and r.cookies.get("mq_setup") == token
        assert body == {"ok": True, "url": "http://jf.test:8096", "name": "Home server", "version": "10.11.5",
                        "product": "Jellyfin Server", "public_url": "https://media.example.com"}
        assert "made-key" not in r.text and jf.logged_out
        assert state.settings.jellyfin_api_key == "made-key"
        assert state.settings.jellyfin_internal_url == "http://jf.test:8096"
        assert state.server_name == "Home server"
        st = client.get("/api/setup").json()
        assert st["next"] == "password" and st["steps"]["jellyfin"]["done"] and "made-key" not in json.dumps(st)
        assert st["claimed"] is True and st["mine"] is True
        # a second sign-in reuses the key instead of making another
        client.post("/api/setup/jellyfin", json=SIGN_IN)
        assert jf.keys == ["made-key"]


def test_jellyfin_test_call_saves_nothing(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin()))
    client, state = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin/test", json={"url": "jf.test"})      # :8096 added
        assert r.json() == {"ok": True, "url": "http://jf.test:8096", "name": "Home server", "version": "10.11.5",
                            "product": "Jellyfin Server", "key_ok": False}
        r = client.post("/api/setup/jellyfin/test", json={"url": "http://jf.test:8096", "api_key": "wrong"})
        assert r.status_code == 400 and "turned that API key down" in r.json()["error"]
        assert client.post("/api/setup/jellyfin/test", json={"url": "http://jf.test:8096",
                                                              "api_key": "pasted-key"}).json()["key_ok"] is True
        assert state.settings.jellyfin_api_key == "" and client.get("/api/setup").json()["claimed"] is False


def test_jellyfin_errors_say_what_to_do(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin(admin=False)))
    client, state = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin", json=SIGN_IN)
        assert r.status_code == 400 and "isn't a Jellyfin administrator" in r.json()["error"]
        r = client.post("/api/setup/jellyfin", json={**SIGN_IN, "password": "no"})
        assert "didn't accept that user name" in r.json()["error"]
        r = client.post("/api/setup/jellyfin", json={"url": "http://jf.test:8096", "method": "key", "api_key": "wrong"})
        assert "turned that API key down" in r.json()["error"]
        r = client.post("/api/setup/jellyfin", json={"url": "http://nowhere.test", "method": "key", "api_key": "k"})
        assert "Nothing answered" in r.json()["error"] and r.json()["code"] == "jellyfin"
        assert state.settings.jellyfin_api_key == ""
        r = client.post("/api/setup/jellyfin", json={"url": "http://jf.test:8096", "method": "key", "api_key": "pasted-key"})
        assert r.status_code == 200 and state.settings.jellyfin_api_key == "pasted-key"


def test_detect_tries_each_place_and_lists_a_server_once(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin()))
    monkeypatch.setattr(jfsetup, "candidates", lambda host, saved="": [
        {"url": "http://jellyfin:8096", "how": "a"}, {"url": f"http://{host}:8096", "how": "b"},
        {"url": "http://jf.test:8096", "how": "c"}])
    client, _ = fresh_client()
    with client:
        res = client.post("/api/setup/jellyfin/detect", json={}).json()
    assert res["ok"] is True
    assert [t["result"] for t in res["tried"]] == ["no_name", "found", "found"]
    assert res["tried"][0]["text"] == "no such name on this network"
    (found,) = res["found"]
    assert found["url"] == "http://192.168.1.50:8096" and found["also_at"] == ["http://jf.test:8096"]
    assert found["name"] == "Home server"


def test_an_emby_server_is_not_jellyfin(monkeypatch):
    """Marquee is for Jellyfin only: setup answers an Emby server like anything else that isn't Jellyfin."""
    jf = FakeJellyfin(product="Emby Server")
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(jf))
    monkeypatch.setattr(jfsetup, "candidates", lambda host, saved="": [{"url": "http://jf.test:8096", "how": "c"}])
    client, state = fresh_client()
    with client:
        res = client.post("/api/setup/jellyfin/detect", json={}).json()
        assert res["found"] == []
        assert [(t["result"], t["text"]) for t in res["tried"]] == [("not_jellyfin", "answered, but it isn't Jellyfin")]
        for path, body in (("/api/setup/jellyfin/test", {"url": "http://jf.test:8096"}),
                           ("/api/setup/jellyfin", SIGN_IN),
                           ("/api/setup/jellyfin", {"url": "http://jf.test:8096", "method": "key", "api_key": "pasted-key"})):
            r = client.post(path, json=body)
            assert r.status_code == 400 and r.json()["code"] == "jellyfin", (path, r.text)
            assert "answered, but it isn't Jellyfin" in r.json()["error"]
        assert "Emby" not in json.dumps(res) + r.text            # nothing names Emby back to the app
        assert jf.keys == [] and not jf.logged_out              # never signed in to it
        assert state.settings.jellyfin_api_key == "" and client.get("/api/setup").json()["claimed"] is False


def test_an_old_saved_emby_setting_still_loads_and_runs():
    from app.jellyfin.client import JellyfinClient

    saved = Settings(**{**Settings(jellyfin_api_key="k").model_dump(), "server_type": "emby"})
    assert saved.server_type == "emby"
    jf = JellyfinClient()
    jf.configure(internal_url="http://192.168.1.60:8096", public_url="", api_key="k", server_type=saved.server_type)
    h = jf._auth_headers()
    assert h["Authorization"].startswith('MediaBrowser Token="k"') and h["X-Emby-Token"] == "k"
    jf.configure(internal_url="http://192.168.1.60:8096", public_url="", api_key="k")
    assert "X-Emby-Token" not in jf._auth_headers()             # Jellyfin gets the MediaBrowser header only


def test_gateway_and_url_helpers(tmp_path, monkeypatch):
    route = tmp_path / "route"
    route.write_text("Iface\tDestination\tGateway\tFlags\neth0\t0012AC\t00000000\t0001\neth0\t00000000\t010012AC\t0003\n")
    assert jfsetup.gateway_ip(str(route)) == "172.18.0.1"
    assert jfsetup.gateway_ip(str(tmp_path / "missing")) is None
    assert jfsetup.normalize_url("192.168.1.50:8096/web/index.html#!/home") == "http://192.168.1.50:8096"
    assert jfsetup.normalize_url("https://user:pw@media.example.com/") == "https://media.example.com"
    assert jfsetup.normalize_url("ftp://x") == "" and jfsetup.normalize_url("http://x:99999") == ""
    assert jfsetup.with_default_port("http://nas") == ["http://nas", "http://nas:8096"]
    assert jfsetup.host_from_header("[fd00::5]:8099") == "fd00::5"
    assert jfsetup.host_from_header("tower:8099") == "tower"
    monkeypatch.setattr(jfsetup, "in_docker", lambda: True)
    monkeypatch.setattr(jfsetup, "gateway_ip", lambda: "172.18.0.1")
    urls = [c["url"] for c in jfsetup.candidates("192.168.1.50")]
    assert urls == ["http://jellyfin:8096", "http://192.168.1.50:8096", "http://host.docker.internal:8096",
                    "http://172.18.0.1:8096"]
    # localhost inside a container is the container itself: skipped
    assert "http://localhost:8096" not in [c["url"] for c in jfsetup.candidates("localhost")]
    monkeypatch.setattr(jfsetup, "in_docker", lambda: False)
    assert [c["url"] for c in jfsetup.candidates(None, "http://10.0.0.9:8096")] == [
        "http://10.0.0.9:8096", "http://localhost:8096"]


# ------------------------------------------------------------- the claim
def test_first_device_to_save_a_step_owns_setup(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin()))
    client, state = fresh_client()
    with client:
        token = client.post("/api/setup/jellyfin", json=SIGN_IN).json()["setup_token"]
        # another device: no claim cookie
        client.cookies.clear()
        r = client.post("/api/setup/password", json={"skip": True})
        assert r.status_code == 409 and r.json()["code"] == "claimed" and "another device" in r.json()["error"]
        assert client.get("/api/setup").json()["mine"] is False
        # looking around is still fine
        assert client.post("/api/setup/jellyfin/detect", json={}).status_code == 200
        # an app sends the token as a header
        r = client.post("/api/setup/password", json={"skip": True}, headers={"X-Setup-Token": token})
        assert r.status_code == 200 and "setup_token" not in r.json()
        # gone quiet for 15 minutes: someone else may take over
        state.setup_claim["until"] = 0
        r = client.post("/api/setup/discord", json={"skip": True})
        assert r.status_code == 200 and r.json()["setup_token"] != token


# ------------------------------------- password step, Discord step, finish
def test_full_setup_in_the_app_order(monkeypatch):
    """Jellyfin, then the password (an app gets its own token), then the bot, then finish."""
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin()))
    client, state = fresh_client()
    with client:
        assert client.post("/api/setup/finish", json={"no_password": True}).json()["code"] == "jellyfin"
        client.post("/api/setup/jellyfin", json=SIGN_IN)
        r = client.post("/api/setup/finish", json={})
        assert r.status_code == 409 and r.json()["code"] == "password"           # decide the password first
        r = client.post("/api/setup/password", json={"password": "short"})
        assert r.status_code == 400 and "10" in r.json()["error"] and not state.auth_hash
        r = client.post("/api/setup/password", json={"password": PASSWORD, "device_name": "Marquee Desktop on DESK-PC"})
        body = r.json()
        assert r.status_code == 200 and body["password"] is True and authmod.COOKIE_NAME in r.headers["set-cookie"]
        assert body["device"]["name"] == "Marquee Desktop on DESK-PC" and body["device"]["token"].startswith("mqd_")
        assert state.db.keys[0]["name"] == "Device: Marquee Desktop on DESK-PC"
        assert client.get("/api/setup").json()["next"] == "discord"

        r = client.post("/api/setup/discord", json={"token": BAD_TOKEN})
        assert r.status_code == 400 and r.json()["code"] == "bad_token"
        r = client.post("/api/setup/discord", json={"token": GOOD_TOKEN, "guild_id": SERVER_ID, "admins": ADMIN_A})
        assert r.status_code == 200 and r.json()["bot"]["state"] == "online" and GOOD_TOKEN not in r.text
        assert client.get("/api/setup").json()["next"] == "finish"

        r = client.post("/api/setup/finish", json={})
        assert r.status_code == 200 and r.json() == {"ok": True, "done": True, "password": True, "next": "/"}
        assert state.setup_done and state.auth_hash and state.setup_claim == {}

        # closed for good
        for path, body in (("/api/setup/jellyfin/detect", {}), ("/api/setup/finish", {"no_password": True}),
                           ("/api/setup/password", {"skip": True}), ("/api/setup/discord", {"skip": True})):
            r = client.post(path, json=body)
            assert r.status_code == 409 and r.json()["code"] == "done"
        st = client.get("/api/setup").json()
        assert st["done"] is True and st["steps"] is None and st["allowed"] is False
        assert client.get("/api/identity").json()["password"] is True
        assert client.get("/api/auth/status").json()["authed"] is True


def test_finish_in_one_go_and_skipping_the_rest(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(FakeJellyfin()))
    client, state = fresh_client()
    with client:
        client.post("/api/setup/jellyfin", json={"url": "http://jf.test:8096", "method": "key", "api_key": "pasted-key"})
        assert client.post("/api/setup/discord", json={"skip": True}).json()["skipped"] is True
        st = client.get("/api/setup").json()
        assert st["steps"]["discord"]["skipped"] is True and st["next"] == "password"
        r = client.post("/api/setup/finish", json={"no_password": True})
        assert r.json() == {"ok": True, "done": True, "password": False, "next": "/"}
        assert "mq_session" not in r.headers.get("set-cookie", "")
        assert state.setup_done and not state.auth_hash


def test_discord_step_when_the_container_sets_the_token():
    state = make_state(token=GOOD_TOKEN)
    asyncio.run(state.load_setup())
    with make_client(state) as client:
        r = client.post("/api/setup/discord", json={})
        assert r.status_code == 200 and r.json()["token_source"] == "env"


# ------------------------------------------------------- the whole app
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Edg/131.0 MarqueeDesktop/1.0.0"


def full_app(state, user_agent=DESKTOP_UA):
    """The whole app, as the Marquee desktop app sees it (console pages open only in the apps)."""
    from app.main import create_app

    app = create_app()
    app.state.marquee = state
    return TestClient(app, base_url="http://192.168.1.50:8099", follow_redirects=False,
                      headers={"User-Agent": user_agent})


def test_app_sends_a_fresh_server_to_setup_and_keeps_setup_posts_gated():
    state = make_state()
    asyncio.run(state.load_setup())
    asyncio.run(state.load_identity())
    client = full_app(state)
    for path in ("/", "/settings", "/live"):
        r = client.get(path)
        assert r.status_code == 302 and r.headers["location"] == "/setup"
    assert client.get("/setup").status_code == 200
    # a plain browser is told to use the app instead, setup page included
    browser = full_app(state, user_agent="Mozilla/5.0 (Windows NT 10.0) Chrome/131.0")
    for path in ("/", "/setup"):
        r = browser.get(path)
        assert r.status_code == 200 and r.headers["x-marquee-page"] == "get-app", path
    # once the password is set (step 2), setup calls need that sign-in too
    asyncio.run(state.set_password(PASSWORD))
    assert client.get("/api/setup").status_code == 200
    assert client.get("/api/identity").status_code == 200
    assert client.get("/api/healthz").json()["id"] == state.identity["id"]
    assert client.post("/api/setup/finish", json={"no_password": True}).status_code == 401
    assert client.get("/setup").headers["location"] == "/login?next=/setup"
    # once set up, /setup goes back to the console
    asyncio.run(state.finish_setup())
    asyncio.run(state.set_password(None))
    assert client.get("/setup").headers["location"] == "/"


def test_device_token_handoff_and_revoke():
    state = make_state()
    asyncio.run(state.load_setup())
    asyncio.run(state.load_identity())
    asyncio.run(state.finish_setup())
    client = full_app(state)
    # no password: an app needs no token
    r = client.post("/api/auth/device", json={"name": "Desk"})
    assert r.status_code == 409 and r.json()["code"] == "no_password"
    asyncio.run(state.set_password(PASSWORD))
    assert client.post("/api/auth/device", json={"name": "Desk"}).json()["code"] == "password"
    assert client.post("/api/auth/device", json={"name": "Desk", "password": "wrong"}).status_code == 401
    r = client.post("/api/auth/device", json={"name": "Marquee Desktop on DESK-PC", "password": PASSWORD})
    assert r.status_code == 200
    token = r.json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}

    # the gate takes it, for any console call
    assert client.get("/api/discord/config").status_code == 401
    assert client.get("/api/discord/config", headers=bearer).json()["ok"] is True
    assert client.get("/api/alerts", headers=bearer).status_code == 200
    # it can mint another (no password needed then) and shows with the API keys
    assert client.post("/api/auth/device", json={"name": "Laptop"}, headers=bearer).status_code == 200
    names = [k["name"] for k in client.get("/api/keys", headers=bearer).json()["keys"]]
    assert "Device: Marquee Desktop on DESK-PC" in names and token not in json.dumps(names)

    # hand-off: a one-time code signs a window in
    assert client.post("/api/auth/handoff").status_code == 401
    h = client.post("/api/auth/handoff", headers=bearer).json()
    assert h["ok"] and h["url"] == f"/api/auth/desktop?code={h['code']}&next=/" and h["expires_in"] == 60
    window = TestClient(client.app, base_url="http://192.168.1.50:8099", follow_redirects=False)
    r = window.get(f"/api/auth/desktop?code={h['code']}&next=/live")
    assert r.status_code == 302 and r.headers["location"] == "/live" and authmod.COOKIE_NAME in r.headers["set-cookie"]
    assert window.get("/api/auth/status").json()["authed"] is True
    again = TestClient(client.app, base_url="http://192.168.1.50:8099", follow_redirects=False)
    assert "set-cookie" not in again.get(f"/api/auth/desktop?code={h['code']}").headers   # used up

    # forget the server: the token stops working
    assert client.delete("/api/auth/device", headers=bearer).json()["ok"] is True
    assert client.get("/api/discord/config", headers=bearer).status_code == 401


# ------------------------------------------------------------- alerts
def test_alert_feed_cursor_and_restart():
    from app.alerts import AlertFeed

    feed = AlertFeed(SimpleNamespace())
    assert feed.since("") == {"cursor": f"{feed.boot}:0", "items": [], "reset": False}
    feed.add("warn", "A", "a", "/live")
    first = feed.since("")
    assert [i["title"] for i in first["items"]] == ["A"] and set(first["items"][0]) == {
        "id", "time", "level", "title", "text", "path", "key"}
    feed.add("crit", "B")
    nxt = feed.since(first["cursor"])
    assert [i["title"] for i in nxt["items"]] == ["B"] and nxt["reset"] is False
    assert feed.since(nxt["cursor"])["items"] == []
    other = feed.since("deadbeef:7")                      # a cursor from before a restart
    assert other["reset"] is True and len(other["items"]) == 2
    feed.add("nonsense", "C")
    assert feed.items[-1]["level"] == "info"


def test_alert_watcher_reports_changes_once():
    from app.alerts import AlertFeed

    status = {"state": "online", "user": "Marquee Bot", "error": ""}
    jf = SimpleNamespace(internal_url="http://jf", offline=False, offline_reason="")
    app = SimpleNamespace(bot_runner=SimpleNamespace(status=lambda: dict(status)), jellyfin=jf,
                          settings=SimpleNamespace(jellyfin_api_key="k"))
    feed = AlertFeed(app)
    feed.check()                                          # first look: baseline, nothing said
    assert list(feed.items) == []
    status["state"] = "connecting"
    jf.offline, jf.offline_reason = True, "Cannot reach Jellyfin"
    feed.check()                                          # one blip isn't news
    assert list(feed.items) == []
    feed.check()
    assert [(i["level"], i["title"]) for i in feed.items] == [
        ("warn", "The Discord bot is offline"), ("warn", "Jellyfin isn't answering")]
    feed.check()
    assert len(feed.items) == 2                           # still down: said once
    status["state"] = "online"
    jf.offline = False
    feed.check(); feed.check()
    assert [i["title"] for i in list(feed.items)[2:]] == ["The Discord bot is back online", "Jellyfin is back"]
    assert feed.items[2]["path"] == "/discord"


def test_lockout_and_drive_alerts_reach_the_feed():
    from app.alerts import AlertFeed
    from app.web.api import _alert_lockout

    state = make_state()
    state.alerts = AlertFeed(state)
    _alert_lockout(state, "192.168.1.66", 6, 60)
    item = state.alerts.items[-1]
    assert item["title"] == "Repeated failed sign-ins" and "192.168.1.66" in item["text"] and item["level"] == "warn"


def test_start_up_line_names_the_address(caplog):
    from app.main import _announce_address

    caplog.set_level(logging.INFO, logger="marquee")
    state = make_state()
    state.config.web_host, state.config.web_port = "127.0.0.1", 8099
    asyncio.run(state.load_setup())
    _announce_address(state)
    assert "isn't set up yet. Open the Marquee app" in caplog.text and "(http://127.0.0.1:8099)" in caplog.text


# ----------------------------------------------- addresses that redirect
class RedirectingJellyfin(FakeJellyfin):
    """http://media.test sends every path to https://media.test (a site behind an https proxy),
    http://old.test sends everything to another host, http://login.test to a login page."""

    def __init__(self):
        super().__init__()
        self.requests = []

    def __call__(self, request: httpx.Request):
        u = request.url
        self.requests.append((request.method, str(u)))
        if u.scheme == "http" and u.host in ("media.test", "login.test"):
            target = u.copy_with(scheme="https", port=None)
            if u.host == "login.test":
                target = httpx.URL("https://login.test/sso/login")
            return httpx.Response(301, headers={"Location": str(target)})
        if u.host == "old.test":
            return httpx.Response(301, headers={"Location": "https://new.test" + u.raw_path.decode()})
        if u.scheme == "https" and u.host == "media.test":
            inner = httpx.Request(request.method, u.copy_with(scheme="http", host="jf.test", port=8096),
                                  headers=request.headers, content=request.content)
            return super().__call__(inner)
        if u.host == "login.test":
            return httpx.Response(200, text="<html>Sign in</html>")
        raise httpx.ConnectError("[Errno -2] Name or service not known")


def test_sign_in_follows_an_http_to_https_redirect(monkeypatch):
    jf = RedirectingJellyfin()
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(jf))
    client, state = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin", json={"url": "http://media.test", "method": "signin",
                                                     "username": "admin", "password": "pw"})
        assert r.status_code == 200, r.text
        assert r.json()["url"] == "https://media.test"
        assert state.settings.jellyfin_internal_url == "https://media.test"   # saved where Jellyfin really is
        assert state.settings.jellyfin_api_key == "made-key"
        # the password went straight to https, never to the http address
        posts = [url for method, url in jf.requests if method == "POST"]
        assert posts and all(p.startswith("https://media.test/") for p in posts)


def test_key_check_follows_the_redirect_too(monkeypatch):
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(RedirectingJellyfin()))
    client, _ = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin/test", json={"url": "media.test", "api_key": "pasted-key"})
        assert r.status_code == 200 and r.json()["url"] == "https://media.test" and r.json()["key_ok"] is True
        r = client.post("/api/setup/jellyfin", json={"url": "http://media.test", "method": "key", "api_key": "wrong"})
        assert r.status_code == 400 and "turned that API key down" in r.json()["error"]


def test_redirects_elsewhere_are_explained_in_plain_words(monkeypatch):
    jf = RedirectingJellyfin()
    monkeypatch.setattr(jfsetup, "TRANSPORT", httpx.MockTransport(jf))
    client, state = fresh_client()
    with client:
        r = client.post("/api/setup/jellyfin", json={"url": "http://old.test", "method": "signin",
                                                     "username": "admin", "password": "pw"})
        body = r.json()
        assert r.status_code == 400
        assert body["error"] == "That address sends Marquee to https://new.test, so use that one."
        assert not any(m == "POST" for m, _ in jf.requests)        # no password went anywhere
        r = client.post("/api/setup/jellyfin/test", json={"url": "http://login.test"})
        assert "sends Marquee to https://login.test/sso/login, and that isn't Jellyfin" in r.json()["error"]
        for text in (body["error"], r.json()["error"]):
            assert "HTTP" not in text and "301" not in text
        assert state.settings.jellyfin_api_key == ""


def test_probe_reports_where_jellyfin_really_is():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(RedirectingJellyfin()),
                                     follow_redirects=True) as c:
            return [await jfsetup.probe(c, u) for u in ("http://media.test", "http://old.test")]

    found, moved = asyncio.run(go())
    assert found["result"] == "found" and found["url"] == "https://media.test" and found["typed"] == "http://media.test"
    assert jfsetup._result_text(found) == "found at https://media.test"
    assert moved["result"] == "moved" and jfsetup._result_text(moved) == "sends Marquee to https://new.test"


def test_docs_is_the_consoles_help_page_not_swagger():
    """A reload of /docs must open the console (its Help page), not FastAPI's Swagger UI."""
    state = make_state(settings=Settings(jellyfin_api_key="k"))
    asyncio.run(state.load_setup())                      # an installed server: no setup page
    client = full_app(state)
    for path in ("/docs", "/about"):
        r = client.get(path)
        assert r.status_code == 200 and "swagger" not in r.text.lower(), path
        assert "/static/app.js" in r.text, path          # the console page itself
    assert client.get("/redoc").status_code in (302, 404)
