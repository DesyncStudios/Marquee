"""Unicode progress-bar rendering (used for playback progress and storage)."""
from __future__ import annotations

from ..models import BarStyle


def render_bar(percent: float | int, style: BarStyle) -> str:
    pct = max(0, min(100, int(round(percent))))
    width = max(1, int(style.width))
    filled = round(width * pct / 100)
    filled = max(0, min(width, filled))
    bar = (style.filled * filled) + (style.empty * (width - filled))
    out = f"{style.prefix}{bar}{style.suffix}"
    if style.show_pct:
        out += f" {pct}%"
    return out
