"""The app's own fonts for the images Marquee draws (banner, storage bars).

Geist, Geist Mono and Instrument Serif, under the SIL Open Font License (the
licences sit next to the files in ``fonts/``). If a file can't be loaded the
system sans takes over, so a missing font never breaks a panel.
"""
from __future__ import annotations

import os
from functools import lru_cache

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
FILES = {
    "ui": "Geist-400.ttf",
    "ui-medium": "Geist-500.ttf",
    "ui-semibold": "Geist-600.ttf",
    "mono": "GeistMono-500.ttf",
    "display": "InstrumentSerif-400.ttf",
}


@lru_cache(maxsize=96)
def font(role: str, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, FILES[role]), size)
    except Exception:  # noqa: BLE001 - fall back to the system sans
        from .storage_image import _load_font

        return _load_font(role in ("ui-medium", "ui-semibold"), size)


def text_width(draw, text: str, fnt, tracking: float = 0.0) -> float:
    box = draw.textbbox((0, 0), text, font=fnt)
    return (box[2] - box[0]) + tracking * max(0, len(text) - 1)


def draw_tracked(draw, xy, text: str, fnt, fill, tracking: float) -> None:
    """Draw ``text`` with extra space between letters (Pillow has no letter-spacing)."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + tracking


def fit(draw, text: str, role: str, size: int, max_w: float, min_size: int):
    """The largest font from ``size`` down to ``min_size`` that fits ``max_w``;
    if even the smallest doesn't, the text is shortened with an ellipsis."""
    s = size
    while s > min_size and text_width(draw, text, font(role, s)) > max_w:
        s -= 2
    fnt = font(role, s)
    if text_width(draw, text, fnt) <= max_w:
        return text, fnt
    while len(text) > 1 and text_width(draw, text + "…", fnt) > max_w:
        text = text[:-1]
    return text.rstrip() + "…", fnt
