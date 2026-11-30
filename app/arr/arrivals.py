"""Sonarr and Radarr arrivals: what's new on the server, posted to Discord the way people read it.

Sonarr's own Discord post is built in code, one per download, and lists a season pack as
"S02 x01 02 03…", with no way to wait until a show is complete. Marquee reads the import history
instead and posts:

* **New series**: a show that's still filling posts once, when every episode is in
  ("13 seasons · 160 episodes"). If imports stop for ``arrivals_quiet_days`` while some are still
  missing, it posts anyway ("13 seasons · 157 of 160 episodes").
* **New season**: a whole season arriving for a show already announced ("Season 2 · 10 episodes").
* **New episode(s)**: "S29E05 · Title", or "S02E06–E08" for several from one download.
* **New movie** (Radarr).

How:

* Every ``POLL_SECONDS`` it reads ``history/since`` (``downloadFolderImported``) from a stored
  cursor; ids already seen are skipped. Files deleted as an upgrade (``episodeFileDeleted`` /
  ``movieFileDeleted``, reason Upgrade) mark the import that replaced them, which isn't news.
* Imports are batched per download (``downloadId``; without one, per series and 10-minute window).
  A batch is posted once its newest import is ``SETTLE_SECONDS`` old: a 10-episode pack takes
  about 3 minutes to import.
* **First start (priming):** the cursor starts at now, so the backlog isn't posted. With
  ``arrivals_hold_new`` on, every show under ``HOLD_BELOW`` % complete goes on hold, and so does any
  show added after priming. A held show gets no per-batch posts, only its New series.
* Posts go out as the ``arr_arrival`` webhook event (app/webhooks.py), with the item's source and
  tag labels, so each Marquee webhook can take only its own (e.g. Sonarr's ``tv`` tag).

The state lives in the meta key ``arrivals``. Nothing here writes to Sonarr or Radarr.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .client import KINDS, ArrError, from_settings

log = logging.getLogger("marquee.arr")

META_KEY = "arrivals"
POLL_SECONDS = 60
SETTLE_SECONDS = 180          # a batch posts once its newest import is this old
WINDOW_SECONDS = 600          # imports without a download id: one batch per series and 10 minutes
OVERLAP_SECONDS = 120         # re-read a little before the cursor; seen ids drop the repeats
UPGRADE_SECONDS = 900         # an import this close to its episode's "Upgrade" deletion is an upgrade
HELD_RECHECK_SECONDS = 300    # a held show's progress is read at most this often (unless a batch settles)
HOLD_BELOW = 50.0             # at priming, shows under this % complete are held
SEEN_MAX = 3000
OVERVIEW_MAX = 300
DELETE_EVENTS = {"sonarr": "episodeFileDeleted", "radarr": "movieFileDeleted"}
KIND_SETTING = {"series": "arrivals_series", "season": "arrivals_seasons", "episode": "arrivals_episodes",
                "episodes": "arrivals_episodes", "movie": "arrivals_movies"}
VERSION_EVERY = 3600          # seconds between reading each app's version (for the status line)


# --------------------------------------------------------------- small helpers
def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _cut(text, limit: int = OVERVIEW_MAX) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _image(images, cover: str) -> str:
    for im in images or []:
        if isinstance(im, dict) and str(im.get("coverType") or "").lower() == cover:
            return str(im.get("remoteUrl") or "")
    return ""


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _title_year(title: str, year) -> str:
    """ "Face Off (2011)"; a title that already ends in its year ("The Paper (2025)") stays as it is."""
    year = _int(year)
    return f"{title} ({year})" if year and not title.rstrip().endswith(f"({year})") else title


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def episode_code(season: int, episode: int) -> str:
    return f"S{season:02d}E{episode:02d}"


def episodes_line(season: int, numbers: list[int]) -> str:
    """"S02E06" · "S02E06–E08" (a run) · "S02E06, E08, E10" (gaps)."""
    nums = sorted(set(numbers))
    if len(nums) == 1:
        return episode_code(season, nums[0])
    if nums == list(range(nums[0], nums[-1] + 1)):
        return f"{episode_code(season, nums[0])}–E{nums[-1]:02d}"
    return episode_code(season, nums[0]) + ", " + ", ".join(f"E{n:02d}" for n in nums[1:])


def _ids(obj: dict) -> dict:
    """Provider ids, to find the same title in Jellyfin."""
    return {k: str(obj.get(f"{k}Id")) for k in ("tvdb", "tmdb", "imdb") if obj.get(f"{k}Id") not in (None, "", 0)}


def _series_info(series: dict) -> dict:
    return {"title": str(series.get("title") or "A show"), "year": _int(series.get("year")), "ids": _ids(series),
            "overview": _cut(series.get("overview")), "tags": [t for t in series.get("tags") or [] if isinstance(t, int)],
            "poster": _image(series.get("images"), "poster"), "fanart": _image(series.get("images"), "fanart"),
            "added": str(series.get("added") or "")}


def _movie_info(movie: dict) -> dict:
    return {"title": str(movie.get("title") or "A movie"), "year": _int(movie.get("year")), "ids": _ids(movie),
            "overview": _cut(movie.get("overview")), "tags": [t for t in movie.get("tags") or [] if isinstance(t, int)],
            "poster": _image(movie.get("images"), "poster"), "fanart": _image(movie.get("images"), "fanart"),
            "runtime": _int(movie.get("runtime"))}


def _stats(obj: dict) -> dict:
    s = obj.get("statistics") if isinstance(obj, dict) else None
    return s if isinstance(s, dict) else {}


def _counts(st: dict) -> tuple[int, int]:
    """(episodes in, episodes in all) for the waiting list. Sonarr's episodeCount counts only
    monitored episodes, so it's 0 for an unmonitored show: then the show's own total is used."""
    return _int(st.get("episodeFileCount")), _int(st.get("episodeCount")) or _int(st.get("totalEpisodeCount"))


# --------------------------------------------------------------------- posts
def series_post(info: dict, detail: dict) -> dict:
    """New series: "13 seasons · 160 episodes", or "· 157 of 160 episodes" when some never came."""
    st = _stats(detail)
    have, total = _int(st.get("episodeFileCount")), _int(st.get("episodeCount"))
    seasons = _int(st.get("seasonCount")) or len([s for s in detail.get("seasons") or []
                                                   if isinstance(s, dict) and _int(s.get("seasonNumber")) > 0])
    count = _plural(have, "episode", "episodes") if (not total or have >= total) else f"{have} of {total} episodes"
    line = f"{_plural(seasons, 'season', 'seasons')} · {count}" if seasons else count
    return {"kind": "series", "title": _title_year(info["title"], info.get("year")), "line": line,
            "overview": info.get("overview") or "", "poster": info.get("poster") or "",
            "fanart": info.get("fanart") or ""}


def season_post(info: dict, season: int, count: int) -> dict:
    return {"kind": "season", "title": info["title"],
            "line": f"Season {season} · {_plural(count, 'episode', 'episodes')}",
            "overview": "", "poster": info.get("poster") or "", "fanart": info.get("fanart") or ""}


def episodes_post(info: dict, season: int, items: list[dict]) -> dict:
    items = sorted(items, key=lambda i: _int(i.get("episode")))
    line = episodes_line(season, [_int(i.get("episode")) for i in items])
    if len(items) == 1:
        it = items[0]
        if it.get("title"):
            line += f" · {it['title']}"
        return {"kind": "episode", "title": info["title"], "line": line, "lines": [],
                "overview": _cut(it.get("overview"), 200), "poster": info.get("poster") or "",
                "fanart": info.get("fanart") or ""}
    lines = [f"E{_int(i.get('episode')):02d} · {i['title']}" for i in items if i.get("title")]
    return {"kind": "episodes", "title": info["title"], "line": line, "lines": lines[:15],
            "overview": "", "poster": info.get("poster") or "", "fanart": info.get("fanart") or ""}


def movie_line(year: int, runtime: int) -> str:
    """ "2016 · 1h 56m", "2016 · 45m", "2016", or "" when neither is known."""
    rt = ""
    if runtime > 0:
        rt = f"{runtime // 60}h {runtime % 60}m" if runtime >= 60 else f"{runtime}m"
    return " · ".join(x for x in (str(year) if year else "", rt) if x)


def movie_post(info: dict) -> dict:
    """New movie: the title on its own, and "2016 · 1h 56m" under it (the year isn't said twice)."""
    return {"kind": "movie", "title": info["title"],
            "line": movie_line(_int(info.get("year")), _int(info.get("runtime"))),
            "overview": info.get("overview") or "", "poster": info.get("poster") or "",
            "fanart": info.get("fanart") or ""}


# -------------------------------------------------------------------- poller
class ArrivalsPoller:
    def __init__(self, state, *, now: Callable[[], datetime] | None = None) -> None:
        self.state = state
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._errors: dict[str, str] = {}
        self._jf_server_id: str | None = None
        self._held_checked: dict[str, datetime] = {}   # in memory: a recheck alone isn't saved

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-arrivals")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must keep going
                log.exception("Arrivals check failed")
            await asyncio.sleep(POLL_SECONDS)

    def configured(self, kind: str) -> bool:
        s = self.state.settings
        return bool(getattr(s, f"{kind}_url", "") and getattr(s, f"{kind}_api_key", ""))

    async def tick(self) -> None:
        kinds = [k for k in KINDS if self.configured(k)]
        if not kinds:
            return                      # neither Sonarr nor Radarr set: no calls and no writes
        async with self._lock:
            meta = await self._load()
            before = _snapshot(meta)
            for kind in kinds:
                m = meta.setdefault(kind, {})
                try:
                    async with from_settings(self.state.settings, kind) as c:
                        await self._poll(kind, c, m)
                    self._error(kind, "")
                except ArrError as exc:
                    self._error(kind, str(exc))
            if _snapshot(meta) != before:   # a quiet minute changes nothing, so nothing is written
                await self.state.db.set_meta(META_KEY, meta)

    def _error(self, kind: str, text: str) -> None:
        if text != self._errors.get(kind, ""):
            if text:
                log.warning("Arrivals: %s", text)
            elif self._errors.get(kind):
                log.info("Arrivals: %s answers again.", kind.capitalize())
        self._errors[kind] = text

    async def _load(self) -> dict:
        raw = await self.state.db.get_meta(META_KEY)
        return dict(raw) if isinstance(raw, dict) else {}

    # ------------------------------------------------------------------ poll
    async def _poll(self, kind: str, c, m: dict) -> None:
        now = self.now()
        seen_version = _parse(m.get("version_at"))
        if not seen_version or (now - seen_version).total_seconds() >= VERSION_EVERY:
            st = await c.request("GET", "/system/status")
            m["version"], m["version_at"] = str((st or {}).get("version") or ""), _iso(now)
        if not m.get("primed_at"):
            await self._prime(kind, c, m, now)
            return
        cursor = _parse(m.get("cursor")) or now
        since = _iso(cursor - timedelta(seconds=OVERLAP_SECONDS))
        imports = await c.history_since(since, "downloadFolderImported")
        deletions = await c.history_since(since, DELETE_EVENTS[kind])
        deleted = m.setdefault("deleted", {})
        for rec in deletions:
            reason = str((rec.get("data") or {}).get("reason") or "")
            target = rec.get("episodeId") if kind == "sonarr" else rec.get("movieId")
            if reason.lower() == "upgrade" and target is not None:
                deleted[str(target)] = str(rec.get("date") or _iso(now))
        seen = set(m.get("seen") or [])
        newest = cursor
        primed = _parse(m.get("primed_at")) or cursor
        for rec in sorted(imports, key=lambda r: str(r.get("date") or "")):
            rid = rec.get("id")
            when = _parse(rec.get("date"))
            if rid is None or rid in seen or when is None:
                continue
            seen.add(rid)
            if when < primed:
                continue                        # from before Marquee was connected: the backlog
            newest = max(newest, when)
            if kind == "sonarr":
                self._add_episode(m, rec, when, now)
            else:
                self._add_movie(m, rec, when)
        m["seen"] = sorted(seen)[-SEEN_MAX:]
        m["cursor"] = _iso(newest)
        day_ago = now - timedelta(days=1)
        m["deleted"] = {k: v for k, v in deleted.items() if (_parse(v) or now) > day_ago}
        tags: dict[int, str] | None = None

        async def labels(ids: list[int]) -> list[str]:
            nonlocal tags
            if tags is None:
                tags = await c.tags()
            return [tags[i] for i in ids if i in tags]

        settled = await self._settle(kind, c, m, now, labels)
        if kind == "sonarr":
            await self._check_held(c, m, now, labels, settled)

    async def _prime(self, kind: str, c, m: dict, now: datetime) -> None:
        """First start: post nothing old; hold the shows that are still filling."""
        held: dict = {}
        if kind == "sonarr" and self.state.settings.arrivals_hold_new:
            for s in await c.all_series():
                st = _stats(s)
                pct = st.get("percentOfEpisodes")
                have, total = _counts(st)
                # Still filling: some episodes in, under half. A show with nothing in isn't arriving
                # (unmonitored, or never found), so it isn't held: it would wait forever.
                if s.get("id") is not None and pct is not None and float(pct) < HOLD_BELOW and have >= 1:
                    held[str(s["id"])] = {"since": _iso(now), "last_import": None,
                                          "title": str(s.get("title") or ""), "have": have, "total": total}
        m.update(primed_at=_iso(now), cursor=_iso(now), seen=[], pending={}, deleted={},
                 held=held, announced=[])
        log.info("Arrivals: %s connected. Nothing old is posted%s.", kind.capitalize(),
                 f"; {len(held)} show(s) still filling are held until they're complete" if held else "")

    def _add_episode(self, m: dict, rec: dict, when: datetime, now: datetime) -> None:
        sid = rec.get("seriesId") or (rec.get("series") or {}).get("id")
        if sid is None:
            return
        series, ep = rec.get("series") or {}, rec.get("episode") or {}
        dl = str(rec.get("downloadId") or "")
        key = f"{sid}:{dl}" if dl else f"{sid}:w{int(when.timestamp() // WINDOW_SECONDS)}"
        batch = m.setdefault("pending", {}).setdefault(key, {"series_id": sid, "items": [], "first": _iso(when)})
        if series:
            batch["info"] = _series_info(series)
        batch.setdefault("info", {"title": "A show", "year": 0, "overview": "", "tags": [], "poster": "",
                                  "fanart": "", "added": ""})
        batch["last"] = max(batch.get("last") or "", _iso(when))
        batch["items"].append({"id": rec.get("id"), "date": _iso(when), "episode_id": rec.get("episodeId"),
                               "season": _int(ep.get("seasonNumber")), "episode": _int(ep.get("episodeNumber")),
                               "title": str(ep.get("title") or ""), "overview": _cut(ep.get("overview"), 200),
                               "release_type": str((rec.get("data") or {}).get("releaseType") or "")})
        held, announced = m.setdefault("held", {}), set(m.get("announced") or [])
        added = _parse(series.get("added"))
        primed = _parse(m.get("primed_at"))
        if (self.state.settings.arrivals_hold_new and str(sid) not in held and sid not in announced
                and added and primed and added > primed):
            held[str(sid)] = {"since": _iso(now), "last_import": None, "title": str(series.get("title") or "")}
            log.info("Arrivals: holding a new show until it's complete.")
        if str(sid) in held:
            h = held[str(sid)]
            h["last_import"] = max(h.get("last_import") or "", _iso(when))

    def _add_movie(self, m: dict, rec: dict, when: datetime) -> None:
        movie = rec.get("movie") or {}
        mid = rec.get("movieId") or movie.get("id")
        if mid is None:
            return
        dl = str(rec.get("downloadId") or "")
        key = f"m{mid}:{dl}" if dl else f"m{mid}:w{int(when.timestamp() // WINDOW_SECONDS)}"
        batch = m.setdefault("pending", {}).setdefault(key, {"movie_id": mid, "items": [], "first": _iso(when)})
        if movie:
            batch["info"] = _movie_info(movie)
        batch["last"] = max(batch.get("last") or "", _iso(when))
        batch["items"].append({"id": rec.get("id"), "date": _iso(when), "movie_id": mid})

    # ---------------------------------------------------------------- settle
    def _upgrade(self, m: dict, item: dict, field: str) -> bool:
        gone = _parse((m.get("deleted") or {}).get(str(item.get(field))))
        when = _parse(item.get("date"))
        return bool(gone and when and abs((when - gone).total_seconds()) <= UPGRADE_SECONDS)

    async def _settle(self, kind: str, c, m: dict, now: datetime, labels) -> set[str]:
        """Post every batch that's quiet for SETTLE_SECONDS. Returns the held shows that got files."""
        settled_held: set[str] = set()
        pending = m.setdefault("pending", {})
        for key in sorted(pending, key=lambda k: pending[k].get("last") or ""):
            batch = pending[key]
            last = _parse(batch.get("last"))
            if last and (now - last).total_seconds() < SETTLE_SECONDS:
                continue
            del pending[key]
            if kind == "radarr":
                await self._post_movie(c, m, batch, labels)
                continue
            sid = str(batch.get("series_id"))
            if sid in (m.get("held") or {}):
                settled_held.add(sid)
                continue                        # held: its New series comes when it's complete
            for post in await self._classify(c, m, batch):
                await self._send("sonarr", m, post, await labels(batch["info"].get("tags") or []), batch["info"])
        return settled_held

    async def _classify(self, c, m: dict, batch: dict) -> list[dict]:
        items = list({i.get("episode_id") or i.get("id"): i for i in batch.get("items") or []}.values())
        if not any(not self._upgrade(m, i, "episode_id") for i in items):
            return []                           # only better copies of files already there
        pack = any(i.get("release_type") == "SeasonPack" for i in items)
        info, detail = batch["info"], None
        posts = []
        by_season: dict[int, list[dict]] = {}
        for i in items:
            by_season.setdefault(_int(i.get("season")), []).append(i)
        for season in sorted(by_season):
            its = by_season[season]
            fresh = [i for i in its if not self._upgrade(m, i, "episode_id")]
            if not fresh:
                continue
            whole = pack and season > 0
            count = len(its)
            if not whole and season > 0 and len(fresh) >= 2:
                if detail is None:
                    try:
                        detail = await c.series(int(batch["series_id"]))
                    except ArrError:
                        detail = {}
                st = next((_stats(s) for s in detail.get("seasons") or []
                           if isinstance(s, dict) and _int(s.get("seasonNumber")) == season), {})
                total = _int(st.get("episodeCount"))
                whole = bool(total) and float(st.get("percentOfEpisodes") or 0) >= 100 and len(its) >= total
                count = total or count
            posts.append(season_post(info, season, count) if whole else episodes_post(info, season, fresh))
        return posts

    async def _post_movie(self, c, m: dict, batch: dict, labels) -> None:
        items = batch.get("items") or []
        if not items or all(self._upgrade(m, i, "movie_id") for i in items):
            return
        info = batch.get("info")
        if not info:                            # Radarr's record shape isn't verified: read the movie
            try:
                info = _movie_info(await c.movie(int(batch["movie_id"])))
            except (ArrError, TypeError, ValueError):
                return
        await self._send("radarr", m, movie_post(info), await labels(info.get("tags") or []), info)

    # ------------------------------------------------------------------ held
    async def _check_held(self, c, m: dict, now: datetime, labels, settled: set[str]) -> None:
        held = m.setdefault("held", {})
        pending_series = {str(b.get("series_id")) for b in (m.get("pending") or {}).values()}
        quiet = timedelta(days=max(1, int(self.state.settings.arrivals_quiet_days or 3)))
        announced = list(m.get("announced") or [])
        for sid, h in list(held.items()):
            if sid in pending_series:
                continue                        # files still arriving: wait for them to settle
            checked = self._held_checked.get(sid)
            if sid not in settled and checked and (now - checked).total_seconds() < HELD_RECHECK_SECONDS:
                continue
            try:
                detail = await c.series(int(sid))
            except ArrError as exc:
                if "404" in str(exc):           # removed from Sonarr
                    held.pop(sid, None)
                    continue
                raise
            st = _stats(detail)
            have, total = _counts(st)
            self._held_checked[sid] = now
            if have == 0 and not h.get("last_import"):
                held.pop(sid, None)             # nothing in and nothing arriving: let it go, no post
                self._held_checked.pop(sid, None)
                continue
            h.pop("checked", None)              # saved by 1.1.0b1; kept in memory since
            h.update(have=have, total=total)
            complete = have > 0 and float(st.get("percentOfEpisodes") or 0) >= 100
            ref = _parse(h.get("last_import")) or _parse(h.get("since")) or now
            if complete or (have >= 1 and now - ref >= quiet):
                info = _series_info(detail)
                await self._send("sonarr", m, series_post(info, detail), await labels(info.get("tags") or []), info)
                held.pop(sid, None)
                announced.append(_int(sid))
        m["announced"] = sorted(set(announced))[-2000:]

    # ------------------------------------------------------------------ send
    async def _send(self, source: str, m: dict, post: dict, tags: list[str], info: dict | None = None) -> None:
        if not getattr(self.state.settings, KIND_SETTING.get(post["kind"], ""), True):
            return                              # that kind is switched off
        link, label = await self._jellyfin_link(source, info or {})
        data = {**post, "source": source, "tags": tags, "display_title": post["title"], "item": post["title"],
                "link": link, "link_label": label, "ids": dict((info or {}).get("ids") or {})}
        m["last_post"] = _iso(self.now())
        wh = getattr(self.state, "webhooks", None)
        if wh is not None:
            await wh.dispatch_event("arr_arrival", data)

    async def _jellyfin_link(self, source: str, info: dict) -> tuple[str, str]:
        """"Open in Jellyfin" for the show or movie, as the Now Playing card does: only when a public
        Jellyfin address (or a link template) is set, and only when Jellyfin has the title already
        (matched by its TVDB/TMDB/IMDb id, else by its exact name and year)."""
        jf = getattr(self.state, "jellyfin", None)
        if jf is None or not (getattr(jf, "public_url", "") or getattr(jf, "deep_link_template", "")) \
                or not info.get("title"):
            return "", ""
        try:
            data = await jf._get("/Items", {"searchTerm": info["title"], "Recursive": "true", "Limit": 25,
                                            "IncludeItemTypes": "Series" if source == "sonarr" else "Movie",
                                            "Fields": "ProviderIds,ProductionYear"})
            if self._jf_server_id is None:
                self._jf_server_id = str((await jf.get_system_info()).get("Id") or "")
        except Exception:  # noqa: BLE001 - no link is fine
            return "", ""
        items = [i for i in (data or {}).get("Items") or [] if isinstance(i, dict) and i.get("Id")]
        want = {(k, v.lower()) for k, v in (info.get("ids") or {}).items()}
        hit = next((i for i in items if want & {(str(k).lower(), str(v).lower())
                                                for k, v in (i.get("ProviderIds") or {}).items()}), None)
        if hit is None:
            year = _int(info.get("year"))
            hit = next((i for i in items if str(i.get("Name") or "").lower() == info["title"].lower()
                        and (not year or _int(i.get("ProductionYear")) == year)), None)
        if hit is None:
            return "", ""
        return jf.deep_link(hit["Id"], self._jf_server_id or None), f"Open in {jf.link_label or 'Jellyfin'}"

    # ---------------------------------------------------------------- status
    async def status(self) -> dict:
        meta = await self._load()
        out: dict[str, Any] = {}
        for kind in KINDS:
            m = meta.get(kind) or {}
            out[kind] = {
                "configured": self.configured(kind),
                "primed_at": m.get("primed_at"),
                "waiting": len(m.get("pending") or {}),
                "last_post": m.get("last_post"),
                "version": m.get("version") or "",
                "error": self._errors.get(kind, ""),
            }
            if kind == "sonarr":
                out[kind]["held"] = [{"title": h.get("title") or "", "have": h.get("have"), "total": h.get("total"),
                                      "since": h.get("since")}
                                     for h in sorted((m.get("held") or {}).values(), key=lambda h: h.get("title") or "")]
        return out


def _snapshot(meta: dict) -> str:
    """The saved state as text, to tell whether a check changed anything."""
    return json.dumps(meta, sort_keys=True, default=str)


def get(state) -> ArrivalsPoller:
    p = getattr(state, "arrivals", None)
    if p is None:
        p = ArrivalsPoller(state)
        state.arrivals = p
    return p
