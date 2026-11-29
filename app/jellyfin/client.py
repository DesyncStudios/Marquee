"""Async Jellyfin API client.

Two base URLs matter here:

* ``internal_url`` — reachable from the container (e.g. ``http://jellyfin:8096``)
  and used for every authenticated API call.
* ``public_url`` — reachable from the public internet (your Cloudflare
  hostname). Used only to build the poster **image** URLs and **deep links**
  that get embedded in Discord messages, because Discord's servers and your
  members fetch those from the outside.

Item image and ``/web`` deep-link URLs are intentionally built **without** the
API key, so the secret never leaves the container and Discord's CDN can still
load posters (Jellyfin serves item images without authentication).
"""
from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import quote, urlparse
from collections import OrderedDict

import httpx

log = logging.getLogger("marquee.jellyfin")

# After a call fails to reach Jellyfin at all (refused, DNS, timeout), every
# other call fails fast for this long instead of each paying its own retries.
# Without it a Jellyfin restart froze dashboard pages for 1.5-10 s per request
# and stacked ~16 s of retries per panel refresh.
OFFLINE_BACKOFF = 15.0


class JellyfinError(Exception):
    """Raised for any failure talking to Jellyfin (network, auth, bad status)."""


# Labels Marquee's API-key sessions. Its own id, shared with no sign-in: signing a sign-in out
# ends every session with that sign-in's device id (Jellyfin 12.4, SessionManager.cs:1844-1852).
DEVICE_ID = "marquee-api-key"


class JellyfinClient:
    def __init__(self) -> None:
        self.internal_url = ""
        self.public_url = ""
        self.api_key = ""
        self.deep_link_template = ""
        self.link_label = "Jellyfin"  # label shown for the media-server link (e.g. "Home Media")
        self.server_type = "jellyfin"  # "emby" is kept for old saved settings (see _auth_headers)
        self._item_cache: OrderedDict[str, tuple[object, float]] = OrderedDict()
        self._cache_max_entries = 256
        self._down_until = 0.0     # monotonic time until which we fail fast
        self._down_reason = ""
        self.live = None           # LiveSessions (websocket) — set by main when started
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=5.0),
            follow_redirects=True,
            headers={"Accept": "application/json"},
        )

    def configure(
        self, *, internal_url: str, public_url: str, api_key: str, deep_link_template: str = "",
        link_label: str = "", server_type: str = "jellyfin",
    ) -> None:
        self.internal_url = (internal_url or "").rstrip("/")
        self.public_url = (public_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.deep_link_template = (deep_link_template or "").strip()
        self.link_label = (link_label or "").strip() or "Jellyfin"
        self.server_type = (server_type or "jellyfin").strip().lower()
        self._mark_up()  # new URL/key: forget any earlier outage
        if self.live is not None:
            self.live.reconnect()

    async def close(self) -> None:
        await self._client.aclose()

    # ---------------------------------------------------------- availability
    @property
    def offline(self) -> bool:
        return time.monotonic() < self._down_until

    @property
    def offline_reason(self) -> str:
        return self._down_reason if self.offline else ""

    def _mark_down(self, reason: str) -> None:
        if not self.offline:
            log.warning("Jellyfin unreachable — pausing calls for %ds: %s", int(OFFLINE_BACKOFF), reason)
        self._down_until = time.monotonic() + OFFLINE_BACKOFF
        self._down_reason = reason

    def _mark_up(self) -> None:
        if self._down_until:
            self._down_until = 0.0
            self._down_reason = ""

    def _transport_failed(self, exc: Exception) -> str:
        """Message for a transport error; connect failures start the offline window."""
        msg = f"Cannot reach Jellyfin at {self.internal_url}: {exc or type(exc).__name__}"
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            self._mark_down(msg)
        return msg

    def _is_loopback(self) -> bool:
        host = (urlparse(self.internal_url).hostname or "").lower()
        return host in ("localhost", "::1") or host.startswith("127.")

    def _check_offline(self) -> None:
        if self.offline:
            left = max(1, int(self._down_until - time.monotonic()))
            raise JellyfinError(f"{self._down_reason} (retrying in {left}s)")

    @property
    def link_base(self) -> str:
        """Base URL for member-facing links/images (public if set, else internal)."""
        return self.public_url or self.internal_url

    def _auth_headers(self) -> dict:
        """Authentication headers for Jellyfin API calls.

        Jellyfin 12.0 disabled the legacy ``X-Emby-Token`` header and the
        ``?api_key=`` query parameter by default; the only credential it accepts
        is the modern ``Authorization: MediaBrowser Token="…"`` scheme (which
        also works on Jellyfin 10.8+). ``Token`` alone authenticates; the
        Client/Device/Version fields just label us in the dashboard. We send
        **only** this header — no stray legacy header that a strict 12.0 server
        might reject. The key never goes in the query string, so it stays inside
        the container.

        Marquee is for Jellyfin only. An old saved setting may still say
        ``server_type: "emby"`` (from when Emby was offered); it keeps the extra
        ``X-Emby-Token`` header it had, so that setting doesn't break.
        """
        if not self.api_key:
            return {}
        from .. import __version__

        headers = {
            "Authorization": (
                f'MediaBrowser Token="{self.api_key}", '
                'Client="Marquee", Device="Marquee", '
                f'DeviceId="{DEVICE_ID}", Version="{__version__}"'
            ),
        }
        if self.server_type == "emby":
            headers["X-Emby-Token"] = self.api_key
        return headers

    # --------------------------------------------------------------- requests
    async def _get(self, path: str, params: dict | None = None, retries: int = 2):
        if not self.internal_url:
            raise JellyfinError("Jellyfin URL is not configured")
        url = f"{self.internal_url}{path}"
        # Authenticate via the modern Authorization: MediaBrowser header (see
        # _auth_headers). Jellyfin 12.0 rejects the old ?api_key= query param and
        # bare X-Emby-Token; the key is never placed in the URL either way.
        self._check_offline()
        params = dict(params or {})
        headers = self._auth_headers()
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = await self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:  # transport-level failure
                last_exc = exc
                # Refused on this same machine means Jellyfin isn't running: a retry
                # won't change that, and on Windows each refused connect costs ~2 s.
                refused_here = isinstance(exc, httpx.ConnectError) and self._is_loopback()
                if attempt < retries and not self.offline and not refused_here:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                raise JellyfinError(self._transport_failed(exc)) from exc

            self._mark_up()
            if resp.status_code == 401:
                raise JellyfinError("Unauthorized — check the Jellyfin API key")
            if resp.status_code >= 500 and attempt < retries:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise JellyfinError(f"Jellyfin returned HTTP {resp.status_code} for {path}")
            try:
                return resp.json()
            except ValueError as exc:
                raise JellyfinError(f"Invalid JSON from Jellyfin for {path}") from exc
        raise JellyfinError(str(last_exc) if last_exc else "Unknown Jellyfin error")

    async def _post(self, path: str, body: dict | None = None):
        if not self.internal_url:
            raise JellyfinError("Jellyfin URL is not configured")
        url = f"{self.internal_url}{path}"
        self._check_offline()
        params: dict = {}
        headers = {"Content-Type": "application/json", **self._auth_headers()}
        try:
            resp = await self._client.post(url, params=params, headers=headers, json=body or {})
        except httpx.HTTPError as exc:
            raise JellyfinError(self._transport_failed(exc)) from exc
        self._mark_up()
        if resp.status_code == 401:
            raise JellyfinError("Unauthorized — check the Jellyfin API key")
        if resp.status_code == 404:
            raise JellyfinError(f"Endpoint not found: {path}")
        if resp.status_code >= 400:
            raise JellyfinError(f"Jellyfin returned HTTP {resp.status_code} for {path}")
        if resp.status_code == 204 or not (resp.content or b"").strip():
            return {}
        try:
            return resp.json()
        except ValueError as exc:
            raise JellyfinError(f"Invalid JSON from Jellyfin for {path}") from exc

    async def _delete(self, path: str):
        if not self.internal_url:
            raise JellyfinError("Jellyfin URL is not configured")
        url = f"{self.internal_url}{path}"
        self._check_offline()
        params: dict = {}
        headers = self._auth_headers()
        try:
            resp = await self._client.request("DELETE", url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise JellyfinError(self._transport_failed(exc)) from exc
        self._mark_up()
        if resp.status_code == 401:
            raise JellyfinError("Unauthorized — check the Jellyfin API key")
        if resp.status_code == 404:
            raise JellyfinError(f"Endpoint not found: {path}")
        if resp.status_code >= 400:
            raise JellyfinError(f"Jellyfin returned HTTP {resp.status_code} for {path}")
        return {}

    # ---- Jellyfin admin: plugins / scheduled tasks -----------------------
    async def get_plugins(self) -> list:
        try:
            res = await self._get("/Plugins")
        except JellyfinError:
            return []
        return res if isinstance(res, list) else []

    async def get_scheduled_tasks(self) -> list:
        try:
            res = await self._get("/ScheduledTasks")
        except JellyfinError:
            return []
        return res if isinstance(res, list) else []

    async def run_scheduled_task(self, task_id: str) -> dict:
        return await self._post(f"/ScheduledTasks/Running/{task_id}", {})

    async def stop_scheduled_task(self, task_id: str) -> dict:
        return await self._delete(f"/ScheduledTasks/Running/{task_id}")

    async def scan_all_libraries(self) -> dict:
        return await self._post("/Library/Refresh", {})

    async def restart_server(self) -> dict:
        return await self._post("/System/Restart", {})

    async def shutdown_server(self) -> dict:
        return await self._post("/System/Shutdown", {})

    # ---- Jellytoast (CustomToast plugin) — admin/RequiresElevation --------
    async def toast_send(self, body: dict) -> dict:
        return await self._post("/CustomToast/Send", body)

    async def toast_sessions(self) -> list:
        res = await self._get("/CustomToast/Sessions")
        return res if isinstance(res, list) else []

    async def toast_presets(self) -> list:
        res = await self._get("/CustomToast/Presets")
        return res if isinstance(res, list) else []

    async def toast_save_preset(self, body: dict) -> dict:
        return await self._post("/CustomToast/Presets", body)

    async def toast_delete_preset(self, preset_id: str) -> dict:
        return await self._delete(f"/CustomToast/Presets/{preset_id}")

    async def toast_send_preset(self, preset_id: str) -> dict:
        return await self._post(f"/CustomToast/Presets/{preset_id}/send", {})

    # ------------------------------------------------------------------ calls
    async def get_system_info(self) -> dict:
        """Server name/version/id. Falls back to the public (unauthenticated) endpoint."""
        try:
            return await self._get("/System/Info")
        except JellyfinError:
            return await self._get("/System/Info/Public")

    async def get_sessions(self, *, allow_live: bool = True) -> list[dict]:
        """Current sessions — from the websocket snapshot when it's fresh.

        With the live feed connected this costs no HTTP call at all, so the
        recorder, the panels and the dashboard all share one push stream.
        Callers get their own copy; mappers mutate the dicts they're given.
        """
        live = self.live
        if allow_live and live is not None:
            snap = live.snapshot()
            if snap is not None:
                return snap
        data = await self._get("/Sessions")
        return data if isinstance(data, list) else []

    async def get_users(self) -> dict:
        """{user_id: user_name} — for resolving imported Playback Reporting data."""
        try:
            res = await self._get("/Users")
        except JellyfinError:
            return {}
        out = {}
        for u in (res or []):
            if u.get("Id"):
                out[u["Id"]] = u.get("Name") or ""
        return out

    async def stats_custom_query(self, query: str) -> dict:
        """Run a SQL query against the Playback Reporting plugin.

        Returns ``{"columns": [...], "results": [[...]]}``. The plugin's endpoint
        is ``POST /user_usage_stats/submit_custom_query`` and (notoriously) spells
        the key ``colums`` in its response — we normalise it.
        """
        res = await self._post("/user_usage_stats/submit_custom_query",
                               {"CustomQueryString": query, "ReplaceUserId": False})
        if not isinstance(res, dict):
            return {"columns": [], "results": []}
        cols = res.get("columns") or res.get("colums") or []
        return {"columns": cols, "results": res.get("results") or []}

    async def get_counts(self) -> dict:
        try:
            data = await self._get("/Items/Counts")
            return data if isinstance(data, dict) else {}
        except JellyfinError as exc:  # non-fatal: library counts are optional
            log.warning("Could not fetch /Items/Counts: %s", exc)
            return {}

    async def check_auth(self) -> tuple[bool, str | None]:
        """Probe an authenticated endpoint to confirm the API key actually works.

        ``get_system_info`` falls back to the public endpoint, so it can't tell
        us whether the key is valid — this does, by hitting the authed
        ``/System/Info`` with no fallback.
        """
        try:
            await self._get("/System/Info", retries=0)
            return True, None
        except JellyfinError as exc:
            return False, str(exc)

    async def get_recently_added(self, limit: int = 12) -> list[dict]:
        try:
            data = await self._get(
                "/Items",
                {
                    "SortBy": "DateCreated,SortName",
                    "SortOrder": "Descending",
                    "Recursive": "true",
                    "IncludeItemTypes": "Movie,Series",
                    "Limit": limit,
                    "Fields": "DateCreated,ProductionYear",
                    "ImageTypeLimit": 1,
                    "EnableImageTypes": "Primary",
                },
            )
        except JellyfinError as exc:
            log.warning("Could not fetch recently added: %s", exc)
            return []
        items = data.get("Items") if isinstance(data, dict) else None
        out = []
        for it in items or []:
            tags = it.get("ImageTags") or {}
            out.append(
                {
                    "id": it.get("Id"),
                    "name": it.get("Name"),
                    "type": it.get("Type"),
                    "year": it.get("ProductionYear"),
                    "added": it.get("DateCreated"),
                    "poster": self.image_url(it.get("Id"), tag=tags.get("Primary"), max_height=320),
                    # Home shows the newest addition on its artwork when nothing is playing.
                    "backdrop": self.image_url(it.get("SeriesId") or it.get("Id"), kind="Backdrop",
                                               max_height=None, max_width=1280),
                }
            )
        return out

    async def get_virtual_folders(self, strict: bool = False) -> list[dict]:
        """Jellyfin's libraries. On an error: [] (pages just show none), or with
        ``strict`` the error itself, so a library scan can tell "no libraries"
        from "Jellyfin didn't answer" and keep what it saved before."""
        try:
            folders = await self._get("/Library/VirtualFolders")
        except JellyfinError:
            if strict:
                raise
            return []
        return [
            {
                "id": lib.get("ItemId"),
                "name": lib.get("Name"),
                "type": lib.get("CollectionType") or "mixed",
                "locations": lib.get("Locations") or [],
            }
            for lib in folders or []
        ]

    async def get_library_items(self, parent_id: str, include_types: str,
                                q: str = "", start: int = 0, limit: int = 30) -> dict:
        """Top-level items of a library (Movies / Series / Albums), paginated + searchable."""
        params = {
            "ParentId": parent_id,
            "Recursive": "true",
            "IncludeItemTypes": include_types,
            "SortBy": "SortName",
            "SortOrder": "Ascending",
            "StartIndex": start,
            "Limit": limit,
            "Fields": "ProductionYear,Genres",
            "ImageTypeLimit": 1,
            "EnableImageTypes": "Primary",
            "EnableTotalRecordCount": "true",
        }
        if q:
            params["SearchTerm"] = q
        try:
            res = await self._get("/Items", params)
        except JellyfinError:
            return {"items": [], "total": 0}
        out = []
        for it in (res.get("Items") or []):
            tags = it.get("ImageTags") or {}
            out.append({
                "id": it.get("Id"),
                "name": it.get("Name"),
                "type": it.get("Type"),
                "year": it.get("ProductionYear"),
                "genres": it.get("Genres") or [],
                "poster": self.image_url(it.get("Id"), tag=tags.get("Primary"), max_height=300),
            })
        return {"items": out, "total": res.get("TotalRecordCount", len(out)) if isinstance(res, dict) else len(out)}

    async def get_items_by_ids(self, ids: list[str]) -> dict:
        """Fetch several items in one call → {id: item_dto}.

        Used to resolve an episode's parent Season/Series ids so posters can use
        season/series cover art instead of the episode screenshot.
        """
        uniq = [i for i in dict.fromkeys(ids) if i]
        if not uniq:
            return {}
        params = {"Ids": ",".join(uniq), "Fields": "SeasonId,SeriesId", "ImageTypeLimit": 1}
        try:
            res = await self._get("/Items", params)
        except JellyfinError:
            return {}
        out = {}
        for it in (res.get("Items") or []):
            if it.get("Id"):
                out[it["Id"]] = it
        return out

    async def get_similar(self, item_id: str, limit: int = 8) -> list[dict]:
        """'More like this' — Jellyfin's own similar-items recommendation."""
        if not item_id:
            return []
        try:
            res = await self._get(f"/Items/{item_id}/Similar",
                                  {"Limit": limit, "Fields": "ProductionYear"})
        except JellyfinError:
            return []
        out = []
        for it in (res.get("Items") or []):
            tags = it.get("ImageTags") or {}
            out.append({
                "id": it.get("Id"), "name": it.get("Name"), "type": it.get("Type"),
                "year": it.get("ProductionYear"),
                "poster": self.image_url(it.get("Id"), tag=tags.get("Primary"), max_height=300),
            })
        return out

    async def count_items(self, parent_id: str, item_type: str) -> int:
        try:
            res = await self._get(
                "/Items",
                {"ParentId": parent_id, "Recursive": "true", "IncludeItemTypes": item_type,
                 "Limit": 0, "EnableTotalRecordCount": "true"},
            )
            return res.get("TotalRecordCount", 0) if isinstance(res, dict) else 0
        except JellyfinError:
            return 0

    async def scan_library(self, parent_id: str, strict: bool = False) -> dict:
        """Enumerate leaf items of a library, summing file size + runtime.

        Returns ``{files, size, runtime, items}`` where items is a list of
        ``(id, name, type)`` for the item→library map. Paginated to keep
        responses small even for large libraries. With ``strict``, an error part
        way raises instead of returning what was read so far.
        """
        files = 0
        size = 0
        runtime = 0
        items: list[tuple] = []
        start = 0
        page = 300
        while True:
            try:
                res = await self._get(
                    "/Items",
                    {
                        "ParentId": parent_id,
                        "Recursive": "true",
                        "IncludeItemTypes": "Movie,Episode,Audio,MusicVideo",
                        "Fields": "MediaSources,Genres",
                        "StartIndex": start,
                        "Limit": page,
                        "EnableTotalRecordCount": "true",
                    },
                )
            except JellyfinError:
                if strict:
                    raise
                break
            batch = res.get("Items") or []
            total = res.get("TotalRecordCount", 0)
            for it in batch:
                files += 1
                sources = it.get("MediaSources") or []
                if sources and sources[0].get("Size"):
                    size += sources[0]["Size"]
                runtime += it.get("RunTimeTicks") or 0
                genres = ", ".join(it.get("Genres") or [])
                items.append((it.get("Id"), it.get("Name"), it.get("Type"), genres))
            start += len(batch)
            if not batch or start >= total:
                break
        return {"files": files, "size": size, "runtime": runtime, "items": items}

    async def get_libraries(self) -> list[dict]:
        try:
            folders = await self._get("/Library/VirtualFolders")
        except JellyfinError as exc:
            log.warning("Could not fetch libraries: %s", exc)
            return []
        async def _count(item_id: str | None) -> int:
            if not item_id:
                return 0
            try:
                res = await self._get(
                    "/Items",
                    {
                        "ParentId": item_id,
                        "Recursive": "true",
                        "Limit": 0,
                        "EnableTotalRecordCount": "true",
                        "IncludeItemTypes": "Movie,Series,Audio",
                    },
                    retries=0,
                )
                return res.get("TotalRecordCount", 0) if isinstance(res, dict) else 0
            except JellyfinError:
                return 0

        libs = list(folders or [])
        counts = await asyncio.gather(*(_count(lib.get("ItemId")) for lib in libs))  # was one-by-one
        return [
            {
                "name": lib.get("Name"),
                "type": lib.get("CollectionType") or "mixed",
                "count": count,
                "locations": lib.get("Locations") or [],
            }
            for lib, count in zip(libs, counts)
        ]

    async def test_connection(self) -> dict:
        try:
            info = await self.get_system_info()
        except JellyfinError as exc:
            return {"ok": False, "authed": False, "error": str(exc)}
        authed, auth_error = await self.check_auth()
        return {
            "ok": True,
            "authed": authed,
            "auth_error": auth_error,
            "server_name": info.get("ServerName", "Jellyfin"),
            "version": info.get("Version", "?"),
            "server_id": info.get("Id", ""),
            "public_url": self.public_url,
            "has_public_url": bool(self.public_url),
        }

    # ----------------------------------------------------- link / image URLs
    def deep_link(self, item_id: str, server_id: str | None = None) -> str:
        """A link that opens the given item's details page.

        Uses ``deep_link_template`` when set (e.g. a Moonfin URL), otherwise the
        standard Jellyfin web path. Note: this is independent of image URLs,
        which always come from the Jellyfin host.
        """
        if not item_id:
            return self.link_base or ""
        if self.deep_link_template:
            return (
                self.deep_link_template
                .replace("{id}", quote(item_id))
                .replace("{server_id}", quote(server_id or ""))
                .replace("{public}", self.public_url or self.internal_url)
            )
        url = f"{self.link_base}/web/#/details?id={quote(item_id)}"
        if server_id:
            url += f"&serverId={quote(server_id)}"
        return url

    def image_url(
        self,
        item_id: str,
        *,
        tag: str | None = None,
        kind: str = "Primary",
        index: int | None = None,
        max_height: int | None = 480,
        max_width: int | None = None,
    ) -> str:
        """Poster/backdrop URL for an item (no API key — images are public)."""
        if not item_id:
            return ""
        path = f"/Items/{quote(item_id)}/Images/{kind}"
        if index is not None:
            path += f"/{index}"
        url = f"{self.link_base}{path}"
        params = []
        if tag:
            params.append(f"tag={quote(tag)}")
        if max_height:
            params.append(f"maxHeight={max_height}")
        if max_width:
            params.append(f"maxWidth={max_width}")
        params.append("quality=90")
        return url + "?" + "&".join(params)

    def user_image_url(self, user_id: str | None) -> str:
        """Public avatar URL for a Jellyfin user (blank if none)."""
        if not user_id:
            return ""
        return f"{self.link_base}/Users/{quote(user_id)}/Images/Primary?maxHeight=100&quality=90"

    def _cache_get(self, key: str):
        cached = self._item_cache.get(key)
        if not cached:
            return None
        value, expires = cached
        if time.monotonic() >= expires:
            self._item_cache.pop(key, None)
            return None
        self._item_cache.move_to_end(key)
        return value

    def _cache_set(self, key: str, value: object, ttl: float = 600.0) -> None:
        self._item_cache[key] = (value, time.monotonic() + ttl)
        self._item_cache.move_to_end(key)
        while len(self._item_cache) > self._cache_max_entries:
            self._item_cache.popitem(last=False)

    async def get_item(self, item_id: str, user_id: str | None = None) -> dict | None:
        """Full item details (ProviderIds, backdrops, trailers), cached ~10min.

        Used to enrich the lean ``/Sessions`` item with the metadata needed for
        the external Links row and backdrop image on now-playing cards.
        """
        if not item_id:
            return None
        cached = self._cache_get(item_id)
        if cached is not None:
            return cached or None
        fields = "ProviderIds,RemoteTrailers"
        data: dict | None = None
        try:
            # The legacy /Users/{userId}/Items/{itemId} route is avoided; the
            # collection form works on Jellyfin 10.x and 12.0, and the
            # fields we need (ProviderIds, RemoteTrailers) are user-independent.
            params = {"ids": item_id, "fields": fields, "recursive": "true"}
            if user_id:
                params["userId"] = user_id
            res = await self._get("/Items", params, retries=0)
            items = res.get("Items") if isinstance(res, dict) else None
            data = items[0] if items else None
        except JellyfinError:
            data = None
        if isinstance(data, dict):
            self._cache_set(item_id, data)
            return data
        # Remember misses briefly so a deleted/unknown item isn't re-queried on
        # every panel refresh (callers treat {} as "no details").
        self._cache_set(item_id, {}, ttl=120.0)
        return None

    def owns_url(self, url: str) -> bool:
        """Does this URL point at this Jellyfin server (its public or internal address)?"""
        from urllib.parse import urlparse

        host = (urlparse(str(url or "")).hostname or "").lower()
        mine = {(urlparse(u).hostname or "").lower() for u in (self.public_url, self.internal_url) if u}
        return bool(host) and host in mine

    async def fetch_url_bytes(self, url: str, max_bytes: int = 4 * 1024 * 1024) -> tuple[bytes, str] | None:
        """A picture this server serves at ``url`` (a poster, a backdrop, an avatar), fetched over the
        internal address: (bytes, content type), or None. So a message can carry the picture as a file
        instead of showing the server's address."""
        from urllib.parse import urlparse

        if not (self.internal_url and self.owns_url(url)):
            return None
        key = f"url:{url}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached or None
        u = urlparse(url)
        path = u.path + (f"?{u.query}" if u.query else "")
        base = urlparse(self.public_url or "").path.rstrip("/")
        if base and path.startswith(base) and (u.hostname or "").lower() == (urlparse(self.public_url).hostname or "").lower():
            path = path[len(base):]           # a public address under a sub-path (https://host/jellyfin/...)
        try:
            resp = await self._client.get(f"{self.internal_url}{path}", headers=self._auth_headers())
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            if resp.status_code >= 400 or not ctype.startswith("image/") or len(resp.content) > max_bytes:
                self._cache_set(key, (), ttl=120.0)
                return None
            data = (resp.content, ctype)
        except httpx.HTTPError:
            return None
        self._cache_set(key, data, ttl=3600.0)
        return data

    async def fetch_image_bytes(
        self, item_id: str, tag: str | None = None, *, kind: str = "Backdrop", index: int = 0, max_width: int = 1280
    ) -> bytes | None:
        """Download raw image bytes over the internal URL (cached ~10min).

        Used to composite the now-playing play-head banner. Images are public,
        but we send the token anyway for servers that lock them down.
        """
        if not (self.internal_url and item_id):
            return None
        key = f"img:{item_id}:{kind}:{index}:{tag}"
        cached = self._cache_get(key)
        if cached is not None:
            return cached
        path = f"/Items/{quote(item_id)}/Images/{kind}"
        if index is not None:
            path += f"/{index}"
        params = {"quality": 90}
        if tag:
            params["tag"] = tag
        if max_width:
            params["maxWidth"] = max_width
        headers = self._auth_headers()
        try:
            resp = await self._client.get(f"{self.internal_url}{path}", params=params, headers=headers)
            if resp.status_code >= 400:
                return None
            data = resp.content
        except httpx.HTTPError:
            return None
        # A tag pins one exact image version, so tagged bytes can live for hours.
        self._cache_set(key, data, ttl=6 * 3600.0 if tag else 600.0)
        return data
