/* Marquee — the Mix look: Home, Live server, and the live bits of the shell
   (brand tile, phone tab bar). Loaded after app.js and uses its helpers:
   $, $$, api, escapeHtml, icon, fmtNum, fmtHours, tsAgo, toast, HOUR12,
   loadDashboard, loadHomeSeerr, openHomeCustomize, openDrivesSettings.
   Components and tokens come from mix.css (the design system); page layout
   from mix-app.css. */
"use strict";

const MX = {
  server: "",        // Jellyfin server name, for the status sentence
  version: "",
  dash: null,        // last /dashboard response
  days: 30,
  sessions: [],
  diag: {},
  mode: "",          // live feed: websocket | polling
  health: null,      // /storage/health
  stats: null,       // /statistics?days=30
  feed: [],          // /activity rows, newest first
  seerrPending: 0,
  through: [],       // [{t, mbps, n, direct}] samples, newest last
  focus: "",         // session key shown on the banner
  pinned: false,     // a stream was picked by hand: the banner stays on it
  spotShape: "",
  spotIdx: 0,        // which new arrival the banner shows when nothing plays
  spotAt: 0,         // when the banner last moved on
  spotHover: false,
  meta: {},          // item id -> Jellyfin details (overview, genres, rating), fetched once
  postStart: 0,      // first poster shown in Recently added
  seen: new Set(),   // session keys already logged as "start"
  liveLog: [],       // starts seen this visit (event log)
};
const MX_SAMPLES = 90;           // 3 minutes at one sample per 2 s
const MX_PEOPLE = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)"];
const MX_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/* ------------------------------------------------------------- helpers */
const mxEsc = (s) => escapeHtml(s == null ? "" : String(s));
function mxKey(n) { return String((n && (n.session_id || n.id)) || "") + "|" + ((n && n.user) || ""); }
function mxMbps(n) { const v = Number(n.bitrate_mbps); return Number.isFinite(v) && v > 0 ? v : (parseFloat(n.bitrate) || 0); }
function mxColor(name) { let h = 0; for (const ch of String(name || "?")) h = (h * 31 + ch.codePointAt(0)) >>> 0; return MX_PEOPLE[h % MX_PEOPLE.length]; }
function mxAvatar(name, url) {
  const init = mxEsc((String(name || "?").trim()[0] || "?").toUpperCase());
  return `<span class="mq-avatar" style="background:${mxColor(name)}">${init}${url ? `<img src="${mxEsc(url)}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>`;
}
function mxClock(d) { try { return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", hour12: HOUR12 }); } catch (e) { return ""; } }
function mxWhen(iso) {
  if (!iso) return "";
  const d = new Date(iso); if (isNaN(d)) return "";
  const today = new Date(); const same = d.toDateString() === today.toDateString();
  const day = same ? "" : d.toLocaleDateString([], { month: "short", day: "numeric" }) + " ";
  return day + mxClock(d);
}
function mxSpark(vals, cls, w, h) {
  w = w || 160; h = h || 26;
  vals = (vals || []).map((v) => Number(v) || 0);
  if (vals.length < 2) vals = [0, 0];
  const mx = Math.max(...vals), mn = Math.min(...vals);
  const pts = vals.map((v, i) => [i * w / (vals.length - 1), h - 2 - (v - mn) / ((mx - mn) || 1) * (h - 6)]);
  const d = "M" + pts.map((p) => p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" L");
  return `<svg class="mq-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><path class="area ${cls}" d="${d} L${w} ${h} L0 ${h}Z"/><path class="line ${cls}" d="${d}" vector-effect="non-scaling-stroke" style="stroke-width:1.6"/></svg>`;
}
function mxEmpty(ic, title, text) { return `<div class="mq-empty">${icon(ic)}<h3>${mxEsc(title)}</h3><p>${mxEsc(text)}</p></div>`; }
function mxGo(view) { const b = document.querySelector(`.side-item[data-view="${view}"]`); if (b) b.click(); }
function mxSub(n) {
  if (n.type === "Episode" && n.season !== "" && n.episode !== "") return `Season ${n.season} · Episode ${n.episode}${n.title ? " · " + n.title : ""}`;
  if (n.type === "Audio") return n.series || "";
  return n.year ? String(n.year) : "";
}
function mxTitle(n) { return n.type === "Episode" && n.series ? n.series : (n.type === "Audio" ? n.display_title : n.title || n.display_title || ""); }
function mxWatching(list) { return new Set((list || []).map((n) => n.user || "?")).size; }


/* ------------------------------------------------------- verdict + issues */
function mxIssues() {
  const out = [];
  const diag = MX.diag || {};
  if (diag.jellyfin_error) {
    const badKey = /Unauthorized/i.test(diag.jellyfin_error);
    out.push({ sev: "crit", title: badKey ? "Jellyfin rejected the API key" : "Jellyfin isn't answering",
      text: badKey ? "Set a valid API key in Settings." : "Marquee keeps retrying and fills this in when it's back.", go: badKey ? "settings" : "" });
  }
  const h = MX.health;
  if (h && h.severity && h.severity !== "ok" && h.severity !== "info") {
    const bad = (h.arrays || []).filter((a) => a.severity === h.severity);
    const a = bad[0];
    out.push({ sev: h.severity === "crit" ? "crit" : "warn",
      title: a ? `Array ${a.name} is ${a.status}` : (h.summary || "A drive needs a look"),
      text: a && a.status === "degraded" ? `${a.active_disks} of ${a.raid_disks} drives in sync. Your files are readable; replace the failed drive soon.` : (h.summary || ""),
      drives: true });
  }
  if (MX.seerrPending) out.push({ sev: "info", title: `${MX.seerrPending} Seerr request${MX.seerrPending === 1 ? "" : "s"} waiting`, text: "", go: "seerr" });
  return out;
}
function mxSentence(onArt) {
  const name = MX.server || "Your server";
  const issues = mxIssues().filter((i) => i.sev !== "info");
  const cls = "mq-sentence" + (onArt ? " mq-sentence--on-art" : "");
  if (issues.length) {
    const i = issues[0];
    return `<p class="${cls} mq-sentence--${i.sev}"><b>${mxEsc(i.title)}.</b> ${mxEsc(i.text)}</p>`;
  }
  const n = mxWatching(MX.sessions);
  const watching = n === 0 ? "Nobody is watching" : n === 1 ? "1 person is watching" : `${n} people are watching`;
  const h = MX.health;
  const drives = h && (h.md_available || h.drive_health_available) ? ", the drives are fine" : "";
  const pending = MX.seerrPending ? `, and ${MX.seerrPending} request${MX.seerrPending === 1 ? " is" : "s are"} waiting` : ", and nothing needs you";
  return `<p class="${cls}"><b>${mxEsc(name)} is healthy.</b> ${watching}${drives}${pending}.</p>`;
}
function mxAttention() {
  const items = mxIssues();
  if (!items.length) return `<div class="mq-attention">${icon("check")}<div><b>Nothing needs your attention</b>You'll hear it here and in Discord the moment something does.</div></div>`;
  const worst = items.some((i) => i.sev === "crit") ? "crit" : items.some((i) => i.sev === "warn") ? "warn" : "";
  const li = items.map((i, k) => `<li><a href="#" data-mx-issue="${k}">${mxEsc(i.title)}</a></li>`).join("");
  return `<div class="mq-attention${worst ? " mq-attention--" + worst : ""}">${icon(worst ? "alert" : "info")}<div><b>${items.length === 1 ? "1 thing needs you" : items.length + " things need you"}</b><ul>${li}</ul></div></div>`;
}
function mxBindAttention(root) {
  const items = mxIssues();
  root.querySelectorAll("[data-mx-issue]").forEach((a) => (a.onclick = (e) => {
    e.preventDefault();
    const i = items[Number(a.dataset.mxIssue)]; if (!i) return;
    if (i.drives) openDrivesSettings(); else if (i.go) mxGo(i.go);
  }));
}

/* ----------------------------------------------------------- brand tile */
// The logo keeps its colours; while someone is watching, its bars move gently.
function mxBrand() {
  const playing = (MX.sessions || []).some((n) => !n.is_paused);
  $$(".mq-brand-mark").forEach((el) => el.classList.toggle("is-playing", playing));
  const live = document.getElementById("nav-live");
  if (live) live.className = "mq-live" + (MX.mode === "polling" ? " mq-live--polling" : "");
  if (typeof mxRailCard === "function") mxRailCard();
}

/* ================================================================ HOME */
// Home opens with the Spotlight, a Media Bar-style banner. While people watch it
// shows each stream in turn (click one on the right to keep it there); when
// nothing plays it rotates through what's new. Artwork shows as itself: the
// interface never takes its colour.
const MX_SPOT_MS = 9000;
function mxFocus() {
  const list = MX.sessions || [];
  if (!list.length) return null;
  const pinned = list.find((n) => mxKey(n) === MX.focus);
  if (!pinned) MX.pinned = false;
  return pinned || list.find((n) => !n.is_paused) || list[0];
}
// On a desktop the page area scrolls, not the window (see mix-app.css).
function mxScroller() { return window.matchMedia("(min-width: 861px)").matches ? document.querySelector(".content") : null; }
function mxScrollY() { const s = mxScroller(); return s ? s.scrollTop : window.scrollY; }
function mxScrollToY(y) { const s = mxScroller(); if (s) s.scrollTop = y; else window.scrollTo(0, y); }
function mxImgFallback(poster) {
  // A missing backdrop falls back to the poster, softened, so the banner is never blank.
  return poster ? ` data-fb="${mxEsc(poster)}" onerror="this.onerror=null;this.classList.add('blur');this.src=this.dataset.fb"` : ` onerror="this.style.visibility='hidden'"`;
}
function mxSpotItems() {
  const list = MX.sessions || [];
  if (list.length) return list.map((n) => ({ key: mxKey(n), n }));
  return ((MX.dash && MX.dash.recently_added) || []).slice(0, 5).map((r) => ({ key: "new|" + r.id, r }));
}
function mxSpotCurrent(items) {
  if (!items.length) return null;
  if (items[0].n) { const f = mxFocus(); return items.find((it) => it.n === f) || items[0]; }
  if ((MX.spotIdx || 0) >= items.length) MX.spotIdx = 0;
  return items[MX.spotIdx || 0];
}
/* Overview, genres, rating and length come from the item page's own call, once per item. */
function mxMeta(id) {
  if (!id) return null;
  if (MX.meta[id] !== undefined) return MX.meta[id];
  MX.meta[id] = null;
  api("GET", "/detail/item?id=" + encodeURIComponent(id))
    .then((d) => { MX.meta[id] = (d && d.meta) || {}; mxPaintSpot(true); })
    .catch(() => { MX.meta[id] = {}; });
  return null;
}
function mxMetaRow(m, extra) {
  m = m || {};
  const mins = m.RunTimeTicks ? Math.round(m.RunTimeTicks / 6e8) : 0;
  const runtime = mins ? (mins >= 60 ? `${Math.floor(mins / 60)} h ${mins % 60} min` : `${mins} min`) : "";
  const score = Number(m.CommunityRating) ? Number(m.CommunityRating).toFixed(1) : "";
  const bits = [...(extra || []).filter(Boolean).map((t) => `<span>${mxEsc(t)}</span>`),
    m.ProductionYear ? `<span>${mxEsc(m.ProductionYear)}</span>` : "",
    m.OfficialRating ? `<span class="spot-badge">${mxEsc(m.OfficialRating)}</span>` : "",
    runtime ? `<span>${mxEsc(runtime)}</span>` : "",
    m.Genres && m.Genres.length ? `<span>${mxEsc(m.Genres.slice(0, 3).join(", "))}</span>` : "",
    score ? `<span class="spot-score">${icon("star")}${mxEsc(score)}</span>` : ""].filter(Boolean);
  return bits.length ? `<div class="spot-meta">${bits.join("")}</div>` : "";
}
function mxSpotHTML() {
  const items = mxSpotItems();
  const cur = mxSpotCurrent(items);
  const server = MX.server || "your server";
  if (!cur) {
    return `<section class="spot spot--quiet" id="mh-spot"><div class="spot-in">
      <span class="spot-eyebrow">${mxEsc(server)}</span><h1>All quiet</h1>
      <p class="spot-ov">Nothing is playing and nothing new has arrived yet. Streams show here the moment someone presses play.</p></div></section>`;
  }
  if (cur.n) {
    const n = cur.n, list = MX.sessions || [];
    const idx = list.indexOf(n);
    const m = mxMeta(n.id) || {};
    const tc = !!n.is_transcode;
    const how = [n.device || n.client, n.video, tc ? "Transcoding" : (n.play_method || "Direct play")].filter(Boolean).join(" · ");
    const host = document.getElementById("mh-spot-host");
    const fit = host && host.clientWidth && host.clientWidth < 900 ? 3 : 4;  // the banner is shorter in a small window
    const sw = list.slice(0, fit).map((s) => {
      const k = mxKey(s);
      const note = s.is_paused ? "Paused" : s.is_transcode ? "Transcode" : "";
      return `<button class="spot-sw${s === n ? " on" : ""}${s.is_transcode ? " tc" : ""}${s.is_paused ? " paused" : ""}" data-mx-focus="${mxEsc(k)}" aria-pressed="${s === n}">
        <img src="${mxEsc(s.backdrop || s.poster)}" alt="" loading="lazy"${mxImgFallback(s.poster)}>
        <span><b>${mxEsc(mxTitle(s))}${s.se ? " · " + mxEsc(s.se) : ""}</b><small><span>${mxEsc(s.user)}</span>${note ? `<span class="spot-note">${note}</span>` : ""}</small>
        <span class="spot-trk"><i data-mx-bar="${mxEsc(k)}" style="--value:${Number(s.percent) || 0}%"></i></span></span></button>`;
    }).join("");
    const more = list.length > fit ? `<button class="spot-more" data-mx-streams>+${list.length - fit} more</button>` : "";
    return `<section class="spot" id="mh-spot">
      <img class="spot-bd" src="${mxEsc(n.backdrop || n.poster)}" alt=""${mxImgFallback(n.poster)}>
      <div class="spot-in">
        <span class="spot-eyebrow"><i class="${n.is_paused ? "paused" : "live"}"></i>${n.is_paused ? "Paused" : "Now playing"}${list.length > 1 ? ` · ${idx + 1} of ${list.length}` : ""}</span>
        <h1>${n.id ? `<a href="#" data-open-kind="item" data-open-id="${mxEsc(n.id)}" data-open-name="${mxEsc(n.display_title)}">${mxEsc(mxTitle(n))}</a>` : mxEsc(mxTitle(n))}</h1>
        ${mxMetaRow(m, [n.type === "Episode" ? mxSub(n) : "", !m.ProductionYear && n.year ? String(n.year) : ""])}
        <div class="spot-watch">${mxAvatar(n.user)}<div class="spot-watch-i"><span><b>${mxEsc(n.user)}</b><small>${how ? "on " + mxEsc(how) : ""}</small><em data-mx-left="${mxEsc(cur.key)}">${mxEsc(n.remaining_h || "")} left</em></span>
          <span class="spot-trk"><i data-mx-bar="${mxEsc(cur.key)}" style="--value:${Number(n.percent) || 0}%"></i></span></div></div>
        <div class="spot-btns"><button class="spot-btn spot-btn--w" data-spot-details="${mxEsc(cur.key)}">Stream details</button>${n.id ? `<button class="spot-btn" data-open-kind="item" data-open-id="${mxEsc(n.id)}" data-open-name="${mxEsc(n.display_title)}">Open item page</button>` : ""}</div>
      </div>
      <div class="spot-side"><div class="spot-side-l"><span>Streaming now</span><span>${list.length}</span></div>${sw}${more}</div>
    </section>`;
  }
  const r = cur.r, m = mxMeta(r.id) || {};
  const others = items.filter((it) => it !== cur).slice(0, 2);
  const last = (MX.feed || []).find((x) => !x.active);
  const dots = items.length > 1 ? `<span class="spot-dots">${items.map((it, i) => `<button class="${it === cur ? "on" : ""}" data-spot-idx="${i}" aria-label="Show ${mxEsc(it.r.name)}"></button>`).join("")}</span>` : "";
  return `<section class="spot" id="mh-spot">
    <img class="spot-bd" src="${mxEsc(r.backdrop || r.poster)}" alt=""${mxImgFallback(r.poster)}>
    <div class="spot-in">
      <span class="spot-eyebrow"><i class="new"></i>New on ${mxEsc(server)} · added ${mxEsc(tsAgo(r.added))}</span>
      <h1><a href="#" data-open-kind="item" data-open-id="${mxEsc(r.id)}" data-open-name="${mxEsc(r.name)}">${mxEsc(r.name)}</a></h1>
      ${mxMetaRow(m, [!m.ProductionYear && r.year ? String(r.year) : "", r.type === "Series" ? "Series" : ""])}
      ${m.Overview ? `<p class="spot-ov">${mxEsc(m.Overview)}</p>` : ""}
      <div class="spot-btns"><button class="spot-btn spot-btn--w" data-open-kind="item" data-open-id="${mxEsc(r.id)}" data-open-name="${mxEsc(r.name)}">Open item page</button><button class="spot-btn" data-mx-go="libraries">All new arrivals</button>${dots}</div>
    </div>
    <div class="spot-side">
      ${last ? `<div class="spot-side-l"><span>Last watched</span><span>${mxEsc(tsAgo(last.started_at))}</span></div>
      <button class="spot-sw"${last.item_id ? ` data-open-kind="item" data-open-id="${mxEsc(last.item_id)}" data-open-name="${mxEsc(last.display_title)}"` : ""}><img src="${mxEsc(last.poster || "")}" alt="" loading="lazy" onerror="this.style.visibility='hidden'"><span><b>${mxEsc(last.series_name || last.display_title || "")}</b><small><span>${mxEsc(last.user_name || "Someone")}${last.client ? " · on " + mxEsc(last.client) : ""}</span></small></span></button>` : ""}
      ${others.length ? `<div class="spot-side-l"><span>Also new</span><span></span></div>` + others.map((it) => `<button class="spot-sw" data-spot-idx="${items.indexOf(it)}"><img src="${mxEsc(it.r.backdrop || it.r.poster)}" alt="" loading="lazy"${mxImgFallback(it.r.poster)}><span><b>${mxEsc(it.r.name)}</b><small><span>${mxEsc([it.r.type === "Series" ? "Series" : it.r.year, "added " + tsAgo(it.r.added)].filter(Boolean).join(" · "))}</span></small></span></button>`).join("") : ""}
    </div>
  </section>`;
}
function mxSpotShape() {
  const items = mxSpotItems(), cur = mxSpotCurrent(items);
  const id = cur ? (cur.n || cur.r).id : "";
  return items.map((it) => it.key + (it.n ? "~" + (it.n.is_paused ? 1 : 0) + (it.n.is_transcode ? 1 : 0) + "~" + it.n.id : "")).join("^")
    + "#" + (cur ? cur.key : "") + "#" + (MX.meta[id] ? 1 : 0) + "#" + (((MX.feed || [])[0] || {}).id || "") + "#" + MX.server;
}
function mxPaintSpot(force) {
  const host = document.getElementById("mh-spot-host");
  if (!host) return;
  const shape = mxSpotShape();
  if (!force && shape === MX.spotShape) {
    (MX.sessions || []).forEach((n) => {
      const k = mxKey(n);
      host.querySelectorAll(`[data-mx-bar="${CSS.escape(k)}"]`).forEach((el) => el.style.setProperty("--value", (Number(n.percent) || 0) + "%"));
      const left = host.querySelector(`[data-mx-left="${CSS.escape(k)}"]`); if (left) left.textContent = (n.remaining_h || "") + " left";
    });
    return;
  }
  MX.spotShape = shape;
  host.innerHTML = mxSpotHTML();
  host.onmouseenter = () => { MX.spotHover = true; };
  host.onmouseleave = () => { MX.spotHover = false; MX.spotAt = Date.now(); };
  host.querySelectorAll("[data-mx-focus]").forEach((b) => (b.onclick = () => { MX.focus = b.dataset.mxFocus; MX.pinned = true; mxPaintSpot(true); }));
  host.querySelectorAll("[data-spot-idx]").forEach((b) => (b.onclick = () => { MX.spotIdx = Number(b.dataset.spotIdx) || 0; MX.spotAt = Date.now(); mxPaintSpot(true); }));
  host.querySelectorAll("[data-spot-details]").forEach((b) => (b.onclick = () => mxStreamDetails(b.dataset.spotDetails)));
  host.querySelectorAll("[data-mx-streams]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); mxStreamsPop(document.getElementById("tb-streams") || b); }));
  host.querySelectorAll("[data-mx-go]").forEach((b) => (b.onclick = () => mxGo(b.dataset.mxGo)));
  mxTopbarState();
}
/* Called by the 2 s ticker: the banner moves on by itself unless you're pointing at it,
   picked a stream, or Home isn't showing. */
function mxSpotRotate() {
  if (!document.getElementById("mh-spot-host") || MX.spotHover) return;
  if (Date.now() - (MX.spotAt || 0) < MX_SPOT_MS) return;
  MX.spotAt = Date.now();
  const items = mxSpotItems();
  if (items.length < 2) return;
  if (items[0].n) {
    if (MX.pinned) return;
    const cur = mxSpotCurrent(items);
    MX.focus = items[(items.indexOf(cur) + 1) % items.length].key;
  } else {
    MX.spotIdx = ((MX.spotIdx || 0) + 1) % items.length;
  }
  mxPaintSpot(true);
}

/* --------------------------------------------- the four live cards */
function mxDrivesCard() {
  const h = MX.health;
  if (h && (h.arrays || []).length) {
    const a = h.arrays[0];
    const temps = (h.drives || []).filter((d) => d.temp_c != null).map((d) => d.temp_c);
    const dot = a.severity === "crit" ? "var(--crit)" : a.severity === "warn" ? "var(--warn)" : "var(--ok)";
    return { dot, label: "Drives · " + a.name, value: `${a.active_disks}/${a.raid_disks}`, unit: a.status === "clean" || a.status === "active" ? "healthy" : a.status,
      note: temps.length ? `hottest ${Math.round(Math.max(...temps))}°C` : (h.summary || ""), temps };
  }
  if (h && h.drive_health_available && (h.drives || []).length) {
    const ds = h.drives, bad = ds.filter((d) => d.health === "Unhealthy" || d.health === "Warning");
    const temps = ds.filter((d) => d.temp_c != null).map((d) => d.temp_c);
    const dot = bad.some((d) => d.health === "Unhealthy") ? "var(--crit)" : bad.length || h.severity === "warn" ? "var(--warn)" : "var(--ok)";
    return { dot, label: "Drives", value: String(ds.length), unit: bad.length ? `${bad.length} need${bad.length === 1 ? "s" : ""} a look` : "healthy",
      note: temps.length ? `hottest ${Math.round(Math.max(...temps))}°C` : "rated by the system", temps };
  }
  return { dot: "var(--ink-subtle)", label: "Drives", value: h ? "—" : "…", unit: "", note: h ? "drive health isn't set up" : "", temps: [], setup: !!h };
}
function mxCardsHTML() {
  const list = MX.sessions || [];
  const mbps = list.filter((n) => !n.is_paused).reduce((s, n) => s + mxMbps(n), 0);
  const direct = list.filter((n) => !n.is_transcode).length, tc = list.length - direct;
  const tp = MX.through.map((s) => s.mbps), cnt = MX.through.map((s) => s.n);
  const dr = mxDrivesCard();
  const ov = (MX.dash && MX.dash.overview) || {};
  const daily = mxDaily();
  const temps = dr.temps.length ? `<span class="mx-card-temps">${dr.temps.slice(0, 8).map((t) => `<i style="height:${Math.max(10, Math.min(100, (t - 25) * 3.4))}%"></i>`).join("")}</span>` : "";
  return `<div class="mx-cards" id="mh-cards">
    <button class="mx-card" data-mx-go="server" style="--dot:var(--series-1)"><small><i></i>Throughput</small><strong data-mx="mbps">${mbps.toFixed(1)}<em>Mb/s</em></strong><span>sum of active streams</span><span class="mx-card-spark" data-mx="tp-spark">${mxSpark(tp.length ? tp : [0, 0], "s1", 96, 34)}</span></button>
    <button class="mx-card" data-mx-go="server" style="--dot:${list.length ? "var(--ok)" : "var(--ink-subtle)"}"><small><i></i>Streams</small><strong data-mx="streams">${list.length}<em>${list.length ? direct + " direct" : "idle"}</em></strong><span data-mx="streams-note">${list.length ? (tc ? `${tc} transcoding` : "all direct") : "nobody is watching"}</span><span class="mx-card-spark" data-mx="n-spark">${mxSpark(cnt.length ? cnt : [0, 0], "s3", 96, 34)}</span></button>
    <button class="mx-card" data-mx-go="${dr.setup ? "drives" : "server"}" style="--dot:${dr.dot}"><small><i></i>${mxEsc(dr.label)}</small><strong>${mxEsc(dr.value)}<em>${mxEsc(dr.unit)}</em></strong><span>${mxEsc(dr.note)}</span>${temps}</button>
    <button class="mx-card" data-mx-go="statistics" style="--dot:var(--series-2)"><small><i></i>Plays · ${MX.days ? MX.days + " days" : "all time"}</small><strong>${fmtNum(ov.plays || 0)}<em>${fmtHours(ov.secs || 0)}</em></strong><span>watched in that time</span><span class="mx-card-spark">${mxSpark(daily.length ? daily : [0, 0], "s2", 96, 34)}</span></button>
  </div>`;
}
function mxPaintCards() {
  const host = document.getElementById("mh-cards-host");
  if (!host) return;
  host.innerHTML = mxCardsHTML();
  host.querySelectorAll("[data-mx-go]").forEach((b) => (b.onclick = () => (b.dataset.mxGo === "drives" ? openDrivesSettings() : mxGo(b.dataset.mxGo))));
}
function mxIssueHTML() {
  // Healthy needs no sentence here (the sidebar and the cards say so); a problem leads the page.
  const bad = mxIssues().filter((i) => i.sev !== "info");
  return bad.length ? mxSentence(false) : "";
}
function mxDaily() {
  const s = MX.stats; if (!s || !s.count) return [];
  const libs = Object.values(s.count.daily || {});
  if (!libs.length) return [];
  return libs[0].map((_, i) => libs.reduce((t, arr) => t + (arr[i] || 0), 0));
}
function mxHours() {
  const s = MX.stats; if (!s || !s.heat) return [];
  return Array.from({ length: 24 }, (_, h) => s.heat.count.reduce((t, row) => t + (row[h] || 0), 0));
}
function mxPrimeSentence(hours) {
  const total = hours.reduce((a, b) => a + b, 0);
  if (!total) return "";
  let best = 0, at = 0;
  for (let i = 0; i < 24; i++) { const w = hours[i] + hours[(i + 1) % 24] + hours[(i + 2) % 24] + hours[(i + 3) % 24]; if (w > best) { best = w; at = i; } }
  const lbl = (h) => { h %= 24; if (HOUR12) return h === 0 ? "midnight" : h === 12 ? "noon" : (h % 12) + (h < 12 ? " am" : " pm"); return String(h).padStart(2, "0") + ":00"; };
  return `Most plays start between ${lbl(at)} and ${lbl(at + 4)}.`;
}
function mxHeatRow(hours) {
  const mx = Math.max(1, ...hours);
  return `<div class="mq-heat">${hours.map((v, i) => `<i style="opacity:${(0.12 + 0.88 * v / mx).toFixed(2)}" title="${i}:00 · ${v} plays"></i>`).join("")}</div>`;
}
function mxHeatLabels() {
  return HOUR12 ? '<div class="mq-heat-l"><span>12 am</span><span>6 am</span><span>noon</span><span>6 pm</span><span>11 pm</span></div>'
    : '<div class="mq-heat-l"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>';
}
function mxPaintSide() {
  const att = document.getElementById("mh-attention");
  if (att) { att.innerHTML = mxAttention(); mxBindAttention(att); }
  const heat = document.getElementById("mh-heat");
  if (heat) {
    const hours = mxHours();
    heat.innerHTML = hours.some(Boolean) ? mxHeatRow(hours) + mxHeatLabels() + `<p class="mh-note">${mxEsc(mxPrimeSentence(hours))}</p>` : '<p class="mh-note">Prime time shows here once a few plays are recorded.</p>';
  }
  const issue = document.getElementById("mh-issue");
  if (issue) issue.innerHTML = mxIssueHTML();
}
function mxPeopleHTML(users) {
  users = (users || []).slice(0, 6);
  if (!users.length) return '<p class="mh-note">People show here once they watch something.</p>';
  const mx = Math.max(1, ...users.map((u) => Number(u.plays) || 0));
  return users.map((u) => {
    const name = u.user_name || u.name || "?";
    return `<div class="mq-person${u.user_id ? " mh-link" : ""}"${u.user_id ? ` data-open-kind="user" data-open-id="${mxEsc(u.user_id)}" data-open-name="${mxEsc(name)}"` : ""}>${mxAvatar(name, u.avatar)}<div><b>${mxEsc(name)}</b><div class="mq-person-bar"><span style="width:${((Number(u.plays) || 0) / mx * 100).toFixed(0)}%;--c:${mxColor(name)}"></span></div></div><em>${fmtNum(u.plays || 0)}</em></div>`;
  }).join("");
}
function mxFeedHTML(rows) {
  rows = (rows || []).slice(0, 8);
  if (!rows.length) return '<p class="mh-note">Plays appear here a second or two after someone presses play.</p>';
  return rows.map((r) => {
    const mins = Math.round((Number(r.played_seconds) || 0) / 60);
    const what = `${r.display_title || "something"}${r.client ? " on " + r.client : ""}${mins ? " · " + mins + " min" : ""}`;
    return `<div class="mq-ev mh-ev${r.item_id ? " mh-link" : ""}"${r.item_id ? ` data-open-kind="item" data-open-id="${mxEsc(r.item_id)}" data-open-name="${mxEsc(r.display_title)}"` : ""}><time>${mxEsc(r.active ? "now" : mxWhen(r.started_at))}</time>${r.poster ? `<img src="${mxEsc(r.poster)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">` : "<span></span>"}<span><b>${mxEsc(r.user_name || "Someone")}</b> ${r.active ? "is watching" : "watched"} ${mxEsc(what)}</span></div>`;
  }).join("");
}
/* Recently added: one row that always fits the window. The arrows page through the rest. */
function mxPostersHTML(items) {
  items = items || [];
  if (!items.length) return '<p class="mh-note">New movies and shows appear here as Jellyfin adds them.</p>';
  const start = Math.min(MX.postStart || 0, Math.max(0, items.length - 1));
  const fresh = (iso) => { const t = Date.parse(iso || ""); return t && Date.now() - t < 3 * 864e5; };
  return `<div class="mx-posters" id="mh-posters">${items.slice(start).map((it) => `<a class="mx-poster" href="#" data-open-kind="item" data-open-id="${mxEsc(it.id)}" data-open-name="${mxEsc(it.name)}"><span class="mx-poster-art"><img src="${mxEsc(it.poster)}" alt="" loading="lazy" decoding="async" onerror="this.style.visibility='hidden'">${fresh(it.added) ? '<span class="mx-tag">New</span>' : ""}</span><b>${mxEsc(it.name)}</b><small>${mxEsc([it.year, it.type === "Series" ? "Series" : ""].filter(Boolean).join(" · "))}</small></a>`).join("")}</div>`;
}
function mxPostersPerRow() {
  const grid = document.getElementById("mh-posters");
  return grid ? Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length) : 1;
}
function mxPaintPosters() {
  const host = document.getElementById("mh-posters-host");
  if (!host) return;
  const items = (MX.dash && MX.dash.recently_added) || [];
  host.innerHTML = mxPostersHTML(items);
  const per = mxPostersPerRow(), start = MX.postStart || 0;
  const prev = document.querySelector('[data-post="-1"]'), next = document.querySelector('[data-post="1"]');
  if (prev) prev.disabled = start <= 0;
  if (next) next.disabled = start + per >= items.length;
}
function mxRankHTML(c, items) {
  items = items || [];
  const rows = items.length ? items.slice(0, 5).map((it, i) => {
    const t = it.title || it.name || it.user_name || "?";
    const v = it[c.vkey];
    let attr = "";
    if (c.link === "item" && it.item_id) attr = ` data-open-kind="item" data-open-id="${mxEsc(it.item_id)}" data-open-name="${mxEsc(t)}"`;
    else if (c.link === "user" && it.user_id) attr = ` data-open-kind="user" data-open-id="${mxEsc(it.user_id)}" data-open-name="${mxEsc(t)}"`;
    const thumb = c.thumb === "poster" && it.image ? `<img src="${mxEsc(it.image)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">`
      : c.thumb === "avatar" ? mxAvatar(t, it.avatar) : `<span class="mh-rank-n">${i + 1}</span>`;
    return `<li class="${attr ? "mh-link" : ""}"${attr}>${thumb}<span>${mxEsc(String(t))}</span><em>${v != null ? fmtNum(v) : "—"}</em></li>`;
  }).join("") : '<li class="mh-rank-none">No plays in this window yet.</li>';
  return `<section class="mh-rank"><h4>${mxEsc(c.title)} <small>${mxEsc(c.metric.toLowerCase())}</small></h4><ol>${rows}</ol></section>`;
}

async function mxLoadHomeExtras(fresh) {
  // Server name (once), drive health, recent plays and prime time — all optional.
  const jobs = [];
  if (!MX.server) jobs.push(api("GET", "/jellyfin/system").then((s) => { MX.server = (s && s.ServerName) || ""; MX.version = (s && s.Version) || ""; }).catch(() => {}));
  jobs.push(api("GET", "/storage/health").then((h) => { MX.health = h; }).catch(() => {}));
  jobs.push(api("GET", "/activity?page=1&limit=8").then((d) => { MX.feed = (d && d.rows) || []; }).catch(() => {}));
  if (fresh || !MX.stats) jobs.push(api("GET", "/statistics?days=30").then((s) => { MX.stats = s; }).catch(() => {}));
  jobs.push(api("GET", "/seerr/overview").then((d) => { MX.seerrPending = ((d && d.requests) || []).filter((r) => Number(r.status) === 1).length; }).catch(() => {}));
  await Promise.all(jobs);
  if (!document.getElementById("mh-spot-host")) return;
  mxPaintSpot(true); mxPaintCards(); mxPaintSide();
  const feed = document.getElementById("mh-feed"); if (feed) feed.innerHTML = mxFeedHTML(MX.feed);
  mxBrand();
}

function mxRenderHome(d, days, fresh) {
  const box = $("#dash-content");
  const y = mxScrollY();
  MX.dash = d; MX.days = Number(days) || 0;
  MX.sessions = d.sessions || []; MX.diag = d.diagnostics || {};
  const diag = MX.diag;
  const badKey = /Unauthorized/i.test(diag.jellyfin_error || "");
  if (diag.jellyfin_error) setPill("pill-jf", badKey ? "● bad key" : "● offline", "bad");
  else if (diag.authed === true) setPill("pill-jf", "● jellyfin", "ok");
  mxSample();
  const w = d.watch || {};
  const ranks = homeVisibleCards().map((k) => mxRankHTML(WATCH_BY_KEY[k], w[k])).join("")
    || '<p class="mh-note">Every list is hidden. Use Customize to bring some back.</p>';
  const nNew = (d.recently_added || []).length;
  box.innerHTML = `<div class="mh${fresh ? " mq-enter" : ""}">
    <div id="mh-spot-host"></div>
    <div class="mh-body">
      <div id="mh-issue"></div>
      <div id="mh-cards-host"></div>
      <section class="mh-row">
        <div class="mh-row-h"><h2>Recently added</h2><small>${nNew ? "newest first" : ""}</small><a href="#" class="mh-see" data-mx-go="libraries">See all</a>
          <button class="mx-arr" type="button" data-post="-1" aria-label="Earlier additions">${icon("back")}</button><button class="mx-arr" type="button" data-post="1" aria-label="More additions">${icon("chevron")}</button></div>
        <div id="mh-posters-host"></div>
      </section>
      <div class="mh-cols">
        <div class="mh-main">
          <section><h3 class="mq-section">Recent activity <a href="#" class="mh-more" data-mx-go="activity">See all</a></h3><div class="mq-feed" id="mh-feed">${mxFeedHTML(MX.feed)}</div></section>
        </div>
        <aside class="mh-side">
          <div id="mh-attention"></div>
          <section><h3 class="mq-section">Who's watching <small>plays · ${MX.days ? MX.days + " days" : "all time"}</small></h3><div class="mq-stack">${mxPeopleHTML(w.most_active_users)}</div></section>
          <section><h3 class="mq-section">Prime time <small>plays by hour · 30 days</small></h3><div id="mh-heat"></div></section>
        </aside>
      </div>
      <section class="mh-stats">
        <div class="mh-stats-head"><h3 class="mq-section">Watch statistics</h3>
          <div class="mq-row"><label class="mh-window"><span>Window</span><select id="dash-days" class="mq-input mq-input--sm">${[7, 14, 30, 90, 365, 0].map((n) => `<option value="${n}"${n == days ? " selected" : ""}>${n === 0 ? "All time" : n + " days"}</option>`).join("")}</select></label>
          <button class="mq-btn mq-btn--sm" id="dash-customize">${icon("settings")} Customize</button></div></div>
        <div class="mh-ranks">${ranks}</div>
      </section>
      <div id="home-extra" class="mh-extra">${window._homeExtraHTML || ""}</div>
    </div>
  </div>`;
  MX.spotShape = "";
  if (fresh) MX.postStart = 0;
  mxPaintSpot(true); mxPaintCards(); mxPaintPosters(); mxPaintSide();
  if (!fresh) mxScrollToY(y);
  $("#dash-days").onchange = () => { window._dashDays = $("#dash-days").value; loadDashboard(); };
  $("#dash-customize").onclick = openHomeCustomize;
  box.querySelectorAll(".mh-more[data-mx-go], .mh-see[data-mx-go]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); mxGo(a.dataset.mxGo); }));
  box.querySelectorAll("[data-post]").forEach((b) => (b.onclick = () => {
    const items = (MX.dash && MX.dash.recently_added) || [], per = mxPostersPerRow();
    MX.postStart = Math.max(0, Math.min(Math.max(0, items.length - per), (MX.postStart || 0) + Number(b.dataset.post) * per));
    mxPaintPosters();
  }));
  if (fresh || !window._homeExtraHTML) loadHomeSeerr(d.library_overview);
  mxLoadHomeExtras(fresh);
  mxBrand();
  startLive();
}

/* ------------------------------------------------- live feed + sampling */
function mxSample() {
  const list = MX.sessions || [];
  const now = Date.now();
  const last = MX.through[MX.through.length - 1];
  const s = { t: now, mbps: list.filter((n) => !n.is_paused).reduce((a, n) => a + mxMbps(n), 0), n: list.length, direct: list.filter((n) => !n.is_transcode).length };
  if (last && now - last.t < 1500) MX.through[MX.through.length - 1] = s; else MX.through.push(s);
  if (MX.through.length > MX_SAMPLES) MX.through.splice(0, MX.through.length - MX_SAMPLES);
}
function mxLogStarts(list) {
  const keys = new Set();
  (list || []).forEach((n) => {
    const k = mxKey(n) + "|" + n.id; keys.add(k);
    if (MX.seen.size && !MX.seen.has(k)) MX.liveLog.unshift({ at: new Date().toISOString(), who: n.user, text: `${n.display_title}${n.client ? " · " + n.client : ""}`, out: n.is_transcode ? "tc" : "start" });
  });
  MX.seen = keys.size ? keys : new Set(["-"]);
  if (MX.liveLog.length > 40) MX.liveLog.length = 40;
}
/* Called by app.js for every live push (and the 2 s ticker). */
function mxLive(payload) {
  if (payload) {
    MX.sessions = payload.sessions || [];
    if (payload.diagnostics) MX.diag = payload.diagnostics;
    if (payload.mode) MX.mode = payload.mode;
    mxLogStarts(MX.sessions);
    if (MX.dash) MX.dash.sessions = MX.sessions;
  }
  mxSample();
  if (document.getElementById("mh-spot-host")) {
    mxPaintSpot(false);
    const cards = document.getElementById("mh-cards");
    if (cards) {
      const list = MX.sessions;
      const direct = list.filter((n) => !n.is_transcode).length, tc = list.length - direct;
      const mb = cards.querySelector('[data-mx="mbps"]');
      if (mb) mb.innerHTML = `${list.filter((n) => !n.is_paused).reduce((a, n) => a + mxMbps(n), 0).toFixed(1)}<em>Mb/s</em>`;
      const st = cards.querySelector('[data-mx="streams"]');
      if (st) st.innerHTML = `${list.length}<em>${list.length ? direct + " direct" : "idle"}</em>`;
      const sn = cards.querySelector('[data-mx="streams-note"]');
      if (sn) sn.textContent = list.length ? (tc ? `${tc} transcoding` : "all direct") : "nobody is watching";
      const tp = cards.querySelector('[data-mx="tp-spark"]'); if (tp) tp.innerHTML = mxSpark(MX.through.map((s) => s.mbps), "s1", 96, 34);
      const ns = cards.querySelector('[data-mx="n-spark"]'); if (ns) ns.innerHTML = mxSpark(MX.through.map((s) => s.n), "s3", 96, 34);
    }
    mxSpotRotate();
  }
  if (document.getElementById("sv-root")) svLive();
  mxTopStreams();
  mxBrand();
}
let _mxTicker = null;
function mxTick(on) {
  if (on && !_mxTicker) _mxTicker = setInterval(() => { if (document.visibilityState === "visible") mxLive(null); }, 2000);
  if (!on && _mxTicker) { clearInterval(_mxTicker); _mxTicker = null; }
}

/* ========================================================= LIVE SERVER */
function svTilesHTML() {
  const list = MX.sessions || [];
  const tc = list.filter((n) => n.is_transcode).length;
  const mbps = list.filter((n) => !n.is_paused).reduce((a, n) => a + mxMbps(n), 0);
  const h = MX.health;
  const temps = h ? (h.drives || []).filter((d) => d.temp_c != null) : [];
  const hot = temps.sort((a, b) => b.temp_c - a.temp_c)[0];
  const s = MX.stats;
  let directPct = null, tcCount = 0;
  if (s && s.method_daily) {
    const sum = (m) => ((s.method_daily.count || {})[m] || []).reduce((a, b) => a + b, 0);
    const all = (s.methods || []).reduce((a, m) => a + sum(m), 0);
    tcCount = sum("Transcode");
    if (all) directPct = Math.round((all - tcCount) / all * 100);
  }
  const feed = MX.mode === "websocket" ? "Websocket" : MX.mode === "polling" ? "Polling" : "—";
  // One strip of the numbers that matter, then a card per stream below it.
  const spec = (label, value, unit, title) => `<div${title ? ` title="${mxEsc(title)}"` : ""}><small>${mxEsc(label)}</small><b>${value}${unit ? `<em>${unit}</em>` : ""}</b></div>`;
  return [
    spec("Streams", String(list.length), list.length ? `${list.length - tc} direct` : "idle", list.length ? `${list.length - tc} direct, ${tc} transcoding` : ""),
    spec("Throughput", mbps.toFixed(1), "Mb/s"),
    spec("Direct play", directPct == null ? "—" : String(directPct), directPct == null ? "" : "% · 30 days", `${fmtNum(tcCount)} transcodes in 30 days`),
    hot ? spec("Hottest drive", String(Math.round(hot.temp_c)), `°C · ${mxEsc(hot.name)}`)
      : spec("Drives", h && (h.md_available || h.drive_health_available) ? mxEsc(String(h.summary || "").split(" · ")[0] || "OK") : "—", ""),
    spec("Live feed", feed, "", MX.mode === "websocket" ? "Jellyfin pushes changes as they happen" : MX.mode === "polling" ? "Marquee checks every few seconds" : ""),
    spec("Jellyfin", MX.version ? mxEsc(MX.version) : "—", "", MX.server || (MX.diag.jellyfin_error ? "not answering" : "")),
  ].join("");
}
function svCardsHTML() {
  const list = MX.sessions || [];
  if (!list.length) return `<div class="sv-quiet">${mxEmpty("play", "Nobody is streaming", "Streams appear here the moment someone presses play.")}</div>`;
  return list.map((n) => {
    const k = mxKey(n), tc = !!n.is_transcode, rate = mxMbps(n);
    const how = n.is_paused ? "Paused" : tc ? "Transcode" : n.play_method === "DirectStream" ? "Direct stream" : "Direct play";
    const sub = [n.type === "Episode" ? mxSub(n) : n.year, n.device || n.client].filter(Boolean).join(" · ");
    return `<button class="sv-card${tc ? " tc" : ""}${n.is_paused ? " paused" : ""}" data-sv-stream="${mxEsc(k)}">
      <img src="${mxEsc(n.backdrop || n.poster)}" alt="" loading="lazy"${mxImgFallback(n.poster)}>
      <span class="sv-card-top"><span class="sv-chip ${n.is_paused ? "" : tc ? "tc" : "ok"}">${how}</span><span class="sv-chip mono">${rate && !n.is_paused ? rate.toFixed(1) + " Mb/s" : n.video ? mxEsc(n.video) : ""}</span></span>
      <b>${mxEsc(mxTitle(n))}</b><small>${mxEsc(sub)}</small>
      <span class="sv-card-who">${mxAvatar(n.user)}<span>${mxEsc(n.user)}</span><em data-mx-left="${mxEsc(k)}">${mxEsc(n.remaining_h || "")} left</em></span>
      <span class="spot-trk"><i data-mx-bar="${mxEsc(k)}" style="--value:${Number(n.percent) || 0}%"></i></span></button>`;
  }).join("");
}
function svThroughHTML() {
  // The plot stretches to the panel; its numbers are ordinary text beside it, so they never stretch.
  const pts = MX.through.slice(-60);
  const vals = pts.map((p) => p.mbps);
  const mx = Math.max(10, ...vals) * 1.15;
  const W = 600, H = 170, top = 10;
  const step = W / 59;                          // 60 samples across, newest at the right edge
  const x = (i) => W - (pts.length - 1 - i) * step;
  const y = (v) => H - 4 - (v / mx) * (H - top - 8);
  const d = pts.length > 1 ? "M" + pts.map((p, i) => `${x(i).toFixed(1)} ${y(p.mbps).toFixed(1)}`).join(" L") : "";
  const ns = ' vector-effect="non-scaling-stroke"';
  const grid = [0.25, 0.5, 0.75].map((f) => `<line class="grid" x1="0" x2="${W}" y1="${y(mx * f).toFixed(1)}" y2="${y(mx * f).toFixed(1)}"${ns}/>`).join("");
  const ticks = [0.75, 0.5, 0.25].map((f) => `<span style="top:${(y(mx * f) / H * 100).toFixed(1)}%">${Math.round(mx * f)}</span>`).join("");
  const firstX = pts.length > 1 ? x(0) : W;
  const cur = vals.length ? vals[vals.length - 1] : 0;
  return `<div class="mq-panel-head"><span>Throughput · last 2 minutes</span><b>${cur.toFixed(1)} Mb/s</b></div>
    <div class="sv-plot"><svg class="mq-chart sv-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Throughput, ${cur.toFixed(1)} megabits per second now">${grid}
    <line class="grid" x1="0" x2="${W}" y1="${H - 4}" y2="${H - 4}"${ns}/>${d ? `<path class="area s1" d="${d} L${W} ${H - 4} L${firstX.toFixed(1)} ${H - 4}Z"/><path class="line s1" d="${d}"${ns}/>` : ""}</svg>
    <div class="sv-yaxis" aria-hidden="true">${ticks}</div></div>`;
}
// The device line under each name in the stream map: never cut an address in half.
function mxMapMeta(n) {
  const both = [n.client, n.device_ip].filter(Boolean).join(" · ");
  if (both.length <= 30) return both;
  return String(n.client || n.device_ip || "").slice(0, 30);
}
function svMapHTML() {
  const list = MX.sessions || [];
  if (!list.length) return `<div class="mq-panel-head"><span>Stream map</span><b>idle</b></div>${mxEmpty("play", "Nobody is streaming", "Streams appear here the moment someone presses play.")}`;
  const H = Math.max(200, list.length * 62 + 16), cy = H / 2;
  const nodes = list.map((n, i) => {
    const ny = 16 + i * 62 + 18;
    const tc = n.is_transcode ? " tc" : "";
    const rate = mxMbps(n);
    return `<path class="flow${tc}" d="M130 ${cy} C205 ${cy} 205 ${ny} 280 ${ny}"/>`
      + `<rect class="node" x="280" y="${ny - 22}" width="190" height="44" rx="8"/>`
      + `<text class="label" x="292" y="${ny - 5}">${mxEsc(String(n.user || "?").toUpperCase().slice(0, 18))}</text>`
      + `<text class="meta" x="292" y="${ny + 11}">${mxEsc(mxMapMeta(n))}</text>`
      + `<text class="rate${tc}" x="205" y="${(cy + ny) / 2 - 6}" text-anchor="middle">${n.is_paused ? "paused" : (tc ? "TC " : "") + (rate ? rate.toFixed(1) + " Mb/s" : "")}</text>`;
  }).join("");
  return `<div class="mq-panel-head"><span>Stream map</span><b>${list.length} active</b></div>
    <svg class="mq-chart mq-map sv-map" viewBox="0 0 480 ${H}" role="img" aria-label="${list.length} streams from Jellyfin">
    <rect class="node server" x="14" y="${cy - 24}" width="116" height="48" rx="8"/><text class="label" x="72" y="${cy - 3}" text-anchor="middle">JELLYFIN</text>
    <text class="meta" x="72" y="${cy + 13}" text-anchor="middle">${mxEsc((MX.version || MX.server || "").slice(0, 18))}</text>${nodes}</svg>`;
}
function svDrivesHTML() {
  const h = MX.health;
  if (!h) return `<div class="mq-panel-head"><span>Drives</span><b>…</b></div><div class="mq-skel" style="height:120px"></div>`;
  if (!h.md_available && !(h.drives || []).length) {
    return `<div class="mq-panel-head"><span>Drives</span><b>not set up</b></div>${mxEmpty("drive", "No drives found", "On a Linux server Marquee reads RAID arrays from /sys. Settings → Drives explains how to turn it on.")}`;
  }
  const out = [];
  if (!(h.arrays || []).length && h.drive_health_available) {
    // Windows: no arrays, but every drive carries the system's own verdict.
    const cards = (h.drives || []).map((d) => {
      const bad = d.health === "Unhealthy" || d.health === "Warning";
      return `<div class="mq-drive${d.faulty ? " mq-drive--faulty" : ""}"><b>${mxEsc(d.name)}</b><small>${mxEsc(bad ? String(d.health).toLowerCase() : d.kind || "healthy")}</small><div class="t"><span style="height:${d.temp_c != null ? Math.max(6, Math.min(100, (d.temp_c - 25) / 30 * 100)).toFixed(0) : 0}%"></span></div><em>${d.temp_c != null ? Math.round(d.temp_c) + "°C" : mxEsc(d.size_h || "")}</em></div>`;
    }).join("");
    out.push(`<div class="sv-array"><div class="mq-panel-head"><span>${(h.drives || []).length} drives · rated by Windows</span><b style="color:${h.severity === "crit" ? "var(--crit)" : h.severity === "warn" ? "var(--warn)" : "var(--ok)"}">${mxEsc(String(h.summary || "").split(" · ")[0].toUpperCase())}</b></div><div class="mq-drives">${cards}</div></div>`);
  }
  (h.arrays || []).forEach((a) => {
    const members = (h.drives || []).filter((d) => (d.arrays || []).some((m) => m.array === a.name));
    const col = a.severity === "crit" ? "var(--crit)" : a.severity === "warn" ? "var(--warn)" : "var(--ok)";
    const drives = members.map((d) => {
      const m = (d.arrays || []).find((x) => x.array === a.name) || {};
      const word = m.faulty ? "faulty" : d.faulty ? "faulty" : "in sync";
      return `<div class="mq-drive${m.faulty || d.faulty ? " mq-drive--faulty" : ""}"><b>${mxEsc(d.name)}</b><small>${word}</small><div class="t"><span style="height:${d.temp_c != null ? Math.max(6, Math.min(100, (d.temp_c - 25) / 30 * 100)).toFixed(0) : 0}%"></span></div><em>${d.temp_c != null ? Math.round(d.temp_c) + "°C" : "—"}</em></div>`;
    }).join("");
    const sync = a.sync_percent != null ? `<div class="mq-progress mq-progress--warn sv-gap"><div class="mq-progress-track"><div class="mq-progress-fill" style="--value:${Number(a.sync_percent) || 0}%"></div></div><div class="mq-progress-meta"><span>${mxEsc(a.sync_label || "Sync")} ${Math.round(a.sync_percent)}%</span><span>${a.eta_h ? "ETA " + mxEsc(a.eta_h) : ""}</span></div></div>` : "";
    out.push(`<div class="sv-array"><div class="mq-panel-head"><span>Array ${mxEsc(a.name)} · ${mxEsc((a.level || "").toUpperCase())} · ${mxEsc(a.size_h || "")}</span><b style="color:${col}">${mxEsc(String(a.status || "").toUpperCase())}</b></div>${drives ? `<div class="mq-drives">${drives}</div>` : ""}${sync}</div>`);
  });
  const vols = ((h.storage || {}).paths || []).filter((v) => v.available);
  vols.forEach((v) => out.push(`<div class="mq-progress ${v.percent >= (h.space_warn || 90) ? "mq-progress--warn" : "mq-progress--signal"} sv-gap"><div class="mq-progress-track"><div class="mq-progress-fill" style="--value:${v.percent}%"></div></div><div class="mq-progress-meta"><span>${mxEsc(v.label || v.path)}</span><span>${mxEsc(v.free_h)} free of ${mxEsc(v.total_h)}</span></div></div>`));
  out.push(`<p class="sv-foot">Checked ${mxEsc(tsAgo(h.last_run || h.updated_at))} · <a href="#" data-sv-drives>Drive settings</a></p>`);
  return out.join("");
}
function svDailyHTML() {
  // Plain bars with plain-text labels: nothing is stretched, and an empty day draws nothing.
  const s = MX.stats, vals = mxDaily();
  if (!s || !vals.length || !vals.some(Boolean)) return `<div class="mq-panel-head"><span>Plays per day · 30 days</span><b>—</b></div><p class="mh-note">No plays recorded in the last 30 days.</p>`;
  const peak = Math.max(...vals), pi = vals.indexOf(peak), active = vals.filter(Boolean).length;
  const total = vals.reduce((a, b) => a + b, 0);
  const bars = vals.map((v, i) => `<i class="${v ? (i === pi && active > 1 ? "peak" : "") : "zero"}" style="height:${v ? Math.max(4, v / peak * 100).toFixed(1) : 0}%" title="${mxEsc(s.day_labels[i])} · ${v} play${v === 1 ? "" : "s"}"></i>`).join("");
  const mid = Math.floor(vals.length / 2);
  return `<div class="mq-panel-head"><span>Plays per day · 30 days</span><b>${fmtNum(total)} plays · ${active} active day${active === 1 ? "" : "s"} · peak ${peak} on ${mxEsc(s.day_labels[pi])}</b></div>
    <div class="sv-days" role="img" aria-label="${total} plays in 30 days, most on ${mxEsc(s.day_labels[pi])}">${bars}</div>
    <div class="sv-days-x" aria-hidden="true"><span>${mxEsc(s.day_labels[0])}</span><span>${mxEsc(s.day_labels[mid])}</span><span>${mxEsc(s.day_labels[vals.length - 1])}</span></div>`;
}
function svHeatHTML() {
  const s = MX.stats;
  if (!s || !s.heat) return `<div class="mq-panel-head"><span>Prime time</span><b>—</b></div><div class="mq-skel" style="height:120px"></div>`;
  const rows = s.heat.count;
  const mx = Math.max(1, ...rows.flat());
  const grid = rows.map((r, d) => `<div class="sv-heat-row"><span>${MX_DAYS[d]}</span><div class="mq-heat">${r.map((v, h) => `<i style="opacity:${(0.1 + 0.9 * v / mx).toFixed(2)}" title="${MX_DAYS[d]} ${h}:00 · ${v} plays"></i>`).join("")}</div></div>`).join("");
  return `<div class="mq-panel-head"><span>Prime time · weekday × hour</span><b>30 days</b></div>${grid}<div class="sv-heat-row"><span></span>${mxHeatLabels()}</div><p class="mh-note">${mxEsc(mxPrimeSentence(mxHours()))}</p>`;
}
function svWhoHTML() {
  const s = MX.stats;
  const clients = s && s.clients ? Object.entries(s.clients.count || {}).sort((a, b) => b[1] - a[1]).slice(0, 6) : [];
  const total = clients.reduce((a, c) => a + c[1], 0) || 1;
  const users = ((MX.dash && MX.dash.watch) || {}).most_active_users || [];
  const crow = clients.map(([n, v]) => `<tr><td>${mxEsc(n)}</td><td class="num">${fmtNum(v)}</td><td class="sv-share"><span style="width:${(v / total * 100).toFixed(0)}%"></span></td></tr>`).join("");
  return `<div class="mq-panel-head"><span>Clients &amp; viewers · 30 days</span><b>${fmtNum(clients.reduce((a, c) => a + c[1], 0))} plays</b></div>
    <div class="sv-who"><div class="mq-table-wrap"><table class="mq-table"><thead><tr><th>Client</th><th class="num">Plays</th><th><span class="sr-only">Share</span></th></tr></thead><tbody>${crow || '<tr><td colspan="3">No plays yet</td></tr>'}</tbody></table></div>
    <div class="mq-stack">${mxPeopleHTML(users)}</div></div>`;
}
function svLogHTML() {
  const rows = [];
  MX.liveLog.forEach((e) => rows.push({ at: e.at, who: e.who, text: e.text, out: e.out, cls: e.out === "tc" ? "tc" : "ok" }));
  (MX.feed || []).forEach((r) => rows.push({ at: r.started_at, who: r.user_name, text: `${r.display_title || ""}${r.client ? " · " + r.client : ""}`,
    out: r.active ? "live" : (Math.round((Number(r.played_seconds) || 0) / 60) + "m"), cls: /transcode/i.test(r.play_method || "") ? "tc" : "ok" }));
  ((MX.health || {}).alerts || []).slice(0, 10).forEach((a) => rows.push({ at: a.at, who: "drives", text: a.title, out: a.severity === "crit" ? "crit" : a.severity === "warn" ? "warn" : "ok", cls: a.severity === "crit" ? "crit" : a.severity === "warn" ? "tc" : "ok" }));
  rows.sort((a, b) => String(b.at).localeCompare(String(a.at)));
  const body = rows.slice(0, 30).map((r) => `<div><span class="mq-subtle">${mxEsc(mxWhen(r.at))}</span><span class="who">${mxEsc(String(r.who || "").toUpperCase())}</span><span>${mxEsc(r.text)}</span><span class="${r.cls}">${mxEsc(r.out)}</span></div>`).join("");
  return `<div class="mq-panel-head"><span>Event log</span><b>${MX.mode ? "live" : ""}</b></div><div class="mq-log">${body || '<div><span></span><span></span><span class="mq-subtle">Nothing logged yet.</span><span></span></div>'}</div>`;
}
function svPaint(which) {
  const root = document.getElementById("sv-root");
  if (!root) return;
  const parts = { tiles: svTilesHTML, cards: svCardsHTML, through: svThroughHTML, map: svMapHTML, drives: svDrivesHTML, daily: svDailyHTML, heat: svHeatHTML, who: svWhoHTML, log: svLogHTML };
  (which || Object.keys(parts)).forEach((k) => { const el = document.getElementById("sv-" + k); if (el) el.innerHTML = parts[k](); });
  const dl = root.querySelector("[data-sv-drives]"); if (dl) dl.onclick = (e) => { e.preventDefault(); openDrivesSettings(); };
  root.querySelectorAll("[data-sv-stream]").forEach((b) => (b.onclick = () => mxStreamDetails(b.dataset.svStream)));
  const sub = document.getElementById("sv-sub");
  if (sub) sub.textContent = `Everything ${MX.server || "the server"} is doing right now, updated as it happens.`;
  const live = document.getElementById("sv-live");
  if (live) { live.className = "mq-live" + (MX.mode === "polling" ? " mq-live--polling" : MX.diag.jellyfin_error ? " mq-live--off" : ""); live.textContent = MX.diag.jellyfin_error ? "Offline" : MX.mode === "polling" ? "Polling" : "Live"; }
}
let _svShape = "";
function svLive() {
  const shape = (MX.sessions || []).map((n) => mxKey(n) + n.is_paused + n.is_transcode).join("^");
  const parts = ["tiles", "through"];
  if (shape !== _svShape) { _svShape = shape; parts.push("cards", "map", "log"); }
  svPaint(parts);
  const cards = document.getElementById("sv-cards");
  if (cards) (MX.sessions || []).forEach((n) => {
    const k = mxKey(n);
    cards.querySelectorAll(`[data-mx-bar="${CSS.escape(k)}"]`).forEach((el) => el.style.setProperty("--value", (Number(n.percent) || 0) + "%"));
    const left = cards.querySelector(`[data-mx-left="${CSS.escape(k)}"]`); if (left) left.textContent = (n.remaining_h || "") + " left";
  });
}
let _svTimer = null;
async function loadServer() {
  const box = $("#server-content");
  if (!document.getElementById("sv-root")) {
    box.innerHTML = `<div id="sv-root" class="sv mq-enter">
      <header class="mq-pagehead"><div><h1 class="mq-pagehead-title">Live server</h1><p class="mq-pagehead-sub" id="sv-sub">Everything the server is doing right now, updated as it happens.</p></div><span class="mq-live" id="sv-live">Live</span></header>
      <div class="sv-specs" id="sv-tiles"></div>
      <div class="sv-cards" id="sv-cards"></div>
      <div class="sv-grid">
        <section class="mq-panel sv-wide" id="sv-through"></section>
        <section class="mq-panel" id="sv-drives"></section>
        <section class="mq-panel" id="sv-map"></section>
        <section class="mq-panel" id="sv-who"></section>
        <section class="mq-panel sv-span2" id="sv-daily"></section>
        <section class="mq-panel" id="sv-heat"></section>
        <section class="mq-panel" id="sv-log"></section>
      </div></div>`;
  }
  svPaint();
  const jobs = [
    api("GET", "/dashboard?days=30").then((d) => { MX.dash = MX.dash || d; MX.sessions = d.sessions || []; MX.diag = d.diagnostics || {}; if (!MX.dash.watch) MX.dash = d; }).catch(() => {}),
    api("GET", "/storage/health").then((h) => { MX.health = h; }).catch(() => {}),
    api("GET", "/statistics?days=30").then((s) => { MX.stats = s; }).catch(() => {}),
    api("GET", "/activity?page=1&limit=25").then((d) => { MX.feed = (d && d.rows) || []; }).catch(() => {}),
    api("GET", "/live/status").then((s) => { if (s && s.enabled) MX.mode = s.mode || MX.mode; }).catch(() => {}),
  ];
  if (!MX.server) jobs.push(api("GET", "/jellyfin/system").then((s) => { MX.server = (s && s.ServerName) || ""; MX.version = (s && s.Version) || ""; }).catch(() => {}));
  await Promise.all(jobs);
  if (!document.getElementById("sv-root")) return;
  mxSample(); _svShape = ""; svPaint(); mxBrand();
  startLive();
  if (_svTimer) clearInterval(_svTimer);
  _svTimer = setInterval(() => {
    const v = document.getElementById("view-server");
    if (!v || !v.classList.contains("active")) { clearInterval(_svTimer); _svTimer = null; return; }
    if (document.visibilityState !== "visible") return;
    Promise.all([
      api("GET", "/storage/health").then((h) => { MX.health = h; }).catch(() => {}),
      api("GET", "/activity?page=1&limit=25").then((d) => { MX.feed = (d && d.rows) || []; }).catch(() => {}),
    ]).then(() => svPaint(["tiles", "drives", "log"]));
  }, 30000);
}

/* The Statistics charts are drawn in a fixed box and scaled to the page. Their labels
   are kept at one readable size whatever the chart's width (set on each chart). */
(function mxChartText() {
  if (!window.ResizeObserver) return;
  const ro = new ResizeObserver((entries) => entries.forEach((e) => {
    const vb = e.target.viewBox && e.target.viewBox.baseVal;
    if (!vb || !vb.width || !e.contentRect.width) return;
    e.target.style.setProperty("--chart-fs", (11 * vb.width / e.contentRect.width).toFixed(2) + "px");
    e.target.classList.toggle("narrow", e.contentRect.width < 520);  // fewer axis labels
  }));
  const watch = (root) => {
    if (root.nodeType !== 1) return;
    (root.matches("svg.chart") ? [root] : []).concat([...root.querySelectorAll("svg.chart")])
      .forEach((svg) => { if (!svg._mxFit) { svg._mxFit = true; ro.observe(svg); } });
  };
  new MutationObserver((list) => list.forEach((r) => r.addedNodes.forEach(watch))).observe(document.documentElement, { subtree: true, childList: true });
  if (document.body) watch(document.body);
})();

/* --------------------------------------------------------- page URLs */
// Every page is a real URL, so Back, Forward, reload and shared links work.
// The server answers these paths with the app (see main.py).
const MX_PATHS = { dashboard: "/", server: "/live", activity: "/activity", libraries: "/libraries", users: "/users",
  statistics: "/statistics", seerr: "/seerr", discord: "/discord", broadcast: "/broadcast", settings: "/settings",
  documentation: "/docs", about: "/about" };
const MX_DETAIL = ["item", "user", "library", "ip"];
let _mxRouting = false;
function mxPush(path) {
  if (_mxRouting || location.pathname === path) return;
  try { history.pushState(null, "", path); } catch (e) {}
}
function mxRoute(path) {
  _mxRouting = true;
  try {
    const m = /^\/(item|user|library|ip)\/(.+)$/.exec(path);
    if (m) { openDetail(m[1], decodeURIComponent(m[2]), ""); return; }
    // Sonarr & Radarr used to be its own page (/arrivals); it is now Notifications on the Discord page.
    if (path === "/arrivals") { mxGo("discord"); if (typeof arJump === "function") arJump(); return; }
    const view = Object.keys(MX_PATHS).find((v) => MX_PATHS[v] === path) || "dashboard";
    const cur = document.querySelector(".side-item.active");
    const detail = document.getElementById("view-detail");
    if (cur && cur.dataset.view === view && !(detail && detail.classList.contains("active"))) return;
    mxGo(view);
  } finally { _mxRouting = false; }
}
(function mxWrapDetail() {
  if (typeof openDetail !== "function") return;
  const open = openDetail;
  // app.js calls openDetail by name, so replacing the global binding records every drill-in.
  openDetail = function (kind, id, name) {
    if (id && MX_DETAIL.includes(kind)) mxPush(`/${kind}/${encodeURIComponent(id)}`);
    const out = open.call(this, kind, id, name);
    mxPopClose();
    mxTopbarState();  // shows the top bar's Back button
    return out;
  };
})();
window.addEventListener("popstate", () => mxRoute(location.pathname));

/* Jellyfin artwork through Marquee when this device can't reach Jellyfin.
   Poster and backdrop links use Jellyfin's public address, or its internal one
   when there is none (http://localhost:8096, http://jellyfin:8096). A phone or
   another computer can't load those, so such images are fetched through
   Marquee's /api/jfimg/ instead: straight away when the address can't work
   from here, and after a failed load otherwise. Covers <img> and inline
   background images, wherever they're drawn. */
(function mxImageFallback() {
  const JF = /^(?:.*?\/)?((?:Items\/[A-Za-z0-9-]+\/Images\/[A-Za-z]+(?:\/\d+)?)|(?:Users\/[A-Za-z0-9-]+\/Images\/Primary))$/;
  const local = (h) => h === "localhost" || h === "::1" || h === "[::1]" || /^127\./.test(h) || !h.includes(".");
  const hereLocal = local(location.hostname);
  let always = false; // set once one direct load has failed: then every Jellyfin image goes through Marquee
  const viaMarquee = (raw) => {
    let u;
    try { u = new URL(raw, location.href); } catch (e) { return null; }
    if (u.origin === location.origin) return null; // already ours
    const m = JF.exec(u.pathname);
    if (!m) return null;
    if (!always && !(local(u.hostname) && !hereLocal)) return null;
    return `/api/jfimg/${m[1]}${u.search}`;
  };
  const fixImg = (img) => {
    const to = img.getAttribute("src") && viaMarquee(img.getAttribute("src"));
    if (to) img.setAttribute("src", to);
  };
  const fixBg = (el) => {
    const bg = el.style && el.style.backgroundImage;
    const m = bg && /url\(["']?([^"')]+)["']?\)/.exec(bg);
    const to = m && viaMarquee(m[1]);
    if (to) el.style.backgroundImage = `url("${to}")`;
  };
  const sweep = (root) => {
    if (root.nodeType !== 1) return;
    if (root.tagName === "IMG") fixImg(root);
    if (root.hasAttribute("style")) fixBg(root);
    root.querySelectorAll("img[src]").forEach(fixImg);
    root.querySelectorAll("[style*='background-image']").forEach(fixBg);
  };
  document.addEventListener("error", (e) => {
    const img = e.target;
    if (!img || img.tagName !== "IMG" || img.dataset.mxImgTried) return;
    img.dataset.mxImgTried = "1";
    const before = always;
    always = true;
    fixImg(img);
    if (!before) sweep(document.body);
  }, true);
  new MutationObserver((list) => list.forEach((r) => {
    if (r.type === "childList") r.addedNodes.forEach(sweep);
    else if (r.target.nodeType === 1) (r.attributeName === "src" ? fixImg(r.target) : fixBg(r.target));
  })).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["src", "style"] });
  if (document.body) sweep(document.body);
  else document.addEventListener("DOMContentLoaded", () => sweep(document.body));
})();

/* Inside the Android app (window.MarqueeApp): a way back to the app's own
   connection screen, under Help. Added after app.js has wired the rail, so its
   page-switching click handlers never land on this item. */
window.addEventListener("load", () => setTimeout(() => {
  const app = window.MarqueeApp;
  const about = document.querySelector('.side-item[data-view="about"]');
  if (!app || typeof app.openSetup !== "function" || !about || document.getElementById("mx-phone-app")) return;
  const b = document.createElement("button");
  b.type = "button";
  b.id = "mx-phone-app";
  b.className = "side-item";
  b.innerHTML = `<span class="ic-slot">${typeof icon === "function" ? icon("server") : ""}</span> Server address`;
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    const backdrop = document.getElementById("nav-backdrop");
    if (backdrop && backdrop.classList.contains("open")) backdrop.click(); // close the drawer
    app.openSetup();
  });
  about.after(b);
}, 0));

/* ================================================ DISCORD, MADE SIMPLE */
// Everyone runs their own Discord bot inside their own Marquee. This page walks them through it:
// make the bot, paste its token, add it to their server, pick a channel, pick what to post.
// One question per screen, plain words, one obvious button. The API is /api/discord/own
// (discord-own-api.md in the notes). Until the server has it, Discord opens today's pages.
const DZ = { st: null, step: 0, chans: null, chanErr: false, pick: null, picks: null, waiting: false, poll: null, pollUntil: 0, note: "", moving: false, done: false, look: null, ask: null, reveal: false };
const DZ_PORTAL = "https://discord.com/developers/applications";
// `start`: switched on the first time someone reaches "What should it post?" (the server starts them all off).
const DZ_ITEMS = [
  { key: "now_playing", title: "Now playing", line: "Who's watching what, as it happens.", design: "now_playing", start: true },
  { key: "server_health", title: "Server health", line: "One message that stays up to date.", design: "server_status", start: true },
  { key: "storage", title: "Storage", line: "A heads-up when a drive needs you." },
];
// "Change how it looks": the built-in look or one of the person's designs.
// Storage heads-ups always use Marquee's own look, so they have no picker.
const DZ_LOOK = {
  now_playing: { type: "now_playing", title: "Now playing", line: "Built in. Artwork, a play bar and links.",
    lead: "Pick one. Marquee uses it for every Now playing message.",
    cap: "Shown with what's playing now. The play bar and times move when something changes, not every second." },
  server_health: { type: "server_status", title: "Server health", line: "Built in. Streams, drives and what's in your libraries.",
    lead: "Pick one. Marquee uses it for the Server health message.",
    cap: "Shown with your server right now. It updates when something changes, at most once every 5 minutes." },
};
const DZ_TICK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
const DZ_WARN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l10 18H2z"/><path d="M12 10v4M12 17.5h.01"/></svg>';
const DZ_EXT = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>';
const DZ_DOWN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>';
function dzAgo(iso) {
  const t = Date.parse(iso || ""); if (!t) return "";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "just now";
  const n = (v, w) => `${v} ${w}${v === 1 ? "" : "s"} ago`;
  if (s < 3600) return n(Math.floor(s / 60), "minute");
  if (s < 86400) return n(Math.floor(s / 3600), "hour");
  return n(Math.floor(s / 86400), "day");
}
const dzOnline = (st) => !!(st && st.bot && st.bot.state === "online");
// 1 make the bot, 2 its token, 3 add it to a server, 4 where, 5 what; 0 is the everyday page.
// Names are only ever shown with text in them: never "#" alone or "on ." (an older database can
// hold a channel Marquee can no longer find).
const dzChName = (c) => (c && c.name ? `#${c.name}` : "");
const dzSvName = (st) => (st && st.server && st.server.name) || "";
// Set up before (something was posting), whatever is missing now.
const dzHadSetup = (st) => !!st.setup_done || ((st.items || []).some((i) => i.on));
// The channel it used to post in is gone: it needs picking again.
const dzLostChannel = (st) => !dzChName(st.channel) && (dzHadSetup(st) || !!st.channel_reason);
function dzStepFor(st) {
  // Discord turned the token down: the token step, set up or not, with the server's own sentence.
  if (st.configured && st.bot && st.bot.state === "bad_token") return 2;
  // After setup: a channel Marquee can't find means picking one again. While the bot is offline it
  // can't list channels, so the everyday page says so instead (with channel_reason).
  if (st.setup_done) return dzChName(st.channel) || !dzOnline(st) ? 0 : 4;
  if (!st.configured) return dzHadSetup(st) ? 2 : 1;       // set up before but no token now: straight to the token
  if (!st.added || !st.server) return 3;
  if (!dzChName(st.channel) || !st.channel.can_post) return 4;
  return 5;
}
function dzItem(key) { return ((DZ.st && DZ.st.items) || []).find((i) => i.key === key) || { key, on: false }; }
// A failed check keeps the last answer on screen; null tells the caller it failed.
async function dzLoad() {
  try { DZ.st = await api("GET", "/discord/own"); } catch (e) { return null; }
  dzSyncRail(DZ.st);
  return DZ.st;
}
// The sidebar's server card says what this page says about the bot (it reads the same pill
// /api/health sets), so the two never disagree between health checks.
function dzSyncRail(st) {
  if (!st || !st.bot || typeof setPill !== "function" || !document.getElementById("pill-bot")) return;
  setPill("pill-bot", "● bot", dzOnline(st) ? "ok" : st.configured ? "bad" : "");
  if (typeof mxRailCard === "function") mxRailCard();
}
async function mxDiscordOpen() {
  if (typeof mxArrOpen === "function") mxArrOpen();   // Notifications (Sonarr & Radarr), under the Discord page
  dzShow(await dzLoad());
}
// Today's pages when the server doesn't have the simple page yet; otherwise the step they're on,
// or the everyday page.
function dzShow(st) {
  const back = document.getElementById("dz-back");
  if (!st) {
    dzWatch(false);
    if (back) back.classList.add("hidden");
    openDiscordAdvanced();
    mxTopbarState();  // the page changed after the nav click had already set the top bar for the old one
    return;
  }
  if (back) back.classList.remove("hidden");
  $("#discord-subtabs").classList.add("hidden");
  showView("discord");
  DZ.step = dzStepFor(st); DZ.waiting = false; DZ.note = ""; DZ.moving = false; DZ.done = false; DZ.picks = null; DZ.look = null; DZ.ask = null; DZ.reveal = false;
  DZ.chans = null; DZ.chanErr = false; DZ.pick = st.channel ? st.channel.id : null;
  dzRender();
  mxTopbarState();
}
function dzStartPicks() {
  const any = ((DZ.st && DZ.st.items) || []).some((i) => i.on);
  DZ.picks = {};
  DZ_ITEMS.forEach((it) => { DZ.picks[it.key] = any ? !!dzItem(it.key).on : !!it.start; });
}
function dzNotice() { const n = DZ.st && DZ.st.notice; return n ? `<p class="ez-sub" role="status">${mxEsc(n)}</p>` : ""; }
function dzNote() { return DZ.note ? `<p class="ez-sub" role="status">${mxEsc(DZ.note)}</p>` : ""; }
function dzBotName() { return (DZ.st && DZ.st.bot && DZ.st.bot.name) || "Your bot"; }
function dzAvatar(cls) {
  const a = DZ.st && DZ.st.bot && DZ.st.bot.avatar;
  return a ? `<img class="${cls}" src="${mxEsc(a)}" alt="" />` : `<img class="${cls}" src="/static/img/marquee-icon-compact.svg" alt="" />`;
}
function dzStepsBar(on) {
  const labels = ["Make a bot", "Token", "Add to server", "Where", "What", "Done"], last = labels.length;
  return `<ol class="ez-steps" aria-label="Setup steps">${labels.map((l, i) => {
    const n = i + 1, done = n < on || on === last, cls = done ? "done" : n === on ? "on" : "";
    return `<li class="s ${cls}"${n === on ? ' aria-current="step"' : ""}><i>${done ? DZ_TICK : n}</i><span class="t">${l}</span></li>${n < last ? '<li class="line" aria-hidden="true"></li>' : ""}`;
  }).join("")}</ol>`;
}
function dzRender() {
  const box = document.getElementById("discord-simple");
  if (!box || !DZ.st) return;
  if (DZ.step === 5 && !DZ.picks) dzStartPicks();
  let html;
  if (DZ.look) html = dzLookHTML();
  else if (DZ.done) html = dzDoneHTML();
  else if (DZ.step === 1) html = dzMakeHTML();
  else if (DZ.step === 2) html = dzTokenHTML();
  else if (DZ.step === 3) html = dzAddHTML();
  else if (DZ.step === 4) html = dzWhereHTML();
  else if (DZ.step === 5) html = dzWhatHTML();
  else html = dzDayHTML();
  box.innerHTML = html;
  box.querySelectorAll("[data-dz]").forEach((b) => (b.onclick = () => dzAction(b.dataset.dz, b)));
  box.querySelectorAll("[data-dz-chan]").forEach((b) => (b.onclick = () => dzPickChannel(b.dataset.dzChan)));
  box.querySelectorAll("[data-dz-srv]").forEach((b) => (b.onclick = () => dzPickServer(b.dataset.dzSrv)));
  box.querySelectorAll("[data-dz-item]").forEach((b) => (b.onclick = () => (DZ.step === 5 && !DZ.done ? dzPickItem(b.dataset.dzItem, b) : dzToggle(b.dataset.dzItem, b))));
  box.querySelectorAll("[data-dz-look]").forEach((b) => (b.onclick = () => dzLookOpen(b.dataset.dzLook)));
  box.querySelectorAll("[data-dz-ich]").forEach((sel) => (sel.onchange = () => dzMoveItem(sel.dataset.dzIch, sel.value, sel)));
  box.querySelectorAll("[data-dz-lk]").forEach((b) => (b.onclick = () => dzLookPick(b.dataset.dzLk === "" ? null : Number(b.dataset.dzLk), box)));
  const tok = box.querySelector("#dz-token");
  if (tok) {
    const go = box.querySelector('[data-dz="token"]');
    tok.oninput = () => { if (go) go.disabled = !tok.value.trim(); };
    tok.onkeydown = (e) => { if (e.key === "Enter" && tok.value.trim()) dzAction("token"); };
  }
  if (DZ.look && DZ.look.list) dzLookPreview(box);
  if (DZ.step === 4 && !DZ.chans && dzOnline(DZ.st) && !DZ.done) dzLoadChannels();
  else if (box.querySelector(".ez-chpick") && !DZ.chans && !DZ.chanBusy && dzOnline(DZ.st)) dzLoadChannels();
  if (DZ.step === 5 && !DZ.done) dzPreviews(box);
  const h = box.querySelector("h1"); if (h && DZ.focus) { h.setAttribute("tabindex", "-1"); h.focus(); DZ.focus = false; }
}
/* 1. Make your Discord bot: every click in the Developer Portal. */
function dzMakeHTML() {
  return `<div class="ez"><div class="ez-card">${dzStepsBar(1)}
    <h1>Make your Discord bot</h1>
    <p class="lead">Marquee posts through a bot that belongs to you. Making one is free and takes about two minutes.</p>
    <ol class="ez-guide">
      <li><span>Open the Discord Developer Portal and sign in with your Discord account.<br>
        <a class="ez-btn2" href="${DZ_PORTAL}" target="_blank" rel="noopener noreferrer">${DZ_EXT}Open Discord Developer Portal</a></span></li>
      <li><span>Press <b>New Application</b>. Type a name, such as <b>Marquee</b>, tick the box to agree, and press <b>Create</b>.</span></li>
      <li><span>In the menu on the left, press <b>Bot</b>.</span></li>
      <li><span>If you like, give it Marquee's picture: next to <b>Icon</b>, upload the file below.<br>
        <a class="ez-btn2" href="/static/img/icon-512.png" download="marquee-bot.png">${DZ_DOWN}Download Marquee's picture</a></span></li>
      <li><span>Press <b>Reset Token</b>, then <b>Yes, do it!</b> Discord may ask for your password or a code first.</span></li>
      <li><span>Press <b>Copy</b>. Keep the token to yourself: anyone who has it can use your bot.</span></li>
      <li><span>Leave the three switches under <b>Privileged Gateway Intents</b> off. Marquee doesn't need them.</span></li>
    </ol>
    <button class="ez-go" type="button" data-dz="to2">I've copied the token</button>
    ${dzNotice()}${dzNote()}
  </div></div>`;
}
/* 2. Paste your bot's token: checked with Discord straight away. */
function dzTokenHTML() {
  const st = DZ.st, bad = st.bot && st.bot.state === "bad_token";
  const guide = st.guide_url ? `<p class="ez-sub">Running Marquee in Portainer or Docker? You can put the token there instead. <a href="${mxEsc(st.guide_url)}" target="_blank" rel="noopener noreferrer">See how</a></p>` : "";
  // This page sets the token everywhere, the Windows app included. Only a token from the
  // container's DISCORD_TOKEN variable is out of its reach, and the server says where it is.
  if (st.token_editable === false) {
    return `<div class="ez"><div class="ez-card">${dzStepsBar(2)}
      <h1>Your bot's token</h1>
      ${bad && st.bot.error ? `<div class="ez-warn" role="alert">${DZ_WARN}<span><b>${mxEsc(st.bot.error)}</b></span></div>` : ""}
      <div class="ez-warn" role="status">${DZ_WARN}<span><b>${mxEsc(st.token_where || "Your bot's token is set outside Marquee.")}</b></span></div>
      <button class="ez-go" type="button" data-dz="refresh">Check again</button>
      ${dzNotice()}${dzNote()}
    </div></div>`;
  }
  return `<div class="ez"><div class="ez-card">${dzStepsBar(2)}
    <h1>Paste your bot's token</h1>
    <p class="lead">Paste the token you copied. Marquee checks it with Discord straight away.</p>
    ${bad ? `<div class="ez-warn" role="alert">${DZ_WARN}<span>${st.bot.error ? `<b>${mxEsc(st.bot.error)}</b>` : "<b>Discord didn't accept that token.</b> Press <b>Reset Token</b> in the Developer Portal and paste the new one."}</span></div>` : ""}
    <div class="ez-secret"><label class="ez-label" for="dz-token">Bot token</label>
      <input id="dz-token" class="ez-input" type="${DZ.reveal ? "text" : "password"}" autocomplete="off" spellcheck="false" placeholder="Paste the token here">
      <button class="ez-reveal" type="button" data-dz="reveal">${DZ.reveal ? "Hide" : "Show"}</button></div>
    ${dzNote()}
    <button class="ez-go" type="button" data-dz="token" disabled>Check the token</button>
    ${guide}
    <button class="ez-quiet" type="button" data-dz="to1">Back to making the bot</button>
  </div></div>`;
}
/* 3. Add your bot to your server: Discord asks which server; this page notices by itself. */
function dzAddHTML() {
  const st = DZ.st, wait = DZ.waiting, online = dzOnline(st);
  const who = `<div class="ez-done ez-who">${dzAvatar("ez-av")}<span>Signed in as <b>${mxEsc(dzBotName())}</b></span></div>`;
  // In more than one server and none chosen yet: which one?
  if (st.added && !st.server && (st.servers || []).length > 1) {
    return `<div class="ez"><div class="ez-card">${dzStepsBar(3)}${who}
      <h1>Which server should Marquee use?</h1>
      <p class="lead">Your bot is in more than one server. Pick the one for Marquee.</p>
      <div class="ez-list" role="radiogroup" aria-label="Servers">${st.servers.map((s) => `<button type="button" class="ez-opt" role="radio" aria-checked="false" data-dz-srv="${mxEsc(s.id)}"><span class="r" aria-hidden="true"></span><span>${mxEsc(s.name || "A server with no name")}</span><em></em></button>`).join("")}</div>
      ${dzNotice()}${dzNote()}
    </div></div>`;
  }
  return `<div class="ez"><div class="ez-card">${dzStepsBar(3)}${online ? who : ""}
    <h1>Add your bot to your server</h1>
    <p class="lead">Discord asks which server to add it to. Pick yours and press <b>Authorize</b>.</p>
    ${!online ? `<div class="ez-warn" role="status">${DZ_WARN}<span><b>${mxEsc((st.bot && st.bot.error) || "Your bot is still signing in.")}</b> <button class="ez-quiet" type="button" data-dz="refresh">Check again</button></span></div>` : ""}
    ${wait ? `<div class="ez-wait"><span class="ez-spin" aria-hidden="true"></span><span>Finish in Discord, then come back here. This page notices by itself.</span></div>
      <button class="ez-go" type="button" data-dz="check">I've added it</button>
      <button class="ez-quiet" type="button" data-dz="add">Open Discord again</button>`
      : `<button class="ez-go" type="button" data-dz="add"${online && st.invite_url ? "" : " disabled"}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>Add to my server</button>`}
    ${dzNotice()}${dzNote()}
  </div></div>`;
}
/* 4. Where should Marquee post? */
function dzWhereHTML() {
  const st = DZ.st, chans = DZ.chans;
  const sel = chans && DZ.pick ? chans.find((c) => c.id === DZ.pick) : null;
  // The saved channel was deleted in Discord: say so above the list.
  const saved = st.channel, gone = !!(saved && !saved.can_post && chans && !DZ.chanErr && !chans.some((c) => c.id === saved.id));
  const list = !chans ? (dzOnline(st) ? '<p class="ez-sub">Finding your channels…</p>' : `<div class="ez-warn" role="status">${DZ_WARN}<span><b>${mxEsc((st.bot && st.bot.error) || "Your bot is offline right now.")}</b> <button class="ez-quiet" type="button" data-dz="refresh">Check again</button></span></div>`)
    : DZ.chanErr ? '<button class="ez-quiet" type="button" data-dz="chans">Look for channels again</button>'
    : !chans.length ? '<p class="ez-sub">Your bot can\'t see any text channels in this server yet.</p>'
    : `<div class="ez-list" role="radiogroup" aria-label="Channels">${chans.map((c) => {
        const on = c.id === DZ.pick;
        return `<button type="button" class="ez-opt${on ? " on" : ""}" role="radio" aria-checked="${on}" data-dz-chan="${mxEsc(c.id)}"><span class="r" aria-hidden="true"></span><span>${c.name ? `<span class="hash">#</span>${mxEsc(c.name)}` : "A channel with no name"}</span><em>${on && c.can_post ? "Your bot can post here" : ""}</em></button>`;
      }).join("")}</div>`;
  const problem = sel && !sel.can_post;
  return `<div class="ez"><div class="ez-card">${dzStepsBar(4)}
    ${dzSvName(st) ? `<div class="ez-done">${DZ_TICK}<span>Added to ${mxEsc(dzSvName(st))}</span></div>` : ""}
    <h1>Where should Marquee post?</h1>
    <p class="lead">Pick one channel. Most people make one just for Marquee.</p>
    ${dzLostChannel(st) && !sel && !gone ? `<div class="ez-warn" role="status">${DZ_WARN}<span><b>${mxEsc(st.channel_reason || "Marquee can't find the channel it used to post in.")}</b>${dzOnline(st) ? " Pick one below." : ""}</span></div>` : ""}
    ${gone && !sel ? `<div class="ez-warn" role="alert">${DZ_WARN}<span><b>${mxEsc(saved.reason || "That channel isn't in your Discord server any more.")}</b> ${mxEsc(saved.fix || "")}</span></div>` : ""}
    ${list}
    ${problem ? `<div class="ez-warn" role="alert">${DZ_WARN}<span><b>${mxEsc(sel.reason || "Your bot can't post there yet.")}</b> ${mxEsc(sel.fix || "")}</span></div>
      <button class="ez-go" type="button" data-dz="recheck">Check again</button>`
      : `<button class="ez-go" type="button" data-dz="next4"${sel ? "" : " disabled"}>${DZ.moving || st.setup_done ? "Save" : "Next"}</button>`}
    ${sel && sel.can_post ? '<button class="ez-quiet" type="button" data-dz="test">Send a test message</button>' : ""}
    ${dzNotice()}${dzNote()}
  </div></div>`;
}
/* 5. What should it post? */
function dzWhatHTML() {
  return `<div class="ez"><div class="ez-card">${dzStepsBar(5)}
    <h1>What should it post?</h1>
    <p class="lead">Turn on what you want. You can change this any time.</p>
    ${DZ_ITEMS.map((it) => {
      const on = !!(DZ.picks || {})[it.key];
      return `<div class="ez-pick${on ? " on" : ""}"><div><h3><button type="button" class="ez-sw${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="${it.title}" data-dz-item="${it.key}"></button>${it.title}</h3><p>${it.line}</p></div>
        <div class="ez-prev" aria-hidden="true"><div class="ez-prev-in" data-dz-prev="${it.key}"></div></div></div>`;
    }).join("")}
    <button class="ez-go" type="button" data-dz="finish">Finish</button>
    ${dzNotice()}${dzNote()}
  </div></div>`;
}
/* 6. You're all set. */
function dzDoneHTML() {
  const st = DZ.st;
  return `<div class="ez"><div class="ez-card">${dzStepsBar(6)}
    <h1>You're all set</h1>
    <p class="lead"><b>${mxEsc(dzBotName())}</b> is posting${dzChName(st.channel) ? ` in <b>${mxEsc(dzChName(st.channel))}</b>` : ""}${dzSvName(st) ? ` on <b>${mxEsc(dzSvName(st))}</b>` : ""}.</p>
    <div class="ez-sum">${DZ_ITEMS.map((it) => dzItem(it.key).on ? `<div>${DZ_TICK}<span>${it.title}</span></div>` : `<div><span class="ez-gap"></span><span class="ez-off">${it.title} is off</span></div>`).join("")}</div>
    <button class="ez-go" type="button" data-dz="done">Done</button>
  </div></div>`;
}
/* The everyday page. */
function dzDayHTML() {
  const st = DZ.st, ch = st.channel;
  const down = !dzOnline(st);
  return `<div class="ez"><div class="ez-day">
    <h1>Discord</h1>
    ${down ? `<div class="ez-warn" role="alert">${DZ_WARN}<span><b>${mxEsc((st.bot && st.bot.error) || "Your bot is offline right now.")}</b> Marquee keeps trying to connect it. <button class="ez-quiet" type="button" data-dz="refresh">Check again</button></span></div>` : ""}
    ${dzNotice()}
    ${!dzChName(ch) && st.channel_reason ? `<p class="ez-sub">${mxEsc(st.channel_reason)}</p>` : ""}
    ${dzChName(ch) ? `<div class="ez-where"><span class="dot${down || !ch.can_post ? " off" : ""}"></span>${dzAvatar("ez-av ez-av-sm")}<span><b>${mxEsc(dzBotName())}</b> posts in ${dzSplit() ? "a few channels" : `<b>${mxEsc(dzChName(ch))}</b>`}${dzSvName(st) ? ` on <b>${mxEsc(dzSvName(st))}</b>` : ""}.</span></div>` : ""}
    ${ch && !ch.can_post && !down ? `<div class="ez-warn" role="alert">${DZ_WARN}<span><b>${mxEsc(ch.reason || "Your bot can't post there right now.")}</b> ${mxEsc(ch.fix || "")} <button class="ez-quiet" type="button" data-dz="refresh">Check again</button> <button class="ez-quiet" type="button" data-dz="move">Choose another channel</button></span></div>` : ""}
    ${DZ_ITEMS.map((it) => {
      const s = dzItem(it.key), on = !!s.on;
      const when = on ? (s.last_posted ? `Last posted ${dzAgo(s.last_posted)}.` : "Posts the next time there's something to say.") : "Off.";
      return `<div class="ez-row${on ? "" : " off"}"><div><h3>${it.title}</h3><p>${it.line} ${when}</p>
        ${on ? dzChPickHTML(it, s) : ""}
        ${s.last_error && on ? `<p class="ez-err">${mxEsc(s.last_error)}</p>` : ""}
        ${DZ_LOOK[it.key] ? `<button class="ez-quiet ez-look-btn" type="button" data-dz-look="${it.key}">Change how it looks</button>` : ""}</div>
        <button type="button" class="ez-sw${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="${it.title}" data-dz-item="${it.key}"${down ? " disabled" : ""}></button></div>`;
    }).join("")}
    ${dzNote()}
    <div class="ez-foot"><button class="ez-quiet" type="button" data-dz="move"${down ? " disabled" : ""}>${dzPerItem() ? "Move everything to one channel" : "Post somewhere else"}</button><button class="ez-quiet" type="button" data-dz="test"${down ? " disabled" : ""}>Send a test message</button><button class="ez-quiet" type="button" data-dz="advanced">Advanced</button></div>
    ${DZ.ask ? dzAskHTML() : `<div class="ez-leave"><button class="ez-quiet" type="button" data-dz="clearask"${down ? " disabled" : ""}>Clear your bot's messages</button><button class="ez-quiet" type="button" data-dz="removeask"${down ? " disabled" : ""}>Remove your bot from your Discord</button></div>`}
  </div></div>`;
}
/* One plain line before either step that can't be undone. */
function dzAskHTML() {
  const st = DZ.st, clear = DZ.ask === "clear";
  const sv = mxEsc(dzSvName(st) || "your Discord server");
  // Both take down everything the bot posted, test messages and Storage heads-ups included.
  const q = clear ? `Take down every message your bot posted in <b>${sv}</b> and stop posting? Your bot stays in the server.`
    : `Remove your bot from <b>${sv}</b>? All its messages go too. You can add it back any time.`;
  return `<div class="ez-ask" role="group" aria-label="${clear ? "Clear your bot's messages" : "Remove your bot from your Discord"}"><p>${q}</p>
    <div><button class="ez-danger" type="button" data-dz="${clear ? "clear" : "remove"}">${clear ? "Clear messages" : "Remove the bot"}</button><button class="ez-quiet" type="button" data-dz="askcancel">Cancel</button></div></div>`;
}
async function dzLoadChannels() {
  DZ.chanBusy = true;
  try { const d = await api("GET", "/discord/own/channels"); DZ.chans = (d && d.channels) || []; DZ.chanErr = false; }
  catch (e) { DZ.chans = []; DZ.chanErr = true; DZ.note = e.message; }
  DZ.chanBusy = false;
  dzRender();
}
/* Every post has its own channel (1.0.3): items carry "channel". An older server has one for all. */
function dzPerItem() { return ((DZ.st && DZ.st.items) || []).some((i) => i && "channel" in i); }
function dzItemCh(s) { return (s && s.channel) || (DZ.st && DZ.st.channel) || null; }
function dzSplit() {
  if (!dzPerItem()) return false;
  const ids = new Set(((DZ.st && DZ.st.items) || []).filter((i) => i.on && i.channel).map((i) => i.channel.id));
  return ids.size > 1;
}
/* "Posts in #channel": a picker once the channel list is in; plain words until then. */
function dzChPickHTML(it, s) {
  if (!dzPerItem()) return "";
  const cur = dzItemCh(s), down = !dzOnline(DZ.st);
  const name = cur ? dzChName(cur) : "";
  if (!DZ.chans || !DZ.chans.length || down) {
    return name ? `<p class="ez-chpick">Posts in <b>${mxEsc(name)}</b></p>` : "";
  }
  const list = DZ.chans.slice();
  if (cur && !list.some((c) => c.id === cur.id)) list.unshift({ id: cur.id, name: cur.name || "", can_post: false, reason: "", fix: "" });
  const opts = list.map((c) => `<option value="${mxEsc(c.id)}"${cur && c.id === cur.id ? " selected" : ""}${!c.can_post && !(cur && c.id === cur.id) ? " disabled" : ""}>#${mxEsc(c.name || "unknown")}${c.can_post ? "" : " (can't post)"}</option>`).join("");
  const warn = cur && cur.can_post === false ? `<p class="ez-err">${mxEsc(cur.reason || "Your bot can't post there right now.")} ${mxEsc(cur.fix || "")}</p>` : "";
  return `<label class="ez-chpick">Posts in <select data-dz-ich="${it.key}" aria-label="Channel for ${mxEsc(it.title)}">${cur ? "" : '<option value="" selected disabled>Choose a channel</option>'}${opts}</select></label>${warn}`;
}
/* Moving a post: it comes down where it was and is posted fresh in the new channel, by your bot. */
async function dzMoveItem(key, channelId, sel) {
  if (!channelId) return;
  if (sel) sel.disabled = true;
  try {
    const d = await api("POST", "/discord/own/items", { key, on: true, channel_id: channelId });
    if (d && d.items) DZ.st.items = d.items;
    DZ.note = "";
  } catch (e) { DZ.note = e.message; }
  dzRender();
}
async function dzPickChannel(id) {
  DZ.pick = id; DZ.note = "";
  try {
    const ch = await api("POST", "/discord/own/channel", { channel_id: id });
    DZ.st.channel = ch;
    const c = (DZ.chans || []).find((x) => x.id === id);
    if (c) Object.assign(c, { can_post: ch.can_post, reason: ch.reason, fix: ch.fix });
  } catch (e) {
    // Gone since the list loaded, or Discord out of reach: keep the saved choice and look again.
    DZ.note = e.message; DZ.pick = DZ.st.channel ? DZ.st.channel.id : null; DZ.chans = null;
  }
  dzRender();
}
async function dzPickServer(id) {
  DZ.note = "";
  try { DZ.st = await api("POST", "/discord/own/server", { server_id: id }); }
  catch (e) { DZ.note = e.message; dzRender(); return; }
  DZ.step = dzStepFor(DZ.st); DZ.chans = null; DZ.pick = DZ.st.channel ? DZ.st.channel.id : null; DZ.focus = true;
  dzRender();
}
/* ---- Choose how a message looks: the built-in look or one of the person's designs. */
async function dzLookOpen(key) {
  if (!DZ_LOOK[key]) return;
  const cur = dzItem(key).design ?? null;
  const L = { key, list: null, pick: cur, cur, defSpec: null };
  DZ.look = L; DZ.note = ""; DZ.focus = true;
  const content = document.querySelector(".content"); if (content) content.scrollTop = 0;
  dzRender();
  try { L.list = ((await api("GET", "/templates")) || []).filter((t) => t.type === DZ_LOOK[key].type); }
  catch (e) { L.list = []; DZ.note = e.message; }
  // A design deleted in the designer reads as the built-in look until something else is picked.
  if (L.pick != null && !L.list.some((t) => t.id === L.pick)) L.pick = null;
  if (DZ.look === L) dzRender();
}
function dzLookHTML() {
  const L = DZ.look, d = DZ_LOOK[L.key];
  const opt = (id, name, line) => {
    const on = L.pick === id;
    return `<button type="button" class="ez-opt ez-opt2${on ? " on" : ""}" role="radio" aria-checked="${on}" data-dz-lk="${id == null ? "" : id}"><span class="r" aria-hidden="true"></span><span>${name}<small>${line}</small></span><em>${L.cur === id ? "In use" : ""}</em></button>`;
  };
  const list = L.list === null ? '<p class="ez-sub">Finding your designs…</p>'
    : opt(null, "Marquee's look", d.line) + L.list.map((t) => opt(t.id, mxEsc(t.name || "Untitled"), "Yours. Made in the designer.")).join("");
  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `<div class="ez"><div class="ez-look">
    <div class="ez-look-q"><h1>Choose how ${d.title} looks</h1><p class="lead">${d.lead}</p></div>
    <div class="ez-look-l"><div class="ez-list" role="radiogroup" aria-label="Looks">${list}</div></div>
    <div class="ez-look-p"><div class="discord-stage ez-look-prev"><div class="dc-msg">${dzAvatar("dc-avatar")}
      <div class="dc-content"><div class="dc-head"><span class="dc-name">${mxEsc(dzBotName())}</span><span class="dc-bot">APP</span><span class="dc-time">today at ${now}</span></div><div data-dz-lookprev></div></div></div></div>
      <p class="ez-look-cap">${d.cap}</p></div>
    <div class="ez-look-a"><button class="ez-go" type="button" data-dz="lookdone">Done</button><button class="ez-quiet" type="button" data-dz="looknew">Make a new design</button>${dzNote()}</div>
  </div></div>`;
}
function dzLookPick(id, box) {
  const L = DZ.look; if (!L) return;
  L.pick = id;
  box.querySelectorAll("[data-dz-lk]").forEach((b) => {
    const on = (b.dataset.dzLk === "" ? null : Number(b.dataset.dzLk)) === id;
    b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on));
  });
  dzLookPreview(box);
}
/* The picked look at full size, with real data: the same renderer the designer uses. */
async function dzLookPreview(box) {
  const L = DZ.look, el = box.querySelector("[data-dz-lookprev]");
  if (!L || !el || !L.list) return;
  const type = DZ_LOOK[L.key].type, want = L.pick;
  try {
    const t = want == null ? null : L.list.find((x) => x.id === want);
    if (!t && !L.defSpec) { const d = await api("GET", "/templates/default/" + type); L.defSpec = (d && d.spec) || d; }
    const res = await api("POST", "/preview", { type, spec: t ? t.spec : L.defSpec });
    if (DZ.look === L && L.pick === want && document.body.contains(el)) renderDiscord(el, res.embed, res.buttons, res.top_image);
  } catch (e) { if (document.body.contains(el)) el.innerHTML = `<p class="ez-sub">${mxEsc(e.message)}</p>`; }
}
/* "What should it post?" only remembers the switches; Finish saves them. */
function dzPickItem(key, btn) {
  const on = !DZ.picks[key]; DZ.picks[key] = on;
  btn.classList.toggle("on", on); btn.setAttribute("aria-checked", String(on));
  const card = btn.closest(".ez-pick"); if (card) card.classList.toggle("on", on);
}
async function dzToggle(key, btn) {
  const on = !(btn && btn.getAttribute("aria-checked") === "true");
  try { const d = await api("POST", "/discord/own/items", { key, on }); if (d && d.items) DZ.st.items = d.items; DZ.note = ""; }
  catch (e) { DZ.note = e.message; }
  dzRender();
}
/* Real previews of the built-in designs, the same renderer the designer uses. */
async function dzPreviews(box) {
  const sample = { author: { name: "Drive health" }, title: "A drive needs a look", color: 0xFFB23F,
    description: "This is what a heads-up looks like. Marquee only posts one when a drive needs you.",
    fields: [{ name: "Status", value: "Example", inline: true }], footer: { text: MX.server || "Your server" } };
  for (const it of DZ_ITEMS) {
    const el = box.querySelector(`[data-dz-prev="${it.key}"]`);
    if (!el) continue;
    if (!it.design) { renderDiscord(el, sample, [], ""); continue; }
    try {
      const spec = await api("GET", "/templates/default/" + it.design);
      const res = await api("POST", "/preview", { type: it.design, spec: (spec && spec.spec) || spec });
      if (document.body.contains(el)) renderDiscord(el, res.embed, res.buttons, res.top_image);
    } catch (e) { el.innerHTML = ""; }
  }
}
// After "Add to my server": look every 3 s (for up to 5 minutes) until the bot is in a server.
function dzWatch(on) {
  clearInterval(DZ.poll); DZ.poll = null;
  if (!on) return;
  DZ.pollUntil = Date.now() + 5 * 60000;
  DZ.poll = setInterval(async () => {
    const view = document.getElementById("view-discord");
    if (!view || !view.classList.contains("active") || Date.now() > DZ.pollUntil) { dzWatch(false); return; }
    if (document.visibilityState !== "visible") return;
    const st = await dzLoad();
    if (st && st.added) { dzWatch(false); DZ.waiting = false; DZ.step = dzStepFor(st); DZ.chans = null; DZ.pick = st.channel ? st.channel.id : null; DZ.focus = true; dzRender(); }
  }, 3000);
}
async function dzAction(what) {
  DZ.note = "";
  if (what === "to2") { DZ.step = 2; DZ.focus = true; dzRender(); return; }
  if (what === "to1") { DZ.step = 1; DZ.focus = true; dzRender(); return; }
  if (what === "reveal") {
    const t = document.getElementById("dz-token"), v = t ? t.value : "";
    DZ.reveal = !DZ.reveal; dzRender();
    const n = document.getElementById("dz-token"); if (n) { n.value = v; n.dispatchEvent(new Event("input")); n.focus(); }
    return;
  }
  if (what === "token") {
    const t = document.getElementById("dz-token"), token = t ? t.value.trim() : "";
    if (!token) return;
    const b = document.querySelector('#discord-simple [data-dz="token"]');
    if (b) { b.disabled = true; b.textContent = "Checking…"; }
    let st;
    try { st = await api("POST", "/discord/own/token", { token }); }
    catch (e) {
      DZ.note = e.message; dzRender();
      const n = document.getElementById("dz-token"); if (n) { n.value = token; n.dispatchEvent(new Event("input")); }
      return;
    }
    DZ.st = st; dzSyncRail(st); DZ.reveal = false; DZ.step = dzStepFor(st); DZ.focus = true;
    if (DZ.step === 2 && st.bot && st.bot.state !== "bad_token") DZ.step = 3;  // saved; the bot may still be signing in
    dzRender(); return;
  }
  if (what === "add") {
    if (DZ.st.invite_url) window.open(DZ.st.invite_url, "_blank", "noopener");
    DZ.waiting = true; dzWatch(true); dzRender(); return;
  }
  if (what === "check" || what === "refresh" || what === "recheck") {
    const st = await dzLoad();
    if (!st) { DZ.note = "Marquee couldn't check just now. Try again in a moment."; dzRender(); return; }
    if (what === "check") {
      if (st.added) { DZ.waiting = false; dzWatch(false); DZ.step = dzStepFor(st); DZ.chans = null; DZ.pick = st.channel ? st.channel.id : null; DZ.focus = true; }
      else DZ.note = "Not added yet. Finish in Discord, then try again.";
      dzRender(); return;
    }
    if (what === "recheck" && DZ.pick && dzOnline(st)) { await dzPickChannel(DZ.pick); return; }
    // Check again: start from what the server says now (the bot may have been taken out of Discord).
    const was = DZ.step;
    dzShow(st);
    if (DZ.step !== was || !document.getElementById("view-discord").classList.contains("active")) return;
    if (!dzOnline(st)) DZ.note = "Still offline. Marquee keeps trying to connect your bot.";
    else if (DZ.step === 0 && st.channel) DZ.note = st.channel.can_post ? "Your bot can post there now." : "Marquee checked again. It still needs the change above.";
    dzRender(); return;
  }
  if (what === "chans") { DZ.chans = null; DZ.chanErr = false; DZ.note = ""; dzRender(); return; }
  if (what === "next4") {
    if (DZ.moving || DZ.st.setup_done) { DZ.moving = false; DZ.step = 0; }
    else DZ.step = 5;
    DZ.focus = true; dzRender(); return;
  }
  if (what === "test") {
    try { await api("POST", "/discord/own/test"); DZ.note = `Sent. Look in ${dzChName(DZ.st.channel) || "your channel"} in Discord.`; }
    catch (e) {
      DZ.note = e.message;
      // On the everyday page the channel's own warning says the same thing, with buttons.
      const st = await dzLoad();
      if (st && DZ.step === 0 && st.channel && !st.channel.can_post) DZ.note = "";
    }
    dzRender(); return;
  }
  if (what === "finish") {
    try {
      for (const it of DZ_ITEMS) {
        const want = !!(DZ.picks || {})[it.key];
        if (want !== !!dzItem(it.key).on) {
          const d = await api("POST", "/discord/own/items", { key: it.key, on: want });
          if (d && d.items) DZ.st.items = d.items;
        }
      }
      DZ.st = await api("POST", "/discord/own/finish");
    } catch (e) { DZ.note = e.message; dzRender(); return; }
    DZ.done = true; DZ.picks = null; DZ.focus = true; dzRender(); return;
  }
  if (what === "done") { DZ.done = false; DZ.step = 0; dzRender(); return; }
  if (what === "move") { DZ.moving = true; DZ.step = 4; DZ.chans = null; DZ.pick = DZ.st.channel ? DZ.st.channel.id : null; DZ.focus = true; dzRender(); return; }
  if (what === "advanced") { openDiscordAdvanced(); return; }
  if (what === "clearask" || what === "removeask") {
    DZ.ask = what === "clearask" ? "clear" : "remove"; dzRender();
    const b = document.querySelector("#discord-simple .ez-ask .ez-danger");
    if (b) { b.focus({ preventScroll: true }); b.scrollIntoView({ block: "nearest" }); }
    return;
  }
  if (what === "askcancel") { DZ.ask = null; dzRender(); return; }
  if (what === "clear") {
    const b = document.querySelector("#discord-simple .ez-ask .ez-danger"); if (b) b.disabled = true;
    let more = false;
    try {
      const r = await api("POST", "/discord/own/clear");
      if (r && "configured" in r) DZ.st = r; else if (r && r.items) DZ.st.items = r.items;
      more = !!(r && r.more);
      // Always the server's sentence: done, nothing was up, "a few may still be there", or "press Clear again".
      DZ.note = (r && r.result) || "Done. Your bot's messages are gone and it stopped posting. Turn something on to post fresh messages.";
    } catch (e) { DZ.note = e.message; }
    DZ.ask = more ? "clear" : null;   // more to take down: the Clear button stays right there
    dzRender(); return;
  }
  if (what === "remove") {
    const b = document.querySelector("#discord-simple .ez-ask .ez-danger"); if (b) b.disabled = true;
    const name = dzSvName(DZ.st) || "your Discord server";
    let st;
    try { st = await api("DELETE", "/discord/own"); } catch (e) { DZ.note = e.message; DZ.ask = null; dzRender(); return; }
    DZ.ask = null;
    dzShow(st);   // back to "Add your bot to your server"; the token stays saved
    if (document.getElementById("view-discord").classList.contains("active")) {
      DZ.note = (st && st.result) || `Your bot left ${name}, and its messages went with it.`;
      dzRender();
    }
    return;
  }
  if (what === "lookdone") {
    const L = DZ.look; if (!L) return;
    if (L.pick !== L.cur) {
      try {
        const d = await api("POST", "/discord/own/design", { key: L.key, template_id: L.pick });
        if (d && d.items) DZ.st.items = d.items;
      } catch (e) { DZ.note = e.message; dzRender(); return; }
      const t = L.pick == null ? null : (L.list || []).find((x) => x.id === L.pick);
      DZ.note = `${DZ_LOOK[L.key].title} now uses ${t ? `“${t.name || "Untitled"}”` : "Marquee's look"}.`;
    }
    DZ.look = null; DZ.focus = true;
    const content = document.querySelector(".content"); if (content) content.scrollTop = 0;
    dzRender(); return;
  }
  if (what === "looknew") {
    const type = DZ.look ? DZ_LOOK[DZ.look.key].type : "now_playing";
    DZ.look = null;
    await openDiscordAdvanced(type);   // the designer restores its last state first
    if (typeof newTemplate === "function") await newTemplate(type);
    mxTopbarState();
    return;
  }
}

/* ------------------------------------------------------- the top bar */
// Search, who is streaming and what needs you, on every page. On Home it floats
// over the banner and turns solid once the banner scrolls away.
function mxTopbarState() {
  const content = document.querySelector(".content"), bar = document.getElementById("topbar");
  if (!content || !bar) return;
  const home = !!document.querySelector("#view-dashboard.active");
  const art = home ? document.getElementById("mh-spot") : document.querySelector("#view-detail.active .it2");
  content.classList.toggle("is-over", !!art);
  bar.classList.toggle("solid", !(art && content.scrollTop < art.offsetHeight - 72));
  const back = document.getElementById("tb-back");
  if (back) back.classList.toggle("hidden", !document.querySelector("#view-detail.active"));
}
function mxTopStreams() {
  const btn = document.getElementById("tb-streams");
  if (!btn) return;
  const list = MX.sessions || [];
  const shape = list.map((n) => mxKey(n) + "~" + n.id).join("^");
  document.getElementById("tb-streams-text").textContent = list.length ? `${list.length} streaming` : "Nobody watching";
  document.getElementById("tb-live").className = "tb-live" + (list.length ? " on" : "");
  if (btn._shape !== shape) {
    btn._shape = shape;
    document.getElementById("tb-stack").innerHTML = list.slice(0, 3).map((n) => `<img src="${mxEsc(n.poster)}" alt="" onerror="this.remove()">`).join("");
  }
  btn.setAttribute("aria-label", list.length ? `${list.length} streaming. Show the streams` : "Nobody is watching. Show the last play");
  const issues = mxIssues();
  const badge = document.getElementById("tb-badge");
  if (badge) {
    const worst = issues.some((i) => i.sev === "crit") ? "crit" : issues.some((i) => i.sev === "warn") ? "warn" : "info";
    badge.className = "tb-badge tb-badge--" + worst + (issues.length ? "" : " hidden");
  }
  const bell = document.getElementById("tb-alerts");
  if (bell) bell.setAttribute("aria-label", issues.length ? `Alerts: ${issues.length === 1 ? "1 thing needs you" : issues.length + " things need you"}` : "Alerts: nothing needs you");
}

/* A small panel under a top-bar button. Click outside or press Esc to close. */
let _mxPop = null;
function mxPopClose() {
  if (!_mxPop) return;
  _mxPop.remove(); _mxPop = null;
  document.removeEventListener("mousedown", mxPopOutside, true);
  document.removeEventListener("keydown", mxPopKey, true);
}
function mxPopOutside(e) { if (_mxPop && !_mxPop.contains(e.target) && !(_mxPop._anchor && _mxPop._anchor.contains(e.target))) mxPopClose(); }
function mxPopKey(e) { if (e.key === "Escape") { const a = _mxPop && _mxPop._anchor; mxPopClose(); if (a) a.focus(); } }
function mxPop(anchor, kind, html) {
  const again = _mxPop && _mxPop.dataset.kind === kind;
  mxPopClose();
  if (again) return null;  // a second click on the same button closes it
  const el = document.createElement("div");
  el.className = "mx-pop";
  el.dataset.kind = kind;
  el.setAttribute("role", "dialog");
  el.innerHTML = html;
  document.body.appendChild(el);
  const r = anchor.getBoundingClientRect();
  el.style.top = Math.round(r.bottom + 8) + "px";
  el.style.right = Math.max(12, Math.round(window.innerWidth - r.right)) + "px";
  el._anchor = anchor;
  _mxPop = el;
  document.addEventListener("mousedown", mxPopOutside, true);
  document.addEventListener("keydown", mxPopKey, true);
  return el;
}
function mxStreamsPop(anchor) {
  const list = MX.sessions || [];
  const last = (MX.feed || []).find((x) => !x.active);
  const rows = list.map((n) => {
    const k = mxKey(n), how = n.is_paused ? "Paused" : n.is_transcode ? "Transcode" : "Direct play";
    return `<button class="mx-pop-row${n.is_transcode ? " tc" : ""}" data-pop-stream="${mxEsc(k)}"><img src="${mxEsc(n.poster)}" alt="" onerror="this.style.visibility='hidden'">
      <span><b>${mxEsc(mxTitle(n))}${n.se ? " · " + mxEsc(n.se) : ""}</b><small>${mxEsc([n.user, n.device || n.client].filter(Boolean).join(" · "))} · <span class="mx-how">${how}</span></small>
      <span class="spot-trk"><i style="--value:${Number(n.percent) || 0}%"></i></span></span><em>${mxEsc(n.remaining_h || "")}</em></button>`;
  }).join("");
  const empty = last ? `<p class="mx-pop-note"><b>${mxEsc(last.user_name || "Someone")}</b> watched ${mxEsc(last.display_title || "something")} · ${mxEsc(tsAgo(last.started_at))}</p>`
    : '<p class="mx-pop-note">Streams show here the moment someone presses play.</p>';
  const el = mxPop(anchor, "streams", `<div class="mx-pop-h"><b>${list.length ? `${list.length} streaming now` : "Nobody is watching"}</b><a href="#" data-pop-go="server">Live server</a></div>${rows || empty}`);
  if (!el) return;
  el.querySelectorAll("[data-pop-stream]").forEach((b) => (b.onclick = () => { mxPopClose(); mxStreamDetails(b.dataset.popStream); }));
  el.querySelectorAll("[data-pop-go]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); mxPopClose(); mxGo(a.dataset.popGo); }));
}
function mxAlertsPop(anchor) {
  const items = mxIssues();
  const head = items.length ? (items.length === 1 ? "1 thing needs you" : items.length + " things need you") : "All clear";
  const body = items.length ? items.map((i, k) => `<button class="mx-pop-row mx-pop-issue mx-pop-issue--${i.sev}" data-pop-issue="${k}">${icon(i.sev === "info" ? "info" : "alert")}<span><b>${mxEsc(i.title)}</b>${i.text ? `<small>${mxEsc(i.text)}</small>` : ""}</span></button>`).join("")
    : '<p class="mx-pop-note">Nothing needs your attention. You\'ll hear it here and in Discord the moment something does.</p>';
  const el = mxPop(anchor, "alerts", `<div class="mx-pop-h"><b>${head}</b><a href="#" data-pop-go="settings">Alert settings</a></div>${body}`);
  if (!el) return;
  el.querySelectorAll("[data-pop-issue]").forEach((b) => (b.onclick = () => {
    const i = items[Number(b.dataset.popIssue)]; mxPopClose();
    if (i && i.drives) openDrivesSettings(); else if (i && i.go) mxGo(i.go);
  }));
  el.querySelectorAll("[data-pop-go]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); mxPopClose(); mxGo(a.dataset.popGo); }));
}

/* Stream details: what the old Now Playing hero showed, for any stream, on any page. */
function mxStreamDetails(key) {
  const n = (MX.sessions || []).find((s) => mxKey(s) === key);
  if (!n) return;
  mxPopClose();
  const old = document.querySelector(".mx-dlg-wrap"); if (old) old.remove();
  const tc = !!n.is_transcode, rate = mxMbps(n);
  const links = [[n.jellyfin, MX.server || "Jellyfin"], [n.trailer, "Trailer"], [n.imdb, "IMDb"]].filter((l) => l[0])
    .map((l) => `<a href="${mxEsc(l[0])}" target="_blank" rel="noopener">${mxEsc(l[1])}</a>`).join('<span aria-hidden="true">·</span>');
  const wrap = document.createElement("div");
  wrap.className = "mx-dlg-wrap";
  wrap.innerHTML = `<div class="mx-dlg" role="dialog" aria-modal="true" aria-label="Stream details: ${mxEsc(mxTitle(n))}">
    <div class="mx-dlg-hero"><img class="mx-dlg-bd" src="${mxEsc(n.backdrop || n.poster)}" alt=""${mxImgFallback(n.poster)}>
      <img class="mx-dlg-poster" src="${mxEsc(n.poster)}" alt="" onerror="this.remove()">
      <div class="mx-dlg-t"><span class="spot-eyebrow"><i class="${n.is_paused ? "paused" : "live"}"></i>${n.is_paused ? "Paused" : "Now playing"}</span><h2>${mxEsc(mxTitle(n))}</h2><p>${mxEsc([n.type === "Episode" ? mxSub(n) : n.year].filter(Boolean).join(" · "))}</p></div>
      <button class="mx-dlg-x" type="button" aria-label="Close">${icon("close")}</button></div>
    <div class="mx-dlg-body">
      <dl class="mx-dl">
        <dt>Watching</dt><dd>${mxAvatar(n.user)}<b>${mxEsc(n.user)}</b><span>${mxEsc([n.client, n.device].filter(Boolean).join(" on "))}</span></dd>
        <dt>Playback</dt><dd><span class="mq-chip ${tc ? "mq-chip--warn" : "mq-chip--ok"}">${tc ? "Transcode" : n.play_method === "DirectStream" ? "Direct stream" : "Direct play"}</span><span>${mxEsc([n.video, n.audio, rate && !n.is_paused ? rate.toFixed(1) + " Mb/s" : ""].filter(Boolean).join(" · "))}</span></dd>
        <dt>Address</dt><dd>${n.device_ip ? `<a href="#" data-open-kind="ip" data-open-id="${mxEsc(n.device_ip)}">${mxEsc(n.device_ip)}</a>` : "<span>—</span>"}</dd>
      </dl>
      <div class="mq-progress"><div class="mq-progress-track"><div class="mq-progress-fill" style="--value:${Number(n.percent) || 0}%"></div></div><div class="mq-progress-meta"><span>${mxEsc(n.position_h || "")}${n.runtime_h ? " of " + mxEsc(n.runtime_h) : ""}</span><span>${n.ends_at ? "ends " + mxEsc(n.ends_at) : ""}</span></div></div>
      <div class="mx-dlg-foot"><span class="mx-dlg-links">${links}</span>${n.id ? `<button class="mq-btn mq-btn--sm" type="button" data-open-kind="item" data-open-id="${mxEsc(n.id)}" data-open-name="${mxEsc(n.display_title)}">Open item page</button>` : ""}</div>
    </div></div>`;
  const back = document.activeElement;
  const close = () => { wrap.remove(); document.removeEventListener("keydown", onKey, true); if (back && back.focus) back.focus(); };
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  wrap.addEventListener("click", (e) => {
    if (e.target === wrap || e.target.closest(".mx-dlg-x")) close();
    else if (e.target.closest("[data-open-kind]")) setTimeout(close, 0);  // the page opens; the panel goes
  });
  document.addEventListener("keydown", onKey, true);
  document.body.appendChild(wrap);
  wrap.querySelector(".mx-dlg-x").focus();
}

/* Search: pages, people and every title in the play history (Marquee's own records). */
const MX_PAGES = [["dashboard", "Home", "home"], ["activity", "Activity", "activity"], ["libraries", "Libraries", "film"], ["users", "Users", "users"],
  ["statistics", "Statistics", "chart"], ["seerr", "Seerr", "star"], ["server", "Live server", "server"], ["discord", "Discord", "message"],
  ["broadcast", "Broadcast", "megaphone"], ["settings", "Settings", "settings"], ["documentation", "Help", "help"], ["about", "About Marquee", "info"]];
let _mxSearchGen = 0, _mxPeople = null;
function mxSearchRender(q, pages, people, titles) {
  const box = document.getElementById("tb-results");
  const grp = (label, html) => html ? `<div class="tb-grp">${label}</div>${html}` : "";
  const p = pages.map(([v, label, ic]) => `<button class="tb-res" type="button" data-res-go="${v}"><span class="tb-res-ic">${icon(ic)}</span><b>${mxEsc(label)}</b><small>Page</small></button>`).join("");
  const u = (people || []).map((x) => `<button class="tb-res" type="button" data-open-kind="user" data-open-id="${mxEsc(x.user_id)}" data-open-name="${mxEsc(x.user_name)}">${mxAvatar(x.user_name, x.avatar)}<b>${mxEsc(x.user_name)}</b><small>${fmtNum(x.plays || 0)} plays</small></button>`).join("");
  const t = (titles || []).map((r) => `<button class="tb-res" type="button" data-open-kind="item" data-open-id="${mxEsc(r.item_id)}" data-open-name="${mxEsc(r.display_title)}"><img src="${mxEsc(r.poster || "")}" alt="" onerror="this.style.visibility='hidden'"><b>${mxEsc(r.display_title || "")}</b><small>${mxEsc(r.user_name || "")} · ${mxEsc(tsAgo(r.started_at))}</small></button>`).join("");
  const loading = people === null ? '<p class="tb-none">Searching…</p>' : "";
  const html = grp("Pages", p) + grp("People", u) + grp("Titles in your history", t);
  box.innerHTML = html + (loading || (html ? "" : `<p class="tb-none">Nothing matches "${mxEsc(q)}".</p>`));
  box.classList.remove("hidden");
  const first = box.querySelector(".tb-res"); if (first) first.classList.add("on");
}
async function mxSearch(q) {
  const box = document.getElementById("tb-results");
  q = (q || "").trim();
  if (!q) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  const gen = ++_mxSearchGen, ql = q.toLowerCase();
  const pages = MX_PAGES.filter((p) => p[1].toLowerCase().includes(ql)).slice(0, 4);
  mxSearchRender(q, pages, null, null);
  const [people, titles] = await Promise.all([
    (_mxPeople ? Promise.resolve(_mxPeople) : api("GET", "/users?days=3650").then((d) => (_mxPeople = (d && d.users) || [])).catch(() => []))
      .then((us) => us.filter((u) => String(u.user_name || "").toLowerCase().includes(ql)).slice(0, 4)),
    api("GET", `/activity?page=1&limit=40&q=${encodeURIComponent(q)}`).then((d) => {
      const seen = new Set();
      return ((d && d.rows) || []).filter((r) => r.item_id && !seen.has(r.item_id) && seen.add(r.item_id)).slice(0, 6);
    }).catch(() => []),
  ]);
  if (gen !== _mxSearchGen) return;
  mxSearchRender(q, pages, people, titles);
}
function mxSearchDone() {
  const q = document.getElementById("tb-q"), box = document.getElementById("tb-results");
  if (q) { q.value = ""; q.blur(); }
  if (box) { box.classList.add("hidden"); box.innerHTML = ""; }
}
function mxSetupTopbar() {
  const q = document.getElementById("tb-q"), box = document.getElementById("tb-results");
  if (!q || !box) return;
  let t = null;
  q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => mxSearch(q.value), 180); });
  q.addEventListener("focus", () => { if (q.value.trim()) mxSearch(q.value); });
  q.addEventListener("keydown", (e) => {
    const all = [...box.querySelectorAll(".tb-res")], cur = box.querySelector(".tb-res.on");
    let i = all.indexOf(cur);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!all.length) return;
      i = e.key === "ArrowDown" ? (i + 1) % all.length : (i - 1 + all.length) % all.length;
      all.forEach((x, k) => x.classList.toggle("on", k === i));
      all[i].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") { e.preventDefault(); if (cur) cur.click(); }
    else if (e.key === "Escape") { e.preventDefault(); mxSearchDone(); }
  });
  box.addEventListener("mousedown", (e) => e.preventDefault());  // keep focus in the field while choosing
  box.addEventListener("click", (e) => {
    const b = e.target.closest(".tb-res"); if (!b) return;
    if (b.dataset.resGo) mxGo(b.dataset.resGo);
    setTimeout(mxSearchDone, 0);  // [data-open-kind] results open through app.js's own handler
  });
  q.addEventListener("blur", () => setTimeout(() => box.classList.add("hidden"), 120));
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); q.focus(); q.select(); }
  });
  const streams = document.getElementById("tb-streams");
  if (streams) streams.onclick = () => mxStreamsPop(streams);
  const bell = document.getElementById("tb-alerts");
  if (bell) bell.onclick = () => mxAlertsPop(bell);
  const back = document.getElementById("tb-back");
  if (back) back.onclick = () => { const b = document.getElementById("dt-back"); if (b) b.click(); else history.back(); };
  const content = document.querySelector(".content");
  if (content) {
    content.addEventListener("scroll", mxTopbarState, { passive: true });
  }
  let resized = null;
  window.addEventListener("resize", () => {
    mxPopClose();
    clearTimeout(resized);
    resized = setTimeout(() => { mxTopbarState(); if (document.getElementById("mh-posters")) { mxPaintPosters(); mxPaintSpot(true); } }, 120);
  });
  document.addEventListener("click", (e) => {
    const g = e.target.closest("[data-mx-go]");
    if (g && !g.closest("#dash-content") && !g.closest("#mh-spot-host") && !g.closest(".mx-pop")) { e.preventDefault(); mxGo(g.dataset.mxGo); }
  });
}

/* The sidebar's server card: the server's name and health, and the bot. */
function mxRailCard() {
  const card = document.getElementById("rail-server");
  if (!card) return;
  const jfBad = !!(MX.diag && MX.diag.jellyfin_error);
  const pb = document.getElementById("pill-bot");
  const botOk = !!pb && /\bok\b/.test(pb.className), botBad = !!pb && /\bbad\b/.test(pb.className);
  const sev = MX.health && MX.health.severity;
  const state = jfBad || sev === "crit" ? "crit" : sev === "warn" ? "warn" : "";
  document.getElementById("rs-dot").className = "dot" + (state ? " dot--" + state : "");
  document.getElementById("rs-name").textContent = MX.server || "Marquee";
  document.getElementById("rs-jf").textContent = jfBad ? "Jellyfin isn't answering" : `Jellyfin${MX.version ? " " + MX.version : ""} · ${sev === "crit" ? "needs attention" : sev === "warn" ? "check the drives" : "healthy"}`;
  document.getElementById("rs-bot").textContent = botOk ? "Discord bot online" : botBad ? "Discord bot offline" : "Discord bot not set up";
}
async function mxShellData() {
  // The top bar and sidebar need the server's name and health on every page, not just Home.
  await Promise.all([
    MX.server ? null : api("GET", "/jellyfin/system").then((s) => { MX.server = (s && s.ServerName) || ""; MX.version = (s && s.Version) || ""; }).catch(() => {}),
    api("GET", "/storage/health").then((h) => { MX.health = h; }).catch(() => {}),
  ]);
  mxRailCard(); mxTopStreams();
}

/* ------------------------------------------------------------ the shell */
function mxSetupShell() {
  // Phone tab bar mirrors the rail; "More" opens the drawer with everything else.
  const bar = document.getElementById("tabbar");
  if (bar) {
    bar.querySelectorAll("[data-tab]").forEach((a) => (a.onclick = (e) => {
      e.preventDefault();
      if (a.dataset.tab === "more") { const t = document.getElementById("nav-toggle"); if (t) t.click(); return; }
      mxGo(a.dataset.tab);
    }));
  }
  const sync = () => {
    const cur = (document.querySelector(".side-item.active") || {}).dataset;
    const view = cur ? cur.view : "dashboard";
    if (bar) bar.querySelectorAll("[data-tab]").forEach((a) => {
      const on = a.dataset.tab === view || (a.dataset.tab === "more" && !["dashboard", "server", "activity", "libraries"].includes(view));
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    mxTick(view === "dashboard" || view === "server");
    // About lives under "Help and about" in the sidebar.
    const help = document.querySelector('.side-item[data-view="documentation"]');
    if (help) help.classList.toggle("active-alias", view === "about");
    mxPopClose();
    mxTopbarState();
  };
  $$(".side-item").forEach((b) => b.addEventListener("click", () => {
    mxPush(MX_PATHS[b.dataset.view] || "/");
    const s = mxScroller(); if (s) s.scrollTop = 0;  // each page opens at its top
    setTimeout(sync, 0);
  }));
  sync();
  mxSetupTopbar();
  const card = document.getElementById("rail-server");
  if (card) card.onclick = () => mxGo("server");
  const dzBack = document.getElementById("dz-back");
  if (dzBack) dzBack.onclick = () => mxDiscordOpen();
  // Activity's type chips drive the (hidden) type menu app.js already listens to.
  const chips = document.getElementById("act-chips"), type = document.getElementById("act-type");
  if (chips && type) chips.querySelectorAll(".fchip").forEach((b) => (b.onclick = () => {
    chips.querySelectorAll(".fchip").forEach((x) => x.classList.toggle("on", x === b));
    type.value = b.dataset.type;
    type.dispatchEvent(new Event("change"));
  }));
  mxShellData();
  setInterval(() => {
    if (document.visibilityState !== "visible") return;
    api("GET", "/storage/health").then((h) => { MX.health = h; mxRailCard(); mxTopStreams(); }).catch(() => {});
  }, 120000);
  // Opened on a page other than Home (a reload or a shared link): show it once app.js has started.
  if (location.pathname !== "/") setTimeout(() => mxRoute(location.pathname), 0);
}
document.addEventListener("DOMContentLoaded", mxSetupShell);
/* ================================================ SONARR & RADARR (1.0.2) */
/* New shows, seasons, episodes and movies, posted to Discord as they arrive. Connect each app, choose
   what posts, hold new shows until they're complete, and choose where they go: the channels Sonarr and
   Radarr post to now (one click, after a plain confirmation) or a channel added here.
   The contract is docs/setup-api.md#sonarr-and-radarr. Discord addresses never come back from the
   server: a saved one shows as its channel and server, and an edit that leaves it empty keeps it. */
const AR = { s: null, status: null, tags: null, hooks: null, info: {}, test: {}, over: null, ask: false, off: true,
  form: null, done: [], note: "", busy: false };
const AR_APPS = {
  sonarr: { name: "Sonarr", url: "http://sonarr:8989", things: "shows",
    ic: '<rect x="3" y="5" width="18" height="12" rx="2"></rect><path d="M8 21h8M12 17v4"></path>' },
  radarr: { name: "Radarr", url: "http://radarr:7878", things: "movies",
    ic: '<rect x="3" y="4" width="18" height="16" rx="2"></rect><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"></path>' },
};
const AR_KINDS = [
  { key: "arrivals_series", name: "New series", line: "Once, when every episode of a new show is in. Nothing while it fills." },
  { key: "arrivals_seasons", name: "New season", line: "When a whole season arrives for a show you already have." },
  { key: "arrivals_episodes", name: "New episodes", line: "Single episodes, or several from one download as one card." },
  { key: "arrivals_movies", name: "New movie", line: "When a movie is ready to watch." },
];
const AR_LEAD = "New shows, seasons, episodes and movies from Sonarr and Radarr, posted to Discord as they arrive: one clean card each, in the channels you already use.";
const AR_DISCORD = /^https:\/\/(?:ptb\.|canary\.)?discord(?:app)?\.com\/api\/webhooks\/\d+\/[\w-]+\/?$/i;

const arConfigured = (k) => !!(AR.s && AR.s[k + "_url"] && AR.s["has_" + k + "_api_key"]);
const arAny = () => arConfigured("sonarr") || arConfigured("radarr");
function arAgo(iso) {
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (!(s >= 90)) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 5400) return "an hour ago";
  if (s < 86400) return `${Math.round(s / 3600)} hours ago`;
  if (s < 172800) return "yesterday";
  return `${Math.round(s / 86400)} days ago`;
}
/* "Sonarr", "Radarr" or "Sonarr and Radarr", with the verb to match. */
function arWho(kinds) {
  const k = ["sonarr", "radarr"].filter((x) => kinds.includes(x));
  return { who: k.map((x) => AR_APPS[x].name).join(" and ") || "Sonarr and Radarr", one: k.length === 1 };
}

/* Notifications (Sonarr & Radarr) sits under the Discord page. It needs a 1.0.2 server (/api/identity "api" 2 or more);
   an older server gets one plain line there instead. */
const AR_NEEDS = "Your Marquee server needs 1.0.2 for notifications.";
let AR_API = null;
async function arCheckApi() {
  try { const d = await api("GET", "/identity"); AR_API = Number(d && d.api) || 1; } catch (e) { AR_API = null; }
  return AR_API;
}
/* An old /arrivals link: scroll to Notifications once it's drawn. */
async function arJump() {
  for (let i = 0; i < 60; i++) {
    const el = document.querySelector("#arr-content .ar-head"), dz = document.getElementById("discord-simple");
    const drawn = dz && dz.children.length && (document.querySelector("#arr-content .ar-sec") || (AR_API != null && AR_API < 2));
    if (el && el.offsetParent !== null && drawn) {
      await new Promise((r) => setTimeout(r, 150));
      document.getElementById("arr-content").scrollIntoView({ block: "start" });   // scroll-margin-top clears the top bar
      return;
    }
    await new Promise((r) => setTimeout(r, 100));
  }
}
async function mxArrOpen() {
  AR.ask = false; AR.form = null; AR.done = []; AR.note = ""; AR.test = {};
  if (AR_API == null) await arCheckApi();
  if (AR_API != null && AR_API < 2) {
    const box = document.getElementById("arr-content");
    if (box) box.innerHTML = `<div class="ar"><div class="ar-head"><h1>Notifications</h1><p>${AR_NEEDS}</p></div></div>`;
    return;
  }
  arRender();
  await arLoad();
}
async function arLoad() {
  const got = await Promise.all([
    api("GET", "/settings").catch((e) => { AR.note = e.message; return null; }),
    api("GET", "/arr/status").catch(() => null),
    api("GET", "/webhooks").catch(() => null),
  ]);
  AR.s = got[0] || AR.s || {}; AR.status = got[1];
  AR.hooks = ((got[2] && got[2].webhooks) || []).filter((w) => w.event_type === "arr_arrival");
  arRender();
  ["sonarr", "radarr"].forEach((k) => { if (arConfigured(k)) arTest(k, true); });
  arLoadMore();
}
/* What the Where they go section needs once an app is connected: tags, take-over preview, channel names. */
function arLoadMore() {
  if (!arAny()) return;
  api("GET", "/arr/tags").then((t) => { AR.tags = t; if (AR.form) arFormTags(); }).catch(() => {});
  api("GET", "/arr/takeover").then((o) => { AR.over = o; arPart("where"); }).catch(() => {});
  (AR.hooks || []).filter((w) => w.discord && !AR.info[w.id] && !(w.where && w.where.channel)).forEach((w) =>
    api("GET", `/webhooks/${w.id}/discord`).then((i) => { AR.info[w.id] = i; }).catch(() => {}));
}
async function arReloadHooks() {
  try { AR.hooks = ((await api("GET", "/webhooks")).webhooks || []).filter((w) => w.event_type === "arr_arrival"); } catch (e) {}
  try { AR.over = await api("GET", "/arr/takeover"); } catch (e) {}
  arPart("where"); arLoadMore();
}
/* Settings saved on their own: only the fields given change (a blank API key keeps the saved one). */
async function arSave(fields) {
  const s = await api("POST", "/settings/patch", fields);
  if (s && typeof s === "object") AR.s = s;
  return AR.s;
}

/* ---------------------------------------------------------------- page */
function arRender() {
  const box = document.getElementById("arr-content"); if (!box) return;
  arWire(box);
  const head = `<div class="ar-head"><h1>Notifications</h1><p>${AR_LEAD}</p></div>`;
  if (!AR.s) { box.innerHTML = `<div class="ar">${head}<p class="ar-hint" role="status">Loading…</p></div>`; return; }
  box.innerHTML = `<div class="ar">${head}
    ${AR.note ? `<p class="ar-ok bad" role="status"><i></i>${mxEsc(AR.note)}</p>` : ""}
    <section class="ar-sec" aria-labelledby="ar-h-conn"><h2 id="ar-h-conn">Connect</h2><div class="ar-conn">${arConnHTML("sonarr")}${arConnHTML("radarr")}</div></section>
    <section class="ar-sec" aria-labelledby="ar-h-kinds" data-ar-sec="kinds">${arKindsHTML()}</section>
    <section class="ar-sec" aria-labelledby="ar-h-hold" data-ar-sec="hold">${arHoldHTML()}</section>
    <section class="ar-sec" aria-labelledby="ar-h-where" data-ar-sec="where">${arWhereHTML()}</section>
  </div>`;
  arPreviews();
  if (AR.form) arFormTags();
}
function arPart(name) {
  const el = document.querySelector(`#arr-content [data-ar-sec="${name}"]`); if (!el) return;
  el.innerHTML = name === "kinds" ? arKindsHTML() : name === "hold" ? arHoldHTML() : arWhereHTML();
  if (name === "kinds") arPreviews();
  if (name === "where" && AR.form) arFormTags();
}

/* Connect: address, API key, Test. A test that works saves them. */
function arConnHTML(k) {
  const a = AR_APPS[k], has = AR.s && AR.s["has_" + k + "_api_key"];
  return `<div class="ar-box" data-ar-conn="${k}"><h3><span class="ar-ic"><svg viewBox="0 0 24 24" aria-hidden="true">${a.ic}</svg></span>${a.name}</h3>
    <div class="ar-fields">
      <label class="ar-f">Address<input class="ar-in" type="url" data-ar-url value="${mxEsc((AR.s && AR.s[k + "_url"]) || "")}" placeholder="${a.url}" autocomplete="off" spellcheck="false" /></label>
      <label class="ar-f">API key<input class="ar-in" type="password" data-ar-key placeholder="${has ? "Saved" : "Paste the API key"}" autocomplete="off" spellcheck="false" /></label>
      <button type="button" class="ar-btn" data-ar="test" data-k="${k}">Test</button>
    </div>
    <div data-ar-line="${k}">${arLineHTML(k)}</div></div>`;
}
function arLineHTML(k) {
  const t = AR.test[k], st = AR.status && AR.status[k], name = AR_APPS[k].name;
  if (t && t.busy) return `<p class="ar-ok" role="status"><i></i>Checking ${name}…</p>`;
  if (t && !t.ok) return `<p class="ar-ok bad" role="status"><i></i>${mxEsc(t.error || `Marquee couldn't reach ${name}.`)}</p>`;
  if (!t && !arConfigured(k)) return `<p class="ar-ok"><i></i>Not connected yet.</p><p class="ar-hint">Find the API key in ${name} → Settings → General.</p>`;
  if (!t) return `<p class="ar-ok" role="status"><i></i>Checking ${name}…</p>`;
  const v = String(t.version || (st && st.version) || "").split(".").slice(0, 2).join(".");
  const last = st && st.last_post ? `last post ${arAgo(st.last_post)}` : st && st.primed_at ? "nothing new yet" : "starting";
  const err = st && st.error ? `<p class="ar-ok warn" role="status"><i></i>${mxEsc(st.error)}</p>` : "";
  return `<p class="ar-ok ok" role="status"><i></i>Connected · ${mxEsc(t.app || name)}${v ? " " + mxEsc(v) : ""} · ${last}</p>${err}`;
}
function arLine(k) { const el = document.querySelector(`#arr-content [data-ar-line="${k}"]`); if (el) el.innerHTML = arLineHTML(k); }
async function arTest(k, saved) {
  const box = document.querySelector(`#arr-content [data-ar-conn="${k}"]`); if (!box) return;
  const urlIn = box.querySelector("[data-ar-url]"), keyIn = box.querySelector("[data-ar-key]"), btn = box.querySelector('[data-ar="test"]');
  const url = urlIn.value.trim(), key = keyIn.value.trim();
  if (!saved && !url) { AR.test[k] = { ok: false, error: `Enter ${AR_APPS[k].name}'s address.` }; arLine(k); urlIn.focus(); return; }
  AR.test[k] = { busy: true }; arLine(k); btn.disabled = true;
  let r;
  try { r = await api("POST", `/arr/${k}/test`, saved ? {} : { url, api_key: key }); }
  catch (e) { r = { ok: false, error: e.message }; }
  if (r && r.ok && !saved) {
    try {
      await arSave({ [k + "_url"]: url, [k + "_api_key"]: key });
      keyIn.value = ""; keyIn.placeholder = "Saved";
      try { AR.status = await api("GET", "/arr/status"); } catch (e) {}
    } catch (e) { r = { ok: false, error: e.message }; }
  }
  AR.test[k] = r || { ok: false }; btn.disabled = false; arLine(k);
  if (r && r.ok && !saved) { toast(`${AR_APPS[k].name} connected`); arPart("hold"); arPart("where"); arLoadMore(); }
}

/* What gets posted: a switch per kind and the card it posts. */
function arKindsHTML() {
  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `<h2 id="ar-h-kinds">What gets posted</h2>` + AR_KINDS.map((k) => {
    const has = AR.s && typeof AR.s[k.key] === "boolean", on = has ? AR.s[k.key] : true;
    const sw = has ? `<button type="button" class="ez-sw${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="${k.name}" data-ar-kind="${k.key}"></button>` : "";
    return `<div class="ar-kind${on ? "" : " off"}"><div><h3>${sw}${k.name}</h3><p>${k.line}</p></div>
      <div class="discord-stage ar-prev" aria-label="What a ${k.name} post looks like"><div class="dc-msg"><img class="dc-avatar" src="/static/img/marquee-icon-compact.svg" alt="" />
      <div class="dc-content"><div class="dc-head"><span class="dc-name">Marquee</span><span class="dc-bot">APP</span><span class="dc-time">today at ${now}</span></div><div data-ar-prev="${k.key}"></div></div></div></div></div>`;
  }).join("");
}
/* Demo art: soft gradients, never a real poster. */
function arArt(w, h, a, b, glow) {
  const g = glow ? `<radialGradient id="g" cx=".72" cy=".42" r=".3"><stop offset="0" stop-color="${glow}"/><stop offset="1" stop-color="${glow}" stop-opacity="0"/></radialGradient>` : "";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><defs><linearGradient id="l" x1="0" y1="0" x2=".4" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient>${g}</defs><rect width="${w}" height="${h}" fill="url(#l)"/>${glow ? `<rect width="${w}" height="${h}" fill="url(#g)"/>` : ""}</svg>`;
  return "data:image/svg+xml," + encodeURIComponent(svg);
}
function arDemo(key) {
  const e = { color: 0x3FD0FF, footer: { text: "Marquee" }, timestamp: new Date().toISOString() };
  if (key === "arrivals_series") Object.assign(e, { author: { name: "New series" }, title: "Harbor Lights (2024)",
    description: "3 seasons · 30 episodes\n\nA harbour town's night shift keeps the lights on through one long winter.",
    thumbnail: { url: arArt(104, 152, "#2F7FB0", "#13324A") }, image: { url: arArt(800, 300, "#1F4E72", "#0E2233", "#F2C27A") } });
  else if (key === "arrivals_seasons") Object.assign(e, { author: { name: "New season" }, title: "Glasshouse",
    description: "Season 2 · 10 episodes", thumbnail: { url: arArt(104, 152, "#5AA683", "#1B3A2E") } });
  else if (key === "arrivals_episodes") Object.assign(e, { author: { name: "New episodes" }, title: "Low Tide",
    description: "S02E06–E08\nE06 · The Breakwater\nE07 · Slack Water\nE08 · Spring Tide" });
  else Object.assign(e, { author: { name: "New movie" }, title: "Sintel (2010)",
    description: "A lonely young woman searches for the baby dragon she raised.",
    thumbnail: { url: arArt(104, 152, "#A0455A", "#2A1018") }, image: { url: arArt(800, 300, "#6B2638", "#1A1016", "#F0A060") } });
  // With a public Jellyfin address (or a link template), a post links to the title there: the title
  // and a last line, labelled like Settings' link label.
  const s = AR.s || {}, pub = String(s.jellyfin_public_url || "").replace(/\/+$/, "");
  const link = /^https?:\/\//i.test(pub) ? pub + "/web/" : /^https?:\/\//i.test(s.deep_link_template || "") ? String(s.deep_link_template).replace(/\{[^}]*\}/g, "demo") : "";
  if (link) { e.url = link; e.description += `\n\n[${String(s.link_label || "").trim() || "Open in Jellyfin"}](${link})`; }
  return e;
}
function arPreviews() {
  document.querySelectorAll("#arr-content [data-ar-prev]").forEach((el) => renderDiscord(el, arDemo(el.dataset.arPrev)));
}
async function arKind(key, btn) {
  const on = !(AR.s && AR.s[key]);
  btn.disabled = true;
  try { await arSave({ [key]: on }); }
  catch (e) { toast(e.message); }
  btn.disabled = false;
  arPart("kinds");
}

/* New shows: hold them until they're complete, or until N quiet days. */
function arHoldHTML() {
  const on = !AR.s || AR.s.arrivals_hold_new !== false, days = (AR.s && AR.s.arrivals_quiet_days) || 3;
  const held = (AR.status && AR.status.sonarr && AR.status.sonarr.held) || [];
  const rows = on ? held.map((h) => {
    const have = Number(h.have) || 0, total = Number(h.total) || 0, pct = total ? Math.min(100, Math.round((100 * have) / total)) : 0;
    return `<div class="ar-wait"><span><b>${mxEsc(h.title)}</b> · waiting, ${have} of ${total || "?"} episodes</span><span class="bar" aria-hidden="true"><i style="width:${pct}%"></i></span></div>`;
  }).join("") : "";
  return `<h2 id="ar-h-hold">New shows</h2><div class="ar-box"><div class="ar-row"><div><b id="ar-hold-t">Wait until a show is complete</b>
    <p>Marquee posts New series once every episode is in. If some never arrive, it posts anyway after <input class="ar-num" type="number" min="1" max="30" value="${Number(days)}" aria-label="Quiet days" data-ar-days /> quiet days.</p></div>
    <button type="button" class="ez-sw${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-labelledby="ar-hold-t" data-ar="hold"></button></div>${rows}</div>`;
}
async function arHold(btn) {
  btn.disabled = true;
  try { await arSave({ arrivals_hold_new: !(AR.s && AR.s.arrivals_hold_new !== false) }); } catch (e) { toast(e.message); }
  btn.disabled = false; arPart("hold");
}
async function arDays(input) {
  const n = Math.max(1, Math.min(30, Math.round(Number(input.value) || 3)));
  input.value = n;
  if (AR.s && AR.s.arrivals_quiet_days === n) return;
  try { await arSave({ arrivals_quiet_days: n }); } catch (e) { toast(e.message); }
}

/* Where they go: Marquee's Discord channels for arrivals, the take-over, and Add a channel. */
function arTagWords(f) {
  f = f || {};
  const tags = f.tags || [], thing = f.source === "radarr" ? "movies" : f.source === "sonarr" ? "shows" : "";
  return tags.length ? `tagged <em>${tags.map(mxEsc).join(", ")}</em>` : thing ? `all ${thing}` : "everything";
}
function arAdds() {
  const out = { adds: [], skipped: [], apps: [] };
  ["sonarr", "radarr"].forEach((k) => {
    const o = AR.over && AR.over[k];
    ((o && o.ok && o.connections) || []).forEach((c) => {
      if (c.webhook === "add") { out.adds.push({ k, name: c.name, tags: c.tags || [] }); if (!out.apps.includes(k)) out.apps.push(k); }
      else if (c.webhook === "no_address") out.skipped.push(`${AR_APPS[k].name} · ${c.name}`);
    });
  });
  return out;
}
function arWhereHTML() {
  const h = `<h2 id="ar-h-where">Where they go</h2>`;
  if (!arAny()) return h + `<p class="ar-hint">Connect Sonarr or Radarr first.</p>`;
  const A = arAdds(), w = arWho(A.apps);
  if (AR.ask && A.adds.length) {
    const n = A.adds.length;
    const list = A.adds.map((a) => `<span><b>${AR_APPS[a.k].name} · ${mxEsc(a.name)}</b><em>${a.tags.length ? "tagged " + a.tags.map(mxEsc).join(", ") : "everything"}</em></span>`).join("");
    const off = AR.off
      ? `${w.who} ${w.one ? "stops its" : "stop their"} own Discord posts there, so nothing posts twice. <span>${w.one ? "Its" : "Their"} settings stay, so you can turn them back on in ${w.who}.</span>`
      : `${w.who} ${w.one ? "keeps" : "keep"} posting there too, <span>so each arrival posts twice.</span>`;
    return h + `<div class="ar-ask" role="group" aria-labelledby="ar-ask-t">
      <h3 id="ar-ask-t" tabindex="-1">Use the channels ${w.who} ${w.one ? "posts" : "post"} to now?</h3>
      <p>Marquee will post to ${n === 1 ? "this Discord channel" : `these ${n} Discord channels`}, with the same tags, so shows and movies land where they do today:</p>
      <div class="ar-list">${list}</div>
      ${A.skipped.length ? `<p><span>Left out, with no Discord address: ${A.skipped.map(mxEsc).join(", ")}.</span></p>` : ""}
      <p data-ar-offline>${off}</p>
      ${AR.off ? A.apps.map((k) => AR.over[k] && AR.over[k].turn_off_note ? `<p class="ar-hint">${mxEsc(AR.over[k].turn_off_note)}</p>` : "").join("") : ""}
      <label class="ar-check"><input type="checkbox" data-ar-off${AR.off ? " checked" : ""} /> Turn off their own Discord posts</label>
      <div class="ar-acts"><button type="button" class="ar-go" data-ar="take"${AR.busy ? " disabled" : ""}>${AR.busy ? "Setting it up…" : "Use their channels"}</button><button type="button" class="ar-quiet" data-ar="nottake">Cancel</button></div>
    </div>`;
  }
  const hooks = AR.hooks || [];
  const rows = hooks.length ? `<div class="ar-chan">${hooks.map((x) => `<div class="ar-ch"><span><b>${mxEsc(x.name)}</b> · ${arTagWords(x.filters)}${x.enabled ? "" : " · off"}</span><button type="button" class="ar-quiet sm" data-ar-edit="${x.id}" aria-label="Edit ${mxEsc(x.name)}">Edit</button></div>`).join("")}</div>` : "";
  const done = AR.done.map((d) => `<p class="ar-ok ${d.ok ? "ok" : "warn"}" role="status"><i></i>${mxEsc(d.text)}</p>`).join("");
  const take = A.adds.length ? `<div class="ar-box ar-take"><p>Marquee can post to the Discord channels ${w.who} already ${w.one ? "uses" : "use"}, and turn ${w.one ? "its" : "their"} own posts off, so you get one clean card instead of theirs.</p><button type="button" class="ar-go" data-ar="ask">Use their channels</button></div>` : "";
  const empty = !hooks.length && !A.adds.length && !AR.form ? `<p class="ar-hint">No channels yet. Add one, and Marquee posts arrivals there.</p>` : "";
  const add = AR.form ? arFormHTML() : `<button type="button" class="ar-btn" data-ar="add" style="justify-self:start"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"></path></svg>Add a channel</button>`;
  return h + rows + done + take + empty + add;
}
async function arTake(btn) {
  AR.busy = true; arPart("where");
  let r = null;
  try { r = await api("POST", "/arr/takeover", { turn_off: !!AR.off }); }
  catch (e) { AR.done = [{ ok: false, text: e.message }]; }
  AR.busy = false; AR.ask = false;
  if (r) {
    const added = [], off = [], failed = [], errs = [];
    ["sonarr", "radarr"].forEach((k) => {
      const x = r[k]; if (!x) return;
      if (x.added) added.push(k);
      if (x.turned_off) off.push(k);
      (x.failed || []).forEach((n) => failed.push(`${AR_APPS[k].name} · ${n}`));
      if (x.error) errs.push(x.error);
    });
    AR.done = [];
    if (off.length) { const w = arWho(off); AR.done.push({ ok: true, text: `${w.who} no longer ${w.one ? "posts" : "post"} to Discord. Turn ${w.one ? "it" : "them"} back on there if you change your mind.` }); }
    else if (added.length) AR.done.push({ ok: true, text: "Marquee now posts to their channels too." });
    if (failed.length) AR.done.push({ ok: false, text: `Couldn't set up ${failed.join(", ")}. Their own posts stay on there.` });
    errs.forEach((t) => AR.done.push({ ok: false, text: t }));
  }
  await arReloadHooks();
  const first = document.querySelector('#arr-content [data-ar-sec="where"] .ar-ok, #arr-content [data-ar-sec="where"] h2');
  if (first) first.scrollIntoView({ block: "nearest" });
}

/* Add a channel, or edit one: a Discord address, From, and Only these tags. */
function arFormHTML() {
  const F = AR.form, w = F.id != null ? (AR.hooks || []).find((x) => x.id === F.id) : null, info = w && (AR.info[w.id] || w.where);
  const where = !w ? "In Discord: Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL."
    : !w.discord ? "Leave the address as it is to keep it."
    : info && info.channel ? `Posts to ${mxEsc(info.channel)}${info.server ? " in " + mxEsc(info.server) : ""}. Leave the address empty to keep it.`
    : info && info.name ? `Posts through Discord's ${mxEsc(info.name)} webhook. Leave the address empty to keep it.`
    : "Leave the address empty to keep the one saved.";
  const seg = ["", "sonarr", "radarr"].map((v) => `<button type="button" role="radio" aria-checked="${F.source === v}" class="${F.source === v ? "on" : ""}" data-ar-src="${v}">${v ? AR_APPS[v].name : "Both"}</button>`).join("");
  return `<div class="ar-box ar-add" data-ar-form><h3 id="ar-form-t" tabindex="-1">${w ? "Edit channel" : "Add a channel"}</h3>
    <label class="ar-f">Discord channel address<input class="ar-in" type="url" data-ar-furl value="${mxEsc(F.url)}" placeholder="${w && w.discord ? "Saved. Paste a new one to change it" : "https://discord.com/api/webhooks/…"}" autocomplete="off" spellcheck="false" /></label>
    <p class="ar-hint">${where}</p>
    <div class="ar-add-row"><div class="ar-f">From<span class="ar-seg" role="radiogroup" aria-label="From">${seg}</span></div>
      <div class="ar-f">Only these tags<span class="ar-tags" data-ar-ftags></span></div></div>
    <p class="ar-hint" data-ar-thint></p>
    ${F.err ? `<p class="ar-ok bad" role="status"><i></i>${mxEsc(F.err)}</p>` : ""}
    <div class="ar-acts"><button type="button" class="ar-go" data-ar="fsave"${F.busy ? " disabled" : ""}>${w ? "Save" : "Add channel"}</button><button type="button" class="ar-quiet" data-ar="fcancel">Cancel</button>${w ? `<button type="button" class="ar-quiet danger" data-ar="fdel">${F.sure ? "Press again to remove it" : "Remove this channel"}</button>` : ""}</div></div>`;
}
function arFormTags() {
  const F = AR.form, box = document.querySelector("#arr-content [data-ar-ftags]"), hint = document.querySelector("#arr-content [data-ar-thint]");
  if (!F || !box) return;
  const t = AR.tags || {}, have = F.source ? (t[F.source] || []) : [...new Set([...(t.sonarr || []), ...(t.radarr || [])])].sort();
  const all = [...new Set([...have, ...F.tags])];
  box.innerHTML = all.length
    ? all.map((x) => `<button type="button" aria-pressed="${F.tags.includes(x)}" class="${F.tags.includes(x) ? "on" : ""}" data-ar-tag="${mxEsc(x)}">${mxEsc(x)}</button>`).join("")
    : `<span class="ar-hint">${AR.tags ? "No tags there yet." : "Finding tags…"}</span>`;
  const from = F.source ? AR_APPS[F.source].name : "Sonarr and Radarr";
  const things = F.source ? AR_APPS[F.source].things : "shows and movies";
  if (hint) hint.textContent = F.tags.length
    ? `Only ${things} tagged ${F.tags.join(" or ")} go here. Pick no tags to send everything from ${from}.`
    : `Everything from ${from} goes here.`;
}
function arOpenForm(id) {
  const w = id != null ? (AR.hooks || []).find((x) => x.id === id) : null, f = (w && w.filters) || {};
  AR.form = { id: w ? w.id : null, url: w && !w.discord ? (w.url || "") : "", source: f.source || (w ? "" : (arConfigured("sonarr") ? "sonarr" : "radarr")), tags: [...(f.tags || [])], err: "" };
  if (w && w.discord && !AR.info[w.id]) api("GET", `/webhooks/${w.id}/discord`).then((i) => { AR.info[w.id] = i; if (AR.form && AR.form.id === w.id) arPart("where"); }).catch(() => {});
  arPart("where");
  const t = document.getElementById("ar-form-t"); if (t) { t.scrollIntoView({ block: "nearest" }); t.focus({ preventScroll: true }); }
}
async function arFormSave() {
  const F = AR.form; if (!F) return;
  const w = F.id != null ? (AR.hooks || []).find((x) => x.id === F.id) : null, url = F.url.trim();
  const fail = (m) => { F.err = m; arPart("where"); };
  if (!w && !url) return fail("Paste the channel's webhook address from Discord.");
  if (url && (!w || w.discord) && !AR_DISCORD.test(url)) return fail("That isn't a Discord channel address. In Discord: Edit Channel → Integrations → Webhooks → Copy Webhook URL.");
  const label = F.source ? AR_APPS[F.source].name : "Sonarr & Radarr";
  const body = {
    name: w ? w.name : (F.tags.length ? `${label} · ${F.tags.join(", ")}` : label), url,
    method: (w && w.method) || "POST", enabled: w ? !!w.enabled : true, trigger_type: "event", event_type: "arr_arrival",
    schedule: null, headers: (w && w.headers) || null, payload: (w && w.payload) || null,
    retry_on_failure: w ? !!w.retry_on_failure : true, max_retries: (w && w.max_retries) || 3,
    filters: { source: F.source, tags: F.tags },
  };
  F.busy = true; F.err = ""; arPart("where");
  try {
    if (w) await api("PUT", `/webhooks/${w.id}`, body); else await api("POST", "/webhooks", body);
    toast(w ? "Channel saved" : "Channel added");
    AR.form = null; AR.done = [];
    await arReloadHooks();
  } catch (e) { F.busy = false; fail(e.message); }
}
async function arFormDelete() {
  const F = AR.form; if (!F || F.id == null) return;
  if (!F.sure) { F.sure = true; arPart("where"); setTimeout(() => { if (AR.form === F && F.sure) { F.sure = false; arPart("where"); } }, 5000); return; }
  try { await api("DELETE", `/webhooks/${F.id}`); toast("Channel removed"); AR.form = null; await arReloadHooks(); }
  catch (e) { F.sure = false; fail(e.message); }
  function fail(m) { if (AR.form) { AR.form.err = m; arPart("where"); } }
}

/* One set of listeners for the whole page. */
function arWire(box) {
  if (box.dataset.wired) return;
  box.dataset.wired = "1";
  box.addEventListener("click", (ev) => {
    const b = ev.target.closest("button"); if (!b || !box.contains(b)) return;
    const a = b.dataset.ar;
    if (a === "test") return arTest(b.dataset.k, false);
    if (b.dataset.arKind) return arKind(b.dataset.arKind, b);
    if (a === "hold") return arHold(b);
    if (a === "ask") { AR.ask = true; AR.off = true; AR.form = null; arPart("where"); const t = document.getElementById("ar-ask-t"); if (t) { t.scrollIntoView({ block: "nearest" }); t.focus({ preventScroll: true }); } return; }
    if (a === "nottake") { AR.ask = false; arPart("where"); return; }
    if (a === "take") return arTake(b);
    if (a === "add") return arOpenForm(null);
    if (b.dataset.arEdit) return arOpenForm(Number(b.dataset.arEdit));
    if (a === "fcancel") { AR.form = null; arPart("where"); return; }
    if (a === "fsave") return arFormSave();
    if (a === "fdel") return arFormDelete();
    if (b.dataset.arSrc != null && AR.form) {
      AR.form.source = b.dataset.arSrc;
      b.parentElement.querySelectorAll("button").forEach((x) => { const on = x === b; x.classList.toggle("on", on); x.setAttribute("aria-checked", String(on)); });
      return arFormTags();
    }
    if (b.dataset.arTag != null && AR.form) {
      const t = b.dataset.arTag, F = AR.form;
      F.tags = F.tags.includes(t) ? F.tags.filter((x) => x !== t) : [...F.tags, t];
      return arFormTags();
    }
  });
  box.addEventListener("input", (ev) => { if (ev.target.matches("[data-ar-furl]") && AR.form) AR.form.url = ev.target.value; });
  box.addEventListener("change", (ev) => {
    if (ev.target.matches("[data-ar-days]")) arDays(ev.target);
    if (ev.target.matches("[data-ar-off]")) { AR.off = ev.target.checked; arPart("where"); const c = document.querySelector("#arr-content [data-ar-off]"); if (c) c.focus(); }
  });
  box.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && ev.target.matches("[data-ar-url], [data-ar-key]")) { const c = ev.target.closest("[data-ar-conn]"); if (c) arTest(c.dataset.arConn, false); }
    if (ev.key === "Enter" && ev.target.matches("[data-ar-furl]")) arFormSave();
  });
}

/* ============================================================ UPDATE NOTICES (1.0.2)
   GET /api/updates (docs/setup-api.md#update-notices): a quiet note above the server card and a
   dot on Settings (More on a phone) when a newer Marquee is out, and Settings, Updates with the
   versions, the notes, and the steps to copy. A server without /api/updates shows none of it. */
const UP = { d: null, at: 0, busy: false };
const UP_EVERY = 3 * 3600 * 1000;
const UP_COPY = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h10"/></svg>';
const UP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/></svg>';
const upApp = () => !!(window.pywebview && window.pywebview.api && window.pywebview.api.show_setup);

async function upLoad(check) {
  try { UP.d = await api(check ? "POST" : "GET", check ? "/updates/check" : "/updates", check ? {} : undefined); }
  catch (e) { if (check) throw e; UP.d = null; }
  UP.at = Date.now();
  upPaint();
}
/* The note, the dots and the tab follow the last answer. */
function upPaint() {
  const d = UP.d, newer = !!(d && d.newer && d.latest && d.managed_by !== "app");
  const note = document.getElementById("upd-note");
  if (note) {
    note.hidden = !newer;
    const t = document.getElementById("upd-note-t");
    if (t && newer) t.textContent = `Marquee ${d.latest} is available`;
  }
  const side = document.querySelector(".sidebar");
  if (side) side.classList.toggle("upd-on", newer);
  ["nav-upd-dot", "more-upd-dot", "set-upd-dot"].forEach((id) => { const e = document.getElementById(id); if (e) e.hidden = !newer; });
  const tab = document.getElementById("set-tab-upd");
  if (tab) {
    tab.hidden = !d;
    if (!d && tab.classList.contains("on") && typeof setSettingsTab === "function") setSettingsTab("connection");
  }
  const card = document.getElementById("upd-card");
  if (d && card && !card.classList.contains("hidden")) upRender();
}
function upOpen() {
  upRender();
  if (Date.now() - UP.at > 60000) upLoad();
}
function upShow() {
  mxGo("settings");
  if (typeof setSettingsTab === "function") setSettingsTab("updates");
  const c = document.querySelector(".content"); if (c) c.scrollTop = 0;
}

/* Release notes are markdown: headings, bullets, bold, code and links (opened outside the app). */
function upInline(t) {
  return mxEsc(t)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}
function upMd(src) {
  const lines = String(src || "").replace(/\r/g, "").split("\n");
  while (lines.length && !lines[0].trim()) lines.shift();
  if (lines.length && /^#{1,6}\s/.test(lines[0])) lines.shift();   // the page has its own heading
  const out = []; let list = null, para = [];
  const flush = () => {
    if (para.length) { out.push(`<p>${upInline(para.join(" "))}</p>`); para = []; }
    if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; }
  };
  lines.forEach((raw) => {
    const l = raw.trim();
    let m;
    if (!l) { flush(); return; }
    if ((m = /^#{1,6}\s+(.*)$/.exec(l))) { flush(); out.push(`<h5>${upInline(m[1])}</h5>`); return; }
    if ((m = /^[-*+]\s+(.*)$/.exec(l))) { if (para.length) { out.push(`<p>${upInline(para.join(" "))}</p>`); para = []; } (list = list || []).push(`<li>${upInline(m[1])}</li>`); return; }
    if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; }
    para.push(l);
  });
  flush();
  return out.join("");
}

function upRender() {
  const box = document.getElementById("upd-view"), d = UP.d;
  if (!box) return;
  if (!d) { box.innerHTML = '<div class="spinner"></div>'; return; }
  const app = d.managed_by === "app", newer = !!(d.newer && d.latest) && !app, on = d.enabled !== false;
  const chip = app ? "" : newer ? '<span class="up-chip">Update available</span>'
    : d.latest && on ? '<span class="up-chip ok">Up to date</span>' : "";
  const vers = [`<div><small>This server</small><b>Marquee ${mxEsc(d.current || "")}</b><em>${app ? "Windows app" : "Docker"}</em></div>`];
  if (!app) {
    const latest = !on ? ["Not checked", "Checking is off"]
      : d.latest ? [`Marquee ${d.latest}`, d.published_at ? `Out ${arAgo(d.published_at)}` : ""]
      : ["Not known yet", d.error ? "" : "Marquee checks once a day"];
    vers.push(`<div><small>Latest</small><b>${mxEsc(latest[0])}</b><em>${mxEsc(latest[1])}</em></div>`);
    if (on) vers.push(`<div class="up-now"><span>${d.checked_at ? "Checked " + arAgo(d.checked_at) : "Not checked yet"}</span><button type="button" class="up-btn" data-up="check"${UP.busy ? " disabled" : ""}>${UP.busy ? "Checking…" : "Check now"}</button></div>`);
  }
  const parts = [`<h3 class="up-h">${UP_ICON}Updates${chip}</h3>`, `<div class="up-vers${app ? " one" : ""}">${vers.join("")}</div>`];
  if (!app && on && d.error) parts.push(`<p class="up-err"><i aria-hidden="true"></i>${mxEsc(d.error)}</p>`);
  if (newer) {
    const notes = upMd(d.notes);
    parts.push(`<div class="up-notes"><h4>What's new in ${mxEsc(d.latest)}</h4>${notes || '<p>See the release page for what changed.</p>'}`
      + (d.release_url ? `<a class="up-more" href="${mxEsc(d.release_url)}" target="_blank" rel="noopener noreferrer">Full release notes on GitHub</a>` : "") + "</div>");
    const steps = d.steps || [], copy = steps.filter((s) => s.copy), also = steps.filter((s) => !s.copy);
    parts.push(`<div class="up-how"><p>${mxEsc(d.how || "Marquee can't update its own server, so here are the ways to do it.")} <span>Use the one you set it up with, then reload this page.</span></p>`
      + `<div class="up-steps">${copy.map((s) => `<div class="up-step"><b>${mxEsc(s.title)}</b><p>${mxEsc(s.text)}</p><div class="up-code"><code>${mxEsc(s.copy)}</code><button type="button" class="up-btn" data-up-copy="${mxEsc(s.id)}">${UP_COPY}<span>Copy</span></button></div></div>`).join("")}</div>`
      + also.map((s) => `<p class="up-also"><b>${mxEsc(s.title)}${/[?!:.]$/.test(s.title || "") ? "" : ":"}</b> ${mxEsc(s.text)}</p>`).join("") + "</div>");
  }
  if (app) {
    parts.push(`<div class="up-app"><p><b>The Windows app keeps this up to date.</b> It downloads new versions and restarts Marquee for you, so there's nothing to copy here.${upApp() ? "" : " Open Settings, Updates in the app."}</p>`
      + (upApp() ? `<button type="button" class="up-go" data-up="app">${UP_ICON}Open the app's Updates</button>` : "") + "</div>");
  } else {
    parts.push(`<div class="up-row"><div><b>Check for updates every day</b><p>Marquee looks once a day for a newer version. Off: nothing is checked, and no note shows.</p></div>`
      + `<button type="button" class="ez-sw${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="Check for updates every day" data-up="sw"></button></div>`);
  }
  box.innerHTML = `<div class="up">${parts.join("")}</div>`;
}

/* Copy works on a plain http:// address too, where the clipboard API isn't offered. */
async function upCopy(text) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch (e) {}
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0"; ta.style.top = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) {}
  ta.remove();
  return ok;
}

function upWire() {
  const note = document.getElementById("upd-note");
  if (note) note.addEventListener("click", upShow);
  const box = document.getElementById("upd-view");
  if (!box) return;
  box.addEventListener("click", async (ev) => {
    const cp = ev.target.closest("[data-up-copy]");
    if (cp) {
      const s = ((UP.d && UP.d.steps) || []).find((x) => x.id === cp.dataset.upCopy);
      if (!s) return;
      const ok = await upCopy(s.copy), lab = cp.querySelector("span");
      if (!ok) { toast("Couldn't copy. Select the text and copy it instead.", "bad"); return; }
      if (lab) { lab.textContent = "Copied"; setTimeout(() => { lab.textContent = "Copy"; }, 1600); }
      return;
    }
    const b = ev.target.closest("[data-up]");
    if (!b) return;
    if (b.dataset.up === "check") {
      UP.busy = true; upRender();
      try { await upLoad(true); } catch (e) { toast(e.message || "Couldn't check for updates.", "bad"); }
      UP.busy = false; upRender();
    } else if (b.dataset.up === "app") {
      if (upApp()) window.pywebview.api.show_setup("updates");
    } else if (b.dataset.up === "sw") {
      const want = !b.classList.contains("on");
      b.disabled = true;
      try {
        await api("POST", "/settings/patch", { update_check: want });
        if (want) { try { await upLoad(true); } catch (e) { await upLoad(); } } else await upLoad();
      } catch (e) { toast(e.message || "Couldn't save that.", "bad"); b.disabled = false; }
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  upWire();
  upLoad();
  setInterval(() => { if (!document.hidden) upLoad(); }, UP_EVERY);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - UP.at > 30 * 60000) upLoad(); });
});
