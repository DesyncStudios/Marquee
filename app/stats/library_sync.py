"""Background library metadata sync (sizes / total time / file counts).

Jellyfin exposes no per-library size, so — like Jellystat's "Complete Sync" —
we enumerate each library's items (paginated, with MediaSources) and sum file
size + runtime, count files, and grab series/season/episode totals. The result
is cached as a ``library_stats`` meta blob, plus an item→library map so the
Libraries page can join playback history to per-library plays/last-activity.

Runs ~45s after boot and every 6h; can also be triggered on demand.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ..jellyfin.client import JellyfinError

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.libsync")

INTERVAL = 6 * 3600  # 6 hours
SHOW_TYPES = {"tvshows", "mixed"}


class LibrarySync:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self.syncing = False
        self.last_synced: str | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-libsync")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(45)  # let the app settle before the first heavy scan
        while True:
            try:
                await self.sync()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Library sync failed")
            hrs = int(getattr(self.app.settings, "library_sync_hours", 6) or 6)
            await asyncio.sleep(max(600, hrs * 3600))

    async def sync(self) -> bool:
        if self.syncing:
            return False
        jf = self.app.jellyfin
        if jf is None:
            return False
        self.syncing = True
        try:
            return await self._sync(jf)
        except JellyfinError as exc:
            # Jellyfin down (or gone part way): keep the saved library map and
            # stats. Replacing them now would empty the table until the next scan.
            log.warning("Library sync skipped, Jellyfin isn't answering; keeping the saved library map. (%s)", exc)
            return False
        finally:
            self.syncing = False

    async def _sync(self, jf) -> bool:
        # strict: an unreachable Jellyfin raises instead of looking like "no libraries"
        folders = await jf.get_virtual_folders(strict=True)
        excluded = set(getattr(self.app.settings, "excluded_libraries", []) or [])
        stats: list[dict] = []
        item_rows: list[tuple] = []
        for lib in folders:
            lid = lib.get("id")
            if not lid or lib.get("name") in excluded:
                continue
            scan = await jf.scan_library(lid, strict=True)
            ctype = lib.get("type") or "mixed"
            entry = {
                "name": lib.get("name"),
                "type": ctype,
                "files": scan["files"],
                "size": scan["size"],
                "runtime": scan["runtime"],
                "locations": lib.get("locations") or [],
            }
            if ctype in SHOW_TYPES:
                entry["series"] = await jf.count_items(lid, "Series")
                entry["seasons"] = await jf.count_items(lid, "Season")
                entry["episodes"] = await jf.count_items(lid, "Episode")
            stats.append(entry)
            for row in scan["items"]:
                iid = row[0]
                genres = row[3] if len(row) > 3 else ""
                if iid:
                    item_rows.append((iid, lib.get("name"), ctype, genres))

        await self.app.db.replace_item_library(item_rows)
        self.last_synced = datetime.now(timezone.utc).isoformat(timespec="seconds")
        await self.app.db.set_meta("library_stats", {"libraries": stats, "synced_at": self.last_synced})
        log.info("Library sync done: %d libraries, %d items", len(stats), len(item_rows))
        return True
