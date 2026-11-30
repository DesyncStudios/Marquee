"""A small async client for Sonarr's and Radarr's v3 API (shaped like app/seerr.py).

Both authenticate with the ``X-Api-Key`` header. Marquee only reads: system status, import
history, series and movies, tags, and the Discord connections (``notification``). The one write
is ``put_notification``, used by the take-over to switch their own Discord posts off.

The Discord connections hold their webhook address (``webHookUrl``), a secret: it never goes in
a log line or an error message here.
"""
from __future__ import annotations

from typing import Any

import httpx

TRANSPORT = None   # tests swap in an httpx.MockTransport
KINDS = ("sonarr", "radarr")
APP_NAMES = {"sonarr": "Sonarr", "radarr": "Radarr"}


class ArrError(RuntimeError):
    """Sonarr or Radarr didn't answer, or answered with an error (message safe to show)."""


class ArrClient:
    def __init__(self, kind: str, url: str = "", api_key: str = "") -> None:
        if kind not in KINDS:
            raise ValueError(kind)
        self.kind = kind
        self.base_url = (url or "").rstrip("/")
        self.api_key = api_key or ""
        self._client = httpx.AsyncClient(transport=TRANSPORT, timeout=httpx.Timeout(20.0, connect=5.0),
                                         follow_redirects=False)

    @property
    def name(self) -> str:
        return APP_NAMES[self.kind]

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "ArrClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def request(self, method: str, path: str, *, params: dict | None = None, json: Any = None) -> Any:
        if not self.configured:
            raise ArrError(f"{self.name} isn't set up in Marquee yet.")
        try:
            r = await self._client.request(method, f"{self.base_url}/api/v3{path}", params=params, json=json,
                                           headers={"Accept": "application/json", "X-Api-Key": self.api_key})
        except httpx.HTTPError as exc:
            raise ArrError(f"{self.name} didn't answer at {self.base_url} ({type(exc).__name__}).") from None
        if r.status_code == 401:
            raise ArrError(f"{self.name} turned the API key down. Copy it again from {self.name}'s "
                           f"Settings, General.")
        if r.status_code >= 400:
            raise ArrError(f"{self.name} answered with error {r.status_code}.")
        if not r.content:
            return None
        try:
            return r.json()
        except ValueError:
            raise ArrError(f"{self.base_url} answered, but it doesn't look like {self.name}.") from None

    # ------------------------------------------------------------------ reads
    async def test_connection(self) -> dict:
        if not self.base_url:
            return {"ok": False, "error": f"Enter {self.name}'s address."}
        if not self.api_key:
            return {"ok": False, "error": f"Paste {self.name}'s API key."}
        try:
            st = await self.request("GET", "/system/status")
        except ArrError as exc:
            return {"ok": False, "error": str(exc)}
        app = str((st or {}).get("appName") or "")
        if app and app.lower() != self.kind:
            return {"ok": False, "error": f"That address is {app}, not {self.name}."}
        return {"ok": True, "app": app or self.name, "version": str((st or {}).get("version") or "")}

    async def history_since(self, since_iso: str, event_type: str) -> list[dict]:
        params = {"date": since_iso, "eventType": event_type}
        if self.kind == "sonarr":
            params.update(includeSeries="true", includeEpisode="true")
        else:
            params.update(includeMovie="true")
        data = await self.request("GET", "/history/since", params=params)
        return [r for r in (data or []) if isinstance(r, dict)] if isinstance(data, list) else []

    async def all_series(self) -> list[dict]:
        data = await self.request("GET", "/series")
        return [s for s in (data or []) if isinstance(s, dict)] if isinstance(data, list) else []

    async def series(self, series_id: int) -> dict:
        data = await self.request("GET", f"/series/{int(series_id)}")
        return data if isinstance(data, dict) else {}

    async def movie(self, movie_id: int) -> dict:
        data = await self.request("GET", f"/movie/{int(movie_id)}")
        return data if isinstance(data, dict) else {}

    async def tags(self) -> dict[int, str]:
        """Tag id -> label."""
        data = await self.request("GET", "/tag")
        out: dict[int, str] = {}
        for t in data or []:
            if isinstance(t, dict) and isinstance(t.get("id"), int):
                out[t["id"]] = str(t.get("label") or "")
        return out

    async def notifications(self) -> list[dict]:
        data = await self.request("GET", "/notification")
        return [n for n in (data or []) if isinstance(n, dict)] if isinstance(data, list) else []

    # ----------------------------------------------------------------- write
    async def put_notification(self, notification: dict) -> None:
        """Save a connection as it is given. ``forceSave`` skips Sonarr's/Radarr's own test send,
        so changing it never posts a test message to the user's Discord."""
        await self.request("PUT", f"/notification/{int(notification['id'])}", params={"forceSave": "true"},
                           json=notification)


def discord_url(notification: dict) -> str:
    """A Discord connection's webhook address (a secret: don't log it)."""
    for f in notification.get("fields") or []:
        if isinstance(f, dict) and f.get("name") == "webHookUrl":
            return str(f.get("value") or "")
    return ""


def from_settings(settings, kind: str) -> ArrClient:
    return ArrClient(kind, getattr(settings, f"{kind}_url", ""), getattr(settings, f"{kind}_api_key", ""))
