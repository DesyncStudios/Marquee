"""Upgrade an older Marquee to a newer one with Setup, keeping the user's data.

    desktop\\.venv\\Scripts\\python desktop\\dev\\upgrade_test.py dist\\MarqueeSetup-0.1.0.exe dist\\MarqueeSetup-1.0.0.exe

In throwaway folders (a temp install folder and a temp LOCALAPPDATA):
1. installs the older version and gives it a user's data: a saved server with the
   app's token, a Discord token (both DPAPI), the window's sign-ins, a database;
2. starts it, then installs the newer version over it while it runs;
3. checks one Apps entry with the new version, the new exe, the data untouched and
   the tokens still readable, and the new version starting and noticing the update;
4. uninstalls, and checks the data stays.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path

os.environ["MARQUEE_RELAY_URL"] = "off"   # never the live Discord relay from a check (the app, its own Marquee and the test servers inherit this)
os.environ["MARQUEE_UPDATE_REPO"] = "off"   # and never GitHub's update check

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
ROOT = DESKTOP.parent
APPID = "{8E2C5B7A-4F1D-4C3B-9A61-2D7F0E5B9C13}_is1"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
results: list[bool] = []


def check(ok, what: str) -> bool:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    return bool(ok)


def running() -> bool:
    k32 = ctypes.windll.kernel32
    k32.OpenMutexW.restype = wintypes.HANDLE
    h = k32.OpenMutexW(0x00100000, False, "Local\\MarqueeDesktop")
    if h:
        k32.CloseHandle(h)
    return bool(h)


def wait(cond, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except OSError:
            pass
        time.sleep(0.25)
    return False


def marquee_entries() -> list[tuple[str, str, str]]:
    """Every Apps entry named Marquee: (hive, key, version)."""
    out = []
    for hive, name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                root = winreg.OpenKey(hive, UNINSTALL, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    sub = winreg.EnumKey(root, i)
                    try:
                        with winreg.OpenKey(root, sub) as k:
                            if winreg.QueryValueEx(k, "DisplayName")[0] == "Marquee":
                                entry = (name, sub, str(winreg.QueryValueEx(k, "DisplayVersion")[0]))
                                if entry not in out:
                                    out.append(entry)
                    except OSError:
                        pass
    return out


def file_version(path: Path) -> str:
    ps = f"(Get-Item -LiteralPath '{path}').VersionInfo.ProductVersion"
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip()


def main() -> int:
    old, new = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if running() or marquee_entries():
        sys.exit("Marquee is running or installed on this PC; this test won't touch a real install.")
    tmp = Path(tempfile.mkdtemp(prefix="marquee-upgrade-test-"))
    app, lad = tmp / "app", tmp / "localappdata"
    data = lad / "Marquee"
    (data / "WebView").mkdir(parents=True)
    (data / "backups").mkdir()
    os.environ["LOCALAPPDATA"] = str(lad)
    env = dict(os.environ)
    sys.path[:0] = [str(DESKTOP), str(ROOT)]
    import marquee_desktop as md

    # A user's data, as an older Marquee left it.
    server = "http://192.168.1.50:8099"
    prefs = {"mode": "", "recent": [server], "notify": True,
             "discord_token": md.protect("discord-token-for-test"),
             "servers": {server: {"id": "abc123", "name": "Home Media", "token": md.protect("mqd_token_for_test")}}}
    (data / "desktop.json").write_text(json.dumps(prefs), encoding="utf-8")
    (data / "WebView" / "signed-in.txt").write_text("the window's sign-ins", encoding="utf-8")
    (data / "marquee.db").write_bytes(b"SQLite format 3\x00" + os.urandom(4096))
    db_before = (data / "marquee.db").read_bytes()
    (data / "backups" / "marquee-backup.zip").write_bytes(b"PK" + os.urandom(512))
    log = data / "logs" / "marquee.log"
    read_log = lambda: log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""  # noqa: E731

    print(f"Upgrading {old.name} -> {new.name} in {tmp}")
    p = subprocess.run([str(old), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={app}", "/TASKS=",
                        f"/LOG={tmp / 'install-old.log'}"], timeout=300)
    check(p.returncode == 0, f"{old.name} installs")
    check([e[2] for e in marquee_entries()] == [old.stem.split("-")[-1]], f"Settings > Apps: {marquee_entries()}")
    subprocess.Popen([str(app / "Marquee.exe")], env=env)
    check(wait(running, 30) and wait(lambda: "Marquee Desktop" in read_log(), 30), "the old version runs on the user's data")
    time.sleep(4)
    old_version = old.stem.split("-")[-1]
    check(f"Marquee Desktop {old_version} starting" in read_log(), f"it's {old_version}")

    p = subprocess.run([str(new), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/LOG={tmp / 'upgrade.log'}"], timeout=300)
    check(p.returncode == 0, f"{new.name} installs over it while it runs")
    check(not running(), "Setup closed the old version first")
    entries = marquee_entries()
    new_version = new.stem.split("-")[-1]
    check(len(entries) == 1 and entries[0][2] == new_version and entries[0][0] == "HKCU",
          f"one Apps entry, now {new_version}: {entries}")
    check(file_version(app / "Marquee.exe") == new_version, f"Marquee.exe in the same folder is {file_version(app / 'Marquee.exe')}")

    saved = json.loads((data / "desktop.json").read_text(encoding="utf-8"))
    check(md.unprotect(saved["servers"][server]["token"]) == "mqd_token_for_test", "the saved server and its token (DPAPI) survive")
    check(md.unprotect(saved["discord_token"]) == "discord-token-for-test", "the Discord token (DPAPI) survives")
    check((data / "WebView" / "signed-in.txt").exists(), "the window's sign-ins survive")
    check((data / "marquee.db").read_bytes() == db_before and (data / "backups" / "marquee-backup.zip").exists(), "the database and backups are untouched")

    starts = read_log().count("Marquee Desktop")
    subprocess.Popen([str(app / "Marquee.exe")], env=env)
    check(wait(running, 30) and wait(lambda: read_log().count("Marquee Desktop") > starts, 30), "the new version starts")
    time.sleep(5)
    check(f"Marquee Desktop {new_version} starting" in read_log(), f"it's {new_version}")
    saved = json.loads((data / "desktop.json").read_text(encoding="utf-8"))
    check(saved.get("last_version") == new_version, f"it noticed the update (last_version {saved.get('last_version')!r})")
    check(md.unprotect(saved["servers"][server]["token"]) == "mqd_token_for_test", "the token still reads after the new version saved its settings")

    p = subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={tmp / 'uninstall.log'}"], timeout=300)
    check(p.returncode == 0 and wait(lambda: not running(), 30), "uninstall closes it and succeeds")
    check(wait(lambda: not (app / "Marquee.exe").exists(), 30) and not marquee_entries(), "the app and its Apps entry are gone")
    check((data / "desktop.json").exists() and (data / "marquee.db").exists(), "the user's data is kept (the default answer)")
    check("Traceback" not in read_log(), "no tracebacks in the log")
    print(f"\n{sum(results)}/{len(results)} passed. Logs kept in {tmp}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
