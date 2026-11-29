"""Export the approved logo: Pulse, Even drawing, with the name in Geist SemiBold.

Writes branding/svg, branding/png and branding/android. Run it in a throwaway
container (needs fontTools, uharfbuzz, cairosvg + libcairo, Pillow):

  docker run --rm -u 0 -v "$PWD/branding:/work" -w /work --entrypoint sh python:3.12-slim -c \
    "apt-get update -qq && apt-get install -y -qq libcairo2 >/dev/null && \
     pip install -q cairosvg pillow fonttools uharfbuzz && python source/pulse_assets.py"

The Geist font files (SIL Open Font License) are fetched from Google Fonts into
source/fonts/ the first time. Every SVG it writes is standalone: plain paths
and its own gradient, no fonts, no CSS, so it works as an <img>, a favicon, in a
README or in any design tool.
"""
from __future__ import annotations

import io
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # .../branding
sys.path.insert(0, HERE)
from pulse_mark import VARIANTS, solid  # noqa: E402

VARIANT = "even"
SVG, PNG, ANDROID, FONTS = (os.path.join(ROOT, d) for d in ("svg", "png", "android", os.path.join("source", "fonts")))

# Graphite / Daylight values from the design system's tokens.
INK, SIG, INK_L, SIG_L = "#ECEEF2", "#3FD0FF", "#111317", "#0A6F94"
GROUND, MUTED = "#0B0C0F", "#A3A8B4"
DARK = {"k": INK, "st": INK, "s": SIG, "m1": INK, "m2": SIG}
LIGHT = {"k": INK_L, "st": INK_L, "s": SIG_L, "m1": INK_L, "m2": SIG_L}
WHITE = dict.fromkeys(DARK, "#FFFFFF")
MONO_INK = dict.fromkeys(DARK, INK_L)
TILE_DEF = ('<linearGradient id="t" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#1D2129"/><stop offset="1" stop-color="#0C0E12"/></linearGradient>')
TRACK = -0.035  # em, as on the board


# ------------------------------------------------------------------ svg helpers
def doc(w: float, h: float, body: str, *, x: float = 0, y: float = 0, label: str = "Marquee") -> str:
    defs = f"<defs>{TILE_DEF}</defs>" if "url(#t)" in body else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:g} {y:g} {w:g} {h:g}" width="{w:g}" height="{h:g}" '
            f'role="img" aria-label="{label}">{defs}{body}</svg>\n')


def placed(body: str, x: float, y: float, s: float = 1) -> str:
    return f'<g transform="translate({x:g} {y:g}) scale({s:g})">{body}</g>'


def bounds(drawing: str):
    bars = VARIANTS[VARIANT][drawing]
    return (min(b[0] for b in bars), min(b[1] for b in bars),
            max(b[0] + b[2] for b in bars), max(b[3] for b in bars))


def mark(drawing: str = "full", colours=DARK) -> str:
    return solid(VARIANT, drawing, colours)


def tight(drawing: str, colours, pad: float = 1.0, label: str = "Marquee") -> str:
    x0, y0, x1, y1 = bounds(drawing)
    return doc(round(x1 - x0 + 2 * pad, 2), round(y1 - y0 + 2 * pad, 2), mark(drawing, colours),
               x=round(x0 - pad, 2), y=round(y0 - pad, 2), label=label)


TILE_R = ('<rect width="64" height="64" rx="14" fill="url(#t)"/>'
          '<rect x=".5" y=".5" width="63" height="63" rx="13.5" fill="none" stroke="#FFFFFF" stroke-opacity=".07"/>')
TILE_R_SMALL = '<rect width="64" height="64" rx="14" fill="url(#t)"/>'
TILE_SQ = '<rect width="64" height="64" fill="url(#t)"/>'


# ------------------------------------------------------------------ fonts + wordmark
GF_CSS = "https://fonts.googleapis.com/css2?family=Geist:wght@400;600"
OFL_URL = "https://github.com/google/fonts/raw/main/ofl/geist/OFL.txt"


def fetch_fonts() -> dict[int, str]:
    os.makedirs(FONTS, exist_ok=True)
    paths = {w: os.path.join(FONTS, f"Geist-{w}.ttf") for w in (400, 600)}
    if not all(os.path.exists(p) for p in paths.values()):
        css = urllib.request.urlopen(urllib.request.Request(GF_CSS, headers={"User-Agent": "python-urllib"})).read().decode()
        for block in re.findall(r"@font-face\s*{[^}]*}", css):
            w = int(re.search(r"font-weight:\s*(\d+)", block).group(1))
            url = re.search(r"url\((https://[^)]+\.ttf)\)", block).group(1)
            with open(paths[w], "wb") as fh:
                fh.write(urllib.request.urlopen(url).read())
    lic = os.path.join(ROOT, "OFL-Geist.txt")
    if not os.path.exists(lic):
        with open(lic, "wb") as fh:
            fh.write(urllib.request.urlopen(OFL_URL).read())
    return paths


class Setter:
    """Shape text with HarfBuzz (kerning on) and return it as one SVG path."""

    def __init__(self, path: str):
        import uharfbuzz as hb
        from fontTools.ttLib import TTFont
        self.hb = hb
        self.tt = TTFont(path)
        self.upem = self.tt["head"].unitsPerEm
        self.order = self.tt.getGlyphOrder()
        self.glyphs = self.tt.getGlyphSet()
        self.font = hb.Font(hb.Face(hb.Blob.from_file_path(path)))
        self.cap = self.tt["OS/2"].sCapHeight

    def path(self, text: str, size: float, x: float = 0, baseline: float = 0, track: float = 0.0):
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.pens.svgPathPen import SVGPathPen
        from fontTools.pens.transformPen import TransformPen
        buf = self.hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        self.hb.shape(self.font, buf, {"kern": True, "liga": True})
        s = size / self.upem
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
        bp = BoundsPen(self.glyphs)
        pen_x = 0.0
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            name = self.order[info.codepoint]
            gx = x + (pen_x + pos.x_offset) * s
            gy = baseline - pos.y_offset * s
            t = (s, 0, 0, -s, gx, gy)
            self.glyphs[name].draw(TransformPen(pen, t))
            self.glyphs[name].draw(TransformPen(bp, t))
            pen_x += pos.x_advance + track * self.upem
        return pen.getCommands(), bp.bounds, self.cap * s


def wordmark(setter: Setter, colour: str):
    """Name alone. The box is padded above by the descender depth, so the
    capitals sit on its centre line and it lines up with a mark by centring."""
    size = 100
    d, (x0, y0, x1, y1), cap = setter.path("Marquee", size, track=TRACK)
    desc = y1  # baseline is 0, so the q's tail depth is y1
    top = -cap - desc
    w, h = x1 - x0, y1 - top
    body = f'<path fill="{colour}" d="{d}"/>'
    return doc(round(w, 2), round(h, 2), body, x=round(x0, 2), y=round(top, 2)), (w, h)


def lockup(setter: Setter, colour: str, stacked: bool = False) -> str:
    if stacked:
        d, (x0, y0, x1, y1), cap = setter.path("Marquee", 56, track=TRACK)
        w = max(x1 - x0, 96) + 16
        icon_x = (w - 96) / 2
        base = 8 + 96 + 24 + cap
        text = f'<path fill="{colour}" transform="translate({(w - (x1 - x0)) / 2 - x0:.2f} {base:.2f})" d="{d}"/>'
        return doc(round(w, 2), round(base + y1 + 8, 2), placed(TILE_R + mark("full"), icon_x, 8, 1.5) + text)
    size = 46
    d, (x0, y0, x1, y1), cap = setter.path("Marquee", size, track=TRACK)
    gap = 16
    base = 32 + cap / 2  # capitals centred on the tile
    text = f'<path fill="{colour}" transform="translate({64 + gap - x0:.2f} {base:.2f})" d="{d}"/>'
    return doc(round(64 + gap + (x1 - x0), 2), 64, TILE_R + mark("full") + text)


def social(semibold: Setter, regular: Setter) -> str:
    hours = [22, 14, 18, 30, 26, 12, 6, 4, 3, 3, 4, 5, 6, 8, 9, 10, 12, 14, 18, 26, 38, 52, 60, 46]
    bars = []
    for i in range(64):
        h = hours[(i * 24) // 64] * 1.6 + (i % 3) * 3
        bars.append(f'<rect x="{i * 20 + 4:.1f}" y="{600 - h:.1f}" width="12" height="{h:.1f}" rx="6" '
                    f'fill="{SIG}" fill-opacity="{0.18 + 0.5 * h / 100:.2f}"/>')
    d1, (ax0, _, _, _), _ = semibold.path("Marquee", 118, track=TRACK)
    tagline = "A live admin console and Discord bot for your Jellyfin server."
    size, room = 34.0, 1280 - 328 - 64          # keep a 64 px right margin
    d2, (bx0, _, bx1, _), _ = regular.path(tagline, size)
    if bx1 - bx0 > room:                        # shrink to fit on one line
        size = round(size * room / (bx1 - bx0), 1)
        d2, (bx0, _, bx1, _), _ = regular.path(tagline, size)
    icon = placed(TILE_R + mark("full"), 112, 196, 176 / 64)
    return doc(1280, 640, f'<rect width="1280" height="640" fill="{GROUND}"/>' + "".join(bars) + icon
               + f'<path fill="{INK}" transform="translate({324 - ax0:.2f} 318)" d="{d1}"/>'
               + f'<path fill="{MUTED}" transform="translate({328 - bx0:.2f} 382)" d="{d2}"/>',
               label="Marquee: " + tagline[0].lower() + tagline[1:-1])


# ------------------------------------------------------------------ files
def mark_files() -> dict[str, str]:
    # maskable / adaptive: the mark's far corner must stay inside the safe circle
    x0, y0, x1, y1 = bounds("full")
    reach = max(((x - 32) ** 2 + (y - 32) ** 2) ** 0.5 for x in (x0, x1) for y in (y0, y1))
    s_mask = 0.40 * 64 / reach            # PWA maskable: 80 % circle
    s_adapt = 0.92 * 33 / reach           # Android adaptive: 66 dp circle on 108 dp
    return {
        "marquee-mark.svg": tight("full", DARK),
        "marquee-mark-light.svg": tight("full", LIGHT),
        "marquee-mark-small.svg": tight("small", DARK),
        "marquee-mono-white.svg": tight("full", WHITE),
        "marquee-mono-ink.svg": tight("full", MONO_INK),
        "marquee-icon.svg": doc(64, 64, TILE_R + mark("full")),
        "marquee-icon-small.svg": doc(64, 64, TILE_R_SMALL + mark("small")),
        "marquee-icon-square.svg": doc(64, 64, TILE_SQ + mark("full")),
        "marquee-icon-maskable.svg": doc(64, 64, TILE_SQ + placed(mark("full"), 32 - 32 * s_mask, 32 - 32 * s_mask, round(s_mask, 4))),
        "marquee-notification.svg": doc(64, 64, mark("small", WHITE)),
        "android-foreground.svg": doc(108, 108, placed(mark("full"), 54 - 32 * s_adapt, 54 - 32 * s_adapt, round(s_adapt, 4))),
        "android-background.svg": doc(108, 108, '<rect width="108" height="108" fill="url(#t)"/>'),
    }


def type_files() -> tuple[dict[str, str], tuple[float, float]]:
    paths = fetch_fonts()
    semi, reg = Setter(paths[600]), Setter(paths[400])
    wm_white, size = wordmark(semi, INK)
    wm_ink, _ = wordmark(semi, INK_L)
    return {
        "marquee-wordmark.svg": wm_white,
        "marquee-wordmark-ink.svg": wm_ink,
        "marquee-lockup.svg": lockup(semi, INK),
        "marquee-lockup-ink.svg": lockup(semi, INK_L),
        "marquee-lockup-stacked.svg": lockup(semi, INK, stacked=True),
        "social-preview.svg": social(semi, reg),
    }, size


# ------------------------------------------------------------------ rasters
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def render(name: str, width: int, height: int | None = None):
    import cairosvg
    from PIL import Image
    kw = {"output_width": width}
    if height:
        kw["output_height"] = height
    return Image.open(io.BytesIO(cairosvg.svg2png(url=os.path.join(SVG, name), **kw))).convert("RGBA")


def save(img, *parts: str) -> str:
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, optimize=True)
    return path


def rasters() -> list[str]:
    from PIL import Image, ImageDraw

    def opaque(img):
        base = Image.new("RGBA", img.size, (12, 14, 18, 255))
        base.alpha_composite(img)
        return base.convert("RGB")

    made = []
    f16, f32, f48 = render("marquee-icon-small.svg", 16), render("marquee-icon-small.svg", 32), render("marquee-icon.svg", 48)
    made += [save(f16, PNG, "favicon-16.png"), save(f32, PNG, "favicon-32.png"), save(f48, PNG, "favicon-48.png")]
    ico = os.path.join(PNG, "favicon.ico")
    f48.save(ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48)], append_images=[f16, f32])
    made.append(ico)
    made.append(save(opaque(render("marquee-icon-square.svg", 180)), PNG, "apple-touch-icon.png"))
    for s in (192, 512):
        made.append(save(render("marquee-icon.svg", s), PNG, f"icon-{s}.png"))
        made.append(save(render("marquee-icon-maskable.svg", s), PNG, f"icon-maskable-{s}.png"))
    made.append(save(render("marquee-icon-square.svg", 1024), PNG, "avatar-1024.png"))
    made.append(save(render("marquee-mark.svg", 1024), PNG, "mark-1024.png"))
    made.append(save(render("marquee-lockup.svg", 1200), PNG, "lockup-1200.png"))
    made.append(save(render("marquee-lockup-ink.svg", 1200), PNG, "lockup-ink-1200.png"))
    made.append(save(render("marquee-lockup-stacked.svg", 600), PNG, "lockup-stacked-600.png"))
    made.append(save(opaque(render("social-preview.svg", 1280, 640)), PNG, "social-preview-1280x640.png"))
    for dens, k in DENSITIES.items():
        fg = round(108 * k)
        made.append(save(render("android-foreground.svg", fg), ANDROID, f"mipmap-{dens}", "ic_launcher_foreground.png"))
        made.append(save(opaque(render("android-background.svg", fg)), ANDROID, f"mipmap-{dens}", "ic_launcher_background.png"))
        legacy = round(48 * k)
        sq = render("marquee-icon-square.svg", legacy)
        mask = Image.new("L", (legacy, legacy), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, legacy - 1, legacy - 1], radius=round(legacy * 0.22), fill=255)
        rounded = Image.new("RGBA", (legacy, legacy), (0, 0, 0, 0))
        rounded.paste(sq, (0, 0), mask)
        made.append(save(rounded, ANDROID, f"mipmap-{dens}", "ic_launcher.png"))
        circle = Image.new("L", (legacy, legacy), 0)
        ImageDraw.Draw(circle).ellipse([0, 0, legacy - 1, legacy - 1], fill=255)
        rnd = Image.new("RGBA", (legacy, legacy), (0, 0, 0, 0))
        rnd.paste(render("marquee-icon-maskable.svg", legacy), (0, 0), circle)
        made.append(save(rnd, ANDROID, f"mipmap-{dens}", "ic_launcher_round.png"))
        made.append(save(render("marquee-notification.svg", round(24 * k)), ANDROID, f"drawable-{dens}", "ic_stat_marquee.png"))
    return made


def main() -> None:
    os.makedirs(SVG, exist_ok=True)
    files = mark_files()
    tfiles, wm_size = type_files()
    files.update(tfiles)
    for name, text in files.items():
        if "var(" in text or "<text" in text:
            raise SystemExit(f"{name}: not standalone")
        with open(os.path.join(SVG, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"svg  {name:30s} {len(text):6d} bytes")
    print(f"wordmark box {wm_size[0]:.1f} x {wm_size[1]:.1f} (ratio {wm_size[0] / wm_size[1]:.3f})")
    for p in rasters():
        print("png ", os.path.relpath(p, ROOT))


if __name__ == "__main__":
    main()
