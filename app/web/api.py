"""REST API backing the web dashboard.

All routes live under ``/api``. The shared :class:`AppState` is read from
``request.app.state.marquee``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ValidationError

from . import auth as authmod
from ..jellyfin.client import JellyfinClient, JellyfinError
from ..jellyfin.mappers import map_session
from ..models import PANEL_TYPES, EmbedSpec, Settings, default_spec
from ..render.context import build_context
from ..render.embed import render_embed
from ..render.tokens import TOKEN_CATALOG
from ..state import AppState

log = logging.getLogger("marquee.api")

router = APIRouter(prefix="/api")


def get_state(request: Request) -> AppState:
    return request.app.state.marquee


# ---------------------------------------------------------------------- auth
def _is_authed(request: Request, state: AppState) -> bool:
    """A live session cookie (the sign-in page, a hand-off window, Android's WebView)."""
    token = request.cookies.get(authmod.COOKIE_NAME)
    return bool(token and state.auth_secret and authmod.check_token(state.auth_secret, token))


async def _signed_in(request: Request, state: AppState) -> bool:
    """A session cookie or an app's token (``Authorization: Bearer``), like the auth gate.

    /api/auth/* is open in the gate, so these routes check for themselves; they
    take the same two credentials every other route does.
    """
    from .device_api import signed_in

    return await signed_in(request, state)


@router.get("/auth/status")
async def auth_status(request: Request, state: AppState = Depends(get_state)):
    enabled = bool(state.auth_hash)
    authed = (not enabled) or await _signed_in(request, state)
    out = {"enabled": enabled, "authed": authed, "min_length": authmod.MIN_PASSWORD}
    if enabled and authed:
        out["weak"] = bool(getattr(state, "auth_weak", False))
    return out


def _set_session_cookie(request: Request, response: Response, state: AppState) -> None:
    # Secure whenever the browser reached us over HTTPS (e.g. through the
    # Cloudflare tunnel); plain-HTTP LAN access still works.
    response.set_cookie(authmod.COOKIE_NAME, authmod.make_token(state.auth_secret), max_age=authmod.DEFAULT_TTL,
                        httponly=True, samesite="lax", path="/", secure=authmod.is_https(request))


def _too_many(seconds: int) -> HTTPException:
    return HTTPException(status_code=429, detail=f"Too many failed sign-ins. Try again in {authmod.wait_text(seconds)}.",
                         headers={"Retry-After": str(seconds)})


async def _check_password(request: Request, state: AppState, password: str) -> bool:
    """Verify a password through the throttle. Raises 429 while locked out."""
    limiter = state.login_limiter
    key = authmod.client_ip(request)
    wait = limiter.retry_after(key)
    if wait:
        raise _too_many(wait)
    if limiter.slow():
        await asyncio.sleep(2)  # many failures from everywhere: slow every attempt down
    # PBKDF2 (120k rounds) is deliberately slow: keep it off the event loop.
    ok = await asyncio.to_thread(authmod.verify_password, password or "", state.auth_hash)
    if ok:
        limiter.succeeded(key)
        return True
    n, lock = limiter.failed(key)
    log.warning("Failed sign-in from %s (%d in the last 15 min)", key, n)
    await asyncio.sleep(0.5)
    if lock:
        if n == limiter.FREE_FAILS + 1:  # first lockout for this client: tell the admin once
            _alert_lockout(state, key, n, lock)
        raise _too_many(lock)
    return False


def _alert_lockout(state: AppState, ip: str, n: int, lock: int) -> None:
    """Post 'repeated failed sign-ins' to the alert channel, if one is set. Never raises."""
    from ..alerts import push

    push(state, "warn", "Repeated failed sign-ins",
         f"{n} wrong passwords from {ip} in 15 minutes; sign-in from there is paused.", "/settings", "auth")
    health = getattr(state, "health", None)
    if health is None:
        return
    from datetime import datetime, timezone

    alert = {"severity": "warn", "key": f"auth:{ip}", "title": "Repeated failed sign-ins",
             "text": f"{n} wrong passwords from {ip} in 15 minutes. Sign-in from there is paused for "
                     f"{authmod.wait_text(lock)}, doubling with each further failure.",
             "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    async def _send():
        try:
            await health._post_to_discord(alert, summary="")
        except Exception:
            log.debug("lockout alert failed", exc_info=True)

    spawn = getattr(state, "spawn", None)
    if spawn:
        spawn(_send(), "marquee-auth-alert")
    else:
        asyncio.get_running_loop().create_task(_send())


@router.post("/auth/login")
async def auth_login(request: Request, body: dict, response: Response, state: AppState = Depends(get_state)):
    if not state.auth_hash:
        return {"ok": True, "enabled": False}
    password = (body or {}).get("password", "") or ""
    if not await _check_password(request, state, password):
        raise HTTPException(status_code=401, detail="Incorrect password")
    # Passwords set before the 10-character minimum still work; Settings asks to change them.
    await state.mark_password_weak(len(password) < authmod.MIN_PASSWORD)
    _set_session_cookie(request, response, state)
    return {"ok": True}


@router.get("/auth/desktop")
async def auth_desktop(request: Request, code: str = "", next: str = "/", state: AppState = Depends(get_state)):
    """Marquee Desktop signs its own window in without the password.

    The desktop app that runs this server puts a short-lived one-time code in
    ``app.state.desktop_codes`` and opens this URL in its window. Only a direct
    request from this same machine (not through a proxy or tunnel) that carries
    a live code gets the session cookie. A Docker install never has codes.
    """
    import hmac
    import time as _time

    from fastapi.responses import RedirectResponse

    target = next if next.startswith("/") and not next.startswith("//") and "\\" not in next else "/"
    resp = RedirectResponse(target, status_code=302)
    # A code from POST /api/auth/handoff (an app with its own token) works from
    # anywhere the app reaches the server; it lasts 60 s and works once.
    from .device_api import take_handoff_code

    if code and take_handoff_code(state, code):
        if state.auth_hash:
            _set_session_cookie(request, resp, state)
        return resp
    codes = getattr(request.app.state, "desktop_codes", None)
    peer = request.client.host if request.client else ""
    if not (code and isinstance(codes, dict) and peer in ("127.0.0.1", "::1") and not authmod.via_proxy(request)):
        return resp
    now = _time.monotonic()
    for c, expires in list(codes.items()):
        if expires < now:
            codes.pop(c, None)
    match = None
    for c in list(codes):
        if hmac.compare_digest(c.encode(), code.encode()):
            match = c
    if match is not None:
        codes.pop(match, None)
        if state.auth_hash:
            _set_session_cookie(request, resp, state)
    return resp


@router.post("/auth/logout")
async def auth_logout(response: Response):
    response.delete_cookie(authmod.COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/auth/password")
async def auth_password(request: Request, body: dict, response: Response, state: AppState = Depends(get_state)):
    body = body or {}
    new_pw = (body.get("new_password") or "").strip()
    current = body.get("current_password") or ""
    # An app signed in with its token keeps that token through the change, and
    # gets no cookie it didn't come with. Every other app is signed out below.
    from .device_api import bearer, revoke_device_tokens, token_valid

    caller = bearer(request)
    by_token = bool(caller) and not _is_authed(request, state)
    keep = caller if (by_token and state.auth_hash and await token_valid(state, caller)) else ""
    if state.auth_hash:
        # Changing or turning off an existing password needs a signed-in session (or
        # an app's token) AND the current password: a stolen cookie or token alone
        # can't lock the owner out or switch the login off. (/api/auth/* is
        # reachable without a session.)
        if not await _signed_in(request, state):
            raise HTTPException(status_code=401, detail="Sign in first")
        if not current:
            raise HTTPException(status_code=403, detail="Enter your current password")
        if not await _check_password(request, state, current):
            raise HTTPException(status_code=403, detail="Current password is incorrect")
    elif not new_pw:
        return {"enabled": False}
    if new_pw:
        problem = authmod.password_problem(new_pw)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    # set_password rotates the session secret: every other device is signed out,
    # the apps too (their tokens; the caller's own stays while a password is on).
    await state.set_password(new_pw or None)
    gone = await revoke_device_tokens(state, keep=keep if new_pw else "")
    if gone:
        log.info("Password changed: %d app sign-in(s) ended", gone)
    if not new_pw:
        response.delete_cookie(authmod.COOKIE_NAME, path="/")
    elif not by_token:
        _set_session_cookie(request, response, state)
    return {"enabled": bool(state.auth_hash)}


# --------------------------------------------------------------------- models
class SettingsIn(BaseModel):
    jellyfin_internal_url: str
    jellyfin_public_url: str = ""
    jellyfin_api_key: str | None = None  # blank/None => keep existing
    deep_link_template: str = ""
    link_label: str = ""
    storage_paths: list[str] = []
    # None keeps them: admins are edited in the Discord bot card (/api/discord/config).
    # Sent as text or numbers; text keeps 18-digit IDs exact.
    authorized_user_ids: list[int] | None = None
    default_interval: int = 30
    tz: str = "UTC"
    hour_format: str = "24"
    recorder_interval: int = 20
    library_sync_hours: int = 6
    untracked_user_ids: list[str] = []
    excluded_libraries: list[str] = []
    backup_hours: int = 0
    backup_keep: int = 7
    server_type: str = "jellyfin"
    geolite_db_path: str = ""
    seerr_url: str = ""
    seerr_api_key: str | None = None
    # Sonarr & Radarr (arrivals posts). A blank key keeps the saved one; None leaves the field alone.
    sonarr_url: str | None = None
    sonarr_api_key: str | None = None
    radarr_url: str | None = None
    radarr_api_key: str | None = None
    arrivals_hold_new: bool | None = None
    arrivals_quiet_days: int | None = None
    arrivals_series: bool | None = None
    arrivals_seasons: bool | None = None
    arrivals_episodes: bool | None = None
    arrivals_movies: bool | None = None
    update_check: bool | None = None          # None leaves it alone


class WebhookIn(BaseModel):
    name: str
    url: str
    method: str = "POST"
    enabled: bool = True
    trigger_type: str = "event"          # "event" | "scheduled"
    event_type: str | None = None        # playback_started | playback_ended | media_recently_added
    schedule: str | None = None          # cron (5-field) when scheduled
    headers: dict | None = None
    payload: dict | None = None
    retry_on_failure: bool = False
    max_retries: int = 3
    # arr_arrival only: {"source": "sonarr" | "radarr" | "", "tags": ["tv", ...]} ("" / [] = any)
    filters: dict | None = None


class TemplateIn(BaseModel):
    name: str
    type: str
    spec: dict


class PanelIn(BaseModel):
    name: str
    type: str
    channel_id: str
    template_id: int | None = None
    interval: int = 30
    enabled: bool = True


class PreviewIn(BaseModel):
    type: str
    spec: dict
    shared: bool = False   # the shared Discord bot's screens: show what it would really post


class AnnounceIn(BaseModel):
    spec: dict
    channel_id: str


class JellyfinTestIn(BaseModel):
    internal_url: str | None = None
    public_url: str | None = None
    api_key: str | None = None


# -------------------------------------------------------------------- helpers
def _mask_settings(settings: Settings) -> dict:
    data = settings.model_dump()
    data["has_api_key"] = bool(data.get("jellyfin_api_key"))
    data["jellyfin_api_key"] = ""
    data["has_seerr_api_key"] = bool(data.get("seerr_api_key"))
    data["seerr_api_key"] = ""
    for arr in ("sonarr", "radarr"):
        data[f"has_{arr}_api_key"] = bool(data.get(f"{arr}_api_key"))
        data[f"{arr}_api_key"] = ""
    # Discord IDs are bigger than a JavaScript number can hold exactly: send text.
    data["authorized_user_ids"] = [str(i) for i in data.get("authorized_user_ids") or []]
    return data


def _validate_spec(spec: dict) -> EmbedSpec:
    try:
        return EmbedSpec(**spec)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid embed spec: {exc}")


def _check_type(panel_type: str) -> None:
    if panel_type not in PANEL_TYPES:
        raise HTTPException(status_code=400, detail=f"Unknown panel type: {panel_type}")


# --------------------------------------------------------------------- health
@router.get("/health")
@router.get("/healthz")
async def health(state: AppState = Depends(get_state)):
    """Lightweight Docker/Portainer health endpoint.

    It must answer locally without making external network calls, so a slow or
    temporarily unavailable Jellyfin/Seerr/Discord service cannot mark the
    entire Marquee container unhealthy.
    """
    bot = state.bot
    configured = bool(state.settings.jellyfin_internal_url and state.settings.jellyfin_api_key)
    # Last *known* Jellyfin state, from work already done — never a new call.
    # (This used to be a constant None, so the pill flipped "bad key" back to
    # green on the next poll.)
    authed = None
    jf_state = None  # "ok" | "offline" | "bad_key" | None (not known yet)
    ctx = getattr(state, "_ctx_cache", None)
    if ctx:
        diag = ctx.get("diagnostics") or {}
        authed = diag.get("authed")
        err = diag.get("jellyfin_error") or ""
        jf_state = "ok" if authed else "bad_key" if "Unauthorized" in err else "offline" if err else None
    jf = state.jellyfin
    if jf is not None and jf.offline:
        jf_state = "offline"
    health = getattr(state, "health", None)
    snap = health.snapshot if health is not None else None
    return {
        "ok": True,
        "id": (getattr(state, "identity", None) or {}).get("id", ""),  # same as /api/identity's
        "bot_ready": bool(bot and bot.is_ready()),
        "bot_configured": bool(state.discord_token),   # a token is set: "offline", not "not set up"
        "jellyfin_configured": configured,
        "jellyfin_authed": authed,
        "jellyfin_state": jf_state,
        "jellyfin_offline": bool(jf and jf.offline),
        "live": state.live.status()["mode"] if state.live is not None else "off",
        "storage_health": snap.get("severity") if snap else None,
        "has_public_url": bool(state.settings.jellyfin_public_url),
        "hour_format": state.settings.hour_format,
        "server_type": state.settings.server_type,
        "seerr_configured": bool(state.settings.seerr_url and state.settings.seerr_api_key),
    }


# ------------------------------------------------------------- drive health
def _public(snap: dict | None) -> dict | None:
    """Drop internal bookkeeping keys (``_mono``, ``_hot``…) before sending."""
    if isinstance(snap, dict):
        return {k: _public(v) for k, v in snap.items() if not k.startswith("_")}
    if isinstance(snap, list):
        return [_public(v) for v in snap]
    return snap


@router.get("/storage/health")
async def storage_health(state: AppState = Depends(get_state)):
    mon = getattr(state, "health", None)
    if mon is None:
        raise HTTPException(status_code=503, detail="Drive health monitor isn't running")
    snap = await mon.current()
    s = state.settings
    hints = []
    if snap.get("platform") == "windows":
        if not snap.get("temps_available") and snap.get("drives"):
            hints.append("Windows only shares drive temperatures with programs running as administrator. "
                         "Start Marquee as administrator to see them; everything else works without.")
    else:
        if not snap.get("md_available"):
            hints.append("No RAID arrays are visible yet. Once the drives are assembled with mdadm on the host, "
                         "they appear here automatically — nothing to change in Marquee.")
        if not snap.get("temps_available") and snap.get("drives"):
            hints.append("Drive temperatures need the host's drivetemp module: run `sudo modprobe drivetemp` and "
                         "`echo drivetemp | sudo tee /etc/modules-load.d/drivetemp.conf` on the server.")
    if not s.health_alert_channel_id:
        hints.append("Pick an alert channel so problems reach Discord.")
    return {
        **_public(snap),
        "alerts": list(reversed(list(mon.alerts)))[:30],
        "last_run": mon.last_run,
        "hints": hints,
        "settings": {k: getattr(s, k) for k in _PATCHABLE if k.startswith("health_")},
    }


@router.post("/storage/health/test")
async def storage_health_test(state: AppState = Depends(get_state)):
    mon = getattr(state, "health", None)
    if mon is None:
        raise HTTPException(status_code=503, detail="Drive health monitor isn't running")
    res = await mon.send_test()
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Could not send")
    return res


# ------------------------------------------------------------- live sessions
_SESS_CACHE: dict = {"at": 0.0, "data": None}


async def _sessions_shared(state: AppState, max_age: float = 2.0) -> tuple:
    """Mapped sessions shared by every open dashboard stream (one fetch per ~2 s)."""
    import time as _t

    now = _t.monotonic()
    if _SESS_CACHE["data"] is not None and now - _SESS_CACHE["at"] < max_age:
        return _SESS_CACHE["data"]
    data = await _sessions_lite(state.jellyfin)
    _SESS_CACHE.update(at=_t.monotonic(), data=data)
    return data


@router.get("/live/status")
async def live_status(state: AppState = Depends(get_state)):
    if state.live is None:
        return {"mode": "off", "enabled": bool(state.settings.live_sessions)}
    return {**state.live.status(), "enabled": bool(state.settings.live_sessions)}


@router.get("/live/stream")
async def live_stream(request: Request, state: AppState = Depends(get_state)):
    """Server-sent events: the Home page's session cards, pushed as they change.

    With the websocket feed connected this wakes on every Jellyfin push; without
    it, it re-checks every 10 s. Unchanged data isn't re-sent.
    """
    import json as _json
    import time as _t

    from fastapi.responses import StreamingResponse

    async def events():
        yield "retry: 5000\n\n"
        last, version, last_send = None, -1, _t.monotonic()
        while True:
            if await request.is_disconnected():
                return
            live = state.live
            sessions, diag = await _sessions_shared(state)
            mode = live.status()["mode"] if live is not None else "polling"
            payload = _json.dumps({"sessions": sessions, "diagnostics": diag, "mode": mode},
                                  default=str, separators=(",", ":"))
            if payload != last:
                yield f"event: sessions\ndata: {payload}\n\n"
                last, last_send = payload, _t.monotonic()
            elif _t.monotonic() - last_send > 20:
                yield ": keep-alive\n\n"
                last_send = _t.monotonic()
            if live is not None and live.snapshot() is not None:
                version = await live.wait_for_change(version, timeout=15)
                await asyncio.sleep(1.0)  # at most ~1 update/s per tab
            else:
                await asyncio.sleep(10)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _poster_url(jf, item_type, item_id, season_id="", series_id=""):
    """Resolve a poster: episodes use their season cover (then series), else the item."""
    if jf is None:
        return ""
    if item_type == "Episode":
        if season_id:
            return jf.image_url(season_id)
        if series_id:
            return jf.image_url(series_id)
    return jf.image_url(item_id) if item_id else ""


async def _resolve_episode_parents(state, rows):
    """Fill missing season_id/series_id on episode rows via a single batched
    Jellyfin lookup, then backfill the DB so every view benefits next time."""
    jf, db = state.jellyfin, state.db
    if jf is None or not rows:
        return
    need = [r.get("item_id") for r in rows
            if r.get("item_type") == "Episode" and not r.get("season_id")
            and not r.get("series_id") and r.get("item_id")]
    if not need:
        return
    items = await jf.get_items_by_ids(need)
    if not items:
        return
    backfill = {}
    for r in rows:
        it = items.get(r.get("item_id"))
        if not it:
            continue
        sea, ser = it.get("SeasonId") or "", it.get("SeriesId") or ""
        if sea or ser:
            r["season_id"], r["series_id"] = sea, ser
            backfill[r["item_id"]] = (sea, ser)
    if backfill:
        try:
            await db.backfill_episode_parents(backfill)
        except Exception:
            pass


_EPOCH_ISO = "1970-01-01T00:00:00+00:00"


def _since_fn():
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    # days <= 0 means "all time" — reach back to the epoch so nothing is filtered out.
    return lambda days: _EPOCH_ISO if (days is None or days <= 0) else (now - timedelta(days=days)).isoformat(timespec="seconds")


async def _sessions_lite(jf) -> tuple:
    """Fast path for the dashboard: just active sessions + auth status.

    Skips the full render context (system info, item counts, and the disk-usage
    scan of NAS mounts) which the dashboard doesn't use and which can be slow.
    """
    if jf is None:
        return [], {}
    try:
        raws = await jf.get_sessions()
    except JellyfinError as exc:
        return [], {"jellyfin_error": str(exc), "authed": False}
    sessions = [m for m in (map_session(r, jf) for r in raws) if m is not None]
    return sessions, {"authed": True}


@router.get("/dashboard")
async def dashboard(days: int = 30, state: AppState = Depends(get_state)):
    jf = state.jellyfin
    since = _since_fn()
    db = state.db
    s = since(days)

    async def _watch():
        return {
            "most_viewed_movies": await db.top_movies(s, 5),
            "most_popular_movies": await db.top_movies(s, 5, by_users=True),
            "most_viewed_series": await db.top_series(s, 5),
            "most_popular_series": await db.top_series(s, 5, by_users=True),
            "most_listened_music": await db.top_music(s, 5),
            "most_popular_music": await db.top_music(s, 5, by_users=True),
            "most_viewed_libraries": await db.top_libraries(s, 5),
            "most_used_clients": await db.most_used_clients(s, 5),
            "most_active_users": await db.top_users(s, 5),
            "streams_by_method": await db.streams_by_method(s),
        }

    async def _recent():
        if jf is None:
            return []
        try:
            return await jf.get_recently_added(14)
        except Exception:
            return []

    # Run the network fetches and the DB batch concurrently.
    (sessions, diagnostics), recently, snap, watch, totals = await asyncio.gather(
        _sessions_lite(jf), _recent(), db.get_meta("library_stats"), _watch(), db.window_totals(s),
    )

    if jf is not None:
        for key in ("most_viewed_movies", "most_popular_movies", "most_viewed_series", "most_popular_series", "most_listened_music", "most_popular_music"):
            is_series = "series" in key
            for it in watch[key]:
                iid = (it.get("series_id") if is_series else None) or it.get("item_id")
                it["image"] = jf.image_url(iid, max_height=220) if iid else ""
        for it in watch["most_active_users"]:
            it["avatar"] = jf.user_image_url(it.get("user_id"))

    # Library Overview from the sync snapshot (falls back to virtual folders).
    movie_libs, show_libs = [], []
    if snap and snap.get("libraries"):
        for lib in snap["libraries"]:
            if lib.get("type") == "tvshows" or lib.get("episodes"):
                show_libs.append({"name": lib["name"], "series": lib.get("series", 0),
                                  "seasons": lib.get("seasons", 0), "episodes": lib.get("episodes", 0)})
            elif lib.get("type") == "movies":
                movie_libs.append({"name": lib["name"], "count": lib.get("files", 0)})
    elif jf is not None:
        for lib in await jf.get_virtual_folders():
            (show_libs if lib.get("type") == "tvshows" else movie_libs).append(
                {"name": lib["name"], "count": lib.get("count", 0), "series": 0, "seasons": 0, "episodes": 0}
            )
    movie_libs.sort(key=lambda x: -x.get("count", 0))
    show_libs.sort(key=lambda x: -x.get("episodes", 0))

    return {
        "days": days,
        "sessions": sessions,
        "diagnostics": diagnostics,
        "recently_added": recently,
        "watch": watch,
        "overview": {
            "streams": len(sessions),
            "plays": totals.get("plays", 0),
            "secs": totals.get("secs", 0),
            "users": totals.get("users", 0),
            "libraries": len(snap["libraries"]) if snap and snap.get("libraries") else 0,
        },
        "library_overview": {"movie_libs": movie_libs, "show_libs": show_libs},
    }


_HOME_CARDS = [
    "most_viewed_movies", "most_popular_movies", "most_viewed_series", "most_popular_series",
    "most_listened_music", "most_popular_music", "most_viewed_libraries", "most_used_clients",
    "most_active_users", "streams_by_method",
]


def _norm_home_layout(d: dict) -> dict:
    order = [k for k in (d.get("order") or []) if k in _HOME_CARDS]
    for k in _HOME_CARDS:  # append any new cards so they still show up
        if k not in order:
            order.append(k)
    hidden = [k for k in (d.get("hidden") or []) if k in _HOME_CARDS]
    return {"order": order, "hidden": hidden}


@router.get("/home/layout")
async def home_layout(state: AppState = Depends(get_state)):
    return _norm_home_layout(await state.db.get_meta("home_layout") or {})


@router.post("/home/layout")
async def home_layout_save(body: dict, state: AppState = Depends(get_state)):
    layout = _norm_home_layout(body or {})
    await state.db.set_meta("home_layout", layout)
    return layout


@router.get("/activity")
async def activity(page: int = 1, limit: int = 10, q: str = "", type: str = "", state: AppState = Depends(get_state)):
    page = max(1, page)
    limit = max(1, min(100, limit))
    total = await state.db.activity_count(q, type)
    rows = await state.db.activity_page(limit, (page - 1) * limit, q, type)
    jf = state.jellyfin
    if jf is not None:
        await _resolve_episode_parents(state, rows)
        for r in rows:
            r["poster"] = _poster_url(jf, r.get("item_type"), r.get("item_id"), r.get("season_id"), r.get("series_id"))
    return {"rows": rows, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit), "limit": limit}


def local_tz(settings):
    """The server's display timezone (Settings → tz), UTC if unknown."""
    from datetime import timezone
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo((getattr(settings, "tz", "") or "UTC").strip())
    except Exception:
        return timezone.utc


@router.get("/statistics")
async def statistics(days: int = 20, state: AppState = Depends(get_state)):
    from datetime import datetime, timedelta

    since = _since_fn()
    rows = await state.db.raw_since_with_library(since(days))
    # Bucket by the *local* day/weekday/hour. Rows are stored in UTC, so the
    # charts used to put a 9 pm watch at 01:00-02:00 the next weekday.
    tz = local_tz(state.settings)
    today = datetime.now(tz).date()
    # "All time" (days<=0): aggregates (donuts, heatmap, weekday, hour) cover every
    # row, but the daily line is capped so it stays readable rather than thousands wide.
    span = days if days and days > 0 else 90
    day_keys = [today - timedelta(days=i) for i in range(span - 1, -1, -1)]
    day_pos = {d: i for i, d in enumerate(day_keys)}
    libraries: set = set()
    count = {"daily": {}, "weekday": {}, "hour": {}}
    duration = {"daily": {}, "weekday": {}, "hour": {}}
    type_labels = {"Movie": "Movies", "Episode": "Series", "Audio": "Music"}
    by_type = {"count": {}, "duration": {}}          # {"Movies": n, ...}
    methods: set = set()
    method_daily = {"count": {}, "duration": {}}      # {method: [per-day]}
    # punch-card heatmap: weekday(0-6) x hour(0-23), aggregated across all libraries
    heat = {"count": [[0] * 24 for _ in range(7)], "duration": [[0] * 24 for _ in range(7)]}
    clients = {"count": {}, "duration": {}}           # {client name: total}

    def ensure(lib: str):
        for m in (count, duration):
            m["daily"].setdefault(lib, [0] * span)
            m["weekday"].setdefault(lib, [0] * 7)
            m["hour"].setdefault(lib, [0] * 24)

    def ensure_method(meth: str):
        for m in method_daily.values():
            m.setdefault(meth, [0] * span)

    for r in rows:
        try:
            dt = datetime.fromisoformat(str(r["started_at"]).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        # Live rows carry +00:00; imported history may be naive local time.
        dt = dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
        lib = r["library"] or "Other"
        libraries.add(lib)
        ensure(lib)
        secs = r["played_seconds"] or 0
        idx = day_pos.get(dt.date())
        if idx is not None:
            count["daily"][lib][idx] += 1
            duration["daily"][lib][idx] += secs
        count["weekday"][lib][dt.weekday()] += 1
        duration["weekday"][lib][dt.weekday()] += secs
        count["hour"][lib][dt.hour] += 1
        duration["hour"][lib][dt.hour] += secs

        # punch-card heatmap (weekday x hour)
        heat["count"][dt.weekday()][dt.hour] += 1
        heat["duration"][dt.weekday()][dt.hour] += secs

        # client / device breakdown
        cname = (r.get("client") or "").strip() or "Unknown"
        clients["count"][cname] = clients["count"].get(cname, 0) + 1
        clients["duration"][cname] = clients["duration"].get(cname, 0) + secs

        # by content type (donut)
        tkey = type_labels.get(r.get("item_type"), "Other")
        by_type["count"][tkey] = by_type["count"].get(tkey, 0) + 1
        by_type["duration"][tkey] = by_type["duration"].get(tkey, 0) + secs

        # playback method over time
        meth = (r.get("play_method") or "").strip() or "Direct"
        if "transcode" in meth.lower():
            meth = "Transcode"
        elif "direct" in meth.lower():
            meth = "Direct Play"
        methods.add(meth)
        ensure_method(meth)
        if idx is not None:
            method_daily["count"][meth][idx] += 1
            method_daily["duration"][meth][idx] += secs

    return {
        "days": days,
        "day_labels": [d.strftime("%m-%d") for d in day_keys],
        "libraries": sorted(libraries),
        "count": count,
        "duration": duration,
        "by_type": by_type,
        "methods": sorted(methods),
        "method_daily": method_daily,
        "heat": heat,
        "clients": clients,
    }


@router.get("/users")
async def users(days: int = 30, state: AppState = Depends(get_state)):
    since = _since_fn()
    jf = state.jellyfin
    stats = await state.db.user_stats(since(days))
    by_id = {u.get("user_id"): u for u in stats}
    untracked = set(state.settings.untracked_user_ids or [])
    out = []
    if jf is not None:
        # Every Jellyfin user, even those with no plays in the window.
        for uid, uname in (await jf.get_users()).items():
            u = by_id.pop(uid, None) or {
                "user_id": uid, "user_name": uname, "plays": 0, "secs": 0, "last_seen": None, "is_active": 0,
            }
            u["user_name"] = u.get("user_name") or uname
            u["avatar"] = jf.user_image_url(uid)
            out.append(u)
    # Any recorded/imported users not in the current Jellyfin list (e.g. deleted).
    for u in by_id.values():
        if jf is not None:
            u["avatar"] = jf.user_image_url(u.get("user_id"))
        out.append(u)
    out.sort(key=lambda u: (-(u.get("is_active") or 0), -(u.get("plays") or 0), (u.get("user_name") or "").lower()))
    for u in out:
        u["tracked"] = u.get("user_id") not in untracked
    return {"days": days, "users": out}


@router.get("/detail/user")
async def detail_user(id: str, state: AppState = Depends(get_state)):
    db, jf = state.db, state.jellyfin
    overview = await db.user_detail(id)
    if not overview or not overview.get("plays"):
        return {"found": False}
    last = await db.user_last_played(id, 15)
    breakdown = await db.user_library_breakdown(id)
    top = await db.user_top_items(id, 10)
    genres = await db.genre_stats_for_user(id, 10)
    if jf is not None:
        await _resolve_episode_parents(state, last)
        for it in last:
            it["poster"] = _poster_url(jf, it.get("item_type"), it.get("item_id"), it.get("season_id"), it.get("series_id"))
        for it in top:
            it["image"] = jf.image_url(it.get("item_id")) if it.get("item_id") else ""
    return {
        "found": True,
        "avatar": jf.user_image_url(id) if jf is not None else "",
        "overview": overview,
        "last_played": last,
        "library_breakdown": breakdown,
        "top_items": top,
        "genres": genres,
    }


@router.get("/detail/library")
async def detail_library(name: str, state: AppState = Depends(get_state)):
    db, jf = state.db, state.jellyfin
    overview = await db.library_detail(name)
    top = await db.library_top_items(name, 10)
    last = await db.library_last_played(name, 15)
    genres = await db.genre_stats_for_library(name, 10)
    meta, image = {}, ""
    snap = await db.get_meta("library_stats")
    if snap and snap.get("libraries"):
        for lib in snap["libraries"]:
            if lib.get("name") == name:
                meta = lib
                break
    if jf is not None:
        try:
            for f in await jf.get_virtual_folders():
                if f.get("name") == name and f.get("id"):
                    image = jf.image_url(f["id"], max_height=480)
                    break
        except Exception:
            image = ""
        for it in top:
            it["image"] = jf.image_url(it.get("item_id")) if it.get("item_id") else ""
        await _resolve_episode_parents(state, last)
        for it in last:
            it["poster"] = _poster_url(jf, it.get("item_type"), it.get("item_id"), it.get("season_id"), it.get("series_id"))
    return {"name": name, "image": image, "overview": overview, "meta": meta,
            "top_items": top, "last_played": last, "genres": genres}


@router.get("/detail/item")
async def detail_item(id: str, state: AppState = Depends(get_state)):
    db, jf = state.db, state.jellyfin
    stats = await db.item_detail(id)
    watchers = await db.item_watchers(id, 50)
    meta, images, related = {}, {}, []
    if jf is not None:
        try:
            meta = await jf.get_item(id) or {}
        except Exception:
            meta = {}
        poster_id = meta.get("SeasonId") if meta.get("Type") == "Episode" and meta.get("SeasonId") else id
        images = {"poster": jf.image_url(poster_id), "backdrop": jf.image_url(id, kind="Backdrop")}
        for w in watchers:
            w["avatar"] = jf.user_image_url(w.get("user_id"))
        try:
            related = await jf.get_similar(id, 8)
        except Exception:
            related = []
    return {"id": id, "stats": stats, "watchers": watchers, "meta": meta, "images": images, "related": related}


def _classify_ip(ip: str) -> str:
    import ipaddress
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return "Unknown"
    if a.is_loopback:
        return "Loopback"
    if a.is_private:
        return "Local network"
    return "Remote"


def _geo_lookup(db_path: str, ip: str) -> dict | None:
    """Look up a public IP in a local MaxMind GeoLite2-City DB. No external calls."""
    import ipaddress
    import os
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if a.is_private or a.is_loopback:
        return None
    try:
        import maxminddb
    except ImportError:
        return None
    try:
        with maxminddb.open_database(db_path) as reader:
            rec = reader.get(ip)
    except Exception:
        return None
    if not rec:
        return None
    city = (rec.get("city") or {}).get("names", {}).get("en")
    country = (rec.get("country") or {}).get("names", {}).get("en")
    subs = rec.get("subdivisions") or []
    region = subs[0].get("names", {}).get("en") if subs else None
    loc = rec.get("location") or {}
    return {"city": city, "region": region, "country": country,
            "lat": loc.get("latitude"), "lon": loc.get("longitude")}


@router.get("/detail/ip")
async def detail_ip(ip: str, state: AppState = Depends(get_state)):
    act = await state.db.ip_activity(ip)
    if state.jellyfin is not None:
        for u in act.get("users", []):
            u["avatar"] = state.jellyfin.user_image_url(u.get("user_id"))
        await _resolve_episode_parents(state, act.get("recent", []))
        for r in act.get("recent", []):
            r["poster"] = _poster_url(state.jellyfin, r.get("item_type"), r.get("item_id"), r.get("season_id"), r.get("series_id"))
    return {
        "ip": ip,
        "classification": _classify_ip(ip),
        "geo": _geo_lookup(state.settings.geolite_db_path, ip),
        "users": act.get("users", []),
        "recent": act.get("recent", []),
    }


_LIB_ITEM_TYPES = {
    "movies": "Movie", "tvshows": "Series", "music": "MusicAlbum",
    "musicvideos": "MusicVideo", "homevideos": "Video", "boxsets": "BoxSet", "books": "Book",
}


@router.get("/library/items")
async def library_items(name: str, q: str = "", page: int = 1, state: AppState = Depends(get_state)):
    jf = state.jellyfin
    limit, page = 30, max(1, page)
    empty = {"items": [], "total": 0, "page": page, "pages": 1}
    if jf is None:
        return empty
    parent_id, ltype = None, "mixed"
    for lib in await jf.get_virtual_folders():
        if lib.get("name") == name:
            parent_id, ltype = lib.get("id"), lib.get("type")
            break
    if not parent_id:
        return empty
    types = _LIB_ITEM_TYPES.get(ltype, "Movie,Series")
    res = await jf.get_library_items(parent_id, types, q, (page - 1) * limit, limit)
    items = res["items"]
    byid = await state.db.plays_for_item_ids([it["id"] for it in items if it["type"] != "Series"])
    byname = await state.db.plays_for_series([it["name"] for it in items if it["type"] == "Series"])
    for it in items:
        rec = (byname.get(it["name"]) if it["type"] == "Series" else byid.get(it["id"])) or {}
        it["plays"] = rec.get("plays", 0)
        it["secs"] = rec.get("secs", 0)
    total = res["total"]
    return {"items": items, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit)}


@router.get("/libraries")
async def libraries(state: AppState = Depends(get_state)):
    ctx = await build_context(state)
    syncing = bool(state.library_sync and state.library_sync.syncing)
    # map library name -> Jellyfin image URL (collection artwork)
    art = {}
    if state.jellyfin is not None:
        try:
            for f in await state.jellyfin.get_virtual_folders():
                if f.get("name") and f.get("id"):
                    art[f["name"]] = state.jellyfin.image_url(f["id"], max_height=360)
        except Exception:
            art = {}
    excluded = set(state.settings.excluded_libraries or [])
    snap = await state.db.get_meta("library_stats")
    if snap and snap.get("libraries"):
        play = await state.db.library_play_stats()
        libs = []
        for lib in snap["libraries"]:
            ps = play.get(lib["name"], {})
            libs.append({
                **lib,
                "image": art.get(lib["name"], ""),
                "tracked": lib["name"] not in excluded,
                "plays": ps.get("plays", 0),
                "secs": ps.get("secs", 0),
                "last_activity": ps.get("last_activity"),
                "last_played": ps.get("last_played"),
            })
        return {"libraries": libs, "counts": ctx["library"], "storage": ctx["storage"],
                "synced_at": snap.get("synced_at"), "syncing": syncing}
    # Not synced yet — quick list (counts only, no sizes).
    quick = await state.jellyfin.get_libraries() if state.jellyfin is not None else []
    for lib in quick:
        lib["image"] = art.get(lib.get("name"), "")
        lib["tracked"] = lib.get("name") not in excluded
    return {"libraries": quick, "counts": ctx["library"], "storage": ctx["storage"],
            "synced_at": None, "syncing": syncing, "quick": True}


@router.post("/tracking/user")
async def tracking_user_toggle(body: dict, state: AppState = Depends(get_state)):
    uid = str((body or {}).get("user_id") or "").strip()
    if not uid:
        raise HTTPException(400, "user_id required")
    tracked = bool((body or {}).get("tracked"))
    ids = set(state.settings.untracked_user_ids or [])
    ids.discard(uid) if tracked else ids.add(uid)
    await state.save_settings(state.settings.model_copy(update={"untracked_user_ids": sorted(ids)}))
    return {"user_id": uid, "tracked": tracked}


@router.post("/tracking/library")
async def tracking_library_toggle(body: dict, state: AppState = Depends(get_state)):
    name = str((body or {}).get("name") or "").strip()
    if not name:
        raise HTTPException(400, "name required")
    tracked = bool((body or {}).get("tracked"))
    libs = set(state.settings.excluded_libraries or [])
    libs.discard(name) if tracked else libs.add(name)
    await state.save_settings(state.settings.model_copy(update={"excluded_libraries": sorted(libs)}))
    return {"name": name, "tracked": tracked}


@router.post("/libraries/sync")
async def libraries_sync(state: AppState = Depends(get_state)):
    import asyncio

    if state.library_sync is None:
        raise HTTPException(status_code=400, detail="Library sync is not available")
    state.spawn(state.library_sync.sync(), "marquee-libsync-now")
    return {"started": True}


@router.get("/status")
async def status(state: AppState = Depends(get_state)):
    ctx = await build_context(state, force=True)
    bot = state.bot
    return {
        **ctx,
        "bot": {
            "ready": bool(bot and bot.is_ready()),
            "user": str(bot.user) if bot and bot.user else None,
            "guilds": len(bot.guilds) if bot else 0,
        },
    }


# ------------------------------------------------------------------- settings
def _settings_view(state: AppState, settings: Settings) -> dict:
    from ..jellyfin import credential

    # Whether Marquee reaches Jellyfin with a real API key (see app/jellyfin/credential.py).
    return {**_mask_settings(settings), "jellyfin_credential": credential.get(state).view()}


@router.get("/settings")
async def get_settings(state: AppState = Depends(get_state)):
    return _settings_view(state, state.settings)


@router.post("/settings")
async def save_settings(body: SettingsIn, state: AppState = Depends(get_state)):
    current = state.settings
    api_key = body.jellyfin_api_key if body.jellyfin_api_key else current.jellyfin_api_key
    # Start from the current settings so fields this form doesn't carry (drive
    # health, live sessions, anything added later) survive a save.
    new = current.model_copy(update=dict(
        jellyfin_internal_url=body.jellyfin_internal_url.rstrip("/"),
        jellyfin_public_url=body.jellyfin_public_url.rstrip("/"),
        jellyfin_api_key=api_key,
        deep_link_template=body.deep_link_template.strip(),
        link_label=(body.link_label or "").strip(),
        storage_paths=[p.strip() for p in body.storage_paths if p.strip()],
        authorized_user_ids=current.authorized_user_ids if body.authorized_user_ids is None else body.authorized_user_ids,
        default_interval=max(10, int(body.default_interval)),
        tz=body.tz or "UTC",
        hour_format="12" if str(body.hour_format) == "12" else "24",
        recorder_interval=max(5, int(body.recorder_interval)),
        library_sync_hours=max(1, int(body.library_sync_hours)),
        # Tracking is managed inline on the Users/Libraries pages via the
        # /tracking/* endpoints — preserve it across general settings saves.
        untracked_user_ids=current.untracked_user_ids,
        excluded_libraries=current.excluded_libraries,
        backup_hours=max(0, int(body.backup_hours)),
        backup_keep=max(1, int(body.backup_keep)),
        server_type="emby" if str(body.server_type) == "emby" else "jellyfin",
        geolite_db_path=(body.geolite_db_path or "").strip(),
        seerr_url=(body.seerr_url or "").rstrip("/"),
        seerr_api_key=body.seerr_api_key if body.seerr_api_key else current.seerr_api_key,
        sonarr_url=current.sonarr_url if body.sonarr_url is None else body.sonarr_url.strip().rstrip("/"),
        sonarr_api_key=body.sonarr_api_key.strip() if body.sonarr_api_key else current.sonarr_api_key,
        radarr_url=current.radarr_url if body.radarr_url is None else body.radarr_url.strip().rstrip("/"),
        radarr_api_key=body.radarr_api_key.strip() if body.radarr_api_key else current.radarr_api_key,
        arrivals_hold_new=current.arrivals_hold_new if body.arrivals_hold_new is None else body.arrivals_hold_new,
        arrivals_quiet_days=(current.arrivals_quiet_days if body.arrivals_quiet_days is None
                             else max(1, min(30, int(body.arrivals_quiet_days)))),
        **{k: (getattr(current, k) if getattr(body, k) is None else getattr(body, k))
           for k in ("arrivals_series", "arrivals_seasons", "arrivals_episodes", "arrivals_movies")},
        update_check=current.update_check if body.update_check is None else body.update_check,
    ))
    jellyfin_changed = (new.jellyfin_internal_url, new.jellyfin_api_key) != (
        current.jellyfin_internal_url, current.jellyfin_api_key)
    await state.save_settings(new)
    if jellyfin_changed:
        from ..jellyfin import credential

        state.spawn(credential.check_soon(state), "marquee-jellyfin-key")
    return _settings_view(state, new)


# Settings that are edited on their own cards (Drive health, Live sessions)
# rather than the main form. Values are validated by the Settings model.
_PATCHABLE = {
    "live_sessions", "health_enabled", "health_interval", "health_alert_channel_id",
    "health_alert_mention", "health_temp_warn", "health_space_warn",
    "health_hide_small_arrays", "health_notify_checks",
}

# The Sonarr & Radarr page saves only its own fields, through /settings/patch.
_ARR_PATCHABLE = {"sonarr_url", "sonarr_api_key", "radarr_url", "radarr_api_key", "arrivals_hold_new",
                  "arrivals_quiet_days", "arrivals_series", "arrivals_seasons", "arrivals_episodes",
                  "arrivals_movies"}
_PATCHABLE |= _ARR_PATCHABLE
_PATCHABLE.add("update_check")               # the update notices switch


@router.post("/settings/patch")
async def patch_settings(body: dict, state: AppState = Depends(get_state)):
    updates = {k: v for k, v in (body or {}).items() if k in _PATCHABLE}
    unknown = sorted(set(body or {}) - _PATCHABLE)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Not patchable here: {', '.join(unknown)}")
    for k in ("sonarr_api_key", "radarr_api_key"):        # a blank key keeps the saved one
        if k in updates:
            v = str(updates[k] or "").strip()
            if v:
                updates[k] = v
            else:
                updates.pop(k)
    for k in ("sonarr_url", "radarr_url"):
        if k in updates:
            updates[k] = str(updates[k] or "").strip().rstrip("/")
    if "health_alert_channel_id" in updates:
        cid = str(updates["health_alert_channel_id"] or "").strip()
        if cid and not cid.isdigit():
            raise HTTPException(status_code=400, detail="Alert channel must be a channel ID (numbers only)")
        updates["health_alert_channel_id"] = cid
    try:
        new = Settings(**{**state.settings.model_dump(), **updates})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid value: {exc}")
    new.health_interval = max(15, min(3600, int(new.health_interval)))
    new.health_temp_warn = max(30, min(80, int(new.health_temp_warn)))
    new.health_space_warn = max(50, min(99, int(new.health_space_warn)))
    new.arrivals_quiet_days = max(1, min(30, int(new.arrivals_quiet_days)))
    was_live = state.settings.live_sessions
    await state.save_settings(new)
    if state.live is not None and was_live != new.live_sessions:
        if new.live_sessions:
            state.live.start()
        else:
            await state.live.stop()
    return _settings_view(state, new)


@router.get("/jellyfin/credential")
async def jellyfin_credential(state: AppState = Depends(get_state)):
    """Is Marquee's Jellyfin credential a real API key? (No secrets.)"""
    from ..jellyfin import credential

    return credential.get(state).view()


@router.post("/jellyfin/credential/switch")
async def jellyfin_credential_switch(state: AppState = Depends(get_state)):
    """"Switch now": check again, and switch a sign-in token for Marquee's own API key."""
    from ..jellyfin import credential

    return await credential.get(state).check(switch=True)


@router.post("/jellyfin/test")
async def jellyfin_test(body: JellyfinTestIn, state: AppState = Depends(get_state)):
    # Test the provided values if given, otherwise the saved ones. A throwaway
    # client is used so an unsaved test doesn't disturb the live client.
    internal = (body.internal_url or state.settings.jellyfin_internal_url).rstrip("/")
    public = (body.public_url if body.public_url is not None else state.settings.jellyfin_public_url).rstrip("/")
    api_key = body.api_key if body.api_key else state.settings.jellyfin_api_key
    client = JellyfinClient()
    client.configure(internal_url=internal, public_url=public, api_key=api_key,
                     server_type=state.settings.server_type)
    try:
        return await client.test_connection()
    finally:
        await client.close()


# ------------------------------------------------------------- tasks / logs / backup
@router.get("/tasks")
async def tasks(state: AppState = Depends(get_state)):
    s = state.settings
    rec, sync = state.recorder, state.library_sync
    snap = await state.db.get_meta("library_stats")
    return {
        "tasks": [
            {
                "key": "recorder",
                "name": "Session recorder",
                "desc": "Samples active Jellyfin sessions and logs watch history.",
                "interval": f"every {s.recorder_interval}s",
                "last_run": getattr(rec, "last_run", None),
                "running": bool(rec and rec._task and not rec._task.done()),
                "runnable": False,
            },
            {
                "key": "library_sync",
                "name": "Library sync",
                "desc": "Scans libraries for sizes, runtimes, counts and the item→library map.",
                "interval": f"every {s.library_sync_hours}h",
                "last_run": (snap or {}).get("synced_at") or getattr(sync, "last_synced", None),
                "running": bool(sync and sync.syncing),
                "runnable": True,
            },
            {
                "key": "backup",
                "name": "Database backup",
                "desc": "Consistent snapshot of Marquee's history database.",
                "interval": f"every {s.backup_hours}h" if s.backup_hours else "on demand",
                "last_run": getattr(state.backup, "last_run", None),
                "running": False,
                "runnable": True,
            },
        ]
    }


@router.post("/tasks/run")
async def tasks_run(body: dict, state: AppState = Depends(get_state)):
    key = (body or {}).get("task")
    if key == "library_sync":
        if not state.library_sync:
            raise HTTPException(400, "Library sync not available")
        import asyncio
        state.spawn(state.library_sync.sync(), "marquee-libsync-now")
        return {"started": True}
    if key == "backup":
        if not state.backup:
            raise HTTPException(400, "Backup task not available")
        import asyncio
        state.spawn(state.backup.run_once(), "marquee-backup-now")
        return {"started": True}
    raise HTTPException(400, f"Unknown or non-runnable task: {key}")


@router.get("/users/all")
async def users_all(state: AppState = Depends(get_state)):
    untracked = set(state.settings.untracked_user_ids or [])
    users = await state.db.all_users()
    for u in users:
        u["tracked"] = u.get("user_id") not in untracked
        if state.jellyfin is not None:
            u["avatar"] = state.jellyfin.user_image_url(u.get("user_id"))
    return {"users": users}


@router.post("/maintenance/dedupe")
async def maintenance_dedupe(state: AppState = Depends(get_state)):
    return await state.db.dedupe_live_playbacks(300)


@router.delete("/activity/{pb_id}")
async def activity_delete(pb_id: int, state: AppState = Depends(get_state)):
    await state.db.delete_playback(pb_id)
    return {"deleted": True}


@router.delete("/item/{item_id}/history")
async def item_purge(item_id: str, state: AppState = Depends(get_state)):
    n = await state.db.purge_item(item_id)
    return {"deleted": n}


@router.delete("/library/{name}/history")
async def library_purge(name: str, state: AppState = Depends(get_state)):
    n = await state.db.purge_library(name)
    return {"deleted": n}


@router.post("/import/playback-reporting")
async def import_playback_reporting(state: AppState = Depends(get_state)):
    jf = state.jellyfin
    if jf is None:
        raise HTTPException(400, "Jellyfin is not configured")
    try:
        data = await jf.stats_custom_query("SELECT rowid, * FROM PlaybackActivity")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Playback Reporting plugin not reachable: {exc}")
    cols, results = data.get("columns") or [], data.get("results") or []
    if not cols:
        return {"imported": 0, "note": "No columns returned — is the Playback Reporting plugin installed and enabled?"}
    idx = {str(c).lower(): i for i, c in enumerate(cols)}

    def g(row, name):
        i = idx.get(name.lower())
        return row[i] if i is not None and i < len(row) else None

    users = await jf.get_users()
    rows = []
    for r in results:
        dc = g(r, "DateCreated")
        if not dc:
            continue
        uid = g(r, "UserId") or ""
        try:
            dur = int(float(g(r, "PlayDuration") or 0))
        except (TypeError, ValueError):
            dur = 0
        started = str(dc).replace(" ", "T")
        rows.append({
            "session_key": f"pr-{g(r, 'rowid')}",
            "user_name": users.get(uid, uid), "user_id": uid,
            "item_id": g(r, "ItemId") or "", "item_name": g(r, "ItemName") or "",
            "item_type": g(r, "ItemType") or "", "series_name": "",
            "display_title": g(r, "ItemName") or "",
            "client": g(r, "ClientName") or "", "device": g(r, "DeviceName") or "",
            "device_ip": "", "play_method": g(r, "PlaybackMethod") or "",
            "started_at": started, "last_seen": started,
            "position_ticks": 0, "runtime_ticks": 0,
            "played_seconds": max(0, dur), "active": 0,
        })
    n = await state.db.import_playbacks(rows)
    return {"imported": n}


def _js_find_table(data, name: str) -> list:
    """Locate a table's rows in a Jellystat backup (array of {table: rows},
    a dict keyed by table, or a bare array of rows)."""
    if isinstance(data, dict):
        if name in data and isinstance(data[name], list):
            return data[name]
        return []
    if isinstance(data, list):
        for obj in data:
            if isinstance(obj, dict) and name in obj and isinstance(obj[name], list):
                return obj[name]
    return []


def _map_jellystat(data) -> tuple:
    """Parse a Jellystat export into Marquee playback rows. Returns (rows, found)."""
    pb = _js_find_table(data, "jf_playback_activity")
    if not pb and isinstance(data, list) and data and isinstance(data[0], dict) and "NowPlayingItemId" in data[0]:
        pb = data
    if not pb:
        return [], 0
    types = {}
    for it in _js_find_table(data, "jf_library_items"):
        if it.get("Id"):
            types[it["Id"]] = it.get("Type") or it.get("type")
    rows = []
    for r in pb:
        rid = r.get("Id")
        started = r.get("ActivityDateInserted") or r.get("activityDateInserted")
        if not rid or not started:
            continue
        started = str(started).replace(" ", "T")
        item_id = r.get("EpisodeId") or r.get("NowPlayingItemId") or ""
        series = r.get("SeriesName") or ""
        name = r.get("NowPlayingItemName") or ""
        itype = types.get(r.get("NowPlayingItemId")) or types.get(item_id)
        if not itype:
            itype = "Episode" if series else "Movie"
        try:
            dur = int(float(r.get("PlaybackDuration") or 0))
        except (TypeError, ValueError):
            dur = 0
        display = f"{series} · {name}" if series and name else (series or name)
        method = (r.get("PlayMethod") or r.get("PlaybackMethod") or "").strip()
        rows.append({
            "session_key": f"js-{rid}",
            "user_name": r.get("UserName") or "", "user_id": r.get("UserId") or "",
            "item_id": item_id, "item_name": name, "item_type": itype, "series_name": series,
            "season_id": r.get("SeasonId") or "", "series_id": r.get("SeriesId") or "",
            "display_title": display or name,
            "client": r.get("Client") or "", "device": r.get("DeviceName") or "",
            "device_ip": r.get("RemoteEndPoint") or "", "play_method": method,
            "started_at": started, "last_seen": started,
            "position_ticks": 0, "runtime_ticks": 0,
            "played_seconds": max(0, dur), "active": 0,
        })
    return rows, len(pb)


@router.post("/import/jellystat")
async def import_jellystat(request: Request, state: AppState = Depends(get_state)):
    import json as _json

    try:
        form = await request.form()
    except Exception:
        raise HTTPException(400, "File upload support unavailable on this build")
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(400, "No file provided")
    raw = await upload.read()
    try:
        data = _json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise HTTPException(400, "That file isn't valid JSON — export a backup from Jellystat → Settings → Backup.")
    rows, found = _map_jellystat(data)
    if not rows:
        return {"imported": 0, "note": "No jf_playback_activity rows found in that file."}
    n = await state.db.import_playbacks(rows, prefix="js-")
    return {"imported": n, "found": found}


@router.post("/import/jellystat-file")
async def import_jellystat_file(body: dict, state: AppState = Depends(get_state)):
    """Import from a JSON file already in Marquee's data folder (/config in Docker)."""
    import json as _json
    import os

    name = ((body or {}).get("path") or "jellystat-export.json").strip()
    # Only files inside the data folder: a relative name is joined to it, and
    # anything that resolves outside it (an absolute path, ../, a link out) is refused.
    base = os.path.realpath(state.config.config_dir)
    path = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        raise HTTPException(400, "Put the export file in Marquee's data folder and give just its name, "
                                 "like jellystat-export.json.")
    if not os.path.exists(path):
        raise HTTPException(400, f"File not found in Marquee's data folder: {path}")
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            data = _json.load(fh)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not read/parse that file: {exc}")
    rows, found = _map_jellystat(data)
    if not rows:
        return {"imported": 0, "note": f"No jf_playback_activity rows found in {os.path.basename(path)}."}
    n = await state.db.import_playbacks(rows, prefix="js-")
    return {"imported": n, "found": found, "path": path}


async def _toast_call(state: AppState, coro):
    if state.jellyfin is None:
        raise HTTPException(400, "Jellyfin is not configured")
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "not found" in msg.lower() or "404" in msg:
            raise HTTPException(400, "Jellytoast (CustomToast) plugin not found on the server. Install & enable it in Jellyfin.")
        if "unauthorized" in msg.lower() or "401" in msg:
            raise HTTPException(400, "Jellyfin API key lacks admin rights (Jellytoast requires elevation).")
        raise HTTPException(400, f"Jellytoast error: {msg}")


@router.get("/toast/sessions")
async def toast_sessions(state: AppState = Depends(get_state)):
    return {"sessions": await _toast_call(state, state.jellyfin.toast_sessions())}


@router.post("/toast/send")
async def toast_send(body: dict, state: AppState = Depends(get_state)):
    return await _toast_call(state, state.jellyfin.toast_send(body or {}))


@router.get("/toast/presets")
async def toast_presets(state: AppState = Depends(get_state)):
    return {"presets": await _toast_call(state, state.jellyfin.toast_presets())}


@router.post("/toast/presets")
async def toast_save_preset(body: dict, state: AppState = Depends(get_state)):
    return await _toast_call(state, state.jellyfin.toast_save_preset(body or {}))


@router.delete("/toast/presets/{preset_id}")
async def toast_delete_preset(preset_id: str, state: AppState = Depends(get_state)):
    return await _toast_call(state, state.jellyfin.toast_delete_preset(preset_id))


@router.post("/toast/presets/{preset_id}/send")
async def toast_send_preset(preset_id: str, state: AppState = Depends(get_state)):
    return await _toast_call(state, state.jellyfin.toast_send_preset(preset_id))


@router.get("/keys")
async def keys_list(state: AppState = Depends(get_state)):
    keys = await state.db.list_api_keys()
    # mask all but the last 4 chars
    for k in keys:
        full = k.get("key") or ""
        k["masked"] = ("•" * max(0, len(full) - 4)) + full[-4:] if full else ""
        del k["key"]
    return {"keys": keys}


@router.post("/keys")
async def keys_create(body: dict, state: AppState = Depends(get_state)):
    import uuid
    name = (body or {}).get("name", "").strip() or "API key"
    key = uuid.uuid4().hex + uuid.uuid4().hex
    kid = await state.db.create_api_key(name, key)
    # return the full key ONCE, on creation
    return {"id": kid, "name": name, "key": key}


@router.delete("/keys/{kid}")
async def keys_delete(kid: int, state: AppState = Depends(get_state)):
    await state.db.delete_api_key(kid)
    return {"deleted": True}


@router.get("/jellyfin/system")
async def jellyfin_system(state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        return {}
    try:
        return await state.jellyfin.get_system_info()
    except Exception:
        return {}


@router.get("/jellyfin/plugins")
async def jellyfin_plugins(state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        return {"plugins": []}
    return {"plugins": await state.jellyfin.get_plugins()}


@router.get("/jellyfin/tasks")
async def jellyfin_tasks(state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        return {"tasks": []}
    return {"tasks": await state.jellyfin.get_scheduled_tasks()}


@router.post("/jellyfin/tasks/{task_id}/run")
async def jellyfin_task_run(task_id: str, state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        raise HTTPException(400, "Jellyfin is not configured")
    try:
        await state.jellyfin.run_scheduled_task(task_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not start task: {exc}")
    return {"started": True}


@router.post("/jellyfin/tasks/{task_id}/stop")
async def jellyfin_task_stop(task_id: str, state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        raise HTTPException(400, "Jellyfin is not configured")
    try:
        await state.jellyfin.stop_scheduled_task(task_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not stop task: {exc}")
    return {"stopped": True}


@router.post("/jellyfin/{action}")
async def jellyfin_power(action: str, state: AppState = Depends(get_state)):
    if state.jellyfin is None:
        raise HTTPException(400, "Jellyfin is not configured")
    fns = {
        "scan": state.jellyfin.scan_all_libraries,
        "restart": state.jellyfin.restart_server,
        "shutdown": state.jellyfin.shutdown_server,
    }
    fn = fns.get(action)
    if fn is None:
        raise HTTPException(404, "Unknown action")
    try:
        await fn()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Jellyfin rejected the request: {exc}")
    return {"ok": True}


# Jellyfin images through Marquee. Poster and backdrop links point at
# Jellyfin's public address, or its internal one when there is none (a PC
# running Marquee next to Jellyfin: http://localhost:8096). A phone reaching
# Marquee from outside can't load those, so the Android app fetches images
# here instead. Only Jellyfin image paths pass, with Marquee's own sign-in.
_JF_IMG_PATH = re.compile(r"^(Items/[A-Za-z0-9-]{1,64}/Images/[A-Za-z]{1,20}(/\d{1,3})?|Users/[A-Za-z0-9-]{1,64}/Images/Primary)$")
_JF_IMG_PARAMS = {"tag", "maxHeight", "maxWidth", "quality", "fillHeight", "fillWidth"}


@router.get("/jfimg/{path:path}")
async def jellyfin_image(path: str, request: Request, state: AppState = Depends(get_state)):
    jf = state.jellyfin
    if not _JF_IMG_PATH.match(path) or jf is None or not jf.internal_url:
        raise HTTPException(404, "Not an image")
    params = {k: v[:64] for k, v in request.query_params.items() if k in _JF_IMG_PARAMS}
    try:
        r = await jf._client.get(f"{jf.internal_url}/{path}", params=params, timeout=10)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Jellyfin didn't answer: {exc.__class__.__name__}")
    ctype = r.headers.get("content-type", "")
    if r.status_code != 200 or not ctype.startswith("image/"):
        raise HTTPException(404 if r.status_code in (400, 404) else 502, "No image")
    # A tag pins the exact image version, so it can be cached for a long time.
    cache = "private, max-age=2592000, immutable" if "tag" in params else "private, max-age=3600"
    return Response(content=r.content, media_type=ctype, headers={"Cache-Control": cache})


@router.get("/tracking/libraries")
async def tracking_libraries(state: AppState = Depends(get_state)):
    excluded = set(state.settings.excluded_libraries or [])
    libs = []
    if state.jellyfin is not None:
        for lib in await state.jellyfin.get_virtual_folders():
            libs.append({
                "name": lib.get("name"), "type": lib.get("type"),
                "image": state.jellyfin.image_url(lib.get("id"), max_height=300) if lib.get("id") else "",
                "tracked": lib.get("name") not in excluded,
            })
    return {"libraries": libs}


@router.get("/logs")
async def logs(limit: int = 200, level: str = "ALL"):
    from ..logbuffer import recent
    return {"lines": recent(min(800, max(1, limit)), level)}


@router.get("/backup/download")
async def backup_download(state: AppState = Depends(get_state)):
    import os
    import tempfile
    import time
    from fastapi.responses import FileResponse

    ts = time.strftime("%Y%m%d-%H%M%S")
    fname = f"marquee-backup-{ts}.db"
    path = os.path.join(tempfile.gettempdir(), fname)
    if os.path.exists(path):
        os.remove(path)
    await state.db.vacuum_into(path)
    from starlette.background import BackgroundTask

    # Remove the temp snapshot once sent (each click used to leave ~10 MB in /tmp).
    return FileResponse(path, filename=fname, media_type="application/octet-stream",
                        background=BackgroundTask(_remove_quietly, path))


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


async def _after_restore(state: AppState) -> None:
    """Bring in-memory state in line with the DB that was just restored."""
    from ..render.context import invalidate

    if state.recorder is not None:
        await state.recorder.reset()  # old row ids are meaningless now; close stale "live" rows
    else:
        await state.db.finalize_active_playbacks()
    await state.load_settings()
    await state.load_auth()
    invalidate(state)


def _safe_backup_path(state: AppState, name: str) -> str:
    import os
    from ..stats.backup_task import backups_dir
    d = backups_dir(state)
    p = os.path.normpath(os.path.join(d, os.path.basename(name)))
    if os.path.dirname(p) != os.path.normpath(d) or not p.endswith(".db"):
        raise HTTPException(400, "Invalid backup name")
    return p


@router.get("/backup/files")
async def backup_files(state: AppState = Depends(get_state)):
    if state.backup is None:
        return {"files": [], "last_run": None, "interval_hours": 0, "keep": 0}
    return {"files": state.backup.list_files(), "last_run": state.backup.last_run,
            "interval_hours": state.settings.backup_hours, "keep": state.settings.backup_keep}


@router.post("/backup/run")
async def backup_run(state: AppState = Depends(get_state)):
    if state.backup is None:
        raise HTTPException(400, "Backup task not running")
    path = await state.backup.run_once()
    import os
    return {"created": os.path.basename(path)}


@router.get("/backup/file/{name}")
async def backup_get_file(name: str, state: AppState = Depends(get_state)):
    p = _safe_backup_path(state, name)
    import os
    if not os.path.exists(p):
        raise HTTPException(404, "Backup not found")
    return FileResponse(p, filename=os.path.basename(p), media_type="application/octet-stream")


@router.delete("/backup/file/{name}")
async def backup_delete_file(name: str, state: AppState = Depends(get_state)):
    import os
    p = _safe_backup_path(state, name)
    try:
        os.remove(p)
    except OSError:
        raise HTTPException(404, "Backup not found")
    return {"deleted": True}


@router.post("/backup/restore/{name}")
async def backup_restore_file(name: str, state: AppState = Depends(get_state)):
    import os
    p = _safe_backup_path(state, name)
    if not os.path.exists(p):
        raise HTTPException(404, "Backup not found")
    await state.db.restore_from(p)
    await _after_restore(state)
    return {"restored": os.path.basename(p)}


@router.post("/backup/restore-upload")
async def backup_restore_upload(request: Request, state: AppState = Depends(get_state)):
    import os
    import tempfile
    try:
        form = await request.form()
    except Exception:  # python-multipart missing / bad form
        raise HTTPException(400, "File upload support unavailable on this build")
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(400, "No file provided")
    data = await upload.read()
    if data[:16] != b"SQLite format 3\x00":
        raise HTTPException(400, "That doesn't look like a SQLite database file")
    tmp = os.path.join(tempfile.gettempdir(), "marquee-restore-upload.db")
    with open(tmp, "wb") as fh:
        fh.write(data)
    try:
        await state.db.restore_from(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    await _after_restore(state)
    return {"restored": True, "bytes": len(data)}


# ------------------------------------------------------------------- webhooks
def _public_webhook(wh: dict | None, state: AppState | None = None) -> dict | None:
    """A webhook for the console. A Discord address is a secret: it comes back blank, with a hint
    (``url_hint``: the host and "••••"), ``discord: true`` and ``where`` (its channel and server,
    once Marquee has looked them up; GET /webhooks/{id}/discord looks them up now). Other
    addresses come back as they are."""
    if wh is None:
        return None
    from ..webhooks import is_discord, url_hint

    if is_discord(wh.get("url") or ""):
        mgr = getattr(state, "webhooks", None) if state is not None else None
        where = mgr.where(wh["id"]) if mgr is not None else None
        if where is None and mgr is not None and state is not None:
            state.spawn(mgr.discord_info(wh["id"]), "marquee-webhook-where")   # for the next answer
        return {**wh, "url": "", "url_hint": url_hint(wh["url"]), "discord": True, "where": where}
    return {**wh, "url_hint": "", "discord": False, "where": None}


@router.get("/webhooks")
async def webhooks_list(state: AppState = Depends(get_state)):
    return {"webhooks": [_public_webhook(w, state) for w in await state.db.list_webhooks()], "events": list(_WH_EVENTS)}


@router.post("/webhooks")
async def webhooks_create(body: WebhookIn, state: AppState = Depends(get_state)):
    _validate_webhook(body)
    wid = await state.db.create_webhook(body.model_dump())
    return _public_webhook(await state.db.get_webhook(wid), state)


@router.put("/webhooks/{wid}")
async def webhooks_update(wid: int, body: WebhookIn, state: AppState = Depends(get_state)):
    current = await state.db.get_webhook(wid)
    if not current:
        raise HTTPException(404, "Webhook not found")
    if not body.url.strip():                   # a blank address keeps the saved one (it isn't sent back)
        body.url = current.get("url") or ""
    _validate_webhook(body)
    await state.db.update_webhook(wid, body.model_dump())
    if state.webhooks is not None:
        state.webhooks.forget_where(wid)               # the address may have changed
    return _public_webhook(await state.db.get_webhook(wid), state)


@router.get("/webhooks/{wid}/discord")
async def webhooks_discord_info(wid: int, state: AppState = Depends(get_state)):
    """The Discord channel and server a webhook posts to (never its address)."""
    if state.webhooks is None:
        raise HTTPException(400, "Webhook manager not running")
    return await state.webhooks.discord_info(wid)


@router.delete("/webhooks/{wid}")
async def webhooks_delete(wid: int, state: AppState = Depends(get_state)):
    await state.db.delete_webhook(wid)
    return {"deleted": True}


@router.post("/webhooks/{wid}/test")
async def webhooks_test(wid: int, state: AppState = Depends(get_state)):
    if state.webhooks is None:
        raise HTTPException(400, "Webhook manager not running")
    return await state.webhooks.test(wid)


from ..webhooks import EVENT_TYPES as _WH_EVENTS  # noqa: E402 - one list, so the UI's options all save


def _validate_webhook(body: WebhookIn) -> None:
    if not body.name.strip() or not body.url.strip():
        raise HTTPException(422, "Name and URL are required")
    if body.trigger_type == "event" and body.event_type not in _WH_EVENTS:
        raise HTTPException(422, f"event_type must be one of {_WH_EVENTS}")
    if body.trigger_type == "scheduled" and not (body.schedule or "").strip():
        raise HTTPException(422, "A cron schedule is required for scheduled webhooks")
    if body.filters is not None:
        source = body.filters.get("source") or ""
        tags = body.filters.get("tags") or []
        if source not in ("", "sonarr", "radarr"):
            raise HTTPException(422, "From must be Sonarr, Radarr or both")
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise HTTPException(422, "Tags must be a list of tag names")
        body.filters = {"source": source, "tags": [t.strip() for t in tags if t.strip()][:50]}


@router.get("/about")
async def about(state: AppState = Depends(get_state)):
    import platform
    import sys

    from .. import __version__

    total_plays = None
    try:
        cur = await state.db.conn.execute("SELECT COUNT(*) c FROM playbacks")
        total_plays = (await cur.fetchone())["c"]
    except Exception:
        pass
    return {
        "name": "Marquee",
        "version": __version__,
        "maker": "Desync Studios",
        "copyright": "© 2026 Desync Studios",
        "tagline": "The One Stop for Admins",
        "description": "A self-hosted Jellyfin admin console and Discord embed studio — "
                       "feature parity with Jellystat, plus a built-in Discord bot and embed builder.",
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "bot_connected": bool(state.bot and state.bot.is_ready()),
        "total_playbacks": total_plays,
        "links": [
            {"label": "Jellystat (feature reference, MIT)", "url": "https://github.com/CyferShepard/Jellystat"},
            {"label": "Jellyfin", "url": "https://jellyfin.org"},
        ],
    }


@router.get("/tokens")
async def tokens():
    return TOKEN_CATALOG


@router.get("/discord/overview")
async def discord_overview(state: AppState = Depends(get_state)):
    bot = state.bot
    if not bot or not bot.is_ready():
        st = state.bot_runner.status()
        return {"ready": False, "user": None, "invite_url": st.get("invite_url"), "guilds": [],
                "has_token": bool(state.discord_token), "token_source": state.discord_token_source,
                "bot_state": st["state"], "bot_error": st.get("error") or "",
                "desktop": os.environ.get("MARQUEE_DESKTOP") == "1"}
    user = bot.user
    invite_url = None
    if user:
        from urllib.parse import quote
        invite_url = (
            "https://discord.com/oauth2/authorize?client_id=" + str(user.id)
            + "&scope=" + quote("bot applications.commands")
            + "&permissions=314368"
        )
    guilds = []
    for guild in bot.guilds:
        emojis = []
        for emoji in getattr(guild, "emojis", []):
            if not getattr(emoji, "available", True):
                continue
            animated = bool(getattr(emoji, "animated", False))
            markup = f"<{'a' if animated else ''}:{emoji.name}:{emoji.id}>"
            emojis.append({"id": str(emoji.id), "name": emoji.name, "animated": animated, "markup": markup, "url": str(emoji.url)})
        guilds.append({
            "id": str(guild.id),
            "name": guild.name,
            "icon": str(guild.icon.url) if guild.icon else None,
            "owner": str(guild.owner) if guild.owner else None,
            "channels": len(getattr(guild, "text_channels", [])),
            "emojis": emojis,
        })
    return {"ready": True, "user": str(user) if user else None, "user_id": str(user.id) if user else None,
            "guild_id": str(state.discord_guild_id) if state.discord_guild_id else None, "invite_url": invite_url,
            "guilds": guilds, "has_token": True, "token_source": state.discord_token_source, "bot_state": "online"}


@router.get("/channels")
async def channels(state: AppState = Depends(get_state)):
    bot = state.bot
    out: list[dict] = []
    if bot and bot.is_ready():
        for guild in bot.guilds:
            for ch in getattr(guild, "text_channels", []):
                out.append({"id": str(ch.id), "name": f"#{ch.name}", "guild": guild.name})
    return out


# -------------------------------------------------------------------- seerr
@router.post("/seerr/test")
async def seerr_test(body: dict, state: AppState = Depends(get_state)):
    from ..seerr import SeerrClient
    client = SeerrClient()
    client.configure((body.get("url") or state.settings.seerr_url or "").rstrip("/"), body.get("api_key") or state.settings.seerr_api_key or "")
    try:
        return await client.test_connection()
    finally:
        await client.close()


@router.get("/seerr/overview")
async def seerr_overview(state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        return {"configured": False, "connected": False}
    try:
        d = await state.seerr.overview()
        users = d.get("users") or {}
        req = d.get("requests") or {}
        results = req.get("results") if isinstance(req, dict) else []
        return {
            "configured": True, "connected": True,
            "base_url": state.seerr.base_url,
            "main": d.get("main") or {},
            "users": users.get("results", users if isinstance(users, list) else []),
            "requests": results or [],
            "counts": {
                "users": users.get("pageInfo", {}).get("results") if isinstance(users, dict) else None,
                "requests": req.get("pageInfo", {}).get("results") if isinstance(req, dict) else None,
            },
        }
    except Exception as exc:  # noqa: BLE001
        return {"configured": True, "connected": False, "error": str(exc)}


@router.get("/seerr/capabilities")
async def seerr_capabilities(state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        return {"configured": False, "manage_requests": False, "manage_users": False}
    try:
        return await state.seerr.capabilities()
    except Exception as exc:  # noqa: BLE001
        return {"configured": True, "error": str(exc), "manage_requests": False, "manage_users": False}


@router.get("/seerr/requests")
async def seerr_requests(status: str = "all", state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    return await state.seerr.get_requests(status=status)


@router.post("/seerr/requests/{request_id}/{status}")
async def seerr_request_status(request_id: int, status: str, state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    return await state.seerr.set_request_status(request_id, status)


@router.get("/seerr/requests/{request_id}")
async def seerr_request_detail(request_id: int, state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    return await state.seerr.get_request(request_id)


@router.get("/seerr/users")
async def seerr_users(state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    return await state.seerr.get_users()


@router.post("/seerr/users/{user_id}/permissions")
async def seerr_user_permissions(user_id: int, body: dict, state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    try:
        perms = int(body.get("permissions"))
    except (TypeError, ValueError):
        raise HTTPException(422, "permissions must be an integer")
    return await state.seerr.set_user_permissions(user_id, perms)


@router.delete("/seerr/users/{user_id}")
async def seerr_delete_user(user_id: int, state: AppState = Depends(get_state)):
    if state.seerr is None or not state.seerr.configured:
        raise HTTPException(400, "Seerr is not configured")
    return await state.seerr.delete_user(user_id)


# ------------------------------------------------------------------ templates
@router.get("/templates")
async def list_templates(state: AppState = Depends(get_state)):
    return await state.db.list_templates()


@router.get("/templates/default/{panel_type}")
async def template_default(panel_type: str):
    _check_type(panel_type)
    return {"type": panel_type, "spec": default_spec(panel_type).model_dump()}


@router.post("/templates")
async def create_template(body: TemplateIn, state: AppState = Depends(get_state)):
    _check_type(body.type)
    spec = _validate_spec(body.spec)
    tid = await state.db.create_template(body.name.strip() or "Untitled", body.type, spec.model_dump())
    return await state.db.get_template(tid)


@router.get("/templates/{template_id}")
async def get_template(template_id: int, state: AppState = Depends(get_state)):
    tmpl = await state.db.get_template(template_id)
    if not tmpl:
        raise HTTPException(status_code=404, detail="Template not found")
    return tmpl


@router.put("/templates/{template_id}")
async def update_template(template_id: int, body: TemplateIn, state: AppState = Depends(get_state)):
    existing = await state.db.get_template(template_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Template not found")
    spec = _validate_spec(body.spec)
    await state.db.update_template(template_id, body.name.strip() or existing["name"], spec.model_dump())
    return await state.db.get_template(template_id)


@router.delete("/templates/{template_id}")
async def delete_template(template_id: int, state: AppState = Depends(get_state)):
    await state.db.delete_template(template_id)
    return {"ok": True}


# --------------------------------------------------------------------- panels
@router.get("/panels")
async def list_panels(state: AppState = Depends(get_state)):
    return await state.db.list_panels()


@router.post("/panels")
async def create_panel(body: PanelIn, state: AppState = Depends(get_state)):
    _check_type(body.type)
    pid = await state.db.create_panel(
        name=body.name.strip() or body.type,
        type_=body.type,
        channel_id=body.channel_id,
        template_id=body.template_id,
        interval=max(10, int(body.interval)),
        enabled=body.enabled,
    )
    return await state.db.get_panel(pid)


@router.put("/panels/{panel_id}")
async def update_panel(panel_id: int, body: PanelIn, state: AppState = Depends(get_state)):
    existing = await state.db.get_panel(panel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Panel not found")
    _check_type(body.type)
    await state.db.update_panel(
        panel_id,
        name=body.name.strip() or existing["name"],
        type=body.type,
        channel_id=body.channel_id,
        template_id=body.template_id,
        interval=max(10, int(body.interval)),
        enabled=body.enabled,
    )
    return await state.db.get_panel(panel_id)


PANEL_BOT_OFFLINE = ("Your own Discord bot isn't online, so Marquee can't take this panel's message down in "
                     "Discord. Start the bot first, or remove it anyway and delete the message in Discord yourself.")


@router.delete("/panels/{panel_id}")
async def delete_panel(panel_id: int, force: bool = False, state: AppState = Depends(get_state)):
    """Remove a panel and take its Discord message(s) down.

    Only the bot can delete its messages, so when the panel has one up and the bot isn't online
    (stopped, or on standby while the shared bot posts) this refuses instead of leaving the message
    in Discord for good. ``?force=true`` removes the panel anyway.
    """
    from ..bot.panels import _load_messages, delete_all_panel_messages

    panel = await state.db.get_panel(panel_id)
    if panel:
        posted = bool(panel.get("message_id")) or bool(_load_messages(panel))
        bot = state.bot
        if posted and not force and not (bot is not None and bot.is_ready()):
            raise HTTPException(status_code=409, detail=PANEL_BOT_OFFLINE)
        await delete_all_panel_messages(state, panel)
        await state.db.delete_panel(panel_id)
    return {"ok": True}


@router.post("/panels/{panel_id}/push")
async def push_panel(panel_id: int, state: AppState = Depends(get_state)):
    from ..bot.panels import PanelError, refresh_panel

    panel = await state.db.get_panel(panel_id)
    if not panel:
        raise HTTPException(status_code=404, detail="Panel not found")
    try:
        return await refresh_panel(state, panel, force=True)
    except PanelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------- Discord uploads
_ALLOWED_UPLOAD_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _discord_upload_dir(state: AppState):
    path = os.path.join(state.config.config_dir, "uploads", "discord")
    os.makedirs(path, exist_ok=True)
    return path


@router.post("/discord/uploads")
async def discord_upload_image(request: Request, state: AppState = Depends(get_state)):
    try:
        form = await request.form()
    except Exception:
        raise HTTPException(400, "File upload support unavailable on this build")
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(400, "No image file provided")
    content_type = str(getattr(upload, "content_type", "") or "").lower()
    if content_type not in _ALLOWED_UPLOAD_TYPES:
        raise HTTPException(415, "Upload a PNG, JPEG, WebP, or GIF image")
    raw = await upload.read()
    if not raw:
        raise HTTPException(400, "The uploaded image is empty")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(413, "Images are limited to 8 MB")
    try:
        from PIL import Image
        from io import BytesIO
        with Image.open(BytesIO(raw)) as im:
            im.verify()
    except Exception:
        raise HTTPException(400, "That file is not a valid image")
    original = os.path.basename(str(getattr(upload, "filename", "image") or "image"))
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(original)[0]).strip("-_")[:40] or "image"
    ext = _ALLOWED_UPLOAD_TYPES[content_type]
    filename = f"{stem}-{secrets.token_hex(6)}{ext}"
    path = os.path.join(_discord_upload_dir(state), filename)
    with open(path, "wb") as fh:
        fh.write(raw)
    return {"ok": True, "filename": filename, "ref": f"local://{filename}", "url": f"/api/discord/uploads/{filename}", "size": len(raw), "content_type": content_type}


@router.get("/discord/uploads/{filename}")
async def discord_upload_get(filename: str, state: AppState = Depends(get_state)):
    safe = os.path.basename(filename)
    path = os.path.join(_discord_upload_dir(state), safe)
    if safe != filename or not os.path.isfile(path):
        raise HTTPException(404, "Image not found")
    return FileResponse(path, media_type={v: k for k, v in _ALLOWED_UPLOAD_TYPES.items()}.get(os.path.splitext(safe)[1].lower(), "application/octet-stream"))


# -------------------------------------------------------------------- preview
@router.post("/preview")
async def preview(body: PreviewIn, state: AppState = Depends(get_state)):
    _check_type(body.type)
    spec = _validate_spec(body.spec)
    ctx = await build_context(state)
    res = render_embed(spec, ctx, body.type)
    import base64

    def _data_uri(img: bytes | None):
        if not img:
            return None
        mime = "image/jpeg" if img[:3] == b"\xff\xd8\xff" else "image/png"
        return {"url": f"data:{mime};base64," + base64.b64encode(img).decode()}

    def _local_upload_data(ref: str):
        from pathlib import Path
        from mimetypes import guess_type
        name = ref[len("local://"):] if isinstance(ref, str) and ref.startswith("local://") else ""
        path = Path(state.config.config_dir) / "uploads" / "discord" / os.path.basename(name)
        if not path.is_file():
            return None
        data = base64.b64encode(path.read_bytes()).decode()
        mime = guess_type(path.name)[0] or "application/octet-stream"
        return {"url": f"data:{mime};base64,{data}"}

    def _materialize_local_images(value):
        if isinstance(value, dict):
            for k, v in list(value.items()):
                if k in ("image", "thumbnail") and isinstance(v, dict) and isinstance(v.get("url"), str) and v["url"].startswith("local://"):
                    local = _local_upload_data(v["url"])
                    if local:
                        value[k] = local
                elif k == "top_image" and isinstance(v, str) and v.startswith("local://"):
                    local = _local_upload_data(v)
                    if local:
                        value[k] = local["url"]
                else:
                    _materialize_local_images(v)
        elif isinstance(value, list):
            for v in value:
                _materialize_local_images(v)

    if res.pop("attach_storage", False):
        # Inline the generated PNG as a data URI so the web preview matches Discord.
        from ..render.storage_image import render_storage_image

        sr = res.pop("storage_render", None) or {}
        # Pillow is CPU-bound: keep it off the event loop (this runs on every builder keystroke).
        res["embed"]["image"] = _data_uri(await asyncio.to_thread(render_storage_image, sr.get("storage"), sr.get("opts") or {}))
    elif res.pop("attach_nowplaying", False):
        from ..render.nowplaying_image import render_playhead_image

        nr = res.pop("np_render", None) or {}
        s = nr.get("session") or {}
        opts = nr.get("opts") or {}
        backdrop = None
        if opts.get("use_backdrop") and state.jellyfin and s.get("_bd_id"):
            backdrop = await state.jellyfin.fetch_image_bytes(s["_bd_id"], s.get("_bd_tag"), kind="Backdrop", index=0)
        res["embed"]["image"] = _data_uri(await asyncio.to_thread(render_playhead_image, backdrop, s, opts))
    else:
        res.pop("storage_render", None)
        res.pop("np_render", None)
    _materialize_local_images(res)
    if body.shared:
        # The shared bot leaves the Jellyfin link out unless it's turned on (privacy); so does its preview.
        from .. import discord_shared
        from ..discord_shared_post import strip_jellyfin_links

        shared = discord_shared.get(state)
        await shared.ensure_loaded()
        jf = getattr(state, "jellyfin", None)
        if not shared.jellyfin_link and jf is not None and hasattr(jf, "owns_url"):
            res = strip_jellyfin_links(res, jf)
    return res


@router.post("/announce")
async def announce(body: AnnounceIn, state: AppState = Depends(get_state)):
    from ..bot.panels import PanelError, send_oneoff

    spec = _validate_spec(body.spec)
    ctx = await build_context(state)
    result = render_embed(spec, ctx, "announcement")
    try:
        return await send_oneoff(state, body.channel_id, result)
    except PanelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --------------------------------------------- Discord settings, setup, identity
# Kept in their own modules; mounted here so everything stays under /api.
from .device_api import router as _device_router  # noqa: E402
from .discord_api import router as _discord_router  # noqa: E402
from .arr_api import router as _arr_router  # noqa: E402
from .updates_api import router as _updates_router  # noqa: E402
from .discord_own_api import router as _discord_own_router  # noqa: E402
from .discord_shared_api import router as _discord_shared_router  # noqa: E402
from .setup import router as _setup_router  # noqa: E402

router.include_router(_device_router)
router.include_router(_discord_router)
router.include_router(_discord_own_router)
router.include_router(_arr_router)
router.include_router(_updates_router)
router.include_router(_discord_shared_router)
router.include_router(_setup_router)
