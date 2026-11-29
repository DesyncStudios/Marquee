"""Render the "now playing" banner as a JPEG, in the app's look.

The item's backdrop is cover-fit as the background and darkened toward the
bottom and left, like the Now Playing hero on Home. Over it, bottom-left: the
"Now playing" / "Paused" eyebrow, the title in the cinema serif (Instrument
Serif), the episode line, a thin play-head in the accent colour (grey while
paused) and the times in Geist Mono: where they are on the left, what's left
and when it ends on the right. Without a backdrop it draws on graphite.
Attached to the message as ``attachment://nowplaying.jpg``.

High-quality JPEG (4:4:4 chroma so the thin play-head stays crisp); the fitted,
darkened backdrop is cached, so a refresh only redraws the play-head and text.
Returns ``None`` if Pillow is unavailable. CPU-bound: call via ``asyncio.to_thread``.
"""
from __future__ import annotations

import hashlib
import io
import threading
from collections import OrderedDict

from .fonts import draw_tracked, fit, font, text_width

SCALE = 2
FILENAME = "nowplaying.jpg"
GROUND = (11, 12, 15)
INK = (236, 238, 242, 255)
INK_MUTED = (236, 238, 242, 190)
PAUSED_FILL = (163, 168, 180, 255)
_BG_CACHE: "OrderedDict[tuple, object]" = OrderedDict()  # (digest, w, h, paused) -> RGBA base
_BG_LOCK = threading.Lock()
_BG_MAX = 8


def _rgb(hex_str: str, fallback=(63, 208, 255)):
    v = (hex_str or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
    except (ValueError, IndexError):
        return fallback


def render_playhead_image(backdrop_bytes: bytes | None, session: dict, opts: dict,
                          fmt: str = "jpeg") -> bytes | None:
    try:
        return _playhead_impl(backdrop_bytes, session, opts, fmt)
    except Exception:  # never let an image error break the panel
        return None


def _background(Image, ImageOps, backdrop_bytes, w, h, paused):
    """Cover-fit backdrop, darkened toward the bottom and left; cached per (image, size, state)."""
    digest = hashlib.blake2b(backdrop_bytes, digest_size=12).digest() if backdrop_bytes else b""
    key = (digest, w, h, paused)
    with _BG_LOCK:
        hit = _BG_CACHE.get(key)
        if hit is not None:
            _BG_CACHE.move_to_end(key)
            return hit.copy()

    base = None
    if backdrop_bytes:
        try:
            bd = Image.open(io.BytesIO(backdrop_bytes))
            bd.draft("RGB", (w, h))  # JPEG: decode at reduced size when much larger
            bd = bd.convert("RGB")
            # Bias the crop toward the top third so faces aren't sliced off.
            base = ImageOps.fit(bd, (w, h), Image.LANCZOS, centering=(0.5, 0.32))
            if paused:  # a paused stream looks paused: most of the colour drained
                base = Image.blend(base, ImageOps.grayscale(base).convert("RGB"), 0.65)
            base = base.convert("RGBA")
        except Exception:
            base = None
    if base is None:
        base = Image.new("RGBA", (w, h), (24, 27, 33, 255))

    # Shade like the Home hero: strong at the bottom, fading out above the middle,
    # plus a softer shade from the left behind the text.
    vert = Image.new("L", (1, h), 0)
    px = vert.load()
    for y in range(h):
        t = 1 - y / h  # 0 at the bottom, 1 at the top
        if t < 0.08:
            a = 0.92
        elif t < 0.52:
            a = 0.92 - (t - 0.08) / 0.44 * (0.92 - 0.35)
        elif t < 0.75:
            a = 0.35 * (1 - (t - 0.52) / 0.23)
        else:
            a = 0.0
        px[0, y] = int(255 * a)
    horiz = Image.new("L", (w, 1), 0)
    hx = horiz.load()
    for x in range(w):
        t = x / w
        hx[x, 0] = int(255 * 0.55 * max(0.0, 1 - t / 0.6))
    shade = Image.new("RGBA", (w, h), GROUND + (255,))
    base = Image.composite(shade, base, vert.resize((w, h)))
    base = Image.composite(shade, base, horiz.resize((w, h)))

    with _BG_LOCK:
        _BG_CACHE[key] = base
        while len(_BG_CACHE) > _BG_MAX:
            _BG_CACHE.popitem(last=False)
    return base.copy()


def _title_and_sub(session: dict) -> tuple[str, str]:
    title = session.get("show") or session.get("series") or session.get("title") or session.get("display_title") or ""
    sub = session.get("subtitle")
    if sub is None:  # an older session dict: fall back to the full display title
        sub = "" if title == session.get("display_title") else str(session.get("display_title") or "")
    return str(title), str(sub)


def _playhead_impl(backdrop_bytes, session, opts, fmt="jpeg"):
    try:
        from PIL import Image, ImageDraw, ImageOps
    except Exception:
        return None

    width = int(opts.get("width", 800) or 800)
    height = int(opts.get("height", 400) or 400)
    paused = bool(session.get("is_paused"))
    accent = PAUSED_FILL if paused else _rgb(opts.get("accent", "")) + (255,)
    show_knob = bool(opts.get("knob", True))
    w, h = width * SCALE, height * SCALE
    u = w / 100.0  # one percent of the width, the unit the layout is drawn in

    base = _background(Image, ImageOps, backdrop_bytes, w, h, paused)
    # Draw on a clear layer and composite it: drawing translucent colours straight onto
    # the image would replace pixels instead of blending (a white track, unmuted text).
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x0, x1 = 5.5 * u, w - 5.5 * u

    # Times, bottom row: "22:54 / 44:01" on the left, "21:07 left · ends 21:26" on the right.
    times_y = h - 4.6 * u - 2.5 * u
    mono = font("mono", int(2.5 * u))
    pos, dur = str(session.get("position_h") or "0:00"), str(session.get("runtime_h") or "0:00")
    draw.text((x0, times_y), pos, font=mono, fill=INK)
    draw.text((x0 + text_width(draw, pos + " ", mono), times_y), "/ " + dur, font=mono, fill=INK_MUTED)
    left = str(session.get("remaining_h") or "")
    if paused:
        right = "paused" + (f" · {left} left" if left else "")
    else:
        right = (f"{left} left" if left else "") + (f" · ends {session['ends_at']}" if session.get("ends_at") else "")
    if right:
        draw.text((x1 - text_width(draw, right, mono), times_y), right, font=mono, fill=INK_MUTED)

    # The play-head: a thin track, the accent fill, a white knob.
    track_y = h - 11 * u
    th = max(2, int(0.75 * u))
    pct = max(0, min(100, int(session.get("percent", 0) or 0)))
    fx = x0 + (x1 - x0) * pct / 100
    draw.rounded_rectangle([x0, track_y - th / 2, x1, track_y + th / 2], radius=th / 2, fill=(255, 255, 255, 46))
    if fx > x0:
        draw.rounded_rectangle([x0, track_y - th / 2, max(x0 + th, fx), track_y + th / 2], radius=th / 2, fill=accent)
    if show_knob:
        r = 1.2 * u
        ring = 0.5 * u
        draw.ellipse([fx - r - ring, track_y - r - ring, fx + r + ring, track_y + r + ring], fill=GROUND + (90,))
        draw.ellipse([fx - r, track_y - r, fx + r, track_y + r], fill=(255, 255, 255, 255))

    # Text block, bottom-up: the episode line, the title, the eyebrow.
    title, sub = _title_and_sub(session)
    max_w = x1 - x0
    y = h - 19 * u
    if sub:
        sub, sub_f = fit(draw, sub, "ui", int(2.9 * u), max_w, int(2.4 * u))
        sub_h = sub_f.getbbox("Ag")[3]
        y -= sub_h
        draw.text((x0, y), sub, font=sub_f, fill=INK_MUTED)
        y -= 1.0 * u
    title, title_f = fit(draw, title, "display", int(8.4 * u), max_w, int(5.0 * u))
    tb = draw.textbbox((0, 0), title, font=title_f)
    y -= tb[3]
    draw.text((x0, y), title, font=title_f, fill=INK)
    eyebrow = "PAUSED" if paused else "NOW PLAYING"
    eb_f = font("ui-medium", int(2.1 * u))
    y += tb[1] - 1.4 * u - eb_f.getbbox("A")[3]
    draw_tracked(draw, (x0, y), eyebrow, eb_f, INK_MUTED, 0.16 * 2.1 * u)

    out = Image.alpha_composite(base, layer).resize((width, height), Image.LANCZOS)
    buf = io.BytesIO()
    if fmt == "png":
        out.save(buf, format="PNG")
    else:
        out.convert("RGB").save(buf, format="JPEG", quality=88, subsampling=0, optimize=True)
    return buf.getvalue()
