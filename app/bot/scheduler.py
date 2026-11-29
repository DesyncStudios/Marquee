"""Background loop that refreshes every enabled panel on its own interval.

A single loop ticks every few seconds and refreshes only the panels that are
due. New panels created via the web UI are picked up automatically because the
panel list is re-read from the DB each tick. Every refresh is isolated in a
try/except so one bad panel can never stop the others.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from .panels import PanelError, refresh_panel

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.scheduler")

TICK_SECONDS = 5
MIN_INTERVAL = 10  # Discord-friendly floor, regardless of what a panel requests
KICK_MIN_GAP = 5   # a live start/stop/pause may refresh Now Playing this soon after its last edit


class PanelScheduler:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._last_run: dict[int, float] = {}
        self._wake = asyncio.Event()
        self._kicked = False

    def kick_now_playing(self) -> None:
        """Playback started/stopped/paused: refresh Now Playing panels now."""
        self._kicked = True
        self._wake.set()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-scheduler")
            log.info("Panel scheduler started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        bot = self.app.bot
        if bot is not None:
            try:
                await bot.wait_until_ready()
            except Exception:  # pragma: no cover - defensive
                pass
        while True:
            self._wake.clear()
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # never let the loop die
                log.exception("Unexpected error in scheduler tick")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=TICK_SECONDS)
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        panels = await self.app.db.list_panels()
        now = time.monotonic()
        kicked, self._kicked = self._kicked, False
        for panel in panels:
            if not panel["enabled"]:
                continue
            interval = max(MIN_INTERVAL, int(panel["interval"] or 30))
            since = now - self._last_run.get(panel["id"], 0.0)
            live_due = kicked and panel["type"] == "now_playing" and since >= KICK_MIN_GAP
            if since < interval and not live_due:
                if kicked and panel["type"] == "now_playing":
                    self._kicked = True  # too soon after the last edit — retry next pass
                continue
            self._last_run[panel["id"]] = now
            try:
                result = await refresh_panel(self.app, panel)
                if result["status"] not in ("unchanged",):
                    log.info("Panel %s (%s): %s", panel["id"], panel["type"], result["status"])
            except PanelError as exc:
                log.warning("Panel %s: %s", panel["id"], exc)
            except Exception:
                log.exception("Failed to refresh panel %s", panel["id"])
            await asyncio.sleep(0.3)  # gentle spacing between edits
