"""One click: Marquee posts to Sonarr's and Radarr's Discord channels, and theirs go quiet.

``preview`` reads their Discord connections (``implementation == "Discord"``) and says, for each,
what the click would do. ``run`` does it, only when the person clicks:

1. a Marquee webhook per connection: the same Discord address, event ``arr_arrival``, and a filter
   for that app and the connection's tags (so each channel gets what it got before). A connection
   whose address Marquee already posts to is skipped;
2. if asked (the box is on by default), their own Discord posts are switched off on that
   connection:
   * Sonarr: ``onSeriesAdd``, ``onDownload``, ``onImportComplete``, ``onUpgrade``;
   * Radarr: **every** post event that's on (each ``on…`` switch, "movie added" included), because
     Marquee's New movie replaces Radarr's own posts entirely (the user's decision, 2026-11-29).
     The ``supportsOn…`` fields only describe what Radarr can do, and are left as they are.
   It's saved with ``forceSave``, so Sonarr/Radarr don't send a test message. The connections stay,
   so turning those back on in Sonarr/Radarr is the way back. A connection whose Marquee webhook
   couldn't be made is left on.

Answers carry names, tags and counts only. The Discord addresses are secrets: never in an answer
or a log line.
"""
from __future__ import annotations

import logging
import re

from .client import APP_NAMES, KINDS, ArrError, discord_url, from_settings

log = logging.getLogger("marquee.arr")

SONARR_POSTS = ("onSeriesAdd", "onDownload", "onImportComplete", "onUpgrade")
POST_WORDS = {"onSeriesAdd": "series added", "onMovieAdded": "movie added", "onDownload": "downloaded",
              "onImportComplete": "import complete", "onUpgrade": "upgraded"}
NOTES = {
    "sonarr": "Turns off Sonarr's own Discord posts for series added, downloaded, import complete and "
              "upgraded. Marquee's New series, season and episode posts replace them.",
    "radarr": "Turns off all of Radarr's own Discord posts, movie added included. Marquee's New movie "
              "replaces them.",
}
_EVENT = re.compile(r"on[A-Z]\w*")


def posts_on(kind: str, n: dict) -> list[str]:
    """The connection's post switches that are on and that the take-over turns off."""
    if kind == "radarr":                 # all of them (not the read-only supportsOn… fields)
        return [k for k, v in n.items() if v is True and _EVENT.fullmatch(k)]
    return [f for f in SONARR_POSTS if n.get(f)]


def _words(field: str) -> str:
    return POST_WORDS.get(field) or re.sub(r"(?<!^)([A-Z])", r" \1", field[2:]).lower()


def _is_discord(n: dict) -> bool:
    return str(n.get("implementation") or n.get("implementationName") or "").lower() == "discord"


async def _connections(c) -> list[dict]:
    tags = await c.tags()
    out = []
    for n in await c.notifications():
        if not _is_discord(n):
            continue
        out.append({"raw": n, "url": discord_url(n), "name": str(n.get("name") or "Discord"),
                    "tags": [tags[t] for t in n.get("tags") or [] if t in tags]})
    return out


async def preview(state) -> dict:
    existing = {str(w.get("url") or "") for w in await state.db.list_webhooks()}
    out = {}
    for kind in KINDS:
        c = from_settings(state.settings, kind)
        if not c.configured:
            await c.close()
            out[kind] = {"ok": False, "error": f"{c.name} isn't set up in Marquee yet.", "connections": []}
            continue
        try:
            conns = await _connections(c)
        except ArrError as exc:
            out[kind] = {"ok": False, "error": str(exc), "connections": []}
            continue
        finally:
            await c.close()
        rows = []
        for conn in conns:
            rows.append({"name": conn["name"], "tags": conn["tags"],
                         "webhook": "exists" if conn["url"] in existing else ("add" if conn["url"] else "no_address"),
                         "posts_on": [_words(f) for f in posts_on(kind, conn["raw"])]})
        out[kind] = {"ok": True, "error": "", "connections": rows, "turn_off_note": NOTES[kind]}
    return out


async def run(state, turn_off: bool = True) -> dict:
    existing = {str(w.get("url") or "") for w in await state.db.list_webhooks()}
    out = {}
    for kind in KINDS:
        res = {"added": 0, "already": 0, "turned_off": 0, "failed": [], "error": ""}
        out[kind] = res
        c = from_settings(state.settings, kind)
        if not c.configured:
            await c.close()
            res["error"] = f"{c.name} isn't set up in Marquee yet."
            continue
        try:
            for conn in await _connections(c):
                url = conn["url"]
                if not url:
                    res["failed"].append(conn["name"])
                    continue
                if url in existing:
                    res["already"] += 1
                else:
                    try:
                        await state.db.create_webhook({
                            "name": f"{APP_NAMES[kind]} · {conn['name']}", "url": url, "method": "POST",
                            "enabled": True, "trigger_type": "event", "event_type": "arr_arrival",
                            "filters": {"source": kind, "tags": conn["tags"]},
                        })
                    except Exception:  # noqa: BLE001 - leave their posts on if ours couldn't be made
                        log.warning("Couldn't add a Marquee webhook for %s's %s connection.", APP_NAMES[kind], conn["name"])
                        res["failed"].append(conn["name"])
                        continue
                    existing.add(url)
                    res["added"] += 1
                on = posts_on(kind, conn["raw"])
                if turn_off and on:
                    quiet = {**conn["raw"], **{f: False for f in on}}
                    try:
                        await c.put_notification(quiet)
                        res["turned_off"] += 1
                    except ArrError as exc:
                        log.warning("Couldn't switch off %s's own posts on %s: %s", APP_NAMES[kind], conn["name"], exc)
                        res["failed"].append(conn["name"])
        except ArrError as exc:
            res["error"] = str(exc)
        finally:
            await c.close()
    log.info("Take-over: %s", "; ".join(f"{APP_NAMES[k]}: {v['added']} added, {v['already']} already there, "
                                          f"{v['turned_off']} switched off" for k, v in out.items()))
    return out
