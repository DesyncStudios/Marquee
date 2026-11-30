"""First-run setup API and the no-secrets identity endpoint.

The web setup screens and the Marquee desktop app drive the same JSON calls;
the contract is written down in ``docs/setup-api.md``.

Who may set up a fresh server:

* Only a request that reaches Marquee directly on the network (see
  ``auth.setup_refusal``): no proxy or tunnel, a private client address, a
  local Host name, no foreign Origin.
* The first device to save a step claims setup. Until it finishes, or goes
  quiet for 15 minutes, other devices get "setup is under way on another
  device". A restart releases it too. The claim is a token in a cookie
  (browsers) or the ``X-Setup-Token`` header (apps).
* The password is the second step. From then on the normal sign-in protects
  every setup call as well.
* Setup closes for good at ``finish``.
"""
from __future__ import annotations

import hmac
import logging
import secrets
import time

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from .. import __version__
from ..jellyfin import setup as jfsetup
from . import auth as authmod
from .device_api import make_device_token, signed_in
from .discord_api import discord_view, save_discord_config
from .errors import Problem, answers

log = logging.getLogger("marquee.setup")
router = APIRouter()

API_VERSION = 2
CLAIM_COOKIE = "mq_setup"
CLAIM_HEADER = "x-setup-token"
CLAIM_IDLE = 15 * 60


def _state(request: Request):
    return request.app.state.marquee


def _guard(request: Request):
    """Refuse a setup call that isn't allowed. Returns the state."""
    state = _state(request)
    if state.setup_done:
        raise Problem("Setup is already done.", "done", 409)
    why = authmod.setup_refusal(request)
    if why:
        raise Problem(authmod.SETUP_REFUSALS[why], why, 403)
    ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        raise Problem("Send JSON (Content-Type: application/json).", "json", 415)
    return state


# -------------------------------------------------------------------- claim
def _live_claim(state) -> dict:
    claim = getattr(state, "setup_claim", None) or {}
    if claim and claim.get("until", 0) < time.monotonic():
        state.setup_claim = claim = {}
    return claim


def _claim_token(request: Request) -> str:
    return request.cookies.get(CLAIM_COOKIE) or (request.headers.get(CLAIM_HEADER) or "").strip()


def _holds(request: Request, claim: dict) -> bool:
    tok = _claim_token(request)
    return bool(claim and tok and hmac.compare_digest(tok.encode(), str(claim.get("token", "")).encode()))


async def _hold_claim(request: Request, response: Response, state) -> str | None:
    """Make sure this client is the one running setup.

    Returns a new setup token when this call just claimed it (the answer then
    carries ``setup_token``), None when it already held it.
    """
    claim = _live_claim(state)
    now = time.monotonic()
    if claim:
        if _holds(request, claim) or (state.auth_hash and await signed_in(request, state)):
            claim["until"] = now + CLAIM_IDLE
            return None
        left = max(60, int(claim["until"] - now))
        raise Problem("Setup is under way on another device. Finish it there, or restart Marquee to start over "
                      f"here (or wait {authmod.wait_text(left)}).", "claimed", 409)
    token = secrets.token_urlsafe(24)
    state.setup_claim = {"token": token, "until": now + CLAIM_IDLE}
    response.set_cookie(CLAIM_COOKIE, token, max_age=CLAIM_IDLE, httponly=True, samesite="strict",
                        path="/api/setup", secure=authmod.is_https(request))
    return token


def _release_if_new(state, token: str | None) -> None:
    """A call that claimed setup and then failed gives the claim back (its answer carries no cookie)."""
    if token and (getattr(state, "setup_claim", None) or {}).get("token") == token:
        state.setup_claim = {}


def _claimed(out: dict, token: str | None) -> dict:
    if token:
        out["setup_token"] = token
    return out


def _set_session(request: Request, response: Response, state) -> None:
    response.set_cookie(authmod.COOKIE_NAME, authmod.make_token(state.auth_secret), max_age=authmod.DEFAULT_TTL,
                        httponly=True, samesite="lax", path="/", secure=authmod.is_https(request))


# -------------------------------------------------------------------- state
def _edition(state) -> str:
    from ..config import in_docker

    return "desktop" if state.desktop else "docker" if in_docker() else "python"


def _step(state, name: str) -> str:
    return ((state.setup_meta.get("steps") or {}).get(name) or {}).get("state") or ""


def _steps(state) -> dict:
    s = state.settings
    jf_done = bool(s.jellyfin_internal_url and s.jellyfin_api_key)
    view = discord_view(state)
    pw_skipped = _step(state, "password") == "skipped" and not state.auth_hash
    dc_skipped = _step(state, "discord") == "skipped" and not view["has_token"]
    return {
        "jellyfin": {"done": jf_done, "url": s.jellyfin_internal_url if jf_done else "",
                     "public_url": s.jellyfin_public_url, "name": state.identity.get("server_name") or ""},
        "password": {"done": bool(state.auth_hash) or pw_skipped, "set": bool(state.auth_hash),
                     "skipped": pw_skipped, "min_length": authmod.MIN_PASSWORD},
        "discord": {"done": view["has_token"] or dc_skipped, "skipped": dc_skipped,
                    "has_token": view["has_token"], "token_source": view["token_source"],
                    "editable": view["editable"]["token"], "bot": view["bot"]},
    }


def _next(steps: dict) -> str:
    for name in ("jellyfin", "password", "discord"):
        if not steps[name]["done"]:
            return name
    return "finish"


def _jellyfin_ready(state) -> bool:
    return bool(state.settings.jellyfin_internal_url and state.settings.jellyfin_api_key)


# -------------------------------------------------------------------- calls
@router.get("/setup")
async def setup_status(request: Request):
    """Where setup stands, and whether this client may run it. No secrets."""
    state = _state(request)
    done = state.setup_done
    why = None if done else authmod.setup_refusal(request)
    steps = None if done else _steps(state)
    claim = {} if done else _live_claim(state)
    return {
        "ok": True,
        "done": done,
        "allowed": not done and why is None,
        "refusal": {"code": why, "message": authmod.SETUP_REFUSALS[why]} if why else None,
        "claimed": bool(claim), "mine": _holds(request, claim),
        "next": None if done else _next(steps),
        "steps": steps,
        "app": "marquee", "version": __version__, "api": API_VERSION,
        "server_name": state.server_name, "edition": _edition(state),
    }


@router.post("/setup/jellyfin/detect")
@answers
async def setup_detect(request: Request):
    """Where Jellyfin answers, as seen from this server. Saves nothing."""
    state = _guard(request)
    host = jfsetup.host_from_header(request.headers.get("host"))
    return {"ok": True, **await jfsetup.detect(host, state.settings.jellyfin_internal_url)}


@router.post("/setup/jellyfin/test")
@answers
async def setup_test(request: Request, body: dict):
    """``{"url", "api_key"?}``: is Jellyfin there (and does it take the key)? Saves nothing."""
    _guard(request)
    body = body or {}
    url = jfsetup.normalize_url(body.get("url") or "")
    if not url:
        raise Problem("Enter Jellyfin's address, like http://192.168.1.50:8096.", "url")
    try:
        info = await jfsetup.check(url, (body.get("api_key") or "").strip())
    except jfsetup.SetupError as exc:
        raise Problem(str(exc), "jellyfin") from None
    return {"ok": True, "url": info["url"], "name": info.get("name"), "version": info.get("version"),
            "product": info.get("product"), "key_ok": bool(body.get("api_key"))}


@router.post("/setup/jellyfin")
@answers
async def setup_jellyfin(request: Request, response: Response, body: dict):
    """Connect Jellyfin: ``{"url", "method": "signin"|"key", "username", "password", "api_key", "public_url"}``."""
    state = _guard(request)
    claimed = await _hold_claim(request, response, state)
    try:
        body = body or {}
        url = jfsetup.normalize_url(body.get("url") or "")
        if not url:
            raise Problem("Enter Jellyfin's address, like http://192.168.1.50:8096.", "url")
        public = (body.get("public_url") or "").strip()
        if public:
            public = jfsetup.normalize_url(public)
            if not public:
                raise Problem("The public address must start with http:// or https://.", "public_url")
        method = (body.get("method") or ("key" if body.get("api_key") else "signin")).lower()
        device = "marquee-server-" + str(state.identity.get("id") or "setup")
        try:
            if method == "key":
                key = (body.get("api_key") or "").strip()
                if not key:
                    raise Problem("Paste the API key.", "api_key")
                info = await jfsetup.check(url, key)
            elif method == "signin":
                info = await jfsetup.sign_in(url, body.get("username") or "", body.get("password") or "", device)
                key = info.pop("key")
            else:
                raise Problem("method is 'signin' or 'key'.", "method")
        except jfsetup.SetupError as exc:
            raise Problem(str(exc), "jellyfin") from None
        new = state.settings.model_copy(update={
            "jellyfin_internal_url": info["url"], "jellyfin_api_key": key,
            "jellyfin_public_url": public.rstrip("/"), "server_type": info.get("server_type") or "jellyfin",
        })
        await state.save_settings(new)
        await state.set_server_name(info.get("name") or "")
        await state.mark_setup_step("jellyfin")
        if state.library_sync is not None:  # first library scan now, not in six hours
            state.spawn(state.library_sync.sync(), "marquee-libsync-setup")
        log.info("Setup: connected to Jellyfin %s at %s", info.get("version") or "", info["url"])
        return _claimed({"ok": True, "url": info["url"], "name": info.get("name"), "version": info.get("version"),
                         "product": info.get("product"), "public_url": new.jellyfin_public_url}, claimed)
    except Exception:  # noqa: BLE001 - give the claim back, then answer as usual
        _release_if_new(state, claimed)
        raise


async def _apply_password(request: Request, response: Response, state, body: dict) -> dict:
    """Set the password from ``body`` (or record a skip). Shared by the password step and finish."""
    if body.get("skip") or body.get("no_password"):
        await state.mark_setup_step("password", "skipped")
        return {"password": False}
    password = body.get("password") or ""
    if not password:
        raise Problem("Enter a password, or skip this step.", "password")
    problem = authmod.password_problem(password)
    if problem:
        raise Problem(problem, "password")
    await state.set_password(password)  # also signs every other session out
    _set_session(request, response, state)
    await state.mark_setup_step("password")
    out: dict = {"password": True}
    if body.get("device_name"):
        out["device"] = await make_device_token(state, body["device_name"])
    return out


@router.post("/setup/password")
@answers
async def setup_password(request: Request, response: Response, body: dict):
    """``{"password", "device_name"?}`` sets it (and signs this client in), or ``{"skip": true}``."""
    state = _guard(request)
    claimed = await _hold_claim(request, response, state)
    try:
        out = await _apply_password(request, response, state, body or {})
        if out["password"]:
            log.info("Setup: password set")
        return _claimed({"ok": True, **out}, claimed)
    except Exception:  # noqa: BLE001 - give the claim back, then answer as usual
        _release_if_new(state, claimed)
        raise


@router.post("/setup/discord")
@answers
async def setup_discord(request: Request, response: Response, body: dict):
    """Add the bot (``token``, ``guild_id``, ``admins``), or ``{"skip": true}``."""
    state = _guard(request)
    claimed = await _hold_claim(request, response, state)
    try:
        body = body or {}
        if body.get("skip"):
            await state.mark_setup_step("discord", "skipped")
            return _claimed({"ok": True, "skipped": True, **discord_view(state)}, claimed)
        if not state.discord_editable("token"):
            await state.mark_setup_step("discord")  # the container already sets it
            return _claimed({"ok": True, **discord_view(state)}, claimed)
        if not (body.get("token") or "").strip():
            raise Problem("Paste the bot token, or skip this step.", "token")
        out = await save_discord_config(state, {k: body[k] for k in ("token", "guild_id", "admins") if k in body})
        await state.mark_setup_step("discord")
        return _claimed(out, claimed)
    except Exception:  # noqa: BLE001 - give the claim back, then answer as usual
        _release_if_new(state, claimed)
        raise


@router.post("/setup/finish")
@answers
async def setup_finish(request: Request, response: Response, body: dict):
    """Closes setup for good. Needs Jellyfin, and the password step done or skipped
    (``password`` / ``no_password`` may also be sent here, in one go)."""
    state = _guard(request)
    claimed = await _hold_claim(request, response, state)
    try:
        body = body or {}
        if not _jellyfin_ready(state):
            raise Problem("Connect Jellyfin first.", "jellyfin", 409)
        out: dict = {}
        if body.get("password") or body.get("no_password"):
            out = await _apply_password(request, response, state, body)
        elif body.get("device_name") and state.auth_hash:
            out["device"] = await make_device_token(state, body["device_name"])
        if not (state.auth_hash or _step(state, "password") == "skipped"):
            raise Problem("Set a password, or skip that step, first.", "password", 409)
        await state.finish_setup()
        state.setup_claim = {}
        response.delete_cookie(CLAIM_COOKIE, path="/api/setup")
        log.info("Setup finished (%s).", "password on" if state.auth_hash else "no password")
        out.pop("password", None)
        return _claimed({"ok": True, "done": True, "password": bool(state.auth_hash), "next": "/", **out}, claimed)
    except Exception:  # noqa: BLE001 - give the claim back, then answer as usual
        _release_if_new(state, claimed)
        raise


@router.get("/identity")
async def identity(request: Request):
    """Tells the desktop app (or anything on the network) that this is a Marquee,
    without data or settings. Open to every origin, so a page can look too."""
    state = _state(request)
    body = {
        "app": "marquee", "name": state.server_name, "version": __version__, "api": API_VERSION,
        "id": state.identity.get("id") or "", "setup_needed": not state.setup_done,
        "setup_done": state.setup_done, "password": bool(state.auth_hash), "edition": _edition(state),
    }
    return JSONResponse(body, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})
