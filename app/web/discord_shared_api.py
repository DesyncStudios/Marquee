"""The shared Marquee bot's calls (development only since 1.0.0).

1.0.0 has no shared bot: everyone runs their own (app/web/discord_own_api.py,
``/api/discord/own``). Without a relay address (``MARQUEE_RELAY_URL``) these answer
as "not available"; the code stays for development. Every call is behind the
sign-in gate; every refusal is the usual ``{"ok": false, "code", "error", "detail"}``.
The client is :mod:`app.discord_relay`; the logic lives in :mod:`app.discord_shared`.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import discord_shared
from .errors import Problem, answers

router = APIRouter()


def _shared(request: Request) -> discord_shared.SharedDiscord:
    return discord_shared.get(request.app.state.marquee)


def _body(body) -> dict:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise Problem("Send the details as JSON.", "json", 400)
    return body


@router.get("/discord/shared")
@answers
async def shared_view(request: Request):
    return await _shared(request).view()


@router.delete("/discord/shared")
@answers
async def shared_forget(request: Request):
    return await _shared(request).forget()


@router.get("/discord/shared/channels")
@answers
async def shared_channels(request: Request):
    return {"channels": await _shared(request).channels()}


@router.post("/discord/shared/channel")
@answers
async def shared_channel(request: Request, body: dict | None = None):
    return await _shared(request).choose_channel(str(_body(body).get("channel_id") or ""))


@router.post("/discord/shared/test")
@answers
async def shared_test(request: Request):
    return await _shared(request).test()


@router.post("/discord/shared/items")
@answers
async def shared_items(request: Request, body: dict | None = None):
    b = _body(body)
    if not isinstance(b.get("on"), bool):
        raise Problem("Say whether to turn it on or off.", "on", 400)
    return await _shared(request).set_item(str(b.get("key") or ""), b["on"])


@router.post("/discord/shared/design")
@answers
async def shared_design(request: Request, body: dict | None = None):
    b = _body(body)
    return await _shared(request).set_design(str(b.get("key") or ""), b.get("template_id"))


@router.post("/discord/shared/jellyfin-link")
@answers
async def shared_jellyfin_link(request: Request, body: dict | None = None):
    b = _body(body)
    if not isinstance(b.get("on"), bool):
        raise Problem("Say whether to show the Jellyfin link or not.", "on", 400)
    return await _shared(request).set_jellyfin_link(b["on"])


@router.post("/discord/shared/clear")
@answers
async def shared_clear(request: Request):
    return await _shared(request).clear_messages()


@router.post("/discord/shared/finish")
@answers
async def shared_finish(request: Request):
    return await _shared(request).finish()


@router.post("/discord/shared/mode")
@answers
async def shared_mode(request: Request, body: dict | None = None):
    return await _shared(request).set_mode(str(_body(body).get("mode") or ""))
