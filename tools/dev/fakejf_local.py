"""A tiny fake Jellyfin for testing Marquee's live sessions end to end.

Serves just enough of the API (System/Info, Sessions, Items/Counts, ...) and a
/socket websocket that pushes a scripted playback:
  t=0s   Alice starts a 2h movie (position advances in real time)
  t=25s  Alice pauses
  t=40s  Alice resumes; Bob starts an episode
  t=90s  Bob stops
  then loops.
"""
import asyncio
import json
import time

from aiohttp import web

T0 = time.monotonic()
TICKS = 10_000_000
LOOP = 120


def sessions():
    t = (time.monotonic() - T0) % LOOP
    out = [{"Id": "idle-tv", "UserId": "u-carol", "UserName": "Carol", "Client": "Android TV", "DeviceName": "Living Room"}]
    alice_pos = (600 + (min(t, 25) + max(0, t - 40))) * TICKS
    out.append({
        "Id": "sess-alice", "UserId": "u-alice", "UserName": "Alice", "Client": "Jellyfin Web", "DeviceName": "Firefox",
        "RemoteEndPoint": "192.168.1.50",
        "NowPlayingItem": {"Id": "movie-1", "Name": "The Test Movie", "Type": "Movie", "ProductionYear": 2024,
                           "RunTimeTicks": 7200 * TICKS, "Container": "mkv",
                           "MediaStreams": [{"Type": "Video", "Codec": "hevc", "Height": 2160, "Width": 3840},
                                            {"Type": "Audio", "Codec": "eac3", "Channels": 6}],
                           "ProviderIds": {"Imdb": "tt0000001"}},
        "PlayState": {"IsPaused": 25 <= t < 40, "PositionTicks": int(alice_pos), "PlayMethod": "DirectPlay"},
    })
    if 40 <= t < 90:
        out.append({
            "Id": "sess-bob", "UserId": "u-bob", "UserName": "Bob", "Client": "Jellyfin iOS", "DeviceName": "iPhone",
            "RemoteEndPoint": "10.0.0.7",
            "NowPlayingItem": {"Id": "ep-7", "Name": "Pilot", "Type": "Episode", "SeriesName": "Fake Show",
                               "SeriesId": "series-1", "SeasonId": "season-1", "ParentIndexNumber": 1, "IndexNumber": 1,
                               "RunTimeTicks": 2700 * TICKS, "ProviderIds": {}},
            "PlayState": {"IsPaused": False, "PositionTicks": int((t - 40) * 10 * TICKS), "PlayMethod": "Transcode"},
            "TranscodingInfo": {"VideoCodec": "h264", "AudioCodec": "aac", "Bitrate": 8_000_000},
        })
    return out


async def socket(request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    print("socket connected", request.headers.get("Authorization", "")[:40], flush=True)
    started = asyncio.Event()

    async def pump():
        await started.wait()
        await ws.send_str(json.dumps({"MessageType": "ForceKeepAlive", "Data": 60}))
        while not ws.closed:
            await ws.send_str(json.dumps({"MessageType": "Sessions", "Data": sessions()}))
            await asyncio.sleep(1.5)

    task = asyncio.create_task(pump())
    async for msg in ws:
        data = json.loads(msg.data)
        if data.get("MessageType") == "SessionsStart":
            started.set()
    task.cancel()
    return ws


def j(data):
    async def h(request):
        return web.json_response(data() if callable(data) else data)
    return h


app = web.Application()
app.router.add_get("/socket", socket)
app.router.add_get("/Sessions", j(sessions))
app.router.add_get("/System/Info", j({"ServerName": "FakeFlix", "Version": "10.11.0", "Id": "fake-server"}))
app.router.add_get("/System/Info/Public", j({"ServerName": "FakeFlix", "Version": "10.11.0", "Id": "fake-server"}))
app.router.add_get("/Items/Counts", j({"MovieCount": 812, "SeriesCount": 96, "EpisodeCount": 4310, "SongCount": 0}))
app.router.add_get("/Library/VirtualFolders", j([]))
app.router.add_get("/Items", j({"Items": [], "TotalRecordCount": 0}))
app.router.add_get("/Users", j([]))
import sys; web.run_app(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8096, print=None)
