"""A short feed of things an admin wants to hear about, for the desktop app's tray.

``GET /api/alerts?since=<cursor>`` returns what happened after that cursor.
Items come from:

* a watcher that checks every 15 seconds whether the Discord bot and Jellyfin
  are up, and records each change (offline, back online, a refused token);
* drive and RAID health changes (the same alerts Discord gets);
* a scheduled backup that failed;
* a sign-in lockout.

The feed lives in memory (the last 200 items). A cursor is ``<boot>:<n>``; after
a restart the boot part changes, so an old cursor gets every item still held,
with ``"reset": true``.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from collections import deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .state import AppState

log = logging.getLogger("marquee.alerts")

LEVELS = ("info", "warn", "crit")
WATCH_SECONDS = 15


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AlertFeed:
    MAX = 200

    def __init__(self, app: "AppState") -> None:
        self.app = app
        self.boot = secrets.token_hex(4)
        self.items: deque[dict] = deque(maxlen=self.MAX)
        self.n = 0
        self._seen: dict[str, str] = {}      # watched thing -> last state
        self._pending: dict[str, int] = {}   # watched thing -> checks it has looked down
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------ the feed
    def add(self, level: str, title: str, text: str = "", path: str = "/", key: str = "") -> dict:
        self.n += 1
        item = {"id": f"{self.boot}-{self.n}", "time": _now(), "level": level if level in LEVELS else "info",
                "title": title, "text": text, "path": path, "key": key, "_n": self.n}
        self.items.append(item)
        return item

    def since(self, cursor: str | None) -> dict:
        boot, _, num = (cursor or "").partition(":")
        same = boot == self.boot and num.isdigit()
        start = int(num) if same else 0
        out = [{k: v for k, v in i.items() if k != "_n"} for i in self.items if i["_n"] > start]
        return {"cursor": f"{self.boot}:{self.n}", "items": out, "reset": bool(cursor) and not same}

    # ---------------------------------------------------------- watcher
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-alerts")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(WATCH_SECONDS)  # let the bot and Jellyfin connect first
        while True:
            try:
                self.check()
            except Exception:  # noqa: BLE001 - the feed must never stop the app
                log.debug("alert watcher failed", exc_info=True)
            await asyncio.sleep(WATCH_SECONDS)

    def _changed(self, what: str, now: str, settle: int = 2) -> str | None:
        """The new state when it differs from the last one and has held for ``settle`` checks."""
        before = self._seen.get(what)
        if before is None:
            self._seen[what] = now
            return None
        if now == before:
            self._pending.pop(what, None)
            return None
        n = self._pending.get(what, 0) + 1
        if n < settle:
            self._pending[what] = n
            return None
        self._pending.pop(what, None)
        self._seen[what] = now
        return now

    def check(self) -> None:
        """One look at the bot and Jellyfin; records changes."""
        app = self.app
        runner = getattr(app, "bot_runner", None)
        if runner is not None:
            st = runner.status()
            state = st["state"] if st["state"] in ("online", "bad_token", "off") else "down"
            first = "bot" not in self._seen
            new = self._changed("bot", state)
            if first and state == "bad_token":
                new = state
            if new == "online":
                self.add("info", "The Discord bot is back online", st.get("user") or "", "/discord", "bot")
            elif new == "bad_token":
                self.add("crit", "Discord turned the bot token down", st.get("error") or "", "/settings", "bot")
            elif new == "down":
                self.add("warn", "The Discord bot is offline",
                         st.get("error") or "Marquee keeps trying to reconnect.", "/settings", "bot")
        jf = getattr(app, "jellyfin", None)
        if jf is not None and getattr(jf, "internal_url", "") and app.settings.jellyfin_api_key:
            state = "down" if jf.offline else "up"
            new = self._changed("jellyfin", state)
            if new == "down":
                self.add("warn", "Jellyfin isn't answering", jf.offline_reason or "", "/live", "jellyfin")
            elif new == "up":
                self.add("info", "Jellyfin is back", "", "/live", "jellyfin")


def push(app, level: str, title: str, text: str = "", path: str = "/", key: str = "") -> None:
    """Add an item if the feed exists. Never raises."""
    feed = getattr(app, "alerts", None)
    if feed is None:
        return
    try:
        feed.add(level, title, text, path, key)
    except Exception:  # noqa: BLE001
        log.debug("alert push failed", exc_info=True)
