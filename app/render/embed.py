"""Render an :class:`EmbedSpec` + live context into a plain embed dict.

The output is deliberately framework-agnostic JSON so that exactly the same
render feeds both the Discord bot (converted to ``discord.Embed`` in
``bot/panels.py``) and the live preview in the web UI. That guarantees the
preview matches what members actually see.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from ..models import EmbedSpec
from .bars import render_bar
from .tokens import resolve

# Discord embed limits.
LIMIT_TITLE = 256
LIMIT_DESC = 4096
LIMIT_FIELD_NAME = 256
LIMIT_FIELD_VALUE = 1024
LIMIT_FOOTER = 2048
LIMIT_AUTHOR = 256
LIMIT_FIELDS = 25
LIMIT_TOTAL = 6000
ZWSP = "​"


def _color_to_int(value) -> int:
    if isinstance(value, int):
        return value & 0xFFFFFF
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return int(v, 16) & 0xFFFFFF
    except ValueError:
        return 0x5865F2


def _clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _http(url: str) -> str | None:
    url = (url or "").strip()
    return url if url.startswith("http://") or url.startswith("https://") else None


def _image_ref(upload: str, url: str, ctx: dict) -> str | None:
    upload = resolve(upload or "", ctx).strip()
    if upload:
        # Local Marquee uploads are attached to Discord at send time. Keep a
        # private marker in the render model so the web preview can turn it
        # into a data URI while the Discord sender turns it into an attachment.
        return "local://" + upload.lstrip("/")
    return _http(resolve(url, ctx))


def _top_image_ref(spec: EmbedSpec, ctx: dict) -> str | None:
    if getattr(spec, "top_image_mode", "none") == "upload":
        value = resolve(getattr(spec, "top_image_upload", ""), ctx).strip()
        return "local://" + value.lstrip("/") if value else None
    if getattr(spec, "top_image_mode", "none") == "url":
        return _http(resolve(getattr(spec, "top_image_url", ""), ctx))
    return None


def _button_id(label: str, response_title: str, response: str, index: int, salt: str = "") -> str:
    """Create a stable Discord custom_id when the builder left it blank."""
    raw = f"{salt}|{index}|{label}|{response_title}|{response}".encode("utf-8")
    return "marquee:" + hashlib.sha1(raw).hexdigest()[:16]


def _resolve_response_embeds(button, ctx: dict) -> list[dict]:
    """Render private response embeds for an interaction button."""
    out = []
    from ..models import ButtonResponseEmbed
    for item in (getattr(button, "response_embeds", None) or [])[:10]:
        author = None
        if item.author_name.strip():
            author = {
                "name": _clip(resolve(item.author_name, ctx), LIMIT_AUTHOR),
                "url": _http(resolve(item.author_url, ctx)),
                "icon_url": _http(resolve(item.author_icon, ctx)),
            }
        footer = None
        if item.footer_text.strip():
            footer = {
                "text": _clip(resolve(item.footer_text, ctx), LIMIT_FOOTER),
                "icon_url": _http(resolve(item.footer_icon, ctx)),
            }
        fields = _resolve_fields(item.fields, ctx)[:25]
        embed = {
            "title": _clip(resolve(item.title, ctx), LIMIT_TITLE),
            "description": _clip(resolve(item.description, ctx), LIMIT_DESC),
            "color": _color_to_int(item.color),
            "url": _http(resolve(item.url, ctx)),
            "author": author,
            "thumbnail": {"url": _image_ref(item.thumbnail_upload, item.thumbnail_url, ctx)} if _image_ref(item.thumbnail_upload, item.thumbnail_url, ctx) else None,
            "image": {"url": _image_ref(item.image_upload, item.image_url, ctx)} if _image_ref(item.image_upload, item.image_url, ctx) else None,
            "footer": footer,
            "timestamp": datetime.now(timezone.utc).isoformat() if item.show_timestamp else None,
            "fields": fields,
        }
        _enforce_total(embed)
        # Avoid sending completely empty embeds.
        if any([embed["title"], embed["description"], embed["url"], embed["author"], embed["thumbnail"], embed["image"], embed["footer"], embed["fields"]]):
            out.append(embed)
    return out[:10]


def _resolve_buttons(spec: EmbedSpec, ctx: dict, start_index: int = 0, id_salt: str = "") -> list[dict]:
    """Resolve buttons while enforcing Discord's 5-per-row/25-total limits."""
    out: list[dict] = []
    row_counts = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    for i, b in enumerate(spec.buttons or []):
        label = _clip(resolve(b.label or "Button", ctx), 80)
        style = b.style if b.style in {"primary", "secondary", "success", "danger", "link"} else "primary"
        requested_row = max(1, min(5, int(b.row or 1)))
        row = requested_row
        if row_counts[row] >= 5:
            row = next((candidate for candidate in range(requested_row, 6) if row_counts[candidate] < 5), 0)
            if not row:
                row = next((candidate for candidate in range(1, requested_row) if row_counts[candidate] < 5), 0)
        if not row:
            break
        emoji = resolve(b.emoji, ctx).strip()[:100]
        url = _http(resolve(b.url, ctx)) if style == "link" else None
        response_title = _clip(resolve(b.response_title, ctx), LIMIT_TITLE)
        response = _clip(resolve(b.response, ctx), LIMIT_DESC)
        response_embeds = _resolve_response_embeds(b, ctx)
        # Stable default IDs are based on the rendered action so tokenized
        # private responses cannot collide across distinct button states.
        custom_id = (
            resolve(b.custom_id, ctx).strip()
            or _button_id(label, response_title, response, start_index + i, id_salt)
        )[:100]
        if style == "link" and not url:
            continue
        if style != "link" and not response.strip() and not response_title.strip():
            response = "This button does not have a response configured yet."
        out.append({
            "label": label or "Button",
            "style": style,
            "emoji": emoji or None,
            "url": url,
            "custom_id": None if style == "link" else custom_id,
            "response_title": response_title,
            "response": response,
            "response_embeds": response_embeds,
            "row": row,
            "disabled": bool(b.disabled),
        })
        row_counts[row] += 1
    return out[:25]


def _resolve_fields(spec_fields, ctx: dict, inline_default: bool = False) -> list[dict]:
    out = []
    for f in spec_fields:
        name = resolve(getattr(f, "name", ""), ctx)
        value = resolve(getattr(f, "value", ""), ctx)
        if not name.strip() and not value.strip():
            continue
        out.append(
            {
                "name": _clip(name or ZWSP, LIMIT_FIELD_NAME),
                "value": _clip(value or ZWSP, LIMIT_FIELD_VALUE),
                "inline": bool(getattr(f, "inline", inline_default)),
            }
        )
    return out


def render_embed(spec: EmbedSpec, ctx: dict, panel_type: str) -> dict:
    """Return ``{"embed": {...}, "buttons": [...], "hash": "..."}``."""
    # Rich cards render one item per embed; preview/single-message show the first.
    if panel_type == "now_playing" and spec.np_layout == "cards":
        sessions = ctx.get("sessions") or []
        return render_session_card(spec, ctx, sessions[0]) if sessions else np_empty_card(spec, ctx)

    # Inject the aggregate storage bar so {{storage.bar}} works anywhere.
    storage = dict(ctx.get("storage") or {})
    if "percent" in storage:
        storage["bar"] = render_bar(storage.get("percent", 0), spec.bar)
    base_ctx = {**ctx, "storage": storage}

    fields: list[dict] = []
    buttons: list[dict] = _resolve_buttons(spec, base_ctx)
    attach_storage = False
    storage_render = None
    description = resolve(spec.description, base_ctx)

    # Generic thumbnail / image resolution.
    thumb = _http(resolve(spec.thumbnail_url, base_ctx)) if spec.thumbnail_mode == "url" else None
    image = _http(resolve(spec.image_url, base_ctx)) if spec.image_mode == "url" else None
    if getattr(spec, "thumbnail_upload", ""):
        thumb = _image_ref(spec.thumbnail_upload, "", base_ctx)
    if getattr(spec, "image_upload", ""):
        image = _image_ref(spec.image_upload, "", base_ctx)

    if panel_type == "now_playing":
        sessions = (ctx.get("sessions") or [])[: max(1, spec.np_max_sessions or 10)]
        if sessions:
            for s in sessions:
                item = dict(s)
                item["bar"] = render_bar(s.get("percent", 0), spec.bar)
                ictx = {**base_ctx, "np": item}
                if spec.np_layout == "fields":
                    fields.append(
                        {
                            "name": _clip(
                                resolve(spec.np_field_name or "{{np.state_word}}: {{np.display_title}}", ictx) or ZWSP,
                                LIMIT_FIELD_NAME,
                            ),
                            "value": _clip(resolve(spec.np_field_value, ictx) or ZWSP, LIMIT_FIELD_VALUE),
                            "inline": False,
                        }
                    )
            header = resolve(spec.np_header or spec.description, base_ctx)
            if spec.np_layout == "lines":
                lines = []
                for s in sessions:
                    item = dict(s)
                    item["bar"] = render_bar(s.get("percent", 0), spec.bar)
                    lines.append(resolve(spec.np_session_line, {**base_ctx, "np": item}))
                body = "\n\n".join(ln for ln in lines if ln.strip())
                description = (header + "\n\n" if header.strip() else "") + body
            else:
                description = header
            # Poster as thumbnail (unless the user set an explicit URL thumbnail).
            if spec.np_show_poster and not thumb and sessions[0].get("poster"):
                thumb = _http(sessions[0]["poster"])
            if spec.np_link_buttons:
                for s in sessions[:5]:
                    url = _http(s.get("link", ""))
                    if url:
                        buttons.append({"label": _clip(s.get("display_title") or "Open", 80), "url": url})
        else:
            header = resolve(spec.np_header or spec.description, base_ctx)
            empty = resolve(spec.np_empty_text, base_ctx)
            description = (header + "\n\n" if header.strip() else "") + empty

    elif panel_type == "server_status":
        # Per-library breakdown (all libraries; optional filter via srv_libraries).
        if spec.srv_show_libraries:
            included = set(spec.srv_libraries or [])
            for lib in (ctx.get("library_list") or []):
                if included and lib.get("name") not in included:
                    continue
                lctx = {**base_ctx, "lib": lib}
                fields.append(
                    {
                        "name": _clip(resolve(spec.srv_lib_field_name or "{{lib.name}}", lctx) or ZWSP, LIMIT_FIELD_NAME),
                        "value": _clip(resolve(spec.srv_lib_field_value or "{{lib.count}}", lctx) or ZWSP, LIMIT_FIELD_VALUE),
                        "inline": bool(spec.srv_lib_inline),
                    }
                )
        # Storage bars (image PNG or unicode) folded into the same embed.
        if spec.srv_show_storage:
            if spec.st_bar_style == "image":
                attach_storage = True
                storage_render = {
                    "storage": storage,
                    "opts": {
                        "width": int(spec.st_image_width or 640),
                        "height": int(spec.st_bar_height or 22),
                        "rounded": bool(spec.st_bar_rounded),
                        "track": spec.st_bar_track or "#1e1f22",
                        "fill": spec.st_bar_fill or "",
                    },
                }
            else:
                for p in storage.get("paths") or []:
                    pcopy = dict(p)
                    pcopy["bar"] = render_bar(p.get("percent", 0), spec.bar) if p.get("available") else "—"
                    pctx = {**base_ctx, "path": pcopy}
                    fields.append(
                        {
                            "name": _clip(resolve(spec.st_field_name or "{{path.label}}", pctx) or ZWSP, LIMIT_FIELD_NAME),
                            "value": _clip(resolve(spec.st_field_value or "{{path.bar}}", pctx) or ZWSP, LIMIT_FIELD_VALUE),
                            "inline": bool(spec.st_inline),
                        }
                    )

    elif panel_type == "storage":
        if spec.st_bar_style == "image":
            attach_storage = True
            storage_render = {
                "storage": storage,
                "opts": {
                    "width": int(spec.st_image_width or 640),
                    "height": int(spec.st_bar_height or 22),
                    "rounded": bool(spec.st_bar_rounded),
                    "track": spec.st_bar_track or "#1e1f22",
                    "fill": spec.st_bar_fill or "",
                },
            }
        else:
            for p in storage.get("paths") or []:
                pcopy = dict(p)
                pcopy["bar"] = render_bar(p.get("percent", 0), spec.bar) if p.get("available") else "—"
                pctx = {**base_ctx, "path": pcopy}
                fields.append(
                    {
                        "name": _clip(resolve(spec.st_field_name or "{{path.label}}", pctx) or ZWSP, LIMIT_FIELD_NAME),
                        "value": _clip(resolve(spec.st_field_value or "{{path.bar}}", pctx) or ZWSP, LIMIT_FIELD_VALUE),
                        "inline": bool(spec.st_inline),
                    }
                )

    # Static user-defined fields apply to every panel type.
    fields.extend(_resolve_fields(spec.fields, base_ctx))
    fields = fields[:LIMIT_FIELDS]

    author = None
    if spec.author_name.strip():
        author = {
            "name": _clip(resolve(spec.author_name, base_ctx), LIMIT_AUTHOR),
            "url": _http(resolve(spec.author_url, base_ctx)),
            "icon_url": _http(resolve(spec.author_icon, base_ctx)),
        }

    footer = None
    if spec.footer_text.strip():
        footer = {
            "text": _clip(resolve(spec.footer_text, base_ctx), LIMIT_FOOTER),
            "icon_url": _http(resolve(spec.footer_icon, base_ctx)),
        }

    img_url = "attachment://storage.png" if attach_storage else image
    if not attach_storage and getattr(spec, "image_upload", ""):
        img_url = _image_ref(spec.image_upload, "", base_ctx)
    embed = {
        "title": _clip(resolve(spec.title, base_ctx), LIMIT_TITLE),
        "description": _clip(description, LIMIT_DESC),
        "color": _color_to_int(_status_color(spec, base_ctx)),
        "url": _http(resolve(spec.url, base_ctx)),
        "author": author,
        "thumbnail": {"url": thumb} if thumb else None,
        "image": {"url": img_url} if img_url else None,
        "footer": footer,
        "timestamp": datetime.now(timezone.utc).isoformat() if spec.show_timestamp else None,
        "fields": fields,
    }
    top_image = _top_image_ref(spec, base_ctx)

    _enforce_total(embed)
    result = {"embed": embed, "buttons": buttons, "top_image": top_image, "hash": _hash(embed, buttons)}
    if top_image:
        result["hash"] = hashlib.sha1((result["hash"] + "|top:" + top_image).encode("utf-8")).hexdigest()
    if attach_storage:
        # Fold live storage numbers into the hash so the image re-renders as usage changes.
        sig = "|".join(
            f"{p.get('label')}:{p.get('percent')}:{p.get('available')}" for p in (storage.get("paths") or [])
        )
        sig += json.dumps(storage_render["opts"], sort_keys=True)
        result["hash"] = hashlib.sha1((result["hash"] + sig).encode("utf-8")).hexdigest()
        result["attach_storage"] = True
        result["storage_render"] = storage_render
    return result


def _enforce_total(embed: dict) -> None:
    """Drop trailing fields if the combined character count exceeds the limit."""

    def total(e: dict) -> int:
        n = len(e.get("title") or "") + len(e.get("description") or "")
        if e.get("footer"):
            n += len(e["footer"].get("text") or "")
        if e.get("author"):
            n += len(e["author"].get("name") or "")
        for f in e.get("fields") or []:
            n += len(f.get("name") or "") + len(f.get("value") or "")
        return n

    while embed["fields"] and total(embed) > LIMIT_TOTAL:
        embed["fields"].pop()


def _hash(embed: dict, buttons: list[dict]) -> str:
    # Exclude the ever-changing timestamp so we don't edit on every tick for nothing.
    snapshot = {**embed, "timestamp": bool(embed.get("timestamp"))}
    payload = json.dumps({"e": snapshot, "b": buttons}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


_STATE_COLORS = {"ok": "#3BE0A1", "warn": "#FFB23F", "crit": "#FF6B7A"}


def _status_color(spec: EmbedSpec, ctx: dict) -> str:
    """The embed colour: the server's state when the template asks for it, else its own."""
    if getattr(spec, "srv_status_color", False):
        state = ((ctx or {}).get("server") or {}).get("state")
        if state in _STATE_COLORS:
            return _STATE_COLORS[state]
    return spec.color


def render_session_card(spec: EmbedSpec, ctx: dict, session: dict) -> dict:
    """Render one active stream as a Radarr-style rich card (title link, Links
    row, backdrop image, poster thumbnail, progress). Used per-message by the
    cards-layout now-playing panel, and for the builder preview."""
    s = dict(session)
    s["bar"] = render_bar(s.get("percent", 0), spec.bar)
    ictx = {**ctx, "np": s}

    poster = None
    if spec.thumbnail_mode == "url":
        poster = _http(resolve(spec.thumbnail_url, ictx))
    elif spec.np_show_poster:
        poster = _http(s.get("poster", ""))

    # Play-head image mode composites the scrubber onto the backdrop (attached);
    # unicode mode just shows the plain backdrop and relies on {{np.bar}} in text.
    image_mode = getattr(spec, "np_bar_style", "image") == "image"
    if image_mode:
        img_url = "attachment://nowplaying.jpg"  # see render/nowplaying_image.FILENAME
        # "Banner size" drives how tall/prominent the banner is. Discord always
        # fits an embed image to the embed's width, so the only thing that changes
        # its on-screen size is the aspect ratio — i.e. the height. Keep a fixed
        # render width and let the size control the height (and thus the aspect).
        _bh = int(getattr(spec, "np_image_height", 300) or 300)
        np_render = {
            "session": s,
            "opts": {
                "width": 800,
                "height": _bh,
                "accent": (spec.np_bar_accent or spec.color),
                "knob": bool(getattr(spec, "np_bar_knob", True)),
                "use_backdrop": bool(spec.np_show_backdrop),
            },
        }
    else:
        img_url = _http(s.get("backdrop", "")) if spec.np_show_backdrop else None
        np_render = None

    author = None
    author_name = resolve(spec.author_name or "{{np.state_word}}", ictx)
    if author_name.strip():
        author = {
            "name": _clip(author_name, LIMIT_AUTHOR),
            "url": None,
            "icon_url": _http(resolve(spec.author_icon, ictx)),
        }
    footer = None
    if spec.footer_text.strip():
        footer = {
            "text": _clip(resolve(spec.footer_text, ictx), LIMIT_FOOTER),
            "icon_url": _http(resolve(spec.footer_icon, ictx)),
        }

    embed = {
        "title": _clip(resolve(getattr(spec, "np_card_title", "") or "{{np.display_title}}", ictx) or "Now playing", LIMIT_TITLE),
        "description": _clip(resolve(spec.np_card_body, ictx), LIMIT_DESC),
        "color": _color_to_int((s.get("is_paused") and getattr(spec, "np_paused_color", "")) or spec.color),
        "url": _http(s.get("link", "")),
        "author": author,
        "thumbnail": {"url": poster} if poster else None,
        "image": {"url": img_url} if img_url else None,
        "footer": footer,
        "timestamp": datetime.now(timezone.utc).isoformat() if spec.show_timestamp else None,
        "fields": _resolve_fields(spec.fields, ictx),
    }
    buttons = _resolve_buttons(spec, ictx, id_salt=str(s.get("session_id") or s.get("id") or ""))
    if spec.np_link_buttons:
        link = _http(s.get("link", ""))
        if link:
            label = f"Open in {s.get('link_label') or 'Jellyfin'}"
            buttons.append({"label": label[:80], "style": "link", "emoji": None, "url": link, "custom_id": None, "response_title": "", "response": "", "row": 1, "disabled": False})
    buttons = buttons[:25]
    _enforce_total(embed)
    top_image = _top_image_ref(spec, ictx)
    result = {"embed": embed, "buttons": buttons, "top_image": top_image, "hash": _hash(embed, buttons)}
    if top_image:
        result["hash"] = hashlib.sha1((result["hash"] + "|top:" + top_image).encode("utf-8")).hexdigest()
    if image_mode:
        # Fold playback position into the hash so the scrubber PNG re-renders as it moves.
        sig = f"{s.get('percent')}:{s.get('position_h')}:{s.get('is_paused')}:{np_render['opts']}"
        result["hash"] = hashlib.sha1((result["hash"] + str(sig)).encode("utf-8")).hexdigest()
        result["attach_nowplaying"] = True
        result["np_render"] = np_render
    return result


def np_empty_card(spec: EmbedSpec, ctx: dict) -> dict:
    """The single placeholder shown when nothing is playing (cards layout)."""
    # A card footer like "{{np.card_footer}}" has no stream here: it becomes the server's name.
    ctx = {**ctx, "np": {"card_footer": ((ctx or {}).get("server") or {}).get("name", ""), "state_word": "Idle"}}
    footer = None
    if spec.footer_text.strip():
        footer = {
            "text": _clip(resolve(spec.footer_text, ctx), LIMIT_FOOTER),
            "icon_url": _http(resolve(spec.footer_icon, ctx)),
        }
    embed = {
        "title": _clip(resolve(spec.title, ctx), LIMIT_TITLE),
        "description": _clip(resolve(spec.np_empty_text, ctx), LIMIT_DESC),
        "color": _color_to_int(getattr(spec, "np_paused_color", "") or spec.color),
        "url": None,
        "author": None,
        "thumbnail": None,
        "image": None,
        "footer": footer,
        "timestamp": datetime.now(timezone.utc).isoformat() if spec.show_timestamp else None,
        "fields": [],
    }
    buttons = _resolve_buttons(spec, ctx)
    top_image = _top_image_ref(spec, ctx)
    result = {"embed": embed, "buttons": buttons, "top_image": top_image, "hash": _hash(embed, buttons)}
    if top_image:
        result["hash"] = hashlib.sha1((result["hash"] + "|top:" + top_image).encode("utf-8")).hexdigest()
    return result
