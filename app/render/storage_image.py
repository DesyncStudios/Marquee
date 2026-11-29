"""Render the storage panel as a smooth PNG (Pillow), in the app's look.

Discord embeds allow only one image, so all volumes are stacked into a single
graphic on graphite: each row is the volume's name (Geist), "1.5 TB free of
1.8 TB" (Geist Mono) and a thin rounded bar in cyan, turning amber when the
volume is 90% full and red at 97%. The image is attached to the message
(``attachment://storage.png``), so it needs no public URL. Supersampled 3x then
downscaled for smooth, anti-aliased edges.

Returns ``None`` if Pillow isn't available or there's nothing to draw, and the
caller falls back gracefully.
"""
from __future__ import annotations

import io

SCALE = 3
PAD = 16
ROW_GAP = 14
LABEL_H = 20
TEXT = "#dbdee1"
MUTED = "#9aa0ad"


def _load_font(bold: bool, size: int):
    from PIL import ImageFont

    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _fill_color(percent: int, override: str) -> str:
    if percent >= 97:
        return "#FF6B7A"  # crit
    if percent >= 90:
        return "#FFB23F"  # warn: nearly full
    return override or "#3FD0FF"  # the template's colour, else the logo's cyan


def _text_w(draw, text, font) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0]


def render_storage_image(storage: dict, opts: dict) -> bytes | None:
    try:
        return _storage_impl(storage, opts)
    except Exception:  # never let an image error break the panel
        return None


def _storage_impl(storage: dict, opts: dict):
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    from .fonts import font, text_width

    paths = [p for p in (storage.get("paths") or []) if p.get("available")]
    if not paths:
        return None

    width = int(opts.get("width", 640) or 640)
    bar_h = max(4, int(opts.get("height", 8) or 8))
    rounded = bool(opts.get("rounded", True))
    track = opts.get("track") or "#23262E"
    fill_override = opts.get("fill") or ""

    label_h = 18
    row_h = label_h + 8 + bar_h
    n = len(paths)
    height = PAD * 2 + n * row_h + (n - 1) * ROW_GAP

    img = Image.new("RGBA", (width * SCALE, height * SCALE), (11, 12, 15, 255))
    draw = ImageDraw.Draw(img)
    name_f = font("ui-medium", 14 * SCALE)
    num_f = font("mono", 13 * SCALE)
    pct_f = font("ui-semibold", 12 * SCALE)

    y = PAD * SCALE
    x0 = PAD * SCALE
    x1 = (width - PAD) * SCALE
    rad = (bar_h * SCALE) / 2 if rounded else 0

    for p in paths:
        label = str(p.get("label", ""))
        pct = max(0, min(100, int(p.get("percent", 0))))
        usage = f"{p.get('free_h', '?')} free of {p.get('total_h', '?')}"

        draw.text((x0, y), label, font=name_f, fill="#ECEEF2")
        draw.text((x1 - text_width(draw, usage, num_f), y + 1 * SCALE), usage, font=num_f, fill="#A3A8B4")

        by = y + (label_h + 8) * SCALE
        draw.rounded_rectangle([x0, by, x1, by + bar_h * SCALE], radius=rad, fill=track)
        fill_w = int((x1 - x0) * pct / 100)
        if fill_w > 0:
            if rounded:
                fill_w = max(fill_w, bar_h * SCALE)  # keep the rounded end visible
            draw.rounded_rectangle([x0, by, x0 + fill_w, by + bar_h * SCALE], radius=rad,
                                   fill=_fill_color(pct, fill_override))
        if bar_h >= 18:  # tall bars carry their percentage inside, as before
            label_pct = f"{pct}%"
            pbox = draw.textbbox((0, 0), label_pct, font=pct_f)
            pw, ph = pbox[2] - pbox[0], pbox[3] - pbox[1]
            draw.text(((x0 + x1) / 2 - pw / 2, by + (bar_h * SCALE) / 2 - ph / 2 - pbox[1]), label_pct,
                      font=pct_f, fill="#ffffff")
        y = by + bar_h * SCALE + ROW_GAP * SCALE

    img = img.resize((width, height), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
