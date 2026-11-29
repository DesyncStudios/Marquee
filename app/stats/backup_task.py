"""Scheduled database backups (Jellystat parity).

Writes a consistent ``VACUUM INTO`` snapshot of the history DB into
``<config_dir>/backups`` on an interval, pruning to a retention count. Backups
are also creatable on demand and restorable from the Settings → Maintenance UI.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.backup")


def backups_dir(app: "AppState") -> str:
    d = os.path.join(os.path.dirname(app.config.db_path) or ".", "backups")
    os.makedirs(d, exist_ok=True)
    return d


class BackupTask:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self.last_run: str | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-backup")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(120)  # settle before first check
        while True:
            hrs = int(getattr(self.app.settings, "backup_hours", 0) or 0)
            if hrs > 0:
                try:
                    await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.exception("Scheduled backup failed")
                    from ..alerts import push

                    push(self.app, "warn", "A scheduled backup failed",
                         f"{type(exc).__name__}. Settings, Logs says why.", "/settings", "backup")
                await asyncio.sleep(max(3600, hrs * 3600))
            else:
                await asyncio.sleep(3600)  # disabled — re-check hourly

    async def run_once(self) -> str:
        d = backups_dir(self.app)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = os.path.join(d, f"marquee-{ts}.db")
        await self.app.db.vacuum_into(path)
        self.last_run = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._prune()
        log.info("Backup written: %s", os.path.basename(path))
        return path

    def _prune(self) -> None:
        keep = int(getattr(self.app.settings, "backup_keep", 7) or 7)
        files = sorted(self.list_files(), key=lambda f: f["name"], reverse=True)
        for f in files[keep:]:
            try:
                os.remove(os.path.join(backups_dir(self.app), f["name"]))
            except OSError:
                pass

    def list_files(self) -> list[dict]:
        d = backups_dir(self.app)
        out = []
        for name in os.listdir(d):
            if name.endswith(".db") and name.startswith("marquee-"):
                p = os.path.join(d, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out.append({
                    "name": name,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                })
        return sorted(out, key=lambda f: f["name"], reverse=True)
