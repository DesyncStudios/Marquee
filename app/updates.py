"""Update notices (1.0.2): is there a newer Marquee than the one this server runs?

- Once at start (after a short wait, so starting is never slowed) and then once a day, the server
  asks GitHub for the latest release of DesyncStudios/Marquee: one plain GET to
  ``api.github.com/repos/DesyncStudios/Marquee/releases/latest`` with a timeout. Nothing else goes
  with it: the User-Agent is just "Marquee" (GitHub's API needs one), with no version, server id,
  address or cookie. If GitHub didn't answer, it tries again an hour later.
- Settings, ``update_check`` (on by default), turns it off. Off means Marquee never asks.
- In the desktop app the Windows app checks for and installs updates itself (Settings, Updates),
  so the server there doesn't ask too: ``/api/updates`` says ``managed_by: "app"``.
- The server can't update itself. It has no Docker socket, and that's on purpose: access to
  docker.sock is control of the whole host. The answer carries steps to copy instead. Every
  install file uses the ``:latest`` image, so the steps never name a version.
- Kept in memory only: nothing is written to the database.

The contract is ``docs/setup-api.md#update-notices``.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Callable

import httpx

from . import __version__

log = logging.getLogger("marquee.updates")

REPO = "DesyncStudios/Marquee"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
IMAGE = "ghcr.io/desyncstudios/marquee"
HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
           "User-Agent": "Marquee"}
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
FIRST_CHECK_DELAY = 30          # seconds after start
CHECK_EVERY = 24 * 3600
RETRY_EVERY = 3600              # after GitHub didn't answer
TICK = 60                       # how often the loop looks at the setting and the clock
MANUAL_EVERY = 60               # "Check now" at most once a minute
NOTES_MAX = 1200                # characters of release notes kept

TRANSPORT = None                # tests swap in an httpx.MockTransport

# A pre-release comes before its release: 1.1.0.dev1 < 1.1.0a1 < 1.1.0b1 < 1.1.0rc1 < 1.1.0.
# Both spellings count: Python's ("1.1.0b1") and the dashed one ("1.1.0-beta.1"). The same rules
# as the Windows app's (desktop/updates.py compare()), so the two never disagree.
_VERSION = re.compile(r"^\s*v?(\d+(?:\.\d+)*)(?:[-._]?(dev|alpha|a|beta|b|preview|pre|rc|c)[-._]?(\d*))?", re.I)
_PRE_RANK = {"dev": 0, "alpha": 1, "a": 1, "beta": 2, "b": 2, "preview": 3, "pre": 3, "rc": 3, "c": 3}
_FINAL = 4
_TAG = re.compile(r"^v?(\d+(?:\.\d+){1,3}(?:[-.]?[A-Za-z]+[-.]?\d*)?)$")   # what can go in an image tag


def _version_key(v: str) -> tuple[list[int], int, int]:
    m = _VERSION.match(v or "")
    if not m:
        nums = [int(re.sub(r"\D", "", p) or 0) for p in (v or "").split(".")]
        return nums, _FINAL, 0
    nums = [int(p) for p in m.group(1).split(".")]
    if not m.group(2):
        return nums, _FINAL, 0
    return nums, _PRE_RANK[m.group(2).lower()], int(m.group(3) or 0)


def compare(a: str, b: str) -> int:
    """1 if a is newer than b, -1 if older, 0 if the same: '1.1.0' > '1.1.0b1' > '1.0.1'."""
    (x, xr, xn), (y, yr, yn) = _version_key(a), _version_key(b)
    n = max(len(x), len(y))
    x, y = x + [0] * (n - len(x)), y + [0] * (n - len(y))
    ka, kb = (x, xr, xn), (y, yr, yn)
    return (ka > kb) - (ka < kb)


def short_notes(body: str) -> str:
    """The release notes as short markdown: HTML comments dropped, cut at a line near NOTES_MAX."""
    text = re.sub(r"<!--.*?-->", "", str(body or ""), flags=re.S).replace("\r\n", "\n").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) <= NOTES_MAX:
        return text
    cut = text[:NOTES_MAX]
    nl = cut.rfind("\n")
    if nl > NOTES_MAX // 2:
        cut = cut[:nl]
    return cut.rstrip() + "\n\n…"


def read_release(rel: dict) -> dict | None:
    """What a GitHub release says, or None for a draft, a pre-release or a tag we can't read."""
    if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
        return None
    m = _TAG.match(str(rel.get("tag_name") or "").strip())
    if not m:
        return None
    version = m.group(1)
    page = str(rel.get("html_url") or "")
    if not page.lower().startswith(f"https://github.com/{REPO}/".lower()):
        page = RELEASES_URL
    return {"latest": version, "notes": short_notes(rel.get("body") or ""), "release_url": page,
            "published_at": str(rel.get("published_at") or "") or None}


LATEST_IMAGE = f"{IMAGE}:latest"


def steps() -> list[dict]:
    """How to update, ready to copy, with no version to type: every install uses ``:latest``.
    Marquee can't do it itself (no Docker socket, on purpose)."""
    return [
        {"id": "portainer", "title": "Portainer",
         "text": "Stacks, your Marquee stack, Update the stack with Re-pull image turned on. Its image line stays:",
         "path": ["Stacks", "your Marquee stack", "Update the stack", "Re-pull image: on"],
         "copy": f"image: {LATEST_IMAGE}"},
        {"id": "compose", "title": "Docker Compose",
         "text": "In the folder with your docker-compose.yml:",
         "copy": "docker compose pull && docker compose up -d"},
        {"id": "unraid", "title": "Unraid",
         "text": "Docker tab, Check for Updates, then apply update on Marquee.", "copy": ""},
        {"id": "pinned", "title": "Pinned to a version?",
         "text": "If your image line names a version, change it to :latest once.", "copy": ""},
    ]


NO_SELF_UPDATE = ("Marquee can't update itself: it has no access to Docker (no docker.sock), on purpose. "
                  "Copy one of these steps instead.")
APP_MANAGED = "The Windows app updates Marquee itself: open Settings, Updates in the app."


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if dt else None


class UpdateChecker:
    def __init__(self, state, now: Callable[[], datetime] = _utc_now, current: str = __version__) -> None:
        self.state = state
        self.now = now
        self.current = current
        self.found: dict | None = None          # read_release() of the last good answer
        self.error = ""
        self.checked_at: datetime | None = None  # the last good answer
        self.tried_at: datetime | None = None    # the last attempt, good or not
        self._told: str = ""                     # the newer version already logged
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-updates")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        await asyncio.sleep(FIRST_CHECK_DELAY)
        while True:
            try:
                if self.due():
                    await self.check()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must keep going
                log.exception("Update check failed")
            await asyncio.sleep(TICK)

    # --------------------------------------------------------------- checking
    @property
    def managed_by(self) -> str:
        return "app" if self.state.desktop else "server"

    def enabled(self) -> bool:
        return bool(getattr(self.state.settings, "update_check", True)) and self.managed_by == "server"

    def due(self) -> bool:
        if not self.enabled():
            return False
        if self.tried_at is None:
            return True
        wait = RETRY_EVERY if self.error else CHECK_EVERY
        return (self.now() - self.tried_at).total_seconds() >= wait

    async def check(self, manual: bool = False) -> dict:
        """Ask GitHub now (when the setting is on). A manual check runs at most once a minute."""
        async with self._lock:
            if not self.enabled():
                return self.view()
            if manual and self.tried_at and (self.now() - self.tried_at).total_seconds() < MANUAL_EVERY:
                return self.view()
            self.tried_at = self.now()
            found, error = await self._fetch()
            if error:
                if error != self.error:
                    log.info("Update check: %s", error)
                self.error = error
                return self.view()
            self.error = ""
            self.found, self.checked_at = found, self.now()
            latest = (found or {}).get("latest") or ""
            if latest and compare(latest, self.current) > 0 and latest != self._told:
                self._told = latest
                log.info("A newer Marquee is out: %s (this server runs %s).", latest, self.current)
            return self.view()

    async def _fetch(self) -> tuple[dict | None, str]:
        try:
            async with httpx.AsyncClient(transport=TRANSPORT, timeout=TIMEOUT, follow_redirects=True) as c:
                r = await c.get(LATEST_URL, headers=HEADERS)
        except httpx.HTTPError:
            return None, "Couldn't reach GitHub. Marquee tries again in an hour."
        if r.status_code == 404:
            return None, ""                     # no release published yet
        if r.status_code in (403, 429):
            return None, "GitHub is limiting checks from this network right now. Marquee tries again in an hour."
        if r.status_code != 200:
            return None, "GitHub didn't answer the update check properly. Marquee tries again in an hour."
        try:
            rel = r.json()
        except ValueError:
            return None, "GitHub sent something unexpected. Marquee tries again in an hour."
        return read_release(rel), ""

    # ------------------------------------------------------------------ view
    def view(self) -> dict:
        out = {"current": self.current, "managed_by": self.managed_by,
               "enabled": bool(getattr(self.state.settings, "update_check", True)),
               "latest": None, "newer": False, "notes": "", "release_url": RELEASES_URL,
               "published_at": None, "image": "", "checked_at": None, "error": "",
               "can_self_update": False, "steps": [], "how": ""}
        if self.managed_by == "app":
            out["how"] = APP_MANAGED
            return out
        if not out["enabled"]:
            return out
        out["checked_at"], out["error"] = _iso(self.checked_at), self.error
        f = self.found
        if f:
            out.update(latest=f["latest"], notes=f["notes"], release_url=f["release_url"],
                       published_at=f["published_at"], image=f"{IMAGE}:{f['latest']}")
            out["newer"] = compare(f["latest"], self.current) > 0
            if out["newer"]:
                out["steps"], out["how"] = steps(), NO_SELF_UPDATE
        return out


def get(state) -> UpdateChecker:
    u = getattr(state, "updates", None)
    if u is None:
        u = UpdateChecker(state)
        state.updates = u
    return u
