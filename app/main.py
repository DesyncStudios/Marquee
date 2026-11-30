"""Application entrypoint.

A single process runs everything: FastAPI (via uvicorn) serves the dashboard and
API, and its lifespan boots the Discord bot and the panel scheduler as asyncio
tasks on the same event loop. They share one :class:`AppState`.

Run locally with ``python -m app.main`` (reads ``.env`` if present).
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from .config import load_config
from .db import Database
from .jellyfin.client import JellyfinClient
from .state import AppState
from .web import app_only
from .web import auth as authmod
from .web.api import router as api_router

log = logging.getLogger("marquee")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "web", "static")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s  %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Quiet the noisier third-party loggers.
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # Capture recent logs for the Settings → Logs viewer.
    from .logbuffer import install as install_logbuffer
    install_logbuffer()


def _lan_addresses() -> list[str]:
    """This machine's own network addresses that a browser could open.

    In Docker's default bridge network the container only has a 172.x address
    the rest of the network can't reach, so those are left out; with host or
    macvlan networking (Unraid's br0, for example) the real address shows.
    """
    import ipaddress
    import socket

    from .config import in_docker

    found: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))  # no packet is sent; this only picks the outgoing interface
            found.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    out = []
    for a in found:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.is_loopback or not ip.is_private:
            continue
        if in_docker() and ip in ipaddress.ip_network("172.16.0.0/12"):
            continue
        out.append(a)
    return out


def _announce_address(state) -> None:
    """One clear log line with the address to open, set up or not."""
    port = state.config.web_port
    host = (state.config.web_host or "").strip()
    addrs = ["127.0.0.1"] if host in ("127.0.0.1", "localhost", "::1") else _lan_addresses()
    where = " or ".join(f"http://{a}:{port}" for a in addrs) if addrs else \
        f"http://<this server's address>:{port} (the port you gave Marquee; {port} unless you changed it)"
    if not state.setup_done:
        bar = "=" * 72
        log.warning(bar)
        log.warning("Marquee isn't set up yet. Open the Marquee app on a computer on your network and pick "
                    "this server (%s) to set it up.", where)
        log.warning(bar)
    else:
        log.info("Marquee is ready at %s", where)


async def _refresh_server_name(state) -> None:
    """Remember Jellyfin's server name for /api/identity (from its public info, no key needed)."""
    jf = state.jellyfin
    if jf is None or not jf.internal_url:
        return
    try:
        info = await asyncio.wait_for(jf.get_system_info(), timeout=8)
    except Exception:  # noqa: BLE001 - Jellyfin may simply be down
        return
    await state.set_server_name(str((info or {}).get("ServerName") or ""))


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    configure_logging(config.log_level)
    log.info("Starting Marquee — config dir=%s web=%s:%s", config.config_dir, config.web_host, config.web_port)

    db = Database(config.db_path)
    await db.connect()
    try:  # one-time: saved Discord templates move to the new look (backed up first)
        from .render.restyle import apply_once
        await apply_once(db)
    except Exception as exc:  # noqa: BLE001 - never block start-up over templates
        log.warning("Template restyle skipped: %s", exc)

    state = AppState(config, db)
    db.secret_codec = state.secret_codec()   # webhook addresses: DPAPI-encrypted on this PC
    if db.secret_codec:
        await db.recode_webhook_urls()
    state.jellyfin = JellyfinClient()
    from .seerr import SeerrClient
    state.seerr = SeerrClient()
    await state.load_settings()  # seeds + applies Jellyfin config to the client
    await state.load_auth()      # optional password gate + session secret
    await state.load_discord()   # bot token + server saved in Settings (a container variable wins)
    await state.load_setup()     # first-run setup: done, or still open
    await state.load_identity()  # instance id + server name for /api/identity
    app.state.marquee = state

    from .stats.library_sync import LibrarySync
    from .stats.recorder import HistoryRecorder

    from .webhooks import WebhookManager

    state.webhooks = WebhookManager(state)
    state.webhooks.start()
    # Sonarr & Radarr: "New on the server" posts (does nothing until they're set up in Settings).
    from .arr.arrivals import ArrivalsPoller

    state.arrivals = ArrivalsPoller(state)
    state.arrivals.start()
    # Update notices: GitHub's latest release, once at start and once a day (Settings can turn it off).
    from .updates import UpdateChecker

    state.updates = UpdateChecker(state)
    state.updates.start()
    state.recorder = HistoryRecorder(state)
    state.recorder.start()
    state.library_sync = LibrarySync(state)
    state.library_sync.start()

    from .stats.backup_task import BackupTask

    state.backup = BackupTask(state)
    state.backup.start()

    # Drive & RAID health (reads /sys; harmless when there are no arrays).
    from .stats.health import HealthMonitor

    state.health = HealthMonitor(state)
    state.health.start()

    # Live sessions: one Jellyfin websocket feeding the recorder, the panels
    # and the dashboard. Falls back to polling on its own if it can't connect.
    from .jellyfin.live import LiveSessions
    from .render.context import invalidate

    state.live = LiveSessions(state)
    state.jellyfin.live = state.live

    def _on_playback_change() -> None:
        invalidate(state)  # next panel/preview build sees the new sessions
        if state.recorder is not None:
            state.recorder.kick()
        if state.scheduler is not None:
            state.scheduler.kick_now_playing()
        poster = getattr(state, "shared_poster", None)
        if poster is not None:
            poster.kick()  # the shared Discord bot: push only on a real change

    state.live.on_major_change(_on_playback_change)
    if state.settings.live_sessions:
        state.live.start()

    # The Discord bot: starts now if a token is set (container variable or Settings),
    # and Settings can start, stop or restart it later without a restart.
    await _start_shared_discord(state)   # first: one bot at a time (the shared one may be in use)
    await state.bot_runner.apply()
    if not state.discord_token:
        log.info("No Discord bot token yet. The console runs; add the bot in Settings, Discord bot.")
    state.spawn(_refresh_server_name(state), "marquee-server-name")
    # A real Jellyfin API key, never a user's sign-in token (app/jellyfin/credential.py).
    from .jellyfin import credential

    state.spawn(credential.check_soon(state, credential.START_DELAYS), "marquee-jellyfin-key")
    from .alerts import AlertFeed  # the desktop app's tray feed (GET /api/alerts)

    state.alerts = AlertFeed(state)
    state.alerts.start()
    _announce_address(state)

    try:
        yield
    finally:
        log.info("Shutting down Marquee…")
        if state.alerts is not None:
            await state.alerts.stop()
        if getattr(state, "shared_poster", None) is not None:
            await state.shared_poster.stop()
        relay = getattr(getattr(state, "shared_discord", None), "relay", None)
        if relay is not None and hasattr(relay, "stop"):
            await relay.stop()
        if state.live is not None:
            await state.live.stop()
        if state.health is not None:
            await state.health.stop()
        if state.library_sync is not None:
            await state.library_sync.stop()
        if state.recorder is not None:
            await state.recorder.stop()
        if getattr(state, "arrivals", None) is not None:
            await state.arrivals.stop()
        if getattr(state, "updates", None) is not None:
            await state.updates.stop()
        if state.webhooks is not None:
            await state.webhooks.stop()
        if state.backup is not None:
            await state.backup.stop()
        await state.bot_runner.stop()  # panel scheduler + bot
        await state.jellyfin.close()
        if state.seerr is not None:
            await state.seerr.close()
        await db.close()


class NoCacheStatic(StaticFiles):
    """Static files: versioned URLs cache hard, everything else revalidates.

    index.html references every asset as ``…?v=N`` and N is bumped on each
    deploy, so a ``?v=`` URL never changes content — it can be cached for a
    year and skip the revalidation round trip (through the auth gate) that
    used to sit in front of first paint. Unversioned requests keep
    ``no-cache`` so a redeploy is never served stale.
    """

    async def get_response(self, path, scope):
        # The console's own HTML files open only in the Marquee apps (app_only.py).
        if path.lstrip("/") in ("index.html", "setup.html"):
            from starlette.datastructures import Headers

            if not app_only.is_app(Headers(scope=scope)):
                return app_only.get_app_response(STATIC_DIR)
        response = await super().get_response(path, scope)
        query = scope.get("query_string", b"") or b""
        if response.status_code == 200 and b"v=" in query:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


# /api/identity and GET /api/setup answer without a session: they carry no
# secrets (see docs/setup-api.md). The setup POSTs are guarded on their own.
# The "Marquee opens in its app" page (get-app.html) may use mix.css, its own
# get-app.* files, the logo and the fonts, so those load before sign-in too.
_OPEN_EXACT = {"/login", "/sw.js", "/favicon.ico", "/api/health", "/api/healthz",
               "/api/identity", "/api/setup", "/static/mix.css"}
_OPEN_PREFIX = ("/api/auth/", "/static/favicon", "/static/img/", "/static/fonts/", "/static/get-app")

# The sign-in page, in the app's look (Graphite). It loads before sign-in, so it
# only uses what the gate leaves open: the fonts and the logo files.
LOGIN_HTML = """<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark"><meta name="theme-color" content="#0B0C0F">
<title>Marquee · Sign in</title>
<link rel="icon" type="image/svg+xml" href="/static/favicon.svg?v=62"><link rel="apple-touch-icon" href="/static/img/apple-touch-icon.png?v=62">
<style>
  @font-face{font-family:Geist;font-weight:400 700;font-display:swap;src:url('/static/fonts/geist-latin.woff2') format('woff2')}
  :root{--ground:#0B0C0F;--surface:#121419;--raised:#181B21;--line:#23262E;--control:#666D7D;--ink:#ECEEF2;
    --muted:#A3A8B4;--subtle:#868C99;--signal:#3FD0FF;--crit:#FF6B7A}
  *{box-sizing:border-box}
  html,body{height:100%;margin:0}
  body{display:flex;align-items:center;justify-content:center;padding:24px 16px;background:var(--ground);color:var(--ink);
    font:15px/1.5 Geist,"Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
  .card{width:360px;max-width:100%;background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:32px 28px 28px}
  .brand{display:flex;align-items:center;gap:12px;margin-bottom:28px}
  .brand img{width:36px;height:36px;border-radius:9px}
  .brand img.wm{width:auto;height:20px;border-radius:0}
  h1{font-size:20px;font-weight:600;letter-spacing:-.01em;margin:0 0 4px}
  .sub{color:var(--muted);margin:0 0 24px}
  label{display:block;font-size:13px;font-weight:500;color:var(--muted);margin-bottom:6px}
  input{width:100%;background:var(--ground);border:1px solid var(--line);color:var(--ink);border-radius:8px;
    padding:11px 12px;font:inherit;outline:none}
  input:hover{border-color:var(--control)}
  input:focus-visible{border-color:var(--signal);box-shadow:0 0 0 3px rgba(63,208,255,.18)}
  button{width:100%;margin-top:16px;border:0;border-radius:8px;padding:11px;font:inherit;font-weight:600;cursor:pointer;
    color:var(--ground);background:var(--ink)}
  button:hover{background:#fff}
  button:focus-visible{outline:2px solid var(--signal);outline-offset:2px}
  button:disabled{opacity:.6;cursor:default}
  .err{color:var(--crit);font-size:13px;margin-top:12px;min-height:20px}
</style></head><body>
<form class="card" id="f">
  <div class="brand"><img src="/static/img/marquee.svg?v=62" alt=""><img class="wm" src="/static/img/marquee-wordmark-white.svg?v=62" alt="Marquee"></div>
  <h1>Sign in</h1>
  <p class="sub">Enter Marquee's password (Settings, Connection, Login &amp; security).</p>
  <label for="p">Password</label>
  <input id="p" type="password" autocomplete="current-password" autofocus required>
  <button type="submit" id="b">Sign in</button>
  <div class="err" id="e" role="alert"></div>
</form>
<script>
  const f=document.getElementById('f'),p=document.getElementById('p'),e=document.getElementById('e'),b=document.getElementById('b');
  const next=(()=>{const n=new URLSearchParams(location.search).get('next')||'/';return n.startsWith('/')&&!n.startsWith('//')?n:'/';})();
  f.addEventListener('submit',async(ev)=>{ev.preventDefault();e.textContent='';b.disabled=true;
    try{const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:p.value})});
      if(r.ok){location.href=next;return;}
      let m="That password isn't right.";try{const j=await r.json();if(j&&j.detail&&r.status!==401)m=j.detail;}catch(x){}
      e.textContent=m;p.select();
    }catch(x){e.textContent="Marquee isn't answering. Check that it is running.";}
    b.disabled=false;});
</script></body></html>"""


async def _start_shared_discord(state) -> None:
    """The shared Marquee bot (development only since 1.0.0): connect if linked, and post on change."""
    from .discord_relay import RelayClient, make_relay
    from .discord_shared import SharedDiscord

    relay = make_relay(state)
    state.shared_discord = SharedDiscord(state, relay)
    await state.shared_discord.load()
    if not isinstance(relay, RelayClient):
        return
    from .alerts import push
    from .discord_shared_post import SharedPoster

    relay.on_notice = lambda level, text: push(state, level, "Discord", text, "/discord", "discord")
    state.shared_poster = SharedPoster(state, state.shared_discord, relay)
    await relay.start()
    state.shared_poster.start()


def create_app() -> FastAPI:
    # FastAPI's own API pages are off: /docs is the console's Help page (a page
    # route below), and the default Swagger page would take that URL first.
    app = FastAPI(title="Marquee", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Compress API payloads/HTML without touching already-compressed images.
    app.add_middleware(GZipMiddleware, minimum_size=1200)

    @app.middleware("http")
    async def auth_gate(request, call_next):
        state = getattr(request.app.state, "marquee", None)
        # No password configured => open (LAN behaviour, unchanged).
        if state is None or not getattr(state, "auth_hash", None):
            return await call_next(request)
        path = request.url.path
        if path in _OPEN_EXACT or any(path.startswith(p) for p in _OPEN_PREFIX):
            return await call_next(request)
        token = request.cookies.get(authmod.COOKIE_NAME)
        if token and authmod.check_token(state.auth_secret, token):
            return await call_next(request)
        from .web.device_api import bearer

        api_tok = bearer(request)  # Authorization: Bearer <token> (apps) or x-api-token (scripts)
        if api_tok:
            try:
                token_ok = bool(await state.db.api_key_valid(api_tok))
            except Exception:  # noqa: BLE001 - a database hiccup reads as "not signed in"
                token_ok = False
            # Outside the try: an error in the route itself must stay that error,
            # not turn into "auth required" (the app would ask to sign in again).
            if token_ok:
                return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "auth required"}, status_code=401)
        if path != "/" and request.method == "GET" and not path.startswith("/static/"):
            from urllib.parse import quote

            return RedirectResponse("/login?next=" + quote(path, safe="/"), status_code=302)
        return RedirectResponse("/login", status_code=302)

    # Registered after auth_gate, so it wraps it: every response, the 401s and
    # login redirects included, gets the headers.
    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")  # no framing: blocks clickjacking of the admin UI
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    app.include_router(api_router)
    app.mount("/static", NoCacheStatic(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index(request: Request):
        # Console pages open only in the Marquee apps; a browser gets "get the app".
        if not app_only.is_app(request.headers):
            return app_only.get_app_response(STATIC_DIR)
        # A fresh Marquee has nothing to show yet: the first-run setup comes first.
        state = getattr(request.app.state, "marquee", None)
        if state is not None and not state.setup_done:
            return RedirectResponse("/setup", status_code=302, headers=app_only.VARY)
        # Always revalidate the page itself: it's what carries the new ?v=N, and
        # a heuristically-cached old copy paired with new JS broke init.
        return FileResponse(os.path.join(STATIC_DIR, "index.html"),
                            headers={"Cache-Control": "no-cache", **app_only.VARY})

    @app.get("/setup", include_in_schema=False)
    async def setup_page(request: Request):
        if not app_only.is_app(request.headers):
            return app_only.get_app_response(STATIC_DIR)
        state = getattr(request.app.state, "marquee", None)
        if state is None or state.setup_done:
            return RedirectResponse("/", status_code=302, headers=app_only.VARY)
        page = os.path.join(STATIC_DIR, "setup.html")
        if not os.path.exists(page):  # pragma: no cover - the page ships with the app
            return HTMLResponse("<p>Marquee setup: use the setup API (docs/setup-api.md).</p>")
        return FileResponse(page, headers={"Cache-Control": "no-cache", **app_only.VARY})

    # Every page has its own URL (Back and shared links work); the page script
    # reads the path and opens that view. Kept in step with MX_PATHS in mix.js.
    for page in ("/live", "/activity", "/libraries", "/users", "/statistics", "/seerr",
                 "/discord", "/arrivals", "/broadcast", "/settings", "/docs", "/about"):
        app.add_api_route(page, index, methods=["GET"], include_in_schema=False)
    for kind in ("item", "user", "library", "ip"):
        app.add_api_route(f"/{kind}/{{ident:path}}", index, methods=["GET"], include_in_schema=False)

    @app.get("/login")
    async def login_page(request: Request):
        if not app_only.is_app(request.headers):
            return app_only.get_app_response(STATIC_DIR)
        state = getattr(request.app.state, "marquee", None)
        if state is None or not getattr(state, "auth_hash", None):
            return RedirectResponse("/", status_code=302, headers=app_only.VARY)
        token = request.cookies.get(authmod.COOKIE_NAME)
        if token and authmod.check_token(state.auth_secret, token):
            return RedirectResponse("/", status_code=302, headers=app_only.VARY)
        return HTMLResponse(LOGIN_HTML, headers=app_only.VARY)

    # The home-screen web app is gone (the console lives in the Marquee apps).
    # /sw.js stays served: copies installed earlier fetch it and remove themselves.

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon_ico() -> FileResponse:
        # Browsers ask for /favicon.ico on their own; it used to 404.
        return FileResponse(os.path.join(STATIC_DIR, "img", "favicon.ico"), media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/sw.js")
    async def service_worker() -> FileResponse:
        return FileResponse(os.path.join(STATIC_DIR, "sw.js"), media_type="text/javascript",
                            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    return app


app = create_app()


def main() -> None:
    import uvicorn

    config = load_config()
    configure_logging(config.log_level)
    uvicorn.run(
        "app.main:app",
        host=config.web_host,
        port=config.web_port,
        log_level=config.log_level.lower(),
    )


if __name__ == "__main__":
    main()
