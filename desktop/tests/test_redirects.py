"""Addresses that redirect: http://jellyfin.example.com answering 301 -> https://...

The bug this guards: signing in at an http address that 301s to https failed
with a bare "Jellyfin answered HTTP 301 to the sign-in", because a POST isn't
followed. Now the app finds where Jellyfin really answers first (on the same
host only) and signs in there. A real self-signed HTTPS server stands in for
the https side, trusted through SSL_CERT_FILE for these tests only.
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
# The throwaway data folder (never the real %LOCALAPPDATA%\Marquee) is set in conftest.py.
import marquee_desktop as md  # noqa: E402

OPENSSL = next((c for c in (shutil.which("openssl"), r"C:\Program Files\Git\mingw64\bin\openssl.exe",
                            r"C:\Program Files\Git\usr\bin\openssl.exe") if c and Path(c).exists()), None)
pytestmark = pytest.mark.skipif(OPENSSL is None, reason="openssl isn't available to make a test certificate")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(handler, tls: ssl.SSLContext | None = None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", free_port()), handler)
    if tls:
        srv.socket = tls.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class JSONHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, body=None, ctype="application/json"):
        data = (json.dumps(body) if ctype == "application/json" else body or "").encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def jellyfin_handler():
    keys = []

    class H(JSONHandler):
        def do_GET(self):  # noqa: N802
            tok = self.headers.get("Authorization", "")
            if self.path == "/System/Info/Public":
                return self.send(200, {"Id": "jf1", "ServerName": "Home Media", "Version": "12.0.0"})
            if self.path == "/System/Info":
                return self.send(200 if any(k["AccessToken"] in tok for k in keys) else 401, {"Id": "jf1"})
            if self.path == "/Auth/Keys":
                return self.send(200, {"Items": keys})
            if self.path == "/api/healthz":
                return self.send(200, {"ok": True, "bot_ready": True})
            return self.send(404, {})

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if self.path == "/Users/AuthenticateByName":
                ok = body.get("Username") == "admin" and body.get("Pw") == "admin"
                return self.send(200 if ok else 401, {"AccessToken": "s", "User": {"Policy": {"IsAdministrator": True}}} if ok else None)
            if self.path.startswith("/Auth/Keys"):
                keys.append({"AppName": "Marquee", "AccessToken": "k" * 32, "DateCreated": "2026-11-28"})
                return self.send(204)
            if self.path == "/Sessions/Logout":
                return self.send(204)
            return self.send(404, {})

    return H


def redirector(target: str, keep_path: bool):
    class H(JSONHandler):
        def go(self):
            self.send_response(301)
            self.send_header("Location", target + (self.path if keep_path else "/"))
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = go

    return H


class FrontPage(JSONHandler):
    def do_GET(self):  # noqa: N802
        self.send(200, "<html>a website</html>", "text/html")


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    d = tmp_path_factory.mktemp("cert")
    cert, key = d / "cert.pem", d / "key.pem"
    subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost"],
                   check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    old = os.environ.get("SSL_CERT_FILE")
    os.environ["SSL_CERT_FILE"] = str(cert)       # httpx trusts the test certificate (trust_env)
    yield ctx
    if old is None:
        os.environ.pop("SSL_CERT_FILE", None)
    else:
        os.environ["SSL_CERT_FILE"] = old


class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


@pytest.fixture()
def api():
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    return md.Api(d)


@pytest.mark.parametrize("keep_path", [False, True], ids=["to-the-front-page", "path-kept"])
def test_http_that_301s_to_https_signs_in_at_https(tls, api, keep_path):
    jf = serve(jellyfin_handler(), tls)
    https = f"https://127.0.0.1:{jf.server_address[1]}"
    http = serve(redirector(https, keep_path))
    typed = f"http://127.0.0.1:{http.server_address[1]}"
    try:
        t = api.test_jellyfin(typed)
        assert t["ok"] and t["url"] == https and t["name"] == "Home Media", t
        r = api.jellyfin_sign_in(typed, "admin", "admin")
        assert r["ok"] and r["url"] == https and r["key"] == "k" * 32, r   # the https address is what gets saved
    finally:
        jf.shutdown(); http.shutdown()


def test_a_redirect_to_another_host_is_explained_not_followed(tls, api):
    jf = serve(jellyfin_handler(), tls)
    elsewhere = f"https://localhost:{jf.server_address[1]}"
    http = serve(redirector(elsewhere, True))
    try:
        r = api.jellyfin_sign_in(f"http://127.0.0.1:{http.server_address[1]}", "admin", "admin")
        assert not r["ok"] and r["error"] == f"That address sends Marquee to {elsewhere}, so use that one.", r
        assert "HTTP" not in r["error"] and "301" not in r["error"]
    finally:
        jf.shutdown(); http.shutdown()


def test_a_redirect_to_a_website_says_it_isnt_jellyfin(tls, api):
    site = serve(FrontPage, tls)
    http = serve(redirector(f"https://127.0.0.1:{site.server_address[1]}", False))
    try:
        r = api.test_jellyfin(f"http://127.0.0.1:{http.server_address[1]}")
        assert not r["ok"] and "and that isn't Jellyfin" in r["error"] and "HTTP" not in r["error"], r
    finally:
        site.shutdown(); http.shutdown()


def test_a_marquee_server_behind_http_to_https(tls, api):
    mq = serve(jellyfin_handler(), tls)   # answers /api/healthz like a Marquee
    https = f"https://127.0.0.1:{mq.server_address[1]}"
    http = serve(redirector(https, True))
    try:
        r = api.test_server(f"http://127.0.0.1:{http.server_address[1]}")
        assert r["ok"] and r["url"] == https, r
    finally:
        mq.shutdown(); http.shutdown()


def test_a_sign_in_that_is_redirected_never_sends_the_password_on(tls, api):
    posts = []

    class SignInMoves(JSONHandler):
        def do_GET(self):  # noqa: N802
            self.send(200, {"Id": "jf1", "ServerName": "Home Media", "Version": "12.0.0"})

        def do_POST(self):  # noqa: N802
            posts.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/web/login")
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = serve(SignInMoves, tls)
    base = f"https://127.0.0.1:{srv.server_address[1]}"
    try:
        r = api.jellyfin_sign_in(base, "admin", "admin")
        assert not r["ok"] and r["error"].startswith(f"{base} sends the sign-in to {base}/web/login") and "API key" in r["error"], r
        assert posts == ["/Users/AuthenticateByName"], "the password went out once, and nowhere else"
    finally:
        srv.shutdown()


def test_a_redirect_loop_stops(api):
    class Loop(JSONHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = serve(Loop)
    try:
        r = api.test_jellyfin(f"http://127.0.0.1:{srv.server_address[1]}")
        assert not r["ok"] and "keeps sending Marquee somewhere else" in r["error"], r
    finally:
        srv.shutdown()
