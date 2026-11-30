"""Outbound webhook engine (Jellystat parity).

Fires HTTP POSTs to user-configured URLs on playback/library events, or on a
cron schedule. Discord webhook URLs get rich embeds; any other URL gets a JSON
body (a ``payload`` template with ``{{tokens}}`` substituted, or the raw event
data). This is SEPARATE from the Discord bot — the bot stays connected with its
Developer-Portal token and posts panels; webhooks are extra outbound plumbing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from .state import AppState

log = logging.getLogger("marquee.webhooks")

EVENT_TYPES = ("playback_started", "playback_ended", "media_recently_added", "storage_alert", "arr_arrival")
# arr_arrival: "New on the server" from Sonarr/Radarr (app/arr). A webhook's ``filters``
# ({"source": "sonarr" | "radarr" | "", "tags": [...]}) picks which ones it takes.
_DISCORD_RE = re.compile(r"discord(?:app)?\.com/api/webhooks/", re.I)
# Every Discord webhook post reads as Marquee: its name and its avatar (a public file in the repo).
AVATAR_URL = "https://raw.githubusercontent.com/DesyncStudios/Marquee/main/branding/png/avatar-1024.png"
TRANSPORT = None   # tests swap in an httpx.MockTransport for the Discord lookup


def is_discord(url: str) -> bool:
    return bool(_DISCORD_RE.search(url or ""))


def url_hint(url: str) -> str:
    """A Discord webhook address with everything after the host hidden: "discord.com/api/webhooks/••••"."""
    m = re.search(r"(discord(?:app)?\.com/api/webhooks/)\d+", url or "", re.I)
    return f"{m.group(1)}••••" if m else ""


def _scrub(text: str, url: str) -> str:
    """An error message with the webhook's address (and its token) taken out."""
    text = str(text or "")
    if url:
        text = text.replace(url, "<webhook address>")
        tail = url.rstrip("/").rsplit("/", 1)[-1]
        if len(tail) > 16:
            text = text.replace(tail, "••••")
    return text
_TOKEN_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")

# Discord embed accent colours per event.
_COLORS = {"playback_started": 0x00A4DC, "playback_ended": 0xAA5CC3,
           "media_recently_added": 0x3CE0A0, "scheduled": 0x5865F2}
# storage_alert colours follow the alert's severity
_SEV_COLORS = {"ok": 0x22C55E, "info": 0x38BDF8, "warn": 0xF59E0B, "crit": 0xEF4444}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dig(ctx: dict, path: str):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def render_template(obj, ctx: dict):
    """Recursively substitute {{token}} (dot notation) in a JSON template."""
    if isinstance(obj, str):
        def repl(m):
            v = _dig(ctx, m.group(1))
            return v if isinstance(v, str) else json.dumps(v) if v not in ("", None) else ""
        return _TOKEN_RE.sub(repl, obj)
    if isinstance(obj, list):
        return [render_template(x, ctx) for x in obj]
    if isinstance(obj, dict):
        return {k: render_template(v, ctx) for k, v in obj.items()}
    return obj


def _cron_field_matches(field: str, value: int, lo: int, hi: int) -> bool:
    field = field.strip()
    if field == "*":
        return True
    for part in field.split(","):
        part = part.strip()
        step = 1
        if "/" in part:
            rng, step_s = part.split("/", 1)
            step = int(step_s)
        else:
            rng = part
        if rng == "*":
            start, end = lo, hi
        elif "-" in rng:
            a, b = rng.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = end = int(rng)
        if start <= value <= end and (value - start) % step == 0:
            return True
    return False


def cron_matches(expr: str, dt: datetime) -> bool:
    """Minimal 5-field cron matcher: minute hour dom month dow (0/7=Sun)."""
    try:
        m, h, dom, mon, dow = expr.split()
    except (ValueError, AttributeError):
        return False
    wd = (dt.weekday() + 1) % 7  # Mon=0..Sun=6  ->  Sun=0..Sat=6
    return (
        _cron_field_matches(m, dt.minute, 0, 59)
        and _cron_field_matches(h, dt.hour, 0, 23)
        and _cron_field_matches(dom, dt.day, 1, 31)
        and _cron_field_matches(mon, dt.month, 1, 12)
        and (_cron_field_matches(dow, wd, 0, 6) or _cron_field_matches(dow, 7 if wd == 0 else wd, 0, 7))
    )


def filter_matches(wh: dict, event_type: str, data: dict) -> bool:
    """Does this webhook take this event? Only arr_arrival has filters: a source ("" = both)
    and tag labels (none = every tag; else at least one in common, any case)."""
    if event_type != "arr_arrival":
        return True
    f = wh.get("filters") if isinstance(wh.get("filters"), dict) else {}
    source = str(f.get("source") or "").lower()
    if source and source != str(data.get("source") or "").lower():
        return False
    want = {str(t).strip().lower() for t in f.get("tags") or [] if str(t).strip()}
    have = {str(t).strip().lower() for t in data.get("tags") or []}
    return not want or bool(want & have)


class WebhookManager:
    def __init__(self, app: "AppState") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._recent_seen: set[str] = set()
        self._recent_primed = False
        self._where: dict[int, dict] = {}   # webhook id -> its Discord channel and server (no address)
        self._client = httpx.AsyncClient(
            timeout=12,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            follow_redirects=True,
        )

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-webhooks")
            log.info("Webhook manager started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._client.aclose()

    # -------------------------------------------------------------- events
    async def dispatch_event(self, event_type: str, data: dict) -> None:
        try:
            hooks = await self.app.db.list_webhooks_for("event", event_type)
        except Exception:
            log.exception("Could not load webhooks for %s", event_type)
            return
        for wh in hooks:
            if not filter_matches(wh, event_type, data):
                continue
            self.app.spawn(self._deliver(wh, event_type, data), "marquee-webhook")

    async def test(self, wid: int) -> dict:
        wh = await self.app.db.get_webhook(wid)
        if not wh:
            return {"ok": False, "error": "not found"}
        sample = {
            "user": "Test User", "user_id": "test", "item": "Test Movie (2026)",
            "item_id": "test", "item_type": "Movie", "series": "", "display_title": "Test Movie (2026)",
            "client": "Marquee", "device": "Test", "library": "Movies", "poster": "", "link": "",
            "year": 2026, "added": _now_iso(),
        }
        ev = wh.get("event_type") or "playback_started"
        if ev == "arr_arrival":
            from .arr.embed import SAMPLE

            sample = dict(SAMPLE)
        return await self._deliver(wh, ev if wh.get("trigger_type") == "event" else "scheduled", sample, test=True)

    async def discord_info(self, wid: int) -> dict:
        """Which Discord channel and server a webhook posts to, for the console: GET on the webhook
        (Discord gives its name and the channel and server ids), names filled in by the bot when
        it's in that server. Never the address."""
        wh = await self.app.db.get_webhook(wid)
        if not wh:
            return {"ok": False, "error": "That webhook isn't there any more."}
        url = wh.get("url") or ""
        if not is_discord(url):
            return {"ok": False, "error": "That webhook doesn't post to Discord."}
        try:
            async with httpx.AsyncClient(transport=TRANSPORT, timeout=10) as c:
                r = await c.get(url)
        except httpx.HTTPError:
            return {"ok": False, "error": "Discord didn't answer just now. Try again in a moment."}
        if r.status_code in (401, 404):
            return {"ok": False, "error": "Discord says that webhook doesn't exist any more."}
        if r.status_code != 200:
            return {"ok": False, "error": f"Discord answered with error {r.status_code}."}
        try:
            d = r.json()
        except ValueError:
            return {"ok": False, "error": "Discord sent an answer Marquee couldn't read."}
        channel_id, guild_id = str(d.get("channel_id") or ""), str(d.get("guild_id") or "")
        channel = server = ""
        bot = getattr(self.app, "bot", None)
        if bot is not None and bot.is_ready():
            ch = bot.get_channel(int(channel_id)) if channel_id.isdigit() else None
            g = bot.get_guild(int(guild_id)) if guild_id.isdigit() else None
            channel = f"#{ch.name}" if ch is not None else ""
            server = g.name if g is not None else ""
        info = {"ok": True, "name": str(d.get("name") or ""), "channel": channel, "server": server,
                "channel_id": channel_id, "server_id": guild_id}
        self._where[int(wid)] = {k: info[k] for k in ("name", "channel", "server")}
        return info

    def where(self, wid: int) -> dict | None:
        """The Discord channel and server last looked up for this webhook, or None."""
        return self._where.get(int(wid))

    def forget_where(self, wid: int) -> None:
        self._where.pop(int(wid), None)

    # ------------------------------------------------------------- delivery
    async def _deliver(self, wh: dict, event_type: str, data: dict, test: bool = False) -> dict:
        ctx = {**data, "event": event_type, "triggeredAt": _now_iso(), "test": test}
        url = wh.get("url") or ""
        method = (wh.get("method") or "POST").upper()
        headers = {"Content-Type": "application/json"}
        if isinstance(wh.get("headers"), dict):
            headers.update({str(k): str(v) for k, v in wh["headers"].items()})

        if _DISCORD_RE.search(url):
            body = self._discord_body(event_type, ctx)
            body.setdefault("username", "Marquee")
            body.setdefault("avatar_url", AVATAR_URL)
        elif wh.get("payload"):
            body = render_template(wh["payload"], ctx)
        else:
            body = ctx

        attempts = (int(wh.get("max_retries") or 3) + 1) if wh.get("retry_on_failure") else 1
        last_err = ""
        for i in range(attempts):
            try:
                r = await self._client.request(method, url, json=body, headers=headers)
                if r.status_code < 300:
                    await self.app.db.mark_webhook_triggered(wh["id"])
                    return {"ok": True, "status": r.status_code}
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
            except Exception as exc:  # noqa: BLE001
                last_err = f"{type(exc).__name__}: {exc}"
            last_err = _scrub(last_err, url)           # the address is a secret: never in a log line
            if i + 1 < attempts:
                await asyncio.sleep(2 * (i + 1))
        log.warning("Webhook '%s' failed: %s", wh.get("name"), last_err)
        return {"ok": False, "error": last_err}

    def _discord_body(self, event_type: str, ctx: dict) -> dict:
        color = _COLORS.get(event_type, _COLORS["scheduled"])
        title = ctx.get("display_title") or ctx.get("item") or "Marquee"
        if event_type == "arr_arrival":
            from .arr.embed import discord_body

            return discord_body(ctx)
        if event_type == "storage_alert":
            embed = {"title": ctx.get("title") or "Drive health", "description": ctx.get("text") or "",
                     "color": _SEV_COLORS.get(ctx.get("severity"), _COLORS["scheduled"]),
                     "footer": {"text": "Marquee · drive health"}, "timestamp": ctx.get("triggeredAt")}
            if ctx.get("summary_line"):
                embed["fields"] = [{"name": "Now", "value": str(ctx["summary_line"])[:1024], "inline": False}]
            return {"username": "Marquee", "embeds": [embed]}
        if event_type == "playback_started":
            desc = f"**{ctx.get('user','Someone')}** started watching on {ctx.get('client','a client')}"
        elif event_type == "playback_ended":
            desc = f"**{ctx.get('user','Someone')}** finished watching"
        elif event_type == "media_recently_added":
            lib = ctx.get("library") or ctx.get("item_type") or "the library"
            desc = f"New in **{lib}**"
        else:
            return self._discord_summary(ctx)
        embed = {"title": title, "description": desc, "color": color, "footer": {"text": "Marquee"},
                 "timestamp": ctx.get("triggeredAt")}
        poster = ctx.get("poster")
        if poster:
            embed["thumbnail" if event_type != "media_recently_added" else "image"] = {"url": poster}
        if ctx.get("link"):
            embed["url"] = ctx["link"]
        return {"username": "Marquee", "embeds": [embed]}

    def _discord_summary(self, ctx: dict) -> dict:
        s = ctx.get("summary") or {}
        fields = []
        for label, key in (("Top movies", "movies"), ("Top series", "series"), ("Top users", "users")):
            rows = s.get(key) or []
            if rows:
                fields.append({"name": label, "value": "\n".join(rows[:5]) or "—", "inline": True})
        embed = {"title": "Marquee report", "color": _COLORS["scheduled"],
                 "description": s.get("headline", ""), "fields": fields,
                 "footer": {"text": "Marquee"}, "timestamp": ctx.get("triggeredAt")}
        return {"username": "Marquee", "content": "**Marquee report**", "embeds": [embed]}

    # -------------------------------------------------------- scheduled loop
    async def _run(self) -> None:
        await self._prime_recent()
        while True:
            try:
                await self._minute_tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Webhook minute tick failed")
            # sleep to the top of the next minute
            now = datetime.now(timezone.utc)
            await asyncio.sleep(max(5, 60 - now.second))

    async def _minute_tick(self) -> None:
        # Cron schedules are written in local time ("0 9 * * 1" = Monday 9 am),
        # so match them in Settings → tz, not UTC.
        from .web.api import local_tz

        now = datetime.now(local_tz(self.app.settings)).replace(second=0, microsecond=0)
        # scheduled (cron) webhooks
        for wh in await self.app.db.list_webhooks_for("scheduled"):
            if wh.get("schedule") and cron_matches(wh["schedule"], now):
                summary = await self._build_summary()
                self.app.spawn(self._deliver(wh, "scheduled", {"summary": summary}), "marquee-webhook")
        # recently-added watcher (every ~5 minutes)
        if now.minute % 5 == 0:
            await self._check_recently_added()

    async def _prime_recent(self) -> None:
        """Seed the recently-added set so we don't fire for the whole backlog."""
        jf = self.app.jellyfin
        if jf is None:
            return
        try:
            for it in await jf.get_recently_added(20):
                if it.get("id") or it.get("item_id"):
                    self._recent_seen.add(it.get("id") or it.get("item_id"))
        except Exception:
            pass
        self._recent_primed = True

    async def _check_recently_added(self) -> None:
        jf = self.app.jellyfin
        if jf is None:
            return
        if not any(wh for wh in await self.app.db.list_webhooks_for("event", "media_recently_added")):
            return
        try:
            items = await jf.get_recently_added(20)
        except Exception:
            return
        if not self._recent_primed:
            self._recent_seen = {i.get("id") or i.get("item_id") for i in items if (i.get("id") or i.get("item_id"))}
            self._recent_primed = True
            return
        for it in items:
            iid = it.get("id") or it.get("item_id")
            if not iid or iid in self._recent_seen:
                continue
            self._recent_seen.add(iid)
            await self.dispatch_event("media_recently_added", {
                "item": it.get("name") or it.get("item"), "item_id": iid,
                "item_type": it.get("type") or it.get("item_type") or "",
                "series": it.get("series") or "", "year": it.get("year") or "",
                "library": it.get("library") or it.get("type") or "",
                "poster": it.get("poster") or "", "added": it.get("added") or _now_iso(),
                "display_title": it.get("name") or it.get("item") or "",
            })

    async def _build_summary(self, days: int = 30) -> dict:
        from datetime import timedelta
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        db = self.app.db
        try:
            movies = await db.top_movies(since, 5)
            series = await db.top_series(since, 5)
            users = await db.top_users(since, 5)
        except Exception:
            movies = series = users = []
        return {
            "headline": f"Last {days} days",
            "movies": [f"**{m['title']}** — {m['plays']}×" for m in movies],
            "series": [f"**{s['title']}** — {s['plays']}×" for s in series],
            "users": [f"**{u.get('user_name','?')}** — {u['plays']}×" for u in users],
        }
