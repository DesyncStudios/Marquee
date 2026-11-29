"""Normalise raw Jellyfin JSON into safe, flat dicts for the token engine.

Everything here is defensive: Jellyfin omits fields for idle sessions, music,
live TV, etc., so every lookup has a sensible default and nothing raises on a
missing key. This is a big part of why the live status stays reliable.
"""
from __future__ import annotations

import time as _time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote_plus

if TYPE_CHECKING:
    from .client import JellyfinClient

TICKS_PER_SECOND = 10_000_000


def _external_links(item: dict, deep_link: str, name: str, is_movie: bool, label: str = "Jellyfin") -> tuple[str, dict]:
    """Build a ' / '-joined markdown Links row from the item's ProviderIds.

    Returns (links_row, individual_urls). Always leads with the media-server link,
    whose label is configurable (e.g. "Home Media").
    """
    provider = {k.lower(): v for k, v in (item.get("ProviderIds") or {}).items()}
    imdb = provider.get("imdb")
    tmdb = provider.get("tmdb")
    urls: dict[str, str] = {}

    parts = [f"[{label}]({deep_link})"] if deep_link else []
    if tmdb:
        urls["tmdb"] = f"https://www.themoviedb.org/{'movie' if is_movie else 'tv'}/{tmdb}"
        parts.append(f"[TMDb]({urls['tmdb']})")
    if imdb:
        urls["imdb"] = f"https://www.imdb.com/title/{imdb}/"
        parts.append(f"[IMDb]({urls['imdb']})")
        urls["trakt"] = f"https://trakt.tv/search/imdb/{imdb}"
        parts.append(f"[Trakt]({urls['trakt']})")
    elif tmdb:
        urls["trakt"] = f"https://trakt.tv/search/tmdb/{tmdb}"
        parts.append(f"[Trakt]({urls['trakt']})")

    trailers = item.get("RemoteTrailers") or []
    real_trailer = trailers[0].get("Url") if trailers and isinstance(trailers[0], dict) else None
    yt = real_trailer or f"https://www.youtube.com/results?search_query={quote_plus((name or '') + ' trailer')}"
    urls["youtube"] = yt
    urls["trailer"] = yt  # a real trailer when available, else a YouTube trailer search
    # Always label it "Trailer" in the row (it's a trailer link/search either way).
    parts.append(f"[Trailer]({yt})")

    return " · ".join(parts), urls


def _backdrop(item: dict, client: "JellyfinClient"):
    """Return (public_url, backdrop_item_id, tag) — id/tag let the bot fetch bytes."""
    tags = item.get("BackdropImageTags") or []
    backdrop_id = item.get("Id")
    tag = tags[0] if tags else None
    if not tag:
        parent_tags = item.get("ParentBackdropImageTags") or []
        if parent_tags and item.get("ParentBackdropItemId"):
            backdrop_id = item.get("ParentBackdropItemId")
            tag = parent_tags[0]
    if not tag or not backdrop_id:
        return "", "", ""
    url = client.image_url(backdrop_id, tag=tag, kind="Backdrop", index=0, max_height=None, max_width=1280)
    return url, backdrop_id, tag


def format_duration(ticks: int | None) -> str:
    """Jellyfin ticks (100ns units) -> ``H:MM:SS`` / ``M:SS``."""
    seconds = int((ticks or 0) // TICKS_PER_SECOND)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def human_bytes(num: float | None) -> str:
    value = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(value) < 1024.0 or unit == "PB":
            if unit in ("B", "KB"):
                return f"{value:.0f} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} PB"


def _percent(position: int | None, runtime: int | None) -> int:
    if not runtime:
        return 0
    pct = int(round((position or 0) / runtime * 100))
    return max(0, min(100, pct))


def _res_label(video: dict | None) -> str:
    if not video:
        return ""
    height = video.get("Height") or 0
    if height >= 2160:
        return "4K"
    if height >= 1080:
        return "1080p"
    if height >= 720:
        return "720p"
    if height >= 480:
        return "480p"
    return f"{height}p" if height else ""


def _mbps(bits: int | None) -> str:
    if not bits:
        return ""
    return f"{bits / 1_000_000:.1f} Mbps"


def _pick_streams(item: dict, play: dict):
    streams = item.get("MediaStreams") or []
    video = next((s for s in streams if s.get("Type") == "Video"), None)
    audio = None
    idx = play.get("AudioStreamIndex")
    if idx is not None:
        audio = next((s for s in streams if s.get("Index") == idx and s.get("Type") == "Audio"), None)
    if audio is None:
        audio = next((s for s in streams if s.get("Type") == "Audio"), None)
    return video, audio


def _clean_ip(endpoint: str | None) -> str:
    ip = (endpoint or "").strip()
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    return ip


def map_session(session: dict, client: "JellyfinClient") -> dict | None:
    """Turn one ``/Sessions`` entry into a ``np.*`` context dict, or ``None``.

    Returns ``None`` for sessions that are not currently playing anything.
    """
    item = session.get("NowPlayingItem")
    if not item:
        return None

    play = session.get("PlayState") or {}
    ti = session.get("TranscodingInfo") or {}
    item_type = item.get("Type") or "Video"
    name = item.get("Name") or "Unknown"
    series = item.get("SeriesName") or ""
    season = item.get("ParentIndexNumber")
    episode = item.get("IndexNumber")
    year = item.get("ProductionYear")

    se = ""
    if season is not None and episode is not None:
        se = f"S{int(season):02d}E{int(episode):02d}"

    if item_type == "Episode" and series:
        display_title = f"{series} · {se} · {name}".strip(" ·") if se else f"{series} · {name}"
    elif item_type == "Audio":
        artists = item.get("Artists") or []
        display_title = f"{', '.join(artists)} — {name}" if artists else name
    else:
        display_title = f"{name} ({year})" if year else name

    # Poster: for episodes use the season's cover art (fall back to the series)
    # so it isn't an episode screenshot.
    image_tags = item.get("ImageTags") or {}
    poster_id = item.get("Id") or ""
    poster_tag = image_tags.get("Primary")
    if item_type == "Episode":
        if item.get("SeasonId"):
            poster_id = item.get("SeasonId")
            poster_tag = None  # let Jellyfin serve the season's current primary image
        elif item.get("SeriesId"):
            poster_id = item.get("SeriesId")
            poster_tag = item.get("SeriesPrimaryImageTag") or poster_tag

    server_id = item.get("ServerId") or session.get("ServerId")
    position_ticks = play.get("PositionTicks") or 0
    runtime_ticks = item.get("RunTimeTicks") or 0
    is_paused = bool(play.get("IsPaused"))

    # --- stream / transcode details ---
    video, audio = _pick_streams(item, play)
    play_method = play.get("PlayMethod") or ("Transcode" if ti else "DirectPlay")
    pretty_method = {
        "DirectPlay": "Direct Play",
        "DirectStream": "Direct Stream",
        "Transcode": "Transcode",
    }.get(play_method, play_method or "Direct Play")
    is_transcode = play_method == "Transcode" or bool(ti)

    vcodec = (video.get("Codec") if video else "") or ""
    res = _res_label(video)
    if ti and ti.get("IsVideoDirect") is False and ti.get("VideoCodec"):
        video_str = f"{vcodec.upper()}→{ti['VideoCodec'].upper()} {res}".strip()
    else:
        video_str = f"{vcodec.upper()} {res}".strip()

    acodec = (audio.get("Codec") if audio else "") or ""
    channels = audio.get("Channels") if audio else None
    ch = f"{channels}ch" if channels else ""
    if ti and ti.get("IsAudioDirect") is False and ti.get("AudioCodec"):
        audio_str = f"{acodec.upper()}→{ti['AudioCodec'].upper()} {ch}".strip()
    else:
        audio_str = f"{acodec.upper()} {ch}".strip()

    bitrate = (video.get("BitRate") if video else None) or item.get("Bitrate")
    container = (item.get("Container") or "").split(",")[0].upper()

    remaining_ticks = max(0, runtime_ticks - position_ticks)
    ends_at = ""
    ends_unix = 0   # for Discord's own "ends in ..." (<t:unix:R>), which keeps itself current
    if remaining_ticks:
        ends_at = (datetime.now() + timedelta(seconds=remaining_ticks / TICKS_PER_SECOND)).strftime("%H:%M")
        ends_unix = int(_time.time() + remaining_ticks / TICKS_PER_SECOND)

    device = session.get("DeviceName") or ""
    client_name = session.get("Client") or ""

    deep_link = client.deep_link(item.get("Id") or "", server_id)
    link_label = getattr(client, "link_label", "") or "Jellyfin"
    # For episodes, search/label the trailer by the show name, not the episode.
    trailer_name = series or name
    links_row, link_urls = _external_links(item, deep_link, trailer_name, item_type == "Movie", label=link_label)
    backdrop_url, backdrop_id, backdrop_tag = _backdrop(item, client)

    # Plain-language lines for the Discord card (the Mix voice: no emoji, who and what first).
    user = session.get("UserName") or "Someone"
    if item_type == "Episode" and season is not None and episode is not None:
        subtitle = f"Season {int(season)} · Episode {int(episode)} · {name}"
    elif item_type == "Episode":
        subtitle = name
    elif item_type == "Audio":
        subtitle = ", ".join(item.get("Artists") or []) or (item.get("Album") or "")
    else:
        subtitle = str(year) if year else ""
    show = series if (item_type == "Episode" and series) else name
    quality = " ".join(x for x in (res, vcodec.upper()) if x)
    if is_transcode:
        tc_bits = ti.get("Bitrate")
        method_text = "Transcoding" + (f" to {tc_bits / 1_000_000:.0f} Mb/s" if tc_bits else "")
    else:
        method_text = "Direct stream" if play_method == "DirectStream" else "Direct play"
    playback_line = " · ".join(x for x in (client_name or device, quality, method_text) if x)
    verb = "paused" if is_paused else ("is listening to" if item_type == "Audio" else "is watching")
    card_footer = f"{link_label} · ends {ends_at}" if (ends_at and not is_paused) else link_label

    return {
        "id": item.get("Id") or "",
        "session_id": session.get("Id") or f"{session.get('UserId', '')}:{item.get('Id', '')}",
        "type": item_type,
        "title": name,
        "series": series,
        "season": season if season is not None else "",
        "episode": episode if episode is not None else "",
        "se": se,
        "year": year if year is not None else "",
        "display_title": display_title,
        "user": user,
        "show": show,
        "subtitle": subtitle,
        "playback_line": playback_line,
        "headline": f"{user} {verb} {show}",
        "state_word": "Paused" if is_paused else "Now playing",
        "card_footer": card_footer,
        "link_label": link_label,
        "client": client_name,
        "device": device,
        "player": device or client_name or "a device",
        "device_ip": _clean_ip(session.get("RemoteEndPoint")),
        "is_paused": is_paused,
        "state": "Paused" if is_paused else "Playing",
        "state_icon": "⏸️" if is_paused else "▶️",
        "percent": _percent(position_ticks, runtime_ticks),
        "position_h": format_duration(position_ticks),
        "runtime_h": format_duration(runtime_ticks),
        "remaining_h": format_duration(remaining_ticks),
        "ends_at": ends_at,
        "ends_unix": ends_unix,
        # Discord draws this itself ("in 42 minutes") and keeps it current, in any message.
        "ends_in": f"<t:{ends_unix}:R>" if (ends_unix and not is_paused) else "",
        # playback / quality
        "play_method": pretty_method,
        "quality": ("🔁 Transcode" if is_transcode else "⚡ Direct Play"),
        "is_transcode": is_transcode,
        "video": video_str,
        "audio": audio_str,
        "container": container,
        "bitrate": _mbps(bitrate),
        "bitrate_mbps": round(bitrate / 1_000_000, 1) if bitrate else 0,
        "link": deep_link,
        "poster": client.image_url(poster_id, tag=poster_tag),
        "backdrop": backdrop_url,
        "_bd_id": backdrop_id,
        "_bd_tag": backdrop_tag,
        "links": links_row,
        # The agreed short row: the server, the trailer, IMDb (only the ones that exist).
        "links_short": " · ".join(f"[{lbl}]({url})" for lbl, url in (
            (link_label, deep_link),
            ("Trailer", link_urls.get("trailer") or link_urls.get("youtube", "")),
            ("IMDb", link_urls.get("imdb", "")),
        ) if url),
        "jellyfin": deep_link,
        "imdb": link_urls.get("imdb", ""),
        "tmdb": link_urls.get("tmdb", ""),
        "trakt": link_urls.get("trakt", ""),
        "youtube": link_urls.get("youtube", ""),
        "trailer": link_urls.get("trailer") or link_urls.get("youtube", ""),
        # Ready-made clickable markdown links (so a token doesn't paste a bare URL).
        "jellyfin_link": f"[{link_label}]({deep_link})" if deep_link else "",
        "imdb_link": f"[IMDb]({link_urls['imdb']})" if link_urls.get("imdb") else "",
        "tmdb_link": f"[TMDb]({link_urls['tmdb']})" if link_urls.get("tmdb") else "",
        "trakt_link": f"[Trakt]({link_urls['trakt']})" if link_urls.get("trakt") else "",
        "youtube_link": f"[YouTube]({link_urls['youtube']})" if link_urls.get("youtube") else "",
        "trailer_link": (f"[Trailer]({link_urls.get('trailer') or link_urls.get('youtube', '')})"
                         if (link_urls.get("trailer") or link_urls.get("youtube")) else ""),
    }


def map_counts(counts: dict) -> dict:
    counts = counts or {}
    movies = int(counts.get("MovieCount", 0) or 0)
    episodes = int(counts.get("EpisodeCount", 0) or 0)
    series = int(counts.get("SeriesCount", 0) or 0)
    songs = int(counts.get("SongCount", 0) or 0)
    return {
        "movies": movies,
        "series": series,
        "episodes": episodes,
        "songs": songs,
        "albums": int(counts.get("AlbumCount", 0) or 0),
        "artists": int(counts.get("ArtistCount", 0) or 0),
        "boxsets": int(counts.get("BoxSetCount", 0) or 0),
        "musicvideos": int(counts.get("MusicVideoCount", 0) or 0),
        "trailers": int(counts.get("TrailerCount", 0) or 0),
        "total": movies + episodes + songs,
    }
