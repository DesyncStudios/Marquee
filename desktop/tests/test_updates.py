"""The desktop app's update notice, against a stand-in for GitHub's API.

    desktop\\.venv\\Scripts\\python -m pytest desktop\\tests -q

Nothing here reaches the internet: a local server plays GitHub (the release
JSON and the installer download), and Setup itself is never run.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
sys.path[:0] = [str(DESKTOP), str(DESKTOP.parent)]
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="marquee-test-")  # before marquee_desktop reads it

import marquee_desktop as md  # noqa: E402
import updates  # noqa: E402

REPO = "someone/marquee"
INSTALLER = b"MZ" + os.urandom(300_000)


# ------------------------------------------------------------- fake GitHub
class FakeGitHub:
    def __init__(self) -> None:
        self.release: dict | None = None
        self.status = 200
        self.blob = INSTALLER
        self.slow = False
        self.hits: list[str] = []
        gh = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):  # noqa: N802
                gh.hits.append(self.path)
                if self.path == f"/repos/{REPO}/releases/latest":
                    body = json.dumps(gh.release or {}).encode()
                    self.send_response(gh.status if gh.release is not None else 404)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/download/"):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(gh.blob)))
                    self.end_headers()
                    for i in range(0, len(gh.blob), 32_768):
                        self.wfile.write(gh.blob[i:i + 32_768])
                        if gh.slow:
                            time.sleep(0.05)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def publish(self, version: str, *, digest: str | None = None, size: int | None = None, extra: list | None = None, **rel):
        name = f"MarqueeSetup-{version}.exe"
        self.release = {
            "tag_name": f"v{version}", "name": f"Marquee {version}", "html_url": f"https://github.com/{REPO}/releases/tag/v{version}",
            "body": "Discord embeds in the new look.", "published_at": "2026-12-04T18:00:00Z", "draft": False, "prerelease": False,
            "assets": [
                {"name": "Marquee-Portable.exe", "size": 1, "browser_download_url": f"https://github.com/{REPO}/releases/download/v{version}/Marquee-Portable.exe"},
                {"name": name, "size": len(self.blob) if size is None else size,
                 "digest": "sha256:" + (digest or hashlib.sha256(self.blob).hexdigest()),
                 "browser_download_url": f"https://github.com/{REPO}/releases/download/v{version}/{name}"},
            ] + (extra or []),
            **rel,
        }


@pytest.fixture()
def gh(monkeypatch):
    g = FakeGitHub()
    monkeypatch.setattr(updates, "UPDATE_REPO", REPO)
    monkeypatch.setattr(updates, "API", g.base)
    yield g
    g.srv.shutdown()


class Prefs(dict):
    saves = 0

    def save(self):
        self.saves += 1


def make(tmp_path, current="0.1.0", **kw):
    found, quits = [], []
    u = updates.Updater(Prefs(), current, tmp_path / "updates", on_found=found.append, quit_app=lambda: quits.append(1), **kw)
    return u, found, quits


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


# --------------------------------------------------------------------- logic
@pytest.mark.parametrize("a,b,want", [("0.2.0", "0.1.0", 1), ("0.1.0", "0.1.0", 0), ("0.10", "0.9", 1), ("1", "1.0.0", 0),
                                      ("0.1.0", "0.1.1", -1), ("2.0", "10.0", -1), ("v1.2", "1.2", 0)])
def test_compare(a, b, want):
    assert updates.compare(a, b) == want


@pytest.mark.parametrize("a,b,want", [
    ("1.1.0", "1.1.0b1", 1), ("1.1.0b1", "1.0.1", 1), ("1.1.0", "1.0.1", 1),        # a beta sits between
    ("1.1.0b2", "1.1.0b1", 1), ("1.1.0-beta.2", "1.1.0-beta.1", 1),                  # betas by number
    ("1.1.0", "1.1.0-beta.1", 1), ("1.1.0b1", "1.1.0-beta.1", 0), ("1.1.0-beta1", "1.1.0b1", 0),  # both spellings
    ("1.1.0rc1", "1.1.0b9", 1), ("1.1.0b1", "1.1.0a3", 1), ("1.1.0.dev2", "1.1.0a1", -1),       # dev < a < b < rc
    ("1.1.0rc2", "1.1.0", -1), ("v1.1.0b1", "1.1.0b1", 0), ("1.1.1b1", "1.1.0", 1),
])
def test_compare_knows_pre_releases(a, b, want):
    assert updates.compare(a, b) == want
    assert updates.compare(b, a) == -want


def test_the_real_release_is_offered_to_someone_on_its_beta(gh, tmp_path):
    """The user runs a local 1.1.0b1 build; when 1.1.0 is published, the app offers it.
    While GitHub's latest is still 1.0.1, the beta stays quiet."""
    gh.publish("1.0.1")
    u, found, _ = make(tmp_path, current="1.1.0b1")
    assert u.check(manual=True)["state"] != "available" and found == []
    gh.publish("1.1.0")
    st = u.check(manual=True)
    assert st["state"] == "available" and st["version"] == "1.1.0" and found == ["1.1.0"]


def test_pick_release_takes_newest_setup_from_this_repo_only():
    rel = {"html_url": f"https://github.com/{REPO}/releases/tag/v0.3.0", "body": "x" * 5000, "assets": [
        {"name": "MarqueeSetup-0.2.0.exe", "size": 5, "browser_download_url": f"https://github.com/{REPO}/releases/download/a/MarqueeSetup-0.2.0.exe"},
        {"name": "MarqueeSetup-0.3.0.exe", "size": 6, "digest": "sha256:ABC", "browser_download_url": f"https://github.com/{REPO}/releases/download/a/MarqueeSetup-0.3.0.exe"},
        {"name": "MarqueeSetup-9.0.0.exe", "size": 7, "browser_download_url": "https://evil.example/MarqueeSetup-9.0.0.exe"},
        {"name": "MarqueeSetup-8.0.0.exe", "size": 7, "browser_download_url": "https://github.com/other/repo/releases/download/a/MarqueeSetup-8.0.0.exe"},
        {"name": "Marquee-Portable.exe", "size": 1, "browser_download_url": f"https://github.com/{REPO}/releases/download/a/Marquee-Portable.exe"},
        {"name": "MarqueeSetup-latest.exe", "size": 1, "browser_download_url": f"https://github.com/{REPO}/releases/download/a/MarqueeSetup-latest.exe"},
    ]}
    p = updates.pick_release(rel, REPO)
    assert p["version"] == "0.3.0" and p["sha256"] == "abc" and p["size"] == 6
    assert p["page"].endswith("/releases/tag/v0.3.0") and len(p["notes"]) == updates.NOTES_MAX
    assert updates.pick_release({"assets": []}, REPO) is None
    # A release page link that isn't this repository's falls back to its releases list.
    rel["html_url"] = "https://evil.example/"
    assert updates.pick_release(rel, REPO)["page"] == f"https://github.com/{REPO}/releases"


def test_off_when_no_repo(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "UPDATE_REPO", "")
    u, found, _ = make(tmp_path)
    st = u.check(manual=True)
    assert st["enabled"] is False and not found and u.pending() is None


def test_newer_release_found_once(gh, tmp_path):
    gh.publish("0.2.0")
    u, found, _ = make(tmp_path)
    st = u.check()
    assert st["state"] == "available" and st["version"] == "0.2.0" and st["size"] == len(INSTALLER)
    assert found == ["0.2.0"]
    u.check()
    assert found == ["0.2.0"], "the tray says so once per version"
    gh.publish("0.3.0")
    u.check()
    assert found == ["0.2.0", "0.3.0"]


def test_same_or_older_is_up_to_date(gh, tmp_path):
    gh.publish("0.1.0")
    u, found, _ = make(tmp_path)
    assert u.check()["state"] == "current" and not found
    u2, _, _ = make(tmp_path, current="0.4.0")
    gh.publish("0.3.0")
    assert u2.check()["state"] == "current"


def test_no_release_yet_and_errors(gh, tmp_path):
    u, _, _ = make(tmp_path)
    assert u.check(manual=True)["state"] == "current"          # 404: nothing published yet, not an error
    gh.publish("0.2.0")
    gh.status = 500
    st = u.check(manual=True)
    assert st["state"] == "error" and "Try again later" in st["error"] and "HTTP" not in st["error"]
    gh.status = 403
    assert "limiting" in u.check(manual=True)["error"]
    gh.status = 200
    u.state = "idle"
    assert u.check()["state"] == "available"


def test_drafts_and_prereleases_ignored(gh, tmp_path):
    gh.publish("0.2.0", prerelease=True)
    u, found, _ = make(tmp_path)
    assert u.check()["state"] == "current" and not found


def test_update_after_installing_is_no_longer_pending(gh, tmp_path):
    gh.publish("0.2.0")
    u, _, _ = make(tmp_path)
    u.check()
    u.current = "0.2.0"  # Setup ran and Marquee opened again
    assert u.pending() is None and u.status()["state"] == "current"


def test_dismiss(gh, tmp_path):
    gh.publish("0.2.0")
    u, _, _ = make(tmp_path)
    u.check()
    assert u.dismiss()["dismissed"] is True
    gh.publish("0.3.0")
    assert u.check()["dismissed"] is False, "a newer version shows again"


def test_due(gh, tmp_path):
    u, _, _ = make(tmp_path)
    assert u.due()
    u.check()
    assert not u.due()
    u.prefs["update"]["checked"] = time.time() - updates.CHECK_EVERY - 1
    assert u.due()


# ------------------------------------------------------------------ installing
@pytest.fixture()
def installable(gh, monkeypatch, tmp_path):
    """Pretend this copy was installed by Setup, let the stand-in serve plain http,
    and record Setup's command line instead of running it."""
    app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Marquee"
    app.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(updates, "installed_dir", lambda: app)
    monkeypatch.setattr(updates.Updater, "_safe_url", staticmethod(lambda url: True))
    ran: list[list[str]] = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **kw: ran.append(args))
    return ran


def point_download_at_stub(u, gh):
    u.prefs["update"]["url"] = gh.base + "/download/" + u.prefs["update"]["name"]


def test_install_downloads_checks_and_runs_setup(gh, installable, tmp_path):
    gh.publish("0.2.0")
    u, _, quits = make(tmp_path)
    u.check()
    point_download_at_stub(u, gh)
    assert u.install()["ok"]
    assert wait_for(lambda: installable), u.status()
    args = installable[0]
    exe = Path(args[0])
    assert exe.name == "MarqueeSetup-0.2.0.exe" and exe.read_bytes() == INSTALLER
    for flag in ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/relaunch=1", "/CURRENTUSER"):
        assert flag in args
    assert u.status()["state"] == "installing"
    assert wait_for(lambda: quits, 5), "Marquee closes so Setup can replace it"


def test_install_refuses_a_mismatched_download(gh, installable, tmp_path):
    gh.publish("0.2.0", digest="0" * 64)
    u, _, quits = make(tmp_path)
    u.check()
    point_download_at_stub(u, gh)
    u.install()
    assert wait_for(lambda: u.state == "error")
    assert "didn't match" in u.status()["error"] and not installable and not quits
    assert not list((tmp_path / "updates").glob("MarqueeSetup-*.exe")), "a bad download is deleted"


def test_install_refuses_wrong_size_and_non_programs(gh, installable, tmp_path):
    gh.publish("0.2.0", size=12)
    u, _, _ = make(tmp_path)
    u.check()
    point_download_at_stub(u, gh)
    u.install()
    assert wait_for(lambda: u.state == "error") and "size" in u.error
    gh.blob = b"<html>not a program</html>"
    gh.publish("0.2.0")
    u.state = "idle"
    u.check()
    point_download_at_stub(u, gh)
    u.install()
    assert wait_for(lambda: u.state == "error") and "Windows program" in u.error and not installable


def test_install_can_be_cancelled(gh, installable, tmp_path):
    gh.blob = b"MZ" + os.urandom(3_000_000)
    gh.slow = True
    gh.publish("0.2.0")
    u, _, _ = make(tmp_path)
    u.check()
    point_download_at_stub(u, gh)
    u.install()
    assert wait_for(lambda: u.done > 0)
    u.cancel()
    assert wait_for(lambda: u.state == "idle")
    assert not installable and u.status()["state"] == "available"


def test_portable_or_source_copies_cannot_self_install(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "installed_dir", lambda: None)
    gh.publish("0.2.0")
    u, _, _ = make(tmp_path)
    st = u.check()
    assert st["can_install"] is False
    assert u.install()["ok"] is False


def test_setup_args_pin_this_install(tmp_path, monkeypatch):
    u, _, _ = make(tmp_path)
    where = tmp_path / "Programs" / "Marquee"
    monkeypatch.setattr(updates, "installed_dir", lambda: where)
    monkeypatch.setattr(updates, "install_scope", lambda w: "/CURRENTUSER" if w == where else "?")
    args = u.setup_args(tmp_path / "s.exe")
    assert "/CURRENTUSER" in args and f"/DIR={where}" in args and "/ALLUSERS" not in args


class FakeKey:
    def __init__(self, loc):
        self.loc = loc

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_registry(monkeypatch, hkcu=None, hklm=None):
    import winreg

    def open_key(root, sub, res=0, access=0):
        loc = hkcu if root == winreg.HKEY_CURRENT_USER else hklm
        if loc is None or sub != updates.UNINSTALL_KEY:
            raise OSError("no key")
        return FakeKey(loc)

    monkeypatch.setattr(winreg, "OpenKey", open_key)
    monkeypatch.setattr(winreg, "QueryValueEx", lambda k, name: (k.loc + "\\", 1))


def test_install_scope_comes_from_setups_own_entry(tmp_path, monkeypatch):
    # The regression: a per-user copy whose data folder had been moved was updated as "all users",
    # which made Setup elevate and install a second copy into Program Files.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "elsewhere"))
    where = tmp_path / "app"
    fake_registry(monkeypatch, hkcu=str(where))
    assert updates.install_scope(where) == "/CURRENTUSER"
    fake_registry(monkeypatch, hklm=r"C:\Program Files\Marquee")
    assert updates.install_scope(Path(r"C:\Program Files\Marquee")) == "/ALLUSERS"
    fake_registry(monkeypatch)  # not registered: decided by the folder
    assert updates.install_scope(where) == "/CURRENTUSER"
    monkeypatch.setenv("ProgramW6432", r"C:\Program Files")
    assert updates.install_scope(Path(r"C:\Program Files\Marquee")) == "/ALLUSERS"


def test_signed_copies_only_take_installers_from_the_same_signer(tmp_path, monkeypatch):
    f = tmp_path / "MarqueeSetup-0.2.0.exe"
    f.write_bytes(INSTALLER)
    p = {"size": len(INSTALLER), "sha256": hashlib.sha256(INSTALLER).hexdigest()}
    assert updates.Updater.verify(f, p) == ""                    # unsigned build, no signer set: size + hash only
    monkeypatch.setattr(updates, "UPDATE_SIGNER", "CN=Marquee")
    monkeypatch.setattr(updates, "signature", lambda path: ("NotSigned", ""))
    assert "signed" in updates.Updater.verify(f, p)
    monkeypatch.setattr(updates, "signature", lambda path: ("Valid", "CN=Someone Else"))
    assert "signed" in updates.Updater.verify(f, p)
    monkeypatch.setattr(updates, "signature", lambda path: ("Valid", "CN=Marquee"))
    assert updates.Updater.verify(f, p) == ""


# ------------------------------------------------------ the window's API (Api)
class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


@pytest.fixture()
def desk(gh, monkeypatch):
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    opened = []
    monkeypatch.setattr(md.webbrowser, "open", opened.append)
    d._opened = opened
    return d


def test_api_update_calls(desk, gh):
    newer = f"{int(md.app_version().split('.')[0]) + 1}.0.0"   # always newer than this copy, whatever its version
    gh.publish(newer)
    api = md.Api(desk)
    st = api.state()
    assert st["update"]["enabled"] and st["version"] == md.app_version()
    res = api.check_updates()
    assert res["version"] == newer and api.update_status()["state"] == "available"
    assert api.install_update()["ok"] is False  # running from source: not installed by Setup
    assert api.download_update_in_browser()["ok"] and desk._opened == [f"https://github.com/{REPO}/releases/tag/v{newer}"]
    assert api.dismiss_update()["dismissed"] is True
    assert isinstance(api.log_tail(3), list)


def test_api_refuses_other_pages(desk, gh):
    desk.window.url = "http://192.168.1.50:8099/"   # a server's page in the same window
    api = md.Api(desk)
    for call in (api.update_status, api.check_updates, api.install_update, api.cancel_update, api.dismiss_update,
                 api.download_update_in_browser, api.log_tail):
        with pytest.raises(PermissionError):
            call()
    assert not gh.hits


def test_show_setup_sections(desk, monkeypatch):
    seen = []
    monkeypatch.setattr(desk, "show_setup", seen.append)
    api = md.Api(desk)
    for s in ("updates", "general", "connection", "access", "settings", "javascript:alert(1)"):
        api.show_setup(s)
    assert seen == ["updates", "general", "connection", "access", "settings", ""]


# ------------------------------------------------- signing in to Jellyfin
class FakeJellyfin:
    """Just enough Jellyfin for the sign-in: users, sessions and API keys."""

    def __init__(self, admin=True, keys=None) -> None:
        self.admin, self.keys, self.calls, self.logged_out = admin, list(keys or []), [], []
        jf = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send(self, code, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _token(self):
                auth = self.headers.get("Authorization", "")
                return auth.split('Token="', 1)[1].split('"', 1)[0] if 'Token="' in auth else ""

            def do_GET(self):  # noqa: N802
                jf.calls.append(("GET", self.path, self._token()))
                if self.path == "/System/Info/Public":
                    return self._send(200, {"Id": "x", "ServerName": "Home Media", "Version": "10.11.2"})
                if self.path == "/System/Info":
                    ok = self._token() in [k["AccessToken"] for k in jf.keys]
                    return self._send(200 if ok else 401, {"Id": "x"} if ok else None)
                if self.path == "/Auth/Keys":
                    return self._send(200 if self._token() == "session" else 401, {"Items": jf.keys})
                return self._send(404)

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                jf.calls.append(("POST", self.path, self._token()))
                if self.path == "/Users/AuthenticateByName":
                    if body.get("Username") == "admin" and body.get("Pw") == "secret":
                        return self._send(200, {"AccessToken": "session", "User": {"Policy": {"IsAdministrator": jf.admin}}})
                    return self._send(401)
                if self.path.startswith("/Auth/Keys?app="):
                    jf.keys.append({"AppName": self.path.split("=", 1)[1], "AccessToken": "newkey" + str(len(jf.keys)),
                                    "DateCreated": "2026-12-01T00:00:00Z"})
                    return self._send(204)
                if self.path == "/Sessions/Logout":
                    jf.logged_out.append(self._token())
                    return self._send(204)
                return self._send(404)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture()
def shell_api(monkeypatch):
    d = md.Desktop()
    d.shell.port = 5555
    d.window = FakeWindow(d.shell.url)
    return md.Api(d)


def test_sign_in_makes_marquees_own_key_and_signs_out(shell_api):
    jf = FakeJellyfin()
    r = shell_api.jellyfin_sign_in(jf.url, "admin", "secret")
    assert r["ok"] and r["key"] == "newkey0" and r["key_ok"] and r["name"] == "Home Media"
    assert jf.keys[0]["AppName"] == "Marquee"
    assert jf.logged_out == ["session"], "the sign-in session is ended; only the API key stays"
    assert not any("secret" in str(c) for c in jf.calls)
    jf.srv.shutdown()


def test_sign_in_reuses_an_existing_marquee_key(shell_api):
    jf = FakeJellyfin(keys=[{"AppName": "Marquee", "AccessToken": "old", "DateCreated": "2026-01-01"},
                            {"AppName": "Other", "AccessToken": "x", "DateCreated": "2026-02-01"}])
    r = shell_api.jellyfin_sign_in(jf.url, "admin", "secret")
    assert r["ok"] and r["key"] == "old" and len(jf.keys) == 2
    jf.srv.shutdown()


def test_sign_in_refusals(shell_api):
    jf = FakeJellyfin()
    assert "didn't accept" in shell_api.jellyfin_sign_in(jf.url, "admin", "wrong")["error"]
    assert "user name" in shell_api.jellyfin_sign_in(jf.url, "  ", "secret")["error"]
    jf.admin = False
    r = shell_api.jellyfin_sign_in(jf.url, "admin", "secret")
    assert "administrator" in r["error"] and not jf.keys and jf.logged_out == ["session"]
    jf.srv.shutdown()
    assert "Nothing answered" in shell_api.jellyfin_sign_in(jf.url, "admin", "secret")["error"]


def test_open_current_only_goes_to_known_console_pages(shell_api, monkeypatch):
    d = shell_api._d
    d.prefs["mode"] = "local"
    monkeypatch.setattr(type(d.local), "running", property(lambda self: True))
    went = []
    monkeypatch.setattr(d, "navigate", went.append)
    shell_api.open_current("/discord")
    shell_api.open_current("https://evil.example/")
    assert went == [d.console.entry_url("/discord"), d.console.entry_url("/")]   # the app's own console
    assert d.console.local and d.console.target == d.local.url


def test_fit_geometry_keeps_windows_on_screen(monkeypatch):
    import types

    import webview

    scr = types.SimpleNamespace(x=0, y=0, width=1366, height=768, frame=types.SimpleNamespace(X=0, Y=0, Width=1366, Height=728))
    monkeypatch.setattr(webview, "screens", [scr], raising=False)
    g = md.fit_geometry({})
    assert g["w"] <= 1366 - 48 and g["h"] <= 728 - 48 and g["x"] is None
    g = md.fit_geometry({"w": 1000, "h": 700, "x": 3000, "y": 100})  # its monitor was unplugged
    assert g["x"] is None and g["w"] == 1000
    g = md.fit_geometry({"w": 1000, "h": 700, "x": 100, "y": 50, "max": True})
    assert (g["x"], g["y"], g["max"]) == (100, 50, True)


def test_the_repository_name_is_matched_without_case():
    """GitHub names aren't case-sensitive and its API answers in its own spelling: an update
    from "desyncstudios/marquee" is the same repository as UPDATE_REPO "DesyncStudios/Marquee"."""
    rel = {"html_url": "https://github.com/desyncstudios/marquee/releases/tag/v9.9.9", "assets": [
        {"name": "MarqueeSetup-9.9.9.exe", "size": 5,
         "browser_download_url": "https://github.com/desyncstudios/marquee/releases/download/v9.9.9/MarqueeSetup-9.9.9.exe"},
        {"name": "MarqueeSetup-9.9.8.exe", "size": 5,
         "browser_download_url": "https://github.com/someone-else/marquee/releases/download/v9.9.8/MarqueeSetup-9.9.8.exe"}]}
    got = updates.pick_release(rel, "DesyncStudios/Marquee")
    assert got and got["version"] == "9.9.9" and got["url"].startswith("https://github.com/desyncstudios/"), got
    assert got["page"] == "https://github.com/desyncstudios/marquee/releases/tag/v9.9.9"
    assert updates.pick_release({"assets": rel["assets"][1:]}, "DesyncStudios/Marquee") is None, "another repository's file never"


def test_a_saved_update_from_another_repository_is_never_offered(gh, tmp_path):
    """2026-11-29: a test once left a "2.0.0 is available" for another repository in the real
    settings, and the app would have offered it. A saved update counts only when a check of this
    app's own repository saved it."""
    gh.publish("2.0.0")
    u, _, _ = make(tmp_path, current="1.0.0")
    assert u.check()["state"] == "available" and u.pending()["version"] == "2.0.0"
    u.prefs["update"]["repo"] = "elsewhere/other"          # saved while the app used another repository
    assert u.pending() is None and u.status().get("state") != "available"
    u.prefs["update"]["repo"] = REPO.upper()                 # this repository, in any spelling
    assert u.pending() and u.pending()["version"] == "2.0.0"
    del u.prefs["update"]["repo"]                            # saved by hand, not by a check
    assert u.pending() is None
