"""Marquee Desktop: Marquee in its own window on Windows.

Two ways to run it, picked on first start and changeable any time in Settings:

* **On this PC.** All of Marquee (the console, the Discord bot, the panels)
  runs inside this program, without Docker, and connects to Jellyfin on this
  PC or anywhere on the network. Closing the window keeps it running in the
  tray so the bot stays online. The web page stays at http://localhost:8099,
  and on the network too if that's switched on, for phones and other computers.
* **On a server.** The window opens a Marquee that already runs in Docker on
  another machine. Nothing runs on this PC.

Everything lives in ``%LOCALAPPDATA%\\Marquee``: the database, backups and
uploads (the same files as ``/config`` in Docker), the window's sign-ins,
``desktop.json`` and ``logs``. The bot token is stored encrypted for this
Windows user (DPAPI); nothing else on the PC can read it back.

Run from source with ``python desktop/marquee_desktop.py``; ``build.ps1`` turns
it into ``Marquee.exe``.
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import ipaddress
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path
from urllib.parse import quote, urlparse

APP_NAME = "Marquee"
FROZEN = getattr(sys, "frozen", False)
# In the exe everything is unpacked under _MEIPASS; from source, the repo root.
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
SHELL_DIR = ROOT / "desktop" / "shell"
STATIC_DIR = ROOT / "app" / "web" / "static"
# The bundled console needs a server whose /api/identity says api >= this (agreed with
# the server side: API_VERSION in app/web/setup.py only rises when older consoles break).
CONSOLE_API_MIN = 1
NOTICES_URL = "https://github.com/DesyncStudios/Marquee/blob/main/THIRD-PARTY-NOTICES.md"
DATA = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / APP_NAME
PREFS_FILE = DATA / "desktop.json"
LOG_DIR = DATA / "logs"
DEFAULT_PORT = 8099
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MUTEX_NAME = "Local\\MarqueeDesktop"
SHOW_EVENT = "Local\\MarqueeDesktopShow"
QUIT_EVENT = "Local\\MarqueeDesktopQuit"  # set by Setup / the uninstaller

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

log = logging.getLogger("marquee.desktop")


# --------------------------------------------------------------- logging
def setup_logging() -> Path:
    """Everything (Marquee, uvicorn, the bot) goes to logs\\marquee.log.

    The exe has no console, so stdout and stderr would be None; uvicorn and
    discord.py both write to them, so they are pointed at the log file too.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / "marquee.log"
    try:
        if path.exists() and path.stat().st_size > 5_000_000:
            path.replace(LOG_DIR / "marquee.log.1")
    except OSError:
        pass
    stream = open(path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives as long as the app
    handlers: list[logging.Handler] = [logging.StreamHandler(stream)]
    if FROZEN or sys.stdout is None:
        sys.stdout = sys.stderr = stream
    else:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s  %(levelname)-7s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    threading.excepthook = quiet_moved_on(threading.excepthook)
    return path


def quiet_moved_on(hook):
    """pywebview hands a js_api call's answer back to the page that asked. If that page
    has moved on (Start, Connect, Ctrl+, while a search is still running), the hand-back
    fails in its thread and printed a traceback. That's expected, so it's a debug line;
    every other thread error still goes to ``hook``."""
    def excepthook(args) -> None:
        if args.exc_type.__name__ == "JavascriptException" and "_returnValuesCallbacks" in str(args.exc_value):
            log.debug("A page moved on before its answer arrived (%s)", getattr(args.thread, "name", ""))
            return
        hook(args)

    return excepthook


# ---------------------------------------------------- secrets (DPAPI)
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(data: bytes, encrypt: bool) -> bytes | None:
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    desc = ctypes.c_wchar_p("Marquee") if encrypt else None
    if not fn(ctypes.byref(src), desc, None, None, None, 0x1, ctypes.byref(out)):  # 0x1: never prompt
        return None
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(text: str) -> str:
    if not text:
        return ""
    raw = _crypt(text.encode("utf-8"), True)
    if raw is None:
        raise OSError("Windows could not encrypt the token")
    return base64.b64encode(raw).decode("ascii")


def unprotect(blob: str) -> str:
    if not blob:
        return ""
    try:
        raw = _crypt(base64.b64decode(blob), False)
    except (ValueError, OSError):
        return ""
    return raw.decode("utf-8") if raw else ""


# ----------------------------------------------------------------- prefs
DEFAULTS: dict = {
    "mode": "",              # "local" (on this PC) | "remote" (on a server) | "" (not chosen yet)
    "remote_url": "",
    "recent": [],            # remote addresses used before, newest first
    "port": DEFAULT_PORT,
    "lan": False,            # web page reachable from other devices on the network
    "discord_token": "",     # DPAPI-encrypted
    "guild_id": "",
    "jellyfin_url": "",      # last address typed in setup (the key itself lives in Marquee's database)
    "tray_hint_shown": False,
    "notify": True,           # tray notifications for the bot, Jellyfin, drives and the connection
    "window": {},
    "remote": {},            # {"cloudflare": {enabled, token (DPAPI), hostname}, "tailscale": {enabled}}
}


class Prefs(dict):
    @classmethod
    def load(cls) -> "Prefs":
        p = cls(DEFAULTS)
        try:
            p.update(json.loads(PREFS_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        return p

    def save(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = PREFS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, indent=2), encoding="utf-8")
        tmp.replace(PREFS_FILE)

    @property
    def token(self) -> str:
        return unprotect(self.get("discord_token", ""))

    @token.setter
    def token(self, value: str) -> None:
        self["discord_token"] = protect(value.strip()) if value and value.strip() else ""


# ------------------------------------------------------- start with Windows
def start_with_windows() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_start_with_windows(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            target = f'"{sys.executable}" --background' if FROZEN else \
                f'"{sys.executable}" "{Path(__file__).resolve()}" --background'
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, target)
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


# ------------------------------------------------------------- helpers
def normalize_url(raw: str) -> str:
    """'192.168.1.50:8099/' -> 'http://192.168.1.50:8099'."""
    raw = (raw or "").strip().rstrip("/")
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    u = urlparse(raw)
    if u.scheme not in ("http", "https") or not u.hostname:
        return ""
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}"


def lan_addresses() -> list[str]:
    """This PC's private IPv4 addresses (what a phone on the same Wi-Fi uses)."""
    found = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip).is_private and not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    # The address Windows would route through (works when the hostname lookup doesn't).
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # documentation address: nothing is sent
            ip = s.getsockname()[0]
            if ipaddress.ip_address(ip).is_private and ip not in found:
                found.insert(0, ip)
    except OSError:
        pass
    return found


def port_free(port: int, host: str) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def http_json(url: str, headers: dict | None = None, timeout: float = 6.0) -> tuple[int, dict | None, str]:
    """GET a URL -> (status, json or None, error text). Never raises."""
    import httpx

    try:
        r = httpx.get(url, headers=headers or {}, timeout=timeout, follow_redirects=False)
    except httpx.HTTPError as exc:
        return 0, None, str(exc) or exc.__class__.__name__
    try:
        return r.status_code, r.json(), ""
    except ValueError:
        return r.status_code, None, ""


def follow_json(base: str, path: str, timeout: float = 6.0, hops: int = 6) -> dict:
    """GET ``base + path``, following redirects one hop at a time (at most ``hops``)
    and only while they stay on the typed host, like http -> https or a moved path.
    A site that sends every address to its front page is asked the same path there.
    A redirect to another host is never followed: ``moved_to`` says where it pointed.
    The same rules as the server's own setup (app/jellyfin/setup.py).

    Returns ``{"status", "data", "base", "moved_to", "redirected", "error"}``:
    ``base`` is where it answered, to save instead of what was typed.
    """
    import httpx

    host = (urlparse(base).hostname or "").lower()
    cur, url, redirected = base.rstrip("/"), base.rstrip("/") + path, False
    out = {"status": 0, "data": None, "base": base, "moved_to": "", "redirected": False, "error": ""}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            for _ in range(hops + 1):
                r = client.get(url)
                where = r.headers.get("location")
                if r.status_code not in (301, 302, 303, 307, 308) or not where:
                    break
                nxt = urlparse(str(r.url.join(where)))
                redirected = True
                if (nxt.hostname or "").lower() != host:
                    prefix = nxt.path[: -len(path)] if nxt.path.endswith(path) else ""
                    return {**out, "status": r.status_code, "moved_to": f"{nxt.scheme}://{nxt.netloc}{prefix}".rstrip("/"),
                            "redirected": True}
                if nxt.path.endswith(path):
                    cur = f"{nxt.scheme}://{nxt.netloc}{nxt.path[: -len(path)]}".rstrip("/")
                    url = nxt.geturl()
                else:   # sent to a front page: ask the same thing there
                    cur = f"{nxt.scheme}://{nxt.netloc}{urlparse(base).path}".rstrip("/")
                    url = cur + path
            else:
                return {**out, "redirected": True, "error": "redirects"}
    except httpx.HTTPError as exc:
        return {**out, "error": str(exc) or exc.__class__.__name__}
    try:
        data = r.json()
    except ValueError:
        data = None
    return {**out, "status": r.status_code, "data": data if isinstance(data, dict) else None,
            "base": cur if redirected else base, "redirected": redirected}


def jellyfin_headers(key: str) -> dict:
    return {"Authorization": f'MediaBrowser Client="Marquee", Device="Marquee Desktop", '
                             f'DeviceId="marquee-desktop", Version="1", Token="{key}"'}


# ------------------------------------------------------- Marquee on this PC
class LocalServer:
    """The whole Marquee app, run in this process on its own event loop."""

    def __init__(self, prefs: Prefs) -> None:
        self.prefs = prefs
        self.server = None
        self.thread: threading.Thread | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.port: int | None = None
        self.host = "127.0.0.1"
        self.error = ""
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and self.server and self.server.started)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port or self.prefs.get('port') or DEFAULT_PORT}"

    def owns_discord(self) -> bool:
        """Does the bundled Marquee keep the Discord bot token itself (the console's guided
        page, POST /api/discord/own/token)? Then the app no longer hands it DISCORD_TOKEN."""
        try:
            from app.main import app as asgi

            # FastAPI keeps included routers lazy (app.routes doesn't list their paths); its
            # OpenAPI paths do. Built once and cached by FastAPI.
            return "/api/discord/own/token" in asgi.openapi().get("paths", {})
        except Exception:  # noqa: BLE001
            return False

    def discord_env(self) -> dict:
        """DISCORD_TOKEN / GUILD_ID for the Marquee the app runs: empty once Marquee keeps the
        bot itself (the console's guided page saves it; a token passed here would be locked)."""
        if self.owns_discord():
            return {"DISCORD_TOKEN": "", "GUILD_ID": ""}
        return {"DISCORD_TOKEN": self.prefs.token, "GUILD_ID": str(self.prefs.get("guild_id") or "")}

    def lan_urls(self) -> list[str]:
        port = self.port or self.prefs.get("port") or DEFAULT_PORT
        return [f"http://{ip}:{port}" for ip in lan_addresses()]

    def _pick_port(self, host: str) -> int:
        want = int(self.prefs.get("port") or DEFAULT_PORT)
        for p in range(want, want + 20):
            if port_free(p, host):
                return p
        raise OSError(f"Ports {want} to {want + 19} are all in use")

    def start(self, seeds: dict | None = None) -> None:
        with self._lock:
            if self.thread and self.thread.is_alive():
                return
            import uvicorn

            from app.main import app as asgi

            self.error = ""
            self.host = "0.0.0.0" if self.prefs.get("lan") else "127.0.0.1"
            self.port = self._pick_port(self.host)
            env = {
                "CONFIG_DIR": str(DATA),
                "WEB_HOST": self.host,
                "WEB_PORT": str(self.port),
                "MARQUEE_DESKTOP": "1",
                **self.discord_env(),
            }
            # Seeds only fill a brand-new database; later edits go through apply_jellyfin().
            for k, v in (seeds or {}).items():
                env[k] = v
            for k, v in env.items():
                if v:
                    os.environ[k] = v
                else:
                    os.environ.pop(k, None)
            if not hasattr(asgi.state, "desktop_codes"):
                asgi.state.desktop_codes = {}
            self._reset_loop_state()
            config = uvicorn.Config(asgi, host=self.host, port=self.port, log_config=None, access_log=False,
                                    lifespan="on", timeout_graceful_shutdown=5)
            self.server = uvicorn.Server(config)
            self.thread = threading.Thread(target=self._run, name="marquee-server", daemon=True)
            self.thread.start()
            log.info("Starting Marquee on %s:%s", self.host, self.port)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self.server.serve())
        except BaseException as exc:  # noqa: BLE001 - reported to the window instead
            log.exception("Marquee stopped")
            self.error = str(exc) or exc.__class__.__name__
        finally:
            try:
                loop.close()
            except Exception:
                pass

    @staticmethod
    def _reset_loop_state() -> None:
        """A restart runs on a new event loop: drop module caches tied to the old one."""
        try:
            from app.bot import panels
            from app.stats import storage

            panels._PANEL_LOCKS.clear()
            storage._INFLIGHT.clear()
        except Exception:
            pass

    def wait_ready(self, timeout: float = 90.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.server and self.server.started:
                return True
            if not (self.thread and self.thread.is_alive()):
                if not self.error:
                    self.error = "Marquee stopped while starting. The log says why."
                return False
            time.sleep(0.1)
        self.error = "Marquee took too long to start."
        return False

    def stop(self, timeout: float = 20.0) -> None:
        with self._lock:
            if self.server is not None:
                self.server.should_exit = True
            if self.thread is not None:
                self.thread.join(timeout)
            self.thread = None
            self.server = None

    def restart(self, seeds: dict | None = None) -> bool:
        self.stop()
        self.start(seeds)
        return self.wait_ready()

    # -- talking to the running app -------------------------------------
    def _state(self):
        from app.main import app as asgi

        return getattr(asgi.state, "marquee", None)

    def call(self, coro, timeout: float = 15.0):
        if not (self.loop and self.running):
            raise RuntimeError("Marquee isn't running")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def handoff_url(self, next_path: str = "/") -> str:
        """A one-time sign-in link for this window (only matters when a password is set)."""
        from app.main import app as asgi

        code = secrets.token_urlsafe(24)
        codes = getattr(asgi.state, "desktop_codes", None)
        if codes is None:
            codes = asgi.state.desktop_codes = {}
        codes[code] = time.monotonic() + 60
        return f"{self.url}/api/auth/desktop?code={code}&next={quote(next_path or '/', safe='/')}"

    def app_token(self, refresh: bool = False) -> str:
        """The window's token for this Marquee, made here in-process: "" while it has no
        password (everything is open then). Kept encrypted and reused, so the console's
        API keys list doesn't grow a new entry each start."""
        st = self._state()
        if st is None or not getattr(st, "auth_hash", None) or not self.running:
            return ""
        saved = unprotect(self.prefs.get("local_token", "")) if self.prefs.get("local_token") else ""
        try:
            if saved and not refresh and self.call(st.db.api_key_valid(saved)):
                return saved
            from app.web.device_api import make_device_token

            made = self.call(make_device_token(st, device_name()))
        except Exception:  # noqa: BLE001
            log.warning("Couldn't make the window's token for Marquee on this PC", exc_info=True)
            return ""
        self.prefs["local_token"] = protect(made["token"])
        self.prefs.save()
        return made["token"]

    def jellyfin_settings(self) -> dict:
        st = self._state()
        if st is None:
            return {}
        s = st.settings
        return {"url": s.jellyfin_internal_url, "public_url": s.jellyfin_public_url,
                "has_key": bool(s.jellyfin_api_key)}

    def apply_jellyfin(self, url: str, key: str, public_url: str) -> None:
        st = self._state()
        if st is None:
            return
        update = {"jellyfin_internal_url": url, "jellyfin_public_url": public_url}
        if key:
            update["jellyfin_api_key"] = key

        async def go():
            await st.save_settings(st.settings.model_copy(update=update))

        self.call(go())


# ------------------------------------------------------------ the shell
class ShellServer:
    """Serves the setup screen (and the app's own CSS, fonts and logo) on a
    private loopback port, so the window has something to show even when
    Marquee isn't running on this PC."""

    def __init__(self) -> None:
        self.port = 0
        self.server = None

    def start(self) -> None:
        import uvicorn
        from starlette.applications import Starlette
        from starlette.responses import FileResponse
        from starlette.routing import Mount, Route
        from starlette.staticfiles import StaticFiles

        async def index(_request):
            return FileResponse(SHELL_DIR / "index.html", headers={"Cache-Control": "no-store"})

        app = Starlette(routes=[
            Route("/", index),
            Mount("/static", StaticFiles(directory=str(STATIC_DIR))),
            Mount("/shell", StaticFiles(directory=str(SHELL_DIR))),
        ])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_config=None,
                                                    access_log=False, lifespan="off"))
        threading.Thread(target=lambda: asyncio.run(self.server.serve()), name="marquee-shell", daemon=True).start()
        end = time.monotonic() + 10
        while not self.server.started and time.monotonic() < end:
            time.sleep(0.02)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True


class RemoteAccess:
    """Keeps Cloudflare Tunnel and Tailscale in step with Marquee on this PC
    (see remote_access.py for how each one works)."""

    def __init__(self, prefs: Prefs, local: LocalServer) -> None:
        from remote_access import CloudflareTunnel, Tailscale

        self.prefs = prefs
        self.local = local
        self.cf = CloudflareTunnel(DATA / "bin")
        self.ts = Tailscale()
        self.ts_result: dict = {}
        self._cf_busy = False  # downloading or starting cloudflared right now

    def _cfg(self, name: str) -> dict:
        remote = self.prefs.setdefault("remote", {})
        return remote.setdefault(name, {})

    # -- following Marquee's lifecycle ---------------------------------------
    def apply(self) -> None:
        """Marquee on this PC is up: start what's switched on."""
        cf = self._cfg("cloudflare")
        if cf.get("enabled") and cf.get("token") and self.cf.installed:
            try:
                self.cf.start(unprotect(cf["token"]))
            except OSError as exc:
                self.cf.problem = f"cloudflared didn't start: {exc}"
        if self._cfg("tailscale").get("enabled") and self.local.port:
            self.ts_result = self.ts.share(self.local.port, https=True)

    def stop(self) -> None:
        self.cf.stop()

    def leave(self) -> None:
        """Switching to a server: nothing on this PC should be reachable any more."""
        self.cf.stop()
        if self._cfg("tailscale").get("enabled"):
            self.ts.unshare()

    # -- password --------------------------------------------------------------
    def has_password(self) -> bool:
        st = self.local._state() if self.local.running else None
        return bool(st and st.auth_hash)

    def set_password(self, password: str) -> dict:
        from app.web.auth import password_problem

        st = self.local._state() if self.local.running else None
        if st is None:
            return {"ok": False, "error": "Start Marquee on this PC first."}
        problem = password_problem(password or "")
        if problem:
            return {"ok": False, "error": problem}
        self.local.call(st.set_password(password))
        return {"ok": True}

    # -- Cloudflare --------------------------------------------------------------
    def cloudflare_on(self, token_text: str, hostname: str) -> dict:
        from remote_access import extract_token, normalize_hostname, token_info

        cf = self._cfg("cloudflare")
        token = extract_token(token_text) if (token_text or "").strip() else unprotect(cf.get("token", ""))
        if not token or token_info(token) is None:
            return {"ok": False, "error": "That isn't a tunnel token. In the tunnel's install step, copy the command "
                                          "(or just the long text starting eyJ) and paste it here."}
        host = normalize_hostname(hostname)
        if (hostname or "").strip() and not host:
            return {"ok": False, "error": "Enter the address as a name, like marquee.example.com."}
        if not self.has_password():
            return {"ok": False, "error": "Set a password for Marquee first: the address is public."}
        cf.update({"enabled": True, "token": protect(token), "hostname": host})
        self.prefs.save()

        def go() -> None:
            try:
                if not self.cf.installed and not self.cf.fetch():
                    return
                if self.local.running:
                    self.cf.start(token)
                    time.sleep(1.5)  # give it a moment to connect or to say why not
            except OSError as exc:
                self.cf.problem = f"cloudflared didn't start: {exc}"
            finally:
                self._cf_busy = False

        self._cf_busy = True  # before the thread, so the screen never sees a gap
        threading.Thread(target=go, name="cloudflare-on", daemon=True).start()
        return {"ok": True}

    def cloudflare_off(self, forget: bool = False) -> dict:
        cf = self._cfg("cloudflare")
        self.cf.stop()
        cf["enabled"] = False
        if forget:
            cf.pop("token", None)
            cf.pop("hostname", None)
        self.prefs.save()
        return {"ok": True}

    # -- Tailscale -----------------------------------------------------------------
    def tailscale_on(self) -> dict:
        st = self.ts.status()
        if st.get("state") != "running":
            return {"ok": False, "error": "Tailscale isn't signed in and running on this PC yet."}
        if not self.local.running:
            return {"ok": False, "error": "Start Marquee on this PC first."}
        res = self.ts.share(self.local.port, https=st.get("https", False))
        self.ts_result = res
        if res.get("ok"):
            self._cfg("tailscale")["enabled"] = True
            self.prefs.save()
        return res

    def tailscale_off(self) -> dict:
        self.ts.unshare()
        self._cfg("tailscale")["enabled"] = False
        self.ts_result = {}
        self.prefs.save()
        return {"ok": True}

    # -- what the Remote access screen shows ----------------------------------------
    def status(self) -> dict:
        from remote_access import token_info

        cf_cfg, ts_cfg = self._cfg("cloudflare"), self._cfg("tailscale")
        configured = int(self.prefs.get("port") or DEFAULT_PORT)
        port = self.local.port or configured
        token = unprotect(cf_cfg.get("token", "")) if cf_cfg.get("token") else ""
        info = token_info(token) if token else None
        cf = {"enabled": bool(cf_cfg.get("enabled")), "has_token": bool(info), "hostname": cf_cfg.get("hostname", ""),
              "tunnel": (info or {}).get("tunnel", "")[:8], "download": dict(self.cf.download),
              "problem": self.cf.problem, "installed": self.cf.installed}
        if not cf["enabled"]:
            cf["state"] = "off"
        elif cf["download"]["state"] in ("downloading", "checking") or (self._cf_busy and not self.cf.installed):
            cf["state"] = "downloading"
        elif cf["download"]["state"] == "error":
            cf["state"], cf["problem"] = "problem", cf["download"]["error"]
        elif not self.local.running:
            cf["state"] = "waiting"
        elif self._cf_busy:
            cf["state"] = "connecting"
        elif not self.cf.running:
            cf["state"] = "problem"
            cf["problem"] = cf["problem"] or "cloudflared stopped. " + (self.cf.lines[-1][-200:] if self.cf.lines else "")
        else:
            n = self.cf.connections()
            cf["connections"] = n
            cf["state"] = "connected" if n else ("problem" if cf["problem"] else "connecting")
            if n and cf["hostname"]:
                cf["route"] = self.cf.check_route(cf["hostname"])
        ts = self.ts.status()
        ts["enabled"] = bool(ts_cfg.get("enabled"))
        if ts["enabled"] and ts.get("state") == "running" and self.local.running:
            served = self.ts.served(port)
            ts["url"] = served.get("url", "")
            ts["served_https"] = served.get("https", False)
            if not served and self.ts_result.get("error"):
                ts["error"], ts["link"] = self.ts_result["error"], self.ts_result.get("link", "")
        elif self.ts_result.get("error"):
            ts["error"], ts["link"] = self.ts_result["error"], self.ts_result.get("link", "")
        return {"port": port, "configured_port": configured,
                "port_moved": bool(self.local.port and self.local.port != configured),
                "running": self.local.running, "password": self.has_password(), "cloudflare": cf, "tailscale": ts}


def device_name() -> str:
    """How a server lists this app's token: "Marquee Desktop on DESK-PC"."""
    return f"Marquee Desktop on {os.environ.get('COMPUTERNAME') or socket.gethostname() or 'this PC'}"[:80]


def app_version() -> str:
    from app import __version__

    return __version__


# What a right-click menu keeps in the window: editing, not browser commands
# (Back, Reload, Save as, Print, Inspect make no sense in an app).
EDIT_MENU_ITEMS = {"undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "selectAll",
                   "copyLinkLocation", "copyImage", "spellCheck", "emoji"}


def _keep_edit_items(_sender, args) -> None:
    try:
        from Microsoft.Web.WebView2.Core import CoreWebView2ContextMenuItemKind

        items = args.MenuItems
        for i in range(items.Count - 1, -1, -1):
            it = items[i]
            if it.Kind != CoreWebView2ContextMenuItemKind.Separator and it.Name not in EDIT_MENU_ITEMS:
                items.RemoveAt(i)
        # Tidy the separators left at the ends or doubled up.
        prev_sep = True
        for i in range(items.Count - 1, -1, -1):
            sep = items[i].Kind == CoreWebView2ContextMenuItemKind.Separator
            if sep and (prev_sep or i == 0):
                items.RemoveAt(i)
            prev_sep = sep
        while items.Count and items[0].Kind == CoreWebView2ContextMenuItemKind.Separator:
            items.RemoveAt(0)
        if items.Count == 0:
            args.Handled = True  # nothing to edit here: no menu at all
    except Exception:  # noqa: BLE001 - a menu problem must never break the window
        log.debug("Context menu filter failed", exc_info=True)


def app_agent(default: str) -> str:
    """WebView2's own user agent with "MarqueeDesktop/<version>" added, so a Marquee
    server knows the page is in the app (it shows browsers a get-the-app page
    instead of the console). Added, not replaced: pages still see a normal Chromium."""
    default = (default or "").strip()
    if "MarqueeDesktop/" in default:
        return default
    return f"{default} MarqueeDesktop/{app_version()}".strip()


def patch_webview2() -> None:
    """Two changes to pywebview's WebView2 set-up, made before its first page loads:
    - the user agent says MarqueeDesktop (``app_agent``) for every page the window
      loads: these screens, the sign-in hand-off, the console and its log-in page;
    - pywebview turns WebView2's right-click menu off entirely outside debug mode,
      which also loses Paste in text fields (people paste tokens and keys here).
      Turn it back on, showing only the editing items."""
    try:
        from webview.platforms import edgechromium
    except Exception:  # noqa: BLE001 - not on Windows / no WebView2
        return
    original = getattr(edgechromium.EdgeChrome, "on_webview_ready", None)
    if original is None or getattr(original, "_marquee", False):
        return

    def on_webview_ready(self, sender, args):
        try:
            if args.IsSuccess:   # pywebview loads the first page at the end of its handler
                settings = sender.CoreWebView2.Settings
                settings.UserAgent = app_agent(settings.UserAgent)
        except Exception:  # noqa: BLE001
            log.warning("Couldn't set the window's user agent", exc_info=True)
        original(self, sender, args)
        try:
            if args.IsSuccess:
                core = sender.CoreWebView2
                core.Settings.AreDefaultContextMenusEnabled = True
                core.ContextMenuRequested += _keep_edit_items
        except Exception:  # noqa: BLE001
            log.warning("Couldn't set up the text menu", exc_info=True)

    on_webview_ready._marquee = True
    edgechromium.EdgeChrome.on_webview_ready = on_webview_ready


def _dwm(hwnd: int, attr: int, value: int) -> None:
    v = ctypes.c_int(value)
    try:
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # noqa: BLE001 - older Windows: keep the default title bar
        pass


def style_title_bar(hwnd: int) -> None:
    """A Graphite title bar, whatever the Windows theme, so the window reads as
    one dark surface: dark mode (Windows 10 2004+), then on Windows 11 the
    exact caption, border and text colours (COLORREF is 0x00BBGGRR)."""
    _dwm(hwnd, 20, 1)            # DWMWA_USE_IMMERSIVE_DARK_MODE
    _dwm(hwnd, 35, 0x000F0C0B)   # DWMWA_CAPTION_COLOR  #0B0C0F (ground)
    _dwm(hwnd, 34, 0x002E2623)   # DWMWA_BORDER_COLOR   #23262E (line)
    _dwm(hwnd, 36, 0x00F2EEEC)   # DWMWA_TEXT_COLOR     #ECEEF2 (ink)


def jellyfin_instead(url: str) -> str:
    """A Marquee address that answered as something else: if it's a Jellyfin server,
    what to tell the person, else "". People often type their Jellyfin's public address.
    Asks /System/Info/Public (no sign-in needed) at the address typed, then at its origin;
    Jellyfin answers with ProductName "Jellyfin Server"."""
    u = urlparse(normalize_url(url))
    if not u.hostname:
        return ""
    bases = [f"{u.scheme}://{u.netloc}{u.path}".rstrip("/")]
    origin = f"{u.scheme}://{u.netloc}"
    if origin not in bases:
        bases.append(origin)
    for base in bases:
        got = follow_json(base, "/System/Info/Public", timeout=4)
        d = got.get("data") or {}
        if got.get("status") == 200 and d.get("Id") and str(d.get("ProductName") or "").lower() == "jellyfin server":
            return ("That's your Jellyfin server, not Marquee. Use the address Marquee shows in "
                    "Settings → Remote access (at home: the server's address with :8099).")
    return ""


def server_problem(ident: dict) -> str:
    """'' when this app's console can open a server, else 'setup' or 'old'.
    ``ident`` is /api/identity (or servers.probe's summary of it)."""
    if "setup_needed" in ident:
        if ident.get("setup_needed"):
            return "setup"
    elif "setup_done" in ident and not ident.get("setup_done"):
        return "setup"
    api = ident.get("api")
    if not isinstance(api, int) or api < CONSOLE_API_MIN:
        return "old"
    return ""


def server_old_status(url: str, ident: dict) -> dict:
    """The plain screen for a server whose API is older than this app's console needs."""
    host, ver = urlparse(url).netloc, str((ident or {}).get("version") or "")
    return {"phase": "error", "kind": "server_old", "url": url.rstrip("/"),
            "title": "This Marquee server needs an update",
            "message": f"{host} runs Marquee {ver or 'from before 1.0'}, which is older than this app. "
                       "Update Marquee on the server, then try again."}


def fit_geometry(geo: dict) -> dict:
    """The saved window size and place, made to fit the screens there are now
    (a laptop smaller than 1360x880, or a monitor that has been unplugged)."""
    w, h = int(geo.get("w") or 1360), int(geo.get("h") or 880)
    x, y = geo.get("x"), geo.get("y")
    try:
        import webview

        screens = list(webview.screens)
    except Exception:  # noqa: BLE001
        screens = []
    if screens:
        def area(s):
            wa = getattr(s, "frame", None)
            try:
                return int(wa.X), int(wa.Y), int(wa.Width), int(wa.Height)
            except Exception:  # noqa: BLE001
                return s.x, s.y, s.width, s.height

        home = screens[0]
        if x is not None and y is not None:
            on = [s for s in screens if s.x <= int(x) + 80 < s.x + s.width and s.y <= int(y) + 20 < s.y + s.height]
            if on:
                home = on[0]
            else:
                x = y = None  # its monitor is gone: let Windows centre it
        _, _, aw, ah = area(home)
        if aw > 0 and ah > 0:
            w, h = max(960, min(w, aw - 48)), max(640, min(h, ah - 48))
    return {"w": w, "h": h, "x": x, "y": y, "max": bool(geo.get("max"))}


class Desktop:
    """Owns the window, the tray icon and both servers. The setup page talks to
    it through ``window.pywebview.api`` (the :class:`Api` below)."""

    def __init__(self, background: bool = False, updated: bool = False) -> None:
        from servers import Watch
        from updates import Updater

        self.prefs = Prefs.load()
        self.watch = Watch(self._on_watch)
        self.setup_tokens: dict[str, str] = {}   # server url -> setup claim (until finish; memory only)
        self.alerts_ok = False                    # the server's own alert feed works (server mode)
        self.local = LocalServer(self.prefs)
        self.remote = RemoteAccess(self.prefs, self.local)
        self.shell = ShellServer()
        from console_proxy import ConsoleProxy

        self.console = ConsoleProxy(STATIC_DIR, f"MarqueeDesktop/{app_version()}", self)
        self.updater = Updater(self.prefs, app_version(), DATA / "updates", on_found=self._update_found, quit_app=self.quit)
        self.window = None
        self.tray = None
        self.background = background
        self.updated = updated
        self.quitting = False
        self.maximized = False
        self._nav_seq = 0                         # navigate(): only the newest ask is loaded
        self.status = {"phase": "idle", "message": ""}  # what the setup page shows while starting

    # -- lifecycle --------------------------------------------------------
    def run(self) -> None:
        import webview

        self.shell.start()
        self.console.start()
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        patch_webview2()
        geo = fit_geometry(self.prefs.get("window") or {})
        self.maximized = geo["max"]
        self.window = webview.create_window(
            APP_NAME, self.shell.url + ("#starting" if self.prefs.get("mode") else ""),
            js_api=Api(self), width=geo["w"], height=geo["h"], x=geo["x"], y=geo["y"], maximized=geo["max"],
            min_size=(960, 640), background_color="#0B0C0F",
            hidden=self.background and self.prefs.get("mode") == "local", text_select=True,
        )
        self.window.events.closing += self._on_closing
        self.window.events.shown += self._style_window
        self.window.events.loaded += self._on_loaded
        self.window.events.maximized += lambda *_: setattr(self, "maximized", True)
        self.window.events.restored += lambda *_: setattr(self, "maximized", False)
        threading.Thread(target=self._wait_for_signals, name="marquee-signals", daemon=True).start()
        threading.Thread(target=self.updater.run_schedule, name="marquee-update-check", daemon=True).start()
        self.watch.start()
        threading.Thread(target=self._alerts_loop, name="marquee-alerts", daemon=True).start()
        self._start_tray()
        webview.start(self._after_start, private_mode=False, storage_path=str(DATA / "WebView"))
        self._shutdown()

    def _style_window(self, *_args) -> None:
        try:
            hwnd = int(self.window.native.Handle.ToInt64())
        except Exception:  # noqa: BLE001
            return
        style_title_bar(hwnd)
        if not getattr(self, "_theme_hooked", False):
            self._theme_hooked = True
            try:  # pywebview resets the title bar when the Windows theme changes; put ours back
                from Microsoft.Win32 import SystemEvents

                SystemEvents.UserPreferenceChanged += lambda *_: threading.Timer(0.3, style_title_bar, (hwnd,)).start()
            except Exception:  # noqa: BLE001
                pass

    # Keys every page in the window gets, the console included (pywebview turns
    # the browser's own shortcuts off): Ctrl+, settings, Ctrl+R / F5 reload.
    _KEYS_JS = """(() => { if (window.__marqueeKeys) return; window.__marqueeKeys = true;
      document.addEventListener('keydown', (e) => {
        const api = window.pywebview && window.pywebview.api;
        if (e.ctrlKey && !e.shiftKey && !e.altKey && e.key === ',' && api && api.show_setup) { e.preventDefault(); api.show_setup('settings'); }
        else if ((e.key === 'F5' && !e.ctrlKey) || (e.ctrlKey && !e.shiftKey && (e.key === 'r' || e.key === 'R'))) { e.preventDefault(); location.reload(); }
      }, true); })();"""

    def _on_loaded(self, *_args) -> None:
        try:
            self.window.evaluate_js(self._KEYS_JS)
        except Exception:  # noqa: BLE001
            pass

    def _after_start(self) -> None:
        self._style_window()
        self._announce_update()
        mode = self.prefs.get("mode")
        if mode == "local":
            self.open_local()
        elif mode == "remote" and self.prefs.get("remote_url"):
            self.connect_saved_remote()

    def _announce_update(self) -> None:
        """After Setup updated Marquee and opened it again: say so once."""
        from updates import compare

        current, last = app_version(), str(self.prefs.get("last_version") or "")
        if last != current:
            self.prefs["last_version"] = current
            self.prefs.save()
            if last and compare(current, last) > 0 and self.tray is not None:
                try:
                    self.tray.notify(f"Marquee is updated to {current}.", "Marquee updated")
                except Exception:  # noqa: BLE001
                    pass

    def _update_found(self, version: str) -> None:
        self._refresh_tray()
        if self.tray is not None:
            try:
                self.tray.notify(f"Marquee {version} is available. Open Settings from the tray icon to install it.",
                                 "Update available")
            except Exception:  # noqa: BLE001
                pass

    def connect_saved_remote(self, path: str = "/") -> bool:
        """Check the saved server answers before showing it (a dead server would
        otherwise leave the window on a browser error page)."""
        url = self.prefs["remote_url"]
        host = urlparse(url).netloc
        self.status = {"phase": "starting", "title": f"Connecting to {host}…", "message": ""}
        status, data, _ = http_json(url + "/api/healthz", timeout=6)
        if status == 200 and isinstance(data, dict) and "bot_ready" in data:
            self.watch.follow(url, remote=True, up=True)
            if self._route_server(url):
                return False
            self.status = {"phase": "ready", "message": ""}
            self.navigate(self.entry_url(url, path))
            return True
        if not status:
            # Nothing answered: the server may be restarting or the network just came up.
            # Keep trying in the background and go in by itself when it answers.
            self._reconnecting(url, path)
            self.watch.follow(url, remote=True, up=False)
            return False
        self.status = {"phase": "error", "kind": "remote", "title": f"Can't reach {host}",
                       "message": jellyfin_instead(url) or f"{url} answered, but not as Marquee."}
        return False

    def _route_server(self, url: str, navigate: bool = True) -> bool:
        """One look at a saved server (its /api/identity) before the console opens it.
        True when the app's own screens take over instead:
        - it needs its first-run setup (a fresh install, or reset): the app's setup screens;
        - its API is older than this app's console needs: "This Marquee server needs an update".
        A server newer than the app opens as usual; the tray suggests updating the app once."""
        from servers import probe

        try:
            ident = probe(url)
        except Exception:  # noqa: BLE001
            ident = None
        if not ident:
            return False   # nothing answered as Marquee: the caller's own error or reconnect handles it
        url, host = url.rstrip("/"), urlparse(url).netloc
        problem = server_problem(ident)
        if problem == "setup":
            log.info("%s needs setup: opening the setup screens", host)
            self.status = {"phase": "setup", "url": url, "name": ident.get("name") or "", "message": ""}
        elif problem == "old":
            log.info("%s runs Marquee %s (api %s), older than this app needs (api %s)", host,
                     ident.get("version") or "?", ident.get("api"), CONSOLE_API_MIN)
            self.status = server_old_status(url, ident)
        else:
            self._tell_if_newer(url, ident)
            return False
        if navigate:
            try:
                here = (self.window.get_current_url() or "") if self.window is not None else ""
            except Exception:  # noqa: BLE001
                here = ""
            if not here.startswith(self.shell.url):
                self.navigate(self.shell.url + "#starting")
        return True

    def _tell_if_newer(self, url: str, ident: dict) -> None:
        from updates import compare

        ver, mine = str(ident.get("version") or ""), app_version()
        e = self.server_entry(url)
        if ver and compare(ver, mine) > 0 and e.get("told_newer") != ver:
            e["told_newer"] = ver
            self.prefs.save()
            self._notify(f"{urlparse(url).netloc} runs Marquee {ver}, and this app is {mine}. "
                         "Update the app when you can, to get its newest screens.")

    # -- servers: the app's own token, a signed-in window, the server's alerts ----------
    def server_entry(self, url: str) -> dict:
        """What the app keeps about one server: its id and name, its token (DPAPI), the alert cursor."""
        return self.prefs.setdefault("servers", {}).setdefault(url.rstrip("/"), {})

    def server_api(self, url: str):
        from servers import ServerAPI

        url = url.rstrip("/")
        return ServerAPI(url, token=unprotect(self.server_entry(url).get("token", "")),
                         setup_token=self.setup_tokens.get(url, ""), agent=f"MarqueeDesktop/{app_version()}")

    def save_server_token(self, url: str, token: str) -> None:
        self.server_entry(url)["token"] = protect(token) if token else ""
        self.prefs.save()

    def entry_url(self, url: str, path: str = "/") -> str:
        """Where the window opens a server: the app's own console (console_proxy), which
        sends the console's calls to that server with the app's token. Never the server's
        own pages. Without a token for a server that has a password: the app's sign-in."""
        url = url.rstrip("/")
        token = self.server_api(url).token
        if not token:
            from servers import probe

            ident = probe(url) or {}
            if ident.get("password"):
                self.status = {"phase": "signin", "url": url, "name": ident.get("name") or self.server_entry(url).get("name", ""),
                               "message": ""}
                return self.shell.url + "#signin"
        self.console.point_at(url, token)
        return self.console.entry_url(path or "/")

    def show_local(self, path: str = "/") -> None:
        """The console of the Marquee running in this app, in the window (the same bundled screens)."""
        self.console.point_at(self.local.url, "", local=True)
        self.navigate(self.console.entry_url(path or "/"))

    # -- what console_proxy asks of the app ----------------------------------------
    def proxy_signin(self) -> str:
        url = self.console.target
        log.info("%s needs the app to sign in again", urlparse(url).netloc)
        self.status = {"phase": "signin", "url": url, "name": self.server_entry(url).get("name", ""), "message": ""}
        return self.shell.url + "#signin"

    def proxy_setup(self) -> str:
        url = self.console.target
        if not self.console.local and self._route_server(url, navigate=False):
            return self.shell.url + "#starting"
        return self.console.entry_url("/")

    def proxy_signed_out(self) -> None:
        url = self.console.target
        try:
            self.server_api(url).forget_device()   # the token stops working on the server too
        except Exception:  # noqa: BLE001
            pass
        self.save_server_token(url, "")
        self.console.token = ""
        log.info("Signed out of %s", urlparse(url).netloc)

    def proxy_unauthorized(self) -> None:
        url = self.console.target
        log.info("%s no longer accepts the app's token (revoked): sign in again", urlparse(url).netloc)
        self.save_server_token(url, "")
        self.console.token = ""

    def proxy_token_ok(self) -> bool:
        """After a 401: is the app's token really gone? (/api/auth/handoff checks a token
        the same way on every 1.0 server; /api/auth/status didn't, before the release.)"""
        try:
            return bool(self.server_api(self.console.target).handoff().get("ok"))
        except Exception:  # noqa: BLE001
            return False

    def proxy_password_set(self, password: str) -> None:
        """A password was just turned on from the console: the app takes its own token with it."""
        url = self.console.target
        try:
            r = self.server_api(url).device(device_name(), password)
        except Exception:  # noqa: BLE001
            r = {}
        if r.get("ok") and r.get("token"):
            self.save_server_token(url, str(r["token"]))
            self.console.token = str(r["token"])
            log.info("A password was turned on for %s: the app has its own token for it", urlparse(url).netloc)

    def proxy_local_token(self, refresh: bool = False) -> str:
        return self.local.app_token(refresh)

    def _alerts_loop(self) -> None:
        """In server mode, the server's own alerts (bot, Jellyfin, drives, backups, sign-ins)
        become tray notifications, each once. Without the feed (an older server, or no
        sign-in) the health check's notices stand in."""
        stop = self.watch._stop
        while not stop.wait(30):
            try:
                self._alerts_once()
            except Exception:  # noqa: BLE001 - never stop the loop
                log.exception("Alert check failed")

    def _alerts_once(self) -> None:
        if self.prefs.get("mode") != "remote" or not self.watch.snapshot()["up"]:
            return
        url = (self.prefs.get("remote_url") or "").rstrip("/")
        e = self.server_entry(url)
        res = self.server_api(url).alerts(e.get("cursor", ""))
        if not res.get("ok") or not isinstance(res.get("items"), list):
            self.alerts_ok = False
            return
        self.alerts_ok = True
        seen = str(e.get("seen") or "")
        newest = seen
        for it in res["items"]:
            when = str(it.get("time") or "")
            newest = max(newest, when)
            if not seen or when <= seen:
                continue   # the first look only notes where things stand; old items aren't news
            self._notify(str(it.get("text") or ""), title=str(it.get("title") or "") or None)
        e["cursor"] = str(res.get("cursor") or "")
        e["seen"] = newest or time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        self.prefs.save()

    def _refind(self, url: str, server_id: str) -> None:
        """A server that stays gone may have a new address (DHCP): look for the same id."""
        from servers import scan

        if self.watch._stop.wait(45) or self.prefs.get("remote_url", "").rstrip("/") != url or self.watch.snapshot()["up"]:
            return
        for f in scan(lan_addresses(), also=[]):
            if f.get("id") == server_id and f["url"].rstrip("/") != url:
                new = f["url"].rstrip("/")
                log.info("Found the same server at %s (was %s)", new, url)
                servers = self.prefs.setdefault("servers", {})
                servers[new] = servers.pop(url, {})
                self.prefs["remote_url"] = new
                self.prefs["recent"] = [new] + [u for u in self.prefs.get("recent") or [] if u not in (new, url)][:4]
                self.prefs.save()
                self.watch.follow(new, remote=True, up=False)
                return

    def _reconnecting(self, url: str, path: str = "/") -> None:
        host = urlparse(url).netloc
        self.status = {"phase": "reconnecting", "kind": "remote", "title": f"Reconnecting to {host}",
                       "message": f"{host} isn't answering. Marquee keeps trying, and opens it as soon as it's back.",
                       "since": time.time(), "path": path}
        log.info("Can't reach %s: waiting for it", host)
        self._refresh_tray()

    # -- what the watch saw ---------------------------------------------------------
    def _notify(self, text: str, title: str | None = None) -> None:
        if self.tray is None or not self.prefs.get("notify", True):
            return
        mode_remote = self.prefs.get("mode") == "remote"
        title = title or (f"Marquee on {urlparse(self.prefs.get('remote_url') or '').netloc}" if mode_remote else APP_NAME)
        try:
            self.tray.notify(text, title)
        except Exception:  # noqa: BLE001
            pass

    def _on_watch(self, kind: str, info: dict) -> None:
        remote_url = self.prefs.get("remote_url") or ""
        remote = self.prefs.get("mode") == "remote"
        log.info("Watch: %s %s", kind, info)
        if kind == "down" and remote:
            try:
                here = (self.window.get_current_url() or "") if self.window is not None else ""
            except Exception:  # noqa: BLE001
                here = ""
            shown = self.console.owns(here) and not self.console.local
            path = urlparse(here).path or "/" if shown else "/"
            self._reconnecting(remote_url, path if path in self.CONSOLE_PATHS else "/")
            if shown:
                self.navigate(self.shell.url + "#starting")
            self._notify(f"Lost the connection to {urlparse(remote_url).netloc}. Marquee keeps trying and reconnects by itself.")
            sid = self.server_entry(remote_url).get("id")
            if sid:
                threading.Thread(target=self._refind, args=(remote_url.rstrip("/"), sid), daemon=True).start()
        elif kind == "up" and remote:
            was = self.status
            if was.get("phase") == "reconnecting" and not self._route_server(remote_url):
                self.status = {"phase": "ready", "message": ""}
                self.navigate(self.entry_url(remote_url, was.get("path") or "/"))
            self._notify(f"{urlparse(remote_url).netloc} is back. Marquee reconnected.")
        elif kind in ("bot", "jellyfin", "drives") and remote and self.alerts_ok:
            pass   # the server's alert feed says it, in its own words
        elif kind == "bot":
            self._notify("The Discord bot is back online." if info.get("ok") else
                         "The Discord bot went offline. Marquee keeps trying to bring it back.")
        elif kind == "jellyfin":
            state = info.get("state")
            self._notify("Marquee reaches Jellyfin again." if info.get("ok") else
                         "Jellyfin turned Marquee's API key down. Sign in again in Settings → Connection."
                         if state == "bad_key" else "Marquee can't reach Jellyfin right now.")
        elif kind == "drives":
            self._notify("Your drives are healthy again." if info.get("severity") not in ("warn", "crit") else
                         "A drive needs a look. Open Marquee for the details.")
        self._refresh_tray()

    def _shutdown(self) -> None:
        self.quitting = True
        self.updater.stop()
        self.watch.stop()
        try:
            if self.tray is not None:
                self.tray.stop()
        except Exception:
            pass
        self.remote.stop()
        self.local.stop()
        self.console.stop()
        self.shell.stop()

    def quit(self) -> None:
        self.quitting = True
        self._save_geometry()
        if self.window is not None:
            self.window.destroy()

    def _on_closing(self):
        if self.quitting:
            return True
        self._save_geometry()
        if self.prefs.get("mode") == "local" and self.local.running:
            # Keep the bot online: hide to the tray instead of quitting. pywebview
            # waits for this handler on the window's own thread, so hide a moment later.
            threading.Timer(0.05, self.window.hide).start()
            if not self.prefs.get("tray_hint_shown") and self.tray is not None:
                try:
                    self.tray.notify("Marquee is still running, so the bot stays online. "
                                     "Right-click the tray icon to open or quit it.", APP_NAME)
                except Exception:
                    pass
                self.prefs["tray_hint_shown"] = True
                self.prefs.save()
            return False
        log.info("The window was closed: quitting (nothing runs on this PC to keep going)")
        self.quitting = True
        return True

    def _save_geometry(self) -> None:
        w = self.window
        if w is None:
            return
        try:
            if self.maximized:  # keep the size it had before, so restoring still works
                self.prefs["window"] = {**(self.prefs.get("window") or {}), "max": True}
                self.prefs.save()
            elif w.width and w.height and w.width > 400:
                self.prefs["window"] = {"w": w.width, "h": w.height, "x": w.x, "y": w.y, "max": False}
                self.prefs.save()
        except Exception:
            pass

    # -- window -----------------------------------------------------------
    NAV_DELAY = 0.15   # seconds

    def navigate(self, url: str) -> None:
        """Load ``url`` in the window a moment later. A page that asked for this
        through the js_api (Ctrl+, Connect, Open Marquee) gets its answer first;
        loading at once replaced it mid-call and logged a JavascriptException.
        If several asks come in that moment, the newest one wins."""
        if self.window is None:
            return
        self._nav_seq += 1
        seq = self._nav_seq

        def go() -> None:
            if seq != self._nav_seq:
                log.info("Not loading %s: a newer page was asked for", urlparse(url).path or "/")
            elif self.window is not None and not self.quitting:
                self.window.load_url(url)

        threading.Timer(self.NAV_DELAY, go).start()

    def show(self) -> None:
        """Bring the window back (from the tray or minimized) and to the front.

        It all runs on the window's own thread, queued with BeginInvoke, so the caller (a page's
        js_api call, the tray, a second launch) never waits on it. pywebview's on_top sets the
        form's TopMost from the calling thread; done from a js_api thread while WebView2 was busy,
        that could leave the window not responding (Ctrl+, from the console, now and then).
        A maximized window stays maximized."""
        w = self.window
        if w is None:
            return
        try:
            form = w.native
            from System import Action
            from System.Windows.Forms import FormWindowState

            def front() -> None:
                try:
                    form.Show()
                    if form.WindowState == FormWindowState.Minimized:
                        form.WindowState = FormWindowState.Normal
                    form.TopMost = True
                    form.TopMost = False
                    form.Activate()
                except Exception:  # noqa: BLE001
                    log.debug("Couldn't bring the window forward", exc_info=True)

            form.BeginInvoke(Action(front))
        except Exception:  # noqa: BLE001 - no WinForms (tests): pywebview's own calls
            w.show()
            w.restore()

    def show_setup(self, section: str = "") -> None:
        """The app's own settings (Ctrl+, the tray's Settings…, the console's desktop button).
        The page is asked for first: bringing the window forward goes through the window's
        own thread, and Ctrl+, now and then didn't get past it to open the settings."""
        log.info("Opening the app's settings (%s)", section or "settings")
        self.navigate(self.shell.url + ("#" + section if section else "#settings"))
        try:
            self.show()
        except Exception:  # noqa: BLE001 - the settings still open
            log.warning("Couldn't bring the window forward", exc_info=True)

    SECTIONS = ("settings", "connection", "local", "remote", "discord", "access", "general", "updates")
    CONSOLE_PATHS = ("/", "/discord", "/settings", "/live")  # where the setup page may send the window

    def _wait_for_signals(self) -> None:
        """Named events other processes use to reach this one:
        SHOW_EVENT from a second copy of Marquee.exe (show this window instead),
        QUIT_EVENT from Setup or the uninstaller (close cleanly so files can be replaced)."""
        k32 = ctypes.windll.kernel32
        k32.CreateEventW.restype = wintypes.HANDLE
        handles = (wintypes.HANDLE * 2)(k32.CreateEventW(None, False, False, SHOW_EVENT),
                                        k32.CreateEventW(None, False, False, QUIT_EVENT))  # auto-reset: a new copy never sees an old quit
        while not self.quitting:
            hit = k32.WaitForMultipleObjects(2, handles, False, 1000)
            if hit == 0:
                self.show()
            elif hit == 1:
                log.info("Asked to quit by Setup")
                self.quit()
                return

    # -- modes --------------------------------------------------------------
    def open_local(self, seeds: dict | None = None, jellyfin: tuple | None = None, path: str = "/") -> bool:
        """Start (or restart) Marquee on this PC and show it in the window."""
        self.status = {"phase": "starting", "title": "Starting Marquee…",
                       "message": "The console and the Discord bot are getting ready."}
        if self.local.running:
            ok = self.local.restart(seeds) if seeds is not None else True
        else:
            self.local.start(seeds)
            ok = self.local.wait_ready()
        if ok and jellyfin is not None:
            try:
                self.local.apply_jellyfin(*jellyfin)
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not save the Jellyfin settings: %s", exc)
        if ok and self.prefs.token and self.local.owns_discord():
            threading.Thread(target=self.keep_moving_discord_token, name="marquee-bot-token", daemon=True).start()
        if not ok:
            self.status = {"phase": "error", "kind": "local", "title": "Marquee didn't start",
                           "message": self.local.error or "The log says why."}
            self._refresh_tray()
            return False
        self.status = {"phase": "ready", "message": ""}
        self.watch.follow(self.local.url, remote=False, up=True)
        self._refresh_tray()
        self.show_local(path)
        threading.Thread(target=self.remote.apply, name="remote-apply", daemon=True).start()
        return True

    MOVE_RETRY = 60.0   # seconds between tries while the move fails (Discord or Marquee not answering)

    def keep_moving_discord_token(self, tries: int = 60) -> str:
        """The one-time move, tried again every minute while it fails for a passing reason, as long
        as Marquee runs here. Meanwhile the console's Discord page shows its usual paste step; a
        token pasted there wins, and the next try then just removes the app's old copy."""
        result = "failed"
        for _ in range(max(1, tries)):
            if self.quitting or self.prefs.get("mode") != "local" or not self.prefs.token:
                return ""
            result = self.move_discord_token()
            if result != "failed":
                return result
            if self.watch._stop.wait(self.MOVE_RETRY):
                break
        return result

    def move_discord_token(self) -> str:
        """Move the Discord bot token the app used to keep (DPAPI, desktop.json) into the
        Marquee it runs, through the console's own save call, once (Marquee keeps it DPAPI-
        encrypted too). The app's copy goes only after Marquee says it's saved; a token Marquee
        already has is never overwritten. "" when done (or nothing to do), "failed" when Marquee
        or Discord didn't answer (worth another try), else Marquee's code ("bad_token", "token",
        "store")."""
        from servers import ServerAPI

        token, guild = self.prefs.token, str(self.prefs.get("guild_id") or "")
        if not token:
            return ""
        api = ServerAPI(self.local.url, token=self.local.app_token(), agent=f"MarqueeDesktop/{app_version()}")
        st = api.call("GET", "/api/discord/own")
        if not st.get("ok"):
            log.warning("Couldn't move the Discord bot token into Marquee yet (%s): keeping the app's copy",
                        st.get("error") or st.get("status"))
            return "failed"
        source = st.get("token_source")
        if source == "" or (source is None and not st.get("configured")):   # Marquee has no token yet
            r = api.call("POST", "/api/discord/own/token", {"token": token}, timeout=60)
            if not r.get("ok"):
                code = str(r.get("code") or "")
                log.warning("Couldn't move the Discord bot token into Marquee (%s): keeping the app's copy for now",
                            code or r.get("status"))
                # Marquee or Discord not answering is worth another try; anything else isn't.
                return "failed" if code in ("", "unreachable", "network", "http") else code
            if guild:   # the Discord server the bot was set to (best effort; a change restarts the bot)
                r2 = api.call("POST", "/api/discord/config", {"guild_id": guild}, timeout=30)
                if not r2.get("ok"):
                    log.info("Marquee will ask which Discord server to use (%s)", r2.get("code") or r2.get("status"))
            log.info("Moved the Discord bot token into Marquee; the app no longer keeps a copy")
        elif source == "settings" or (source is None and st.get("configured")):
            log.info("Marquee already has its Discord bot token; the app's old copy is removed")
        else:   # set by a variable (env / an older app run): nothing to move, and the copy stays
            return ""
        self.prefs.token = ""
        self.prefs["guild_id"] = ""
        self.prefs.save()
        return ""

    def open_remote(self, url: str, path: str = "/") -> None:
        self.remote.leave()
        if self.local.running:
            self.local.stop()
        self.status = {"phase": "ready", "message": ""}
        self.watch.follow(url, remote=True, up=True)
        self._refresh_tray()
        self.navigate(self.entry_url(url, path))

    def is_marquee_address(self, url: str) -> bool:
        """Is ``url`` a Marquee console (this PC's, a saved server, or one shared
        through Cloudflare or Tailscale)? Those open only in the app's window,
        never in the system browser (a browser gets a get-the-app page there)."""
        u = urlparse(normalize_url(url))
        if not u.hostname:
            return False
        host, port = u.hostname.lower().rstrip("."), u.port or (443 if u.scheme == "https" else 80)
        p = self.prefs
        if port not in (80, 443) and port in (self.local.port, int(p.get("port") or DEFAULT_PORT)):
            return True
        known = [p.get("remote_url") or ""] + list(p.get("recent") or []) + list((p.get("servers") or {}).keys())
        for k in known:
            ku = urlparse(normalize_url(k))
            if ku.hostname and (ku.hostname.lower(), ku.port or (443 if ku.scheme == "https" else 80)) == (host, port):
                return True
        remote = p.get("remote") or {}
        cf_host = str((remote.get("cloudflare") or {}).get("hostname") or "").lower().strip().split("/")[0]
        if cf_host and host == cf_host:
            return True
        if (remote.get("tailscale") or {}).get("enabled"):
            try:
                st = self.remote.ts.status()
                if host in {str(st.get("dns") or "").lower().rstrip("."), str(st.get("ip") or "")} - {""}:
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    # -- tray ---------------------------------------------------------------
    def _tray_image(self):
        """The small-size logo (drawn for 16-48 px), not the big one scaled down:
        Windows shows tray icons at 16-32 px."""
        from PIL import Image

        for p in (ROOT / "desktop" / "marquee.ico", STATIC_DIR / "img" / "favicon-32.png", STATIC_DIR / "img" / "icon-192.png"):
            if p.exists():
                try:
                    im = Image.open(p)
                    if p.suffix == ".ico":
                        im.size = max(im.info.get("sizes") or [(32, 32)], key=lambda s: -abs(s[0] - 32))
                    return im.convert("RGBA")
                except Exception:  # noqa: BLE001
                    continue
        return Image.new("RGBA", (32, 32), (11, 12, 15, 255))

    def _tray_status(self) -> str:
        w = self.watch.snapshot()
        h = w["health"] if w["up"] else {}
        extra = ""
        if h:
            if not h.get("bot_ready"):
                extra = " · bot offline"
            elif h.get("jellyfin_state") not in (None, "ok"):
                extra = " · can't reach Jellyfin"
        if self.prefs.get("mode") == "local":
            return (f"Running on this PC · localhost:{self.local.port}" + extra) if self.local.running else "Not running"
        if self.prefs.get("mode") == "remote":
            host = urlparse(self.prefs.get("remote_url") or "").netloc
            if w["up"] is False or self.status.get("phase") == "reconnecting":
                return f"Reconnecting to {host}…"
            return f"On your server · {host}" + extra
        return "Not set up yet"

    def _start_tray(self) -> None:
        try:
            import pystray
        except Exception:  # pragma: no cover
            log.warning("No tray icon: pystray is missing")
            return
        item, Menu = pystray.MenuItem, pystray.Menu
        local = lambda _i=None: self.prefs.get("mode") == "local"  # noqa: E731
        pending = lambda _i=None: self.updater.pending() is not None  # noqa: E731
        menu = Menu(
            item(lambda _i: self._tray_status(), None, enabled=False),
            Menu.SEPARATOR,
            item("Open Marquee", lambda: self.show(), default=True),
            item(lambda _i: f"Install Marquee {(self.updater.pending() or {}).get('version', '')}…",
                 lambda: self.show_setup("updates"), visible=pending),
            Menu.SEPARATOR,
            item("Settings…", lambda: self.show_setup()),
            item("Start with Windows", lambda: self._toggle_autostart(),
                 checked=lambda _i: start_with_windows()),
            item("Open data folder", lambda: os.startfile(str(DATA)), visible=local),
            Menu.SEPARATOR,
            item("Quit Marquee", lambda: self.quit()),
        )
        self.tray = pystray.Icon(APP_NAME, self._tray_image(), APP_NAME, menu)
        self.tray.run_detached()
        self._refresh_tray()

    def _refresh_tray(self) -> None:
        if self.tray is None:
            return
        self.tray.title = f"{APP_NAME} · {self._tray_status()}"[:127]
        try:
            self.tray.update_menu()
        except Exception:
            pass

    def _toggle_autostart(self) -> None:
        set_start_with_windows(not start_with_windows())
        self._refresh_tray()


class Api:
    """What the setup page can ask for (``window.pywebview.api.*``).

    pywebview offers this object to every page the window shows, including a
    remote server's. So anything that reads or changes settings first checks
    that the request comes from the setup page itself.
    """

    def __init__(self, desktop: Desktop) -> None:
        self._d = desktop

    def _from_shell(self) -> bool:
        try:
            return (self._d.window.get_current_url() or "").startswith(self._d.shell.url)
        except Exception:
            return False

    def _guard(self) -> None:
        if not self._from_shell():
            raise PermissionError("Only Marquee's own settings page can do that")

    # -- safe from any page ------------------------------------------------
    def show_setup(self, section: str = "") -> None:
        self._d.show_setup(section if section in Desktop.SECTIONS else "")

    # -- setup page only ---------------------------------------------------
    def state(self) -> dict:
        self._guard()
        d, p = self._d, self._d.prefs
        jf = d.local.jellyfin_settings() if d.local.running else {}
        from updates import installed_dir

        return {
            "version": app_version(),
            "installed": installed_dir() is not None,
            "update": d.updater.status(),
            "mode": p.get("mode") or "",
            "remote_url": p.get("remote_url") or "",
            "recent": p.get("recent") or [],
            "local": {
                "running": d.local.running,
                "url": d.local.url,
                "lan": bool(p.get("lan")),
                "lan_urls": d.local.lan_urls(),
                "port": int(p.get("port") or DEFAULT_PORT),
                "has_token": bool(p.get("discord_token")),
                "guild_id": p.get("guild_id") or "",
                "jellyfin_url": jf.get("url") or p.get("jellyfin_url") or "",
                "public_url": jf.get("public_url", ""),
                "has_key": bool(jf.get("has_key")) or (DATA / "marquee.db").exists(),
                "data_dir": str(DATA),
            },
            "status": d.status,
            "start_with_windows": start_with_windows(),
            "notify": bool(p.get("notify", True)),
            "watch": {k: v for k, v in d.watch.snapshot().items() if k in ("up", "attempts", "down_since", "remote")},
        }

    def detect_jellyfin(self) -> dict:
        self._guard()
        for base in ("http://localhost:8096", "http://127.0.0.1:8096"):
            status, data, _ = http_json(base + "/System/Info/Public", timeout=2.5)
            if status == 200 and isinstance(data, dict) and data.get("Id"):
                return {"found": True, "url": base, "name": data.get("ServerName") or "Jellyfin",
                        "version": data.get("Version") or ""}
        return {"found": False}

    def test_jellyfin(self, url: str, key: str = "") -> dict:
        self._guard()
        url = normalize_url(url)
        if not url:
            return {"ok": False, "error": "Enter Jellyfin's address, like http://localhost:8096."}
        got = follow_json(url, "/System/Info/Public", timeout=6)
        if got["moved_to"]:
            return {"ok": False, "url": url, "error": f"That address sends Marquee to {got['moved_to']}, so use that one."}
        if got["error"] == "redirects":
            return {"ok": False, "url": url, "error": "That address keeps sending Marquee somewhere else. "
                                                      "Use the address you open Jellyfin at in a browser."}
        data = got["data"]
        if got["status"] != 200 or not data or not data.get("Id"):
            if got["redirected"] and got["status"]:
                return {"ok": False, "url": url, "error": f"That address sends Marquee to {got['base']}, and that isn't "
                                                          "Jellyfin. Use the address you open Jellyfin at in a browser."}
            return {"ok": False, "url": url, "error": f"Nothing answered at {url}. Is Jellyfin running?"
                    if not got["status"] else f"{url} answered, but it doesn't look like Jellyfin."}
        url = got["base"]   # http -> https and the like: keep the address that answered
        out = {"ok": True, "url": url, "name": data.get("ServerName") or "Jellyfin", "version": data.get("Version") or ""}
        if key:
            status, _, _ = http_json(url + "/System/Info", headers=jellyfin_headers(key), timeout=5)
            if status in (401, 403):
                return {**out, "ok": False, "error": "Jellyfin turned that API key down. Copy it again from Dashboard → API Keys."}
            if status != 200:
                return {**out, "ok": False, "error": f"Jellyfin couldn't check the key just now (it answered with "
                                                     f"error {status}). Try again."}
            out["key_ok"] = True
        return out

    def jellyfin_sign_in(self, url: str, username: str, password: str = "") -> dict:
        """Get Marquee its own API key by signing in to Jellyfin once, as an
        administrator: it reuses the newest key named "Marquee" or makes one,
        then signs that session out. The password is never stored."""
        self._guard()
        import httpx

        url = normalize_url(url)
        if not url:
            return {"ok": False, "error": "Enter Jellyfin's address, like http://localhost:8096."}
        if not (username or "").strip():
            return {"ok": False, "error": "Enter your Jellyfin user name."}
        found = self.test_jellyfin(url)   # follows http -> https on the same host, so the sign-in POST isn't redirected
        if not found.get("ok"):
            return found
        url = found["url"]
        anon = {"Authorization": 'MediaBrowser Client="Marquee", Device="Marquee Desktop", '
                                 'DeviceId="marquee-desktop", Version="1"'}
        try:
            r = httpx.post(url + "/Users/AuthenticateByName", json={"Username": username.strip(), "Pw": password or ""},
                           headers=anon, timeout=15, follow_redirects=False)
        except httpx.HTTPError:
            return {"ok": False, "error": f"Nothing answered at {url}. Is Jellyfin running?"}
        if r.status_code in (400, 401, 403):
            return {"ok": False, "error": "Jellyfin didn't accept that user name and password."}
        if 300 <= r.status_code < 400:   # the password never follows a redirect
            where = str(r.url.join(r.headers.get("location") or "/"))
            return {"ok": False, "error": f"{url} sends the sign-in to {where}. Use the address you open Jellyfin at "
                                          "in a browser, or use an API key instead."}
        if r.status_code != 200:
            return {"ok": False, "error": f"Jellyfin couldn't sign in just now (it answered with error {r.status_code}). "
                                          "Try again, or use an API key instead."}
        try:
            data = r.json()
        except ValueError:
            return {"ok": False, "error": f"{url} answered, but it doesn't look like Jellyfin."}
        token = str(data.get("AccessToken") or "")
        auth = jellyfin_headers(token)
        try:
            if not ((data.get("User") or {}).get("Policy") or {}).get("IsAdministrator"):
                return {"ok": False, "error": "That account isn't a Jellyfin administrator. Marquee needs an admin "
                                              "account once, to make its own key."}

            def marquee_keys() -> list[dict]:
                status, body, _ = http_json(url + "/Auth/Keys", headers=auth, timeout=10)
                items = (body or {}).get("Items") if status == 200 and isinstance(body, dict) else None
                return sorted((k for k in items or [] if k.get("AppName") == APP_NAME and k.get("AccessToken")),
                              key=lambda k: str(k.get("DateCreated") or ""))

            keys = marquee_keys()
            if not keys:
                httpx.post(url + "/Auth/Keys", params={"app": APP_NAME}, headers=auth, timeout=10)
                keys = marquee_keys()
            if not keys:
                return {"ok": False, "error": "Jellyfin didn't make an API key. Make one in Dashboard → API Keys and paste it instead."}
            key = str(keys[-1]["AccessToken"])
        except httpx.HTTPError:
            return {"ok": False, "error": "Jellyfin stopped answering part way. Try again."}
        finally:
            try:  # end the sign-in session; the API key stays
                httpx.post(url + "/Sessions/Logout", headers=auth, timeout=5)
            except httpx.HTTPError:
                pass
        res = self.test_jellyfin(url, key)
        return {**res, "key": key} if res.get("ok") else res

    def test_server(self, url: str) -> dict:
        self._guard()
        url = normalize_url(url)
        if not url:
            return {"ok": False, "error": "Enter the server's address, like http://192.168.1.50:8099."}
        tries = [url]
        if not urlparse(url).port and urlparse(url).scheme == "http":
            tries.append(url.replace(urlparse(url).netloc, urlparse(url).netloc + f":{DEFAULT_PORT}", 1))
        last, jellyfin = "", ""
        for u in tries:
            got = follow_json(u, "/api/healthz", timeout=5)
            data, status = got["data"], got["status"]
            if got["moved_to"]:
                return {"ok": False, "error": f"That address sends Marquee to {got['moved_to']}, so use that one."}
            if status == 200 and data and "bot_ready" in data:
                return {"ok": True, "url": got["base"], "bot_ready": bool(data.get("bot_ready")),
                        "jellyfin": data.get("jellyfin_state") or ""}
            if status and not jellyfin:   # people often type their Jellyfin's address here
                jellyfin = jellyfin_instead(u)
            last = (f"Nothing answered at {u}." if not status
                    else f"{u} answered, but it isn't Marquee (or it's an older version).")
        return {"ok": False, "error": jellyfin or last}

    def start_local(self, form: dict) -> dict:
        """Save the This PC form and start (or restart) Marquee here."""
        self._guard()
        d, p = self._d, self._d.prefs
        form = form or {}
        jf_url = normalize_url(form.get("jellyfin_url", ""))
        key = (form.get("api_key") or "").strip()
        public = normalize_url(form.get("public_url", ""))
        token = (form.get("discord_token") or "").strip()
        try:
            port = int(form.get("port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        if not 1024 <= port <= 65535:
            return {"ok": False, "error": "Use a port between 1024 and 65535."}
        restart_needed = (
            d.local.running and (
                bool(form.get("lan")) != bool(p.get("lan")) or port != int(p.get("port") or DEFAULT_PORT)
                or (token and token != p.token) or bool(form.get("clear_token"))
                or str(form.get("guild_id") or "").strip() != str(p.get("guild_id") or "")
            )
        )
        p["mode"] = "local"
        p["lan"] = bool(form.get("lan"))
        p["port"] = port
        p["guild_id"] = "".join(ch for ch in str(form.get("guild_id") or "") if ch.isdigit())
        if jf_url:
            p["jellyfin_url"] = jf_url
        if form.get("clear_token"):
            p.token = ""
        elif token:
            p.token = token
        p.save()
        seeds = {"JELLYFIN_INTERNAL_URL": jf_url, "JELLYFIN_API_KEY": key, "JELLYFIN_PUBLIC_URL": public,
                 "STORAGE_PATHS": ""}
        jellyfin = (jf_url, key, public) if jf_url else None
        if d.local.running and not restart_needed:
            if jellyfin:
                d.local.apply_jellyfin(*jellyfin)
            d.show_local("/")
            return {"ok": True}
        threading.Thread(target=d.open_local, kwargs={"seeds": seeds, "jellyfin": jellyfin}, daemon=True).start()
        return {"ok": True, "starting": True}

    def status(self) -> dict:
        self._guard()
        st = dict(self._d.status)
        if st.get("phase") == "reconnecting":
            st["attempts"] = self._d.watch.snapshot()["attempts"]
        return st

    def reconnect_now(self) -> dict:
        """'Try now' on the reconnecting screen."""
        self._guard()
        self._d.watch.poke()
        return {"ok": True}

    def find_servers(self) -> list[dict]:
        """Marquee servers on this PC's home networks (a few seconds)."""
        self._guard()
        from servers import scan

        d, p = self._d, self._d.prefs
        port = DEFAULT_PORT
        also = [u for u in [p.get("remote_url") or ""] + list(p.get("recent") or []) if u]
        skip = set()
        if d.local.running:  # not this PC's own Marquee
            skip = {f"http://{ip}:{d.local.port}" for ip in lan_addresses() + ["127.0.0.1"]}
        found = scan(lan_addresses(), port=port, also=also, skip=skip)
        for f in found:
            f["recent"] = f["url"] in also
        return found

    def set_notify(self, on: bool) -> bool:
        self._guard()
        self._d.prefs["notify"] = bool(on)
        self._d.prefs.save()
        return bool(on)

    def connect_remote(self, url: str, password: str = "") -> dict:
        """Open a Marquee server. A fresh one answers code "setup" (run the app's setup
        screens); one with a password answers "need_password" until the app has a token."""
        self._guard()
        res = self.test_server(url)
        if not res.get("ok"):
            return res
        d, url = self._d, res["url"].rstrip("/")
        ident = d.server_api(url).identity()
        if not (ident.get("ok") and ident.get("app") == "marquee") or server_problem(ident) == "old":
            # Servers before api 1 have no identity: their API is older than this console needs.
            d.status = server_old_status(url, ident if ident.get("ok") else {})
            return {"ok": False, "code": "server_old", "url": url}
        if ident.get("ok") and ident.get("app") == "marquee":
            e = d.server_entry(url)
            e.update(id=str(ident.get("id") or ""), name=str(ident.get("name") or ident.get("server_name") or ""))
            needs_setup = ident["setup_needed"] if "setup_needed" in ident else not ident.get("setup_done", True)
            if needs_setup:
                return {"ok": False, "code": "setup", "url": url, "name": e["name"]}
            if ident.get("password") and not d.server_api(url).token:
                if not password:
                    return {"ok": False, "code": "need_password", "url": url, "name": e["name"]}
                r = d.server_api(url).device(device_name(), password)
                if not r.get("ok") or not r.get("token"):
                    return {"ok": False, "code": r.get("code") or "password", "error": r.get("error") or "That password didn't work."}
                d.save_server_token(url, str(r["token"]))
        d._tell_if_newer(url, ident)
        return self._use_server(url)

    def _use_server(self, url: str, path: str = "/") -> dict:
        p = self._d.prefs
        res = {"url": url}
        p["mode"] = "remote"
        p["remote_url"] = res["url"]
        p["recent"] = [res["url"]] + [u for u in p.get("recent") or [] if u != res["url"]][:4]
        p.save()
        self._d.open_remote(res["url"], path)
        return {"ok": True}

    # -- setting up a fresh server from the app's own screens (docs/setup-api.md) -------
    @staticmethod
    def _clean(r: dict) -> dict:
        """Answers for the page: never the setup claim or the app's token."""
        r = dict(r)
        r.pop("setup_token", None)
        if isinstance(r.get("device"), dict):
            r["device"] = {k: v for k, v in r["device"].items() if k != "token"}
        return r

    def server_setup(self, url: str) -> dict:
        self._guard()
        return self._clean(self._d.server_api(url).setup_state())

    def server_detect(self, url: str) -> dict:
        self._guard()
        return self._clean(self._d.server_api(url).detect())

    def server_test_jellyfin(self, url: str, jf_url: str, api_key: str = "") -> dict:
        self._guard()
        return self._clean(self._d.server_api(url).test_jellyfin(jf_url, api_key))

    def server_jellyfin(self, url: str, form: dict) -> dict:
        self._guard()
        form = form or {}
        body = {"url": str(form.get("url") or ""), "method": "key" if form.get("method") == "key" else "signin",
                "public_url": str(form.get("public_url") or "")}
        if body["method"] == "key":
            body["api_key"] = str(form.get("api_key") or "")
        else:
            body.update(username=str(form.get("username") or ""), password=str(form.get("password") or ""))
        api = self._d.server_api(url)
        r = api.jellyfin(body)
        if api.setup_token:
            self._d.setup_tokens[url.rstrip("/")] = api.setup_token
        return self._clean(r)

    def server_password(self, url: str, password: str = "", skip: bool = False) -> dict:
        self._guard()
        api = self._d.server_api(url)
        r = api.password(password or "", device_name(), skip=bool(skip))
        if api.setup_token:
            self._d.setup_tokens[url.rstrip("/")] = api.setup_token
        token = ((r.get("device") or {}).get("token") or "") if r.get("ok") else ""
        if token:
            self._d.save_server_token(url, str(token))
        return self._clean(r)

    def server_discord(self, url: str, form: dict | None = None, skip: bool = False) -> dict:
        self._guard()
        form = form or {}
        body = {"skip": True} if skip else {k: str(form.get(k) or "") for k in ("token", "guild_id", "admins") if form.get(k)}
        api = self._d.server_api(url)
        r = api.discord(body)
        if api.setup_token:
            self._d.setup_tokens[url.rstrip("/")] = api.setup_token
        return self._clean(r)

    def server_finish(self, url: str, path: str = "/") -> dict:
        """Close setup and open the server here, signed in (at ``path``, a console page:
        "/discord" when the person chose Set up your Discord bot: the console walks them through it)."""
        self._guard()
        d, url = self._d, url.rstrip("/")
        api = d.server_api(url)
        r = api.finish(device_name())
        if not r.get("ok"):
            return self._clean(r)
        token = r.get("token") or (r.get("device") or {}).get("token")
        if token and not api.token:
            d.save_server_token(url, str(token))
        d.setup_tokens.pop(url, None)
        return self._use_server(url, path if path in Desktop.CONSOLE_PATHS else "/")

    # -- the Discord bot on a server, over the app's token ---------------------------------
    def server_discord_config(self) -> dict:
        """Where the Discord bot stands, for Settings → Discord bot: the server's, or the
        Marquee running on this PC ({"ok": False, "running": False} when it isn't)."""
        self._guard()
        d = self._d
        if d.prefs.get("mode") == "local":
            if not d.local.running:
                return {"ok": False, "running": False}
            from servers import ServerAPI

            api = ServerAPI(d.local.url, token=d.local.app_token(), agent=f"MarqueeDesktop/{app_version()}")
            return self._clean(api.discord_config())
        url = d.prefs.get("remote_url") or ""
        return self._clean(d.server_api(url).discord_config()) if url else {"ok": False}

    def server_discord_save(self, form: dict) -> dict:
        self._guard()
        url = self._d.prefs.get("remote_url") or ""
        form = form or {}
        body: dict = {}
        if form.get("clear_token"):
            body["clear_token"] = True
        elif form.get("token"):
            body["token"] = str(form["token"])
        if "guild_id" in form:
            body["guild_id"] = str(form.get("guild_id") or "")
        return self._clean(self._d.server_api(url).save_discord(body))

    def forget_server(self) -> dict:
        """Revoke this app's token on the server it opens, and forget it here."""
        self._guard()
        d = self._d
        url = d.prefs.get("remote_url") or ""
        if url and d.server_api(url).token:
            d.server_api(url).forget_device()
            d.save_server_token(url, "")
        return {"ok": True}

    def open_current(self, path: str = "/") -> dict:
        """'Open Marquee' on the settings page: back to whatever is set up,
        optionally at one of the console's pages (``Desktop.CONSOLE_PATHS``)."""
        self._guard()
        d = self._d
        path = path if path in Desktop.CONSOLE_PATHS else "/"
        d.status = {"phase": "starting", "title": "", "message": ""}  # before the thread, so a poll never sees the old error
        if d.prefs.get("mode") == "remote" and d.prefs.get("remote_url"):
            threading.Thread(target=d.connect_saved_remote, args=(path,), daemon=True).start()
            return {"ok": True, "starting": True}
        if d.prefs.get("mode") == "local":
            if d.local.running:
                d.show_local(path)
                return {"ok": True}
            threading.Thread(target=d.open_local, kwargs={"path": path}, daemon=True).start()
            return {"ok": True, "starting": True}
        return {"ok": False}

    def set_start_with_windows(self, on: bool) -> bool:
        self._guard()
        set_start_with_windows(bool(on))
        self._d._refresh_tray()
        return start_with_windows()

    def open_notices(self) -> dict:
        """The third-party notices and licence texts that ship with the app (a folder)."""
        self._guard()
        folder = ROOT / "licenses"
        if folder.is_dir():
            os.startfile(str(folder))  # noqa: S606 - our own folder, opened in Explorer
            return {"ok": True}
        webbrowser.open(NOTICES_URL)   # running from source: the repository's copy
        return {"ok": True}

    def open_link(self, url: str) -> dict:
        """An outside page (Jellyfin's API keys, Discord's developer portal, Tailscale)
        in the system browser. Never a Marquee console: that opens only in this window."""
        self._guard()
        if not normalize_url(url):
            return {"ok": False}
        if self._d.is_marquee_address(url):
            log.info("Not opening %s in the browser: it's a Marquee address", urlparse(url).netloc)
            return {"ok": False, "error": "Marquee opens in this window, not in a browser."}
        webbrowser.open(url)
        return {"ok": True}

    # -- remote access (setup page only) -------------------------------------------
    def remote_status(self) -> dict:
        self._guard()
        return self._d.remote.status()

    def set_password(self, password: str) -> dict:
        self._guard()
        return self._d.remote.set_password(password)

    def cloudflare_on(self, token_text: str = "", hostname: str = "") -> dict:
        self._guard()
        return self._d.remote.cloudflare_on(token_text, hostname)

    def cloudflare_off(self, forget: bool = False) -> dict:
        self._guard()
        return self._d.remote.cloudflare_off(bool(forget))

    def tailscale_on(self) -> dict:
        self._guard()
        return self._d.remote.tailscale_on()

    def tailscale_off(self) -> dict:
        self._guard()
        return self._d.remote.tailscale_off()

    def copy_text(self, text: str) -> bool:
        """Clipboard from the setup page (WebView2 blocks navigator.clipboard on http://127.0.0.1 pages)."""
        self._guard()
        try:
            subprocess.run(["clip.exe"], input=str(text)[:2000].encode("utf-16-le"), creationflags=0x08000000,
                           check=False, timeout=5)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    def open_data_folder(self) -> None:
        self._guard()
        DATA.mkdir(parents=True, exist_ok=True)
        os.startfile(str(DATA))

    def open_log(self) -> None:
        self._guard()
        os.startfile(str(LOG_DIR / "marquee.log"))

    def log_tail(self, lines: int = 6) -> list[str]:
        """The last lines of the log, for the starting and error screens."""
        self._guard()
        n = max(1, min(int(lines or 6), 40))
        try:
            with open(LOG_DIR / "marquee.log", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 16384))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            return []
        return [ln[:240] for ln in text.splitlines()[1:] if ln.strip()][-n:]

    # -- updates (setup page only) ----------------------------------------------------
    def update_status(self) -> dict:
        self._guard()
        return self._d.updater.status()

    def check_updates(self) -> dict:
        self._guard()
        res = self._d.updater.check(manual=True)
        self._d._refresh_tray()
        return res

    def install_update(self) -> dict:
        """The person confirmed on the Updates screen: download, check, run Setup."""
        self._guard()
        return self._d.updater.install()

    def cancel_update(self) -> dict:
        self._guard()
        return self._d.updater.cancel()

    def dismiss_update(self) -> dict:
        self._guard()
        res = self._d.updater.dismiss()
        self._d._refresh_tray()
        return res

    def download_update_in_browser(self) -> dict:
        self._guard()
        p = self._d.updater.pending()
        page = (p or {}).get("page") or ""
        if page.startswith("https://github.com/"):
            webbrowser.open(page)
            return {"ok": True}
        return {"ok": False, "error": "There's no newer version to download."}

    def quit(self) -> None:
        self._guard()
        self._d.quit()


# ------------------------------------------------------------------ main
def _already_running() -> bool:
    """True if another Marquee.exe is open; it is asked to show its window."""
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = wintypes.HANDLE
    _already_running.handle = k32.CreateMutexW(None, False, MUTEX_NAME)  # kept for the process lifetime
    if k32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
        return False
    k32.OpenEventW.restype = wintypes.HANDLE
    ev = k32.OpenEventW(0x0002, False, SHOW_EVENT)  # EVENT_MODIFY_STATE
    if ev:
        k32.SetEvent(ev)
        k32.CloseHandle(ev)
    return True


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if _already_running():
        return 0
    try:  # sharp text on high-DPI screens, and our own taskbar button
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Marquee.Desktop")
    except Exception:
        pass
    path = setup_logging()
    log.info("Marquee Desktop %s starting (data in %s, log %s)", app_version(), DATA, path)
    Desktop(background="--background" in argv, updated="--updated" in argv).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
