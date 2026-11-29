# Marquee brand files

The logo is **Pulse**: the bars of the live pulse strip arranged into an M, the low centre bar in cyan for "now". The name is set in **Geist SemiBold**, tracked −0.035 em, in sentence case. Every file is generated from one set of coordinates (`source/pulse_mark.py`, the "even" drawing), and every SVG has its letters outlined, so nothing needs the font installed.

Colours: white bars `#ECEEF2` with a cyan centre bar `#3FD0FF` on a dark graphite tile (`#1D2129` → `#0C0E12`). On light grounds without a tile: ink `#111317` with `#0A6F94`.

## Which file to use

| Need | File |
|---|---|
| Tile icon, 40 px and up (pages, about box) | `svg/marquee-icon.svg` |
| Tile icon, 32 px and down (favicon, sidebar, headers) | `svg/marquee-icon-small.svg` |
| The mark alone, on dark / on light / 32 px and down | `svg/marquee-mark.svg`, `svg/marquee-mark-light.svg`, `svg/marquee-mark-small.svg` |
| One colour (print, stamps, embroidery) | `svg/marquee-mono-white.svg`, `svg/marquee-mono-ink.svg` |
| The name alone, white / ink | `svg/marquee-wordmark.svg`, `svg/marquee-wordmark-ink.svg` |
| Tile + name, on dark / on light | `svg/marquee-lockup.svg`, `svg/marquee-lockup-ink.svg`; `png/lockup-1200.png`, `png/lockup-ink-1200.png` |
| Tile above the name (splash, square spaces) | `svg/marquee-lockup-stacked.svg`, `png/lockup-stacked-600.png` |
| Square full-bleed icon (avatars, iOS) | `svg/marquee-icon-square.svg`, `png/apple-touch-icon.png` (opaque, 180 px) |
| PWA icons | `png/icon-192.png`, `png/icon-512.png`; maskable: `svg/marquee-icon-maskable.svg`, `png/icon-maskable-*.png` |
| Browser favicon bundle | `png/favicon.ico` (16, 32, 48), `png/favicon-16.png`, `png/favicon-32.png` |
| Discord bot avatar, GitHub avatar | `png/avatar-1024.png` |
| Discord bot banner (5:2) | `png/discord-banner-1500x600.png`: the GitHub social preview, unchanged, at Discord's banner shape |
| GitHub social preview (repo Settings → Social preview) | `png/social-preview-1280x640.png` |
| Android launcher layers and round/legacy icons | `android/mipmap-*/` |
| Android status-bar / notification icon (white) | `svg/marquee-notification.svg`, `android/drawable-*/ic_stat_marquee.png` |

The mark has two drawings: seven bars for 40 px and up, five heavier bars for 32 px and down, where seven would blur together.

The wordmark's box is padded above by the depth of the "q", so its capitals sit on the box's centre line: centre it vertically next to the tile and it lines up.

## Rules

- Keep clear space of half the tile's width on every side.
- Don't recolour the bars, change their heights, add effects, or set the name in another font.
- The tile is always dark, in light and dark themes. In the app the sidebar tile may take the playing poster's colour (the design system's `.is-playing`); static files never change.

## Setting the Discord bot's picture

Discord doesn't take the avatar from Marquee; set it once in the Developer Portal:

1. https://discord.com/developers/applications → your Marquee app.
2. **General Information → App Icon** → upload `png/avatar-1024.png`.
3. **Bot → Icon** → upload the same file. **Bot → Banner** → upload `png/discord-banner-1500x600.png`. Save.

## Rebuilding the files

```bash
# from the repository root; needs fontTools, uharfbuzz, cairosvg + libcairo and Pillow,
# easiest in a throwaway container:
docker run --rm -u 0 -v "$PWD/branding:/work" -w /work --entrypoint sh python:3.12-slim -c \
  "apt-get update -qq && apt-get install -y -qq libcairo2 >/dev/null && \
   pip install -q cairosvg pillow fonttools uharfbuzz && python source/pulse_assets.py"
```

The first run fetches Geist (SIL Open Font License, see `OFL-Geist.txt`) from Google Fonts into `source/fonts/`.

Copy updated files into `app/web/static/img/` (and `marquee-icon-small.svg` to `app/web/static/favicon.svg`), then bump the `?v=` number in `index.html` and `app/main.py` so browsers fetch them. The app currently maps: `marquee.svg` = icon-small, `marquee-full.svg` and `marquee-icon.svg` = icon, `marquee-icon-compact.svg` = icon-square, `marquee-maskable.svg` = icon-maskable, `marquee-wordmark.svg` and `marquee-wordmark-white.svg` = wordmark.

The Discord banner is `source/discord-banner.html` (the social preview SVG placed on a 1500 × 600 page) rendered by a browser. With Microsoft Edge on Windows, from the `branding` folder:

```powershell
& "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe" --headless=new --hide-scrollbars --force-device-scale-factor=1 --window-size=1500,600 --screenshot="$PWD\png\discord-banner-1500x600.png" "$PWD\source\discord-banner.html"
```

## Other folders

- `source/make_mix_concepts.py` and `source/make_pulse_refine.py` build the two concept boards in `directions/`.
- `design-system/` generates the published design system (`make_ds.py`).
- `retired-deco/` holds the first identity (the Deco marquee sign and Federo wordmark) and its scripts, kept for reference. Don't run those scripts from there; they expect their old location.
