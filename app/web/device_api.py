"""Device tokens for apps, the window hand-off, and the alerts feed.

* ``POST /api/auth/device`` gives an app (the Marquee desktop app) a long-lived
  token of its own, sent as ``Authorization: Bearer <token>``. It needs a
  password to exist, and a signed-in session, an existing token or that
  password. Tokens are kept with the API keys (Settings, API keys), where they
  can be revoked; ``DELETE /api/auth/device`` revokes the caller's own.
* ``POST /api/auth/handoff`` turns a token into a one-time code for
  ``GET /api/auth/desktop?code=...``, which signs the app's window in.
* ``GET /api/alerts?since=<cursor>`` is the tray's feed (see app/alerts.py).

``/api/auth/*`` is open in the auth gate (it is how you sign in), so these
check who is calling themselves.
"""
from __future__ import annotations

import secrets
import time

from fastapi import APIRouter, Request, Response

from . import auth as authmod
from .errors import Problem, answers

router = APIRouter()

DEVICE_PREFIX = "Device: "
HANDOFF_SECONDS = 60


def _state(request: Request):
    return request.app.state.marquee


def bearer(request: Request) -> str:
    """The token from ``Authorization: Bearer`` or ``x-api-token``, or ''."""
    h = (request.headers.get("authorization") or "").strip()
    if h[:7].lower() == "bearer ":
        return h[7:].strip()
    return (request.headers.get("x-api-token") or "").strip()


async def token_valid(state, token: str) -> bool:
    if not token:
        return False
    try:
        return bool(await state.db.api_key_valid(token))
    except Exception:  # noqa: BLE001
        return False


async def signed_in(request: Request, state) -> bool:
    """A session cookie or a token; with no password set, everyone is."""
    if not state.auth_hash:
        return True
    cookie = request.cookies.get(authmod.COOKIE_NAME)
    if cookie and state.auth_secret and authmod.check_token(state.auth_secret, cookie):
        return True
    return await token_valid(state, bearer(request))


def device_name(raw) -> str:
    name = " ".join(str(raw or "").split())[:80]
    return name or "An app"


async def revoke_device_tokens(state, keep: str = "") -> int:
    """Sign every app out (its token stops working), except the token ``keep``.

    After a password change, like the session cookies the new secret ends: a
    token someone minted with the old password goes too. API keys made in
    Settings for scripts are not app sign-ins and stay.
    """
    gone = 0
    for k in await state.db.list_api_keys():
        if str(k.get("name") or "").startswith(DEVICE_PREFIX) and not (keep and k.get("key") == keep):
            await state.db.delete_api_key(k["id"])
            gone += 1
    return gone


async def make_device_token(state, name: str) -> dict:
    token = "mqd_" + secrets.token_urlsafe(32)
    kid = await state.db.create_api_key(DEVICE_PREFIX + device_name(name), token)
    return {"id": kid, "name": device_name(name), "token": token}


@router.post("/auth/device")
@answers
async def device_create(request: Request, body: dict):
    """``{"name": "Marquee Desktop on DESK-PC", "password": "..."}`` (password not needed with a session or token)."""
    state = _state(request)
    body = body or {}
    if not state.auth_hash:
        raise Problem("Marquee has no password, so apps need no token: every call works without one. "
                      "Set a password first to give this app its own token.", "no_password", 409)
    if not await signed_in(request, state):
        password = body.get("password") or ""
        if not password:
            raise Problem("Enter Marquee's password.", "password", 401)
        from .api import _check_password  # the same throttle as the sign-in page
        from fastapi import HTTPException

        try:
            ok = await _check_password(request, state, password)
        except HTTPException as exc:  # locked out
            raise Problem(str(exc.detail), "locked", exc.status_code) from None
        if not ok:
            raise Problem("That password isn't right.", "password", 401)
    out = await make_device_token(state, body.get("name"))
    return {"ok": True, **out}


@router.delete("/auth/device")
@answers
async def device_revoke_own(request: Request):
    """An app forgets this server: its own token stops working."""
    state = _state(request)
    token = bearer(request)
    if not await token_valid(state, token):
        raise Problem("Send the token to revoke as Authorization: Bearer.", "token", 401)
    for k in await state.db.list_api_keys():
        if k.get("key") == token:
            await state.db.delete_api_key(k["id"])
    return {"ok": True}


@router.post("/auth/handoff")
@answers
async def handoff(request: Request):
    """A one-time code (60 s) that signs a window in at ``/api/auth/desktop?code=``."""
    state = _state(request)
    if not await signed_in(request, state):
        raise Problem("Sign in first, or send the app's token.", "auth", 401)
    codes = getattr(state, "handoff_codes", None)
    if codes is None:
        codes = state.handoff_codes = {}
    now = time.monotonic()
    for c, exp in list(codes.items()):
        if exp < now:
            codes.pop(c, None)
    code = secrets.token_urlsafe(24)
    codes[code] = now + HANDOFF_SECONDS
    return {"ok": True, "code": code, "expires_in": HANDOFF_SECONDS,
            "url": f"/api/auth/desktop?code={code}&next=/"}


@router.get("/alerts")
async def alerts(request: Request, since: str = ""):
    """New alerts after ``since`` (empty: everything held). Behind the sign-in gate."""
    feed = getattr(_state(request), "alerts", None)
    if feed is None:
        return {"cursor": "", "items": [], "reset": False}
    return feed.since(since)


def take_handoff_code(state, code: str) -> bool:
    """Use up a hand-off code. True when it was live."""
    import hmac

    codes = getattr(state, "handoff_codes", None) or {}
    now = time.monotonic()
    match = None
    for c, exp in list(codes.items()):
        if exp < now:
            codes.pop(c, None)
        elif code and hmac.compare_digest(c.encode(), code.encode()):
            match = c
    if match is None:
        return False
    codes.pop(match, None)
    return True
