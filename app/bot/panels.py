"""Posting, editing and recreating the persistent panel messages.

Robustness lives here — the failure modes that make JellyfinWatch's live status
flaky are each handled explicitly:

* a deleted message is transparently recreated,
* an unchanged render is skipped (hash diff) so we don't spam edits,
* channel/permission problems raise a clean :class:`PanelError` instead of an
  unhandled exception that would kill the update loop.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING

import discord

from ..models import EmbedSpec, default_spec
from ..render.context import build_context
from ..render.embed import np_empty_card, render_embed, render_session_card
from .assets import prepare_embed_attachments, prepare_top_image

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.panels")

# One refresh per panel at a time: the scheduler, "Push now" and
# /marquee_refresh can otherwise race and each post their own copy, orphaning
# messages that nothing ever deletes.
_PANEL_LOCKS: dict[int, asyncio.Lock] = {}


def _panel_lock(panel_id) -> asyncio.Lock:
    lock = _PANEL_LOCKS.get(panel_id)
    if lock is None:
        lock = _PANEL_LOCKS[panel_id] = asyncio.Lock()
    return lock


class PanelError(Exception):
    """A user-actionable problem posting a panel (bad channel, no perms, ...)."""


def to_discord_embed(ed: dict) -> discord.Embed:
    embed = discord.Embed(
        title=ed.get("title") or None,
        description=ed.get("description") or None,
        color=discord.Color(ed.get("color", 0x5865F2)),
    )
    if ed.get("url"):
        embed.url = ed["url"]
    if ed.get("timestamp"):
        try:
            embed.timestamp = datetime.fromisoformat(ed["timestamp"])
        except (ValueError, TypeError):
            pass
    author = ed.get("author")
    if author and author.get("name"):
        embed.set_author(
            name=author["name"], url=author.get("url") or None, icon_url=author.get("icon_url") or None
        )
    footer = ed.get("footer")
    if footer and footer.get("text"):
        embed.set_footer(text=footer["text"], icon_url=footer.get("icon_url") or None)
    thumb = ed.get("thumbnail")
    if thumb and thumb.get("url"):
        embed.set_thumbnail(url=thumb["url"])
    image = ed.get("image")
    if image and image.get("url"):
        embed.set_image(url=image["url"])
    for field in ed.get("fields") or []:
        embed.add_field(
            name=field.get("name") or "​",
            value=field.get("value") or "​",
            inline=bool(field.get("inline")),
        )
    return embed


def build_view(buttons: list[dict]) -> discord.ui.View | None:
    """Build Discord components from rendered button specs.

    Interaction buttons are intentionally not given Python callbacks here.
    ``MarqueeBot.on_interaction`` handles their ``custom_id`` centrally so the
    buttons continue working after a container restart.
    """
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    styles = {
        "primary": discord.ButtonStyle.primary,
        "secondary": discord.ButtonStyle.secondary,
        "success": discord.ButtonStyle.success,
        "danger": discord.ButtonStyle.danger,
        "link": discord.ButtonStyle.link,
    }
    for b in buttons[:25]:
        style_name = b.get("style", "link" if b.get("url") else "primary")
        style = styles.get(style_name, discord.ButtonStyle.primary)
        kwargs = {
            "label": (b.get("label") or "Button")[:80],
            "style": style,
            "disabled": bool(b.get("disabled")),
            "row": max(0, min(4, int(b.get("row", 1) or 1) - 1)),
        }
        emoji = b.get("emoji")
        if emoji:
            kwargs["emoji"] = emoji[:100]
        if style == discord.ButtonStyle.link:
            url = b.get("url")
            if not url:
                continue
            kwargs["url"] = url
        else:
            custom_id = (b.get("custom_id") or "").strip()
            if not custom_id:
                continue
            kwargs["custom_id"] = custom_id[:100]
        view.add_item(discord.ui.Button(**kwargs))
    return view if view.children else None


async def register_button_actions(app: "AppState", buttons: list[dict]) -> None:
    """Persist all interaction responses in one DB transaction."""
    await app.db.upsert_button_actions(buttons or [])


async def _load_spec(app: "AppState", panel_type: str, template_id: int | None) -> EmbedSpec:
    if template_id:
        tmpl = await app.db.get_template(template_id)
        if tmpl:
            try:
                return EmbedSpec(**tmpl["spec"])
            except Exception as exc:  # corrupt template -> fall back to default
                log.warning("Template %s is invalid, using default: %s", template_id, exc)
    return default_spec(panel_type)


async def render_panel(app: "AppState", panel_type: str, template_id: int | None):
    """Render (embed, view, result) for a panel without touching Discord."""
    spec = await _load_spec(app, panel_type, template_id)
    ctx = await build_context(app)
    result = render_embed(spec, ctx, panel_type)
    return to_discord_embed(result["embed"]), build_view(result["buttons"]), result


async def _resolve_channel(bot: discord.Client, channel_id: str):
    try:
        cid = int(channel_id)
    except (TypeError, ValueError):
        raise PanelError(f"Invalid channel id: {channel_id!r}")
    channel = bot.get_channel(cid)
    if channel is None:
        try:
            channel = await bot.fetch_channel(cid)
        except discord.NotFound:
            raise PanelError(f"Channel {channel_id} not found — is the bot in that server?")
        except discord.Forbidden:
            raise PanelError(f"No access to channel {channel_id}")
        except discord.HTTPException as exc:
            raise PanelError(f"Could not load channel {channel_id}: {exc}")
    if not hasattr(channel, "send"):
        raise PanelError(f"Channel {channel_id} can't receive messages")
    return channel


def _load_messages(panel: dict) -> dict:
    raw = panel.get("messages")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _partial(channel, message_id):
    """A message handle without fetching it first.

    ``fetch_message`` costs an extra REST call per edit and needs the *Read
    Message History* permission; without it every refresh silently posted a
    brand-new message. Editing/deleting the bot's own message by id needs
    neither.
    """
    mid = int(message_id)
    if hasattr(channel, "get_partial_message"):
        return channel.get_partial_message(mid)
    return None


async def _try_delete(channel, info) -> None:
    mid = info.get("id") if isinstance(info, dict) else info
    if not mid:
        return
    try:
        pm = _partial(channel, mid)
        if pm is None:
            pm = await channel.fetch_message(int(mid))
        await pm.delete()
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError):
        pass


async def _upsert(channel, prev, embed, view, files=None, content=None) -> str:
    """Edit the existing message if it's still there, else send a new one.

    ``files`` (list of ``discord.File``) attaches/replaces an image, e.g. the
    generated storage bar PNG referenced by ``attachment://storage.png``.
    """
    if prev and prev.get("id"):
        try:
            target = _partial(channel, prev["id"]) or await channel.fetch_message(int(prev["id"]))
            # Always sync attachments: (re)attach the image, or clear a stale one
            # left over from a previous image mode (e.g. the old play-head).
            await target.edit(content=content, embed=embed, view=view, attachments=(files or []))
            return str(prev["id"])
        except discord.NotFound:
            pass  # deleted by someone — recreate it below
        except ValueError:
            pass
        except discord.HTTPException as exc:
            # 50005 "Cannot edit a message authored by another user", or a 403 on the edit: the
            # message isn't this bot's (another bot posted it before). Post a fresh one as this bot;
            # if the bot really can't post here, the send below says so.
            if not (isinstance(exc, discord.Forbidden) or getattr(exc, "code", 0) in (50005, 50013)):
                raise PanelError(f"Discord rejected the edit: {exc}")
            log.info("A panel message in #%s isn't this bot's to edit; posting a fresh one.",
                     getattr(channel, "name", "?"))
            await _try_delete(channel, {"id": prev["id"]})   # usually refused too; then it just stays
        # the failed edit may have read the files; rewind them for the send
        for f in files or []:
            try:
                f.reset()
            except Exception:
                pass
    try:
        if files:
            message = await channel.send(content=content, embed=embed, view=view, files=files)
        else:
            message = await channel.send(content=content, embed=embed, view=view)
        return str(message.id)
    except discord.Forbidden:
        raise PanelError(
            "Missing permission in that channel — the bot needs Send Messages, Embed Links "
            "and Attach Files (Attach Files is required for image bars/play-head PNGs)."
        )
    except discord.HTTPException as exc:
        raise PanelError(f"Discord rejected the message: {exc}")


def _storage_files(result: dict):
    """Build the storage bar PNG attachment, or None if Pillow is unavailable."""
    import io

    from ..render.storage_image import render_storage_image

    sr = result.get("storage_render") or {}
    png = render_storage_image(sr.get("storage"), sr.get("opts") or {})
    if not png:
        return None
    return [discord.File(io.BytesIO(png), filename="storage.png")]


async def _storage_files_async(result: dict):
    return await asyncio.to_thread(_storage_files, result)  # Pillow is CPU-bound


async def _nowplaying_files(app: "AppState", result: dict):
    """Build the play-head banner PNG (backdrop + scrubber), or None."""
    import io

    from ..render.nowplaying_image import FILENAME, render_playhead_image

    nr = result.get("np_render") or {}
    session = nr.get("session") or {}
    opts = nr.get("opts") or {}
    backdrop = None
    if opts.get("use_backdrop") and app.jellyfin and session.get("_bd_id"):
        backdrop = await app.jellyfin.fetch_image_bytes(
            session["_bd_id"], session.get("_bd_tag"), kind="Backdrop", index=0
        )
    img = await asyncio.to_thread(render_playhead_image, backdrop, session, opts)  # off the event loop
    if not img:
        return None
    return [discord.File(io.BytesIO(img), filename=FILENAME)]


async def refresh_panel(app: "AppState", panel: dict, *, force: bool = False) -> dict:
    """Dispatch to the single-message or multi-message (cards) refresher."""
    bot = app.bot
    if bot is None or not bot.is_ready():
        raise PanelError("Bot is not connected yet — try again in a moment")
    async with _panel_lock(panel["id"]):
        # Re-read under the lock: a concurrent refresh may have just changed
        # which messages this panel owns.
        fresh = await app.db.get_panel(panel["id"])
        if fresh is None:
            return {"status": "deleted"}
        panel = fresh
        spec = await _load_spec(app, panel["type"], panel.get("template_id"))
        if panel["type"] == "now_playing":
            ctx = await build_context(app)
            diag = ctx.get("diagnostics") or {}
            if diag.get("jellyfin_error") and not diag.get("authed"):
                # Jellyfin is restarting/unreachable. Don't read that as "nothing
                # is playing" — that deleted every card and re-posted them all
                # when it came back. Leave the messages exactly as they are.
                return {"status": "stale", "error": diag.get("jellyfin_error")}
        if panel["type"] == "now_playing" and spec.np_layout == "cards":
            return await _refresh_cards(app, panel, spec, force=force)
        return await _refresh_single(app, panel, spec, force=force)


async def _refresh_single(app: "AppState", panel: dict, spec: EmbedSpec, *, force: bool) -> dict:
    ctx = await build_context(app)
    result = render_embed(spec, ctx, panel["type"])
    if not force and panel.get("message_id") and panel.get("last_render_hash") == result["hash"]:
        return {"status": "unchanged", "message_id": panel.get("message_id")}

    channel = await _resolve_channel(app.bot, panel["channel_id"])
    seen = set()
    files = prepare_embed_attachments(app, result["embed"], seen)
    top_content, top_files = prepare_top_image(app, result.get("top_image"), seen)
    files.extend(top_files)
    embed = to_discord_embed(result["embed"])
    view = build_view(result["buttons"])
    await register_button_actions(app, result["buttons"])
    if result.get("attach_storage"):
        generated = await _storage_files_async(result)
        if generated is None:  # Pillow unavailable — drop the broken image reference
            embed.set_image(url=None)
        else:
            files.extend(generated)
    prev = {"id": panel["message_id"]} if panel.get("message_id") else None
    existed = bool(panel.get("message_id"))
    message_id = await _upsert(channel, prev, embed, view, files=files, content=top_content)
    await app.db.update_panel(panel["id"], message_id=message_id, last_render_hash=result["hash"])
    return {"status": "edited" if existed else "posted", "message_id": message_id}


async def _refresh_cards(app: "AppState", panel: dict, spec: EmbedSpec, *, force: bool) -> dict:
    """Maintain one rich message per active stream: create, live-edit, remove."""
    ctx = await build_context(app)
    sessions = (ctx.get("sessions") or [])[: max(1, spec.np_max_sessions or 10)]
    channel = await _resolve_channel(app.bot, panel["channel_id"])

    # Migration: a panel that used to be a single message (fields/lines layout)
    # switching to cards — drop the now-orphaned message.
    if panel.get("message_id"):
        await _try_delete(channel, {"id": panel["message_id"]})
        await app.db.update_panel(panel["id"], message_id=None)
        panel["message_id"] = None

    stored = _load_messages(panel)
    new_map: dict = {}
    changed = False
    try:
        changed = await _sync_cards(app, channel, spec, ctx, sessions, stored, new_map, force)
    except BaseException:
        # Save whatever got posted even though a later step failed, so the next
        # tick edits those messages instead of posting duplicates — and keep the
        # old entries too, so no message we still own is forgotten (an entry
        # whose message is already gone is just dropped on a later pass).
        merged = {**stored, **new_map}
        if merged != stored:
            await app.db.update_panel(panel["id"], messages=json.dumps(merged))
        raise
    if new_map != stored:  # skip the write when nothing changed (it used to commit every tick)
        await app.db.update_panel(panel["id"], messages=json.dumps(new_map))
    return {"status": "cards" if changed else "unchanged", "count": len(sessions)}


async def _sync_cards(app, channel, spec, ctx, sessions, stored, new_map, force) -> bool:
    changed = False
    if not sessions:
        rc = np_empty_card(spec, ctx)
        prev = stored.get("__empty__")
        if not (prev and not force and prev.get("hash") == rc["hash"] and prev.get("id")):
            seen_empty = set()
            empty_files = prepare_embed_attachments(app, rc["embed"], seen_empty)
            empty_content, empty_top_files = prepare_top_image(app, rc.get("top_image"), seen_empty)
            empty_files.extend(empty_top_files)
            mid = await _upsert(channel, prev, to_discord_embed(rc["embed"]), build_view(rc["buttons"]), files=empty_files, content=empty_content)
            changed = True
        else:
            mid = prev["id"]
        new_map["__empty__"] = {"id": mid, "hash": rc["hash"]}
        for key, info in stored.items():  # remove any leftover stream cards
            if key != "__empty__":
                await _try_delete(channel, info)
                changed = True
        return changed

    active = set()  # session keys still streaming (drives cleanup below)
    first_error = None
    for s in sessions:
        key = str(s.get("session_id") or s.get("id"))
        active.add(key)
        rc = render_session_card(spec, ctx, s)
        prev = stored.get(key)
        if prev and not force and prev.get("hash") == rc["hash"] and prev.get("id"):
            new_map[key] = prev
            continue
        try:
            att_seen = set()  # per-card attachment-filename de-dupe (separate from `active`)
            files = prepare_embed_attachments(app, rc["embed"], att_seen)
            top_content, top_files = prepare_top_image(app, rc.get("top_image"), att_seen)
            files.extend(top_files)
            embed = to_discord_embed(rc["embed"])
            view = build_view(rc["buttons"])
            await register_button_actions(app, rc["buttons"])
            if rc.get("attach_nowplaying"):
                generated = await _nowplaying_files(app, rc)
                if generated is not None:
                    files.extend(generated)
                else:  # Pillow unavailable — drop the broken image reference
                    embed.set_image(url=None)
            mid = await _upsert(channel, prev, embed, view, files=files, content=top_content)
        except PanelError as exc:
            # Keep the old message on record so it's retried, not duplicated.
            if prev:
                new_map[key] = prev
            first_error = first_error or exc
            continue
        new_map[key] = {"id": mid, "hash": rc["hash"]}
        changed = True
        await asyncio.sleep(0.2)  # gentle spacing between edits
    for key, info in stored.items():  # streams that ended (+ empty placeholder)
        if key not in active:
            await _try_delete(channel, info)
            changed = True
    if first_error is not None:
        raise first_error
    return changed


async def send_oneoff(app: "AppState", channel_id: str, result: dict) -> dict:
    """Post a single, non-updating message (used by the Announcement builder)."""
    bot = app.bot
    if bot is None or not bot.is_ready():
        raise PanelError("Bot is not connected yet — try again in a moment")
    channel = await _resolve_channel(bot, channel_id)
    seen = set()
    files = prepare_embed_attachments(app, result["embed"], seen)
    top_content, top_files = prepare_top_image(app, result.get("top_image"), seen)
    files.extend(top_files)
    embed = to_discord_embed(result["embed"])
    view = build_view(result["buttons"])
    await register_button_actions(app, result["buttons"])
    try:
        message = await channel.send(content=top_content, embed=embed, view=view, files=files or None)
    except discord.Forbidden:
        raise PanelError("Missing permission to post in that channel")
    except discord.HTTPException as exc:
        raise PanelError(f"Discord rejected the message: {exc}")
    return {"ok": True, "message_id": str(message.id)}


async def delete_all_panel_messages(app: "AppState", panel: dict) -> None:
    """Remove every Discord message a panel owns (single or per-stream cards)."""
    if app.bot is None:
        return
    try:
        channel = await _resolve_channel(app.bot, panel["channel_id"])
    except PanelError:
        return
    if panel.get("message_id"):
        await _try_delete(channel, {"id": panel["message_id"]})
    for info in _load_messages(panel).values():
        await _try_delete(channel, info)
