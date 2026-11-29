"""The desktop app setting up a fresh Marquee server through its API (docs/setup-api.md),
against the real server code run from source on this PC, with tools/dev/fake_jellyfin.py.

    desktop\\.venv\\Scripts\\python desktop\\dev\\server_setup_test.py

Nothing touches a real server: Marquee runs from app/ on a free port with a
throwaway CONFIG_DIR, and the app's own data goes to a temp LOCALAPPDATA.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["MARQUEE_RELAY_URL"] = "off"   # never the live Discord relay from a check (the app, its own Marquee and the test servers inherit this)
os.environ["MARQUEE_UPDATE_REPO"] = "off"   # and never GitHub's update check

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
ROOT = DESKTOP.parent
PY = sys.executable
results: list[bool] = []


def check(ok, what: str) -> bool:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    return bool(ok)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float = 60) -> bool:
    import httpx

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    return False


class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


def main() -> int:
    import httpx

    tmp = Path(tempfile.mkdtemp(prefix="marquee-server-setup-test-"))
    jf_port, mq_port = free_port(), free_port()
    jf_url, mq = f"http://127.0.0.1:{jf_port}", f"http://127.0.0.1:{mq_port}"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JELLYFIN_", "DISCORD_", "GUILD_", "MARQUEE_"))}
    env.update(CONFIG_DIR=str(tmp / "config"), WEB_HOST="127.0.0.1", WEB_PORT=str(mq_port), PYTHONIOENCODING="utf-8",
               MARQUEE_RELAY_URL="off")
    procs = [subprocess.Popen([PY, str(ROOT / "tools" / "dev" / "fake_jellyfin.py"), str(jf_port)], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
             subprocess.Popen([PY, "-m", "app.main"], cwd=ROOT, env=env,
                              stdout=open(tmp / "server.log", "w"), stderr=subprocess.STDOUT)]
    try:
        check(wait_http(jf_url + "/System/Info/Public", 30), f"fake Jellyfin up at {jf_url}")
        if not check(wait_http(mq + "/api/healthz", 90), f"a fresh Marquee server up at {mq}"):
            return finish(tmp)

        os.environ["LOCALAPPDATA"] = str(tmp / "app")
        sys.path[:0] = [str(DESKTOP), str(ROOT)]
        import marquee_desktop as md
        from servers import ServerAPI, probe

        md.DATA = tmp / "app" / "Marquee"
        md.PREFS_FILE = md.DATA / "desktop.json"
        d = md.Desktop()
        d.shell.port = 5555
        d.window = FakeWindow(d.shell.url)
        went: list[str] = []
        d.navigate = went.append
        api = md.Api(d)

        found = probe(mq)
        check(found and found["setup_needed"] and found["id"], f"found as a Marquee that needs setup (id {found and found['id'][:8]}…)")
        r = api.connect_remote(mq)
        check(r.get("code") == "setup", "Connect on a fresh server sends the app to its own setup screens")
        st = api.server_setup(mq)
        check(st.get("allowed") and st.get("next") == "jellyfin" and not st.get("done"), f"setup is open to this PC, first step {st.get('next')!r}")
        det = api.server_detect(mq)
        check(det.get("ok") and isinstance(det.get("tried"), list), f"detect runs on the server ({len(det.get('tried') or [])} addresses tried)")
        t = api.server_test_jellyfin(mq, jf_url)
        check(t.get("ok"), f"the server reaches Jellyfin at {jf_url}: {t.get('name')}")
        bad = api.server_jellyfin(mq, {"url": jf_url, "method": "signin", "username": "admin", "password": "wrong"})
        check(not bad.get("ok") and bad.get("code") and "setup_token" not in bad, f"a wrong Jellyfin password is refused: {bad.get('error')}")
        ok = api.server_jellyfin(mq, {"url": jf_url, "method": "signin", "username": "admin", "password": "admin"})
        check(ok.get("ok") and "setup_token" not in ok and d.setup_tokens.get(mq), "Jellyfin sign-in saved; the setup claim is kept by the app, not the page")
        other = ServerAPI(mq).password("someone else's phrase here", "Another device")
        check(other.get("status") == 409 and other.get("code") == "claimed", "another device can't take over setup (409 claimed)")
        short = api.server_password(mq, "short")
        check(not short.get("ok") and short.get("code") == "password", f"a short password is refused: {short.get('error')}")
        pw = api.server_password(mq, "a long enough phrase 42")
        check(pw.get("ok") and "token" not in (pw.get("device") or {}) and d.server_api(mq).token.startswith("mqd_"),
              "password set; the app's token is stored encrypted, never shown to the page")
        dc = api.server_discord(mq, skip=True)
        check(dc.get("ok"), "the Discord bot step can be skipped")
        fin = api.server_finish(mq)
        check(fin.get("ok") and d.prefs.get("mode") == "remote" and d.prefs.get("remote_url") == mq, "finish: the app now opens this server")
        entry = went[-1] if went else ""
        check(entry.startswith(d.console.origin + "/__enter?") and d.console.target == mq,
              "the window opens the app's own console for this server, never the server's pages")
        tok = d.console.token
        h = httpx.get(mq + "/api/users", headers={"Authorization": f"Bearer {tok}"}, timeout=10)
        check(tok.startswith("mqd_") and h.status_code == 200, f"the console's calls go with the app's token (HTTP {h.status_code})")
        again = ServerAPI(mq).setup_state()
        check(again.get("done") is True, "setup is closed for good")
        d.watch.follow(mq, remote=True, up=True)
        d._alerts_once()
        check(d.alerts_ok and d.server_entry(mq).get("cursor"), "the server's alert feed answers the app's token")

        # A second PC: the server has a password now.
        d2 = md.Desktop()
        d2.prefs["servers"] = {}
        d2.shell.port = 5556
        d2.window = FakeWindow(d2.shell.url)
        d2.navigate = lambda u: None
        api2 = md.Api(d2)
        r = api2.connect_remote(mq)
        check(r.get("code") == "need_password", "another PC is asked for the server's password, in the app")
        r = api2.connect_remote(mq, "not the password")
        check(not r.get("ok"), f"a wrong password is refused: {r.get('error')}")
        r = api2.connect_remote(mq, "a long enough phrase 42")
        check(r.get("ok") and d2.server_api(mq).token, "the right password gives that PC its own token")
        api2.forget_server()
        check(not d2.server_api(mq).token, "Forget: the token is revoked on the server and removed here")
        old = d.server_api(mq).token
        check(ServerAPI(mq, token=old).handoff().get("ok"), "the first PC's token still works")
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()
    return finish(tmp)


def finish(tmp: Path) -> int:
    print(f"\n{sum(results)}/{len(results)} passed. Server log: {tmp / 'server.log'}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
