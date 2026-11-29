"""Drive & RAID health — reads the kernel's own view of the disks.

The Synology drives come up on Debian as standard Linux **mdadm** arrays, so
everything DSM used to watch is readable from sysfs, which Docker exposes to
every container read-only — no privileges, no extra packages:

* ``/sys/block/md*/md/``   array level, state, degraded count, rebuild/check
                           progress and speed, and each member's state
* ``/sys/block/sd*`` etc.  model, size, which array a drive belongs to
* ``/sys/class/hwmon/*``   drive temperatures, when the host has loaded the
                           ``drivetemp`` module (NVMe drives report on their own)

:class:`HealthMonitor` samples this every minute, keeps the latest snapshot for
the dashboard / panels, and turns *changes* (array degraded, rebuild started or
finished, drive hot, drive gone, volume nearly full) into alerts that go to a
Discord channel through the bot, to ``storage_alert`` webhooks, and to the log.

Everything here is pure file reading and tolerant of missing files; reading is
done off the event loop because ``disk_usage`` on a stale network mount blocks.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections import deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from ..jellyfin.mappers import human_bytes
from .storage import collect_storage

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.health")

SYS_ROOT = os.environ.get("MARQUEE_SYSFS_ROOT", "/sys")
SECTOR = 512
SMALL_ARRAY_BYTES = 16 * 1024 ** 3   # Synology's DSM system (~8 GB) and swap (~2 GB) mirrors
TEMP_HYSTERESIS = 3                  # °C below the warning line before "cooled down"
SPACE_HYSTERESIS = 2                 # % below the warning line before it re-arms
MAX_ALERTS = 50

_DRIVE_RE = re.compile(r"^(sd[a-z]+|hd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")
_NVME_NS_RE = re.compile(r"^nvme\d+n\d+$")

# status -> severity. Order matters for "worst of".
_SEVERITY = {
    "healthy": "ok", "checking": "info", "resyncing": "info", "repairing": "info",
    "reshaping": "info", "rebuilding": "warn", "degraded": "crit", "inactive": "crit",
    "broken": "crit",
}
_SEV_RANK = {"ok": 0, "info": 1, "warn": 2, "crit": 3}
_SYNC_LABEL = {
    "resync": "Resync", "recover": "Rebuild", "check": "Consistency check",
    "repair": "Repair", "reshape": "Reshape",
}
# The Mix look's status colours; the colour alone says how serious it is (no symbols).
_ALERT_COLORS = {"ok": 0x3BE0A1, "info": 0x3FD0FF, "warn": 0xFFB23F, "crit": 0xFF6B7A}


# ----------------------------------------------------------------- readers
def _read(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _read_int(path: str) -> int | None:
    raw = _read(path)
    if raw is None:
        return None
    try:
        return int(raw.split()[0])
    except (ValueError, IndexError):
        return None


def _listdir(path: str) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def fmt_eta(seconds: int | None) -> str:
    """3725 -> '1h 2m', 95 -> '2m', 30 -> '<1m'."""
    if not seconds or seconds <= 0:
        return ""
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m" if minutes else "<1m"


def _drive_of(member: str) -> str:
    """'sdc3' -> 'sdc', 'nvme0n1p2' -> 'nvme0n1'."""
    m = re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", member)
    if m:
        return m.group(1)
    return re.sub(r"\d+$", "", member)


def read_arrays(root: str = SYS_ROOT) -> list[dict]:
    """Every md array the kernel knows about, with progress and member states."""
    arrays: list[dict] = []
    block = os.path.join(root, "block")
    for name in _listdir(block):
        if not name.startswith("md"):
            continue
        md = os.path.join(block, name, "md")
        if not os.path.isdir(md):
            continue
        level = _read(os.path.join(md, "level")) or "unknown"
        array_state = _read(os.path.join(md, "array_state")) or "unknown"
        raid_disks = _read_int(os.path.join(md, "raid_disks")) or 0
        degraded = _read_int(os.path.join(md, "degraded")) or 0
        sync_action = (_read(os.path.join(md, "sync_action")) or "idle").lower()
        sync_completed = _read(os.path.join(md, "sync_completed")) or "none"
        sync_speed = _read_int(os.path.join(md, "sync_speed"))  # KiB/s, or None
        mismatch = _read_int(os.path.join(md, "mismatch_cnt"))
        size = (_read_int(os.path.join(block, name, "size")) or 0) * SECTOR

        members = []
        for entry in _listdir(md):
            if not entry.startswith("dev-"):
                continue
            dev = entry[4:]
            mstate = _read(os.path.join(md, entry, "state")) or ""
            flags = [f for f in mstate.replace(" ", "").split(",") if f]
            slot_raw = _read(os.path.join(md, entry, "slot")) or "none"
            members.append({
                "device": dev,
                "drive": _drive_of(dev),
                "slot": int(slot_raw) if slot_raw.isdigit() else None,
                "flags": flags,
                "in_sync": "in_sync" in flags,
                "faulty": "faulty" in flags,
                "spare": "spare" in flags or slot_raw == "none",
            })
        members.sort(key=lambda m: (m["slot"] is None, m["slot"] if m["slot"] is not None else 99, m["device"]))

        done = total = None
        m = re.match(r"^\s*(\d+)\s*/\s*(\d+)", sync_completed)
        if m:
            done, total = int(m.group(1)), int(m.group(2))
        syncing = sync_action not in ("idle", "frozen", "") and total
        percent = round(done / total * 100, 1) if (syncing and total) else None
        eta_seconds = None
        if syncing and sync_speed:
            eta_seconds = int((total - done) * SECTOR / (sync_speed * 1024))

        redundant = level not in ("raid0", "linear")
        if array_state in ("inactive", "clear"):
            status = "inactive"
        elif array_state == "broken":
            status = "broken"
        elif redundant and degraded > 0:
            status = "rebuilding" if sync_action == "recover" else "degraded"
        elif sync_action == "recover":
            status = "rebuilding"
        elif sync_action == "resync":
            status = "resyncing"
        elif sync_action == "check":
            status = "checking"
        elif sync_action == "repair":
            status = "repairing"
        elif sync_action == "reshape":
            status = "reshaping"
        else:
            status = "healthy"

        active = sum(1 for mb in members if mb["in_sync"] and not mb["faulty"])
        arrays.append({
            "name": name,
            "level": level,
            "array_state": array_state,
            "status": status,
            "severity": _SEVERITY.get(status, "warn"),
            "raid_disks": raid_disks,
            "active_disks": active,
            "degraded": degraded,
            "size": size,
            "size_h": human_bytes(size) if size else "—",
            "small": 0 < size < SMALL_ARRAY_BYTES,
            "sync_action": sync_action,
            "sync_label": _SYNC_LABEL.get(sync_action, ""),
            "sync_percent": percent,
            "sync_speed_kib": sync_speed if syncing else None,
            "sync_speed_h": (human_bytes(sync_speed * 1024) + "/s") if (syncing and sync_speed) else "",
            "eta_seconds": eta_seconds,
            "eta_h": fmt_eta(eta_seconds),
            "mismatch_cnt": mismatch,
            "members": members,
        })
    return arrays


def _drive_temps(root: str) -> dict[str, float]:
    """{drive: °C} from hwmon sensors (drivetemp for SATA/SAS, nvme for NVMe)."""
    temps: dict[str, float] = {}
    hw = os.path.join(root, "class", "hwmon")
    for h in _listdir(hw):
        base = os.path.join(hw, h)
        name = _read(os.path.join(base, "name")) or ""
        if name not in ("drivetemp", "nvme"):
            continue
        milli = _read_int(os.path.join(base, "temp1_input"))
        if milli is None:
            continue
        dev = os.path.join(base, "device")
        targets: list[str] = []
        if name == "drivetemp":
            targets = _listdir(os.path.join(dev, "block"))
        else:
            targets = [d for d in _listdir(dev) if _NVME_NS_RE.match(d)]
        for t in targets:
            temps[t] = round(milli / 1000, 1)
    return temps


def read_drives(root: str = SYS_ROOT, arrays: list[dict] | None = None) -> list[dict]:
    """Physical drives with model, size, temperature and array membership."""
    member_of: dict[str, list[dict]] = {}
    for arr in arrays or []:
        for mb in arr["members"]:
            member_of.setdefault(mb["drive"], []).append({
                "array": arr["name"], "device": mb["device"], "faulty": mb["faulty"],
                "in_sync": mb["in_sync"], "spare": mb["spare"],
            })
    temps = _drive_temps(root)
    drives = []
    block = os.path.join(root, "block")
    for name in _listdir(block):
        if not _DRIVE_RE.match(name):
            continue
        base = os.path.join(block, name)
        size = (_read_int(os.path.join(base, "size")) or 0) * SECTOR
        if size == 0:
            continue  # empty card reader slots etc.
        model = (_read(os.path.join(base, "device", "model")) or "").strip()
        vendor = (_read(os.path.join(base, "device", "vendor")) or "").strip()
        if vendor and vendor.upper() not in ("ATA", "") and not model.upper().startswith(vendor.upper()):
            model = f"{vendor} {model}".strip()
        rotational = _read_int(os.path.join(base, "queue", "rotational"))
        mem = member_of.get(name, [])
        drives.append({
            "name": name,
            "model": model or name,
            "size": size,
            "size_h": human_bytes(size),
            "kind": "NVMe" if name.startswith("nvme") else ("HDD" if rotational == 1 else "SSD" if rotational == 0 else ""),
            "temp_c": temps.get(name),
            "arrays": mem,
            "faulty": any(m["faulty"] for m in mem),
        })
    return drives


def _worst(severities) -> str:
    worst = "ok"
    for s in severities:
        if _SEV_RANK.get(s, 0) > _SEV_RANK[worst]:
            worst = s
    return worst


def _windows_sysfs(root: str) -> bool:
    """True on Windows when reading the real system (tests pass their own fake root)."""
    return os.name == "nt" and root == SYS_ROOT


def collect_health(storage_paths: list[str], root: str = SYS_ROOT, temp_warn: int = 50,
                   space_warn: int = 90, hide_small: bool = True) -> dict:
    """One full snapshot: arrays, drives, volumes, and an overall verdict."""
    if _windows_sysfs(root):
        from .health_windows import read_drives_windows

        arrays, drives, platform = [], read_drives_windows(), "windows"
    else:
        arrays = read_arrays(root)
        drives = read_drives(root, arrays)
        platform = "linux"
    storage = collect_storage(storage_paths or [])
    shown = [a for a in arrays if not (hide_small and a["small"])] or arrays
    hot = [d for d in drives if d["temp_c"] is not None and d["temp_c"] >= temp_warn]
    full = [p for p in storage["paths"] if p["available"] and p["percent"] >= space_warn]
    sick = [d for d in drives if _drive_severity(d) != "ok"]
    severity = _worst([a["severity"] for a in shown] + [_drive_severity(d) for d in sick]
                      + (["warn"] if hot else []) + (["warn"] if full else []))
    temps = [d["temp_c"] for d in drives if d["temp_c"] is not None]
    return {
        "platform": platform,
        "drive_health_available": any("health" in d for d in drives),
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "arrays": shown,
        "hidden_arrays": [a["name"] for a in arrays if a not in shown],
        "drives": drives,
        "storage": storage,
        "severity": severity,
        "summary": _summary(shown, hot, full, drives),
        "max_temp_c": max(temps) if temps else None,
        "temps_available": bool(temps),
        "md_available": bool(arrays),
        "temp_warn": temp_warn,
        "space_warn": space_warn,
    }


def _drive_severity(drive: dict) -> str:
    """A drive's own verdict, where the system gives one (Windows does; sysfs doesn't)."""
    return {"warning": "warn", "unhealthy": "crit"}.get(str(drive.get("health") or "").lower(), "ok")


def _summary(arrays: list[dict], hot: list[dict], full: list[dict], drives: list[dict] | None = None) -> str:
    rated = [d for d in drives or [] if "health" in d]
    if not arrays and rated:  # no RAID, but the system rates each drive (Windows)
        bad = [d for d in rated if _drive_severity(d) != "ok"]
        if bad:
            head = "; ".join(f"{d['name']} {str(d['health']).lower()}" for d in bad)
        else:
            head = f"Healthy · {len(rated)} drive{'s' if len(rated) != 1 else ''}"
    elif not arrays:
        head = "No RAID arrays visible"
    else:
        bad = [a for a in arrays if a["severity"] in ("warn", "crit")]
        busy = [a for a in arrays if a["severity"] == "info"]
        if bad:
            head = "; ".join(_array_line(a) for a in bad)
        elif busy:
            head = "Healthy · " + "; ".join(_array_line(a) for a in busy)
        else:
            head = f"Healthy · {len(arrays)} array{'s' if len(arrays) != 1 else ''}"
    extra = []
    if hot:
        extra.append("hot: " + ", ".join(f"{d['name']} {d['temp_c']:.0f}°C" for d in hot))
    if full:
        extra.append("nearly full: " + ", ".join(f"{p['label']} {p['percent']}%" for p in full))
    return head + (" · " + " · ".join(extra) if extra else "")


def _array_line(a: dict) -> str:
    """'md2 RAID5 rebuilding 42% (ETA 3h 10m)'."""
    bits = [f"{a['name']} {a['level'].upper()}", a["status"]]
    if a["sync_percent"] is not None:
        bits.append(f"{a['sync_percent']:.0f}%")
    if a["status"] in ("degraded", "rebuilding"):
        bits.append(f"{a['active_disks']}/{a['raid_disks']} drives")
    line = " ".join(bits)
    if a["eta_h"]:
        line += f" (ETA {a['eta_h']})"
    return line


# -------------------------------------------------------------- monitor
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def diff_alerts(prev: dict | None, cur: dict, *, notify_checks: bool = True,
                first_run: bool = False) -> list[dict]:
    """Compare two snapshots and describe what changed as alert dicts.

    On the first run only bad states are reported (degraded, hot, full), so a
    restart never replays "healthy" noise.
    """
    alerts: list[dict] = []
    temp_warn = cur.get("temp_warn", 50)
    space_warn = cur.get("space_warn", 90)

    def add(severity: str, key: str, title: str, text: str) -> None:
        alerts.append({"severity": severity, "key": key, "title": title, "text": text, "at": _now_iso()})

    prev_arrays = {a["name"]: a for a in (prev or {}).get("arrays", [])}
    for a in cur.get("arrays", []):
        name = a["name"]
        p = prev_arrays.get(name)
        label = f"{name} ({a['level'].upper()}, {a['size_h']})"
        bad_now = a["status"] in ("degraded", "inactive", "broken")
        faulty = [m["device"] for m in a["members"] if m["faulty"]]
        missing = max(0, a["raid_disks"] - len([m for m in a["members"] if not m["spare"]]))
        detail = []
        if faulty:
            detail.append("faulty: " + ", ".join(faulty))
        if missing:
            detail.append(f"{missing} member{'s' if missing != 1 else ''} missing")
        dtext = (" — " + "; ".join(detail)) if detail else ""

        if p is None:
            if bad_now:
                add("crit", f"array:{name}:{a['status']}", f"Array {name} is {a['status'].upper()}",
                    f"{label}: {a['active_disks']} of {a['raid_disks']} drives in sync{dtext}.")
            elif a["status"] == "rebuilding":
                add("warn", f"array:{name}:rebuilding", f"Array {name} is rebuilding",
                    f"{label}: {_array_line(a)}.")
            continue

        was_bad = p["status"] in ("degraded", "inactive", "broken", "rebuilding")
        recovered = False
        if a["status"] in ("degraded", "inactive", "broken") and p["status"] not in ("degraded", "inactive", "broken"):
            advice = ("The data is still readable, but another drive failure would lose it — replace the drive soon."
                      if a["status"] == "degraded" else "The array is not serving data.")
            add("crit", f"array:{name}:{a['status']}", f"Array {name} is {a['status'].upper()}",
                f"{label}: {a['active_disks']} of {a['raid_disks']} drives in sync{dtext}. {advice}")
        elif a["status"] not in ("degraded", "inactive", "broken", "rebuilding") and was_bad and a["degraded"] == 0:
            recovered = True
            took = ""
            if p["sync_action"] == "recover" and p.get("_sync_started"):
                took = f" Rebuild took {fmt_eta(int(time.time() - p['_sync_started']))}."
            add("ok", f"array:{name}:recovered", f"Array {name} is healthy again",
                f"{label}: all {a['raid_disks']} drives in sync.{took}")

        # newly faulty members on an array that was already degraded
        prev_faulty = {m["device"] for m in p["members"] if m["faulty"]}
        new_faulty = [d for d in faulty if d not in prev_faulty]
        if new_faulty and p["status"] in ("degraded", "rebuilding"):
            add("crit", f"array:{name}:faulty:{','.join(new_faulty)}", f"Another drive failed in {name}",
                f"{label}: {', '.join(new_faulty)} marked faulty. {a['active_disks']} of {a['raid_disks']} in sync.")

        # sync (rebuild / resync / check / repair / reshape) started or finished
        sa, psa = a["sync_action"], p["sync_action"]
        running = lambda s: s not in ("idle", "frozen", "")  # noqa: E731
        is_check = lambda s: s in ("check", "repair")  # noqa: E731
        # carry the start time forward so "finished" can say how long it took
        if running(sa):
            a["_sync_started"] = p.get("_sync_started") if sa == psa and p.get("_sync_started") else time.time()
        if running(sa) and sa != psa:
            if notify_checks or not is_check(sa):
                lbl = _SYNC_LABEL.get(sa, sa.title())
                eta = f" ETA {a['eta_h']}." if a["eta_h"] else ""
                add("warn" if sa == "recover" else "info", f"array:{name}:sync:{sa}",
                    f"{lbl} started on {name}", f"{label}.{eta}")
        elif running(psa) and not running(sa) and not (recovered and psa == "recover"):
            if notify_checks or not is_check(psa):
                lbl = _SYNC_LABEL.get(psa, psa.title())
                sev = "ok"
                text = f"{label}."
                if p.get("_sync_started"):
                    text += f" Took {fmt_eta(int(time.time() - p['_sync_started']))}."
                if is_check(psa) and (a.get("mismatch_cnt") or 0) > 0:
                    sev = "warn"
                    text += f" Found {a['mismatch_cnt']} mismatched sectors — run a repair."
                add(sev, f"array:{name}:sync-done:{psa}", f"{lbl} finished on {name}", text)

    # arrays that disappeared entirely (hidden-by-setting arrays don't count)
    cur_names = {a["name"] for a in cur.get("arrays", [])} | set(cur.get("hidden_arrays", []))
    for name, p in prev_arrays.items():
        if name not in cur_names:
            add("crit", f"array:{name}:gone", f"Array {name} disappeared",
                f"{name} ({p['level'].upper()}, {p['size_h']}) is no longer visible to the kernel.")

    # drives: hot / cooled (with hysteresis, carried in the snapshot) / gone
    prev_drives = {d["name"]: d for d in (prev or {}).get("drives", [])}
    for d in cur.get("drives", []):
        pd = prev_drives.get(d["name"]) or {}
        # The system's own verdict on the drive (Windows: Healthy / Warning / Unhealthy).
        if "health" in d:
            sev, was = _drive_severity(d), _drive_severity(pd) if pd else "ok"
            if sev != "ok" and (sev != was or not pd):
                why = f" ({d['status']})" if d.get("status") and d["status"] != "OK" else ""
                add(sev, f"drive:{d['name']}:health:{d['health']}",
                    f"{d['name']} reports a problem: {str(d['health']).lower()}",
                    f"Windows rates {d['model']} ({d['size_h']}) as {d['health']}{why}. "
                    "Copy anything important off it and plan to replace it.")
            elif sev == "ok" and was != "ok" and pd:
                add("ok", f"drive:{d['name']}:health:ok", f"{d['name']} is healthy again",
                    f"Windows rates {d['model']} as {d['health']} again.")
        t = d["temp_c"]
        was_hot = bool(pd.get("_hot"))
        if t is None:
            d["_hot"] = was_hot
            continue
        if not was_hot and t >= temp_warn:
            d["_hot"] = True
            add("warn", f"drive:{d['name']}:hot", f"{d['name']} is running hot ({t:.0f}°C)",
                f"{d['model']} is at {t:.0f}°C (warning at {temp_warn}°C). Check airflow and fans.")
        elif was_hot and t < temp_warn - TEMP_HYSTERESIS:
            d["_hot"] = False
            add("ok", f"drive:{d['name']}:cool", f"{d['name']} cooled down ({t:.0f}°C)",
                f"{d['model']} is back to {t:.0f}°C.")
        else:
            d["_hot"] = was_hot
    cur_drives = {d["name"] for d in cur.get("drives", [])}
    for name, pd in prev_drives.items():
        if name not in cur_drives and pd.get("arrays"):
            add("crit", f"drive:{name}:gone", f"Drive {name} disappeared",
                f"{pd['model']} ({pd['size_h']}), a member of "
                f"{', '.join(m['array'] for m in pd['arrays'])}, is no longer visible.")

    # volumes nearly full (re-arms once usage drops a little below the line)
    prev_paths = {p["path"]: p for p in ((prev or {}).get("storage") or {}).get("paths", [])}
    for v in (cur.get("storage") or {}).get("paths", []):
        pv = prev_paths.get(v["path"]) or {}
        was_full = bool(pv.get("_full"))
        if not v["available"]:
            v["_full"] = was_full
            continue
        if not was_full and v["percent"] >= space_warn:
            v["_full"] = True
            add("warn", f"space:{v['path']}", f"{v['label']} is {v['percent']}% full",
                f"Only {v['free_h']} free of {v['total_h']} on {v['label']}.")
        elif was_full and v["percent"] < space_warn - SPACE_HYSTERESIS:
            v["_full"] = False
        else:
            v["_full"] = was_full
    return alerts


class HealthMonitor:
    """Samples drive/array health and raises alerts on changes."""

    def __init__(self, app: "AppState", root: str | None = None) -> None:
        self.app = app
        self.root = root or SYS_ROOT
        self._task: asyncio.Task | None = None
        self.snapshot: dict | None = None   # alert baseline (moved only by tick)
        self._view: dict | None = None      # extra on-demand reads for the UI
        self.alerts: deque[dict] = deque(maxlen=MAX_ALERTS)
        self.last_run: str | None = None
        self._loaded = False

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-health")
            log.info("Drive health monitor started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # ----------------------------------------------------------- sampling
    def _settings(self) -> dict[str, Any]:
        s = self.app.settings
        return {
            "paths": list(getattr(s, "storage_paths", None) or []),
            "temp_warn": int(getattr(s, "health_temp_warn", 50) or 50),
            "space_warn": int(getattr(s, "health_space_warn", 90) or 90),
            "hide_small": bool(getattr(s, "health_hide_small_arrays", True)),
            "notify_checks": bool(getattr(s, "health_notify_checks", True)),
            "interval": max(15, int(getattr(s, "health_interval", 60) or 60)),
            "enabled": bool(getattr(s, "health_enabled", True)),
        }

    async def sample(self) -> dict:
        cfg = self._settings()
        return await asyncio.to_thread(
            collect_health, cfg["paths"], self.root, cfg["temp_warn"], cfg["space_warn"], cfg["hide_small"]
        )

    async def current(self, max_age: float = 20.0) -> dict:
        """Latest snapshot for the dashboard, re-read if older than ``max_age`` s.

        Fresh reads are cached separately and never replace ``self.snapshot``:
        that one is the alert baseline, and only :meth:`tick` may move it, or a
        change first seen by a page load would never raise its alert.
        """
        best = None
        for snap in (self.snapshot, self._view):
            if snap and (best is None or snap["_mono"] > best["_mono"]):
                best = snap
        if best is None or (time.monotonic() - best["_mono"]) > max_age:
            best = await self.sample()
            best["_mono"] = time.monotonic()
            self._view = best
        return best

    async def _load_history(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            saved = await self.app.db.get_meta("health_alerts") or []
            for a in saved[-MAX_ALERTS:]:
                self.alerts.append(a)
        except Exception:
            log.debug("No saved health alerts", exc_info=True)

    async def _run(self) -> None:
        await self._load_history()
        first = True
        while True:
            cfg = self._settings()
            try:
                if cfg["enabled"]:
                    await self.tick(first_run=first)
                    first = False
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Drive health tick failed")
            # Sample faster while an array is rebuilding so progress stays fresh.
            busy = any(a["sync_action"] not in ("idle", "frozen") for a in (self.snapshot or {}).get("arrays", []))
            await asyncio.sleep(min(cfg["interval"], 30) if busy else cfg["interval"])

    async def tick(self, first_run: bool = False) -> list[dict]:
        cfg = self._settings()
        cur = await self.sample()
        cur["_mono"] = time.monotonic()
        alerts = diff_alerts(self.snapshot, cur, notify_checks=cfg["notify_checks"], first_run=first_run)
        self.snapshot = cur
        self.last_run = cur["updated_at"]
        for a in alerts:
            await self._notify(a)
        return alerts

    # ------------------------------------------------------------ alerting
    async def _notify(self, alert: dict) -> None:
        self.alerts.append(alert)
        from ..alerts import push  # the desktop app's tray feed

        sev = alert.get("severity")
        push(self.app, sev if sev in ("warn", "crit") else "info", alert.get("title") or "Drive health",
             alert.get("text") or "", "/live", "drives")
        level = logging.WARNING if alert["severity"] in ("warn", "crit") else logging.INFO
        log.log(level, "%s — %s", alert["title"], alert["text"])
        try:
            await self.app.db.set_meta("health_alerts", list(self.alerts))
        except Exception:
            log.debug("Could not persist health alerts", exc_info=True)
        wm = getattr(self.app, "webhooks", None)
        if wm is not None:
            try:
                await wm.dispatch_event("storage_alert", {
                    "severity": alert["severity"], "title": alert["title"], "text": alert["text"],
                    "display_title": alert["title"], "summary_line": (self.snapshot or {}).get("summary", ""),
                })
            except Exception:
                log.exception("storage_alert webhook dispatch failed")
        await self._post_to_discord(alert)
        poster = getattr(self.app, "shared_poster", None)
        if poster is not None:  # the shared Discord bot's Storage heads-up
            try:
                await poster.alert(alert)
            except Exception:  # noqa: BLE001 - alerting must never raise
                log.debug("shared Discord alert failed", exc_info=True)

    async def _post_to_discord(self, alert: dict, summary: str | None = None) -> dict:
        channel_id = str(getattr(self.app.settings, "health_alert_channel_id", "") or "").strip()
        bot = getattr(self.app, "bot", None)
        if not channel_id or bot is None:
            return {"ok": False, "error": "No alert channel or bot"}
        try:
            import discord

            if not bot.is_ready():
                return {"ok": False, "error": "Bot not connected"}
            channel = bot.get_channel(int(channel_id)) or await bot.fetch_channel(int(channel_id))
            embed = discord.Embed(
                title=alert["title"][:256],
                description=alert["text"],
                color=_ALERT_COLORS.get(alert["severity"], 0x3FD0FF),
                timestamp=datetime.now(timezone.utc),
            )
            embed.set_author(name="Drive health")
            if summary is None:
                summary = (self.snapshot or {}).get("summary")
            if summary:
                embed.add_field(name="Status", value=summary[:1024], inline=False)
            server = ((getattr(self.app, "_ctx_cache", None) or {}).get("server") or {}).get("name") or "Marquee"
            embed.set_footer(text=server)
            mention = str(getattr(self.app.settings, "health_alert_mention", "") or "").strip()
            content = mention if (mention and alert["severity"] == "crit") else None
            msg = await channel.send(content=content, embed=embed)
            from ..discord_own import remember

            await remember(self.app, channel_id, msg.id)
            return {"ok": True}
        except Exception as exc:  # noqa: BLE001 - alerting must never raise
            log.warning("Could not post drive alert to Discord: %s", exc)
            return {"ok": False, "error": str(exc)}

    async def send_test(self) -> dict:
        snap = await self.current()
        alert = {"severity": "info", "key": "test", "title": "Test alert from Marquee",
                 "text": "Drive health alerts will be posted here.", "at": _now_iso()}
        result = await self._post_to_discord(alert, summary=snap.get("summary", ""))
        wm = getattr(self.app, "webhooks", None)
        if wm is not None:
            try:
                await wm.dispatch_event("storage_alert", {**alert, "display_title": alert["title"],
                                                          "summary_line": snap.get("summary", "")})
            except Exception:
                pass
        return result
