"""Marquee reaches Jellyfin with a real API key, never a user's sign-in token.

A sign-in token (made by Jellyfin's sign-in or Quick Connect) is a row on Jellyfin's Dashboard →
Devices page, and every request Marquee makes with it keeps that row's "last activity" fresh. An
API key never makes or touches a row (Jellyfin 12.4: AuthorizationContext.cs, DeviceManager.cs).
Older Marquees could be given a sign-in token as their "API key" (``JELLYFIN_API_KEY`` seeded the
settings with whatever was pasted), which is how "Marquee / Marquee 1.0.0" came to sit on Devices.

On start, and whenever the Jellyfin settings are saved, this checks which kind Marquee holds:

* **An API key** (it's listed in GET /Auth/Keys): nothing to do.
* **A sign-in token with admin rights**, switched for a real key, in this order:
  1. make a key: POST /Auth/Keys?app=Marquee, and read the new one back from GET /Auth/Keys;
  2. check it works: GET /System/Info and GET /Sessions with it;
  3. save it as Marquee's key (the client and the live socket reconnect with it);
  4. only then sign the old token out (POST /Sessions/Logout with it), which deletes its Devices
     row and ends its sessions. Only a row that is Marquee's own is signed out: a token that
     belongs to another app (a browser, a phone) is left alone, and the page says so.
  Nothing is signed out if any step before 4 fails: the old token stays, one plain line is logged,
  and the next start (or "Switch now") tries again. A sign-out that fails after the switch is
  retried at the next start.
* **A sign-in token without admin rights** can't make a key: Settings → Connection says so in one
  plain sentence, with "Switch now" to try again.

The token values are never logged or shown.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

log = logging.getLogger("marquee.jellyfin.credential")

TRANSPORT = None           # tests swap in an httpx.MockTransport
TIMEOUT = 10.0
APP_NAME = "Marquee"
META_KEY = "jellyfin_credential"   # {"pending_logout": <old token>} while a sign-out is still owed

NOT_ADMIN = ("Marquee is signed in as a user instead of using an API key. Paste an API key from "
             "Jellyfin → Dashboard → API Keys.")
FAILED = ("Marquee is signed in as a user instead of using an API key, and couldn't switch to one "
          "just now. Press Switch now to try again, or paste an API key from Jellyfin → Dashboard → API Keys.")
SWITCHED = "Marquee now uses its own Jellyfin API key, so it no longer shows on Jellyfin's Devices page."
LEFT_ALONE = ("Marquee now uses its own Jellyfin API key. The sign-in it used before belongs to another "
              "app, so Marquee left it signed in: you can remove it under Jellyfin → Dashboard → Devices.")

KINDS = ("unknown", "api_key", "sign_in")
DEVICE_NAME = "Marquee"   # what Marquee's header calls the device (Jellyfin writes it onto a sign-in's row)


def _headers(token: str) -> dict:
    from .. import __version__
    from .client import DEVICE_ID

    return {"Accept": "application/json",
            "Authorization": (f'MediaBrowser Token="{token}", Client="Marquee", Device="{DEVICE_NAME}", '
                              f'DeviceId="{DEVICE_ID}", Version="{__version__}"')}


class _Down(Exception):
    """Jellyfin didn't answer (or answered something unexpected): try again later."""


class Credential:
    """What Marquee's Jellyfin credential is, and the switch to a real API key."""

    def __init__(self, state) -> None:
        self.state = state
        self.kind = "unknown"
        self.status = ""          # "" | "checking" | "switched" | "left_alone" | "failed" | "not_admin"
        self.message = ""
        self.jellyfin_down = False   # the last check couldn't reach Jellyfin
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ view
    def view(self) -> dict:
        """For GET /api/settings and /api/jellyfin/credential. No secrets."""
        return {"kind": self.kind, "status": self.status, "message": self.message,
                "can_switch": self.kind == "sign_in"}

    def _set(self, kind: str, status: str = "", message: str = "") -> dict:
        self.kind, self.status, self.message = kind, status, message
        return self.view()

    # ----------------------------------------------------------------- calls
    async def _call(self, client: httpx.AsyncClient, method: str, path: str, token: str,
                    params: dict | None = None) -> httpx.Response:
        url = self.state.settings.jellyfin_internal_url.rstrip("/") + path
        try:
            return await client.request(method, url, headers=_headers(token), params=params)
        except httpx.HTTPError as exc:
            raise _Down(type(exc).__name__) from None

    async def _keys(self, client, token: str) -> tuple[int, list[dict]]:
        r = await self._call(client, "GET", "/Auth/Keys", token)
        if r.status_code != 200:
            return r.status_code, []
        try:
            body = r.json()
        except ValueError:
            raise _Down("not JSON") from None
        items = body.get("Items") if isinstance(body, dict) else None
        return 200, [k for k in (items or []) if isinstance(k, dict)]

    # ----------------------------------------------------------------- check
    async def check(self, *, switch: bool = True) -> dict:
        """Find out what the saved credential is; switch a sign-in token for a real key."""
        async with self._lock:
            self.jellyfin_down = False
            s = self.state.settings
            token = str(s.jellyfin_api_key or "")
            if not (s.jellyfin_internal_url and token):
                return self._set("unknown")
            try:
                async with httpx.AsyncClient(transport=TRANSPORT, timeout=TIMEOUT, follow_redirects=False) as c:
                    status, keys = await self._keys(c, token)
                    if status == 200 and any(str(k.get("AccessToken") or "") == token for k in keys):
                        await self._settle_logout(c)
                        if self.status in ("switched", "left_alone"):
                            return self.view()          # keep saying what just happened
                        return self._set("api_key")
                    if status == 403:                   # a user sign-in without admin rights
                        return self._set("sign_in", "not_admin", NOT_ADMIN)
                    if status != 200:                   # 401: the key is wrong (Test connection says so)
                        return self._set("unknown")
                    if not switch:
                        return self._set("sign_in", "failed", FAILED)
                    return await self._switch(c, token, keys)
            except _Down as exc:
                self.jellyfin_down = True
                log.info("Couldn't check Marquee's Jellyfin key just now (%s); trying again later.", exc)
                return self.view() if self.kind != "unknown" else self._set("unknown")

    async def _switch(self, c, old: str, keys_before: list[dict]) -> dict:
        before = {str(k.get("AccessToken") or "") for k in keys_before}
        # 1. make a key, and read the new one back
        r = await self._call(c, "POST", "/Auth/Keys", old, params={"app": APP_NAME})
        if r.status_code >= 300:
            return self._fail(f"making a key answered {r.status_code}")
        status, after = await self._keys(c, old)
        new = sorted((k for k in after if k.get("AppName") == APP_NAME
                      and str(k.get("AccessToken") or "") not in before | {""}),
                     key=lambda k: str(k.get("DateCreated") or ""))
        if status != 200 or not new:
            return self._fail("the new key wasn't listed")
        key = str(new[-1]["AccessToken"])
        # 2. check it works
        for path in ("/System/Info", "/Sessions"):
            r = await self._call(c, "GET", path, key)
            if r.status_code != 200:
                return self._fail(f"the new key got {r.status_code} from {path}")
        # Whose sign-in is the old token? Only Marquee's own is signed out.
        ours = await self._is_marquees(c, key, old)
        # 3. save it: from here on Marquee uses the key (the client and the live socket reconnect)
        s = self.state.settings
        await self.state.save_settings(s.model_copy(update={"jellyfin_api_key": key}))
        # 4. only now, sign the old token out
        if not ours:
            log.info("Marquee switched to its own Jellyfin API key; the sign-in it used before "
                     "isn't Marquee's, so it was left signed in.")
            return self._set("api_key", "left_alone", LEFT_ALONE)
        await self._save_meta(pending_logout=old)      # owed until Jellyfin confirms
        await self._settle_logout(c)
        log.info("Marquee switched to its own Jellyfin API key and signed its old sign-in out.")
        return self._set("api_key", "switched", SWITCHED)

    def _fail(self, why: str) -> dict:
        log.warning("Marquee couldn't switch to its own Jellyfin API key (%s). It keeps the sign-in it "
                    "has and tries again at the next start.", why)
        return self._set("sign_in", "failed", FAILED)

    async def _is_marquees(self, c, key: str, old: str) -> bool:
        """Is the old token's Devices row Marquee's own? Unknown counts as no: leave it alone.

        Jellyfin 12.4 never shows a row's token (DeviceManager.cs:256-267), so the row is found the
        way the token marks it: every request with a sign-in token writes the header's device name
        and version onto that token's row (AuthorizationContext.cs:163, 176), while the row's app
        name stays what the sign-in said (Device.cs:24). So: the token's user (GET /Users/Me),
        then that user's rows named like Marquee's header at this version. It's Marquee's only if
        every such row was made by a Marquee sign-in."""
        from .. import __version__

        try:
            me = await self._call(c, "GET", "/Users/Me", old)
            user = me.json() if me.status_code == 200 else None
            r = await self._call(c, "GET", "/Devices", key)
            items = (r.json() or {}).get("Items") if r.status_code == 200 else None
        except (_Down, ValueError, AttributeError):
            return False
        uid = str((user or {}).get("Id") or "")
        if not uid:
            return False
        rows = [d for d in items or [] if isinstance(d, dict)
                and str(d.get("LastUserId") or "") == uid
                and str(d.get("Name") or "") == DEVICE_NAME
                and str(d.get("AppVersion") or "") == __version__]
        return bool(rows) and all(str(d.get("AppName") or "").strip().lower().startswith("marquee")
                                  for d in rows)

    # ------------------------------------------------------- the old sign-in
    async def _meta(self) -> dict:
        raw = await self.state.db.get_meta(META_KEY)
        return dict(raw) if isinstance(raw, dict) else {}

    async def _save_meta(self, **changes) -> None:
        meta = {**(await self._meta()), **changes}
        meta = {k: v for k, v in meta.items() if v}
        await self.state.db.set_meta(META_KEY, meta)

    async def _settle_logout(self, c) -> None:
        """Sign out an old sign-in still owed (the switch saved the key, the sign-out didn't land)."""
        old = str((await self._meta()).get("pending_logout") or "")
        if not old:
            return
        try:
            r = await self._call(c, "POST", "/Sessions/Logout", old)
        except _Down:
            return                                       # next start
        if r.status_code < 300 or r.status_code == 401:  # done, or already gone
            await self._save_meta(pending_logout="")


def get(state) -> Credential:
    cred = getattr(state, "jellyfin_credential", None)
    if cred is None:
        cred = Credential(state)
        state.jellyfin_credential = cred
    return cred


START_DELAYS = (5.0, 60.0, 300.0, 900.0)   # Jellyfin often comes up after Marquee does


async def check_soon(state, delays: tuple[float, ...] = (0.0,)) -> None:
    """For start-up and after a save: check, and again later while Jellyfin doesn't answer.
    Never raises."""
    for delay in delays:
        if delay:
            await asyncio.sleep(delay)
        try:
            cred = get(state)
            await cred.check()
        except Exception:  # noqa: BLE001
            log.warning("Checking Marquee's Jellyfin key failed", exc_info=True)
            return
        if not cred.jellyfin_down:
            return


__all__: list[Any] = ["Credential", "get", "check_soon"]
