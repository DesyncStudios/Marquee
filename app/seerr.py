"""Small async client for the Seerr admin API.

Seerr supports API-key authentication via the X-Api-Key header.  Marquee keeps
this client deliberately narrow: connection diagnostics plus the admin
surfaces exposed in the Seerr section.
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx


class SeerrError(RuntimeError):
    pass


class SeerrClient:
    def __init__(self) -> None:
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0))
        self.base_url = ""
        self.api_key = ""
        self._art_cache: dict[tuple[str, int], dict[str, Any]] = {}

    def configure(self, url: str, api_key: str) -> None:
        self.base_url = (url or "").rstrip("/")
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    async def close(self) -> None:
        await self._client.aclose()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/api/v1{path}"

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "X-Api-Key": self.api_key}

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self.configured:
            raise SeerrError("Seerr is not configured")
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.update(self._headers())
        r = await self._client.request(method, self._url(path), headers=headers, **kwargs)
        if r.status_code >= 400:
            text = r.text[:500]
            raise SeerrError(f"HTTP {r.status_code}: {text}")
        if not r.content:
            return None
        return r.json()

    async def test_connection(self) -> dict[str, Any]:
        if not self.base_url:
            return {"ok": False, "error": "URL is not configured"}
        if not self.api_key:
            return {"ok": False, "error": "API key is not configured"}
        try:
            main = await self.request("GET", "/settings/main")
            return {
                "ok": True,
                "title": main.get("applicationTitle") or "Seerr",
                "url": self.base_url,
                "version": main.get("version") or main.get("appVersion") or "",
                "initialized": main.get("initialized", True),
            }
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def _media_details(self, media_type: str, media_id: int) -> dict[str, Any]:
        key = (media_type, int(media_id))
        if key in self._art_cache:
            return self._art_cache[key]
        path = f"/movie/{int(media_id)}" if media_type == "movie" else f"/tv/{int(media_id)}"
        data = await self.request("GET", path)
        if isinstance(data, dict):
            if len(self._art_cache) > 500:  # bound memory over long uptimes
                self._art_cache.clear()
            self._art_cache[key] = data
        return data if isinstance(data, dict) else {}

    async def _enrich_requests(self, payload: Any, limit: int = 24) -> Any:
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            return payload
        results = payload["results"]
        targets = []
        for r in results[:limit]:
            media = (r.get("media") or {}) if isinstance(r, dict) else {}
            media_id = media.get("tmdbId") or r.get("mediaId")
            media_type = media.get("mediaType") or r.get("mediaType")
            if media_id and media_type in {"movie", "tv"}:
                targets.append((r, str(media_type), int(media_id)))
        sem = asyncio.Semaphore(6)
        async def one(item):
            r, media_type, media_id = item
            try:
                async with sem:
                    details = await self._media_details(media_type, media_id)
                media = r.setdefault("media", {})
                if details.get("title") and not media.get("title"): media["title"] = details["title"]
                if details.get("name") and not media.get("name"): media["name"] = details["name"]
                if details.get("posterPath"): media["posterPath"] = details["posterPath"]
                if details.get("backdropPath"): media["backdropPath"] = details["backdropPath"]
                if details.get("overview") and not media.get("overview"): media["overview"] = details["overview"]
                if details.get("releaseDate"): media["releaseDate"] = details["releaseDate"]
                if details.get("firstAirDate"): media["firstAirDate"] = details["firstAirDate"]
                poster = details.get("posterPath") or ""
                if isinstance(poster, str) and poster:
                    media["posterUrl"] = poster if poster.startswith("http") else f"https://image.tmdb.org/t/p/w600_and_h900_bestv2{poster if poster.startswith('/') else '/'+poster}"
                backdrop = details.get("backdropPath") or ""
                if isinstance(backdrop, str) and backdrop:
                    media["backdropUrl"] = backdrop if backdrop.startswith("http") else f"https://image.tmdb.org/t/p/w1280{backdrop if backdrop.startswith('/') else '/'+backdrop}"
                if not r.get("mediaType"): r["mediaType"] = media_type
            except Exception:
                pass
        await asyncio.gather(*(one(x) for x in targets))
        return payload

    async def overview(self) -> dict[str, Any]:
        # These three are independent — fetch them concurrently.
        main, users, requests = await asyncio.gather(
            self.request("GET", "/settings/main"),
            self.request("GET", "/user", params={"take": 100, "skip": 0}),
            self.get_requests(take=50, status="all"),
        )
        return {"main": main, "users": users, "requests": requests}

    async def capabilities(self) -> dict[str, Any]:
        """Probe the authenticated key for non-destructive admin capabilities.

        Seerr documents that listing all requests requires ADMIN or
        MANAGE_REQUESTS. User-management mutations require MANAGE_USERS. We
        therefore use safe GETs to determine what the key can actually access,
        while never issuing a write just to test permissions.
        """
        if not self.configured:
            return {"configured": False, "manage_requests": False, "manage_users": False}
        out = {"configured": True, "manage_requests": False, "manage_users": False, "request_check": None, "user_check": None}
        try:
            await self.request("GET", "/request", params={"take": 1, "skip": 0, "filter": "all", "sort": "modified", "sortDirection": "desc", "mediaType": "all"})
            out["manage_requests"] = True
            out["request_check"] = "ok"
        except SeerrError as exc:
            out["request_check"] = str(exc)
        try:
            users = await self.request("GET", "/user", params={"take": 1, "skip": 0})
            first = (users.get("results") or users) if isinstance(users, dict) else users
            first_user = first[0] if isinstance(first, list) and first else None
            if isinstance(first_user, dict) and first_user.get("id") is not None:
                await self.request("GET", f"/user/{int(first_user['id'])}/settings/permissions")
                out["manage_users"] = True
                out["user_check"] = "ok"
            else:
                out["user_check"] = "no-user"
        except SeerrError as exc:
            out["user_check"] = str(exc)
        return out

    async def get_users(self, take: int = 100) -> Any:
        return await self.request("GET", "/user", params={"take": take, "skip": 0})

    async def get_request(self, request_id: int) -> Any:
        data = await self.request("GET", f"/request/{int(request_id)}")
        payload = {"results": [data]} if isinstance(data, dict) else data
        await self._enrich_requests(payload, limit=1)
        return (payload.get("results") or [data])[0] if isinstance(payload, dict) else data

    async def get_requests(self, take: int = 50, status: str = "all") -> Any:
        data = await self.request(
            "GET", "/request",
            params={"take": take, "skip": 0, "filter": status, "sort": "modified", "sortDirection": "desc", "mediaType": "all"},
        )
        return await self._enrich_requests(data, limit=min(int(take or 24), 24))

    # Overseerr/Jellyseerr expect these exact path values (NOT approved/declined).
    _STATUS_MAP = {
        "approve": "approve", "approved": "approve", "2": "approve",
        "decline": "decline", "declined": "decline", "deny": "decline", "denied": "decline", "3": "decline",
        "pending": "pending", "1": "pending",
    }

    async def set_request_status(self, request_id: int, status: str) -> Any:
        norm = self._STATUS_MAP.get(str(status).strip().lower())
        if norm is None:
            raise SeerrError("Request status must be approve or decline")
        return await self.request("POST", f"/request/{int(request_id)}/{norm}")

    async def set_user_permissions(self, user_id: int, permissions: int) -> Any:
        return await self.request("POST", f"/user/{int(user_id)}/settings/permissions", json={"permissions": int(permissions)})

    async def delete_user(self, user_id: int) -> Any:
        return await self.request("DELETE", f"/user/{int(user_id)}")
