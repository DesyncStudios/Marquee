"""Discord webhook addresses are secrets (1.0.2): never returned whole by the API, never in a log
line, DPAPI-encrypted at rest in the desktop app; the console sees a hint and, on request, the
channel and server names. Every Discord post reads as Marquee (its name and avatar)."""
import asyncio
import json
import logging
import sys
from types import SimpleNamespace

import httpx
import pytest

from app import webhooks as wh_mod
from app.db import Database
from app.webhooks import AVATAR_URL, WebhookManager, url_hint

from test_setup_api import fakes, make_client, make_state  # noqa: F401 (fakes: autouse)

SECRET = "https://discord.com/api/webhooks/123456789012345678/TOKEN-abcdefghijklmnopqrstuvwxyz0123"
OTHER = "https://example.com/hooks/marquee"


@pytest.fixture
def real(tmp_path):
    state = make_state()
    db = Database(str(tmp_path / "marquee.db"))
    asyncio.run(db.connect())
    state.db = db
    return state, db


def body(**over):
    b = {"name": "Sonarr · TV", "url": SECRET, "method": "POST", "enabled": True, "trigger_type": "event",
         "event_type": "arr_arrival", "filters": {"source": "sonarr", "tags": ["tv"]}}
    b.update(over)
    return b


def test_the_api_never_returns_a_discord_address(real):
    state, db = real
    client = make_client(state)
    made = client.post("/api/webhooks", json=body()).json()
    assert made["url"] == "" and made["discord"] is True
    assert made["url_hint"] == "discord.com/api/webhooks/••••"
    assert made["filters"] == {"source": "sonarr", "tags": ["tv"]}
    listed = client.get("/api/webhooks").json()
    assert SECRET not in json.dumps(listed) and "TOKEN-" not in json.dumps(listed)
    assert "arr_arrival" in listed["events"]
    # an edit that leaves the address blank keeps the saved one
    r = client.put(f"/api/webhooks/{made['id']}", json=body(url="", name="Sonarr · Television"))
    assert r.status_code == 200 and r.json()["name"] == "Sonarr · Television"
    assert asyncio.run(db.get_webhook(made["id"]))["url"] == SECRET
    # other addresses are the person's own endpoint: shown as they are
    plain = client.post("/api/webhooks", json=body(url=OTHER, name="Mine")).json()
    assert plain["url"] == OTHER and plain["discord"] is False
    assert client.post("/api/webhooks", json=body(url="")).status_code == 422       # a new one needs an address


def test_the_console_learns_the_channel_and_server_not_the_address(real, monkeypatch):
    state, db = real
    wid = asyncio.run(db.create_webhook(body()))

    def discord(request):
        assert str(request.url) == SECRET
        return httpx.Response(200, json={"id": "123456789012345678", "name": "Sonarr", "channel_id": "456",
                                         "guild_id": "789", "token": "TOKEN-abc"})

    monkeypatch.setattr(wh_mod, "TRANSPORT", httpx.MockTransport(discord))
    state.bot = SimpleNamespace(is_ready=lambda: True,
                                get_channel=lambda cid: SimpleNamespace(name="tv") if cid == 456 else None,
                                get_guild=lambda gid: SimpleNamespace(name="Home Media") if gid == 789 else None)
    state.webhooks = WebhookManager(state)
    client = make_client(state)
    info = client.get(f"/api/webhooks/{wid}/discord").json()
    assert info == {"ok": True, "name": "Sonarr", "channel": "#tv", "server": "Home Media",
                    "channel_id": "456", "server_id": "789"}
    assert "TOKEN" not in json.dumps(info)
    state.bot = None                                                  # no bot: the ids only
    assert client.get(f"/api/webhooks/{wid}/discord").json()["channel"] == ""


def test_a_failed_delivery_never_logs_the_address(real, monkeypatch, caplog):
    state, db = real
    wid = asyncio.run(db.create_webhook(body()))

    def boom(request):
        raise httpx.ConnectError(f"could not reach {request.url}")

    state.webhooks = WebhookManager(state)
    state.webhooks._client = httpx.AsyncClient(transport=httpx.MockTransport(boom))
    caplog.set_level(logging.INFO)
    res = asyncio.run(state.webhooks.test(wid))
    assert res["ok"] is False and "<webhook address>" in res["error"]
    assert SECRET not in caplog.text and "TOKEN-" not in caplog.text and "TOKEN-" not in res["error"]


def test_every_discord_post_reads_as_marquee(real):
    state, db = real
    sent = []

    def capture(request):
        sent.append(json.loads(request.content))
        return httpx.Response(204)

    wid = asyncio.run(db.create_webhook(body()))
    state.webhooks = WebhookManager(state)
    state.webhooks._client = httpx.AsyncClient(transport=httpx.MockTransport(capture))
    assert asyncio.run(state.webhooks.test(wid))["ok"] is True
    post = sent[0]
    assert post["username"] == "Marquee" and post["avatar_url"] == AVATAR_URL
    assert AVATAR_URL.endswith("/DesyncStudios/Marquee/main/branding/png/avatar-1024.png")
    assert post["embeds"][0]["author"]["name"] == "New episode"


def test_url_hint_hides_the_token():
    assert url_hint(SECRET) == "discord.com/api/webhooks/••••"
    assert url_hint(OTHER) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is only on Windows")
def test_on_this_pc_webhook_addresses_are_encrypted_at_rest(tmp_path, monkeypatch):
    import sqlite3

    path = str(tmp_path / "marquee.db")
    plain_db = Database(path)
    asyncio.run(plain_db.connect())
    old = asyncio.run(plain_db.create_webhook(body(name="from before")))   # saved before DPAPI
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    db = Database(path)
    asyncio.run(db.connect())
    db.secret_codec = state.secret_codec()
    assert asyncio.run(db.recode_webhook_urls()) == 1
    new = asyncio.run(db.create_webhook(body(name="new")))
    con = sqlite3.connect(path)
    rows = dict(con.execute("select id, url from webhooks").fetchall())
    assert all(v.startswith("dpapi:") and "TOKEN-" not in v for v in rows.values()) and set(rows) == {old, new}
    assert asyncio.run(db.get_webhook(old))["url"] == SECRET and asyncio.run(db.get_webhook(new))["url"] == SECRET
    assert asyncio.run(db.recode_webhook_urls()) == 0                  # once


def test_the_list_shows_where_a_webhook_posts_once_known(real, monkeypatch):
    state, db = real
    wid = asyncio.run(db.create_webhook(body()))
    monkeypatch.setattr(wh_mod, "TRANSPORT", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"name": "Sonarr", "channel_id": "456", "guild_id": "789"})))
    state.bot = SimpleNamespace(is_ready=lambda: True, get_channel=lambda c: SimpleNamespace(name="tv"),
                                get_guild=lambda g: SimpleNamespace(name="Home Media"))
    state.webhooks = WebhookManager(state)
    # The list asks for the lookup in the background. The test client's event loop ends with each
    # request, so a task left running there could be cut off mid-flight ("Event loop is closed",
    # seen only in the full run). Record the ask instead, and do the lookup as a request below.
    asked = []

    def spawn(coro, name="marquee-task"):
        asked.append(name)
        coro.close()

    state.spawn = spawn
    client = make_client(state)
    assert client.get("/api/webhooks").json()["webhooks"][0]["where"] is None
    assert asked == ["marquee-webhook-where"]
    client.get(f"/api/webhooks/{wid}/discord")
    listed = client.get("/api/webhooks").json()["webhooks"][0]
    assert listed["where"] == {"name": "Sonarr", "channel": "#tv", "server": "Home Media"}
    assert listed["url"] == "" and listed["url_hint"] == "discord.com/api/webhooks/••••"
    assert asked == ["marquee-webhook-where"]                          # known now: not asked again
