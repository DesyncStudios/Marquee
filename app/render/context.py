"""Build the live render context from Jellyfin + disk stats.

The result is a plain nested dict consumed by the token engine and the embed
renderer. Its parts change at very different speeds, so they're cached in tiers:

* **sessions** — fetched on every build (free when the live websocket feed is
  connected; otherwise one ``/Sessions`` call), with per-item metadata from the
  client's item cache;
* **server info, item counts, library list** — refreshed every 10 minutes
  (20 s after a failure), instead of 4 + N calls on every panel refresh;
* **storage** — via the guarded :func:`storage_snapshot` (30 s cache, timeout).

All the network parts run concurrently. The whole context is also cached for a
few seconds so panels refreshing in the same burst share one build.
"""
from __future__ import annotations

import asyncio
import time as _time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from ..jellyfin.client import JellyfinError
from ..jellyfin.mappers import map_counts, map_session
from ..stats.storage import storage_snapshot

if TYPE_CHECKING:
    from ..state import AppState

_CACHE_TTL = 4.0          # whole-context reuse window (scheduler ticks every 5 s)
_SLOW_TTL = 600.0         # server info / counts / libraries when they loaded fine
_SLOW_RETRY = 20.0        # …and how soon to retry them after a failure
_LIB_ICON = {"movies": "🎞️", "tvshows": "📺", "music": "🎵", "musicvideos": "🎬",
             "homevideos": "📼", "books": "📚", "boxsets": "🗂️", "mixed": "📁"}
_LIB_UNIT = {"movies": "movies", "tvshows": "shows", "music": "albums", "musicvideos": "videos",
             "homevideos": "videos", "books": "books", "boxsets": "sets", "mixed": "items"}


async def _sessions(jf) -> tuple[list[dict], bool, str | None]:
    """(mapped sessions, authed, error). /Sessions needs auth, so its success is
    the authoritative "is the API key working" signal for the pill and status."""
    try:
        raws = await jf.get_sessions()
    except JellyfinError as exc:
        return [], False, str(exc)

    async def enrich(raw: dict) -> dict | None:
        npi = raw.get("NowPlayingItem")
        if npi and npi.get("Id"):
            need_detail = "ProviderIds" not in npi or (
                "BackdropImageTags" not in npi and "ParentBackdropImageTags" not in npi)
            is_episode = npi.get("Type") == "Episode" and npi.get("SeriesId")
            detail, series = await asyncio.gather(
                jf.get_item(npi["Id"], raw.get("UserId")) if need_detail else _none(),
                jf.get_item(npi["SeriesId"], raw.get("UserId")) if is_episode else _none(),
            )
            # Enrich the lean session item with metadata for links + backdrop.
            if detail:
                for key in ("ProviderIds", "BackdropImageTags", "ParentBackdropImageTags",
                            "ParentBackdropItemId", "RemoteTrailers"):
                    if key not in npi and key in detail:
                        npi[key] = detail[key]
            # For episodes, links + trailer should point at the SHOW, not the episode.
            if series:
                if series.get("ProviderIds"):
                    npi["ProviderIds"] = series["ProviderIds"]
                if series.get("RemoteTrailers"):
                    npi["RemoteTrailers"] = series["RemoteTrailers"]
        return map_session(raw, jf)

    mapped = await asyncio.gather(*(enrich(r) for r in raws if r.get("NowPlayingItem")))
    return [m for m in mapped if m is not None], True, None


async def _none():
    return None


async def _slow_tier(app: "AppState", force: bool) -> dict:
    """Server info, counts and libraries — cached for minutes, not seconds."""
    jf = app.jellyfin
    cached = getattr(app, "_ctx_slow", None)
    if cached and not force and _time.monotonic() < cached["expires"]:
        return cached

    async def info():
        try:
            return await jf.get_system_info(), True
        except JellyfinError:
            return {}, False

    async def counts():
        try:
            return await jf.get_counts(), True
        except JellyfinError:
            return {}, False

    async def libraries():
        folders = await jf.get_libraries()  # already swallows errors → []
        return folders, bool(folders)

    (info_v, info_ok), (counts_v, counts_ok), (libs_v, libs_ok) = await asyncio.gather(info(), counts(), libraries())
    library_list = []
    for f in libs_v:
        t = f.get("type") or "mixed"
        library_list.append({
            "name": f.get("name") or "", "type": t, "count": f.get("count", 0),
            "icon": _LIB_ICON.get(t, "📁"), "unit": _LIB_UNIT.get(t, "items"),
        })
    ok = info_ok and counts_ok
    # Keep the last good values through a blip rather than showing zeros.
    if cached and not ok:
        info_v = info_v or cached["info"]
        counts_v = counts_v or cached["counts"]
        library_list = library_list or cached["library_list"]
    slow = {
        "info": info_v, "info_ok": info_ok, "counts": counts_v, "library_list": library_list,
        "expires": _time.monotonic() + (_SLOW_TTL if ok else _SLOW_RETRY),
    }
    app._ctx_slow = slow  # type: ignore[attr-defined]
    return slow


def _when(iso: str, settings) -> str:
    """"at 22:41" today, else "on Nov 26 at 22:41", in the server's timezone.

    A clock time rather than "22 minutes ago", so the idle card's text (and its
    hash) stays the same until the next play instead of changing every minute."""
    from zoneinfo import ZoneInfo

    try:
        then = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    try:
        tz = ZoneInfo((getattr(settings, "tz", "") or "UTC").strip())
    except Exception:  # noqa: BLE001
        tz = timezone.utc
    then = (then if then.tzinfo else then.replace(tzinfo=timezone.utc)).astimezone(tz)
    h12 = str(getattr(settings, "hour_format", "24")) == "12"
    clock = then.strftime("%I:%M %p").lstrip("0").lower() if h12 else then.strftime("%H:%M")
    if then.date() == datetime.now(tz).date():
        return f"at {clock}"
    return f"on {then.strftime('%b')} {then.day} at {clock}"


async def _history(app: "AppState") -> dict:
    """Plays in the last 30 days and the last thing watched; cached for a minute."""
    cached = getattr(app, "_ctx_hist", None)
    if cached and _time.monotonic() < cached["expires"]:
        return cached["data"]
    data = {"plays_30d": "0", "last_sentence": ""}
    db = getattr(app, "db", None)
    if db is not None:
        try:
            since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
            totals = await db.window_totals(since)
            data["plays_30d"] = f"{int(totals.get('plays', 0) or 0):,}"
            rows = await db.activity_page(1, 0, "", "")
            if rows:
                r = rows[0]
                who, what = r.get("user_name") or "Someone", r.get("display_title") or "something"
                where = f" on {r['client']}" if r.get("client") else ""
                when = _when(r.get("started_at"), getattr(app, "settings", None))
                data["last_sentence"] = f"Last up: {who} watched {what}{where}" + (f" {when}." if when else ".")
        except Exception:  # noqa: BLE001 - tokens must never break a render
            pass
    app._ctx_hist = {"data": data, "expires": _time.monotonic() + 60}  # type: ignore[attr-defined]
    return data


def _with_readable(counts: dict) -> dict:
    """Add ``*_h`` copies of the counts with thousands separators (4,310) for text."""
    out = dict(counts)
    for k, v in counts.items():
        if isinstance(v, int):
            out[f"{k}_h"] = f"{v:,}"
    return out


def _people(n: int) -> str:
    return "Nobody is watching" if n == 0 else "1 person is watching" if n == 1 else f"{n} people are watching"


def verdict(name: str, online: bool, sessions: list, snap: dict | None) -> dict:
    """Home's status sentence for Discord: ``state`` (ok|warn|crit), a ``verdict``
    that ends in a full stop, and the ``sentence`` that follows it."""
    watching = _people(len({s.get("user") for s in sessions}))
    if not online:
        return {"state": "crit", "verdict": f"{name} isn't answering.",
                "sentence": "Marquee keeps retrying and updates this the moment it's back."}
    arrays = (snap or {}).get("arrays") or []
    severity = (snap or {}).get("severity") or "ok"
    worst = next((a for a in arrays if a.get("severity") == severity), None)
    if worst is not None and severity in ("warn", "crit"):
        failed = [m.get("device") for m in worst.get("members") or [] if m.get("faulty")]
        if worst.get("status") == "degraded":
            lead = (f"{', '.join(failed)} failed. " if failed else "")
            detail = lead + "Your files are readable, but replace the drive soon."
        elif worst.get("status") == "rebuilding" and worst.get("sync_percent") is not None:
            detail = f"Rebuilding, {worst['sync_percent']:.0f}% done" + (f", about {worst['eta_h']} to go." if worst.get("eta_h") else ".")
        else:
            detail = (snap or {}).get("summary") or ""
        return {"state": severity, "verdict": f"Array {worst['name']} is {worst.get('status', 'not healthy')}.",
                "sentence": f"{detail} {watching}.".strip()}
    rated = [d for d in (snap or {}).get("drives") or [] if "health" in d]  # Windows rates each drive
    sick = [d for d in rated if str(d.get("health")).lower() in ("warning", "unhealthy")]
    if sick:
        d = sick[0]
        state = "crit" if any(str(x.get("health")).lower() == "unhealthy" for x in sick) else "warn"
        return {"state": state, "verdict": f"{d['name']} reports a problem.",
                "sentence": f"Windows rates {d.get('model') or d['name']} as {d['health']}; copy anything important off it. {watching}."}
    drives = ", the drives are fine" if arrays or rated else ""
    return {"state": "ok", "verdict": f"{name} is healthy.", "sentence": f"{watching}{drives}, and nothing needs you."}


async def _fetch(app: "AppState", force: bool = False) -> dict:
    jf = app.jellyfin
    assert jf is not None

    (sessions, authed, jf_error), slow, storage, history = await asyncio.gather(
        _sessions(jf), _slow_tier(app, force), storage_snapshot(app.settings.storage_paths), _history(app),
    )
    info = slow["info"]
    # Online if anything answered just now. A cached system-info success alone
    # doesn't count once the client has seen Jellyfin go away.
    online = authed or (slow["info_ok"] and not jf.offline)

    now = datetime.now()
    monitor = getattr(app, "health", None)
    health = health_tokens(monitor)
    playing = [s for s in sessions if not s.get("is_paused")]
    mbps = sum(float(s.get("bitrate_mbps") or 0) for s in playing)
    say = verdict(info.get("ServerName", "Jellyfin"), online, sessions, getattr(monitor, "snapshot", None))
    server = {
        "name": info.get("ServerName", "Jellyfin"),
        "version": info.get("Version", "?"),
        "id": info.get("Id", ""),
        "stream_count": len(sessions),
        "active_users": len({s["user"] for s in sessions}),
        "public_url": jf.link_base,
        "online": online,
        "authed": authed,
        "status": "Online" if online else "Offline",
        "status_icon": "🟢" if online else "🔴",
        "direct_count": sum(1 for s in sessions if not s.get("is_transcode")),
        "transcode_count": sum(1 for s in sessions if s.get("is_transcode")),
        "bandwidth": f"{mbps:.1f} Mb/s",
        "watching": _people(len({s["user"] for s in sessions})),
        "state": say["state"],
        "verdict": say["verdict"],
        "sentence": say["sentence"],
    }
    return {
        "server": server,
        "library": _with_readable(map_counts(slow["counts"])),
        "library_list": slow["library_list"],
        "storage": storage,
        "health": health,
        "stats": {"plays_30d": history["plays_30d"]},
        "last": {"sentence": history["last_sentence"]},
        "sessions": sessions,
        "diagnostics": {
            "online": online,
            "authed": authed,
            "jellyfin_error": jf_error,
            "has_public_url": bool(jf.public_url),
        },
        "time": {
            "now": now.strftime("%Y-%m-%d %H:%M"),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M"),
        },
    }


_STATUS_ICON = {"ok": "🟢", "info": "🔵", "warn": "🟠", "crit": "🔴"}


def health_tokens(monitor) -> dict:
    """``{{health.*}}`` values from the monitor's last sample (no disk reads here)."""
    snap = getattr(monitor, "snapshot", None) if monitor is not None else None
    if not snap:
        return {"status": "", "summary": "", "arrays": "", "temps": "", "max_temp": "", "short": "not set up"}
    arrays = snap.get("arrays") or []
    lines = []
    for a in arrays:
        bits = [f"**{a['name']}** {a['level'].upper()} · {a['size_h']}", a["status"]]
        if a["status"] in ("degraded", "rebuilding"):
            bits.append(f"{a['active_disks']}/{a['raid_disks']} drives")
        if a.get("sync_percent") is not None:
            bits.append(f"{a['sync_percent']:.0f}%" + (f" · ETA {a['eta_h']}" if a.get("eta_h") else ""))
        lines.append(f"{_STATUS_ICON.get(a['severity'], '⚪')} " + " · ".join(bits))
    worst = next((a for a in arrays if a["severity"] == snap.get("severity")), None)
    if not arrays:
        status = ""
    elif worst is None or snap.get("severity") == "ok":
        status = "🟢 Healthy"
    else:
        label = worst["status"].capitalize()
        if worst.get("sync_percent") is not None:
            label += f" {worst['sync_percent']:.0f}%"
        status = f"{_STATUS_ICON.get(worst['severity'], '⚪')} {label}"
    temps = [f"{d['name']} {d['temp_c']:.0f}°C" for d in snap.get("drives") or [] if d.get("temp_c") is not None]
    first = arrays[0] if arrays else None
    if first is not None:
        short = f"{first['name']} · {first['active_disks']} of {first['raid_disks']}"
        if snap.get("max_temp_c") is not None:
            short += f" · {snap['max_temp_c']:.0f}°C"
    elif any("health" in d for d in snap.get("drives") or []):  # no RAID; the system rates each drive
        ds = snap["drives"]
        bad = [d for d in ds if str(d.get("health")).lower() in ("warning", "unhealthy")]
        short = f"{len(ds)} drive{'s' if len(ds) != 1 else ''} · " + (f"{len(bad)} need a look" if bad else "healthy")
        if snap.get("max_temp_c") is not None:
            short += f" · {snap['max_temp_c']:.0f}°C"
    else:
        short = "not set up"
    return {
        "short": short,
        "status": status,
        "summary": snap.get("summary") or "",
        "arrays": "\n".join(lines),
        "temps": " · ".join(temps),
        "max_temp": f"{snap['max_temp_c']:.0f}" if snap.get("max_temp_c") is not None else "",
    }


def invalidate(app: "AppState") -> None:
    """Drop cached context (e.g. after settings change or a library sync)."""
    app._ctx_cache = None  # type: ignore[attr-defined]
    app._ctx_slow = None  # type: ignore[attr-defined]


async def build_context(app: "AppState", *, force: bool = False) -> dict:
    cache = getattr(app, "_ctx_cache", None)
    cached_at = getattr(app, "_ctx_cache_at", 0.0)
    if not force and cache is not None and (_time.monotonic() - cached_at) < _CACHE_TTL:
        return cache

    # Prevent a burst of simultaneously-expiring panel renders from all
    # rebuilding the context at once.
    lock = getattr(app, "_ctx_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app._ctx_lock = lock  # type: ignore[attr-defined]
    async with lock:
        cache = getattr(app, "_ctx_cache", None)
        cached_at = getattr(app, "_ctx_cache_at", 0.0)
        if not force and cache is not None and (_time.monotonic() - cached_at) < _CACHE_TTL:
            return cache
        data = await _fetch(app, force=force)
        app._ctx_cache = data  # type: ignore[attr-defined]
        app._ctx_cache_at = _time.monotonic()  # type: ignore[attr-defined]
        return data
