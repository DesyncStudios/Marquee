"""Marquee is desktop-app-only: the console opens only in the app's window.

- The window's user agent says MarqueeDesktop/<version> (added to WebView2's own)
  from its very first page, so a Marquee server shows it the console and shows a
  browser its get-the-app page.
- Nothing sends a Marquee console address to the system browser.
- A saved server that needs setup again goes to the app's own setup screens.
"""
from __future__ import annotations

import ast
import http.server
import json
import os
import sys
import tempfile
import threading
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
# The throwaway data folder (never the real %LOCALAPPDATA%\Marquee) is set in conftest.py.
import marquee_desktop as md  # noqa: E402

EDGE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")


def test_app_agent_is_added_to_webview2s_own_once():
    ua = md.app_agent(EDGE_UA)
    assert ua.startswith(EDGE_UA) and ua.endswith(f" MarqueeDesktop/{md.app_version()}")
    assert md.app_agent(ua) == ua, "never added twice"


def test_the_window_has_the_agent_before_its_first_page(monkeypatch):
    """pywebview loads the first page at the end of its on_webview_ready, so the
    agent has to be set before that runs (the shell, then hand-offs and the console)."""
    import webview.platforms

    seen = {}

    class Settings:
        UserAgent = EDGE_UA
        AreDefaultContextMenusEnabled = False

    class Event(list):
        def __iadd__(self, handler):   # .NET events take handlers with +=
            self.append(handler)
            return self

    class Core:
        def __init__(self):
            self.Settings = Settings()
            self.ContextMenuRequested = Event()

    class EdgeChrome:
        def on_webview_ready(self, sender, args):
            seen["first_page_agent"] = sender.CoreWebView2.Settings.UserAgent

    fake = types.ModuleType("webview.platforms.edgechromium")
    fake.EdgeChrome = EdgeChrome
    monkeypatch.setitem(sys.modules, "webview.platforms.edgechromium", fake)
    monkeypatch.setattr(webview.platforms, "edgechromium", fake, raising=False)
    md.patch_webview2()
    core = Core()
    sender = types.SimpleNamespace(CoreWebView2=core)
    EdgeChrome().on_webview_ready(sender, types.SimpleNamespace(IsSuccess=True))
    assert seen["first_page_agent"] == md.app_agent(EDGE_UA), seen
    assert core.Settings.AreDefaultContextMenusEnabled and core.ContextMenuRequested, "the text menu set-up still runs"


class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


@pytest.fixture()
def desk(monkeypatch):
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    d.prefs.update({"port": 8099, "remote_url": "http://192.168.1.60:8099", "recent": ["http://nas.local:8100"],
                    "servers": {"https://marquee.home.arpa": {}},
                    "remote": {"cloudflare": {"hostname": "marquee.example.com"}, "tailscale": {"enabled": True}}})
    monkeypatch.setattr(d.remote.ts, "status", lambda: {"state": "running", "dns": "desk-pc.tail1a2b3.ts.net.", "ip": "100.64.0.7"})
    opened = []
    monkeypatch.setattr(md.webbrowser, "open", lambda url, *a, **k: opened.append(url))
    yield d, md.Api(d), opened
    d.watch.stop()


@pytest.mark.parametrize("url", [
    "http://localhost:8099/", "http://127.0.0.1:8099/live", "http://192.168.1.50:8099",   # Marquee on this PC (its port)
    "http://192.168.1.60:8099/settings", "http://nas.local:8100", "https://marquee.home.arpa/",  # saved servers
    "https://marquee.example.com/", "https://desk-pc.tail1a2b3.ts.net/", "http://100.64.0.7:443",  # shared addresses
])
def test_a_marquee_address_never_opens_in_the_browser(desk, url):
    d, api, opened = desk
    r = api.open_link(url)
    assert not r["ok"] and "this window" in r["error"] and opened == [], r


@pytest.mark.parametrize("url", [
    "https://discord.com/developers/applications", "http://192.168.1.50:8096/web/#/dashboard/keys",
    "https://tailscale.com/download/windows", "https://login.tailscale.com/f/serve",
])
def test_outside_links_still_open(desk, url):
    d, api, opened = desk
    assert api.open_link(url)["ok"] and opened == [url]


def test_no_way_to_open_the_console_in_a_browser():
    """No 'Open in browser' anywhere, and webbrowser.open only in the two guarded places."""
    assert not hasattr(md.Desktop, "open_in_browser") and not hasattr(md.Api, "open_in_browser")
    src = (HERE.parent / "marquee_desktop.py").read_text(encoding="utf-8")
    assert "Open in browser" not in src
    tree = ast.parse(src)
    callers = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "open"
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "webbrowser"):
                    callers.add(fn.name)
    assert callers == {"open_link", "download_update_in_browser", "open_notices"}, callers   # notices: a fixed GitHub page
    shell = (HERE.parent / "shell" / "index.html").read_text(encoding="utf-8")
    assert "open_in_browser" not in shell and 'data-open="${esc(url)}"' not in shell and 'data-open="${esc(ts.url)}"' not in shell
    assert "any browser" not in shell


def serve(identity: dict):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):  # noqa: N802
            body = {"/api/healthz": {"ok": True, "bot_ready": False}, "/api/identity": identity}.get(self.path.split("?")[0])
            data = json.dumps(body or {}).encode()
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.mark.parametrize("where", ["console", "shell"])
def test_a_saved_server_that_needs_setup_goes_to_the_setup_screens(where):
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "1.0.0", "api": 1, "setup_needed": True})
    d = md.Desktop()
    went = []
    d.navigate = went.append
    d.shell.port = 5555
    d.window = FakeWindow(url + "/" if where == "console" else d.shell.url + "#starting")
    d.prefs.update({"mode": "remote", "remote_url": url})
    try:
        assert d.connect_saved_remote() is False
        assert d.status == {"phase": "setup", "url": url, "name": "Home Media", "message": ""}, d.status
        assert went == ([d.shell.url + "#starting"] if where == "console" else []), went
        assert not any(u.startswith(url) for u in went), "the server's own setup page never loads in the window"
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_saved_server_that_is_set_up_opens_as_before():
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "1.0.0", "api": 1, "setup_needed": False})
    d = md.Desktop()
    went = []
    d.navigate = went.append
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url + "#starting")
    d.prefs.update({"mode": "remote", "remote_url": url})
    try:
        assert d.connect_saved_remote() is True and d.status["phase"] == "ready"
        assert went and went[-1].startswith(d.console.origin + "/__enter?"), "the app's own console, never the server's page"
        assert d.console.target == url and not d.console.local
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_server_that_comes_back_needing_setup_goes_to_the_setup_screens():
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "1.0.0", "api": 1, "setup_needed": True})
    d = md.Desktop()
    went = []
    d.navigate = went.append
    d._notify = lambda *a, **k: None
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url + "#starting")
    d.prefs.update({"mode": "remote", "remote_url": url})
    d.status = {"phase": "reconnecting", "path": "/", "message": ""}
    try:
        d._on_watch("up", {"url": url})
        assert d.status["phase"] == "setup" and not any(u.startswith(url) for u in went), (d.status, went)
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_page_that_moved_on_before_its_answer_is_not_an_error():
    """Start or Connect while the first screen's Jellyfin search still runs: the window
    moves on, and pywebview's hand-back of the search's answer fails. Not an error."""
    seen = []
    hook = md.quiet_moved_on(seen.append)

    class JavascriptException(Exception):
        pass

    moved = types.SimpleNamespace(exc_type=JavascriptException, thread=None, exc_value=JavascriptException(
        "{'message': 'window.pywebview._returnValuesCallbacks.detect_jellyfin.399 is not a function'}"))
    hook(moved)
    assert seen == []
    other = types.SimpleNamespace(exc_type=ValueError, exc_value=ValueError("a real problem"), thread=None)
    hook(other)
    assert seen == [other], "every other thread error is still reported"


# -- the server's version (its /api/identity "api") -------------------------------------
@pytest.mark.parametrize("ident, want", [
    ({"setup_needed": False, "api": 1}, ""), ({"setup_done": True, "api": 2}, ""),
    ({"setup_needed": True, "api": 1}, "setup"),
    ({"setup_needed": False}, "old"), ({"setup_needed": False, "api": 0}, "old"), ({"setup_needed": False, "api": "1"}, "old"),
])
def test_which_servers_this_apps_console_can_open(ident, want):
    assert md.server_problem(ident) == want


def _desk_for(url):
    d = md.Desktop()
    went, said = [], []
    d.navigate = went.append
    d._notify = lambda text, title=None: said.append(text)
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url + "#starting")
    d.prefs.update({"mode": "remote", "remote_url": url})
    return d, went, said


def test_a_server_older_than_the_app_gets_the_update_screen():
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "0.9.0", "setup_needed": False})
    d, went, _ = _desk_for(url)
    try:
        assert d.connect_saved_remote() is False
        st = d.status
        assert st["phase"] == "error" and st["kind"] == "server_old" and st["title"] == "This Marquee server needs an update"
        assert "0.9.0" in st["message"] and not any(u.startswith(url) for u in went)
        api = md.Api(d)
        r = api.connect_remote(url)
        assert r["code"] == "server_old" and d.status["kind"] == "server_old", r
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_server_newer_than_the_app_opens_and_suggests_updating_the_app_once():
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "9.0.0", "api": 1, "setup_needed": False})
    d, went, said = _desk_for(url)
    try:
        assert d.connect_saved_remote() is True and went[-1].startswith(d.console.origin + "/__enter?")
        assert len(said) == 1 and "9.0.0" in said[0] and "Update the app" in said[0]
        d.connect_saved_remote()
        assert len(said) == 1, "told once per server version"
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_server_with_a_password_and_no_token_goes_to_the_apps_sign_in():
    srv, url = serve({"app": "marquee", "id": "s1", "name": "Home Media", "version": "1.0.0", "api": 1, "setup_needed": False,
                      "password": True})
    d, went, _ = _desk_for(url)
    d.window = FakeWindow(d.console.origin + "/")
    try:
        assert d.connect_saved_remote() is True
        assert went[-1] == d.shell.url + "#signin" and d.status["phase"] == "signin" and d.status["url"] == url
    finally:
        d.watch.stop()
        srv.shutdown()


# -- the Marquee address box, given a Jellyfin address ------------------------------------
def media_server(info: dict | None, prefix: str = ""):
    """A media server's public info (a plain website when info is None) at ``prefix``: no /api/healthz."""
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):  # noqa: N802
            if info is not None and self.path == prefix + "/System/Info/Public":
                data, code, ctype = json.dumps(info).encode(), 200, "application/json"
            elif info is None:
                data, code, ctype = b"<html>a website</html>", 200, "text/html"
            else:
                data, code, ctype = b"", 404, "text/plain"
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


JELLYFIN = {"Id": "jf1", "ServerName": "Home Media", "Version": "10.11.0", "ProductName": "Jellyfin Server",
            "LocalAddress": "http://192.168.1.50:8096", "StartupWizardCompleted": True}
WANT = ("That's your Jellyfin server, not Marquee. Use the address Marquee shows in Settings → Remote access "
        "(at home: the server's address with :8099).")


@pytest.fixture()
def shell_api():
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    yield md.Api(d)
    d.watch.stop()


def test_a_jellyfin_address_in_the_marquee_box_says_so(shell_api):
    srv, url = media_server(JELLYFIN)
    try:
        r = shell_api.test_server(url)
        assert not r["ok"] and r["error"] == WANT, r
        assert shell_api.connect_remote(url)["error"] == WANT, "Connect says the same"
    finally:
        srv.shutdown()


def test_a_jellyfin_address_with_a_path_is_recognised_at_its_origin(shell_api):
    srv, url = media_server(JELLYFIN)
    try:
        assert shell_api.test_server(url + "/web/index.html")["error"] == WANT
    finally:
        srv.shutdown()
    srv, url = media_server(JELLYFIN, prefix="/jellyfin")   # Jellyfin behind a path on a reverse proxy
    try:
        assert shell_api.test_server(url + "/jellyfin")["error"] == WANT
    finally:
        srv.shutdown()


def test_only_jellyfin_is_named_any_other_media_server_keeps_the_old_message(shell_api):
    srv, url = media_server({"Id": "e1", "ServerName": "Home Media", "Version": "4.8.0", "ProductName": "Emby Server"})
    try:
        err = shell_api.test_server(url)["error"]
        assert err == f"{url} answered, but it isn't Marquee (or it's an older version).", err
    finally:
        srv.shutdown()


def test_any_other_website_keeps_the_old_message(shell_api):
    srv, url = media_server(None)
    try:
        err = shell_api.test_server(url)["error"]
        assert err == f"{url} answered, but it isn't Marquee (or it's an older version).", err
    finally:
        srv.shutdown()


def test_a_saved_address_that_is_jellyfin_says_so_at_start():
    srv, url = media_server(JELLYFIN)
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url + "#starting")
    d.prefs.update({"mode": "remote", "remote_url": url})
    try:
        assert d.connect_saved_remote() is False
        assert d.status["phase"] == "error" and d.status["message"] == WANT, d.status
    finally:
        d.watch.stop()
        srv.shutdown()


# -- the setup screens' Discord step: Set up your Discord bot finishes at the console's page --
def test_set_up_your_discord_bot_finishes_setup_at_the_consoles_discord_page(shell_api, monkeypatch):
    import servers

    d = shell_api._d
    went = []
    d.navigate = went.append
    monkeypatch.setattr(servers, "probe", lambda url, *a, **k: {"url": url, "api": 1, "setup_needed": False, "password": False})
    shell_api._use_server("http://127.0.0.1:9", "/discord")
    assert went[-1] == d.console.entry_url("/discord")
    shell_api._use_server("http://127.0.0.1:9", "/")
    assert went[-1] == d.console.entry_url("/")


def test_ctrl_comma_opens_the_settings_even_if_bringing_the_window_forward_fails():
    """Ctrl+, from the console now and then didn't open the settings: the page is now asked
    for first, and a window call that fails or stalls can't stop it."""
    import time

    d = md.Desktop()
    d.shell.port = 5555
    loaded = []

    class Window:
        def load_url(self, url):
            loaded.append(url)

    d.window = Window()

    def stuck():
        raise RuntimeError("the window's thread didn't answer")

    d.show = stuck
    md.Api(d).show_setup("settings")
    time.sleep(d.NAV_DELAY + 0.4)
    assert loaded == [d.shell.url + "#settings"]


# -- Marquee on this PC keeps its own Discord bot token (option A, 2026-11-29) ---------------
def local_marquee(configured: bool, token_answer: tuple[int, dict], source: str | None = None):
    """The Marquee the app runs, as far as the bot token goes: GET /api/discord/own and the save calls."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            seen.append(("GET", self.path, None))
            if self.path == "/api/discord/own":
                return self._send(200, {"configured": configured, "token_editable": True,
                                        "token_source": source if source is not None else ("settings" if configured else "")})
            return self._send(404, {"detail": "Not Found"})

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            seen.append(("POST", self.path, body))
            if self.path == "/api/discord/own/token":
                return self._send(*token_answer)
            if self.path == "/api/discord/config":
                return self._send(200, {"ok": True, "restarted": True})
            return self._send(404, {"detail": "Not Found"})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def _desk_with_old_token(port: int, monkeypatch):
    d = md.Desktop()
    d.local.port = port
    monkeypatch.setattr(d.local, "app_token", lambda refresh=False: "")
    d.prefs.token = "MTIz.old-bot-token.abc"
    d.prefs["guild_id"] = "123456789012345678"
    return d


def test_the_apps_old_bot_token_moves_into_marquee_once(monkeypatch):
    srv, seen = local_marquee(False, (200, {"configured": True, "bot": {"state": "online"}}))
    d = _desk_with_old_token(srv.server_address[1], monkeypatch)
    try:
        assert d.move_discord_token() == ""
        posts = [(p, b) for m, p, b in seen if m == "POST"]
        assert posts == [("/api/discord/own/token", {"token": "MTIz.old-bot-token.abc"}),
                         ("/api/discord/config", {"guild_id": "123456789012345678"})], posts
        assert d.prefs.token == "" and d.prefs["guild_id"] == "", "the app's copy goes once Marquee has it"
        assert d.move_discord_token() == "" and len([s for s in seen if s[0] == "POST"]) == 2, "only once"
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_token_marquee_already_has_is_never_overwritten(monkeypatch):
    srv, seen = local_marquee(True, (200, {}))
    d = _desk_with_old_token(srv.server_address[1], monkeypatch)
    try:
        assert d.move_discord_token() == ""
        assert not [s for s in seen if s[0] == "POST"], "the token saved in Marquee wins"
        assert d.prefs.token == ""
    finally:
        d.watch.stop()
        srv.shutdown()


@pytest.mark.parametrize("answer, want", [
    ((400, {"ok": False, "code": "bad_token", "error": "Discord didn't accept that token."}), "bad_token"),
    ((400, {"ok": False, "code": "token", "error": "That doesn't look like a bot token."}), "token"),
    ((500, {"ok": False, "code": "store", "error": "Windows couldn't encrypt it."}), "store"),
    ((503, {"ok": False, "code": "unreachable", "error": "Discord didn't answer."}), "failed"),
])
def test_when_the_move_fails_the_app_keeps_its_copy(monkeypatch, answer, want):
    srv, _ = local_marquee(False, answer)
    d = _desk_with_old_token(srv.server_address[1], monkeypatch)
    try:
        assert d.move_discord_token() == want
        assert d.prefs.token == "MTIz.old-bot-token.abc" and d.prefs["guild_id"] == "123456789012345678"
    finally:
        d.watch.stop()
        srv.shutdown()


def test_a_marquee_that_isnt_answering_keeps_the_apps_copy(monkeypatch):
    d = _desk_with_old_token(9, monkeypatch)   # nothing listens on port 9
    try:
        assert d.move_discord_token() == "failed" and d.prefs.token == "MTIz.old-bot-token.abc"
    finally:
        d.watch.stop()


def test_the_app_stops_passing_the_bot_token_once_marquee_keeps_it(monkeypatch):
    d = md.Desktop()
    d.prefs.token = "MTIz.old-bot-token.abc"
    d.prefs["guild_id"] = "123456789012345678"
    try:
        monkeypatch.setattr(d.local, "owns_discord", lambda: True)
        assert d.local.discord_env() == {"DISCORD_TOKEN": "", "GUILD_ID": ""}, "never locked by the app, even before the move"
        monkeypatch.setattr(d.local, "owns_discord", lambda: False)   # a Marquee from before the guided page
        assert d.local.discord_env()["DISCORD_TOKEN"] == "MTIz.old-bot-token.abc"
    finally:
        d.watch.stop()


def test_a_failed_move_is_tried_again_until_it_works(monkeypatch):
    """Discord or Marquee not answering at start: the app keeps its copy and tries again, and
    the console's page meanwhile shows its paste step (no token locked by the app)."""
    d = md.Desktop()
    d.prefs["mode"] = "local"
    d.prefs.token = "MTIz.old-bot-token.abc"
    answers = iter(["failed", "failed", ""])
    tried = []

    def move():
        tried.append(1)
        r = next(answers)
        if r == "":
            d.prefs.token = ""
        return r

    monkeypatch.setattr(d, "move_discord_token", move)
    monkeypatch.setattr(d, "MOVE_RETRY", 0.05)
    try:
        assert d.keep_moving_discord_token() == "" and len(tried) == 3
        tried.clear()
        d.prefs.token = "MTIz.old-bot-token.abc"
        answers = iter(["bad_token"])
        assert d.keep_moving_discord_token() == "bad_token" and len(tried) == 1, "a turned-down token isn't retried"
    finally:
        d.watch.stop()


def test_the_bundled_marquee_is_seen_to_keep_the_bot_token_itself():
    """FastAPI keeps included routers lazy: the check reads its OpenAPI paths."""
    d = md.Desktop()
    try:
        assert d.local.owns_discord() is True
    finally:
        d.watch.stop()


def test_notices_and_licence_texts_open_from_about(monkeypatch, tmp_path):
    """About → Notices and licence texts: the folder bundled with the app, or (from source) GitHub's copy."""
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    opened, started = [], []
    monkeypatch.setattr(md.webbrowser, "open", lambda url, *a, **k: opened.append(url))
    monkeypatch.setattr(md.os, "startfile", lambda path: started.append(path), raising=False)
    try:
        monkeypatch.setattr(md, "ROOT", tmp_path)
        assert md.Api(d).open_notices()["ok"] and opened == [md.NOTICES_URL] and started == []
        (tmp_path / "licenses").mkdir()
        assert md.Api(d).open_notices()["ok"] and started == [str(tmp_path / "licenses")]
        assert md.NOTICES_URL.startswith("https://github.com/DesyncStudios/Marquee/")
    finally:
        d.watch.stop()


def test_bringing_the_window_forward_never_waits_on_the_window(monkeypatch):
    """Ctrl+, now and then left the window not responding: pywebview set TopMost from the js_api
    thread. show() now only queues the work on the window's own thread (BeginInvoke)."""
    import types as _t

    class State:
        Minimized, Normal, Maximized = "min", "normal", "max"

    calls, queued = [], []

    class Form:
        WindowState = State.Minimized

        def BeginInvoke(self, action):
            queued.append(action)

        def Show(self):
            calls.append("Show")

        def Activate(self):
            calls.append("Activate")

        def __setattr__(self, name, value):
            calls.append(f"{name}={value}")
            object.__setattr__(self, name, value)

    system = _t.ModuleType("System")
    system.Action = lambda fn: fn
    forms = _t.ModuleType("System.Windows.Forms")
    forms.FormWindowState = State
    monkeypatch.setitem(sys.modules, "System", system)
    monkeypatch.setitem(sys.modules, "System.Windows", _t.ModuleType("System.Windows"))
    monkeypatch.setitem(sys.modules, "System.Windows.Forms", forms)

    d = md.Desktop()
    form = Form()
    d.window = _t.SimpleNamespace(native=form)
    try:
        d.show()
        assert calls == [] and len(queued) == 1, "nothing touches the window from this thread"
        queued[0]()
        assert calls == ["Show", "WindowState=normal", "TopMost=True", "TopMost=False", "Activate"], calls
        calls.clear()
        object.__setattr__(form, "WindowState", State.Maximized)
        d.show()
        queued[-1]()
        assert "WindowState=normal" not in calls, "a maximized window stays maximized"
    finally:
        d.watch.stop()
