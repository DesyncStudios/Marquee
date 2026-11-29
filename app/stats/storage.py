"""Disk usage for the configured storage paths.

Jellyfin exposes no clean disk-space API, so we read the mounted volume(s)
directly with :func:`shutil.disk_usage`. In the container the library volume
is mounted read-only at ``/media`` (configurable via ``STORAGE_PATHS``); on a
PC the defaults are its own drives.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from ..jellyfin.mappers import human_bytes

log = logging.getLogger("marquee.storage")


_DRIVE_ROOT = re.compile(r"^([A-Za-z]):[\\/]*$")


@lru_cache(maxsize=64)
def _volume_name(letter: str) -> str:
    """A Windows drive's own label ("Main"), or '' when it has none."""
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(f"{letter}:\\"), buf, 261,
                                                        None, None, None, None, 0):
            return buf.value.strip()
    except Exception:
        pass
    return ""


def _label(path: str) -> str:
    m = _DRIVE_ROOT.match(path or "")
    if m:  # a Windows drive: "Main (C:)", or "C:" when it has no name
        letter = m.group(1).upper()
        name = _volume_name(letter) if os.name == "nt" else ""
        return f"{name} ({letter}:)" if name else f"{letter}:"
    base = os.path.basename(os.path.normpath(path))
    return base or path


NOT_MOUNTED = ("Not mounted: add your media folder to Marquee's container as {path} (read-only is fine) "
               "to see how full its drives are.")


def _inside_container_only(path: str) -> bool:
    """In Docker: is ``path`` on the container's own filesystem, with no host folder mounted on it
    or above it? Then its size would be Docker's disk, not the media drives."""
    try:
        from ..config import in_docker

        if not in_docker():
            return False
        p = os.path.realpath(path)
        while True:
            if os.path.ismount(p):
                return p == "/"
            parent = os.path.dirname(p)
            if parent == p:
                return True
            p = parent
    except OSError:
        return False


def path_usage(path: str) -> dict:
    try:
        if _inside_container_only(path):
            raise OSError(NOT_MOUNTED.format(path=path))
        usage = shutil.disk_usage(path)
    except (FileNotFoundError, PermissionError, NotADirectoryError, OSError) as exc:
        return {
            "label": _label(path),
            "path": path,
            "available": False,
            "error": str(exc),
            "total": 0,
            "used": 0,
            "free": 0,
            "percent": 0,
            "total_h": "—",
            "used_h": "—",
            "free_h": "—",
        }
    total, used, free = usage.total, usage.used, usage.free
    percent = int(round(used / total * 100)) if total else 0
    return {
        "label": _label(path),
        "path": path,
        "available": True,
        "total": total,
        "used": used,
        "free": free,
        "percent": percent,
        "total_h": human_bytes(total),
        "used_h": human_bytes(used),
        "free_h": human_bytes(free),
    }


def collect_storage(paths: list[str]) -> dict:
    """Per-path usage plus an aggregate across all available paths.

    Blocking (``statvfs``); from async code use :func:`storage_snapshot`.
    """
    entries = [path_usage(p) for p in paths]
    return _aggregate(entries)


def _aggregate(entries: list[dict]) -> dict:
    valid = [e for e in entries if e["available"]]
    total = sum(e["total"] for e in valid)
    used = sum(e["used"] for e in valid)
    free = sum(e["free"] for e in valid)
    percent = int(round(used / total * 100)) if total else 0
    return {
        "paths": entries,
        "count": len(valid),
        "total": total,
        "used": used,
        "free": free,
        "percent": percent,
        "total_h": human_bytes(total),
        "used_h": human_bytes(used),
        "free_h": human_bytes(free),
    }


# ------------------------------------------------------------- async probe
# ``statvfs`` on a hard-mounted NFS share that has gone away blocks forever and
# can't be cancelled. Running it on the event loop froze the whole app (web UI,
# recorder, panels, the bot's gateway heartbeat). So: a small dedicated pool, a
# timeout, at most one read in flight per path set, and the last good answer
# served (marked ``stale``) while a read is stuck.
_EXEC = ThreadPoolExecutor(max_workers=2, thread_name_prefix="marquee-statvfs")
_CACHE: dict[tuple, tuple[float, dict]] = {}
_INFLIGHT: dict[tuple, asyncio.Future] = {}


def _unavailable(paths: list[str], reason: str) -> dict:
    return _aggregate([{
        "label": _label(p), "path": p, "available": False, "error": reason,
        "total": 0, "used": 0, "free": 0, "percent": 0,
        "total_h": "—", "used_h": "—", "free_h": "—",
    } for p in paths])


async def storage_snapshot(paths: list[str], *, max_age: float = 30.0, timeout: float = 3.0) -> dict:
    key = tuple(paths or [])
    if not key:
        return _aggregate([])
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < max_age:
        return hit[1]
    fut = _INFLIGHT.get(key)
    if fut is None or fut.done():
        fut = asyncio.get_running_loop().run_in_executor(_EXEC, collect_storage, list(key))
        _INFLIGHT[key] = fut
    try:
        result = await asyncio.wait_for(asyncio.shield(fut), timeout)
    except asyncio.TimeoutError:
        log.warning("Storage read of %s is taking over %ss — is a network mount hung?", ", ".join(key), timeout)
        if hit:
            return {**hit[1], "stale": True}
        return _unavailable(list(key), f"timed out after {timeout:.0f}s (mount not responding)")
    _CACHE[key] = (time.monotonic(), result)
    return result
