"""The Discord messages in the new look: plain words, state colours, the banner,
and the one-time move of saved templates (backed up first)."""
import asyncio
import re

from app.jellyfin.client import JellyfinClient
from app.jellyfin.mappers import map_session
from app.models import EmbedButton, EmbedSpec, default_spec
from app.render.context import verdict
from app.render.embed import np_empty_card, render_session_card
from app.render.nowplaying_image import render_playhead_image
from app.render.restyle import FLAG, SUFFIX, apply_once, restyled
from app.render.storage_image import render_storage_image

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿▶⏸⏳]")


def _client() -> JellyfinClient:
    c = JellyfinClient()
    c.configure(internal_url="http://jf:8096", public_url="https://media.example.com", api_key="k", link_label="Home Media")
    return c


def _session(paused=False, transcode=False):
    s = {
        "Id": "s1", "UserId": "u1", "UserName": "Henke", "Client": "Moonfin for Android", "DeviceName": "Pixel",
        "NowPlayingItem": {"Id": "e1", "Name": "Hook Man", "Type": "Episode", "SeriesName": "Supernatural",
                           "ParentIndexNumber": 3, "IndexNumber": 4, "RunTimeTicks": 44 * 60 * 10 ** 7,
                           "MediaStreams": [{"Type": "Video", "Codec": "hevc", "Height": 1080, "BitRate": 8_000_000}]},
        "PlayState": {"IsPaused": paused, "PositionTicks": 22 * 60 * 10 ** 7, "PlayMethod": "Transcode" if transcode else "DirectPlay"},
    }
    if transcode:
        s["TranscodingInfo"] = {"Bitrate": 4_000_000, "IsVideoDirect": False, "VideoCodec": "h264"}
    return s


def test_stream_reads_as_a_sentence():
    n = map_session(_session(), _client())
    assert n["headline"] == "Henke is watching Supernatural"
    assert n["subtitle"] == "Season 3 · Episode 4 · Hook Man"
    assert n["playback_line"] == "Moonfin for Android · 1080p HEVC · Direct play"
    assert n["state_word"] == "Now playing"
    assert n["card_footer"].startswith("Home Media · ends ")
    assert n["bitrate_mbps"] == 8.0


def test_paused_and_transcoding():
    n = map_session(_session(paused=True, transcode=True), _client())
    assert n["headline"] == "Henke paused Supernatural"
    assert n["state_word"] == "Paused"
    assert n["playback_line"].endswith("Transcoding to 4 Mb/s")
    assert n["card_footer"] == "Home Media"


def test_built_in_templates_have_no_emoji():
    for kind in ("now_playing", "server_status", "storage", "announcement", "custom"):
        spec = default_spec(kind).model_dump_json()
        assert not EMOJI.search(spec), kind


def test_card_title_colour_and_button():
    spec = default_spec("now_playing")
    ctx = {"server": {"name": "Home Media"}}
    playing = render_session_card(spec, ctx, map_session(_session(), _client()))
    assert playing["embed"]["title"] == "Henke is watching Supernatural"
    assert playing["embed"]["author"]["name"] == "Now playing"
    assert playing["embed"]["color"] == 0x3FD0FF
    assert playing["buttons"][-1]["label"] == "Open in Home Media"
    paused = render_session_card(spec, ctx, map_session(_session(paused=True), _client()))
    assert paused["embed"]["color"] == 0x868C99


def test_nobody_watching_card():
    spec = default_spec("now_playing")
    ctx = {"server": {"name": "Home Media"}, "last": {"sentence": "Last up: Henke watched Supernatural at 22:41."}}
    card = np_empty_card(spec, ctx)
    assert card["embed"]["title"] == ""
    assert card["embed"]["description"].startswith("**Nobody is watching right now.** Last up: Henke")
    assert card["embed"]["footer"]["text"] == "Home Media"
    assert card["embed"]["color"] == 0x868C99


def test_verdict():
    ok = verdict("Home Media", True, [{"user": "a"}, {"user": "b"}, {"user": "b"}], {"arrays": [{"name": "md2"}], "severity": "ok"})
    assert ok == {"state": "ok", "verdict": "Home Media is healthy.",
                  "sentence": "2 people are watching, the drives are fine, and nothing needs you."}
    snap = {"severity": "crit", "arrays": [{"name": "md2", "severity": "crit", "status": "degraded",
                                            "members": [{"device": "sdc", "faulty": True}]}]}
    bad = verdict("Home Media", True, [{"user": "a"}], snap)
    assert bad["state"] == "crit" and bad["verdict"] == "Array md2 is degraded."
    assert bad["sentence"] == "sdc failed. Your files are readable, but replace the drive soon. 1 person is watching."
    off = verdict("Home Media", False, [], None)
    assert off["state"] == "crit" and off["verdict"] == "Home Media isn't answering."


def test_banner_and_storage_images_draw():
    n = map_session(_session(), _client())
    jpg = render_playhead_image(None, n, {"width": 800, "height": 400, "accent": "#3FD0FF", "knob": True})
    assert jpg and jpg[:2] == b"\xff\xd8"
    paused = render_playhead_image(None, map_session(_session(paused=True), _client()), {"width": 800, "height": 300})
    assert paused and paused[:2] == b"\xff\xd8"
    png = render_storage_image({"paths": [{"available": True, "label": "media", "percent": 83, "free_h": "1.5 TB",
                                           "total_h": "1.8 TB"}]}, {"width": 640, "height": 8, "fill": "#3FD0FF"})
    assert png and png[:4] == b"\x89PNG"


def test_restyle_keeps_layout_choices():
    old = EmbedSpec(title="🎬 Now Playing", color="#6da3b0", np_image_height=400, np_max_sessions=4,
                    buttons=[EmbedButton(label="Requests", url="https://example.org")]).model_dump()
    new = restyled("now_playing", old)
    assert new["np_image_height"] == 400 and new["np_max_sessions"] == 4
    assert new["buttons"][0]["label"] == "Requests"
    assert new["color"] == "#3FD0FF" and new["np_card_title"] == "{{np.headline}}"
    assert not EMOJI.search(str(new))


class FakeDB:
    def __init__(self):
        self.meta, self.rows, self.next = {}, {}, 1

    async def get_meta(self, key):
        return self.meta.get(key)

    async def set_meta(self, key, data):
        self.meta[key] = data

    async def list_templates(self):
        return [dict(r) for r in self.rows.values()]

    async def create_template(self, name, type_, spec):
        i = self.next
        self.next += 1
        self.rows[i] = {"id": i, "name": name, "type": type_, "spec": spec}
        return i

    async def update_template(self, template_id, name, spec):
        self.rows[template_id].update(name=name, spec=spec)


def test_saved_templates_are_backed_up_once():
    db = FakeDB()

    async def run():
        await db.create_template("Now Playing", "now_playing", EmbedSpec(title="🎬 Now Playing", color="#6da3b0").model_dump())
        await db.create_template("Stats", "server_status", EmbedSpec(title="📡 {{server.name}}").model_dump())
        await db.create_template("Tonight", "announcement", EmbedSpec(title="Movie night 🍿").model_dump())
        first = await apply_once(db)
        second = await apply_once(db)
        return first, second

    first, second = asyncio.run(run())
    assert second is None and FLAG in db.meta
    names = sorted(r["name"] for r in db.rows.values())
    assert names == sorted(["Now Playing", "Stats", "Tonight", "Now Playing" + SUFFIX, "Stats" + SUFFIX])
    by_name = {r["name"]: r for r in db.rows.values()}
    assert by_name["Now Playing" + SUFFIX]["spec"]["title"] == "🎬 Now Playing"  # the backup is the old design
    assert by_name["Now Playing"]["spec"]["np_card_title"] == "{{np.headline}}"
    assert by_name["Stats"]["spec"]["title"] == "{{server.verdict}}"
    assert by_name["Tonight"]["spec"]["title"] == "Movie night 🍿"  # announcements are the admin's own words
    assert len(first["backups"]) == 2
