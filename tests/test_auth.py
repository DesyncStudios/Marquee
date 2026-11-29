"""Login hardening: throttle, password rules, client/HTTPS detection, and the endpoints."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.state import AppState
from app.web import auth as authmod
from app.web.api import router


# ------------------------------------------------------------- LoginLimiter
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_five_free_failures_then_lockout_doubles():
    clock = Clock()
    lim = authmod.LoginLimiter(clock=clock)
    for i in range(1, 6):
        assert lim.failed("1.2.3.4") == (i, 0)
        assert lim.retry_after("1.2.3.4") == 0
    n, lock = lim.failed("1.2.3.4")              # 6th wrong password
    assert (n, lock) == (6, 60)
    assert 59 <= lim.retry_after("1.2.3.4") <= 61
    assert lim.retry_after("5.6.7.8") == 0        # other clients unaffected
    clock.t += 61
    assert lim.retry_after("1.2.3.4") == 0
    assert lim.failed("1.2.3.4")[1] == 120        # 7th: doubled
    clock.t += 121
    assert lim.failed("1.2.3.4")[1] == 240


def test_lock_is_capped_and_window_forgets():
    clock = Clock()
    lim = authmod.LoginLimiter(clock=clock)
    for _ in range(30):
        _, lock = lim.failed("a")
    assert lock == lim.MAX_LOCK
    clock.t += lim.WINDOW + 1                      # old failures expire
    assert lim.failed("a") == (1, 0)


def test_success_clears_client():
    lim = authmod.LoginLimiter(clock=Clock())
    for _ in range(6):
        lim.failed("a")
    assert lim.retry_after("a") > 0
    lim.succeeded("a")
    assert lim.retry_after("a") == 0
    assert lim.failed("a") == (1, 0)


def test_global_slowdown_without_locking_others():
    lim = authmod.LoginLimiter(clock=Clock())
    for i in range(lim.GLOBAL_LIMIT):
        lim.failed(f"10.0.0.{i}")                  # one failure each: nobody locked
    assert lim.slow() is True
    assert all(lim.retry_after(f"10.0.0.{i}") == 0 for i in range(lim.GLOBAL_LIMIT))


def test_client_table_is_bounded():
    lim = authmod.LoginLimiter(clock=Clock())
    lim.MAX_CLIENTS = 10
    for i in range(50):
        lim.failed(f"ip{i}")
    assert len(lim._fails) == 10


# ---------------------------------------------------------- password rules
def test_password_rules():
    assert authmod.password_problem("short") is not None
    assert authmod.password_problem("password") is not None
    assert authmod.password_problem("aaaaaaaaaaaa") is not None        # too few distinct characters
    assert authmod.password_problem("administrator") is not None
    assert authmod.password_problem("velvet curtain 1927") is None


# --------------------------------------------------- client ip / https
def req(peer, headers=None, scheme="http"):
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers={k.lower(): v for k, v in (headers or {}).items()},
                           url=SimpleNamespace(scheme=scheme))


def test_client_ip_trusts_forwarding_only_from_private_peers():
    # through the tunnel: cloudflared is on a private/Docker address
    assert authmod.client_ip(req("172.18.0.5", {"CF-Connecting-IP": "203.0.113.9"})) == "203.0.113.9"
    assert authmod.client_ip(req("192.168.1.20", {"X-Forwarded-For": "198.51.100.7, 10.0.0.1"})) == "198.51.100.7"
    # a public peer can't pick its own identity
    assert authmod.client_ip(req("203.0.113.50", {"CF-Connecting-IP": "1.1.1.1"})) == "203.0.113.50"
    assert authmod.client_ip(req("192.168.1.20")) == "192.168.1.20"


def test_is_https():
    assert authmod.is_https(req("172.18.0.5", {"X-Forwarded-Proto": "https"})) is True
    assert authmod.is_https(req("172.18.0.5", {"CF-Visitor": '{"scheme":"https"}'})) is True
    assert authmod.is_https(req("192.168.1.20")) is False                       # plain LAN
    assert authmod.is_https(req("203.0.113.50", {"X-Forwarded-Proto": "https"})) is False
    assert authmod.is_https(req("203.0.113.50", scheme="https")) is True


# ------------------------------------------------------------- endpoints
class FakeDB:
    def __init__(self):
        self.meta = {}

    async def get_meta(self, key):
        return self.meta.get(key)

    async def set_meta(self, key, data):
        self.meta[key] = data

    # no API keys or app tokens in these tests
    async def list_api_keys(self):
        return []

    async def api_key_valid(self, key):
        return False


PASSWORD = "velvet curtain 1927"


def make_client(password=PASSWORD):
    state = AppState(None, FakeDB())
    asyncio.run(state.load_auth())
    asyncio.run(state.set_password(password))
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    return TestClient(app), state


def test_lockout_on_the_login_endpoint():
    client, state = make_client()
    for _ in range(5):
        r = client.post("/api/auth/login", json={"password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"password": "wrong"})
    assert r.status_code == 429
    assert 59 <= int(r.headers["retry-after"]) <= 61
    assert "Try again in" in r.json()["detail"]
    # even the right password waits out the lockout
    r = client.post("/api/auth/login", json={"password": PASSWORD})
    assert r.status_code == 429


def test_secure_cookie_only_over_https():
    client, _ = make_client()
    r = client.post("/api/auth/login", json={"password": PASSWORD}, headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    client2, _ = make_client()
    r2 = client2.post("/api/auth/login", json={"password": PASSWORD})
    assert r2.status_code == 200 and "secure" not in r2.headers["set-cookie"].lower()


def test_short_existing_password_is_flagged_weak():
    client, state = make_client(password="x")      # set before the minimum existed
    r = client.post("/api/auth/login", json={"password": "x"})
    assert r.status_code == 200
    assert state.auth_weak is True
    st = client.get("/api/auth/status").json()
    assert st["authed"] is True and st["weak"] is True and st["min_length"] == 10


def test_password_change_needs_session_and_current_and_signs_everyone_out():
    client, state = make_client()
    # no session: refused even with the right current password
    r = client.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "another long phrase"})
    assert r.status_code == 401
    assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
    old_cookie = client.cookies.get(authmod.COOKIE_NAME)
    # session but no / wrong current password
    assert client.post("/api/auth/password", json={"new_password": "another long phrase"}).status_code == 403
    assert client.post("/api/auth/password", json={"current_password": "nope", "new_password": "another long phrase"}).status_code == 403
    # too short
    r = client.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "short"})
    assert r.status_code == 400 and "10" in r.json()["detail"]
    # good change: new cookie for this browser, the old session is dead
    r = client.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "another long phrase"})
    assert r.status_code == 200
    other = TestClient(client.app)
    other.cookies.set(authmod.COOKIE_NAME, old_cookie)
    assert other.get("/api/auth/status").json()["authed"] is False
    assert client.get("/api/auth/status").json()["authed"] is True
    assert state.auth_weak is False
