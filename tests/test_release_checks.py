"""Checks for things that would show in release screenshots or break a promise in
the README: the setup page exists, no broken characters, no emoji, no font
hosts, and a few fixes from the pre-release audit."""
import asyncio
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.stats import storage
from app.web.api import router

STATIC = Path(__file__).resolve().parent.parent / "app" / "web" / "static"
UI_FILES = ["index.html", "setup.html", "app.js", "mix.js", "setup.js", "styles.css", "mix-app.css", "mix-pages.css", "setup.css"]
# Emoji (the UI uses SVG icons instead): pictographs, the BMP symbols phones draw
# as emoji (warning sign, heavy check, cross mark, heart and friends), and the
# emoji variation selector. Plain text marks (check, ballot x, pencil, times) stay allowed.
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-⛿✔✖✨❌❎❓-❗"
                   "❣❤➕-➗➰➿️]")
# UTF-8 that was read as Windows-1252 and saved again: "â€", "Ã—", "â—", "Â·".
MOJIBAKE = re.compile("â€|Ã[\u0080-¿]|â[\u0080-¿—†–]|Â[ -¿]|ðŸ")


@pytest.mark.parametrize("name", UI_FILES)
def test_ui_files_are_clean(name):
    text = (STATIC / name).read_text(encoding="utf-8")
    assert not MOJIBAKE.search(text), (name, MOJIBAKE.search(text).group(0))
    found = EMOJI.search(text)
    assert not found, (name, found.group(0))
    assert "fonts.googleapis.com" not in text and "fonts.gstatic.com" not in text, name
    assert not text.startswith("﻿"), name


def test_setup_page_is_complete_and_versioned():
    html = (STATIC / "setup.html").read_text(encoding="utf-8")
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    version = re.search(r"\?v=(\d+)", index).group(1)
    for asset in ("/static/mix.css", "/static/setup.css", "/static/setup.js"):
        assert f"{asset}?v={version}" in html, asset
    js = (STATIC / "setup.js").read_text(encoding="utf-8")
    for call in ("/setup/jellyfin/detect", "/setup/jellyfin", "/setup/password", "/setup/discord", "/setup/finish"):
        assert f'"{call}"' in js, call
    assert "Content-Type" in js and "application/json" in js


def test_storage_says_when_the_media_folder_isnt_mounted(monkeypatch, tmp_path):
    monkeypatch.setattr("app.config.in_docker", lambda: True)
    monkeypatch.setattr(storage.os.path, "ismount", lambda p: p in ("/", "/config"))
    monkeypatch.setattr(storage.os.path, "realpath", lambda p: p)
    out = storage.path_usage("/media")
    assert out["available"] is False and "Not mounted" in out["error"] and "/media" in out["error"]
    monkeypatch.setattr(storage.os.path, "ismount", lambda p: p in ("/", "/media"))
    assert storage._inside_container_only("/media/movies") is False
    monkeypatch.setattr("app.config.in_docker", lambda: False)
    assert storage._inside_container_only(str(tmp_path)) is False


class _DB:
    def __init__(self):
        self.imported = None

    async def import_playbacks(self, rows, prefix=""):
        self.imported = rows
        return len(rows)


def _client(tmp_path):
    state = SimpleNamespace(config=SimpleNamespace(config_dir=str(tmp_path)), db=_DB())
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    return TestClient(app), state


def test_jellystat_file_import_stays_in_the_data_folder(tmp_path):
    outside = tmp_path.parent / "elsewhere.json"
    outside.write_text("{}")
    client, _ = _client(tmp_path)
    for bad in (str(outside), "../elsewhere.json", "/etc/passwd"):
        r = client.post("/api/import/jellystat-file", json={"path": bad})
        assert r.status_code == 400 and "data folder" in r.json()["detail"], bad
    (tmp_path / "jellystat-export.json").write_text('{"jf_playback_activity": []}')
    r = client.post("/api/import/jellystat-file", json={"path": "jellystat-export.json"})
    assert r.status_code == 200


def test_webhook_events_match_what_the_ui_offers():
    from app.webhooks import EVENT_TYPES

    html = (STATIC / "index.html").read_text(encoding="utf-8")
    offered = re.findall(r'<option value="([a-z_]+)">', html.split('id="wh-event"', 1)[1].split("</select>", 1)[0])
    assert set(offered) == set(EVENT_TYPES) and "storage_alert" in offered


def test_about_names_the_maker():
    from app.web.api import about

    class DB:
        conn = None

    state = SimpleNamespace(db=DB(), bot=None)
    out = asyncio.run(about(state))
    assert out["maker"] == "Desync Studios" and out["copyright"] == "© 2026 Desync Studios"
    assert os.path.exists(STATIC / "img" / "desync_wordmark_white.png")
