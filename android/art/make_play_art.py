"""Store-style art for the Android app (the GitHub README and release page), from branding/png.

* icon-512.png: 512 x 512, full square (Play rounds the corners itself), the
  graphite tile's gradient with the bars at the same size and place as on the tile.
* feature-graphic.png: 1024 x 500, the GitHub social preview scaled and trimmed.

Run with any Python that has Pillow:  python android/art/make_play_art.py
"""
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
PNG = HERE.parent.parent / "branding" / "png"
TOP, BOTTOM = (0x1D, 0x21, 0x29), (0x0C, 0x0E, 0x12)  # the tile's gradient (fixed logo colours)


def gradient(w: int, h: int) -> Image.Image:
    col = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        col.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)))
    return col.resize((w, h))


def bars_bbox(im: Image.Image) -> tuple:
    """Where the bars sit on the rounded tile: the bright (non-background) pixels."""
    rgba = im.convert("RGBA")
    mask = Image.new("L", rgba.size, 0)
    px, mp = rgba.load(), mask.load()
    for y in range(rgba.size[1]):
        for x in range(rgba.size[0]):
            r, g, b, a = px[x, y]
            if a > 200 and max(r, g, b) > 120:
                mp[x, y] = 255
    return mask.getbbox()


def icon() -> Image.Image:
    tile = Image.open(PNG / "icon-512.png").convert("RGBA")
    box = bars_bbox(tile)                       # bars' place on the 512 tile
    bars = tile.crop(box)
    # keep only the bars (drop the tile behind them) by their brightness
    alpha = bars.convert("L").point(lambda v: 255 if v > 120 else int(max(0, v - 40) * 255 / 80) if v > 40 else 0)
    bars.putalpha(alpha)
    out = gradient(512, 512).convert("RGBA")
    out.alpha_composite(bars, (box[0], box[1]))
    return out.convert("RGB")


def feature() -> Image.Image:
    src = Image.open(PNG / "social-preview-1280x640.png").convert("RGB")
    scaled = src.resize((1024, 512), Image.LANCZOS)
    return scaled.crop((0, 6, 1024, 506))


if __name__ == "__main__":
    icon().save(HERE / "icon-512.png", optimize=True)
    feature().save(HERE / "feature-graphic.png", optimize=True)
    print("wrote icon-512.png and feature-graphic.png")
