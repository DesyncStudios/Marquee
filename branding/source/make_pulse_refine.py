"""Pulse refinement board -> branding/directions/marquee-logo-pulse.html

    py -3 branding/source/make_pulse_refine.py

Four ways to draw the Pulse mark, three names to pair it with, and mockups
that switch to the picked combination. Reuses the first board's styles.
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_mix_concepts as base  # noqa: E402
from pulse_mark import VARIANTS, inner  # noqa: E402

OUT = os.path.join(os.path.dirname(HERE), "directions", "marquee-logo-pulse.html")
TILE, EDGE = base.TILE, base.EDGE
REC_MARK, REC_NAME = "stems", "geist"

NAMES = {
    "geist": ("Geist", "The interface's own font, semibold and tight. Quiet, so the mark does the talking."),
    "mono": ("Geist Mono", "The font of the live numbers. Leans all the way into the control room."),
    "serif": ("Instrument Serif", "The cinema serif against the technical bars: both halves of the Mix in one lockup."),
}


def svg(v: str, size: int, *, tile: bool = True, cls: str = "", live: bool = False, label: str | None = None,
        x: float | None = None, y: float | None = None) -> str:
    d = "full" if size >= 40 else "small"
    body = (TILE + (EDGE if d == "full" else "") if tile else "") + inner(v, d)
    aria = f'role="img" aria-label="{label}"' if label else 'aria-hidden="true"'
    data = f' data-live="1" data-tile="{1 if tile else 0}"' if live else ""
    pos = f' x="{x}" y="{y}"' if x is not None else ""
    return f'<svg class="mk {cls}"{pos} width="{size}" height="{size}" viewBox="0 0 64 64" {aria}{data}>{body}</svg>'


def wm(px: int) -> str:
    return f'<span class="wm" style="--wm-size:{px}px">Marquee</span>'


def variant_row(i: int, k: str) -> str:
    v = VARIANTS[k]
    rec = ' <span class="rec">Recommended</span>' if k == REC_MARK else ""
    sizes = "".join(f'<figure class="sz">{svg(k, s)}<figcaption>{s}</figcaption></figure>' for s in (64, 32, 16))
    return f"""
  <article class="vrow" id="mark-{k}" aria-labelledby="vh-{k}">
    <div class="vhead"><span class="tag">{i}</span><div><h3 id="vh-{k}">{v["name"]}{rec}</h3><p class="note">{v["line"]}</p></div></div>
    <div class="vstage dk">{svg(k, 132, tile=False, cls="big", label=f"Pulse, {v['name']}, on dark")}</div>
    <div class="vsizes dk">{sizes}<figure class="sz">{svg(k, 64, cls="alive")}<figcaption>moving</figcaption></figure></div>
    <div class="vpaper lt">{svg(k, 72, tile=False, cls="one")}{svg(k, 24, tile=False, cls="one")}<span class="cap">One colour</span></div>
  </article>"""


def name_card(k: str) -> str:
    title, line = NAMES[k]
    rec = ' <span class="rec">Recommended</span>' if k == REC_NAME else ""
    return f"""
  <article class="ncard" data-wm="{k}" aria-labelledby="nh-{k}">
    <div class="nstage dk"><div class="lockup">{svg(REC_MARK, 40)}{wm(28)}</div></div>
    <div class="npaper lt"><div class="lockup">{svg(REC_MARK, 40)}{wm(28)}</div></div>
    <h3 id="nh-{k}">{title}{rec}</h3><p class="note">{line}</p>
  </article>"""


def social() -> str:
    # GitHub social preview, 1280 x 640: the cover's pulse along the bottom.
    hours = [22, 14, 18, 30, 26, 12, 6, 4, 3, 3, 4, 5, 6, 8, 9, 10, 12, 14, 18, 26, 38, 52, 60, 46]
    bars = []
    pitch, w = 1280 / 64, 12
    for i in range(64):
        h = hours[(i * 24) // 64] * 1.6 + (i % 3) * 3
        op = 0.18 + 0.5 * h / 100
        bars.append(f'<rect x="{i * pitch + 4:.1f}" y="{600 - h:.1f}" width="{w}" height="{h:.1f}" rx="6" opacity="{op:.2f}"/>')
    return f"""<svg class="social" viewBox="0 0 1280 640" role="img" aria-label="GitHub social preview">
      <rect class="soc-bg" width="1280" height="640"/>
      <g class="soc-bars">{"".join(bars)}</g>
      {svg(REC_MARK, 176, live=True, x=112, y=196)}
      <text class="wm-svg" x="324" y="318">Marquee</text>
      <text class="soc-tag" x="328" y="382">A live admin console and Discord bot for Jellyfin.</text>
    </svg>"""


def in_use() -> str:
    k = REC_MARK
    mark_opts = "".join(
        f'<label class="opt"><input type="radio" name="pick-mark" id="pick-mark-{v}" value="{v}"{" checked" if v == k else ""}>'
        f'<span>{i} · {VARIANTS[v]["name"]}</span></label>' for i, v in enumerate(VARIANTS, 1))
    name_opts = "".join(
        f'<label class="opt"><input type="radio" name="pick-name" id="pick-name-{n}" value="{n}"{" checked" if n == REC_NAME else ""}>'
        f'<span>{NAMES[n][0]}</span></label>' for n in NAMES)
    tints = (f'<figure class="tint dk">{svg(k, 44, live=True)}<figcaption>Idle</figcaption></figure>' + "".join(
        f'<figure class="tint dk on-tint" style="--mk-tile:var({var})">{svg(k, 44, live=True)}<figcaption>{label}</figcaption></figure>'
        for var, label in (("--tint-1", "Warm poster"), ("--tint-2", "Green poster"), ("--tint-3", "Blue poster"))))
    tab = (f'<div class="tab on">{svg(k, 16, live=True)}<span class="tt">Home · Marquee</span><span class="x" aria-hidden="true">×</span></div>'
           '<div class="tab"><span class="ph"></span><span class="tt">Jellyfin</span></div>')
    return f"""
<section class="inuse" id="inuse" data-wm="{REC_NAME}" aria-labelledby="h-inuse">
  <header class="sec-head"><h2 id="h-inuse">Try it where it lives</h2>
    <p class="note">Pick a mark and a name; every mockup below switches to it.</p></header>
  <div class="pickers">
    <fieldset class="seg"><legend>Mark</legend>{mark_opts}</fieldset>
    <fieldset class="seg"><legend>Name</legend>{name_opts}</fieldset>
  </div>
  <div class="lives">
    <div class="cell tabs-cell">
      <div class="tabs tabs-d dk">{tab}</div>
      <div class="tabs tabs-l dk">{tab}</div>
      <p class="note">Browser tabs, dark and light.</p>
    </div>
    <div class="cell rail-cell">
      <div class="rail"><div class="rail-head dk">{svg(k, 28, live=True)}{wm(18)}</div>
        <div class="rail-item on">Home</div><div class="rail-item">Live server</div><div class="rail-item">Libraries</div></div>
      <div class="tints"><p class="note">While something plays, the tile takes the poster's colour and the bars go white.</p><div class="tint-row">{tints}</div></div>
    </div>
    <div class="cell discord dk">
      <div class="d-msg"><span class="d-av">{svg(k, 40, live=True)}</span>
        <div class="d-body"><div class="d-author"><b>Marquee</b><span class="d-bot">APP</span><span class="d-time">Today at 21:04</span></div>
          <div class="d-embed"><div class="d-e-author">{svg(k, 20, live=True)}<span>Now playing</span></div>
            <div class="d-e-title">Henke started Supernatural</div>
            <div class="d-e-body">Season 3 · Episode 4 · Moonfin for Android · Direct play</div></div></div></div>
    </div>
    <div class="cell phone dk">
      <div class="app"><span class="ic ios">{svg(k, 60, live=True)}</span><span class="al">Marquee</span></div>
      <div class="app"><span class="ic round">{svg(k, 60, live=True)}</span><span class="al">Marquee</span></div>
      <div class="app"><span class="ic ph"></span><span class="al">Files</span></div>
      <div class="app"><span class="ic ph round"></span><span class="al">Clock</span></div>
    </div>
    <div class="cell social-cell dk">{social()}<p class="note">The GitHub social preview, for when the project goes public.</p></div>
  </div>
</section>"""


CSS = base.CSS + r"""
.mk .st { fill: var(--mk-ink); }
.mk.one { --mk-sig: var(--mk-ink); }
.mk .m1 { fill: color-mix(in srgb, var(--mk-ink) 67%, var(--mk-sig)); }
.mk .m2 { fill: color-mix(in srgb, var(--mk-ink) 33%, var(--mk-sig)); }
.lt .lockup .mk .m1, .dk .mk .m1 { fill: color-mix(in srgb, var(--mk-ink) 67%, var(--mk-sig)); }
.wm { font-size: var(--wm-size, 20px); }
[data-wm="geist"] .wm { font-family: var(--f-ui); font-weight: 600; letter-spacing: -.035em; }
[data-wm="mono"] .wm { font-family: var(--f-mono); font-weight: 500; letter-spacing: -.035em; }
[data-wm="serif"] .wm { font-family: var(--f-display); font-weight: 400; letter-spacing: -.005em; font-size: calc(var(--wm-size, 20px) * 1.2); }

.sec-head { display: grid; gap: 4px; }
.sec-head h2 { margin: 0; font: 600 24px/30px var(--f-ui); letter-spacing: -.03em; }
.marks, .names, .inuse { border-top: 1px solid var(--line); padding-top: 32px; display: grid; gap: 22px; min-width: 0; }
.rec { display: inline-block; vertical-align: 2px; margin-left: 8px; font: 500 10px/16px var(--f-mono); letter-spacing: .1em; text-transform: uppercase;
  color: var(--signal); background: var(--signal-wash); border-radius: 999px; padding: 1px 8px; }

.vrow { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, .9fr) minmax(0, 1.3fr) minmax(0, .8fr); gap: 14px; align-items: stretch; }
.vhead { display: flex; gap: 12px; align-items: flex-start; padding-top: 4px; min-width: 0; }
.vhead h3 { margin: 0 0 4px; font: 600 18px/24px var(--f-ui); letter-spacing: -.02em; }
.vstage, .vsizes, .vpaper { border-radius: 16px; min-height: 168px; position: relative; }
.vstage { background: var(--fx-stage); border: 1px solid var(--fx-stage-edge); display: grid; place-items: center; }
.vstage .big { width: min(132px, 70%); height: auto; }
.vsizes { background: var(--fx-stage); border: 1px solid var(--fx-stage-edge); display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-evenly; gap: 14px; padding: 18px 14px; align-content: center; }
.vpaper { background: var(--fx-paper); border: 1px solid var(--fx-paper-edge); display: flex; align-items: center; justify-content: center; gap: 18px; padding: 16px 16px 34px; }

.names-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.ncard { display: grid; gap: 10px; align-content: start; min-width: 0; }
.ncard h3 { margin: 4px 0 0; font: 600 16px/22px var(--f-ui); letter-spacing: -.02em; }
.nstage, .npaper { border-radius: 16px; min-height: 120px; display: grid; place-items: center; padding: 16px; overflow: hidden; }
.nstage { background: var(--fx-stage); border: 1px solid var(--fx-stage-edge); }
.npaper { background: var(--fx-paper); border: 1px solid var(--fx-paper-edge); }
.lt .lockup .mk { --mk-ink: var(--fx-ink-d); --mk-sig: var(--fx-sig-d); }

.pickers { display: flex; flex-wrap: wrap; gap: 14px 28px; }
.seg { border: 0; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-width: 0; }
.seg legend { float: left; margin-right: 8px; font: 500 11px/30px var(--f-mono); letter-spacing: .12em; text-transform: uppercase; color: var(--subtle); }
.opt { position: relative; }
.opt input { position: absolute; opacity: 0; inset: 0; margin: 0; cursor: pointer; }
.opt span { display: block; padding: 5px 12px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); font-size: 13px; line-height: 18px; color: var(--muted); cursor: pointer; }
.opt input:checked + span { background: var(--signal-wash); border-color: transparent; color: var(--signal); font-weight: 500; }
.opt input:focus-visible + span { outline: 2px solid var(--signal); outline-offset: 2px; }
.opt:hover span { color: var(--ink); }

.social-cell { grid-column: 1 / -1; }
.social { width: 100%; height: auto; border-radius: 12px; display: block; border: 1px solid var(--fx-stage-edge); }
.soc-bg { fill: var(--fx-stage); }
.soc-bars { fill: var(--fx-sig-d); }
.wm-svg { fill: var(--fx-ink-d); font-size: 118px; }
[data-wm="geist"] .wm-svg { font-family: var(--f-ui); font-weight: 600; letter-spacing: -.035em; }
[data-wm="mono"] .wm-svg { font-family: var(--f-mono); font-weight: 500; letter-spacing: -.035em; }
[data-wm="serif"] .wm-svg { font-family: var(--f-display); font-weight: 400; font-size: 142px; }
.soc-tag { fill: var(--fx-muted-d); font: 400 34px var(--f-ui); }

@media (prefers-reduced-motion: no-preference) {
  .alive .bar:not(.st) { transform-box: fill-box; transform-origin: 50% 100%; animation: level 1.3s ease-in-out infinite alternate; animation-delay: calc(var(--i) * -0.37s); }
}
@media (max-width: 900px) {
  .vrow { grid-template-columns: minmax(0, .9fr) minmax(0, 1.3fr) minmax(0, .8fr); } .vhead { grid-column: 1 / -1; }
}
@media (max-width: 700px) { .vrow { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } .vsizes { grid-column: 1 / -1; grid-row: 2; }
  .names-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 560px) { .vrow { grid-template-columns: minmax(0, 1fr); } }
"""

JS = r"""
(function () {
  var MARKS = __MARKS__, TILE = __TILE__, EDGE = __EDGE__;
  var root = document.getElementById('inuse');
  function paint(v) {
    root.querySelectorAll('svg.mk[data-live]').forEach(function (s) {
      var full = +s.getAttribute('width') >= 40, tile = s.getAttribute('data-tile') !== '0';
      s.innerHTML = (tile ? TILE + (full ? EDGE : '') : '') + MARKS[v][full ? 'full' : 'small'];
    });
  }
  root.addEventListener('change', function (e) {
    if (e.target.name === 'pick-mark') paint(e.target.value);
    if (e.target.name === 'pick-name') root.setAttribute('data-wm', e.target.value);
  });
  var m = root.querySelector('input[name="pick-mark"]:checked'), n = root.querySelector('input[name="pick-name"]:checked');
  if (m && m.value !== '__REC__') paint(m.value);
  if (n) root.setAttribute('data-wm', n.value);
})();
"""


def page() -> str:
    marks_js = json.dumps({k: {"full": inner(k, "full"), "small": inner(k, "small")} for k in VARIANTS})
    js = (JS.replace("__MARKS__", marks_js).replace("__TILE__", json.dumps(TILE))
          .replace("__EDGE__", json.dumps(EDGE)).replace("__REC__", REC_MARK))
    rows = "".join(variant_row(i, k) for i, k in enumerate(VARIANTS, 1))
    names = "".join(name_card(k) for k in NAMES)
    return (
        '<title>Marquee Pulse Logo</title>\n'
        '<meta name="claude:viewport-fit-sides" content="cover">\n'
        '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700'
        '&family=Geist+Mono:wght@400;500&family=Instrument+Serif&display=swap">\n'
        f"<style>{CSS}</style>\n{base.DEFS}\n"
        '<main class="wrap">\n'
        '  <div class="intro">\n'
        '    <p class="eyebrow">Marquee · Pulse, refined</p>\n'
        '    <h1>Pulse: four ways to draw it</h1>\n'
        '    <p>The pulse strip’s bars, arranged into an M. On the first board it read as a bar chart before it read as an M, so each version below fixes that a different way. After the marks come three fonts for the name, then the mockups, which switch to whatever you pick.</p>\n'
        '  </div>\n'
        f'<section class="marks" aria-labelledby="h-marks"><header class="sec-head"><h2 id="h-marks">The mark</h2>'
        '<p class="note">Big on the stage; at 64, 32 and 16 px on its tile; moving; and in one colour on Daylight.</p></header>'
        f'{rows}\n</section>\n'
        f'<section class="names" aria-labelledby="h-names"><header class="sec-head"><h2 id="h-names">The name</h2>'
        f'<p class="note">Shown with {VARIANTS[REC_MARK]["name"]}. The final files turn the letters into outlines, so no font is needed to show them.</p></header>'
        f'<div class="names-grid">{names}</div></section>\n'
        f'{in_use()}\n'
        '</main>\n'
        f'<script>{js}</script>\n'
    )


if __name__ == "__main__":
    html = page()
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    print("wrote", OUT, len(html), "bytes")
