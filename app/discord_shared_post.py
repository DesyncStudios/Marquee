"""What the shared Marquee bot posts, and its answers to slash commands and buttons.

**The look.** Each item uses the person's own design if they chose one on the
Discord page ("Change how it looks" opens the designer), otherwise Marquee's
built-in design. Rendering goes through the same code the own bot uses, so a
design looks the same either way.

**When.** The relay runs on Cloudflare's free plan, so in shared mode Marquee
**pushes only when something real changes** (the shared-bot protocol's section 7).
Each message has a *signature* made from the real state behind it:

* **Now playing:** which item is playing, paused or not, when it ends, and how
  it's being played.
* **Server health:** streams, the verdict, library counts, plays, drive state
  and storage per volume.
* **Nobody watching:** the last thing watched.

Plus the design itself. Only a new signature re-renders and pushes; an
identical render is skipped too. So whatever ticks in a design (a progress bar,
a position, a drive temperature, the embed's own timestamp) is frozen at the
last real change instead of being pushed every few seconds. For a live "ends
in", designs use ``{{np.ends_in}}``, a Discord timestamp that Discord keeps
current by itself. The moving play-head picture becomes the plain backdrop.

Server health is pushed at most every 5 minutes. Storage is a heads-up message
when a drive needs attention. Nothing is ever sent on a timer.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import re
import time
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from .discord_relay import RelayClient, RelayError, RelayLost
from .discord_shared import DESIGN_TYPES, RelayDown, SharedDiscord, _now, clear_through

if TYPE_CHECKING:
    from .state import AppState

log = logging.getLogger("marquee.discord_shared")

CHECK_SECONDS = 15        # how often Marquee looks for a change (locally: nothing is sent unless it changed)
DEBOUNCE = 2.0            # after a change, wait this long for more (play, pause and seek come in bursts)
EDIT_MARGIN = 0.25        # a little over the relay's minimum, so no update ever has to wait there
HEALTH_MIN_GAP = 300      # Server health: at most every 5 minutes
END_SLACK = 90            # an end time this close to the last one is the same (clock drift, not a skip)
MAX_CARDS = 10            # streams shown (the relay allows 25 slots per link)
SLOTS_KEY = "discord_shared_slots"
BACKDROP = "backdrop.jpg"

SIGNAL, IDLE, OK, WARN, CRIT = 0x3FD0FF, 0x868C99, 0x3BE0A1, 0xFFB23F, 0xFF6B7A
ITEM_FOR_TYPE = {"now_playing": "now_playing", "server_status": "server_health", "storage": "storage"}
ITEM_WORDS = {"now_playing": "Now playing", "server_health": "Server health", "storage": "Storage"}
_TEMP = re.compile(r"\s*·\s*\d+°C")
_MD_LINK = re.compile(r"\[([^\]]*)\]\((<?)(https?://[^)\s>]+)(>?)\)")
_RAW_URL = re.compile(r"<?https?://[^\s)>]+>?")
_SEPS = re.compile(r"(?:\s*(?:·|\||•|—|-)\s*){2,}")
_EDGE_SEPS = re.compile(r"^\s*(?:·|\||•|—)\s*|\s*(?:·|\||•|—)\s*$", re.M)
_SPACES = re.compile(r"[ 	]{2,}")
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def _slot(session_id) -> str:
    return ("np:" + re.sub(r"[^A-Za-z0-9:_.-]", "-", str(session_id)))[:100]


def _digest(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _message_hash(message: dict, files: list) -> str:
    """What a message looks like, leaving out the embed's own time (it's "now" at every render)."""
    embeds = [{k: v for k, v in e.items() if k != "timestamp"} for e in message.get("embeds") or []]
    return _digest({"m": {**message, "embeds": embeds}, "f": [(n, hashlib.sha1(b).hexdigest()) for n, b, _ in files]})


def _clip(text, n):
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def alert_message(alert: dict, server_name: str) -> dict:
    """A drive heads-up (Storage), in Marquee's own look: no emoji."""
    sev = alert.get("severity") or "info"
    return {"embeds": [{"author": {"name": "Drive health"}, "title": _clip(alert.get("title") or "Drive health", 256),
                        "description": _clip(alert.get("text") or "", 4000),
                        "color": {"crit": CRIT, "warn": WARN, "ok": OK}.get(sev, SIGNAL),
                        "footer": {"text": _clip(server_name or "Jellyfin", 2048)}}]}


def strip_jellyfin_links(obj, jf, key: str = ""):
    """A preview of what the shared bot posts with the Jellyfin link off: the server's links go
    (title and author links, link buttons, [Jellyfin](...) and bare addresses in text). Pictures stay,
    since a preview may show them; TMDb, IMDb, Trakt and YouTube links stay."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("image", "thumbnail", "icon_url", "top_image", "poster", "backdrop"):
                out[k] = v                                   # pictures: the preview keeps them
            elif k == "url" and isinstance(v, str) and jf.owns_url(v) and key not in ("image", "thumbnail"):
                continue                                     # a link to the server
            else:
                out[k] = strip_jellyfin_links(v, jf, k)
        return out
    if isinstance(obj, list):
        kept = []
        for v in obj:
            if isinstance(v, dict) and isinstance(v.get("url"), str) and jf.owns_url(v["url"]) and (
                    v.get("style") in ("link", 5) or v.get("type") == 2):
                continue                                     # a link button to the server
            kept.append(strip_jellyfin_links(v, jf, key))
        return kept
    if isinstance(obj, str) and "://" in obj:
        out = _MD_LINK.sub(lambda m: "" if jf.owns_url(m.group(3)) else m.group(0), obj)
        out = _RAW_URL.sub(lambda m: "" if jf.owns_url(m.group(0).strip("<>")) else m.group(0), out)
        if out != obj:
            out = _EDGE_SEPS.sub("", _SEPS.sub(" · ", _SPACES.sub(" ", out))).strip()
        return out
    return obj


def _scrub(obj, jf, allow: bool, key: str = ""):
    """Remove any Jellyfin address still left in a message, wherever it sits."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            v2 = _scrub(v, jf, allow, k)
            if v2 is not None:
                out[k] = v2
        return out
    if isinstance(obj, list):
        return [x for x in (_scrub(v, jf, allow, key) for v in obj) if x is not None]
    if isinstance(obj, str) and "://" in obj:
        if jf.owns_url(obj.strip()):
            keep = allow and key == "url" and not obj.strip().startswith("attachment://") and "/Images/" not in obj
            return obj if keep else None
        def cut(m):
            u = m.group(0).strip("<>")
            if not jf.owns_url(u):
                return m.group(0)
            return m.group(0) if (allow and "/Images/" not in u) else ""
        return _RAW_URL.sub(cut, obj)
    return obj


def _reply(text: str) -> dict:
    return {"type": "message", "message": {"content": text}, "ephemeral": True}


# ------------------------------------------------------------- signatures
def np_signature(s: dict, end: int) -> list:
    return [s.get("id"), bool(s.get("is_paused")), 0 if s.get("is_paused") else end, s.get("playback_line"),
            s.get("display_title"), s.get("headline"), s.get("subtitle"), s.get("link"), s.get("poster"),
            s.get("backdrop"), s.get("user")]


def health_signature(ctx: dict) -> list:
    server = ctx.get("server") or {}
    health = ctx.get("health") or {}
    lib = ctx.get("library") or {}
    storage = ctx.get("storage") or {}
    return [server.get("stream_count"), server.get("state"), server.get("verdict"), server.get("sentence"),
            server.get("online"), server.get("version"),
            [lib.get(k) for k in ("movies", "series", "episodes", "songs", "albums")],
            _TEMP.sub("", str(health.get("short") or "")), health.get("status"),
            (ctx.get("stats") or {}).get("plays_30d"),
            [(p.get("label"), int(p.get("percent") or 0)) for p in storage.get("paths") or []]]


# ------------------------------------------------------------------ poster
class SharedPoster:
    def __init__(self, state: "AppState", shared: SharedDiscord, relay: RelayClient) -> None:
        self.state = state
        self.shared = shared
        self.relay = relay
        self.slots: dict[str, dict] = {}       # key -> {"h": message hash, "s": signature hash}
        self._ends: dict[str, int] = {}
        self._health_at = 0.0
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._loaded = False
        self._stale: list[str] = []          # slots the relay has that Marquee no longer wants
        self._sent_at: dict[str, float] = {}     # key -> when its last update went out
        self._not_before: dict[str, float] = {}  # key -> after "rate_limited": not again before this
        self._timer: asyncio.TimerHandle | None = None
        shared.on_change = self.kick
        shared.on_forget = self.forget
        shared.on_clear = self.clear_all
        relay.handler = self.handle
        relay.on_ready = self.on_ready

    @property
    def hashes(self) -> dict:                # what's posted (kept for the tests and the log)
        return {k: v.get("h") for k, v in self.slots.items()}

    async def _load(self) -> None:
        if not self._loaded:
            raw = await self.state.db.get_meta(SLOTS_KEY)
            self.slots = {k: v for k, v in (raw or {}).items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
            self._loaded = True

    async def _save_slots(self) -> None:
        await self.state.db.set_meta(SLOTS_KEY, self.slots)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="marquee-shared-poster")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    def kick(self) -> None:
        """Something changed (a stream, a choice on the Discord page): look now (after the debounce)."""
        self._wake.set()

    def _later(self, delay: float) -> None:
        """Look again in ``delay`` seconds (a message that may not be edited yet, or a slow-down)."""
        loop = asyncio.get_running_loop()
        when = loop.time() + max(0.05, delay)
        if self._timer is not None and not self._timer.cancelled() and loop.time() < self._timer.when() <= when:
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = loop.call_at(when, self.kick)

    def active(self) -> bool:
        m = self.shared.meta
        return (self.shared.mode == "shared" and bool(m.get("setup_done")) and bool(m.get("channel"))
                and self.relay.connected)

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=CHECK_SECONDS)
                await asyncio.sleep(DEBOUNCE)     # gather the rest of a burst, then send the latest once
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            try:
                if self.active():
                    await self.sync()
                elif self.shared.mode == "own" and self.relay.connected and (self.slots or self._stale):
                    await self.clear()            # "Use your own bot instead": take the shared messages down
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad pass must never stop the poster
                log.exception("Shared Discord posting failed")

    async def on_ready(self, ready: dict) -> None:
        """Reconnected: push only what changed while away.

        A message the relay no longer knows (a new link after the bot was added again, or
        a relay that lost its records) would stay in the channel for good, and the next post
        would duplicate it. So Marquee deletes it by its id first; it's the bot's own message.
        """
        await self._load()
        known = {s.get("key") for s in ready.get("slots") or []}
        gone = [k for k in self.slots if k not in known]
        for k in gone:
            old = self.slots.pop(k, None) or {}
            if old.get("m") and old.get("c"):
                try:
                    await self.relay.request("message.delete", channel_id=old["c"], message_id=old["m"])
                except RelayDown:
                    pass                              # already gone, or can't be reached: nothing to undo
        self._stale = [k for k in known if k and k not in self.slots]
        if gone:
            await self._save_slots()
        self.kick()

    def _on(self, key: str) -> bool:
        return any(i["key"] == key and i["on"] for i in self.shared.items())

    async def _mark(self, key: str, error: str = "") -> None:
        items = dict(self.shared.meta.get("items") or {})
        it = dict(items.get(key) or {})
        if error:
            it["last_error"] = error
        else:
            it.update(last_posted=_now(), last_error="")
        items[key] = it
        await self.shared._save(items=items)

    # ------------------------------------------------------------- designs
    async def _design(self, item: str):
        """(spec, fingerprint) for an item: the chosen template, else the built-in design."""
        from .bot.panels import _load_spec

        tid = self.shared.design_of(item)
        kind = DESIGN_TYPES[item]
        tmpl = None
        if tid:
            try:
                tmpl = await self.state.db.get_template(int(tid))
            except Exception:  # noqa: BLE001
                tmpl = None
        spec = await _load_spec(self.state, kind, int(tid) if tmpl else None)
        fp = f"t{tid}:{tmpl.get('updated_at')}" if tmpl else "builtin:1"
        return spec, fp

    async def _message(self, rc: dict, session: dict | None = None) -> tuple[dict, list]:
        """A rendered result as Discord message JSON plus its files, like the own bot posts it."""
        from .bot.assets import prepare_embed_attachments, prepare_top_image
        from .bot.panels import build_view, register_button_actions, to_discord_embed

        seen: set[str] = set()
        dfiles = list(prepare_embed_attachments(self.state, rc["embed"], seen) or [])
        content, top_files = prepare_top_image(self.state, rc.get("top_image"), seen)
        dfiles.extend(top_files or [])
        embed = to_discord_embed(rc["embed"])
        files: list[tuple[str, bytes, str]] = []
        if rc.get("attach_nowplaying"):
            # The play-head picture moves; in shared mode it's the plain backdrop instead.
            img = await self._backdrop(session or {})
            if img:
                files.append((BACKDROP, img, "image/jpeg"))
                embed.set_image(url="attachment://" + BACKDROP)
            else:
                embed.set_image(url=None)
        if rc.get("attach_storage"):
            from .render.storage_image import render_storage_image

            sr = rc.get("storage_render") or {}
            png = await asyncio.to_thread(render_storage_image, sr.get("storage"), sr.get("opts") or {})
            if png:
                files.append(("storage.png", png, "image/png"))
            else:
                embed.set_image(url=None)
        for f in dfiles:
            f.fp.seek(0)
            files.append((f.filename, f.fp.read(), mimetypes.guess_type(f.filename)[0] or "application/octet-stream"))
        message: dict = {"embeds": [embed.to_dict()]}
        if content:
            message["content"] = content
        buttons = rc.get("buttons") or []
        view = build_view(buttons)
        if view is not None:
            message["components"] = view.to_components()
            replies = [b for b in buttons if b.get("custom_id")]   # link buttons need nothing stored
            if replies:
                await register_button_actions(self.state, replies)
        return await self.private(message, files)

    # ------------------------------------------------------------- privacy
    def _jf(self):
        jf = getattr(self.state, "jellyfin", None)
        return jf if (jf is not None and hasattr(jf, "owns_url")) else None

    async def private(self, message: dict, files: list) -> tuple[dict, list]:
        """Keep the Jellyfin server's address out of a shared-mode message.

        * Pictures it serves (posters, backdrops, avatars, icons) go as attached files instead.
        * Its link ("Open in Jellyfin", the title link, [Jellyfin] in text) is left out unless the
          person turned it on in Advanced.
        * Anything else that still carries its address is removed.
        TMDb, IMDb, Trakt and YouTube links stay.
        """
        jf = self._jf()
        if jf is None:
            return message, files
        allow = self.shared.jellyfin_link
        names: dict[str, str] = {}

        async def as_file(url: str) -> str | None:
            if url in names:
                return names[url]
            got = await jf.fetch_url_bytes(url)
            if not got or len(files) >= 10:
                return None
            data, ctype = got
            name = f"jf{len(names) + 1}.{_EXT.get(ctype, 'jpg')}"
            files.append((name, data, ctype))
            names[url] = "attachment://" + name
            return names[url]

        def text(s):
            if not isinstance(s, str) or "://" not in s:
                return s

            def link(m):
                if not jf.owns_url(m.group(3)):
                    return m.group(0)
                return m.group(0) if allow else ""

            out = _MD_LINK.sub(link, s)
            # a bare address in text never stays; a [label](link) may, when the link is on
            protected = [m.group(0) for m in _MD_LINK.finditer(out)]
            out = _RAW_URL.sub(lambda m: m.group(0) if (not jf.owns_url(m.group(0).strip("<>"))
                                                        or any(m.group(0) in p for p in protected)) else "", out)
            if out != s:
                out = _EDGE_SEPS.sub("", _SEPS.sub(" · ", _SPACES.sub(" ", out))).strip()
            return out

        for e in message.get("embeds") or []:
            for key in ("image", "thumbnail"):
                url = (e.get(key) or {}).get("url") or ""
                if jf.owns_url(url):
                    ref = await as_file(url)
                    if ref:
                        e[key] = {"url": ref}
                    else:
                        e.pop(key, None)
            for part in ("author", "footer"):
                block = e.get(part)
                if not isinstance(block, dict):
                    continue
                icon = block.get("icon_url") or ""
                if jf.owns_url(icon):
                    ref = await as_file(icon)
                    if ref:
                        block["icon_url"] = ref
                    else:
                        block.pop("icon_url", None)
                if jf.owns_url(block.get("url") or "") and not allow:
                    block.pop("url", None)
                for k in ("name", "text"):
                    if k in block:
                        block[k] = text(block[k])
            if jf.owns_url(e.get("url") or "") and not allow:
                e.pop("url", None)
            for k in ("title", "description"):
                if k in e:
                    e[k] = text(e[k])
            for f in e.get("fields") or []:
                f["name"] = text(f.get("name")) or "​"
                f["value"] = text(f.get("value")) or "​"
        if "content" in message:
            message["content"] = text(message["content"])
        rows = []
        for row in message.get("components") or []:
            kept = [c for c in row.get("components") or []
                    if not (jf.owns_url(c.get("url") or "") and not allow)]
            if kept:
                rows.append({**row, "components": kept})
        if "components" in message:
            message["components"] = rows
            if not rows:
                message.pop("components")
        # The last check: no string anywhere still carries the address (bar the link, when it's on).
        return _scrub(message, jf, allow), files

    async def _backdrop(self, s: dict) -> bytes | None:
        jf = getattr(self.state, "jellyfin", None)
        if jf is None or not s.get("_bd_id"):
            return None
        try:
            return await jf.fetch_image_bytes(s["_bd_id"], s.get("_bd_tag"), kind="Backdrop", index=0)
        except Exception:  # noqa: BLE001 - a missing picture never stops a post
            return None

    def _end(self, key: str, s: dict) -> int:
        end = int(s.get("ends_unix") or 0)
        prev = self._ends.get(key)
        if end and prev and abs(end - prev) <= END_SLACK:
            end = prev                        # the same end time, give or take the clock
        if end:
            self._ends[key] = end
        return end

    async def _wanted(self, ctx: dict) -> dict[str, tuple[str, object]]:
        """key -> (signature hash, how to render it). Rendering happens only for a new signature."""
        from .render.embed import np_empty_card, render_embed, render_session_card

        want: dict[str, tuple[str, object]] = {}
        if self._on("now_playing"):
            spec, fp = await self._design("now_playing")
            sessions = (ctx.get("sessions") or [])[:MAX_CARDS]
            if spec.np_layout == "cards":
                for s in sessions:
                    key = _slot(s.get("session_id") or s.get("id"))
                    sig = _digest([fp, np_signature(s, self._end(key, s))])
                    want[key] = (sig, lambda s=s, spec=spec: self._message(render_session_card(spec, ctx, s), s))
                if not sessions:
                    sig = _digest([fp, (ctx.get("last") or {}).get("sentence"), (ctx.get("server") or {}).get("name")])
                    want["np:idle"] = (sig, lambda spec=spec: self._message(np_empty_card(spec, ctx)))
            else:   # one message listing every stream ("fields" or "lines")
                sig = _digest([fp, [np_signature(s, self._end(_slot(s.get("session_id")), s)) for s in sessions],
                               (ctx.get("last") or {}).get("sentence") if not sessions else None])
                want["np:panel"] = (sig, lambda spec=spec: self._message(render_embed(spec, ctx, "now_playing")))
        if self._on("server_health"):
            spec, fp = await self._design("server_health")
            sig = _digest([fp, health_signature(ctx)])
            want["health"] = (sig, lambda spec=spec: self._message(render_embed(spec, ctx, "server_status")))
        return want

    async def sync(self, force: bool = False) -> None:
        from .render.context import build_context

        async with self._lock:
            await self._load()
            channel = (self.shared.meta.get("channel") or {}).get("id")
            if not channel:
                return
            ctx = await build_context(self.state)
            want = await self._wanted(ctx)
            changed = False
            for key, (sig, render) in want.items():
                slot = self.slots.get(key) or {}
                sig = _digest([channel, self.shared.jellyfin_link, sig])
                if not force and slot.get("s") == sig:
                    continue                      # nothing real changed: no render, no push
                if key == "health" and not force and slot and time.monotonic() - self._health_at < HEALTH_MIN_GAP:
                    continue                      # at most every 5 minutes; caught up on a later pass
                gap = self.relay.min_edit_seconds
                wait = max(self._sent_at.get(key, -1e9) + (gap + EDIT_MARGIN if gap else 0.0),
                           self._not_before.get(key, -1e9)) - time.monotonic()
                if wait > 0:                      # too soon for this message: never make the relay hold it
                    self._later(wait)
                    continue
                message, files = await render()
                h = _message_hash(message, files)
                item = "server_health" if key == "health" else "now_playing"
                if not force and slot.get("h") == h:
                    self.slots[key] = {**slot, "h": h, "s": sig}
                    changed = True
                    continue
                before = self._sent_at.get(key)
                try:
                    self._sent_at[key] = time.monotonic()
                    res = await self.relay.panel_update(key, channel, message, files=files or None, force=force)
                except RelayError as exc:
                    if exc.code == "rate_limited":    # too fast: only the latest, after the time it gave
                        if before is None:            # it wasn't an edit, so it doesn't start the gap
                            self._sent_at.pop(key, None)
                        else:
                            self._sent_at[key] = before
                        delay = (exc.retry_after_ms or 10_000) / 1000
                        self._not_before[key] = time.monotonic() + delay
                        self._later(delay)
                        continue
                    await self._mark(item, str(exc))
                    continue
                except RelayLost:
                    self._later(1.0)              # no answer: treat it as lost and send the latest again
                    return
                except RelayDown:
                    return                        # the socket went away: the next connect catches up
                posted = {"m": str(res.get("message_id") or slot.get("m") or ""),
                          "c": str(res.get("channel_id") or channel)} if isinstance(res, dict) else {}
                self.slots[key] = {"h": h, "s": sig, **{k: v for k, v in posted.items() if v}}
                changed = True
                if key == "health":
                    self._health_at = time.monotonic()
                await self._mark(item)
            for key in [k for k in list(self.slots) + list(self._stale) if k not in want]:
                try:
                    await self.relay.panel_remove(key)
                except RelayError:
                    pass
                except RelayDown:
                    return
                self.slots.pop(key, None)
                self._ends.pop(key, None)
                self._sent_at.pop(key, None)
                self._not_before.pop(key, None)
                changed = True
            self._stale = []
            if changed:
                await self._save_slots()

    async def clear(self) -> None:
        async with self._lock:
            for key in list(self.slots) + list(self._stale):
                try:
                    await self.relay.panel_remove(key)
                except RelayError:
                    pass
                except RelayDown:
                    return
                self.slots.pop(key, None)
            self._stale = []
            self._ends = {}
            await self._save_slots()

    async def clear_all(self) -> dict:
        """Delete everything the bot posted for this link (messages.clear), then start from nothing."""
        async with self._lock:
            res = await clear_through(self.relay)
            self.slots, self._stale, self._ends = {}, [], {}
            await self._save_slots()
            return res

    async def forget(self) -> None:
        """Removed from Discord (the relay deleted its messages): start from nothing."""
        self.slots, self._ends, self._stale = {}, {}, []
        await self._save_slots()

    async def alert(self, alert: dict) -> None:
        """A drive needs attention: one heads-up message, when Storage is on."""
        if not (self.active() and self._on("storage")):
            return
        channel = (self.shared.meta.get("channel") or {}).get("id")
        name = (((getattr(self.state, "_ctx_cache", None) or {}).get("server") or {}).get("name")) or "Jellyfin"
        try:
            await self.relay.send(channel, alert_message(alert, name))
        except RelayError as exc:
            await self._mark("storage", str(exc))
            return
        except RelayDown:
            return
        await self._mark("storage")

    # ------------------------------------------------------------ commands
    def _admin(self, user: dict) -> bool:
        ids = [str(i) for i in (getattr(self.state.settings, "authorized_user_ids", None) or [])]
        if ids:
            return str((user or {}).get("id")) in ids
        return bool((user or {}).get("is_admin"))

    async def handle(self, req: dict) -> dict:
        """Answer a slash command or a button press (well inside the relay's 1.8 s when it can)."""
        if req.get("t") == "component":
            return await self._button(str(req.get("custom_id") or ""))
        name = req.get("name")
        if name == "nowplaying":
            return await self._nowplaying_reply()
        if name == "storage":
            return await self._snapshot_reply("storage")
        if name in ("marquee_refresh", "marquee_panel") and not self._admin(req.get("user") or {}):
            return _reply("Only server admins can do that.")
        if name == "marquee_refresh":
            if not self.active():
                return _reply("Marquee isn't set up to post here yet. Finish it on Marquee's Discord page.")
            asyncio.create_task(self.sync(force=True))
            return _reply("Marquee is posting its messages again.")
        if name == "marquee_panel":
            return await self._panel_command(req.get("options") or {}, str(req.get("channel_id") or ""))
        return _reply("Marquee doesn't know that command.")

    async def _nowplaying_reply(self) -> dict:
        from .render.context import build_context
        from .render.embed import np_empty_card, render_session_card

        ctx = await build_context(self.state)
        spec, _fp = await self._design("now_playing")
        sessions = (ctx.get("sessions") or [])[:MAX_CARDS]
        embeds, files = [], []
        for s in sessions or [None]:
            rc = render_session_card(spec, ctx, s) if s else np_empty_card(spec, ctx)
            if rc.get("attach_nowplaying"):          # a quick private snapshot: no picture to fetch
                rc = {**rc, "attach_nowplaying": False, "embed": {**rc["embed"], "image": None}}
            message, fs = await self._message({**rc, "buttons": []}, s)
            embeds.extend(message["embeds"])
            files.extend(fs)
        out = {"type": "message", "message": {"embeds": embeds[:10]}, "ephemeral": True}
        if files:
            out["_files"] = files
        return out

    async def _snapshot_reply(self, kind: str) -> dict:
        from .bot.panels import _load_spec
        from .render.context import build_context
        from .render.embed import render_embed

        ctx = await build_context(self.state)
        spec = await _load_spec(self.state, kind, None)
        message, files = await self._message({**render_embed(spec, ctx, kind), "buttons": []})
        out = {"type": "message", "message": {"embeds": message["embeds"]}, "ephemeral": True}
        if files:
            out["_files"] = files
        return out

    async def _button(self, custom_id: str) -> dict:
        """A designer button with a private reply, answered like the own bot does."""
        from .bot.assets import prepare_embed_attachments
        from .bot.panels import to_discord_embed

        action = await self.state.db.get_button_action(custom_id) if custom_id.startswith("marquee:") else None
        if not action:
            return _reply("That button doesn't do anything any more.")
        embeds, files, seen = [], [], set()
        for raw in (action.get("response_embeds") or [])[:10]:
            for f in prepare_embed_attachments(self.state, raw, seen) or []:
                f.fp.seek(0)
                files.append((f.filename, f.fp.read(), mimetypes.guess_type(f.filename)[0] or "application/octet-stream"))
            embeds.append(to_discord_embed(raw).to_dict())
        if not embeds:
            embeds = [{"title": _clip(action.get("title") or "", 256) or None,
                       "description": _clip(action.get("response") or "", 4096) or "Nothing is set up for this button yet.",
                       "color": SIGNAL}]
        message, files = await self.private({"embeds": embeds}, files)
        out = {"type": "message", "message": message, "ephemeral": True}
        if files:
            out["_files"] = files
        return out

    async def _panel_command(self, options: dict, here: str) -> dict:
        kind = ITEM_FOR_TYPE.get(str(options.get("type") or ""))
        if kind is None:
            return _reply("Marquee can post Now playing, Server health or Storage here.")
        channel_id = str(options.get("channel") or here or "")
        try:
            ch = await self.shared.choose_channel(channel_id)
        except Exception as exc:  # noqa: BLE001 - Problem or RelayDown, both carry a plain sentence
            return _reply(getattr(exc, "message", None) or str(exc) or "Marquee couldn't use that channel.")
        if not ch.get("can_post"):
            return _reply(ch.get("fix") or ch.get("reason") or "Marquee can't post in that channel yet.")
        await self.shared.set_item(kind, True)
        await self.shared._save(setup_done=True, configured=True)
        self.kick()
        return _reply(f"Marquee now posts {ITEM_WORDS[kind]} in <#{channel_id}>.")

