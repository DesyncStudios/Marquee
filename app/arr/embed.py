"""The Discord message for an ``arr_arrival`` webhook, laid out like Sonarr's and Radarr's own
Discord posts (1.0.4), no emoji:

| Part | What it shows |
|---|---|
| Colour bar | green, as Sonarr's and Radarr's posts |
| Author line | Marquee's icon and the kind: New series, New season, New episode(s), New movie |
| Title | the show or movie, linked (to Jellyfin when Marquee found it there, else its TVDB or TMDB page) |
| Description | one plain line: "Season 5 · 13 episodes", "S02E06–E08", "S29E05 · Title", "2016 · 1h 56m" |
| Links | The TVDB / Trakt / IMDB (shows), TMDB / Trakt / IMDB (movies), then Jellyfin when found |
| Thumbnail | the poster |
| Image | the wide fanart, when there is one |

No footer and no timestamp.
"""
from __future__ import annotations

import re

AUTHOR = {"series": "New series", "season": "New season", "episode": "New episode",
          "episodes": "New episodes", "movie": "New movie"}
COLOR = 0x2ECC71                                  # Sonarr's and Radarr's own green for these posts
_NUM = re.compile(r"^\d{1,10}$")
_IMDB = re.compile(r"^tt\d{5,12}$")


def _https(url) -> str:
    url = str(url or "")
    return url if url.startswith(("https://", "http://")) else ""


def links(ctx: dict) -> list[tuple[str, str]]:
    """``[(label, url)]`` from the provider ids (checked, so nothing odd lands in the markdown)."""
    ids = ctx.get("ids") or {}
    tvdb, tmdb, imdb = (str(ids.get(k) or "") for k in ("tvdb", "tmdb", "imdb"))
    tvdb, tmdb = (v if _NUM.match(v) else "" for v in (tvdb, tmdb))
    imdb = imdb if _IMDB.match(imdb) else ""
    out: list[tuple[str, str]] = []
    if ctx.get("source") == "radarr":
        if tmdb:
            out += [("TMDB", f"https://www.themoviedb.org/movie/{tmdb}"),
                    ("Trakt", f"https://trakt.tv/search/tmdb/{tmdb}?id_type=movie")]
        elif imdb:
            out.append(("Trakt", f"https://trakt.tv/search/imdb/{imdb}?id_type=movie"))
    else:
        if tvdb:
            out += [("The TVDB", f"https://www.thetvdb.com/?tab=series&id={tvdb}"),
                    ("Trakt", f"https://trakt.tv/search/tvdb/{tvdb}?id_type=show")]
        elif imdb:
            out.append(("Trakt", f"https://trakt.tv/search/imdb/{imdb}?id_type=show"))
    if imdb:
        out.append(("IMDB", f"https://www.imdb.com/title/{imdb}/"))
    link = _https(ctx.get("link"))
    if link:
        out.append((str(ctx.get("link_label") or "Jellyfin").removeprefix("Open in "), link))
    return out


def discord_body(ctx: dict) -> dict:
    kind = str(ctx.get("kind") or "episode")
    found = links(ctx)
    url = _https(ctx.get("link")) or (found[0][1] if found else "")
    from ..webhooks import AVATAR_URL

    embed: dict = {
        "author": {"name": AUTHOR.get(kind, "New on the server"), "icon_url": AVATAR_URL},
        "title": str(ctx.get("title") or "New on the server")[:256],
        "color": COLOR,
    }
    if url:
        embed["url"] = url
    line = str(ctx.get("line") or "").strip()
    if line:
        embed["description"] = line[:4000]
    if found:
        embed["fields"] = [{"name": "Links", "value": " / ".join(f"[{n}]({u})" for n, u in found)[:1024],
                            "inline": False}]
    if _https(ctx.get("poster")):
        embed["thumbnail"] = {"url": ctx["poster"]}
    if _https(ctx.get("fanart")):
        embed["image"] = {"url": ctx["fanart"]}
    return {"username": "Marquee", "avatar_url": AVATAR_URL, "embeds": [embed]}


SAMPLE = {"kind": "episode", "source": "sonarr", "tags": [], "title": "Test Show",
          "line": "S01E01 · Pilot", "overview": "A test post from Marquee: new arrivals look like this.",
          "poster": "", "fanart": "", "display_title": "Test Show", "item": "Test Show", "ids": {}}
