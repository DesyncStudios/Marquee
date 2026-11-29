"""Build desktop/marquee.ico (the exe's icon) from the Pulse logo PNGs.

The small sizes use the 5-bar small mark drawn for 16-48 px; the large ones
are scaled down from the 512 px tile, so every size stays crisp.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PNG = ROOT / "branding" / "png"
OUT = Path(__file__).resolve().parent / "marquee.ico"


def main() -> None:
    big = Image.open(PNG / "icon-512.png").convert("RGBA")
    frames = {s: Image.open(PNG / f"favicon-{s}.png").convert("RGBA") for s in (16, 32, 48)}
    frames[24] = frames[32].resize((24, 24), Image.LANCZOS)
    for s in (64, 128, 256):
        frames[s] = big.resize((s, s), Image.LANCZOS)
    sizes = sorted(frames)
    first = frames[sizes[-1]]
    first.save(OUT, format="ICO", sizes=[(s, s) for s in sizes],
               append_images=[frames[s] for s in sizes[:-1]])
    print(f"wrote {OUT} ({', '.join(str(s) for s in sizes)} px)")


if __name__ == "__main__":
    main()
