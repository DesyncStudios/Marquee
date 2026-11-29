"""The console in the app's own window, from the app's own copy.

The window never loads a Marquee server's pages. This loopback server shows the
console's files bundled with the app (app/web/static, the same version as the
app) and passes the console's /api/* requests on to the Marquee the app is
connected to: a server on the network, or the one running inside the app. Each
request goes with the app's own token as ``Authorization: Bearer`` and the app's
user agent. The token never reaches the page, and no server cookie is used.

The console's relative URLs work unchanged. Its log-in, setup and sign-out paths
are answered here, by the app's own screens:
- ``/login`` (the console goes there on a 401 and after Sign out) and ``/setup``
  send the window to the app's sign-in or setup screens;
- ``POST /api/auth/logout`` signs the app out (its token is revoked on the server).

The origin is private to the window: every request must carry a per-run secret
cookie that only the window gets (through ``/__enter``), the Host must be this
origin, and a cross-site Origin is refused. So another program on this PC, or a
web page in a browser, can't borrow the app's token through it.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import socket
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse

log = logging.getLogger("marquee.desktop")

COOKIE = "mq_app"
# The console's pages (kept in step with app/main.py and MX_PATHS in mix.js).
PAGES = ("/", "/live", "/activity", "/libraries", "/users", "/statistics", "/seerr", "/discord", "/broadcast",
         "/settings", "/docs", "/about")
DETAIL = ("/item/", "/user/", "/library/", "/ip/")
# Not passed on to the server: hop-by-hop headers, and the page's own cookie, origin and host.
DROP_REQUEST = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
                "transfer-encoding", "upgrade", "host", "cookie", "authorization", "x-api-token", "origin", "referer",
                "user-agent"}
# Not passed back to the page: hop-by-hop headers, and the server's cookies.
DROP_RESPONSE = {"connection", "keep-alive", "transfer-encoding", "set-cookie", "trailer", "upgrade"}


class Events:
    """What the proxy asks of the app (the Desktop implements these)."""

    def proxy_signin(self) -> str:          # where the window goes to sign in again
        return "/"

    def proxy_setup(self) -> str:           # where the window goes when the server needs its setup
        return "/"

    def proxy_signed_out(self) -> None:     # Sign out in the console: forget this server's token
        pass

    def proxy_unauthorized(self) -> None:   # the server refused the app's token (revoked)
        pass

    def proxy_token_ok(self) -> bool:       # one check of the token after a 401 (an older server's errors look like one)
        return False

    def proxy_password_set(self, password: str) -> None:  # a password was just turned on from the console
        pass

    def proxy_local_token(self, refresh: bool = False) -> str:  # this PC's own Marquee, when it has a password
        return ""


class ConsoleProxy:
    def __init__(self, static_dir: Path, agent: str, events: Events | None = None) -> None:
        self.static_dir = Path(static_dir)
        self.agent = agent
        self.events = events or Events()
        self.secret = secrets.token_urlsafe(32)
        self.port = 0
        self.server = None
        self.target = ""        # the Marquee that /api goes to
        self.token = ""         # the app's token for it ("" when it has no password)
        self.local = False      # the Marquee running inside this app
        self._client = None

    # -- where it points ------------------------------------------------------------
    def point_at(self, base: str, token: str = "", local: bool = False) -> None:
        self.target, self.token, self.local = base.rstrip("/"), token or "", local

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def entry_url(self, path: str = "/") -> str:
        """Where the window opens the console: it picks up the secret cookie on the way."""
        path = path if path.startswith("/") and not path.startswith("//") else "/"
        return f"{self.origin}/__enter?k={quote(self.secret, safe='')}&next={quote(path, safe='/')}"

    def owns(self, url: str) -> bool:
        return bool(self.port) and (url or "").startswith(self.origin + "/")

    # -- the web app ------------------------------------------------------------------
    def asgi(self):
        from starlette.applications import Starlette
        from starlette.middleware import Middleware
        from starlette.routing import Mount, Route

        static = _Revalidate(directory=str(self.static_dir))
        routes = [Route("/__enter", self._enter)]
        routes += [Route(p, self._page) for p in PAGES]
        routes += [Route(p + "{rest:path}", self._page) for p in DETAIL]
        routes += [
            Route("/login", self._login), Route("/setup", self._setup),
            Route("/favicon.ico", self._favicon), Route("/sw.js", self._sw),
            Route("/api/auth/logout", self._logout, methods=["POST"]),
            Route("/api/{rest:path}", self._api, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]),
            Mount("/static", static),
        ]
        return Starlette(routes=routes, middleware=[Middleware(_Guard, proxy=self)])

    async def _enter(self, request):
        from starlette.responses import PlainTextResponse, RedirectResponse

        if not hmac.compare_digest(request.query_params.get("k", ""), self.secret):
            return PlainTextResponse("Open Marquee from its app.", status_code=403)
        nxt = request.query_params.get("next") or "/"
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = "/"
        r = RedirectResponse(nxt, status_code=302)
        r.set_cookie(COOKIE, self.secret, httponly=True, samesite="strict", path="/")
        return r

    async def _page(self, _request):
        from starlette.responses import FileResponse

        return FileResponse(self.static_dir / "index.html", headers={"Cache-Control": "no-store"})

    async def _favicon(self, _request):
        from starlette.responses import FileResponse

        return FileResponse(self.static_dir / "img" / "favicon.ico", media_type="image/x-icon")

    async def _sw(self, _request):
        from starlette.responses import FileResponse

        # Old copies of the console installed a service worker; this one removes itself.
        return FileResponse(self.static_dir / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    async def _login(self, _request):
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import RedirectResponse

        if self.local:   # the app is always signed in to the Marquee it runs itself
            return RedirectResponse("/", status_code=302)
        return RedirectResponse(await run_in_threadpool(self.events.proxy_signin), status_code=302)

    async def _setup(self, _request):
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import RedirectResponse

        return RedirectResponse(await run_in_threadpool(self.events.proxy_setup), status_code=302)

    async def _logout(self, _request):
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import JSONResponse

        if not self.local:
            await run_in_threadpool(self.events.proxy_signed_out)
        return JSONResponse({"ok": True})

    def _client_now(self):
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=False, trust_env=False,
                                             timeout=httpx.Timeout(connect=10.0, read=None, write=None, pool=None))
        return self._client

    async def _api(self, request):
        import httpx
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import JSONResponse, StreamingResponse

        path = request.url.path
        if path.startswith("/api/auth/desktop"):   # the old cookie hand-off: never in the window
            return JSONResponse({"detail": "Not here"}, status_code=404)
        target, token, local = self.target, self.token, self.local
        if not target:
            return JSONResponse({"detail": "Marquee isn't connected.", "code": "not_connected"}, status_code=503)
        if local and not token:
            token = self.token = await run_in_threadpool(self.events.proxy_local_token, False)
        url = target + path + (("?" + request.url.query) if request.url.query else "")
        headers = [(k, v) for k, v in request.headers.items() if k.lower() not in DROP_REQUEST]
        page_agent = request.headers.get("user-agent") or ""
        headers.append(("user-agent", page_agent if "MarqueeDesktop/" in page_agent else f"{page_agent} {self.agent}".strip()))
        if token:
            headers.append(("authorization", f"Bearer {token}"))
        # Turning a password on from the console's Settings gives the app no token: the
        # app makes its own with that same password right after (held for that call only).
        password_on = request.method == "POST" and path == "/api/auth/password" and not local and not token
        if request.method in ("GET", "HEAD"):
            body = None
        elif password_on:
            body = await request.body()
        else:
            body = request.stream()
        client = self._client_now()
        try:
            upstream = await client.send(client.build_request(request.method, url, headers=headers, content=body),
                                         stream=True)
        except httpx.HTTPError as exc:
            log.info("Console proxy: %s %s didn't go through: %s", request.method, path, exc.__class__.__name__)
            return JSONResponse({"detail": "Marquee isn't answering right now.", "code": "unreachable"}, status_code=502)
        if password_on and upstream.status_code == 200:
            new_password = _json_field(body, "new_password")
            if new_password:
                await run_in_threadpool(self.events.proxy_password_set, new_password)
        if upstream.status_code == 401 and not path.startswith("/api/auth/"):
            if local:   # a password was set since: get a token for next time
                self.token = ""
            elif token:
                # Servers before the 1.0 release answered some errors with 401 for token callers.
                # One check tells a real sign-out from that: a token that still works stays.
                if await run_in_threadpool(self.events.proxy_token_ok):
                    await upstream.aclose()
                    log.info("Console proxy: %s %s answered 401, but the app's token still works", request.method, path)
                    return JSONResponse({"detail": "The server had a problem with that. Try again.", "code": "server_error"},
                                        status_code=502)
                await run_in_threadpool(self.events.proxy_unauthorized)
        out = []
        for k, v in upstream.headers.multi_items():
            lk = k.lower()
            if lk in DROP_RESPONSE:
                continue
            if lk == "location":
                v = self._relative(v)
            out.append((lk.encode("latin-1"), v.encode("latin-1")))

        async def body_stream():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()

        resp = StreamingResponse(body_stream(), status_code=upstream.status_code)
        resp.raw_headers = out
        return resp

    def _relative(self, location: str) -> str:
        """A redirect to the server itself stays in the window (made relative); anything else is left alone."""
        u, t = urlparse(location), urlparse(self.target)
        if u.scheme and u.netloc == t.netloc:
            return (u.path or "/") + (("?" + u.query) if u.query else "")
        return location

    # -- running it -----------------------------------------------------------------
    def start(self) -> None:
        import uvicorn

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(self.asgi(), host="127.0.0.1", port=self.port, log_config=None,
                                                    access_log=False, lifespan="off"))
        httpx_log = logging.getLogger("httpx")
        if not any(isinstance(f, _NotProxyTraffic) for f in httpx_log.filters):
            httpx_log.addFilter(_NotProxyTraffic())

        def serve() -> None:
            loop = asyncio.new_event_loop()
            loop.set_exception_handler(_quiet_resets)
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.server.serve())
            finally:
                loop.close()

        threading.Thread(target=serve, name=THREAD, daemon=True).start()
        end = time.monotonic() + 10
        while not self.server.started and time.monotonic() < end:
            time.sleep(0.02)

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True


THREAD = "marquee-console"


def _quiet_resets(loop, context) -> None:
    """The window drops connections all the time (a page change ends the live stream);
    Windows' event loop reported each as an error with a traceback. A debug line now."""
    exc = context.get("exception")
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        log.debug("Console proxy: a connection was dropped (%s)", exc.__class__.__name__)
        return
    loop.default_exception_handler(context)


class _NotProxyTraffic(logging.Filter):
    """httpx logs every request at INFO. The console's own calls (every poster, every
    refresh) would bury the log, so the proxy's routine lines stay out of it."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.threadName == THREAD and record.levelno <= logging.INFO)


def _json_field(body: bytes, name: str) -> str:
    import json

    try:
        value = json.loads(body or b"{}").get(name)
    except (ValueError, AttributeError):
        return ""
    return value if isinstance(value, str) else ""


class _Revalidate:
    """The bundled files, always revalidated (cheap on loopback): a new app version
    may ship a file under an old ?v=, and the window's cache outlives the app."""

    def __init__(self, directory: str) -> None:
        from starlette.staticfiles import StaticFiles

        self.files = StaticFiles(directory=directory)

    async def __call__(self, scope, receive, send):
        async def send_no_cache(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message = {**message, "headers": headers + [(b"cache-control", b"no-cache")]}
            await send(message)

        await self.files(scope, receive, send_no_cache)


class _Guard:
    """Only the app's window gets in: the right Host, no cross-site Origin, the secret cookie."""

    def __init__(self, app, proxy: ConsoleProxy) -> None:
        self.app, self.proxy = app, proxy

    async def __call__(self, scope, receive, send):
        from starlette.requests import Request
        from starlette.responses import PlainTextResponse

        if scope["type"] != "http":
            if scope["type"] == "lifespan":
                return await self.app(scope, receive, send)
            return   # no websockets here
        req = Request(scope)
        p = self.proxy
        problem = ""
        if req.headers.get("host", "") != f"127.0.0.1:{p.port}":
            problem = "wrong host"
        elif req.headers.get("origin") not in (None, p.origin):
            problem = "cross-site"
        elif scope["path"] != "/__enter" and not hmac.compare_digest(req.cookies.get(COOKIE, ""), p.secret):
            problem = "no app cookie"
        if problem:
            log.info("Console proxy refused %s %s (%s)", scope.get("method"), scope["path"], problem)
            return await PlainTextResponse("Open Marquee from its app.", status_code=403)(scope, receive, send)
        await self.app(scope, receive, send)
