"""The console in the real app window, at the window's smallest size.

    desktop\\.venv\\Scripts\\python desktop\\dev\\console_window_check.py [path\\to\\Marquee.exe] [--size 960x640]

A Marquee server runs from app/ on this PC (throwaway CONFIG_DIR) with
tools/dev/fake_jellyfin.py, set up through the app's own API calls. The built app
(dist\\Marquee\\Marquee.exe by default, with a throwaway LOCALAPPDATA) then opens
it, its window is set to the size asked for (the minimum by default), and the
page is read through WebView2's DevTools port, so nothing on screen is captured:
- every console page: no scrollbar shows, nothing is wider than the window, no box
  scrolls sideways, the ground is #0B0C0F;
- an item page: Back in the top bar goes back;
- Ctrl+K focuses the top bar search, Ctrl+, opens the app's settings;
- the window can't be made smaller than 960 x 640 and its title bar is the ground;
- Marquee is desktop-app-only: the window's user agent says MarqueeDesktop/<version>
  and gets the console, while a browser gets the get-the-app page (and /api still
  answers), both for the server and for Marquee started on this PC from the app's
  own first screen.
Pictures of each page (from the page itself) go to a temp folder.
The app's window opens on screen while this runs.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

os.environ["MARQUEE_RELAY_URL"] = "off"   # never the live Discord relay from a check (the app, its own Marquee and the test servers inherit this)
os.environ["MARQUEE_UPDATE_REPO"] = "off"   # and never GitHub's update check

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
ROOT = DESKTOP.parent
PY = sys.executable
args = [a for a in sys.argv[1:] if not a.startswith("--size")]
size_arg = next((a.split("=", 1)[1] if "=" in a else "" for a in sys.argv[1:] if a.startswith("--size")), "") or "960x640"
EXE = Path(args[0]) if args else ROOT / "dist" / "Marquee" / "Marquee.exe"
WANT_W, WANT_H = (int(n) for n in size_arg.lower().split("x"))
PAGES = ["dashboard", "activity", "libraries", "users", "statistics", "seerr", "server", "discord", "broadcast",
         "settings", "documentation", "about"]
results: list[bool] = []
user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi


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


def window_of(pid: int) -> int:
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # GW_OWNER
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if "Marquee" in buf.value:
                found.append(hwnd)
        return True

    user32.EnumWindows(proc(each), 0)
    return found[0] if found else 0


def rect(hwnd: int, client: bool = False) -> tuple[int, int]:
    r = wintypes.RECT()
    (user32.GetClientRect if client else user32.GetWindowRect)(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def resize(hwnd: int, w: int, h: int) -> None:
    user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    # SWP_ASYNCWINDOWPOS: never wait on the app's window thread (a stuck window hung this check).
    user32.SetWindowPos(hwnd, 0, 40, 40, w, h, 0x0004 | 0x0010 | 0x4000)   # SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS


class FakeWindow:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


class CDP:
    """Just enough of the DevTools protocol: send a command, wait for its answer."""

    def __init__(self, ws_url: str) -> None:
        from websockets.sync.client import connect
        self.ws, self.n = connect(ws_url, max_size=None, open_timeout=15).__enter__(), 0

    def send(self, method: str, **params):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=60))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr: str):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:400])
        return r.get("result", {}).get("value")

    def key(self, key: str, code: str, vk: int, ctrl: bool = True) -> None:
        mods = 2 if ctrl else 0
        self.send("Input.dispatchKeyEvent", type="rawKeyDown", key=key, code=code, windowsVirtualKeyCode=vk, modifiers=mods)
        self.send("Input.dispatchKeyEvent", type="keyUp", key=key, code=code, windowsVirtualKeyCode=vk, modifiers=mods)

    def shot(self, path: Path) -> None:
        import base64
        path.write_bytes(base64.b64decode(self.send("Page.captureScreenshot", format="png")["data"]))


MEASURE = r"""(() => {
  const W = innerWidth, H = innerHeight, de = document.documentElement;
  const name = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
    (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
  const clipped = (el) => { for (let p = el.parentElement; p && p !== de; p = p.parentElement) {
      const s = getComputedStyle(p); if (s.overflowX !== 'visible' && p.getBoundingClientRect().right <= W + 1) return true; }
    return false; };
  const out = { w: W, h: H, dpr: devicePixelRatio, path: location.pathname, sidewaysPage: de.scrollWidth - de.clientWidth,
    pageBar: W - de.clientWidth, ground: getComputedStyle(document.body).backgroundColor,
    htmlGround: getComputedStyle(de).backgroundColor, bars: [], sideways: [], wide: [], tall: [],
    view: (document.querySelector('.view.active') || {}).id || '' };
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || !el.getClientRects().length) continue;
    const bx = (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
    const by = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
    const vbar = el.offsetWidth - el.clientWidth - bx, hbar = el.offsetHeight - el.clientHeight - by;
    if (/(auto|scroll)/.test(cs.overflowX + cs.overflowY) && (vbar >= 1 || hbar >= 1) && el.clientWidth)
      out.bars.push(name(el) + ' ' + vbar + 'px/' + hbar + 'px');
    if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1)
      out.sideways.push(name(el) + ' ' + el.scrollWidth + '>' + el.clientWidth);
    if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1 && !el.matches('.content'))
      out.tall.push(name(el) + ' ' + el.scrollHeight + '>' + el.clientHeight + (el.scrollTop ? ' scrolled ' + el.scrollTop : ''));
    const r = el.getBoundingClientRect();
    if (r.width && r.right > W + 1 && cs.position !== 'fixed' && !clipped(el)) out.wide.push(name(el) + ' right ' + Math.round(r.right));
  }
  out.bars = out.bars.slice(0, 6); out.sideways = out.sideways.slice(0, 6); out.wide = out.wide.slice(0, 6);
  return out;
})()"""


BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")
GATED = ["/", "/live", "/settings", "/login", "/setup", "/item/movie-1"]


def gate_checks(base: str, where: str) -> None:
    """Marquee is desktop-app-only: a browser gets the get-the-app page; the API is unchanged."""
    import httpx
    got, hops = {}, {}
    for path in GATED:
        try:
            r = httpx.get(base + path, headers={"User-Agent": BROWSER_UA}, timeout=10, follow_redirects=True)
            got[path] = (r.status_code, r.headers.get("x-marquee-page", ""))
            if r.history:
                hops[path] = " -> ".join([path] + [h.headers.get("location", "?") for h in r.history])
        except httpx.HTTPError as exc:
            got[path] = (0, str(exc)[:60])
    bad = {k: v for k, v in got.items() if v != (200, "get-app")}
    check(not bad, f"{where}: a browser ends on the get-the-app page from {', '.join(GATED)}" + (f"  not: {bad}" if bad else ""))
    if hops:
        print(f"      (redirected first: {'; '.join(hops.values())})")
    r = httpx.get(base + "/api/healthz", headers={"User-Agent": BROWSER_UA}, timeout=10)
    check(r.status_code == 200 and "bot_ready" in r.json(), f"{where}: the API still answers everyone (/api/healthz)")


class OldFront:
    """A Marquee from before the redesign, as the app sees it: the same API (passed on to
    the real test server, streams included) but its own old pages. The app's window must
    show its own console and never ask this server for a page."""

    PAGE = b"<!doctype html><title>Marquee</title><body>OLD CONSOLE: Nothing playing right now</body>"
    OWN = {"configured": True, "token_editable": True, "token_where": "", "token_source": "settings",
           "bot": {"state": "online", "name": "Marquee Bot", "avatar": "", "error": ""},
           "added": True, "server": {"id": "100000000000000001", "name": "Home Media", "icon": ""},
           "channel": {"id": "300000000000000001", "name": "marquee", "can_post": True, "reason": "", "fix": ""},
           "items": [{"key": "now_playing", "on": True, "last_posted": None, "last_error": ""},
                     {"key": "server_health", "on": True, "last_posted": None, "last_error": ""},
                     {"key": "storage", "on": False, "last_posted": None, "last_error": ""}],
           "setup_done": True}
    # One panel posted by the person's own bot, which isn't online: deleting it is refused (409)
    # with the server's sentence (app/web/api.py PANEL_BOT_OFFLINE), so the console shows its card.
    PANELS = [{"id": 7, "name": "Now playing", "type": "now_playing", "interval": 30, "channel_id": "300000000000000001",
               "template_id": None, "enabled": True}]
    CHANNELS = [{"id": "300000000000000001", "name": "marquee"}]
    BOT_OFFLINE = ("Your own Discord bot isn't online, so Marquee can't take this panel's message down in "
                   "Discord. Start the bot first, or remove it anyway and delete the message in Discord yourself.")

    def __init__(self, upstream: str, api: int | None = 1, version: str = "1.0.1") -> None:
        """``api``/``version``: what its /api/identity says (an older server: api 1, 1.0.1),
        so a newer app is checked against it; None passes the real server's answer through."""
        import http.server
        import threading as th

        import httpx

        self.pages: list[str] = []
        self.identity: dict = {}
        self.bearer = 0
        self.discord_writes: list[str] = []
        self.panel_deletes: list[str] = []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *_):
                pass

            def _forward(self):
                if not self.path.startswith("/api/"):
                    me.pages.append(self.path)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(me.PAGE)))
                    self.end_headers()
                    self.wfile.write(me.PAGE)
                    return
                if (self.headers.get("Authorization") or "").startswith("Bearer "):
                    me.bearer += 1
                path_only = self.path.split("?")[0]
                if path_only == "/api/identity" and api is not None:   # an older server, as far as anyone asks
                    try:
                        ident = httpx.get(upstream + self.path, timeout=10).json()
                    except (httpx.HTTPError, ValueError):
                        ident = {}
                    ident.update(api=api, version=version)
                    me.identity = ident
                    data = json.dumps(ident).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                canned_panels = {"/api/panels": me.PANELS, "/api/channels": me.CHANNELS, "/api/templates": []}
                if self.command == "GET" and path_only in canned_panels or path_only.startswith("/api/panels/"):
                    if path_only.startswith("/api/panels/"):
                        me.panel_deletes.append(f"{self.command} {self.path}")
                        forced = "force=true" in self.path
                        body, code = ({"ok": True} if forced else {"detail": me.BOT_OFFLINE}), (200 if forced else 409)
                    else:
                        body, code = canned_panels[path_only], 200
                    data = json.dumps(body).encode()
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path_only.startswith("/api/discord/own"):
                    canned = self.command == "GET" and path_only == "/api/discord/own"
                    if not canned:
                        me.discord_writes.append(f"{self.command} {self.path}")
                    data = json.dumps(me.OWN if canned else {"ok": False, "code": "check", "error": "Not in this check."}).encode()
                    self.send_response(200 if canned else 409)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else None
                headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection", "accept-encoding")}
                try:
                    with httpx.Client(timeout=httpx.Timeout(10.0, read=None)) as c, \
                            c.stream(self.command, upstream + self.path, headers=headers, content=body) as r:
                        self.send_response(r.status_code)
                        for k, v in r.headers.multi_items():
                            if k.lower() not in ("transfer-encoding", "connection", "content-encoding", "content-length"):
                                self.send_header(k, v)
                        self.end_headers()
                        for chunk in r.iter_bytes():
                            self.wfile.write(chunk)
                            self.wfile.flush()
                except (httpx.HTTPError, OSError):
                    pass

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _forward

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        th.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.srv.shutdown()


def start_app(data: Path, dbg: int):
    env = dict(os.environ, LOCALAPPDATA=str(data), WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=f"--remote-debugging-port={dbg}")
    return subprocess.Popen([str(EXE)], env=env)


def wait_page(dbg: int, want, timeout: float = 60):
    import httpx
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            page = next((t for t in httpx.get(f"http://127.0.0.1:{dbg}/json/list", timeout=2).json()
                         if t.get("type") == "page" and want(t.get("url", ""))), None)
            if page:
                return page
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(0.5)
    return None


def wait_js(cdp, expr: str, timeout: float = 30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            v = cdp.js(expr)
            if v:
                return v
        except Exception:  # noqa: BLE001 - the page is still loading or moving on
            pass
        time.sleep(0.5)
    return None


def window_agent(cdp, where: str) -> bool:
    sys.path[:0] = [str(DESKTOP), str(ROOT)]
    from app import __version__
    ua = cdp.js("navigator.userAgent") or ""
    check(f"MarqueeDesktop/{__version__}" in ua and "Chrome/" in ua and ua.count("MarqueeDesktop/") == 1,
          f"{where}: the window says MarqueeDesktop/{__version__}, added to WebView2's own agent")
    return check(cdp.js("!!document.querySelector('.side-item')"), f"{where}: the window gets the console, not the get-the-app page")


def quit_and_wait(app) -> None:
    quit_app()
    try:
        app.wait(30)
    except subprocess.TimeoutExpired:
        app.kill()


def log_check(data: Path, where: str) -> None:
    log = data / "Marquee" / "logs" / "marquee.log"
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    bad = [ln for ln in text.splitlines() if "Traceback" in ln or "Exception" in ln][:3]
    check(text and not bad, f"{where}: the app's log has no errors" + (f": {bad}" if bad else ""))


def screen_checks(cdp, where: str, screens: list[tuple[str, str]], pics: Path) -> None:
    """The app's own screens (not the console) at the window's size: no scrollbar, nothing sideways."""
    for name, hash_ in screens:
        cdp.js(f"location.hash = {json.dumps(hash_)}")
        time.sleep(1.5)
        m = cdp.js(MEASURE)
        cdp.shot(pics / f"app-{name}.png")
        ok = not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]
        check(ok, f"{where}: the app's {name} screen {m['w']}x{m['h']}: no scrollbars, nothing sideways"
                  + ("" if ok else f"  bars={m['bars']} page={m['pageBar']} sideways={m['sidewaysPage']} {m['sideways']} wide={m['wide']}"))


def measure_ok(m) -> bool:
    return not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]


def discord_checks(cdp, pics: Path, old) -> None:
    """The Discord page with an own bot set up (canned in the stand-in: no Discord): the everyday
    view, Advanced (the message designer), and the Clear and Remove confirms, each opened and
    cancelled. Nothing is ever sent."""
    cdp.js("mxGo('discord')")
    time.sleep(2.5)
    day = cdp.js("!!document.querySelector('.ez-day') && /posts in/.test(document.querySelector('.ez-day').innerText)")
    m = cdp.js(MEASURE)
    cdp.shot(pics / "discord-everyday.png")
    check(day and measure_ok(m), f"Discord page, your own bot set up ({m['w']}x{m['h']}): no scrollbars, nothing sideways")
    cdp.js("(document.querySelector('[data-dz=\"advanced\"]') || {click() {}}).click()")
    time.sleep(2)
    adv = cdp.js("!!document.querySelector('#view-builder.active, .view.active#view-builder')")
    m = cdp.js(MEASURE)
    cdp.shot(pics / "discord-advanced.png")
    check(adv and measure_ok(m), f"Discord: Advanced opens the message designer ({m['w']}x{m['h']}, no scrollbars)")
    cdp.js("mxGo('discord')")
    time.sleep(2)
    steps = [
        ("clearask", "discord-clear-confirm", "/Clear messages/.test((document.querySelector('.ez-ask') || {}).innerText || '')",
         "Clear your bot's messages asks first (Clear messages / Cancel)"),
        ("askcancel", "", "!document.querySelector('.ez-ask')", "Cancel closes it, nothing done"),
        ("removeask", "discord-remove-confirm", "/Remove the bot/.test((document.querySelector('.ez-ask') || {}).innerText || '')",
         "Remove asks first (Remove the bot / Cancel)"),
        ("askcancel", "", "!document.querySelector('.ez-ask')", "Cancel closes it, nothing done"),
    ]
    for what, shot, test, label in steps:
        cdp.js(f"(document.querySelector('[data-dz=\"{what}\"]') || {{click() {{}}}}).click()")
        time.sleep(0.8)
        ok = cdp.js(test)
        m = cdp.js(MEASURE)
        if shot:
            cdp.shot(pics / f"{shot}.png")
        check(ok and measure_ok(m), f"Discord: {label} ({m['w']}x{m['h']}, no scrollbars)")
    check(old.discord_writes == [], f"Discord: nothing was sent to the bot ({old.discord_writes})")


def arr_checks(cdp, pics: Path, where: str, shown: bool) -> None:
    """Notifications (Sonarr & Radarr) sits under the Discord page, with no menu item of its own.
    A 1.0.2 server (identity api 2) gets its sections; an older one (api 1) gets the console's own
    one-line gate (AR_NEEDS, read from the page, so the wording isn't copied here)."""
    nav = cdp.js("(() => { const n = document.querySelector('.side-item[data-view=\"arr\"], #nav-arr-needs');"
                 " return !!n && !!n.offsetParent; })()")
    check(not nav, f"{where}: no Sonarr & Radarr item in the menu")
    cdp.js("mxGo('discord')")
    wait_js(cdp, "(() => { const b = document.getElementById('arr-content');"
                 " return !!b && !!b.offsetParent && !!b.querySelector('.ar-head'); })()", 20)
    time.sleep(1.5)
    st = cdp.js("(() => { const b = document.getElementById('arr-content') || document.body;"
                " b.scrollIntoView({block: 'start'});"
                " return {text: b.innerText || '', secs: b.querySelectorAll('.ar-sec').length,"
                " inDiscord: !!b.closest('#view-discord'), needs: typeof AR_NEEDS === 'string' ? AR_NEEDS : '',"
                " api: typeof AR_API === 'undefined' ? null : AR_API}; })()") or {}
    time.sleep(0.8)
    m = cdp.js(MEASURE)
    cdp.shot(pics / f"notifications-{where.replace(' ', '-')}.png")
    gated = bool(st.get("needs")) and st["needs"] in st.get("text", "")
    ok = measure_ok(m) and st.get("inDiscord") and "Notifications" in st.get("text", "")
    if shown:
        check(ok and not gated and st.get("secs", 0) > 0,
              f"{where}: Discord shows Notifications (Sonarr & Radarr), {st.get('secs')} sections "
              f"(api {st.get('api')}; {m['w']}x{m['h']}, no scrollbars)")
    else:
        check(ok and gated and not st.get("secs"),
              f"{where}: Discord's Notifications says \"{st.get('needs')}\" "
              f"(api {st.get('api')}; {m['w']}x{m['h']}, no scrollbars)")
    cdp.js("mxGo('dashboard')")
    time.sleep(1.5)


def panels_checks(cdp, pics: Path, old) -> None:
    """The own bot's Panels page: deleting a panel while that bot is offline is refused, and the
    console says why with Remove anyway / Keep the panel. "Keep the panel" is pressed; nothing is removed."""
    cdp.js("showView('panels'); loadPanels()")
    time.sleep(2)
    has = cdp.js("!!document.querySelector('#panels-list .card [data-act=\"del\"]')")
    # The delete button asks first with the browser's own confirm: answered yes here, in the page.
    cdp.js("window.__confirm = window.confirm; window.confirm = () => true;"
           " document.querySelector('#panels-list .card [data-act=\"del\"]').click()")
    time.sleep(1.5)
    card = cdp.js("(() => { const b = document.querySelector('#panels-list .pn-refuse'); return b ? b.innerText : ''; })()") or ""
    m = cdp.js(MEASURE)
    cdp.shot(pics / "panels-refusal.png")
    check(has and "isn't online" in card and "Remove anyway" in card and "Keep the panel" in card and measure_ok(m),
          f"Panels: deleting while the own bot is offline shows the refusal card ({m['w']}x{m['h']}, no scrollbars)")
    cdp.js("(document.querySelector('#panels-list .pn-refuse [data-act=\"keep\"]') || {click() {}}).click();"
           " window.confirm = window.__confirm || window.confirm")
    time.sleep(0.6)
    gone = cdp.js("!document.querySelector('#panels-list .pn-refuse')")
    check(gone and old.panel_deletes == ["DELETE /api/panels/7"],
          f"Panels: Keep the panel closes the card; nothing was removed ({old.panel_deletes})")


def all_pages_at(cdp, hwnd, scale: float, w: int, h: int) -> None:
    """Every console page at one more window size."""
    resize(hwnd, round(w * scale), round(h * scale))
    time.sleep(2.5)
    bad = []
    size = ""
    for v in PAGES:
        cdp.js(f"mxGo({json.dumps(v)})")
        time.sleep(1.8)
        m = cdp.js(MEASURE)
        size = f"{m['w']}x{m['h']}"
        if not measure_ok(m):
            bad.append(f"{v}: bars={m['bars']} sideways={m['sideways']} wide={m['wide']}")
    check(not bad, f"every console page at {w}x{h} ({size} inside): no scrollbars, nothing sideways" + (f"  {bad}" if bad else ""))


TRIES = 10  # Ctrl+, now and then hung the window (fixed 2026-11-29): tried several times


def server_window_checks(app, cdp, dbg: int, mq: str, pics: Path, old=None, log_path: Path | None = None) -> None:
    """The console at the window's smallest size: every page, an item page and Back, the keys."""
    import httpx
    hwnd = window_of(app.pid)
    dpi = user32.GetDpiForWindow(hwnd) if hwnd else 96
    scale = dpi / 96
    resize(hwnd, 600, 400)
    time.sleep(1)
    smallest = rect(hwnd)
    check(smallest[0] >= round(960 * scale) - 2 and smallest[1] >= round(640 * scale) - 2,
          f"the window stops at {smallest[0]} x {smallest[1]} px ({dpi} dpi; the minimum is 960 x 640 at 100%)")
    resize(hwnd, round(WANT_W * scale), round(WANT_H * scale))
    time.sleep(2)
    size = tuple(cdp.js("[innerWidth, innerHeight]"))
    cap = ctypes.c_uint(0)
    hr = dwm.DwmGetWindowAttribute(hwnd, 35, ctypes.byref(cap), 4)
    if hr == 0:
        check(cap.value == 0x000F0C0B, f"the title bar is #{cap.value & 0xFF:02X}{(cap.value >> 8) & 0xFF:02X}{(cap.value >> 16) & 0xFF:02X}")
    else:
        print(f"(Windows doesn't report the title bar colour back here, HRESULT {hr & 0xFFFFFFFF:#x}; the app sets #0B0C0F)")

    for v in PAGES:
        cdp.js(f"mxGo({json.dumps(v)})")
        time.sleep(2.5)
        m = cdp.js(MEASURE)
        cdp.shot(pics / f"{v}.png")
        ok = not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]
        check(ok, f"{v:13} {m['path']:12} {m['w']}x{m['h']}: no scrollbars, nothing sideways"
                  + ("" if ok else f"  bars={m['bars']} page={m['pageBar']} sideways={m['sidewaysPage']} {m['sideways']} wide={m['wide']}"))
        if m["tall"]:
            print(f"      (taller than its box, scrolls without a bar: {m['tall']})")
        if (m["w"], m["h"]) != size:
            print(f"      (the page was {m['w']}x{m['h']} here; window {rect(hwnd)}, maximized {bool(user32.IsZoomed(hwnd))})")
        if v == "dashboard":
            check(m["ground"] == "rgb(11, 12, 15)", f"the console's ground is {m['ground']} (#0B0C0F is rgb(11, 12, 15))")

    cdp.js("mxGo('dashboard')")
    time.sleep(2.5)
    before = cdp.js("location.pathname")
    opened = cdp.js("(() => { const p = document.querySelector('[data-open-kind=\"item\"]'); if (p) { p.click(); return 'click'; }"
                    " openDetail('item', 'rec-1', ''); return 'call'; })()")
    time.sleep(3)
    m = cdp.js(MEASURE)
    cdp.shot(pics / "item.png")
    back_shown = cdp.js("(() => { const b = document.getElementById('tb-back'); return !!b && !b.classList.contains('hidden') && !!b.offsetParent; })()")
    ok = not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]
    check(m["path"].startswith("/item/") and back_shown, f"an item page opens ({m['path']}, by {opened}) with Back in the top bar")
    check(ok, f"item page {m['w']}x{m['h']}: no scrollbars, nothing sideways"
              + ("" if ok else f"  bars={m['bars']} sideways={m['sideways']} wide={m['wide']}"))
    cdp.js("document.getElementById('tb-back').click()")
    time.sleep(2)
    after = cdp.js("location.pathname")
    check(after == before, f"Back in the top bar goes back ({after})")

    cdp.js("mxGo('dashboard')")
    time.sleep(3)
    cdp.shot(pics / "home-960x640.png")
    resize(hwnd, round(1280 * scale), round(800 * scale))
    time.sleep(3)
    m = cdp.js(MEASURE)
    cdp.shot(pics / "home-1280x800.png")
    ok = not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]
    check(ok, f"home at 1280x800 ({m['w']}x{m['h']}): no scrollbars, nothing sideways")
    all_pages_at(cdp, hwnd, scale, 1280, 800)
    all_pages_at(cdp, hwnd, scale, 1920, 1040)
    resize(hwnd, round(WANT_W * scale), round(WANT_H * scale))
    time.sleep(2)
    if old is not None:
        discord_checks(cdp, pics, old)
        panels_checks(cdp, pics, old)
        arr_checks(cdp, pics, "server", shown=old.identity.get("api", 1) >= 2)
        cdp.js("mxGo('dashboard')")
        time.sleep(2)

    cdp.key("k", "KeyK", 75)
    time.sleep(0.5)
    check(cdp.js("document.activeElement && document.activeElement.id") == "tb-q", "Ctrl+K puts the cursor in the top bar search")
    cdp.js("document.activeElement && document.activeElement.blur()")
    console_origin = cdp.js("location.origin")

    def page_url() -> str:
        try:
            return next((t.get("url", "") for t in httpx.get(f"http://127.0.0.1:{dbg}/json/list", timeout=5).json()
                         if t.get("type") == "page"), "")
        except (httpx.HTTPError, ValueError):
            return ""

    hits, misses = 0, []
    for i in range(1, TRIES + 1):
        before = cdp.js("({keys: !!window.__marqueeKeys, bridge: !!(window.pywebview && window.pywebview.api && window.pywebview.api.show_setup),"
                        " href: location.href, focus: (document.activeElement || {}).id || (document.activeElement || {}).tagName || ''})")
        cdp.key(",", "Comma", 188)
        end, url = time.monotonic() + 5, ""
        while time.monotonic() < end:
            url = page_url()
            if "#settings" in url and not url.startswith(console_origin):
                break
            time.sleep(0.25)
        if "#settings" in url and not url.startswith(console_origin):
            hits += 1
        else:
            misses.append(f"try {i}: stayed on {url}; before the key {before}; the window answers {not user32.IsHungAppWindow(hwnd)}")
        if i < TRIES:   # back to the console for the next try
            cdp.js("history.back()")
            wait_js(cdp, "location.origin === " + json.dumps(console_origin) + " && !!document.querySelector('.side-item')", 20)
            time.sleep(1.5)
            cdp.js("document.body.focus(); document.activeElement && document.activeElement.blur()")
    lines = [ln.split(": ", 1)[-1] for ln in (log_path.read_text(encoding="utf-8", errors="replace").splitlines() if log_path and log_path.exists() else [])
             if "Opening the app's settings" in ln or "Not loading" in ln]
    ok = check(hits == TRIES, f"Ctrl+, opens the app's own settings, {hits} of {TRIES} tries")
    print(f"      (the app logged: {len([x for x in lines if 'Opening' in x])}x Opening the app's settings, "
          f"{len([x for x in lines if 'Not loading' in x])}x Not loading)")
    for m in misses:
        print(f"      ({m})")
    if not ok:
        for ln in lines[-8:]:
            print(f"      log: {ln}")
        if "#settings" not in page_url():
            return
    resize(hwnd, round(WANT_W * scale), round(WANT_H * scale))
    time.sleep(1.5)
    screen_checks(cdp, "server", [("settings-" + s, s) for s in ("connection", "discord", "access", "general", "updates")], pics)


def main() -> int:
    import httpx
    if not EXE.exists():
        sys.exit(f"{EXE} is missing: run desktop\\build.ps1 first")
    if running():
        sys.exit("Quit the Marquee that's running first.")
    tmp = Path(tempfile.mkdtemp(prefix="marquee-console-check-"))
    pics = tmp / "pictures"
    pics.mkdir()
    jf_port, mq_port, dbg = free_port(), free_port(), free_port()
    jf_url, mq = f"http://127.0.0.1:{jf_port}", f"http://127.0.0.1:{mq_port}"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JELLYFIN_", "DISCORD_", "GUILD_", "MARQUEE_"))}
    env.update(CONFIG_DIR=str(tmp / "config"), WEB_HOST="127.0.0.1", WEB_PORT=str(mq_port), PYTHONIOENCODING="utf-8",
               MARQUEE_RELAY_URL="off")
    procs = [subprocess.Popen([PY, str(ROOT / "tools" / "dev" / "fake_jellyfin.py"), str(jf_port)], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
             subprocess.Popen([PY, "-m", "app.main"], cwd=ROOT, env=env,
                              stdout=open(tmp / "server.log", "w"), stderr=subprocess.STDOUT)]
    app = None
    try:
        if not (wait_http(jf_url + "/System/Info/Public", 30) and wait_http(mq + "/api/healthz", 90)):
            check(False, "the stand-in Jellyfin and Marquee server start")
            return finish(tmp)
        # Set the server up the way the app does, with the app's data in the throwaway folder.
        os.environ["LOCALAPPDATA"] = str(tmp / "app")
        sys.path[:0] = [str(DESKTOP), str(ROOT)]
        import marquee_desktop as md
        md.DATA = tmp / "app" / "Marquee"
        md.PREFS_FILE = md.DATA / "desktop.json"
        d = md.Desktop()
        d.shell.port = free_port()
        d.window = FakeWindow(d.shell.url)   # the calls below count as the app's own screens
        d.navigate = lambda u: None
        d.open_remote = lambda u, *a, **k: None
        api = md.Api(d)
        old = OldFront(mq)   # the app sees the server through this: the same API, the old pages
        srv = old.url
        for step in (lambda: api.server_setup(srv), lambda: api.server_jellyfin(srv, {"url": jf_url, "method": "signin",
                     "username": "admin", "password": "admin"}), lambda: api.server_password(srv, "a long enough phrase 42"),
                     lambda: api.server_discord(srv, skip=True), lambda: api.server_finish(srv)):
            r = step()
            if not r.get("ok", r.get("allowed")):
                check(False, f"server setup: {r}")
                return finish(tmp)
        d.prefs.save()
        d.watch.stop()
        check(md.PREFS_FILE.exists() and d.server_api(srv).token,
              f"a set-up Marquee server at {srv} (the API of {mq}, old pages); the app holds a token for it")

        # ---- a server ---------------------------------------------------------------
        app = start_app(tmp / "app", dbg)
        page = wait_page(dbg, lambda u: u.startswith("http://127.0.0.1:"))
        if not check(page, "server: the app opens its window"):
            return finish(tmp)
        cdp = CDP(page["webSocketDebuggerUrl"])
        wait_js(cdp, "!!document.querySelector('.side-item') && !!document.getElementById('tb-q')", 60)
        console_ok = window_agent(cdp, "server")
        from app import __version__ as app_ver
        check(console_ok and old.identity.get("api") == 1,
              f"server: this app ({app_ver}) works with an older server (its identity says api "
              f"{old.identity.get('api')}, Marquee {old.identity.get('version')})")
        where = cdp.js("location.origin") or ""
        check(console_ok and where not in (srv, mq) and "OLD CONSOLE" not in (cdp.js("document.body.innerText") or ""),
              f"server: the window shows the app's own console ({where}), the new design, not the server's old pages")
        time.sleep(3)
        check(old.pages == [] and old.bearer > 0,
              f"server: the console's calls reach the server with the app's token ({old.bearer} so far), "
              f"and the server's own pages are never asked for ({old.pages[:3]})")
        gate_checks(mq, "server")

        if console_ok:
            server_window_checks(app, cdp, dbg, mq, pics, old, tmp / "app" / "Marquee" / "logs" / "marquee.log")
        quit_and_wait(app)
        app = None
        old.stop()
        log_check(tmp / "app", "server")

        # ---- Marquee on this PC, started from the app's own first screen ------------------
        dbg2, lp = free_port(), free_port()
        app = start_app(tmp / "app-local", dbg2)
        page = wait_page(dbg2, lambda u: u.startswith("http://127.0.0.1:"))
        if not check(page, "this PC: the app opens its first screen"):
            return finish(tmp)
        shell = CDP(page["webSocketDebuggerUrl"])
        wait_js(shell, "!!(window.pywebview && window.pywebview.api && window.pywebview.api.start_local)")
        wait_js(shell, "!!document.querySelector('#s-welcome.on')")
        hwnd = window_of(app.pid)
        scale = (user32.GetDpiForWindow(hwnd) if hwnd else 96) / 96
        resize(hwnd, round(WANT_W * scale), round(WANT_H * scale))
        time.sleep(1.5)
        screen_checks(shell, "first start", [("welcome", ""), ("welcome-this-pc", "local"), ("welcome-server", "remote")], pics)
        signed = shell.js(f"window.pywebview.api.jellyfin_sign_in({json.dumps(jf_url)}, 'admin', 'admin')") or {}
        started = shell.js("window.pywebview.api.start_local(" + json.dumps(
            {"jellyfin_url": jf_url, "api_key": signed.get("key", ""), "port": lp}) + ")") or {}
        check(signed.get("ok") and started.get("ok"), f"this PC: signed in to Jellyfin and started Marquee on port {lp}")
        cdp = shell   # the same window, on its way to the console
        wait_js(cdp, "!!document.querySelector('.side-item') && !!document.getElementById('tb-q')", 120)
        local_ok = window_agent(cdp, "this PC")
        if local_ok:
            arr_checks(cdp, pics, "this PC", shown=True)
        where = cdp.js("location.origin") or ""
        check(local_ok and not where.endswith(f":{lp}"),
              f"this PC: the window shows the app's own console ({where}), not the pages of Marquee on port {lp}")
        gate_checks(f"http://127.0.0.1:{lp}", "this PC")
        hwnd = window_of(app.pid)
        scale = (user32.GetDpiForWindow(hwnd) if hwnd else 96) / 96
        resize(hwnd, round(WANT_W * scale), round(WANT_H * scale))
        time.sleep(2)
        cdp.shot(pics / "this-pc-home.png")
        if local_ok:
            m = cdp.js(MEASURE)
            ok = not m["bars"] and m["pageBar"] <= 0 and m["sidewaysPage"] <= 0 and not m["sideways"] and not m["wide"]
            check(ok, f"this PC: home {m['w']}x{m['h']}: no scrollbars, nothing sideways"
                      + ("" if ok else f"  bars={m['bars']} sideways={m['sideways']} wide={m['wide']}"))
        quit_and_wait(app)
        app = None
        log_check(tmp / "app-local", "this PC")
    finally:
        if app:
            quit_and_wait(app)
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()
    return finish(tmp)


def finish(tmp: Path) -> int:
    print(f"\n{sum(results)}/{len(results)} passed. Pictures: {tmp / 'pictures'}  Server log: {tmp / 'server.log'}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
