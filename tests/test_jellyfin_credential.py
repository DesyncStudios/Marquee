"""Marquee reaches Jellyfin with a real API key, never a user's sign-in token (1.0.1).

A small fake Jellyfin 12.4: API keys, users' sign-in tokens (admin or not), the Devices table,
and switches to make any step fail. Each test is one branch of app/jellyfin/credential.py.
"""
import asyncio
import json
import logging

import httpx
import pytest

from app.jellyfin import credential as cred_mod
from app.jellyfin.credential import FAILED, LEFT_ALONE, NOT_ADMIN, SWITCHED
from app.models import Settings

from test_setup_api import fakes, make_client, make_state  # noqa: F401 (fakes: autouse)

URL = "http://jf.test:8096"
OLD = "signin-token-0000000000000000000"       # a user's sign-in token (a Devices row)
KEY = "existing-key-1111111111111111111"       # an API key made earlier


class FakeJellyfin:
    """As Jellyfin 12.4 behaves here: GET /Devices never shows a row's token; a request with a
    sign-in token writes the header's device name and version onto that token's row, while its app
    name stays what the sign-in said; signing out deletes only that token's row."""

    def __init__(self):
        self.keys = [{"AppName": "Jellystat", "AccessToken": "other-app-key", "DateCreated": "2026-01-01"}]
        self.users = {OLD: {"admin": True, "id": "u-admin", "name": "admin"}}   # sign-in token -> its user
        self.devices = [{"Id": "marquee-server", "Name": "Marquee Server", "AppName": "Marquee",
                         "AppVersion": "0.9.0", "LastUserId": "u-admin", "LastUserName": "admin", "_token": OLD}]
        self.calls = []
        self.fail = set()                         # "make", "list-new", "sessions", "logout", "down"
        self.logged_out = []
        self.made = 0
        self.device_ids = set()                   # the DeviceId each request's header carried

    @staticmethod
    def field(request, name):
        auth = request.headers.get("authorization", "")
        key = f'{name}="'
        return auth.split(key, 1)[1].split('"', 1)[0] if key in auth else ""

    def __call__(self, request: httpx.Request):
        if "down" in self.fail:
            raise httpx.ConnectError("[Errno 111] Connection refused")
        tok, path, method = self.field(request, "Token"), request.url.path, request.method
        self.calls.append((method, path))
        self.device_ids.add(self.field(request, "DeviceId"))
        is_key = any(k["AccessToken"] == tok for k in self.keys)
        user = self.users.get(tok)
        if not (is_key or user):
            return httpx.Response(401)
        if user:                                  # AuthorizationContext.cs:163, 176
            for d in self.devices:
                if d["_token"] == tok:
                    d["Name"] = self.field(request, "Device") or d["Name"]
                    d["AppVersion"] = self.field(request, "Version") or d["AppVersion"]
        admin = is_key or user["admin"]
        if path == "/Users/Me" and method == "GET":
            if is_key:
                return httpx.Response(400)        # an API key has no user
            return httpx.Response(200, json={"Id": user["id"], "Name": user["name"]})
        if path == "/Auth/Keys" and method == "GET":
            if not admin:
                return httpx.Response(403)
            listed = [k for k in self.keys if not ("list-new" in self.fail and k["AccessToken"].startswith("made-"))]
            return httpx.Response(200, json={"Items": listed, "TotalRecordCount": len(listed)})
        if path == "/Auth/Keys" and method == "POST":
            if not admin:
                return httpx.Response(403)
            if "make" in self.fail:
                return httpx.Response(500)
            self.made += 1
            self.keys.append({"AppName": request.url.params.get("app"), "AccessToken": f"made-key-{self.made:026d}",
                              "DateCreated": f"2026-11-29T20:0{self.made}:00Z"})
            return httpx.Response(204)
        if path in ("/System/Info", "/Sessions") and method == "GET":
            if path == "/Sessions" and "sessions" in self.fail and tok.startswith("made-"):
                return httpx.Response(500)
            return httpx.Response(200, json={} if path == "/System/Info" else [])
        if path == "/Devices" and method == "GET":
            if not admin:
                return httpx.Response(403)
            rows = [{**{k: v for k, v in d.items() if k != "_token"}, "AccessToken": None} for d in self.devices]
            return httpx.Response(200, json={"Items": rows})
        if path == "/Sessions/Logout" and method == "POST":
            if "logout" in self.fail:
                raise httpx.ConnectError("[Errno 111] Connection refused")
            self.logged_out.append(tok)
            self.devices = [d for d in self.devices if d["_token"] != tok]
            self.users.pop(tok, None)
            return httpx.Response(204)
        return httpx.Response(404)

    def posts(self, path):
        return [c for c in self.calls if c == ("POST", path)]


@pytest.fixture
def jf(monkeypatch):
    fake = FakeJellyfin()
    monkeypatch.setattr(cred_mod, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def state_with(token):
    return make_state(settings=Settings(jellyfin_internal_url=URL, jellyfin_api_key=token))


def run(state, **kw):
    return asyncio.run(cred_mod.get(state).check(**kw))


def no_secrets(*things):
    text = json.dumps(things, default=str)
    for secret in (OLD, KEY, "made-key-"):
        assert secret not in text


# ------------------------------------------------------------------ branches
def test_already_an_api_key_nothing_happens(jf):
    jf.keys.append({"AppName": "Marquee", "AccessToken": KEY, "DateCreated": "2026-09-01"})
    state = state_with(KEY)
    v = run(state)
    assert v == {"kind": "api_key", "status": "", "message": "", "can_switch": False}
    assert state.settings.jellyfin_api_key == KEY
    assert not jf.posts("/Auth/Keys") and not jf.posts("/Sessions/Logout")


def test_an_admin_sign_in_is_switched_to_a_key_then_signed_out(jf, caplog):
    caplog.set_level(logging.INFO)
    state = state_with(OLD)
    v = run(state)
    assert v == {"kind": "api_key", "status": "switched", "message": SWITCHED, "can_switch": False}
    new = state.settings.jellyfin_api_key
    assert new.startswith("made-key-") and new != OLD
    assert state.db.settings["jellyfin_api_key"] == new                   # saved
    assert jf.logged_out == [OLD] and jf.devices == []                    # the Devices row is gone
    order = [c for c in jf.calls if c[0] == "POST"]
    assert order == [("POST", "/Auth/Keys"), ("POST", "/Sessions/Logout")]
    i_logout = jf.calls.index(("POST", "/Sessions/Logout"))
    assert ("GET", "/System/Info") in jf.calls[:i_logout] and ("GET", "/Sessions") in jf.calls[:i_logout]
    assert not state.db.meta.get("jellyfin_credential")                  # no sign-out owed
    no_secrets(v, caplog.text)
    assert run(state) == v                                                # checking again: still says it


def test_making_the_key_fails_keeps_the_old_sign_in_and_signs_nothing_out(jf, caplog):
    jf.fail.add("make")
    state = state_with(OLD)
    v = run(state)
    assert v == {"kind": "sign_in", "status": "failed", "message": FAILED, "can_switch": True}
    assert state.settings.jellyfin_api_key == OLD and not jf.logged_out and jf.devices
    assert "couldn't switch" in caplog.text and OLD not in caplog.text
    jf.fail.clear()                                                       # "Switch now" once it works
    client = make_client(state)
    r = client.post("/api/jellyfin/credential/switch")
    assert r.status_code == 200 and r.json()["status"] == "switched"
    assert jf.logged_out == [OLD]
    no_secrets(r.json())


def test_a_new_key_that_isnt_listed_or_doesnt_work_is_never_used(jf):
    jf.fail.add("list-new")
    state = state_with(OLD)
    assert run(state)["status"] == "failed"
    assert state.settings.jellyfin_api_key == OLD and not jf.logged_out
    jf.fail = {"sessions"}
    assert run(state)["status"] == "failed"
    assert state.settings.jellyfin_api_key == OLD and not jf.logged_out


def test_a_sign_in_without_admin_rights_says_so(jf):
    jf.users[OLD]["admin"] = False
    state = state_with(OLD)
    v = run(state)
    assert v == {"kind": "sign_in", "status": "not_admin", "message": NOT_ADMIN, "can_switch": True}
    assert NOT_ADMIN == ("Marquee is signed in as a user instead of using an API key. Paste an API key "
                         "from Jellyfin → Dashboard → API Keys.")
    assert not jf.posts("/Auth/Keys") and not jf.logged_out and state.settings.jellyfin_api_key == OLD


def test_a_sign_in_that_isnt_marquees_is_left_signed_in(jf):
    jf.devices[0]["AppName"] = "Jellyfin Web"                            # someone's browser sign-in, pasted
    state = state_with(OLD)
    v = run(state)
    assert v == {"kind": "api_key", "status": "left_alone", "message": LEFT_ALONE, "can_switch": False}
    assert state.settings.jellyfin_api_key.startswith("made-key-")
    assert not jf.logged_out and jf.devices                               # nothing signed out


def test_a_sign_out_that_fails_is_retried_at_the_next_check(jf):
    jf.fail.add("logout")
    state = state_with(OLD)
    v = run(state)
    assert v["status"] == "switched" and state.settings.jellyfin_api_key.startswith("made-key-")
    assert state.db.meta["jellyfin_credential"]["pending_logout"] == OLD and not jf.logged_out
    jf.fail.clear()
    run(state)                                                            # e.g. the next start
    assert jf.logged_out == [OLD] and not state.db.meta.get("jellyfin_credential")


def test_jellyfin_not_answering_changes_nothing_and_is_tried_again(jf):
    jf.fail.add("down")
    state = state_with(OLD)
    tried = []
    real = cred_mod.Credential.check

    async def counted(self, **kw):
        tried.append(1)
        if len(tried) == 2:
            jf.fail.clear()                                               # Jellyfin is back
        return await real(self, **kw)

    cred_mod.Credential.check = counted
    try:
        asyncio.run(cred_mod.check_soon(state, (0.0, 0.0, 0.0)))
    finally:
        cred_mod.Credential.check = real
    assert len(tried) == 2                                                # stopped once it answered
    assert cred_mod.get(state).view()["status"] == "switched"


def test_a_wrong_key_or_no_jellyfin_is_left_to_test_connection(jf):
    state = state_with("not-a-known-token")
    assert run(state) == {"kind": "unknown", "status": "", "message": "", "can_switch": False}
    assert not jf.posts("/Auth/Keys")
    empty = make_state(settings=Settings(jellyfin_internal_url=URL, jellyfin_api_key=""))
    assert run(empty)["kind"] == "unknown"


def test_settings_carry_the_state_without_secrets(jf):
    state = state_with(OLD)
    client = make_client(state)
    body = client.get("/api/settings").json()
    assert body["jellyfin_credential"] == {"kind": "unknown", "status": "", "message": "", "can_switch": False}
    assert body["jellyfin_api_key"] == "" and OLD not in json.dumps(body)
    assert client.get("/api/jellyfin/credential").json()["kind"] == "unknown"


def test_a_second_look_alike_row_of_another_app_means_leave_it(jf):
    """Two rows of that user carry Marquee's name and version, one made by another app: it can't be
    told which one the token is, so nothing is signed out."""
    from app import __version__

    jf.devices.append({"Id": "browser-1", "Name": "Marquee", "AppName": "Jellyfin Web", "AppVersion": __version__,
                       "LastUserId": "u-admin", "LastUserName": "admin", "_token": "browser-token"})
    state = state_with(OLD)
    assert run(state)["status"] == "left_alone" and not jf.logged_out


def test_marquees_key_has_its_own_device_id(jf):
    """Signing a sign-in out ends every session with that sign-in's device id, so Marquee's key
    traffic never shares one (else the sign-out would close Marquee's own live socket)."""
    from app.jellyfin.client import DEVICE_ID, JellyfinClient

    c = JellyfinClient()
    c.configure(internal_url=URL, public_url="", api_key="k")
    assert f'DeviceId="{DEVICE_ID}"' in c._auth_headers()["Authorization"] and DEVICE_ID == "marquee-api-key"
    asyncio.run(c.close())
    state = state_with(OLD)
    run(state)
    assert jf.device_ids == {DEVICE_ID}
    assert all(d["Id"] != DEVICE_ID for d in FakeJellyfin().devices)
