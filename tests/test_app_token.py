"""The standalone Marquee app talks to the server with its own token only.

The app shows its own screens and sends every call through a proxy that adds
``Authorization: Bearer <app token>`` (and the MarqueeDesktop user agent). So
every route the console reaches must take that token exactly the way it takes
the ``mq_session`` cookie: the same answer for the same call.
"""
import asyncio
import re

import pytest
from starlette.requests import Request
from starlette.routing import Mount
from starlette.testclient import TestClient

from app.web import auth as authmod

from test_app_only import DESKTOP, installed  # shared fakes (tests/ is on the path)
from test_setup_api import PASSWORD

BASE = "http://192.168.1.50:8099"


@pytest.fixture(autouse=True)
def no_dev_switch(monkeypatch):
    monkeypatch.delenv("MARQUEE_ALLOW_BROWSER", raising=False)


def _token(state, name="Marquee Desktop on TEST-PC"):
    from app.web.device_api import make_device_token

    return asyncio.run(make_device_token(state, name))["token"]


def _clients(state, token):
    from app.main import create_app

    app = create_app()
    app.state.marquee = state
    kw = dict(base_url=BASE, follow_redirects=False, raise_server_exceptions=False)
    anon = TestClient(app, headers={"User-Agent": DESKTOP}, **kw)
    cookie = TestClient(app, headers={"User-Agent": DESKTOP}, **kw)
    cookie.cookies.set(authmod.COOKIE_NAME, authmod.make_token(state.auth_secret))
    bearer = TestClient(app, headers={"User-Agent": DESKTOP, "Authorization": f"Bearer {token}"}, **kw)
    return app, anon, cookie, bearer


def _open(path):
    from app.main import _OPEN_EXACT, _OPEN_PREFIX

    return path in _OPEN_EXACT or path.startswith(_OPEN_PREFIX)


def _calls(app):
    """Every route and method the app serves, with path parameters filled in.

    The pages are the app's own routes; the API comes from its schema (every
    /api route is in it), which also reaches into the routers it includes.
    """
    found = set()
    for route in app.routes:
        if isinstance(route, Mount) or not getattr(route, "methods", None):
            continue
        found |= {(m, route.path) for m in route.methods - {"HEAD"}}
    for path, ops in app.openapi()["paths"].items():
        found |= {(m.upper(), path) for m in ops if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE")}
    return sorted((m, re.sub(r"\{[^}]+\}", "999", p)) for m, p in found)


# Never run against a fake: the live stream never ends (it has its own test below).
SKIP = {("GET", "/api/live/stream")}


@pytest.fixture
def offline(monkeypatch):
    """Routes that call Jellyfin (Settings' "Test connection") get a refused connection, not the network."""
    import functools

    import httpx

    def refuse(request):
        raise httpx.ConnectError("offline (test)", request=request)

    monkeypatch.setattr(httpx, "AsyncClient",
                        functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(refuse)))


def test_every_console_route_takes_the_app_token_like_the_session_cookie(offline):
    state = installed(password=PASSWORD)
    token = _token(state)
    app, anon, cookie, bearer = _clients(state, token)
    checked = []
    for method, path in _calls(app):
        if _open(path) or (method, path) in SKIP:
            continue
        body = {} if method in ("POST", "PUT", "PATCH") else None
        a = anon.request(method, path, json=body)
        c = cookie.request(method, path, json=body)
        b = bearer.request(method, path, json=body)
        # signed out: the API says 401, a page goes to the sign-in page
        if path.startswith("/api/"):
            assert a.status_code == 401, (method, path, a.status_code)
        else:
            assert a.status_code == 302 and a.headers["location"].startswith("/login"), (method, path)
        # the token gets exactly what the cookie gets
        assert b.status_code == c.status_code, (method, path, c.status_code, b.status_code)
        assert b.status_code != 401 and not (b.headers.get("location") or "").startswith("/login"), (method, path)
        checked.append((method, path))
    assert len(checked) > 100, len(checked)          # the sweep really covered the API (119 calls today)
    for must in [("GET", "/api/backup/download"), ("POST", "/api/backup/restore-upload"),
                 ("GET", "/api/jfimg/999"), ("GET", "/api/discord/uploads/999"),
                 ("POST", "/api/discord/uploads"), ("GET", "/api/seerr/overview"),
                 ("POST", "/api/import/jellystat"), ("GET", "/api/alerts"), ("GET", "/")]:
        assert must in checked, must
    # the token still works afterwards (nothing in the sweep revoked it)
    assert bearer.get("/api/discord/config").status_code == 200


def test_a_server_error_stays_an_error_for_the_app():
    """A route that fails must not read as 'auth required': the app would ask to sign in again."""
    state = installed(password=PASSWORD)
    _, _, cookie, bearer = _clients(state, _token(state))

    async def broken(*a, **k):
        raise RuntimeError("the database is having a moment")

    state.db.delete_playback = broken
    for client in (cookie, bearer):
        r = client.delete("/api/activity/999")
        assert r.status_code == 500, r.status_code
    assert bearer.get("/api/auth/status").json()["authed"] is True   # and the token is still good


def test_the_static_files_take_the_token_too():
    state = installed(password=PASSWORD)
    _, anon, cookie, bearer = _clients(state, _token(state))
    for path in ("/static/app.js?v=1", "/static/mix.js", "/static/mix-app.css"):
        assert anon.get(path).status_code == 302
        assert cookie.get(path).status_code == bearer.get(path).status_code == 200, path


def test_the_live_stream_takes_the_token(monkeypatch):
    state = installed(password=PASSWORD)
    _, anon, cookie, bearer = _clients(state, _token(state))

    async def gone(self):  # the client hangs up after the first event
        return True

    monkeypatch.setattr(Request, "is_disconnected", gone)
    assert anon.get("/api/live/stream").status_code == 401
    for client in (cookie, bearer):
        r = client.get("/api/live/stream")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        assert r.text.startswith("retry: 5000")


def test_auth_status_knows_the_token():
    state = installed(password=PASSWORD)
    token = _token(state)
    _, anon, _, bearer = _clients(state, token)
    assert anon.get("/api/auth/status").json()["authed"] is False
    s = bearer.get("/api/auth/status").json()
    assert s == {"enabled": True, "authed": True, "min_length": authmod.MIN_PASSWORD, "weak": False}
    wrong = anon.get("/api/auth/status", headers={"Authorization": "Bearer mqd_not-a-token"})
    assert wrong.json()["authed"] is False
    assert bearer.delete("/api/auth/device").json()["ok"] is True        # the app forgets this server
    assert bearer.get("/api/auth/status").json()["authed"] is False
    assert bearer.get("/api/overview").status_code == 401


def test_no_password_means_no_token_needed():
    state = installed()
    _, anon, _, bearer = _clients(state, "mqd_left-over-from-before")
    assert bearer.get("/api/auth/status").json() == {"enabled": False, "authed": True,
                                                     "min_length": authmod.MIN_PASSWORD}
    assert anon.get("/api/discord/config").status_code == bearer.get("/api/discord/config").status_code == 200


def test_the_app_changes_the_password_with_its_token():
    state = installed(password=PASSWORD)
    token = _token(state)
    phone = _token(state, "Marquee for Android")
    script = "a-script-key-from-settings"
    asyncio.run(state.db.create_api_key("Homepage widget", script))
    _, anon, cookie, bearer = _clients(state, token)
    new = "a brand new password 42"
    # signed out: no
    assert anon.post("/api/auth/password", json={"current_password": PASSWORD,
                                                 "new_password": new}).status_code == 401
    # with the token it still needs the current password
    assert bearer.post("/api/auth/password", json={"new_password": new}).status_code == 403
    assert bearer.post("/api/auth/password", json={"current_password": "wrong one here",
                                                   "new_password": new}).status_code == 403
    r = bearer.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 200 and r.json() == {"enabled": True}
    assert authmod.COOKIE_NAME not in (r.headers.get("set-cookie") or "")  # an app gets no cookie
    # the app's own token keeps working; every other sign-in from before ends:
    # the session cookies and the other apps' tokens. A script's API key stays.
    assert bearer.get("/api/discord/config").status_code == 200
    assert cookie.get("/api/discord/config").status_code == 401
    assert anon.get("/api/discord/config", headers={"Authorization": f"Bearer {phone}"}).status_code == 401
    assert anon.get("/api/discord/config", headers={"x-api-token": script}).status_code == 200
    assert authmod.verify_password(new, state.auth_hash)


def test_a_password_change_in_a_window_or_turning_login_off_ends_every_app_sign_in():
    state = installed(password=PASSWORD)
    desk, phone = _token(state), _token(state, "Marquee for Android")
    asyncio.run(state.db.create_api_key("Homepage widget", "a-script-key-from-settings"))
    _, anon, cookie, _ = _clients(state, desk)
    new = "a brand new password 42"
    r = cookie.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 200 and authmod.COOKIE_NAME in r.headers["set-cookie"]   # the window stays in
    for t in (desk, phone):
        assert anon.get("/api/alerts", headers={"Authorization": f"Bearer {t}"}).status_code == 401
    # an app signs in again with the new password, then turns login off: no app token survives
    again = asyncio.run(_mint(state))
    app_client = _clients(state, again)[3]
    assert app_client.post("/api/auth/password", json={"current_password": new, "new_password": ""}).json() == {"enabled": False}
    names = [k["name"] for k in asyncio.run(state.db.list_api_keys())]
    assert names == ["Homepage widget"]
    # with login off nothing needs a token; turning it on again doesn't bring old ones back
    assert app_client.get("/api/alerts").status_code == 200
    asyncio.run(state.set_password(new))
    assert app_client.get("/api/alerts").status_code == 401


def test_the_android_app_cookie_plus_api_key_works_as_before():
    """Android sends its mq_session cookie (from POST /api/auth/login) and, when the user typed one,
    an API key as x-api-token, with MarqueeAndroid/ in the user agent. A password change from its
    bundled console must hand it the new cookie, and leave its key alone."""
    from app.main import create_app

    from test_app_only import ANDROID

    state = installed(password=PASSWORD)
    key = "widget-key-typed-into-the-app"
    asyncio.run(state.db.create_api_key("Phone widgets", key))
    app = create_app()
    app.state.marquee = state
    phone = TestClient(app, base_url=BASE, follow_redirects=False, raise_server_exceptions=False,
                       headers={"User-Agent": ANDROID, "x-api-token": key})
    assert phone.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200   # stores mq_session
    assert phone.get("/api/auth/status").json()["authed"] is True
    assert phone.get("/api/discord/config").status_code == 200
    new = "a brand new password 42"
    r = phone.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 200 and authmod.COOKIE_NAME in r.headers["set-cookie"]       # the new session
    assert phone.get("/api/discord/config").status_code == 200
    keys = [k["key"] for k in asyncio.run(state.db.list_api_keys())]
    assert key in keys                                                                    # the key stays
    assert phone.post("/api/auth/logout").status_code == 200


async def _mint(state):
    from app.web.device_api import make_device_token

    return (await make_device_token(state, "Marquee Desktop on TEST-PC"))["token"]


def test_last_used_is_written_once_a_minute_and_revoking_is_instant(tmp_path):
    from app.db import Database

    async def run():
        db = Database(str(tmp_path / "marquee.db"))
        await db.connect()
        try:
            kid = await db.create_api_key("Device: Test", "mqd_abc")
            assert await db.api_key_valid("mqd_abc")
            first = (await db.list_api_keys())[0]["last_used"]
            assert first
            await db.conn.execute("UPDATE api_keys SET last_used = 'marker' WHERE id = ?", (kid,))
            await db.conn.commit()
            for _ in range(5):                       # within the minute: checked, not rewritten
                assert await db.api_key_valid("mqd_abc")
            assert (await db.list_api_keys())[0]["last_used"] == "marker"
            db.KEY_TOUCH_SECONDS = 0                 # a minute later: written again
            assert await db.api_key_valid("mqd_abc")
            assert (await db.list_api_keys())[0]["last_used"] != "marker"
            await db.delete_api_key(kid)             # revoked: refused on the very next call
            assert not await db.api_key_valid("mqd_abc")
            assert not await db.api_key_valid("")
        finally:
            await db.close()

    asyncio.run(run())
