"""Discord bot settings: token, server and admins, changed live.

``GET /api/discord/config`` says what is set and where it comes from, never the
token itself. ``POST /api/discord/config`` changes any of them and restarts the
bot when the token or server changed, so no container restart is needed.

Which value wins is decided in :mod:`app.state` (``discord_token``): a
container variable (``DISCORD_TOKEN``, ``GUILD_ID``) when it is set, otherwise
the value saved here. A field a variable sets is read-only here.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request

from ..bot import runner as botrunner
from .errors import Problem, answers

log = logging.getLogger("marquee.api")
router = APIRouter()

ENV_NAMES = {"token": "DISCORD_TOKEN", "guild_id": "GUILD_ID", "admins": "AUTHORIZED_USER_IDS"}


def _state(request: Request):
    return request.app.state.marquee


def locked_text(state, field: str) -> str:
    if state.desktop:
        return "The Marquee desktop app sets this. Change it there: Settings, Discord bot."
    name = ENV_NAMES[field]
    return (f"The container's {name} variable sets this, so it can't be changed here. Change it where the "
            f"container is set up (Portainer, Unraid, compose) and restart it, or remove the variable to "
            f"manage it here.")


def discord_view(state) -> dict:
    """What Settings and the setup screens show. No secrets."""
    return {
        "has_token": bool(state.discord_token),
        "token_source": state.discord_token_source,
        "guild_id": str(state.discord_guild_id or ""),
        "guild_source": state.discord_guild_source,
        "admins": [str(i) for i in (state.settings.authorized_user_ids or [])],
        "editable": {"token": state.discord_editable("token"), "guild_id": state.discord_editable("guild_id"),
                     "admins": True},
        "env": dict(ENV_NAMES),
        "desktop": state.desktop,
        "bot": state.bot_runner.status(),
    }


async def _wait_for_bot(state, seconds: float) -> None:
    """Give a (re)started bot a moment to sign in, so the answer can say how it went."""
    end = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < end:
        st = state.bot_runner.status()["state"]
        if st != "connecting":
            return
        await asyncio.sleep(0.25)


async def save_discord_config(state, body: dict, *, wait: float = 6.0, refuse_unreachable: bool = False) -> dict:
    """Apply a change from Settings or setup. Raises Problem with a message to show.

    Body keys, each optional: ``token`` (a new token), ``clear_token`` (true to
    remove the saved one and stop the bot), ``guild_id`` ('' to clear),
    ``admins`` (a list or a comma-separated string of user IDs). With ``refuse_unreachable``
    (the guided Discord page) a token Discord couldn't check is refused, not saved.
    """
    body = body or {}
    note = ""
    updates: dict = {}

    new_token = body.get("token")
    if new_token not in (None, "") or body.get("clear_token"):
        if not state.discord_editable("token"):
            raise Problem(locked_text(state, "token"), "locked", 409)
    if body.get("clear_token"):
        updates.update(token=None, bot_id=None, bot_name=None, bot_avatar=None)
    elif new_token not in (None, ""):
        token = botrunner.clean_token(new_token)
        problem = botrunner.token_problem(token)
        if problem:
            raise Problem(problem, "token")
        res = await botrunner.check_token(token)
        if res.get("reason") == "bad_token":
            raise Problem(res["error"], "bad_token")
        if res.get("ok"):
            updates.update(bot_id=res["id"], bot_name=res["name"], bot_avatar=res.get("avatar"))
        elif refuse_unreachable:
            raise Problem("Marquee can't reach Discord right now. Try again in a moment.", "unreachable", 503)
        else:  # Discord didn't answer: keep it, the bot keeps trying
            note = f"{res.get('error') or 'Discord did not answer.'} Saved anyway; the bot keeps trying."
            updates.update(bot_id=None, bot_name=None, bot_avatar=None)
        updates["token"] = token

    if "guild_id" in body:
        try:
            gid = botrunner.clean_id(body.get("guild_id"))
        except ValueError:
            raise Problem("A server ID is 17 to 20 digits. In Discord, turn on Developer Mode, then right-click "
                          "your server and pick Copy Server ID.", "guild_id") from None
        if not state.discord_editable("guild_id"):
            if gid != str(state.discord_guild_id or ""):
                raise Problem(locked_text(state, "guild_id"), "locked", 409)
        else:
            updates["guild_id"] = gid or None

    if "admins" in body:
        try:
            ids = botrunner.clean_ids(body.get("admins"))
        except ValueError:
            raise Problem("Admins are Discord user IDs: 17 to 20 digits each, with a comma between them.",
                          "admins") from None
        new_ids = [int(i) for i in ids]
        if new_ids != list(state.settings.authorized_user_ids or []):
            await state.save_settings(state.settings.model_copy(update={"authorized_user_ids": new_ids}))

    if updates:
        from ..dpapi import DpapiError

        try:
            await state.save_discord(**updates)
        except DpapiError:
            raise Problem("Windows couldn't keep the token safe on this PC, so it wasn't saved. Try again.",
                          "store", 500) from None
    restarted = await state.bot_runner.apply()
    if restarted and state.discord_token and wait:
        await _wait_for_bot(state, wait)
    out = {"ok": True, **discord_view(state), "restarted": bool(restarted)}
    if note:
        out["note"] = note
    return out


@router.get("/discord/config")
async def discord_config(request: Request):
    return {"ok": True, **discord_view(_state(request))}


@router.post("/discord/config")
@answers
async def discord_config_save(request: Request, body: dict):
    return await save_discord_config(_state(request), body)


@router.post("/discord/restart")
@answers
async def discord_restart(request: Request):
    """Reconnect the bot with the same token (after inviting it, or a network outage)."""
    state = _state(request)
    if not state.discord_token:
        raise Problem("There's no bot token yet.", "token")
    await state.bot_runner.apply(force=True)
    await _wait_for_bot(state, 6.0)
    return {"ok": True, **discord_view(state)}
