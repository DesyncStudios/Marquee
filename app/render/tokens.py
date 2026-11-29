"""``{{token}}`` resolution against a nested context dict.

Tokens are dotted paths, e.g. ``{{server.name}}`` or ``{{np.display_title}}``.
Unknown tokens resolve to an empty string (never raise), so a template can
reference data that isn't present without breaking the whole embed.
"""
from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


def resolve(template: str | None, context: dict) -> str:
    if not template:
        return template or ""

    def _repl(match: re.Match) -> str:
        parts = match.group(1).split(".")
        value = context
        for key in parts:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return ""
        if isinstance(value, bool):
            return "Yes" if value else "No"
        return str(value)

    return _TOKEN_RE.sub(_repl, template)


# Catalog used to build the click-to-insert token palette in the web UI.
# Grouped by scope; ``np`` tokens only apply inside a now_playing session line,
# ``path`` tokens inside a storage per-volume line.
TOKEN_CATALOG: dict[str, dict] = {
    "server": {
        "label": "Server",
        "scope": "global",
        "tokens": {
            "server.name": "Server name",
            "server.version": "Jellyfin version",
            "server.status": "Online / Offline",
            "server.stream_count": "Active streams",
            "server.active_users": "Distinct viewers now",
            "server.public_url": "Public base URL",
            "server.verdict": "The verdict, e.g. Home Media is healthy. / Array md2 is degraded.",
            "server.sentence": "What follows the verdict, e.g. 3 people are watching, the drives are fine, and nothing needs you.",
            "server.state": "ok / warn / crit",
            "server.watching": "Nobody is watching / 3 people are watching",
            "server.direct_count": "Streams playing directly",
            "server.transcode_count": "Streams being transcoded",
            "server.bandwidth": "Bitrate of the playing streams, e.g. 46.0 Mb/s",
        },
    },
    "library": {
        "label": "Library",
        "scope": "global",
        "tokens": {
            "library.movies": "Movie count",
            "library.series": "Series count",
            "library.episodes": "Episode count",
            "library.songs": "Song count",
            "library.total": "Movies + episodes + songs",
            "library.episodes_h": "Episode count with separators (4,310); every count has an _h form",
        },
    },
    "storage": {
        "label": "Storage (total)",
        "scope": "global",
        "tokens": {
            "storage.total_h": "Total size",
            "storage.used_h": "Used",
            "storage.free_h": "Free",
            "storage.percent": "Percent used",
            "storage.count": "Number of volumes",
            "storage.bar": "Progress bar (all volumes)",
        },
    },
    "health": {
        "label": "Drive health",
        "scope": "global",
        "tokens": {
            "health.status": "🟢 Healthy / 🟠 Rebuilding 42% / 🔴 Degraded",
            "health.summary": "One-line summary of arrays, heat and space",
            "health.arrays": "One line per RAID array (level, state, drives, progress)",
            "health.temps": "Drive temperatures, e.g. sda 38°C · sdb 39°C",
            "health.max_temp": "Hottest drive (°C)",
            "health.short": "One line for a field, e.g. md2 · 4 of 4 · 41°C (or: not set up)",
        },
    },
    "path": {
        "label": "Storage (per volume)",
        "scope": "server_status",
        "tokens": {
            "path.label": "Volume label",
            "path.total_h": "Volume total",
            "path.used_h": "Volume used",
            "path.free_h": "Volume free",
            "path.percent": "Volume percent used",
            "path.bar": "Volume progress bar",
        },
    },
    "lib": {
        "label": "Per library",
        "scope": "server_status",
        "tokens": {
            "lib.name": "Library name",
            "lib.type": "Library type",
            "lib.count": "Item count",
            "lib.unit": "Item unit (movies/shows/…)",
            "lib.icon": "Type emoji",
        },
    },
    "np": {
        "label": "Now playing (per stream)",
        "scope": "now_playing",
        "tokens": {
            "np.display_title": "Full title (series · SxxExx · name)",
            "np.headline": "Who and what, e.g. Henke is watching Supernatural / Alan paused Scrubs",
            "np.show": "The show (episodes) or the title",
            "np.subtitle": "Season 3 · Episode 4 · Hook Man, or the year",
            "np.playback_line": "App · quality · Direct play / Transcoding to 4 Mb/s",
            "np.state_word": "Now playing / Paused",
            "np.card_footer": "Home Media · ends 21:26",
            "np.link_label": "The name of the server link, e.g. Home Media",
            "np.links_short": "Links row: Home Media · Trailer · IMDb",
            "np.title": "Item name",
            "np.series": "Series name",
            "np.se": "Season/episode (S01E02)",
            "np.year": "Production year",
            "np.user": "Who is watching",
            "np.player": "Device / client",
            "np.device": "Device name",
            "np.client": "Client app",
            "np.device_ip": "Client IP address",
            "np.state_icon": "▶️ / ⏸️",
            "np.state": "Playing / Paused",
            "np.quality": "⚡ Direct Play / 🔁 Transcode",
            "np.play_method": "Direct Play / Transcode",
            "np.video": "Video codec + resolution",
            "np.audio": "Audio codec + channels",
            "np.container": "Container (MKV)",
            "np.bitrate": "Stream bitrate (Mbps)",
            "np.percent": "Playback percent",
            "np.position_h": "Current position",
            "np.runtime_h": "Total runtime",
            "np.remaining_h": "Time remaining",
            "np.ends_at": "Finishes at (clock)",
            "np.ends_in": "Finishes in (Discord keeps it current: in 42 minutes)",
            "np.bar": "Playback progress bar",
            "np.link": "Jellyfin deep link URL",
            "np.links": "Links row: Jellyfin / TMDb / IMDb / Trakt / YouTube",
            "np.jellyfin_link": "Clickable [Jellyfin] link",
            "np.tmdb_link": "Clickable [TMDb] link",
            "np.imdb_link": "Clickable [IMDb] link",
            "np.trakt_link": "Clickable [Trakt] link",
            "np.youtube_link": "Clickable [YouTube] link",
            "np.trailer_link": "Clickable [Trailer] link",
            "np.poster": "Poster image URL",
            "np.backdrop": "Backdrop/fanart image URL",
            "np.tmdb": "TMDb URL (bare)",
            "np.imdb": "IMDb URL (bare)",
            "np.trakt": "Trakt URL (bare)",
            "np.youtube": "YouTube URL (bare)",
            "np.trailer": "Trailer URL (bare)",
        },
    },
    "stats": {
        "label": "History",
        "scope": "global",
        "tokens": {
            "stats.plays_30d": "Plays in the last 30 days",
            "last.sentence": "Last up: Henke watched Supernatural on Moonfin for Android at 22:41.",
        },
    },
    "time": {
        "label": "Time",
        "scope": "global",
        "tokens": {
            "time.now": "Date & time",
            "time.date": "Date",
            "time.time": "Time",
        },
    },
}
