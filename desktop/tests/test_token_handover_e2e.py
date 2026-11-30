"""The bot-token handover end to end: the desktop app's own move_discord_token(), over real
HTTP, against Marquee's real server code (/api/discord/own, its token check and its DPAPI
storage in desktop mode). Only Discord is a stand-in (the server tests' fakes), so nothing
reaches the internet or any Discord server.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE.parent), str(ROOT), str(ROOT / "tests")]
# The throwaway data folder (never the real %LOCALAPPDATA%\Marquee) is set in conftest.py.
import marquee_desktop as md  # noqa: E402

helpers = pytest.importorskip("test_setup_api")
GOOD_TOKEN, OTHER_TOKEN, BAD_TOKEN, SERVER_ID = helpers.GOOD_TOKEN, helpers.OTHER_TOKEN, helpers.BAD_TOKEN, helpers.SERVER_ID
fakes = helpers.fakes   # the server tests' Discord stand-ins (an autouse fixture here too)


@pytest.fixture()
def marquee(monkeypatch):
    """Marquee's real API on a loopback port, in desktop mode, with a fresh state."""
    import uvicorn
    from fastapi import FastAPI

    from app.web.api import router

    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    monkeypatch.delenv("MARQUEE_RELAY_URL", raising=False)
    state = helpers.make_state()
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False,
                                           lifespan="off"))
    threading.Thread(target=server.run, daemon=True).start()
    end = time.monotonic() + 10
    while not server.started and time.monotonic() < end:
        time.sleep(0.02)
    yield state, port
    server.should_exit = True


def desk_with(port: int, token: str, monkeypatch):
    d = md.Desktop()
    d.local.port = port
    monkeypatch.setattr(d.local, "app_token", lambda refresh=False: "")   # no password on this Marquee
    d.prefs.token = token
    d.prefs["guild_id"] = SERVER_ID
    return d


def test_the_apps_token_moves_into_marquee_and_is_kept_encrypted(marquee, monkeypatch):
    state, port = marquee
    d = desk_with(port, GOOD_TOKEN, monkeypatch)
    try:
        assert d.move_discord_token() == ""
        assert state.discord_token == GOOD_TOKEN, "Marquee has it, and runs the bot with it"
        assert d.prefs.token == "" and d.prefs["guild_id"] == "", "the app's copy is gone"
        from app import dpapi
        saved = state.db.meta.get("discord", {})
        if dpapi.available():   # on Windows: never in plain text in Marquee's database
            assert saved.get("token_dpapi") and "token" not in saved and GOOD_TOKEN not in json.dumps(saved)
    finally:
        d.watch.stop()


def test_a_token_discord_turns_down_stays_with_the_app(marquee, monkeypatch):
    state, port = marquee
    d = desk_with(port, BAD_TOKEN, monkeypatch)
    try:
        assert d.move_discord_token() == "bad_token"
        assert d.prefs.token == BAD_TOKEN and not state.discord_token
    finally:
        d.watch.stop()


def test_discord_not_answering_keeps_the_apps_copy_for_another_try(marquee, monkeypatch):
    from app.bot import runner as botrunner

    state, port = marquee
    monkeypatch.setattr(botrunner, "TRANSPORT", helpers.discord_transport(fail=True))
    d = desk_with(port, GOOD_TOKEN, monkeypatch)
    try:
        assert d.move_discord_token() == "failed"
        assert d.prefs.token == GOOD_TOKEN and not state.discord_token
    finally:
        d.watch.stop()


def test_a_token_already_saved_in_marquee_wins(marquee, monkeypatch):
    import httpx

    state, port = marquee
    r = httpx.post(f"http://127.0.0.1:{port}/api/discord/own/token", json={"token": OTHER_TOKEN}, timeout=30,
                   headers={"User-Agent": "MarqueeDesktop/1.0.0"})
    assert r.status_code == 200, r.text   # pasted on the console's Discord page
    d = desk_with(port, GOOD_TOKEN, monkeypatch)
    try:
        assert d.move_discord_token() == ""
        assert state.discord_token == OTHER_TOKEN, "never overwritten"
        assert d.prefs.token == "", "the app's old copy is just removed"
    finally:
        d.watch.stop()
