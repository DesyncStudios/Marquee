"""The Discord message for an ``arr_arrival`` webhook: the Mix look, no emoji.

| Post | Author line | Title | Description | Art |
|---|---|---|---|---|
| New series | New series | Face Off (2011) | "13 seasons · 160 episodes", then the overview | fanart, poster |
| New season | New season | Scrubs | "Season 2 · 10 episodes" | poster |
| New episode(s) | New episode(s) | South Park | "S29E05 · Title" and a short overview, or "S02E06–E08" and one line per title | none |
| New movie | New movie | Title (Year) | the overview | fanart, poster |
"""
from __future__ import annotations

from ..models import MIX_SIGNAL

AUTHOR = {"series": "New series", "season": "New season", "episode": "New episode",
          "episodes": "New episodes", "movie": "New movie"}
COLOR = int(MIX_SIGNAL.lstrip("#"), 16)


def discord_body(ctx: dict) -> dict:
    kind = str(ctx.get("kind") or "episode")
    desc = [str(ctx.get("line") or "")]
    if kind == "episodes":
        desc += [str(x) for x in ctx.get("lines") or []]
    if ctx.get("overview"):
        desc += ["", str(ctx["overview"])]
    link = str(ctx.get("link") or "")
    if link.startswith(("http://", "https://")):
        desc += ["", f"[{ctx.get('link_label') or 'Open in Jellyfin'}]({link})"]
    embed = {
        "author": {"name": AUTHOR.get(kind, "New on the server")},
        "title": str(ctx.get("title") or "New on the server")[:256],
        "description": "\n".join(d for i, d in enumerate(desc) if d or i)[:4000].strip(),
        "color": COLOR,
        "footer": {"text": "Marquee"},
        "timestamp": ctx.get("triggeredAt"),
    }
    if link.startswith(("http://", "https://")):
        embed["url"] = link
    if kind in ("series", "movie") and ctx.get("fanart"):
        embed["image"] = {"url": ctx["fanart"]}
    if kind in ("series", "season", "movie") and ctx.get("poster"):
        embed["thumbnail"] = {"url": ctx["poster"]}
    from ..webhooks import AVATAR_URL

    return {"username": "Marquee", "avatar_url": AVATAR_URL, "embeds": [embed]}


SAMPLE = {"kind": "episode", "source": "sonarr", "tags": [], "title": "Test Show",
          "line": "S01E01 · Pilot", "overview": "A test post from Marquee: new arrivals look like this.",
          "poster": "", "fanart": "", "display_title": "Test Show", "item": "Test Show"}
