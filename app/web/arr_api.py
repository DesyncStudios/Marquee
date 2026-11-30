"""Sonarr and Radarr in the console: test, status, tags and the one-click take-over.

The contract is ``docs/setup-api.md#sonarr-and-radarr``. All behind the sign-in gate. No answer
carries an API key or a Discord address.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..arr import arrivals, takeover
from ..arr.client import KINDS, ArrClient, ArrError, from_settings
from .errors import Problem, answers

router = APIRouter()


def _state(request: Request):
    return request.app.state.marquee


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise Problem("Choose Sonarr or Radarr.", "kind", 404)
    return kind


@router.post("/arr/{kind}/test")
@answers
async def arr_test(kind: str, request: Request, body: dict | None = None):
    """Test the address and key given (or the saved ones): GET /api/v3/system/status."""
    kind, body, s = _kind(kind), body or {}, _state(request).settings
    url = str(body.get("url") or getattr(s, f"{kind}_url", "") or "").strip().rstrip("/")
    key = str(body.get("api_key") or getattr(s, f"{kind}_api_key", "") or "").strip()
    async with ArrClient(kind, url, key) as c:
        return await c.test_connection()


@router.get("/arr/status")
@answers
async def arr_status(request: Request):
    return await arrivals.get(_state(request)).status()


@router.get("/arr/tags")
@answers
async def arr_tags(request: Request):
    """Each app's tag labels, for the webhook's "Only these tags"."""
    state, out = _state(request), {}
    for kind in KINDS:
        c = from_settings(state.settings, kind)
        try:
            out[kind] = sorted(set((await c.tags()).values())) if c.configured else []
        except ArrError:
            out[kind] = []
        finally:
            await c.close()
    return out


@router.get("/arr/takeover")
@answers
async def arr_takeover_preview(request: Request):
    return await takeover.preview(_state(request))


@router.post("/arr/takeover")
@answers
async def arr_takeover_run(request: Request, body: dict | None = None):
    body = body or {}
    turn_off = body.get("turn_off", True)
    if not isinstance(turn_off, bool):
        raise Problem("Say whether to turn their own Discord posts off.", "turn_off", 400)
    return await takeover.run(_state(request), turn_off=turn_off)
