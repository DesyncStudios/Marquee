"""Finding Marquee servers on the network, and reconnecting to one, against
stand-in servers on this PC.

    desktop\\.venv\\Scripts\\python -m pytest desktop\\tests -q
"""
from __future__ import annotations

import http.server
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
sys.path[:0] = [str(DESKTOP), str(DESKTOP.parent)]
# The throwaway data folder (never the real %LOCALAPPDATA%\Marquee) is set in conftest.py.

import marquee_desktop as md  # noqa: E402
import servers  # noqa: E402


class FakeMarquee:
    """/api/healthz (and optionally /api/identity) whose answers a test can change."""

    def __init__(self, identity: dict | None = None, marquee: bool = True) -> None:
        self.health = {"ok": True, "bot_ready": True, "jellyfin_state": "ok", "storage_health": "ok"}
        self.identity, self.marquee, self.down = identity, marquee, False
        fm = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):  # noqa: N802
                if fm.down:
                    self.send_response(502)
                    self.end_headers()
                    return
                if self.path == "/api/healthz" and fm.marquee:
                    body = fm.health
                elif self.path == "/api/identity" and fm.identity is not None:
                    body = fm.identity
                elif self.path == "/api/healthz":
                    body = {"status": "fine"}  # some other program on the port
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


# ------------------------------------------------------------------- finding
def test_probe_tells_marquee_from_other_programs():
    m = FakeMarquee()
    other = FakeMarquee(marquee=False)
    named = FakeMarquee(identity={"app": "marquee", "id": "abc", "name": "Home Media", "version": "0.2.0", "setup_needed": True})
    try:
        p = servers.probe(m.url)
        assert p and p["url"] == m.url and p["bot_ready"] and p["id"] == ""
        assert servers.probe(other.url) is None
        p = servers.probe(named.url)
        assert (p["id"], p["name"], p["version"], p["setup_needed"]) == ("abc", "Home Media", "0.2.0", True)
        assert servers.probe("http://127.0.0.1:1") is None
    finally:
        for s in (m, other, named):
            s.close()


def test_probe_reads_either_identity_field_names():
    old = FakeMarquee(identity={"app": "marquee", "id": "x", "server_name": "Home Media", "setup_done": False})
    new = FakeMarquee(identity={"app": "marquee", "id": "y", "name": "Box", "server_name": "Ignored", "setup_needed": False, "setup_done": True})
    done = FakeMarquee(identity={"app": "marquee", "id": "z", "server_name": "Done", "setup_done": True})
    try:
        p = servers.probe(old.url)
        assert (p["name"], p["setup_needed"]) == ("Home Media", True)
        p = servers.probe(new.url)
        assert (p["name"], p["setup_needed"]) == ("Box", False)
        assert servers.probe(done.url)["setup_needed"] is False
    finally:
        for s in (old, new, done):
            s.close()


def test_home_networks_are_private_slash_24s():
    nets = servers.home_networks(["192.168.1.42", "192.168.1.7", "8.8.8.8", "169.254.3.4", "127.0.0.1", "10.0.5.9", "fe80::1"])
    assert [str(n) for n in nets] == ["192.168.1.0/24", "10.0.5.0/24"]


def test_scan_finds_marquee_skips_own_and_merges_duplicates():
    a = FakeMarquee(identity={"app": "marquee", "id": "same", "name": "Box"})
    b = FakeMarquee(identity={"app": "marquee", "id": "same", "name": "Box"})   # the same server on a second address
    c = FakeMarquee()
    not_marquee = FakeMarquee(marquee=False)
    try:
        found = servers.scan([], also=[a.url, b.url, c.url, not_marquee.url, "http://127.0.0.1:1"], skip={c.url})
        assert [f["url"] for f in found] == [a.url], found
    finally:
        for s in (a, b, c, not_marquee):
            s.close()


# ------------------------------------------------------------------ watching
def watched(monkeypatch, remote=True, up=True, grace=0):
    monkeypatch.setattr(servers, "GRACE", grace)
    events = []
    m = FakeMarquee()
    w = servers.Watch(lambda kind, info: events.append((kind, info)))
    w.follow(m.url, remote=remote, up=up)
    return m, w, events


def test_server_going_away_and_coming_back(monkeypatch):
    m, w, ev = watched(monkeypatch)
    try:
        w.check_once()
        assert ev == []
        m.down = True
        w.check_once()
        assert ev == [], "one missed answer isn't a drop"
        w.check_once()
        assert [k for k, _ in ev] == ["down"] and w.snapshot()["up"] is False
        w.check_once()
        assert len(ev) == 1 and w.snapshot()["attempts"] == 3
        m.down = False
        w.check_once()
        assert [k for k, _ in ev] == ["down", "up"] and w.snapshot()["attempts"] == 0
    finally:
        m.close()


def test_server_down_at_start_goes_in_when_it_answers(monkeypatch):
    m, w, ev = watched(monkeypatch, up=False)
    try:
        m.down = True
        w.check_once()
        assert ev == []
        m.down = False
        w.check_once()
        assert [k for k, _ in ev] == ["up"]
    finally:
        m.close()


def test_this_pc_never_reports_down(monkeypatch):
    m, w, ev = watched(monkeypatch, remote=False)
    try:
        m.down = True
        for _ in range(3):
            w.check_once()
        assert ev == []
    finally:
        m.close()


def test_bot_jellyfin_and_drive_changes_are_told_once(monkeypatch):
    m, w, ev = watched(monkeypatch)
    try:
        w.check_once(); w.check_once()            # starting out fine: nothing to say
        assert ev == []
        m.health.update(bot_ready=False)
        w.check_once()
        assert ev == [], "confirmed by a second check first"
        w.check_once(); w.check_once()
        assert ev == [("bot", {"ok": False})]
        m.health.update(bot_ready=True, jellyfin_state="bad_key", storage_health="crit")
        w.check_once(); w.check_once()
        assert ev[1:] == [("bot", {"ok": True}), ("jellyfin", {"ok": False, "state": "bad_key"}), ("drives", {"severity": "crit"})]
        m.health.update(jellyfin_state=None)       # not known yet: ignored
        w.check_once(); w.check_once()
        assert len(ev) == 4
        m.health.update(jellyfin_state="ok", storage_health="ok")
        w.check_once(); w.check_once()
        assert ev[4:] == [("jellyfin", {"ok": True, "state": "ok"}), ("drives", {"severity": "ok"})]
    finally:
        m.close()


def test_problems_wait_for_the_grace_period(monkeypatch):
    m, w, ev = watched(monkeypatch, grace=3600)
    try:
        m.health.update(bot_ready=False)            # the bot is still logging in after a start
        for _ in range(3):
            w.check_once()
        assert ev == []
        monkeypatch.setattr(servers, "GRACE", 0)
        w.check_once()
        assert ev == [("bot", {"ok": False})], "still offline once settled: now it's news"
    finally:
        m.close()


# --------------------------------------------------- what the app does with it
class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


class FakeTray:
    def __init__(self):
        self.said = []
        self.title = ""

    def notify(self, text, title=""):
        self.said.append(text)

    def update_menu(self):
        pass


@pytest.fixture()
def desk(monkeypatch):
    d = md.Desktop()
    d.shell.port = 5555
    d.prefs.update(mode="remote", remote_url="http://192.168.1.50:8099", notify=True)
    d.console.port = 5600   # the app's own console (console_proxy), showing that server
    d.console.point_at("http://192.168.1.50:8099")
    d.window = FakeWindow(d.console.origin + "/live")
    d.tray = FakeTray()
    monkeypatch.setattr(servers, "probe", lambda url, *a, **k: {"url": url, "id": "s1", "name": "Home Media", "version": "1.0.0",
                                                                "api": 1, "setup_needed": False, "password": False})
    went = []
    monkeypatch.setattr(d, "navigate", lambda url: (went.append(url), setattr(d.window, "url", url)))
    d._went = went
    return d


def test_dropped_server_shows_reconnecting_then_goes_back(desk):
    desk._on_watch("down", {})
    assert desk.status["phase"] == "reconnecting" and desk.status["path"] == "/live"
    assert desk._went == [desk.shell.url + "#starting"]
    assert "Lost the connection" in desk.tray.said[-1]
    assert desk._tray_status().startswith("Reconnecting to 192.168.1.50:8099")
    desk._on_watch("up", {})
    assert desk.status["phase"] == "ready" and desk._went[-1] == desk.console.entry_url("/live")
    assert desk.console.target == "http://192.168.1.50:8099" and not desk.console.local
    assert "is back" in desk.tray.said[-1]


def test_drop_while_in_settings_leaves_the_window_alone(desk):
    desk.window.url = desk.shell.url + "#general"
    desk._on_watch("down", {})
    assert desk._went == [] and desk.status["phase"] == "reconnecting"


def test_notifications_can_be_turned_off(desk):
    api = md.Api(desk)
    desk.window.url = desk.shell.url
    assert api.set_notify(False) is False and desk.prefs["notify"] is False
    desk._on_watch("bot", {"ok": False})
    assert desk.tray.said == []
    api.set_notify(True)
    desk._on_watch("bot", {"ok": False})
    desk._on_watch("jellyfin", {"ok": False, "state": "bad_key"})
    desk._on_watch("drives", {"severity": "warn"})
    assert ["went offline" in desk.tray.said[0], "Sign in again" in desk.tray.said[1], "drive needs a look" in desk.tray.said[2]] == [True] * 3


def test_saved_server_down_at_start_waits_instead_of_failing(desk, monkeypatch):
    monkeypatch.setattr(md, "http_json", lambda *a, **k: (0, None, "refused"))
    followed = []
    monkeypatch.setattr(desk.watch, "follow", lambda url, remote, up=None: followed.append((url, remote, up)))
    assert desk.connect_saved_remote() is False
    assert desk.status["phase"] == "reconnecting" and followed == [("http://192.168.1.50:8099", True, False)]
    monkeypatch.setattr(md, "http_json", lambda *a, **k: (200, {"hello": 1}, ""))
    desk.connect_saved_remote()
    assert desk.status["phase"] == "error" and "not as Marquee" in desk.status["message"]


def test_find_servers_api_is_guarded_and_skips_this_pcs_own(desk, monkeypatch):
    api = md.Api(desk)
    desk.window.url = "http://192.168.1.50:8099/"
    with pytest.raises(PermissionError):
        api.find_servers()
    desk.window.url = desk.shell.url
    seen = {}
    monkeypatch.setattr(servers, "scan", lambda addrs, port, also, skip: seen.update(also=also, skip=skip) or [{"url": also[0]}])
    monkeypatch.setattr(type(desk.local), "running", property(lambda self: True))
    desk.local.port = 8099
    res = api.find_servers()
    assert res == [{"url": "http://192.168.1.50:8099", "recent": True}]
    assert "http://127.0.0.1:8099" in seen["skip"]


def test_navigate_waits_until_the_asking_page_has_its_answer():
    """Ctrl+, on the console logged a JavascriptException: the window was sent to the
    settings before pywebview could hand the console its answer. Now the page loads a
    moment later, and if several asks come in that moment the newest one wins."""
    import time

    d = md.Desktop()
    loaded = []

    class Window:
        def load_url(self, url):
            loaded.append(url)

    d.window = Window()
    d.navigate("http://127.0.0.1:1/first")
    d.navigate("http://127.0.0.1:1/#settings")
    assert loaded == [], "not while the page that asked is still waiting for its answer"
    time.sleep(d.NAV_DELAY + 0.4)
    assert loaded == ["http://127.0.0.1:1/#settings"]
    d.quitting = True
    d.navigate("http://127.0.0.1:1/late")
    time.sleep(d.NAV_DELAY + 0.4)
    assert loaded == ["http://127.0.0.1:1/#settings"], "nothing loads once Marquee is quitting"
