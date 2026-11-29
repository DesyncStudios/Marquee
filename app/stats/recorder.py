"""Background playback-history recorder.

Samples Jellyfin's ``/Sessions`` on an interval and logs each play into the
``playbacks`` table — start, running watch time (wall-clock while not paused),
position, and finalisation when the stream stops. This is what powers the
History and Stats views (Jellystat-style), independent of the Discord panels.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ..jellyfin.client import JellyfinError
from ..jellyfin.mappers import map_session

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.recorder")

INTERVAL = 20  # seconds between samples (when the live feed isn't waking us sooner)
MAX_STEP = INTERVAL * 1.6  # cap watch-time added per sample (guards against gaps)
MIN_GAP = 2.0  # never sample more often than this, however many live pushes arrive
RESUME_WINDOW = 600  # rows last seen within this many seconds are resumed after a restart


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse(value) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class HistoryRecorder:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._active: dict[str, dict] = {}  # session_key -> {id, last_mono, played}
        self.last_run: str | None = None
        self._wake = asyncio.Event()
        self._last_tick = 0.0

    def kick(self) -> None:
        """Sample now (the live feed saw playback start/stop/pause)."""
        self._wake.set()

    async def reset(self) -> None:
        """Forget in-memory plays (after a DB restore: their row ids are gone)."""
        self._active.clear()
        try:
            await self.app.db.finalize_active_playbacks()
        except Exception:
            log.exception("Could not finalize playbacks after restore")

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-recorder")
            log.info("History recorder started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _resume(self) -> None:
        """Pick up plays a previous run left open instead of splitting them.

        A restart (every redeploy) used to close every open row and start a new
        one on the next tick — one watch logged as two plays, and a second
        playback_started webhook. Recent rows are now re-attached in the "gone"
        state, so the normal grace window either resumes them (still playing)
        or closes them (stopped while we were down).
        """
        db = self.app.db
        try:
            rows = await db.active_playbacks()
        except Exception:
            log.exception("Could not load open playbacks")
            rows = []
        now = datetime.now(timezone.utc)
        mono = time.monotonic()
        resumed = 0
        for r in rows:
            seen = _parse(r.get("last_seen") or r.get("started_at"))
            key = r.get("session_key") or ""
            if not key or seen is None or (now - seen).total_seconds() > RESUME_WINDOW or key in self._active:
                await db.finalize_playback(r["id"], r.get("last_seen") or r.get("started_at") or _now_iso())
                continue
            ev = {
                "user": r.get("user_name") or "", "user_id": r.get("user_id") or "",
                "item": r.get("item_name") or "", "item_id": r.get("item_id") or "",
                "item_type": r.get("item_type") or "", "series": r.get("series_name") or "",
                "display_title": r.get("display_title") or "", "client": r.get("client") or "",
                "device": r.get("device") or "", "poster": "", "link": "",
            }
            self._active[key] = {"id": r["id"], "last_mono": mono, "played": float(r.get("played_seconds") or 0),
                                 "ev": ev, "gone_since": mono}
            resumed += 1
        if resumed:
            log.info("Resumed %d in-progress play(s) from before the restart", resumed)

    async def _run(self) -> None:
        await self._resume()
        while True:
            self._wake.clear()
            self._last_tick = time.monotonic()
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Recorder tick failed")
            interval = max(5, int(getattr(self.app.settings, "recorder_interval", INTERVAL) or INTERVAL))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
            gap = MIN_GAP - (time.monotonic() - self._last_tick)
            if gap > 0:
                await asyncio.sleep(gap)

    async def _tick(self) -> None:
        jf = self.app.jellyfin
        if jf is None:
            return
        try:
            raw_sessions = await jf.get_sessions()
        except JellyfinError:
            return

        now_iso = _now_iso()
        self.last_run = now_iso
        mono = time.monotonic()
        seen: set[str] = set()
        interval = int(getattr(self.app.settings, "recorder_interval", INTERVAL) or INTERVAL)
        max_step = max(interval, 5) * 1.6
        untracked = set(getattr(self.app.settings, "untracked_user_ids", []) or [])

        grace = max(90, interval * 4)  # keep a play "open" this long across gaps

        for raw in raw_sessions:
            if untracked and (raw.get("UserId") or "") in untracked:
                continue  # user excluded from tracking
            mapped = map_session(raw, jf)
            if mapped is None:
                continue
            # Key on (user, item), NOT the Jellyfin session id — the session id
            # churns on pause/resume, seek and transcode restarts, which would
            # otherwise log the same continuous watch as many separate plays.
            key = f"{raw.get('UserId', '')}::{mapped['id']}"
            seen.add(key)
            play = raw.get("PlayState") or {}
            npi = raw.get("NowPlayingItem") or {}
            pos_ticks = play.get("PositionTicks") or 0
            run_ticks = npi.get("RunTimeTicks") or 0
            paused = bool(play.get("IsPaused"))

            state = self._active.get(key)
            if state is None:
                pid = await self.app.db.insert_playback(
                    {
                        "session_key": key,
                        "user_name": mapped["user"],
                        "user_id": raw.get("UserId") or "",
                        "item_id": mapped["id"],
                        "item_name": mapped["title"],
                        "item_type": mapped["type"],
                        "series_name": mapped["series"],
                        "season_id": npi.get("SeasonId") or "",
                        "series_id": npi.get("SeriesId") or "",
                        "display_title": mapped["display_title"],
                        "client": mapped["client"],
                        "device": mapped["device"],
                        "device_ip": mapped.get("device_ip", ""),
                        "play_method": "Transcode" if mapped.get("is_transcode") else "Direct",
                        "started_at": now_iso,
                        "last_seen": now_iso,
                        "position_ticks": pos_ticks,
                        "runtime_ticks": run_ticks,
                        "played_seconds": 0,
                        "active": 1,
                    }
                )
                ev = {
                    "user": mapped["user"], "user_id": raw.get("UserId") or "",
                    "item": mapped["title"], "item_id": mapped["id"], "item_type": mapped["type"],
                    "series": mapped.get("series") or "", "display_title": mapped["display_title"],
                    "client": mapped["client"], "device": mapped["device"],
                    "poster": mapped.get("poster") or "", "link": mapped.get("link") or "",
                }
                self._active[key] = {"id": pid, "last_mono": mono, "played": 0.0, "ev": ev,
                                     "gone_since": None, "paused": paused}
                await self._fire("playback_started", ev)
            else:
                if state.get("gone_since") is not None:
                    # Resuming after a transient gap / session churn — don't count
                    # the gap as watch time, just keep the same row going.
                    state["gone_since"] = None
                    state["last_mono"] = mono
                    added = 0.0
                else:
                    # Credit the gap by the state that held *during* it (the one
                    # seen last sample). Using the current state counted a whole
                    # pause as watched on the first sample after resuming.
                    added = 0.0 if state.get("paused") else min(max_step, mono - state["last_mono"])
                    state["last_mono"] = mono
                state["paused"] = paused
                state["played"] += added
                await self.app.db.update_playback(
                    state["id"],
                    last_seen=now_iso,
                    position_ticks=pos_ticks,
                    runtime_ticks=run_ticks,
                    played_seconds=int(state["played"]),
                )

        # Finalise plays that have ended — but only after a grace period, so a
        # brief drop from /Sessions (buffering, seek, reconnect) resumes the same
        # row rather than starting a new play.
        for key in list(self._active.keys()):
            if key in seen:
                continue
            state = self._active[key]
            if state.get("gone_since") is None:
                state["gone_since"] = mono  # start the grace window; keep the row open
                continue
            if mono - state["gone_since"] < grace:
                continue
            self._active.pop(key)
            await self.app.db.finalize_playback(state["id"], now_iso)
            ev = state.get("ev")
            if ev is not None:
                await self._fire("playback_ended", {**ev, "played_seconds": int(state.get("played", 0))})

    async def _fire(self, event_type: str, data: dict) -> None:
        wm = getattr(self.app, "webhooks", None)
        if wm is not None:
            try:
                await wm.dispatch_event(event_type, data)
            except Exception:
                log.exception("webhook dispatch failed for %s", event_type)
