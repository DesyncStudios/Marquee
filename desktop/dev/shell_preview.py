"""Open the desktop app's setup screens in a browser, or render them to PNGs.

The screens normally talk to the app through ``window.pywebview.api``;
here ``mock_api.js`` stands in for it, with one scenario per ``?s=``.

    desktop\\.venv\\Scripts\\python desktop\\dev\\shell_preview.py            # serve on :8765
    desktop\\.venv\\Scripts\\python desktop\\dev\\shell_preview.py --shoot OUT  # PNG per screen

Renders use headless Microsoft Edge at real window sizes (the app opens at
1360x880 and can't be made smaller than 960x640).
"""
from __future__ import annotations

import argparse
import http.server
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
ROOT = DESKTOP.parent
STATIC = ROOT / "app" / "web" / "static"
SHELL = DESKTOP / "shell"
EDGE = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]

# (file name, query string, screen, width, height)
SHOTS = [
    ("01-welcome", "s=welcome&found=0", "", 1360, 880),                 # Where is your Jellyfin?
    ("01a-welcome-pc", "s=welcome&fill=1&found=0", "local", 1360, 880),  # On this PC
    ("01b-welcome-key", "s=welcome&found=0", "local", 1360, 880),
    ("01c-welcome-none", "s=local-none", "local", 1360, 880),
    ("01d-welcome-found", "s=welcome&found=1", "", 1360, 880),
    ("01e-welcome-found-min", "s=welcome&found=2", "", 960, 640),
    ("03-remote", "s=remote&found=2", "remote", 1360, 880),            # On another computer or server
    ("03b-remote-none", "s=remote&found=0", "remote", 1360, 880),
    ("03c-signin", "s=signin", "signin", 1360, 880),                   # the server asks the app to sign in again
    ("13c-server-old", "s=server-old", "starting", 1360, 880),          # This Marquee server needs an update
    ("15-setup-discord", "s=setup-needed&ssnext=discord", "starting", 1360, 880),  # Set up your Discord bot / Skip
    ("15b-settings-discord-server", "s=settings-remote", "discord", 1360, 880),     # guided card, bot online
    ("15c-settings-discord-server-none", "s=settings-remote&dcnone=1", "discord", 1360, 880),
    ("15d-settings-discord-this-pc", "s=discord", "discord", 1360, 880),            # this PC: the same guided card
    ("05b-settings-remote-found", "s=settings-remote&found=2", "settings", 1360, 1000),
    ("05c-settings-reconnecting", "s=settings-reconnecting", "general", 1360, 1000),
    ("13b-reconnecting", "s=reconnecting", "starting", 1360, 880),
    ("04-settings-local", "s=settings-local", "settings", 1360, 880),
    ("04b-settings-local-full", "s=settings-local", "settings", 1360, 1500),
    ("04c-discord", "s=discord", "discord", 1360, 1000),
    ("05-settings-remote", "s=settings-remote", "settings", 1360, 880),
    ("06-updates-available", "s=settings-update&repo=DesyncStudios/marquee", "updates", 1360, 880),
    ("06a-strip", "s=settings-update", "general", 1360, 880),
    ("06b-updates-downloading", "s=settings-downloading", "updates", 1360, 880),
    ("06c-updates-error", "s=settings-update-error", "updates", 1360, 880),
    ("06d-updates-portable", "s=settings-portable", "updates", 1360, 880),
    ("06e-updates-current", "s=settings-local", "updates", 1360, 880),
    ("07-access", "s=access", "access", 1360, 880),
    ("07b-access-full", "s=access", "access", 1360, 1400),
    ("08-access-on", "s=access-on", "access", 1360, 1100),
    ("09-access-nopw", "s=access-nopw", "access", 1360, 1200),
    ("10-access-notrunning", "s=access-notrunning", "access", 1360, 880),
    ("10b-general", "s=settings-local", "general", 1360, 880),
    ("11-starting", "s=starting", "starting", 1360, 880),
    ("12-error-local", "s=error-local", "starting", 1360, 880),
    ("13-error-remote", "s=error-remote", "starting", 1360, 880),
    ("14-welcome-min", "s=welcome&found=0", "", 960, 640),
    ("14b-welcome-pc-min", "s=welcome&fill=1&found=0", "local", 960, 640),
    ("16-settings-min", "s=settings-local", "settings", 960, 640),
]


class Handler(http.server.SimpleHTTPRequestHandler):
    page = SHELL / "index.html"   # --shell picks another copy of the page (a proposal)

    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path in ("/", "/index.html"):
            html = Handler.page.read_text(encoding="utf-8")
            html = html.replace("<head>", '<head>\n<script src="/__mock.js"></script>', 1)
            return self._send(html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/__mock.js":
            return self._send((HERE / "mock_api.js").read_bytes(), "text/javascript")
        for prefix, base in (("/static/", STATIC), ("/shell/", SHELL)):
            if path.startswith(prefix):
                f = (base / path[len(prefix):]).resolve()
                if base.resolve() in f.parents and f.is_file():
                    return self._send(f.read_bytes(), self.guess_type(str(f)))
        self.send_error(404)

    def _send(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port: int) -> http.server.ThreadingHTTPServer:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def shoot(out: Path, port: int, only: list[str], scale: float) -> None:
    edge = next((e for e in EDGE if Path(e).exists()), None)
    if not edge:
        sys.exit("Microsoft Edge not found")
    out.mkdir(parents=True, exist_ok=True)
    profile = out / ".edge-profile"
    for name, query, screen, w, h in SHOTS:
        if only and not any(o in name for o in only):
            continue
        url = f"http://127.0.0.1:{port}/?{query}" + (f"#{screen}" if screen else "")
        png = out / f"{name}.png"
        subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                        f"--user-data-dir={profile}", f"--force-device-scale-factor={scale}",
                        f"--window-size={w},{h}", "--virtual-time-budget=5000", f"--screenshot={png}", url],
                       check=False, capture_output=True, timeout=90)
        print(("ok   " if png.exists() else "FAIL ") + str(png))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--shoot", type=Path, help="write a PNG per screen into this folder")
    ap.add_argument("--only", nargs="*", default=[], help="only shots whose name contains one of these")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--shell", type=Path, help="render this index.html instead of desktop/shell/index.html")
    a = ap.parse_args()
    if a.shell:
        Handler.page = a.shell.resolve()
    srv = serve(a.port)
    if a.shoot:
        shoot(a.shoot, a.port, a.only, a.scale)
        srv.shutdown()
        return
    print(f"Serving on http://127.0.0.1:{a.port}/?s=welcome  (Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
