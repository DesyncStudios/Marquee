"""The app's own console (desktop/console_proxy.py): the window shows the console bundled
with the app and its /api calls go to the server with the app's token. A server's own
pages are never loaded, and nothing but the app's window can use the proxy.

A real proxy (uvicorn on loopback) in front of a stand-in server that records what it got.
"""
from __future__ import annotations

import http.server
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
# The throwaway data folder (never the real %LOCALAPPDATA%\Marquee) is set in conftest.py.
from console_proxy import ConsoleProxy, Events  # noqa: E402

BUNDLED = "<!doctype html><title>Marquee</title><p>the app's own console</p>"


class Upstream:
    """A Marquee server stand-in: records every request, answers a few /api routes."""

    def __init__(self):
        self.seen: list[dict] = []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def _record(self, body=b""):
                me.seen.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                "body_len": len(body)})

            def _send(self, code, obj=None, headers=(), raw=None, ctype="application/json"):
                data = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                self._record()
                auth = self.headers.get("Authorization", "")
                path = self.path.split("?")[0]
                if path == "/api/ping":
                    return self._send(200, {"ok": True}, headers=[("Set-Cookie", "mq_session=server-cookie; Path=/")])
                if path == "/api/private":
                    return self._send(200, {"ok": True}) if auth == "Bearer good" else self._send(401, {"detail": "auth required"})
                if path == "/api/broken":   # a pre-release server: an error inside a route came back as 401
                    return self._send(401, {"detail": "auth required"})
                if path == "/api/move":
                    return self._send(302, {}, headers=[("Location", f"http://127.0.0.1:{me.port}/api/ping")])
                if path == "/api/live/stream":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    for i in range(3):
                        self.wfile.write(f"data: {{\"n\": {i}}}\n\n".encode())
                        self.wfile.flush()
                        time.sleep(0.6)
                    self.close_connection = True
                    return
                return self._send(200, raw=b"<html>THE SERVER'S OWN PAGE</html>", ctype="text/html")

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                self._record(body)
                return self._send(200, {"got": len(body), "type": self.headers.get("Content-Type", "")})

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def paths(self):
        return [s["path"] for s in self.seen]


class AppEvents(Events):
    def __init__(self):
        self.calls: list[str] = []
        self.token_still_works = False

    def proxy_signin(self):
        self.calls.append("signin")
        return "http://127.0.0.1:1/#signin"

    def proxy_setup(self):
        self.calls.append("setup")
        return "http://127.0.0.1:1/#starting"

    def proxy_signed_out(self):
        self.calls.append("signed_out")

    def proxy_unauthorized(self):
        self.calls.append("unauthorized")

    def proxy_token_ok(self):
        self.calls.append("token_ok")
        return self.token_still_works

    def proxy_password_set(self, password):
        self.calls.append("password_set:" + password)

    def proxy_local_token(self, refresh=False):
        self.calls.append("local_token")
        return "good"


@pytest.fixture(scope="module")
def static_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("static")
    (d / "index.html").write_text(BUNDLED, encoding="utf-8")
    (d / "mix.css").write_text("body{background:#0B0C0F}", encoding="utf-8")
    (d / "sw.js").write_text("self.registration.unregister()", encoding="utf-8")
    (d / "img").mkdir()
    (d / "img" / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    return d


@pytest.fixture(scope="module")
def upstream():
    u = Upstream()
    yield u
    u.srv.shutdown()


@pytest.fixture(scope="module")
def proxy(static_dir):
    p = ConsoleProxy(static_dir, "MarqueeDesktop/1.0.0", AppEvents())
    p.start()
    yield p
    p.stop()


@pytest.fixture()
def window(proxy, upstream):
    """The app's window: it enters through the secret link, then browses the console."""
    proxy.events.calls.clear()
    proxy.events.token_still_works = False
    upstream.seen.clear()
    proxy.point_at(upstream.url, "good")
    with httpx.Client(base_url=proxy.origin, follow_redirects=False, timeout=10,
                      headers={"User-Agent": "Mozilla/5.0 Chrome/131 Edg/131 MarqueeDesktop/1.0.0"}) as c:
        r = c.get(proxy.entry_url("/live").replace(proxy.origin, ""))
        assert r.status_code == 302 and r.headers["location"] == "/live" and "mq_app" in c.cookies
        yield c


def test_only_the_apps_window_gets_in(proxy, upstream):
    proxy.point_at(upstream.url, "good")
    with httpx.Client(base_url=proxy.origin, timeout=10) as c:
        assert c.get("/").status_code == 403, "no secret cookie: another program, or a page in a browser"
        assert c.get("/api/ping").status_code == 403
        assert c.get("/__enter?k=guess&next=/").status_code == 403
    assert "/api/ping" not in upstream.paths(), "nothing reached the server"


def test_cross_site_and_rebinding_requests_are_refused(window, proxy):
    assert window.post("/api/upload", content=b"x", headers={"Origin": "https://evil.example"}).status_code == 403
    assert window.get("/api/ping", headers={"Host": "evil.example"}).status_code == 403
    assert window.post("/api/upload", content=b"x", headers={"Origin": proxy.origin}).status_code == 200


def test_pages_come_from_the_app_never_the_server(window, upstream):
    for path in ("/", "/live", "/settings", "/docs", "/item/abc123", "/user/u1"):
        r = window.get(path)
        assert r.status_code == 200 and r.text == BUNDLED, path
    css = window.get("/static/mix.css")
    assert css.status_code == 200 and "0B0C0F" in css.text and css.headers["cache-control"] == "no-cache"
    assert window.get("/sw.js").status_code == 200 and window.get("/favicon.ico").status_code == 200
    assert window.get("/anything-else").status_code == 404
    assert upstream.paths() == [], "the server's own HTML and files are never asked for"


def test_api_calls_carry_the_apps_token_not_the_pages_cookie(window, upstream):
    r = window.get("/api/ping?x=1", headers={"Origin": window.base_url.__str__().rstrip("/")})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert "set-cookie" not in r.headers, "the server's cookies never reach the window"
    got = upstream.seen[-1]
    assert got["path"] == "/api/ping?x=1"
    assert got["headers"]["authorization"] == "Bearer good"
    assert "MarqueeDesktop/1.0.0" in got["headers"]["user-agent"]
    assert "cookie" not in got["headers"] and "origin" not in got["headers"], "the page's secret cookie stays here"


def test_the_live_stream_is_passed_on_as_it_comes(window):
    t0 = time.monotonic()
    first = None
    chunks = []
    with window.stream("GET", "/api/live/stream") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        for chunk in r.iter_text():
            if chunk.strip():
                first = first or time.monotonic() - t0
                chunks.append(chunk)
    total = time.monotonic() - t0
    assert "".join(chunks).count("data:") == 3
    # The stand-in sends an event every 0.6 s: buffered, the first would arrive with the last.
    assert total - first > 0.9, f"streamed, not buffered (first {first:.2f} s, all {total:.2f} s)"


def test_uploads_go_through_whole(window, upstream):
    blob = os.urandom(3 * 1024 * 1024)
    r = window.post("/api/backup/restore-upload", files={"file": ("backup.tar.gz", blob, "application/gzip")})
    assert r.status_code == 200 and r.json()["got"] > len(blob) and r.json()["type"].startswith("multipart/form-data")
    assert upstream.seen[-1]["body_len"] == r.json()["got"]


def test_a_refused_token_sends_the_window_to_the_apps_sign_in(window, proxy, upstream):
    proxy.token = "revoked"
    r = window.get("/api/private")
    assert r.status_code == 401, "the console sees the 401 and goes to /login"
    assert proxy.events.calls == ["token_ok", "unauthorized"], "checked once, then forgotten"
    r = window.get("/login")
    assert r.status_code == 302 and r.headers["location"] == "http://127.0.0.1:1/#signin"
    assert "/login" not in upstream.paths(), "the server's sign-in page is never shown"


def test_sign_out_signs_the_app_out(window, proxy, upstream):
    r = window.post("/api/auth/logout")
    assert r.status_code == 200 and proxy.events.calls == ["signed_out"]
    assert "/api/auth/logout" not in upstream.paths()


def test_setup_goes_to_the_apps_setup_screens(window, proxy, upstream):
    r = window.get("/setup")
    assert r.status_code == 302 and r.headers["location"] == "http://127.0.0.1:1/#starting" and proxy.events.calls == ["setup"]
    assert window.get("/api/auth/desktop?code=x").status_code == 404, "the old cookie hand-off isn't used"
    assert upstream.paths() == []


def test_a_redirect_to_the_server_stays_in_the_window(window):
    r = window.get("/api/move")
    assert r.status_code == 302 and r.headers["location"] == "/api/ping"


def test_this_pcs_marquee_gets_its_token_from_the_app(window, proxy, upstream):
    proxy.point_at(upstream.url, "", local=True)
    assert window.get("/api/private").status_code == 200 and proxy.events.calls == ["local_token"]
    assert upstream.seen[-1]["headers"]["authorization"] == "Bearer good"
    r = window.get("/login")
    assert r.status_code == 302 and r.headers["location"] == "/", "always signed in to the Marquee it runs"
    window.post("/api/auth/logout")
    assert "signed_out" not in proxy.events.calls


def test_a_server_that_isnt_answering(window, proxy):
    proxy.point_at("http://127.0.0.1:9", "good")   # discard port: nothing listens
    r = window.get("/api/ping")
    assert r.status_code == 502 and r.json()["code"] == "unreachable"


def test_an_error_that_looks_like_a_sign_out_isnt_one(window, proxy):
    """Servers before the 1.0 release answered some errors with 401 for token callers. A
    token that still works is kept, and the console gets an error instead of the sign-in."""
    proxy.events.token_still_works = True
    r = window.get("/api/broken")
    assert r.status_code == 502 and r.json()["code"] == "server_error", r.text
    assert proxy.events.calls == ["token_ok"] and proxy.token == "good"


def test_turning_a_password_on_gives_the_app_its_own_token(window, proxy, upstream):
    proxy.token = ""   # the server had no password, so the app had no token
    r = window.post("/api/auth/password", json={"new_password": "a long new phrase"})
    assert r.status_code == 200
    assert proxy.events.calls == ["password_set:a long new phrase"]
    assert upstream.seen[-1]["path"] == "/api/auth/password" and upstream.seen[-1]["body_len"] > 20, "passed on whole"
    proxy.token = "good"
    proxy.events.calls.clear()
    window.post("/api/auth/password", json={"new_password": "x", "current_password": "y"})
    assert proxy.events.calls == [], "with a token already, the server keeps it: nothing to do"


def test_dropped_connections_are_not_errors():
    """The window drops connections all the time; Windows' event loop logged each one as an error."""
    import console_proxy as cp

    seen = []

    class Loop:
        def default_exception_handler(self, context):
            seen.append(context)

    cp._quiet_resets(Loop(), {"exception": ConnectionResetError(10054, "forcibly closed"), "message": "connection lost"})
    assert seen == []
    other = {"exception": ValueError("a real problem"), "message": "boom"}
    cp._quiet_resets(Loop(), other)
    assert seen == [other], "anything else is still reported"


def test_the_consoles_own_calls_stay_out_of_the_log(window, caplog):
    import logging

    import console_proxy as cp

    with caplog.at_level(logging.INFO, logger="httpx"):
        assert window.get("/api/ping").status_code == 200
        time.sleep(0.2)
    proxy_lines = [r for r in caplog.records if r.name == "httpx" and r.threadName == cp.THREAD]
    assert proxy_lines == [], "every poster and refresh would bury the log"
    other = logging.LogRecord("httpx", logging.INFO, __file__, 1, "HTTP Request: GET http://x/api/healthz", None, None)
    assert all(f.filter(other) for f in logging.getLogger("httpx").filters), "the app's own checks still log"
