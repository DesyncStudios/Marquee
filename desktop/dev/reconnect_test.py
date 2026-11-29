"""The real app, opening "a server" that goes away and comes back.

    desktop\\.venv\\Scripts\\python desktop\\dev\\reconnect_test.py [path\\to\\Marquee.exe]

A stand-in Marquee server runs on this PC. The app (the built
dist\\Marquee\\Marquee.exe by default, with a throwaway LOCALAPPDATA) is set to
open it:
1. the server is down when the app starts, then comes up: the app goes in by itself;
2. the server stops while the app shows it: the app notices and shows Reconnecting;
3. the server comes back: the app goes back in by itself.
The app's window opens on screen while this runs.
"""
from __future__ import annotations

import ctypes
import os
import http.server
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

os.environ["MARQUEE_RELAY_URL"] = "off"   # never the live Discord relay from a check (the app, its own Marquee and the test servers inherit this)
os.environ["MARQUEE_UPDATE_REPO"] = "off"   # and never GitHub's update check

ROOT = Path(__file__).resolve().parents[2]
EXE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "Marquee" / "Marquee.exe"
results: list[bool] = []


def check(ok: bool, what: str) -> bool:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    return bool(ok)


class Fake:
    def __init__(self, port: int) -> None:
        self.port, self.srv = port, None

    def start(self) -> None:
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):  # noqa: N802
                if self.path.startswith("/api/healthz"):
                    body, ctype = json.dumps({"ok": True, "bot_ready": True, "jellyfin_state": "ok"}).encode(), "application/json"
                elif self.path.startswith("/api/identity"):   # a set-up 1.0 server, no password
                    body, ctype = json.dumps({"app": "marquee", "id": "fake", "name": "Fake Marquee", "version": "1.0.0", "api": 1,
                                              "setup_needed": False, "setup_done": True, "password": False}).encode(), "application/json"
                else:
                    body, ctype = b"<!doctype html><title>Fake Marquee</title><body style='background:#0B0C0F;color:#ECEEF2;font:16px sans-serif'>Fake Marquee server</body>", "text/html"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            self.srv = None


def running() -> bool:
    k32 = ctypes.windll.kernel32
    k32.OpenMutexW.restype = wintypes.HANDLE
    h = k32.OpenMutexW(0x00100000, False, "Local\\MarqueeDesktop")
    if h:
        k32.CloseHandle(h)
    return bool(h)


def quit_app() -> None:
    k32 = ctypes.windll.kernel32
    k32.OpenEventW.restype = wintypes.HANDLE
    h = k32.OpenEventW(0x0002, False, "Local\\MarqueeDesktopQuit")
    if h:
        k32.SetEvent(h)
        k32.CloseHandle(h)


def main() -> int:
    if not EXE.exists():
        sys.exit(f"{EXE} is missing: run desktop\\build.ps1 first")
    if running():
        sys.exit("Quit the Marquee that's running first.")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    tmp = Path(tempfile.mkdtemp(prefix="marquee-reconnect-test-"))
    data = tmp / "Marquee"
    data.mkdir(parents=True)
    url = f"http://127.0.0.1:{port}"
    (data / "desktop.json").write_text(json.dumps({"mode": "remote", "remote_url": url, "recent": [url], "notify": True}), encoding="utf-8")
    log = data / "logs" / "marquee.log"
    read = lambda: log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""  # noqa: E731

    def wait_for(text: str, count: int, timeout: float) -> float | None:
        t = time.monotonic()
        while time.monotonic() - t < timeout:
            if read().count(text) >= count:
                return time.monotonic() - t
            time.sleep(0.25)
        return None

    fake = Fake(port)
    env = dict(__import__("os").environ, LOCALAPPDATA=str(tmp))
    print(f"Testing {EXE} against a stand-in server at {url} (data in {tmp})")
    proc = subprocess.Popen([str(EXE)], env=env)
    try:
        check(wait_for("Marquee Desktop", 1, 40) is not None, "the app starts")
        # The window takes a few seconds to open before it first asks the server.
        check(wait_for("waiting for it", 1, 40) is not None,
              "with the server down at start, it shows Reconnecting (no browser error page)")
        fake.start()
        dt = wait_for("Watch: up", 1, 30)
        check(dt is not None, f"the server comes up: the app goes in by itself ({dt and round(dt, 1)} s)")
        time.sleep(4)
        fake.stop()
        dt = wait_for("Watch: down", 1, 40)
        check(dt is not None, f"the server stops: the app notices and shows Reconnecting ({dt and round(dt, 1)} s)")
        time.sleep(6)
        fake.start()
        dt = wait_for("Watch: up", 2, 30)
        check(dt is not None, f"the server is back: the app reconnects by itself ({dt and round(dt, 1)} s)")
        check("Traceback" not in read(), "no tracebacks in the log")
    finally:
        quit_app()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
        fake.stop()
    check(not running(), "the app quit cleanly")
    print(f"\n{sum(results)}/{len(results)} passed. Log: {log}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
