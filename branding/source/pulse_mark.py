"""Geometry of the Pulse mark: the pulse strip's bars arranged into an M.

Every drawing lives in a 64x64 box. "full" is for 40 px and up, "small" for
32 px and down. Each bar is (x, top, width, bottom, role); role is
  k  ink            s  signal (the "now" bar)
  m1 one third of the way from ink to signal
  m2 two thirds of the way from ink to signal
  st a stem (ink; stays still when the mark is animated)
"""
from __future__ import annotations


def _even(tops, w, pitch, bottom, roles):
    x0 = (64 - ((len(tops) - 1) * pitch + w)) / 2
    return [(round(x0 + i * pitch, 2), t, w, bottom, r) for i, (t, r) in enumerate(zip(tops, roles))]


FULL7 = [15, 23.3, 31.6, 40, 31.6, 23.3, 15]
SMALL5 = [14, 27, 40, 27, 14]

VARIANTS = {
    "even": {
        "name": "Even",
        "line": "Seven equal bars, the centre one in cyan. As on the first board, with the V cut deeper so the M reads sooner.",
        "full": _even(FULL7, 5.0, 6.3, 49, "k k k s k k k".split()),
        "small": _even(SMALL5, 7.8, 9.3, 50, "k k s k k".split()),
    },
    "stems": {
        "name": "Stems",
        "line": "Two heavy outer bars are the M's stems; thinner bars between them make the V. Reads as a letter first.",
        "full": [(11, 15, 7.4, 49, "st")]
        + [(round(20.4 + i * 4.95, 2), t, 3.4, 49, r)
           for i, (t, r) in enumerate(zip([21.8, 30.9, 40, 30.9, 21.8], "k k s k k".split()))]
        + [(45.6, 15, 7.4, 49, "st")],
        "small": [(10, 14, 9, 50, "st"), (21.2, 23.4, 4.6, 50, "k"), (29.7, 41, 4.6, 50, "s"),
                  (38.2, 23.4, 4.6, 50, "k"), (45, 14, 9, 50, "st")],
    },
    "ramp": {
        "name": "Ramp",
        "line": "Seven bars that warm from white at the edges to cyan at the centre, like traffic building to now.",
        "full": _even(FULL7, 5.0, 6.3, 49, "k m1 m2 s m2 m1 k".split()),
        "small": _even(SMALL5, 7.8, 9.3, 50, "k m2 s m2 k".split()),
    },
    "five": {
        "name": "Five",
        "line": "Five bold bars at every size: the small drawing used everywhere. Simplest and loudest.",
        "full": _even(SMALL5, 7.8, 9.3, 50, "k k s k k".split()),
        "small": _even(SMALL5, 8.2, 9.3, 50, "k k s k k".split()),
    },
}


def inner(variant: str, drawing: str) -> str:
    """SVG elements for one drawing, coloured by class (k, s, m1, m2, st)."""
    out = []
    for i, (x, top, w, bottom, role) in enumerate(VARIANTS[variant][drawing]):
        out.append(f'<rect class="{role} bar" style="--i:{i}" x="{x}" y="{top}" width="{w}" '
                   f'height="{round(bottom - top, 2)}" rx="{round(w / 2, 2)}"/>')
    return "".join(out)


def solid(variant: str, drawing: str, colours: dict) -> str:
    """The same drawing with literal fills, for standalone SVG files."""
    out = []
    for x, top, w, bottom, role in VARIANTS[variant][drawing]:
        out.append(f'<rect x="{x}" y="{top}" width="{w}" height="{round(bottom - top, 2)}" '
                   f'rx="{round(w / 2, 2)}" fill="{colours[role]}"/>')
    return "".join(out)
