"""Drive health on Windows, where there is no ``/sys``.

Windows keeps its own view of every physical disk: model, size, HDD/SSD/NVMe,
and a health verdict (Healthy, Warning, Unhealthy) that already folds in SMART.
Marquee reads it with one hidden PowerShell call per sample. Temperatures come
from the disk's reliability counters, which Windows only shares with a program
running as administrator, so without that they are simply left out.

The drives come back in the same shape :func:`app.stats.health.read_drives`
returns, plus ``health``, so the rest of the monitor (alerts, panels, the
dashboard) works unchanged. Windows has no mdadm arrays; ``arrays`` stays empty.
"""
from __future__ import annotations

import json
import logging
import subprocess

from ..jellyfin.mappers import human_bytes

log = logging.getLogger("marquee.health")

# Straight from the storage WMI classes (half a second; Get-PhysicalDisk takes
# three times as long). Errors (a USB bridge that won't answer) are swallowed
# so one odd disk never hides the rest. Reliability counters (temperature,
# wear) are only asked for when Windows will share them: as administrator.
_NS = "root/Microsoft/Windows/Storage"
_PS_DISKS = (
    "$ErrorActionPreference = 'SilentlyContinue'; "
    f"$d = @(Get-CimInstance -Namespace {_NS} -ClassName MSFT_PhysicalDisk | "
    "Select-Object DeviceId, FriendlyName, Size, MediaType, BusType, HealthStatus, OperationalStatus); "
    "$r = @(); "
)
_PS_COUNTERS = (
    f"$r = @(Get-CimInstance -Namespace {_NS} -ClassName MSFT_StorageReliabilityCounter | "
    "Select-Object DeviceId, Temperature, Wear); "
)
_PS_END = "ConvertTo-Json -Compress -Depth 3 -InputObject @{ disks = $d; counters = $r }"

_CREATE_NO_WINDOW = 0x08000000
# MSFT_PhysicalDisk enums, as numbers.
_MEDIA = {3: "HDD", 4: "SSD", 5: "SCM"}
_BUS = {1: "SCSI", 3: "ATA", 6: "Fibre Channel", 7: "USB", 8: "RAID", 9: "iSCSI", 10: "SAS", 11: "SATA",
        12: "SD", 13: "MMC", 15: "File-backed", 16: "Storage Spaces", 17: "NVMe"}
_HEALTH = {0: "Healthy", 1: "Warning", 2: "Unhealthy", 5: "Unknown"}
_OPSTATUS = {2: "OK", 3: "Degraded", 5: "Predictive failure", 6: "Error", 7: "Non-recoverable error",
             10: "Stopped", 13: "Lost communication", 15: "Dormant", 0xD00D: "Transient error",
             0xD00E: "Failed media", 0xD012: "IO error", 0xD013: "Bad blocks"}


def _name(table: dict, value, default: str = "") -> str:
    if isinstance(value, str) and not value.isdigit():
        return value
    try:
        return table.get(int(value), default)
    except (TypeError, ValueError):
        return default


def _is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def parse_disks(raw: str) -> list[dict]:
    """PowerShell's JSON (one object or a list) -> Marquee drive dicts."""
    raw = (raw or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        log.debug("Could not read Get-PhysicalDisk output: %.200s", raw)
        return []
    disks, counters = (data.get("disks"), data.get("counters")) if isinstance(data, dict) else (data, [])
    disks = [disks] if isinstance(disks, dict) else disks if isinstance(disks, list) else []
    counters = [counters] if isinstance(counters, dict) else counters if isinstance(counters, list) else []
    by_id = {str(c.get("DeviceId")): c for c in counters if isinstance(c, dict)}
    drives = []
    for d in sorted((d for d in disks if isinstance(d, dict)), key=lambda d: _sort_key(d.get("DeviceId"))):
        try:
            size = int(d.get("Size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size <= 0:
            continue  # an empty card reader slot
        dev = str(d.get("DeviceId", "?"))
        bus = _name(_BUS, d.get("BusType"))
        media = _name(_MEDIA, d.get("MediaType"))
        rc = by_id.get(dev) or {}
        try:
            temp_c = float(rc["Temperature"]) if rc.get("Temperature") else None
        except (TypeError, ValueError):
            temp_c = None
        health = _name(_HEALTH, d.get("HealthStatus"), "Unknown")
        ops = d.get("OperationalStatus")
        ops = ops if isinstance(ops, list) else [ops] if ops is not None else []
        status = ", ".join(x for x in (_name(_OPSTATUS, o) for o in ops) if x)
        drives.append({
            "name": f"Disk {dev}",
            "model": str(d.get("FriendlyName") or "").strip() or f"Disk {dev}",
            "size": size,
            "size_h": human_bytes(size),
            "kind": "NVMe" if bus == "NVMe" else media if media in ("HDD", "SSD") else "",
            "bus": bus,
            "temp_c": temp_c,
            "health": health,
            "status": status,
            "wear": rc.get("Wear"),
            "arrays": [],
            "faulty": health == "Unhealthy",
        })
    return drives


def _sort_key(dev) -> tuple:
    s = str(dev)
    return (0, int(s), "") if s.isdigit() else (1, 0, s)


def read_drives_windows(timeout: float = 25.0) -> list[dict]:
    """Every physical disk Windows can see, or [] if PowerShell won't answer."""
    script = _PS_DISKS + (_PS_COUNTERS if _is_admin() else "") + _PS_END
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-Command", script],
            capture_output=True, text=True, timeout=timeout, creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Get-PhysicalDisk failed: %s", exc)
        return []
    return parse_disks(out.stdout)
