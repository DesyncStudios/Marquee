"""A richer fake Jellyfin for testing the Android app: two libraries, posters and
backdrops, item details, similar items, users, and scripted live sessions
(Alice watches an episode, Bob a film that he pauses now and then).

    python android/tools/fake_jellyfin_rich.py 8196 [art dir] [font]

The art dir is optional (poster-<slug>.jpg / backdrop-<slug>.jpg files); without
it every item gets a generated poster. The emulator reaches this PC as 10.0.2.2.
"""
import asyncio
import io
import json
import sys
import time
from pathlib import Path

from aiohttp import web
from PIL import Image, ImageDraw, ImageFont

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8196
ART = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("__no_art__")
FONT = sys.argv[3] if len(sys.argv) > 3 else str(Path(__file__).resolve().parents[2] / "app" / "render" / "fonts" / "Geist-600.ttf")
TICKS = 10_000_000
T0 = time.monotonic()
NOW = "2026-11-27T20:00:00Z"

FILMS = [("film-nt", "Night Train", 2025, ["Thriller", "Drama"]), ("film-lf", "The Long Field", 2023, ["Drama"]),
         ("film-st", "Static", 2025, ["Sci-Fi", "Mystery"]), ("film-pm", "Paper Moon City", 2021, ["Romance", "Drama"]),
         ("film-nl", "Northern Line", 2024, ["Thriller"]), ("film-qh", "Quiet Hours", 2020, ["Drama"])]
EXTRA = ["Afterglow", "Blue Hour", "Copper Sky", "Driftwood", "Ember Lane", "Far Shore", "Glass Bridge", "Hollow Pines",
         "Iron Bay", "June Rain", "Kestrel", "Lantern Row", "Midnight Ferry", "North Star Motel", "Orchard Road",
         "Pale Fire", "Red Harbour", "Silver Line", "Tidewater", "Umber", "Velvet Room", "White Noise", "Yellow Kite", "Zenith"]
for i, n in enumerate(EXTRA):
    FILMS.append((f"film-x{i}", n, 2000 + (i * 7) % 26, ["Drama"]))
SERIES = [("series-hl", "Harbor Lights", 2024, ["Drama", "Mystery"]), ("series-lt", "Low Tide", 2022, ["Drama"]),
          ("series-gh", "Glasshouse", 2026, ["Sci-Fi"]), ("series-sw", "Saltwater", 2023, ["Documentary"])]
ART_FILES = {"film-nt": "night-train", "film-lf": "the-long-field", "film-st": "static", "film-pm": "paper-moon-city",
             "film-nl": "northern-line", "film-qh": "quiet-hours", "series-hl": "harbor-lights", "series-lt": "low-tide",
             "series-gh": "glasshouse", "series-sw": "saltwater"}
NAMES = {i: n for i, n, _, _ in FILMS + SERIES}
OVERVIEW = {
    "series-hl": "A lighthouse keeper on a fading coast starts logging the ships that never arrive, and the town begins to notice what she writes down.",
    "film-nt": "An overnight train, one missing passenger and eleven hours to find out who saw what.",
}
USERS = [("u-alice", "Alice"), ("u-bob", "Bob"), ("u-carol", "Carol"), ("u-dan", "Dan")]
RECENT = ["series-gh", "film-st", "film-nt", "film-nl", "series-sw", "film-pm", "film-lf", "series-lt"]


def base_id(item_id):
    if item_id.startswith("ep-"):  # ep-hl-24 -> series-hl
        return "series-" + item_id.split("-")[1]
    if item_id.startswith("season-"):
        return "series-" + item_id.split("-")[1]
    return item_id


def dto(item_id):
    for i, n, y, g in FILMS:
        if i == item_id:
            return {"Id": i, "Name": n, "Type": "Movie", "ProductionYear": y, "Genres": g, "RunTimeTicks": (5400 + len(n) * 60) * TICKS,
                    "Overview": OVERVIEW.get(i, f"{n}: a film from {y}."), "ProviderIds": {"Imdb": "tt00" + str(abs(hash(i)) % 100000)},
                    "RemoteTrailers": [{"Url": "https://www.youtube.com/results?search_query=" + n.replace(' ', '+')}],
                    "ImageTags": {"Primary": "p-" + i}, "BackdropImageTags": ["b-" + i], "DateCreated": NOW, "ServerId": "fake"}
    for i, n, y, g in SERIES:
        if i == item_id:
            return {"Id": i, "Name": n, "Type": "Series", "ProductionYear": y, "Genres": g, "ChildCount": 2,
                    "Overview": OVERVIEW.get(i, f"{n}: a series from {y}."), "ProviderIds": {"Imdb": "tt01" + str(abs(hash(i)) % 100000)},
                    "ImageTags": {"Primary": "p-" + i}, "BackdropImageTags": ["b-" + i], "DateCreated": NOW, "ServerId": "fake"}
    if item_id.startswith("ep-"):
        s = base_id(item_id)
        _, code, num = item_id.split("-")
        return {"Id": item_id, "Name": "The Keeper" if num == "24" else f"Chapter {num}", "Type": "Episode", "SeriesName": NAMES.get(s, s),
                "SeriesId": s, "SeasonId": f"season-{code}-{num[0]}", "ParentIndexNumber": int(num[0]), "IndexNumber": int(num[1:]),
                "RunTimeTicks": 3120 * TICKS, "ImageTags": {}, "ServerId": "fake"}
    return None


def sessions():
    t = (time.monotonic() - T0) % 600
    alice_pos = 1960 + t
    bob_paused = (t % 120) > 80
    return [
        {"Id": "s-carol", "UserId": "u-carol", "UserName": "Carol", "Client": "Android TV", "DeviceName": "Living Room"},
        {"Id": "s-alice", "UserId": "u-alice", "UserName": "Alice", "Client": "Jellyfin Android TV", "DeviceName": "Living Room TV",
         "RemoteEndPoint": "192.168.1.50", "ServerId": "fake",
         "NowPlayingItem": {"Id": "ep-hl-24", "Name": "The Keeper", "Type": "Episode", "SeriesName": "Harbor Lights", "SeriesId": "series-hl",
                            "SeasonId": "season-hl-2", "ParentIndexNumber": 2, "IndexNumber": 4, "RunTimeTicks": 3130 * TICKS, "Container": "mkv",
                            "MediaStreams": [{"Type": "Video", "Codec": "hevc", "Height": 2160, "Width": 3840, "BitRate": 38_000_000},
                                             {"Type": "Audio", "Codec": "eac3", "Channels": 6}],
                            "ParentBackdropItemId": "series-hl", "ParentBackdropImageTags": ["b-series-hl"], "ProviderIds": {}},
         "PlayState": {"IsPaused": False, "PositionTicks": int(alice_pos * TICKS), "PlayMethod": "DirectPlay"}},
        {"Id": "s-bob", "UserId": "u-bob", "UserName": "Bob", "Client": "Jellyfin iOS", "DeviceName": "iPhone", "RemoteEndPoint": "84.21.10.7",
         "ServerId": "fake",
         "NowPlayingItem": {"Id": "film-nt", "Name": "Night Train", "Type": "Movie", "ProductionYear": 2025, "RunTimeTicks": 7100 * TICKS,
                            "Container": "mkv", "ImageTags": {"Primary": "p-film-nt"}, "BackdropImageTags": ["b-film-nt"],
                            "MediaStreams": [{"Type": "Video", "Codec": "hevc", "Height": 1080, "BitRate": 12_000_000},
                                             {"Type": "Audio", "Codec": "eac3", "Channels": 6}], "ProviderIds": {"Imdb": "tt0000002"}},
         "PlayState": {"IsPaused": bob_paused, "PositionTicks": int((1990 + min(t % 120, 80)) * TICKS), "PlayMethod": "Transcode"},
         "TranscodingInfo": {"VideoCodec": "h264", "AudioCodec": "aac", "Bitrate": 8_000_000, "IsVideoDirect": False, "IsAudioDirect": False}},
    ]


def lib_items(parent, types, q, start, limit):
    pool = FILMS if parent == "lib-films" else SERIES
    rows = [dto(i) for i, n, _, _ in sorted(pool, key=lambda x: x[1].replace("The ", "").lower()) if not q or q.lower() in n.lower()]
    return {"Items": rows[start:start + limit], "TotalRecordCount": len(rows)}


async def items(request):
    q = {k.lower(): v for k, v in request.query.items()}
    if "ids" in q:
        out = [d for d in (dto(i) for i in q["ids"].split(",")) if d]
        return web.json_response({"Items": out, "TotalRecordCount": len(out)})
    if "datecreated" in q.get("sortby", "").lower():
        out = [dto(i) for i in RECENT]
        for k, d in enumerate(out):
            d["DateCreated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - k * 86400 * 0.8 - 3600))
        return web.json_response({"Items": out, "TotalRecordCount": len(out)})
    parent = q.get("parentid")
    if parent:
        limit = int(q.get("limit", "30"))
        if limit == 0:
            n = len(FILMS) if parent == "lib-films" else len(SERIES)
            return web.json_response({"Items": [], "TotalRecordCount": n})
        if "episode" in q.get("includeitemtypes", "").lower():  # library sync scan
            pool = FILMS if parent == "lib-films" else SERIES
            out = [{"Id": i, "Name": n, "Type": "Movie" if parent == "lib-films" else "Episode", "Genres": g,
                    "RunTimeTicks": 6000 * TICKS, "MediaSources": [{"Size": 18_000_000_000 if parent == "lib-films" else 9_000_000_000}]}
                   for i, n, _, g in pool]
            return web.json_response({"Items": out, "TotalRecordCount": len(out)})
        return web.json_response(lib_items(parent, q.get("includeitemtypes", ""), q.get("searchterm", ""),
                                           int(q.get("startindex", "0")), limit))
    return web.json_response({"Items": [], "TotalRecordCount": 0})


async def similar(request):
    i = request.match_info["id"]
    pool = [x for x in FILMS[:6] + SERIES if x[0] != base_id(i)][:6]
    return web.json_response({"Items": [dto(x[0]) for x in pool]})


_cache = {}


def picture(item_id, kind):
    key = (item_id, kind)
    if key in _cache:
        return _cache[key]
    b = base_id(item_id)
    f = ART_FILES.get(b)
    if f and (ART / f"poster-{f}.jpg").exists():
        path = ART / (f"poster-{f}.jpg" if kind == "Primary" else f"backdrop-{f}.jpg")
        if not path.exists():
            path = ART / f"poster-{f}.jpg"
        data = path.read_bytes()
    else:
        name = NAMES.get(b, b)
        h = abs(hash(b))
        color = (60 + h % 140, 60 + (h // 7) % 140, 60 + (h // 49) % 140)
        w, hh = (400, 600) if kind == "Primary" else (960, 540)
        im = Image.new("RGB", (w, hh), color)
        d = ImageDraw.Draw(im)
        for y in range(hh):
            a = y / hh
            d.line([(0, y), (w, y)], fill=tuple(int(c * (1 - 0.7 * a)) for c in color))
        d.ellipse([w * 0.2, hh * 0.14, w * 0.8, hh * 0.14 + w * 0.6], fill=tuple(min(255, c + 50) for c in color))
        f2 = ImageFont.truetype(FONT, int(w * 0.11))
        tw = d.textlength(name, font=f2)
        d.text(((w - tw) / 2, hh * 0.8), name, font=f2, fill=(245, 242, 236))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
        data = buf.getvalue()
    _cache[key] = data
    return data


async def image(request):
    return web.Response(body=picture(request.match_info["id"], request.match_info["kind"]), content_type="image/jpeg")


async def socket(request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    started = asyncio.Event()

    async def pump():
        await started.wait()
        await ws.send_str(json.dumps({"MessageType": "ForceKeepAlive", "Data": 60}))
        while not ws.closed:
            await ws.send_str(json.dumps({"MessageType": "Sessions", "Data": sessions()}))
            await asyncio.sleep(1.5)

    task = asyncio.create_task(pump())
    async for msg in ws:
        try:
            if json.loads(msg.data).get("MessageType") == "SessionsStart":
                started.set()
        except Exception:
            pass
    task.cancel()
    return ws


def j(data):
    async def h(request):
        return web.json_response(data() if callable(data) else data)
    return h


app = web.Application()
app.router.add_get("/socket", socket)
app.router.add_get("/Sessions", j(sessions))
app.router.add_get("/System/Info", j({"ServerName": "Home Media", "Version": "10.11.2", "Id": "fake"}))
app.router.add_get("/System/Info/Public", j({"ServerName": "Home Media", "Version": "10.11.2", "Id": "fake",
                                             "ProductName": "Jellyfin Server"}))  # as a real Jellyfin says it
app.router.add_get("/Items/Counts", j({"MovieCount": len(FILMS), "SeriesCount": len(SERIES), "EpisodeCount": 64, "SongCount": 0}))
app.router.add_get("/Library/VirtualFolders", j([{"Name": "Films", "ItemId": "lib-films", "CollectionType": "movies", "Locations": ["/media/films"]},
                                                 {"Name": "Series", "ItemId": "lib-series", "CollectionType": "tvshows", "Locations": ["/media/series"]}]))
app.router.add_get("/Items", items)
app.router.add_get("/Items/{id}/Similar", similar)
app.router.add_get("/Users", j([{"Id": i, "Name": n} for i, n in USERS]))
app.router.add_get("/Items/{id}/Images/{kind}", image)
app.router.add_get("/Items/{id}/Images/{kind}/{index}", image)
# what Server -> Controls and the controls widget call: accepted, like a real Jellyfin
app.router.add_post("/Library/Refresh", lambda request: web.Response(status=204))
app.router.add_post("/System/Restart", lambda request: web.Response(status=204))
web.run_app(app, host="127.0.0.1", port=PORT, print=None)
