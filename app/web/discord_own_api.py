"""The console's simple Discord page with your own bot: /api/discord/own.

The contract is ``docs/setup-api.md#the-discord-page`` (from the console redesign's
discord-own-api.md). Every call is behind the sign-in gate; every refusal is the
usual ``{"ok": false, "code", "error", "detail"}`` with one plain sentence. The
logic lives in :mod:`app.discord_own`; the Advanced pages keep ``/api/discord/config``,
the panels and the designer.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import discord_own
from .errors import Problem, answers

router = APIRouter()


def _own(request: Request) -> discord_own.OwnDiscord:
    return discord_own.get(request.app.state.marquee)


def _body(body) -> dict:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise Problem("Send the details as JSON.", "json", 400)
    return body


@router.get("/discord/own")
@answers
async def own_view(request: Request):
    return await _own(request).view()


@router.delete("/discord/own")
@answers
async def own_remove(request: Request):
    return await _own(request).remove()


@router.post("/discord/own/token")
@answers
async def own_token(request: Request, body: dict | None = None):
    return await _own(request).set_token(str(_body(body).get("token") or ""))


@router.post("/discord/own/server")
@answers
async def own_server(request: Request, body: dict | None = None):
    return await _own(request).choose_server(str(_body(body).get("server_id") or ""))


@router.get("/discord/own/channels")
@answers
async def own_channels(request: Request):
    return {"channels": await _own(request).channels()}


@router.post("/discord/own/channel")
@answers
async def own_channel(request: Request, body: dict | None = None):
    return await _own(request).choose_channel(str(_body(body).get("channel_id") or ""))


@router.post("/discord/own/test")
@answers
async def own_test(request: Request):
    return await _own(request).test()


@router.post("/discord/own/items")
@answers
async def own_items(request: Request, body: dict | None = None):
    b = _body(body)
    if not isinstance(b.get("on"), bool):
        raise Problem("Say whether to turn it on or off.", "on", 400)
    channel_id = b.get("channel_id")
    if channel_id is not None and not isinstance(channel_id, (str, int)):
        raise Problem("Choose a channel for it.", "channel", 400)
    return await _own(request).set_item(str(b.get("key") or ""), b["on"], channel_id)


@router.post("/discord/own/design")
@answers
async def own_design(request: Request, body: dict | None = None):
    b = _body(body)
    return await _own(request).set_design(str(b.get("key") or ""), b.get("template_id"))


@router.post("/discord/own/clear")
@answers
async def own_clear(request: Request):
    return await _own(request).clear_messages()


@router.post("/discord/own/finish")
@answers
async def own_finish(request: Request):
    return await _own(request).finish()
