"""Update notices in the console: GET /api/updates, and POST /api/updates/check for "Check now".

The contract is ``docs/setup-api.md#update-notices``. Behind the sign-in gate like the rest of /api.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from .. import updates

router = APIRouter()


@router.get("/updates")
async def get_updates(request: Request):
    return updates.get(request.app.state.marquee).view()


@router.post("/updates/check")
async def check_updates(request: Request):
    return await updates.get(request.app.state.marquee).check(manual=True)
