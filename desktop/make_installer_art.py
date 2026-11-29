"""Draw the installer's artwork (Inno Setup wants BMPs) from the Pulse logo.

* Wizard image (the tall panel on the Welcome and Finished pages): graphite,
  the logo tile, "Marquee" in Geist SemiBold, a quiet tagline and a thin cyan
  play-head line, at 100 %, 150 % and 200 % scale.
* Small image (top-right of the other pages): the logo tile alone, with real
  transparency so it sits right on a light or a dark wizard.

The logo keeps its fixed colours (graphite tile, white bars, cyan centre bar).
Output goes to desktop/build/installer/.
"""
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "build" / "installer"
TILE = ROOT / "branding" / "png" / "icon-512.png"
SMALL_TILE = ROOT / "branding" / "png" / "favicon-48.png"
FONT = ROOT / "app" / "render" / "fonts" / "Geist-600.ttf"
FONT_UI = ROOT / "app" / "render" / "fonts" / "Geist-400.ttf"

GROUND = (11, 12, 15)
SURFACE = (18, 20, 25)
INK = (236, 238, 242)
MUTED = (134, 140, 153)
SIGNAL = (63, 208, 255)


def wizard(scale: float) -> Image.Image:
    w, h = round(164 * scale), round(314 * scale)
    im = Image.new("RGB", (w, h), GROUND)
    # a soft lift toward the top, like the app's stage
    top = Image.new("RGB", (w, h), SURFACE)
    mask = Image.linear_gradient("L").resize((w, h)).point(lambda v: int((255 - v) * 0.9))
    im = Image.composite(top, im, mask)
    d = ImageDraw.Draw(im)
    tile_px = round(64 * scale)
    tile = Image.open(TILE).convert("RGBA").resize((tile_px, tile_px), Image.LANCZOS)
    x0 = round(24 * scale)
    y_tile = round(96 * scale)
    im.paste(tile, (x0, y_tile), tile)
    name_f = ImageFont.truetype(str(FONT), round(22 * scale))
    # the wordmark's tight tracking (-0.035 em); prefix widths keep the kerning
    word, track, yw = "Marquee", -0.035 * 22 * scale, y_tile + tile_px + round(18 * scale)
    for i, ch in enumerate(word):
        d.text((x0 + d.textlength(word[:i], font=name_f) + i * track, yw), ch, font=name_f, fill=INK)
    tag_f = ImageFont.truetype(str(FONT_UI), round(10.5 * scale))
    ty = y_tile + tile_px + round(50 * scale)
    for line in ("A live admin console and", "Discord bot for your", "Jellyfin server."):
        d.text((x0, ty), line, font=tag_f, fill=MUTED)
        ty += round(15 * scale)
    # a thin play-head along the bottom: track, cyan progress, white knob
    yb = h - round(28 * scale)
    th = max(2, round(2 * scale))
    d.rounded_rectangle([x0, yb - th // 2, w - x0, yb + th // 2], radius=th, fill=(35, 38, 46))
    fx = x0 + (w - 2 * x0) * 0.42
    d.rounded_rectangle([x0, yb - th // 2, fx, yb + th // 2], radius=th, fill=SIGNAL)
    r = round(4 * scale)
    d.ellipse([fx - r, yb - r, fx + r, yb + r], fill=INK)
    return im


def small(px: int) -> Image.Image:
    src = SMALL_TILE if px <= 64 else TILE
    tile = Image.open(src).convert("RGBA").resize((px, px), Image.LANCZOS)
    return tile


def save_bmp32(im: Image.Image, path: Path) -> None:
    """32-bit BMP with a real alpha channel (Pillow's BMP writer drops it).
    Inno Setup reads it with WizardImageAlphaFormat=defined."""
    im = im.convert("RGBA")
    w, h = im.size
    rows = []
    px = im.load()
    for y in range(h - 1, -1, -1):  # BMP rows run bottom-up
        rows.append(b"".join(struct.pack("BBBB", *(lambda c: (c[2], c[1], c[0], c[3]))(px[x, y])) for x in range(w)))
    data = b"".join(rows)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(data), 2835, 2835, 0, 0)
    head = struct.pack("<2sIHHI", b"BM", 14 + len(info) + len(data), 0, 0, 14 + len(info))
    path.write_bytes(head + info + data)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for pct, scale in ((100, 1.0), (150, 1.5), (200, 2.0)):
        wizard(scale).save(OUT / f"wizard-{pct}.bmp")
    for pct, px in ((100, 55), (150, 83), (200, 110)):
        save_bmp32(small(px), OUT / f"small-{pct}.bmp")
    print(f"wrote installer art to {OUT}")


if __name__ == "__main__":
    main()
