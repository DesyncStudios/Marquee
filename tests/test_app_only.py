"""The console opens only in the Marquee apps; a browser gets the "get the app" page.

A front door, not a lock: the user agent decides which page you get, and the
password still guards the console and the API.
"""
import asyncio

import pytest
from starlette.testclient import TestClient

from app.models import Settings
from app.web import app_only

from test_setup_api import PASSWORD, make_state  # shared fakes (tests/ is on the path)

DESKTOP = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Edg/131.0 MarqueeDesktop/1.0.0"
ANDROID = "Mozilla/5.0 (Linux; Android 16; wv) AppleWebKit/537.36 Chrome/131.0 Mobile MarqueeAndroid/5.0"
BROWSER = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
CONSOLE_PAGES = ["/", "/live", "/activity", "/libraries", "/users", "/statistics", "/seerr", "/discord",
                 "/arrivals", "/broadcast", "/settings", "/docs", "/about", "/item/abc", "/user/u1", "/library/Movies", "/ip/1.2.3.4"]


@pytest.fixture(autouse=True)
def no_dev_switch(monkeypatch):
    monkeypatch.delenv("MARQUEE_ALLOW_BROWSER", raising=False)


def client_for(state, ua):
    from app.main import create_app

    app = create_app()
    app.state.marquee = state
    return TestClient(app, base_url="http://192.168.1.50:8099", follow_redirects=False, headers={"User-Agent": ua})


def installed(password=None):
    state = make_state(settings=Settings(jellyfin_api_key="k"))
    asyncio.run(state.load_setup())
    asyncio.run(state.load_identity())
    if password:
        asyncio.run(state.set_password(password))
    return state


def is_get_app(r):
    return r.status_code == 200 and r.headers.get("x-marquee-page") == "get-app" and "/static/app.js" not in r.text


def test_the_user_agent_markers():
    assert app_only.is_app({"user-agent": DESKTOP}) and app_only.is_app({"user-agent": ANDROID})
    for ua in (BROWSER, "", "curl/8.5.0", "Marquee", "MarqueeDesktop"):   # the slash is part of the marker
        assert not app_only.is_app({"user-agent": ua}), ua


@pytest.mark.parametrize("path", CONSOLE_PAGES)
def test_a_browser_gets_the_get_app_page(path):
    r = client_for(installed(), BROWSER).get(path)
    assert is_get_app(r), path
    assert "User-Agent" in r.headers["vary"] and r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("ua", [DESKTOP, ANDROID])
def test_the_apps_get_the_console(ua):
    c = client_for(installed(), ua)
    for path in CONSOLE_PAGES:
        r = c.get(path)
        assert r.status_code == 200 and "/static/app.js" in r.text and "x-marquee-page" not in r.headers, path
        assert "User-Agent" in r.headers["vary"]


def test_the_html_files_through_the_static_mount_are_gated_too():
    browser, desktop = client_for(installed(), BROWSER), client_for(installed(), DESKTOP)
    for name in ("index.html", "setup.html"):
        assert is_get_app(browser.get(f"/static/{name}")), name
        assert desktop.get(f"/static/{name}").headers.get("x-marquee-page") is None, name
    # everything else under /static is unchanged for browsers (the get-app page needs some of it)
    assert browser.get("/static/mix.css?v=1").status_code == 200
    assert browser.get("/static/img/marquee.svg").status_code == 200


def test_login_and_setup_pages_are_app_only():
    fresh = make_state()
    asyncio.run(fresh.load_setup())
    assert is_get_app(client_for(fresh, BROWSER).get("/setup"))
    assert client_for(fresh, DESKTOP).get("/setup").status_code == 200
    locked = installed(password=PASSWORD)
    b = client_for(locked, BROWSER)
    r = b.get("/settings")                       # the sign-in gate still runs first...
    assert r.status_code == 302 and r.headers["location"] == "/login?next=/settings"
    assert is_get_app(b.get("/login"))          # ...and its page is the get-app page in a browser
    d = client_for(locked, DESKTOP).get("/login")
    assert d.status_code == 200 and "Sign in" in d.text


def test_the_api_is_the_same_for_everyone():
    browser = client_for(installed(), BROWSER)
    for path in ("/api/healthz", "/api/health", "/api/identity", "/api/setup", "/favicon.ico"):
        assert browser.get(path).status_code == 200, path
    assert browser.get("/api/settings").status_code == 200          # no password: as open as before
    locked = client_for(installed(password=PASSWORD), BROWSER)
    assert locked.get("/api/identity").status_code == 200
    assert locked.get("/api/settings").status_code == 401           # the password is the real lock
    assert client_for(installed(password=PASSWORD), DESKTOP).get("/api/settings").status_code == 401


def test_home_screen_app_is_gone_but_old_installs_can_clean_up():
    browser = client_for(installed(), BROWSER)
    assert browser.get("/sw.js").status_code == 200                  # installed copies fetch it and unregister
    assert browser.get("/manifest.webmanifest").status_code != 200


def test_the_dev_switch_lets_a_browser_in(monkeypatch):
    monkeypatch.setenv("MARQUEE_ALLOW_BROWSER", "1")
    c = client_for(installed(), BROWSER)
    for path in ("/", "/settings", "/static/index.html"):
        r = c.get(path)
        assert r.status_code == 200 and "/static/app.js" in r.text, path


def test_the_desktop_window_signs_in_then_opens_the_console():
    """The hand-off code signs the app's window in, and that window gets the console."""
    state = installed(password=PASSWORD)
    app_client = client_for(state, DESKTOP)
    token = asyncio.run(_device_token(state))
    code = app_client.post("/api/auth/handoff", headers={"Authorization": f"Bearer {token}"}).json()["code"]
    r = app_client.get(f"/api/auth/desktop?code={code}&next=/live")
    assert r.status_code == 302 and r.headers["location"] == "/live"
    page = app_client.get("/live")
    assert page.status_code == 200 and "/static/app.js" in page.text


async def _device_token(state):
    from app.web.device_api import make_device_token

    return (await make_device_token(state, "Marquee Desktop on TEST-PC"))["token"]
