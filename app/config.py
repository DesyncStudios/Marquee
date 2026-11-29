"""Static configuration loaded from environment variables.

Anything the user should be able to change at runtime lives in the DB
``settings`` row instead (see :mod:`app.models`). The values here are process
level: the bot token, where the SQLite file lives, the web port, and the
*seed* values used to populate the settings row on first boot.

The defaults suit where Marquee runs. In Docker (the image sets
``CONFIG_DIR=/config``) data lives in ``/config`` and the library volume is
``/media``. Anywhere else, such as the Windows desktop app or ``python -m
app.main`` on a PC, data goes in the user's app-data folder, the drives shown
are this machine's own, and the time zone is this machine's.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

try:  # optional: makes local `.env` dev nice, not required in Docker
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional
    pass


def _get(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _get_int(name: str, default: int) -> int:
    try:
        return int(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


def _split(value: str) -> list[str]:
    return [p.strip() for p in str(value or "").replace(";", ",").split(",") if p.strip()]


def in_docker() -> bool:
    return os.path.exists("/.dockerenv") or os.environ.get("container", "") == "docker"


def default_config_dir() -> str:
    """Where the database, backups and uploads go when CONFIG_DIR isn't set."""
    if in_docker():
        return "/config"
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "Marquee")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Marquee")
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "marquee")


MIN_DRIVE_BYTES = 4 * 1024 ** 3


def local_drives() -> list[str]:
    """This PC's fixed drives (C:, D: and so on, as roots) on Windows; ``/`` elsewhere."""
    if os.name != "nt":
        return ["/"]
    try:
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        drives = []
        for i in range(26):
            if mask & (1 << i):
                root = f"{chr(65 + i)}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) != 3:  # DRIVE_FIXED
                    continue
                total = ctypes.c_ulonglong(0)
                ctypes.windll.kernel32.GetDiskFreeSpaceExW(ctypes.c_wchar_p(root), None, ctypes.byref(total), None)
                if total.value >= MIN_DRIVE_BYTES:  # skip recovery and boot partitions
                    drives.append(root)
        return drives or ["C:\\"]
    except Exception:  # pragma: no cover - ctypes is always there on Windows
        return ["C:\\"]


def default_storage_paths() -> list[str]:
    return ["/media"] if in_docker() else local_drives()


def local_timezone() -> str:
    """This machine's time zone as an IANA name, or UTC when it can't be told."""
    try:
        from tzlocal import get_localzone_name

        name = get_localzone_name()
        if name:
            return name
    except Exception:
        pass
    try:  # Linux and macOS without tzlocal
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo" + os.sep in target:
            return target.split("zoneinfo" + os.sep, 1)[1]
    except OSError:
        pass
    return "UTC"


@dataclass(frozen=True)
class Config:
    discord_token: str
    guild_id: int | None
    config_dir: str
    web_host: str
    web_port: int
    tz: str
    log_level: str
    # Seed values -> written to the editable settings row only on first boot.
    seed_jellyfin_internal_url: str
    seed_jellyfin_public_url: str
    seed_jellyfin_api_key: str
    seed_storage_paths: list[str]
    seed_authorized_users: list[int]
    seed_default_interval: int

    @property
    def db_path(self) -> str:
        return os.path.join(self.config_dir, "marquee.db")


def load_config() -> Config:
    guild_raw = _get("GUILD_ID")
    guild_id = int(guild_raw) if guild_raw.isdigit() else None

    users: list[int] = []
    raw_users = _get("AUTHORIZED_USER_IDS") or _get("DISCORD_AUTHORIZED_USERS")
    for u in _split(raw_users):
        if u.isdigit():
            users.append(int(u))

    storage_paths = _split(_get("STORAGE_PATHS")) or default_storage_paths()

    return Config(
        discord_token=_get("DISCORD_TOKEN"),
        guild_id=guild_id,
        config_dir=_get("CONFIG_DIR") or default_config_dir(),
        web_host=_get("WEB_HOST", "0.0.0.0"),
        web_port=_get_int("WEB_PORT", 8099),
        tz=_get("TZ") or ("UTC" if in_docker() else local_timezone()),
        log_level=_get("LOG_LEVEL", "INFO").upper(),
        seed_jellyfin_internal_url=_get("JELLYFIN_INTERNAL_URL", "http://jellyfin:8096").rstrip("/"),
        seed_jellyfin_public_url=_get("JELLYFIN_PUBLIC_URL").rstrip("/"),
        seed_jellyfin_api_key=_get("JELLYFIN_API_KEY"),
        seed_storage_paths=storage_paths,
        seed_authorized_users=users,
        seed_default_interval=_get_int("DEFAULT_INTERVAL", 30),
    )
