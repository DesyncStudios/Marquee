"""Unit tests for the render core — no network or Discord needed.

Run from the project root:  pytest
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.models import BarStyle, EmbedSpec, default_spec  # noqa: E402
from app.render.bars import render_bar  # noqa: E402
from app.render.embed import _color_to_int, render_embed  # noqa: E402
from app.render.tokens import resolve  # noqa: E402
from app.jellyfin.mappers import format_duration, human_bytes, map_counts  # noqa: E402
from app.stats.storage import collect_storage  # noqa: E402


# ------------------------------------------------------------------- bars
def test_render_bar_half():
    bar = render_bar(50, BarStyle(width=10, filled="#", empty="-", show_pct=True))
    assert bar == "#####----- 50%"


def test_render_bar_clamps():
    assert render_bar(999, BarStyle(width=4, show_pct=False)) == "████"
    assert render_bar(-5, BarStyle(width=4, show_pct=False)) == "░░░░"


# ----------------------------------------------------------------- tokens
def test_resolve_nested_and_missing():
    ctx = {"server": {"name": "Jelly"}, "np": {"percent": 42}}
    assert resolve("Hi {{server.name}} — {{np.percent}}%", ctx) == "Hi Jelly — 42%"
    assert resolve("{{does.not.exist}}!", ctx) == "!"


def test_resolve_bool():
    assert resolve("{{np.is_paused}}", {"np": {"is_paused": True}}) == "Yes"


# ------------------------------------------------------------- ticks/bytes
def test_format_duration():
    assert format_duration(0) == "0:00"
    assert format_duration(90 * 10_000_000) == "1:30"
    assert format_duration(3661 * 10_000_000) == "1:01:01"


def test_human_bytes():
    assert human_bytes(0) == "0 B"
    assert human_bytes(1536) == "2 KB"  # rounds at KB
    assert human_bytes(5 * 1024 ** 3) == "5.0 GB"


def test_map_counts_total():
    lib = map_counts({"MovieCount": 3, "EpisodeCount": 10, "SongCount": 2})
    assert lib["movies"] == 3 and lib["total"] == 15


# ---------------------------------------------------------------- storage
def test_collect_storage_real_dir(tmp_path, monkeypatch):
    # In Docker a temp folder isn't a host mount, so it would read as "not mounted".
    monkeypatch.setattr("app.stats.storage._inside_container_only", lambda p: False)
    res = collect_storage([str(tmp_path)])
    assert res["count"] == 1
    p = res["paths"][0]
    assert p["available"] is True
    assert p["total"] > 0
    assert 0 <= p["percent"] <= 100


def test_collect_storage_missing_path():
    res = collect_storage(["/nope/does/not/exist_xyz"])
    assert res["paths"][0]["available"] is False
    assert res["count"] == 0


# ------------------------------------------------------------------ color
def test_color_to_int():
    assert _color_to_int("#00A4DC") == 0x00A4DC
    assert _color_to_int("fff") == 0xFFFFFF
    assert _color_to_int("garbage") == 0x5865F2


# ---------------------------------------------------------- embed render
def _ctx():
    return {
        "server": {"name": "Home Media", "version": "10.9", "stream_count": 1, "active_users": 1, "status": "Online",
                   "state": "ok", "verdict": "Home Media is healthy.", "direct_count": 1, "bandwidth": "8.0 Mb/s",
                   "sentence": "1 person is watching, and nothing needs you."},
        "library": {"movies": 100, "series": 20, "episodes": 500, "songs": 0, "total": 600},
        "storage": {"paths": [{"label": "media", "available": True, "percent": 70,
                               "total_h": "10.0 TB", "used_h": "7.0 TB", "free_h": "3.0 TB"}],
                    "count": 1, "percent": 70, "total_h": "10.0 TB", "used_h": "7.0 TB", "free_h": "3.0 TB"},
        "library_list": [{"name": "Movies", "type": "movies", "count": 100, "icon": "🎞️", "unit": "movies"}],
        "sessions": [{
            "display_title": "Blade Runner (1982)", "percent": 33, "user": "desync",
            "headline": "desync is watching Blade Runner", "show": "Blade Runner", "subtitle": "1982",
            "player": "Living Room TV", "state_icon": "▶️", "position_h": "0:45", "runtime_h": "1:57",
            "link": "https://jf.example.com/web/#/details?id=abc", "poster": "https://jf.example.com/x.jpg",
        }],
        "time": {"now": "2026-08-17 12:00"},
    }


def test_server_status_substitutes_tokens():
    out = render_embed(default_spec("server_status"), _ctx(), "server_status")
    assert out["embed"]["title"] == "Home Media is healthy."
    assert out["embed"]["description"].startswith("1 person is watching")
    assert out["embed"]["color"] == 0x3BE0A1  # the panel takes the server's state colour
    fields = {f["name"]: f["value"] for f in out["embed"]["fields"]}
    assert fields["Streaming"] == "1 · 1 direct"
    ctx = _ctx()
    ctx["server"]["state"] = "crit"
    assert render_embed(default_spec("server_status"), ctx, "server_status")["embed"]["color"] == 0xFF6B7A


def test_now_playing_cards_and_buttons():
    out = render_embed(default_spec("now_playing"), _ctx(), "now_playing")
    assert "Blade Runner" in out["embed"]["title"]
    # link button generated from the session
    assert out["buttons"] and out["buttons"][0]["url"].startswith("https://")
    # poster used as thumbnail
    assert out["embed"]["thumbnail"]["url"].startswith("https://")


def test_now_playing_empty_state():
    ctx = _ctx()
    ctx["sessions"] = []
    out = render_embed(default_spec("now_playing"), ctx, "now_playing")
    assert "Nobody is watching right now" in out["embed"]["description"]
    assert out["buttons"] == []


def test_storage_image_mode_configures_attachment():
    out = render_embed(default_spec("storage"), _ctx(), "storage")
    assert out["attach_storage"] is True
    assert out["embed"]["image"]["url"] == "attachment://storage.png"


def test_hash_changes_with_content():
    spec = default_spec("server_status")
    a = render_embed(spec, _ctx(), "server_status")["hash"]
    ctx2 = _ctx()
    ctx2["server"]["stream_count"] = 5
    b = render_embed(spec, ctx2, "server_status")["hash"]
    assert a != b


def test_spec_roundtrips_through_json():
    spec = default_spec("now_playing")
    dumped = spec.model_dump()
    assert EmbedSpec(**dumped).np_field_value == spec.np_field_value


def test_buttons_never_exceed_five_per_discord_row():
    spec = EmbedSpec(buttons=[{"label": f"B{i}", "style": "primary", "response": "ok", "row": 1} for i in range(10)])
    out = render_embed(spec, {}, "announcement")
    counts = {}
    for b in out["buttons"]:
        counts[b["row"]] = counts.get(b["row"], 0) + 1
    assert len(out["buttons"]) == 10
    assert all(n <= 5 for n in counts.values())
    assert counts == {1: 5, 2: 5}
