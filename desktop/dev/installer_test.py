"""End-to-end test of the built installer, on this PC, in throwaway folders.

    desktop\\.venv\\Scripts\\python desktop\\dev\\installer_test.py

Needs dist\\MarqueeSetup-<version>.exe (run desktop\\build.ps1 first). It:

1. installs silently into a temp folder (per user, no shortcuts kept),
2. starts the installed Marquee (first start, so its window opens on this PC's
   screen) and checks a second launch hands over,
3. upgrades with Setup while Marquee runs,
4. updates the way the app's Updates screen does: a stand-in GitHub serves the
   installer, the app's own updater downloads, checks and runs it, and Setup
   closes Marquee, upgrades and opens it again,
5. uninstalls while Marquee runs.

Marquee's data goes to a temp LOCALAPPDATA, never the real one. Windows may
show Setup's progress window during step 4.
"""
from __future__ import annotations

import ctypes
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

os.environ["MARQUEE_RELAY_URL"] = "off"   # never the live Discord relay from a check (the app, its own Marquee and the test servers inherit this)
os.environ["MARQUEE_UPDATE_REPO"] = "off"   # and never GitHub's update check

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
ROOT = DESKTOP.parent
sys.path[:0] = [str(DESKTOP), str(ROOT)]

from app import __version__  # noqa: E402

SETUP = ROOT / "dist" / f"MarqueeSetup-{__version__}.exe"
APPID = "{8E2C5B7A-4F1D-4C3B-9A61-2D7F0E5B9C13}_is1"
results: list[tuple[bool, str]] = []


def check(ok: bool, what: str) -> bool:
    results.append((bool(ok), what))
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    return bool(ok)


def running() -> bool:
    k32 = ctypes.windll.kernel32
    k32.OpenMutexW.restype = wintypes.HANDLE
    h = k32.OpenMutexW(0x00100000, False, "Local\\MarqueeDesktop")
    if h:
        k32.CloseHandle(h)
    return bool(h)


def wait(cond, timeout: float, step: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except OSError:  # a log Setup still has open
            pass
        time.sleep(step)
    return False


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def hklm_entry() -> bool:
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                           rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APPID}", 0, winreg.KEY_READ | view))
            return True
        except OSError:
            pass
    return False


def log_text(lad: Path) -> str:
    try:
        return (lad / "Marquee" / "logs" / "marquee.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def uninstall_key() -> dict:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APPID}") as k:
            return {n: winreg.QueryValueEx(k, n)[0] for n in ("DisplayVersion", "InstallLocation", "DisplayName", "Publisher")}
    except OSError:
        return {}


def main() -> int:
    if not SETUP.exists():
        sys.exit(f"{SETUP} is missing: run desktop\\build.ps1 first")
    if running():
        sys.exit("Quit the Marquee that's running first (this test needs the single-instance lock).")
    if uninstall_key() or hklm_entry():
        sys.exit("Marquee is installed on this PC for real; this test won't touch that install.")
    tmp = Path(tempfile.mkdtemp(prefix="marquee-setup-test-"))
    app, lad = tmp / "app", tmp / "localappdata"
    lad.mkdir()
    env = dict(os.environ, LOCALAPPDATA=str(lad))
    os.environ["LOCALAPPDATA"] = str(lad)   # Setup started by the updater (step 4) inherits it too
    exe = app / "Marquee.exe"
    print(f"Testing {SETUP.name} in {tmp}")

    # 1. Install
    t = time.monotonic()
    p = subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={app}",
                        "/TASKS=", f"/LOG={tmp / 'install.log'}"], timeout=300)
    check(p.returncode == 0, f"silent install exits 0 ({time.monotonic() - t:.1f} s)")
    check(exe.exists() and (app / "unins000.exe").exists() and (app / "_internal").is_dir(), "app, uninstaller and _internal are in place")
    key = uninstall_key()
    check(key.get("DisplayVersion") == __version__, f"Settings > Apps lists Marquee {__version__}")
    check(key.get("Publisher") == "Desync Studios", f"Settings > Apps shows the publisher as Desync Studios ({key.get('Publisher')!r})")
    check((app / "_internal" / "desktop" / "marquee.ico").exists(), "tray icon file bundled")
    check((app / "_internal" / "desktop" / "shell" / "index.html").exists(), "setup screens bundled")

    # 2. Run, then a second launch hands over
    t = time.monotonic()
    subprocess.Popen([str(exe)], env=env)
    check(wait(running, 30), f"installed Marquee starts ({time.monotonic() - t:.1f} s to the lock)")
    check(wait(lambda: "Marquee Desktop" in log_text(lad), 30), "it logs its start to the temp data folder")
    time.sleep(4)
    t = time.monotonic()
    p2 = subprocess.run([str(exe)], env=env, timeout=60)
    check(p2.returncode == 0 and time.monotonic() - t < 15, f"second launch hands over and exits ({time.monotonic() - t:.1f} s)")
    check(running(), "the first copy keeps running")

    # 3. Upgrade with Setup while it runs
    before = exe.stat().st_mtime_ns
    t = time.monotonic()
    p = subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/LOG={tmp / 'upgrade.log'}"], timeout=300)
    check(p.returncode == 0, f"upgrade while running exits 0 ({time.monotonic() - t:.1f} s)")
    up = read(tmp / "upgrade.log")
    # Setup keeps the files' original timestamps, so its log is what shows they were copied again.
    check(f"Dest filename: {exe}" in up and "Installing the file." in up, "the app's files were replaced in the same folder")
    check("asking it to quit" in up, "Setup asked Marquee to quit first")
    check(not running(), "a plain Setup upgrade leaves Marquee closed (no relaunch)")
    check(uninstall_key().get("InstallLocation", "").rstrip("\\").lower() == str(app).lower(), "the upgrade kept the install folder")

    # 4. Update the way the Updates screen does it
    import updates

    blob = SETUP.read_bytes()
    name = "MarqueeSetup-9.9.9.exe"
    repo = "someone/marquee"

    class GH(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):  # noqa: N802
            if self.path.endswith("/releases/latest"):
                body = json.dumps({"html_url": f"https://github.com/{repo}/releases/tag/v9.9.9", "body": "Test", "assets": [
                    {"name": name, "size": len(blob), "digest": "sha256:" + hashlib.sha256(blob).hexdigest(),
                     "browser_download_url": f"https://github.com/{repo}/releases/download/v9.9.9/{name}"}]}).encode()
            elif self.path == "/dl":
                body = blob
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GH)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    updates.UPDATE_REPO, updates.API = repo, f"http://127.0.0.1:{srv.server_address[1]}"
    updates.installed_dir = lambda: app
    updates.Updater._safe_url = staticmethod(lambda url: True)   # the stand-in is plain http

    subprocess.Popen([str(exe)], env=env)
    check(wait(running, 30), "Marquee running again before the in-app update")
    time.sleep(4)
    starts_before = log_text(lad).count("Marquee Desktop")

    class P(dict):
        def save(self):
            pass

    quits: list[int] = []
    u = updates.Updater(P(), __version__, tmp / "updates", quit_app=lambda: quits.append(1))
    st = u.check(manual=True)
    check(st.get("version") == "9.9.9" and st.get("can_install"), "the updater sees 9.9.9 and can install it")
    u.prefs["update"]["url"] = f"{updates.API}/dl"
    planned = u.setup_args(tmp / "x.exe")
    # Safety: never let this test run Setup for all users (that elevates and installs into Program Files).
    if not check("/CURRENTUSER" in planned and f"/DIR={app}" in planned, f"Setup would upgrade this per-user copy in place: {planned[-2:]}"):
        subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300)
        return finish(tmp)
    t = time.monotonic()
    check(u.install()["ok"], "install started")
    check(wait(lambda: u.state in ("installing", "error"), 120), f"downloaded and checked ({u.state} {u.error})")
    check(u.state == "installing", "the download passed the size and SHA-256 checks")
    setup_log = tmp / "updates" / "setup.log"
    done = wait(lambda: "Log closed" in read(setup_log), 240, 0.5)
    check(done, f"Setup finished ({time.monotonic() - t:.1f} s)")
    text = read(setup_log)
    check("asking it to quit" in text, "Setup closed the running Marquee")
    check(f"Dest filename: {exe}" in text and "Installing the file." in text, "the app's files were replaced in the same folder")
    check(not hklm_entry(), "no all-users copy was made")
    check(wait(running, 30), "Setup opened Marquee again")
    check(wait(lambda: log_text(lad).count("Marquee Desktop") > starts_before, 30), "the reopened Marquee logged its start")
    check("--updated" in text, "it was opened with --updated")
    check(quits == [1], "the app was told to get out of Setup's way")
    srv.shutdown()
    time.sleep(3)

    # 5. Uninstall while it runs
    t = time.monotonic()
    p = subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={tmp / 'uninstall.log'}"], timeout=300)
    check(p.returncode == 0, f"uninstall while running exits 0 ({time.monotonic() - t:.1f} s)")
    check(wait(lambda: not running(), 30), "Marquee closed")
    check(wait(lambda: not exe.exists(), 30), "the app's files are gone")
    check(not uninstall_key(), "Settings > Apps no longer lists it")
    check((lad / "Marquee" / "marquee.db").exists() or (lad / "Marquee").exists(), "Marquee's data folder is kept (the default answer)")
    log = log_text(lad)
    check("Traceback" not in log, "no tracebacks in Marquee's log")
    return finish(tmp)


def finish(tmp: Path) -> int:
    passed = sum(ok for ok, _ in results)
    print(f"\n{passed}/{len(results)} passed. Logs kept in {tmp}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
