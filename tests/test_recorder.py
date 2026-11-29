"""History recorder: watch time must not count pauses."""
import asyncio

from app.jellyfin.client import JellyfinClient
from app.models import Settings
from app.stats import recorder as rec_mod
from app.stats.recorder import HistoryRecorder


class FakeDB:
    def __init__(self):
        self.played = None

    async def insert_playback(self, data):
        return 1

    async def update_playback(self, pid, *, last_seen, position_ticks, runtime_ticks, played_seconds):
        self.played = played_seconds

    async def finalize_playback(self, pid, ended_at):
        pass


class FakeJF(JellyfinClient):
    def __init__(self):
        super().__init__()
        self.configure(internal_url="http://jf:8096", public_url="", api_key="k")
        self.paused = False

    async def get_sessions(self, *, allow_live=True):
        return [{"Id": "s1", "UserId": "u1", "UserName": "Alice", "Client": "Web", "DeviceName": "PC",
                 "NowPlayingItem": {"Id": "m1", "Name": "Movie", "Type": "Movie", "RunTimeTicks": 10 ** 11},
                 "PlayState": {"IsPaused": self.paused, "PositionTicks": 0}}]


class FakeApp:
    def __init__(self):
        self.settings = Settings(recorder_interval=20)
        self.jellyfin = FakeJF()
        self.db = FakeDB()
        self.webhooks = None


def test_pause_is_not_counted(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(rec_mod.time, "monotonic", lambda: clock["t"])
    app = FakeApp()
    rec = HistoryRecorder(app)

    async def at(t, paused):
        clock["t"] = 1000.0 + t
        app.jellyfin.paused = paused
        await rec._tick()

    async def run():
        await at(0, False)    # starts
        await at(10, False)   # +10 watched
        await at(20, True)    # paused now; the 10 s before it were watched → +10
        await at(35, False)   # resumed; those 15 s were paused → +0
        await at(45, False)   # +10
        await app.jellyfin.close()

    asyncio.run(run())
    assert app.db.played == 30
