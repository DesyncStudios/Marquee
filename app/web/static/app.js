"use strict";

/* ------------------------------------------------------------------ helpers */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch("/api" + path, opts);
  if (res.status === 401 && !path.startsWith("/auth/")) { location.href = "/login"; throw new Error("Not signed in"); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (e) {}
    const err = new Error(detail);
    err.status = res.status;   // lets a caller tell a refusal (409) from other failures
    throw err;
  }
  return res.status === 204 ? null : res.json();
}

async function uploadDiscordImage(input) {
  const file = input && input.files && input.files[0];
  if (!file) throw new Error("Choose an image first");
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/discord/uploads", { method: "POST", body: fd, credentials: "same-origin" });
  if (res.status === 401) { location.href = "/login"; throw new Error("Not signed in"); }
  if (!res.ok) { let d = res.statusText; try { d = (await res.json()).detail || d; } catch (e) {} throw new Error(d); }
  return res.json();
}

function localUploadUrl(filename) { return filename ? "/api/discord/uploads/" + encodeURIComponent(filename) : ""; }

let toastTimer;
function toast(msg, kind = "ok") {
  const el = $("#toast");
  el.textContent = msg;
  el.className = "toast show " + kind;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = "toast"), 3200);
}

function setKey(obj, key, val) {
  if (key.includes(".")) { const [a, b] = key.split("."); (obj[a] = obj[a] || {})[b] = val; }
  else obj[key] = val;
}
function getKey(obj, key) {
  if (key.includes(".")) { const [a, b] = key.split("."); return (obj[a] || {})[b]; }
  return obj[key];
}

/* ---------------------------------------------------------------- icons */
const ICONS = {
  check: '<path d="M20 6 9 17l-5-5"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
  home: '<path d="M3 9.5 12 3l9 6.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
  tv: '<rect x="2" y="7" width="20" height="13" rx="2"/><path d="M7 3l5 4 5-4"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  chart: '<path d="M3 3v18h18"/><rect x="7" y="11" width="3" height="7"/><rect x="12" y="7" width="3" height="11"/><rect x="17" y="4" width="3" height="14"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 0 1-4 0v-.1A1.6 1.6 0 0 0 9 19.4a1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 0 1 0-4h.1A1.6 1.6 0 0 0 4.6 9a1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 0 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
  play: '<polygon points="6 4 20 12 6 20" fill="currentColor" stroke="none"/>',
  trending: '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
  drive: '<path d="M22 12H2M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z"/><path d="M6 16h.01M10 16h.01"/>',
  trophy: '<path d="M6 9a6 6 0 0 0 12 0V3H6z"/><path d="M6 5H3v2a3 3 0 0 0 3 3M18 5h3v2a3 3 0 0 1-3 3M8 21h8M12 15v6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  star: '<path d="M12 2l3 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.9 21l1.2-6.8-5-4.9 6.9-1z"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
  layers: '<polygon points="12 2 2 7 12 12 22 7"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.5 15a9 9 0 1 1-2.1-9.4L23 10"/>',
  chevron: '<polyline points="9 6 15 12 9 18"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  pause: '<rect x="6" y="4" width="4" height="16" rx="1" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" rx="1" fill="currentColor" stroke="none"/>',
  back: '<polyline points="15 18 9 12 15 6"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5h.01"/>',
  megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h2l4 4V6L6 10H4a1 1 0 0 0-1 1z"/><path d="M14 8a4 4 0 0 1 0 8M18 5a8 8 0 0 1 0 14"/>',
  palette: '<path d="M12 2a10 10 0 0 0 0 20 2.4 2.4 0 0 0 2-3.8 2.4 2.4 0 0 1 2-3.7h1.5A4.5 4.5 0 0 0 22 10c0-4.4-4.5-8-10-8z"/><circle cx="8.5" cy="10.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="12" cy="7.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="15.5" cy="10.5" r="1.2" fill="currentColor" stroke="none"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  bell: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  arrivals: '<path d="M12 3v10M8 9l4 4 4-4"/><path d="M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
};

// The picker's themes: one look (Graphite is the base), re-coloured. Palettes live in mix.css
// (generated from branding/design-system/make_app_css.py); the logo keeps its colours in all of them.
const THEMES = [
  { id: "graphite", name: "Graphite", desc: "The base look (default)", bg: "#0B0C0F", accent: "#3FD0FF", brand: "linear-gradient(135deg,#ECEEF2,#3FD0FF)", img: "radial-gradient(240px 140px at 105% -10%,#3FD0FF33,transparent 60%),linear-gradient(#121419,#0B0C0F)", size: "auto" },
  { id: "daylight", name: "Daylight", desc: "The base look, light", bg: "#F6F6F3", accent: "#0A6F94", brand: "linear-gradient(135deg,#111317,#0A6F94)", img: "radial-gradient(240px 140px at 105% -10%,#0A6F9433,transparent 60%),linear-gradient(#FFFFFF,#F6F6F3)", size: "auto" },
  { id: "carbon", name: "Obsidian", desc: "Deep blue-black, cyan", bg: "#05070A", accent: "#22D3EE", brand: "linear-gradient(135deg,#ECEEF2,#22D3EE)", img: "radial-gradient(240px 140px at 105% -10%,#22D3EE33,transparent 60%),linear-gradient(#0C1118,#05070A)", size: "auto" },
  { id: "aurora", name: "Aurora", desc: "Indigo night, periwinkle", bg: "#090B16", accent: "#8DA2FF", brand: "linear-gradient(135deg,#ECEEF2,#8DA2FF)", img: "radial-gradient(240px 140px at 105% -10%,#8DA2FF33,transparent 60%),linear-gradient(#111524,#090B16)", size: "auto" },
  { id: "nebula", name: "Nebula", desc: "Violet dark, lilac", bg: "#0B0713", accent: "#C38CFC", brand: "linear-gradient(135deg,#ECEEF2,#C38CFC)", img: "radial-gradient(240px 140px at 105% -10%,#C38CFC33,transparent 60%),linear-gradient(#140E21,#0B0713)", size: "auto" },
  { id: "emerald", name: "Emerald", desc: "Forest dark, green", bg: "#050F0C", accent: "#34D399", brand: "linear-gradient(135deg,#ECEEF2,#34D399)", img: "radial-gradient(240px 140px at 105% -10%,#34D39933,transparent 60%),linear-gradient(#0B1813,#050F0C)", size: "auto" },
  { id: "sunset", name: "Solaris", desc: "Warm dark, amber", bg: "#110A08", accent: "#FBBF24", brand: "linear-gradient(135deg,#ECEEF2,#FBBF24)", img: "radial-gradient(240px 140px at 105% -10%,#FBBF2433,transparent 60%),linear-gradient(#1A110E,#110A08)", size: "auto" },
  { id: "crimson", name: "Redline", desc: "Wine dark, coral", bg: "#10070A", accent: "#FB7185", brand: "linear-gradient(135deg,#ECEEF2,#FB7185)", img: "radial-gradient(240px 140px at 105% -10%,#FB718533,transparent 60%),linear-gradient(#1A0D11,#10070A)", size: "auto" },
  { id: "mono", name: "Mono", desc: "Pure greys", bg: "#0A0A0B", accent: "#D9DCE3", brand: "linear-gradient(135deg,#ECEEF2,#D9DCE3)", img: "radial-gradient(240px 140px at 105% -10%,#D9DCE333,transparent 60%),linear-gradient(#121214,#0A0A0B)", size: "auto" },
];
function currentTheme() {
  let id = "graphite";
  try { id = localStorage.getItem("marquee_theme") || "graphite"; } catch (e) {}
  return THEMES.some((t) => t.id === id) ? id : "graphite";  // retired themes fall back to the base
}
function applyTheme(id) {
  const root = document.documentElement;
  if (!THEMES.some((t) => t.id === id)) id = "graphite";
  root.setAttribute("data-theme", id);
  try { localStorage.setItem("marquee_theme", id); } catch (e) {}
  const t = THEMES.find((x) => x.id === id);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta && t) meta.setAttribute("content", t.bg);
  renderThemePicker();
}
function renderThemePicker() {
  const grid = $("#theme-grid");
  if (!grid) return;
  const cur = currentTheme();
  grid.innerHTML = THEMES.map((t) => `<button type="button" class="theme-opt${t.id === cur ? " on" : ""}" data-theme-id="${t.id}" style="--to-bg:${t.bg};--to-accent:${t.accent};--to-brand:${t.brand}">
    <div class="theme-prev" style="--to-bg:${t.bg};--to-img:${t.img};background-size:${t.size}"><span class="theme-scan"></span><span class="theme-chip">${t.id === cur ? "ACTIVE" : ""}</span></div>
    <div class="theme-name"><i></i><span><b>${escapeHtml(t.name)}</b><small>${escapeHtml(t.desc || "")}</small></span></div>
  </button>`).join("");
  grid.querySelectorAll(".theme-opt").forEach((b) => (b.onclick = () => applyTheme(b.dataset.themeId)));
}
function icon(name, extra) {
  return `<svg class="ic ${extra || ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}

/* ------------------------------------------------------------------- state */
let spec = {};
let currentType = "now_playing";
let currentTemplateId = null;
let templates = [];
let panels = [];
let channels = [];
let tokenCatalog = {};
let lastFocused = null;
let previewTimer = null;
const builderState = {}; // per-type working copy, preserved across tab switches

const BUILDER_META = {
  now_playing: { icon: "play", title: "Now Playing", sub: "One rich card per active stream", note: "· real data from your server" },
  server_status: { icon: "activity", title: "Server", sub: "Status, per-library counts and storage in one embed", note: "· real data from your server" },
  storage: { icon: "drive", title: "Storage", sub: "Disk usage with progress bars", note: "· real data from your server" },
  announcement: { icon: "message", title: "Announcement", sub: "Compose a message, then send it to a channel", note: "· preview" },
};

/* -------------------------------------------------------------------- nav */
function showView(view) { $$(".view").forEach((v) => v.classList.remove("active")); const el = $("#view-" + view); if (el) el.classList.add("active"); }
function setLibraryTab() { loadLibraries(); }
/* The full Discord pages: designs, panels and webhooks. Behind "Advanced" once the shared bot exists. */
function openDiscordAdvanced(type) {
  $("#discord-subtabs").classList.remove("hidden");
  const t = type || "now_playing";
  $$(".subtab").forEach((x) => x.classList.toggle("active", x.dataset.btype === t));
  showView("builder");
  return switchBuilder(t);
}
function discordSub(btype) { $$(".subtab").forEach((x) => x.classList.toggle("active", x.dataset.btype === btype)); switchBuilder(btype); }
function setupNav() {
  $$(".side-item").forEach((t) =>
    t.addEventListener("click", () => {
      $$(".side-item").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      const view = t.dataset.view;
      startLive();  // the top bar shows streams on every page
      // The simple Discord page (mix.js) when the shared Marquee bot is available; today's pages otherwise.
      if (view === "discord") { if (typeof mxDiscordOpen === "function") mxDiscordOpen(); else openDiscordAdvanced(); return; }
      $("#discord-subtabs").classList.add("hidden");
      showView(view);
      if (view === "dashboard") loadDashboard();
      if (view === "server") loadServer();
      if (view === "libraries") loadLibraries();
      if (view === "seerr") loadSeerr();
      if (view === "users") loadUsers();
      if (view === "activity") { actPage = 1; reloadActivity(); }
      if (view === "statistics") loadStatistics();
      if (view === "settings") loadSettings();
      if (view === "documentation") loadDocumentation();
      if (view === "broadcast") loadBroadcast();
      if (view === "about") loadAbout();
    })
  );
  $$(".subtab").forEach((t) =>
    t.addEventListener("click", () => {
      $$(".subtab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      if (t.dataset.sub === "panels") { showView("panels"); loadPanels(); }
      else if (t.dataset.sub === "webhooks") { showView("webhooks"); loadWebhooks(); }
      else switchBuilder(t.dataset.btype);
    })
  );
}

function saveBuilderState() {
  // Skip the empty initial spec so the default loads on first open.
  if (currentType && spec && Object.keys(spec).length)
    builderState[currentType] = { spec, templateId: currentTemplateId, name: $("#template-name").value };
}
async function switchBuilder(type) {
  saveBuilderState();
  $$(".view").forEach((v) => v.classList.remove("active"));
  $("#view-builder").classList.add("active");
  const m = BUILDER_META[type];
  $("#builder-icon").innerHTML = icon(m.icon);
  $("#builder-title").textContent = m.title;
  $("#builder-sub").textContent = m.sub;
  $("#hero-note").textContent = m.note;
  currentType = type;
  await refreshTemplateSelect();
  const st = builderState[type];
  if (st) {
    spec = st.spec; currentTemplateId = st.templateId;
    $("#template-name").value = st.name || "";
    $("#template-select").value = currentTemplateId || "";
    setType(type); applySpecToForm(); schedulePreview();
  } else {
    await newTemplate(type);
  }
  if (type === "announcement") loadAnnChannels();
}

/* ----------------------------------------------------------- token palette */
const GROUP_ICONS = { server: "monitor", library: "film", storage: "drive", path: "folder", np: "play", time: "clock" };
let tokenQuery = "";
async function loadTokenCatalog() { tokenCatalog = await api("GET", "/tokens"); }
function renderTokens() {
  const box = $("#token-groups");
  if (!box) return;
  box.innerHTML = "";
  const q = tokenQuery.trim().toLowerCase();
  let any = false;
  for (const [gkey, group] of Object.entries(tokenCatalog)) {
    if (group.scope !== "global" && group.scope !== currentType) continue;
    const entries = Object.entries(group.tokens).filter(
      ([tok, desc]) => !q || tok.toLowerCase().includes(q) || (desc || "").toLowerCase().includes(q)
    );
    if (!entries.length) continue;
    any = true;
    const g = document.createElement("div");
    g.className = "tk-group";
    g.innerHTML =
      `<div class="tk-glabel">${icon(GROUP_ICONS[gkey] || "folder")} ${escapeHtml(group.label)}</div>` +
      entries
        .map(
          ([tok, desc]) =>
            `<button type="button" class="tk-opt" data-tok="${tok}" title="{{${tok}}}"><span class="tk-opt-name">${escapeHtml(desc || tok)}</span><span class="tk-opt-tok">${escapeHtml(tok.split(".").pop())}</span></button>`
        )
        .join("");
    g.querySelectorAll(".tk-opt").forEach((c) => c.addEventListener("click", () => insertToken(c.dataset.tok)));
    box.appendChild(g);
  }
  if (!any) box.innerHTML = '<div class="tk-empty">No tokens match.</div>';
}
function insertToken(token) {
  const el = lastFocused;
  if (!el) { toast("Click into a text field first, then a token.", "bad"); return; }
  const t = "{{" + token + "}}";
  const start = el.selectionStart ?? el.value.length;
  const end = el.selectionEnd ?? el.value.length;
  el.value = el.value.slice(0, start) + t + el.value.slice(end);
  el.selectionStart = el.selectionEnd = start + t.length;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.focus();
}

/* --------------------------------------------------------------- builder */
function bindBuilder() {
  const form = $(".controls-form");

  form.addEventListener("focusin", (e) => {
    const el = e.target;
    if (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && ["text", "url", "search", ""].includes(el.type))) {
      lastFocused = el;
      const fieldEl = el.closest(".field");
      const lbl = fieldEl && fieldEl.querySelector("label");
      let name = el.dataset.key || "field";
      if (lbl) name = (lbl.childNodes[0] && lbl.childNodes[0].textContent.trim()) || lbl.textContent.trim();
      const f = $("#tk-focus");
      f.textContent = "→ " + name;
      f.classList.add("on");
    }
  });
  $("#token-search").addEventListener("input", (e) => { tokenQuery = e.target.value; renderTokens(); });
  const ddBtn = $("#tk-dd-btn"), ddPanel = $("#tk-dd-panel");
  if (ddBtn && ddPanel) {
    ddBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = ddPanel.classList.contains("hidden");
      ddPanel.classList.toggle("hidden");
      ddBtn.classList.toggle("open", willOpen);
      if (willOpen) { tokenQuery = ""; $("#token-search").value = ""; renderTokens(); setTimeout(() => $("#token-search").focus(), 0); }
    });
    ddPanel.addEventListener("click", (e) => e.stopPropagation());
    document.addEventListener("click", () => { ddPanel.classList.add("hidden"); ddBtn.classList.remove("open"); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") { ddPanel.classList.add("hidden"); ddBtn.classList.remove("open"); } });
  }

  form.addEventListener("input", (e) => {
    const el = e.target;
    if (el.dataset.fkey) { onFieldEdit(el); return; }
    const key = el.dataset.key;
    if (!key) return;
    if (el.dataset.color || el.dataset.colorText) {
      spec.color = el.value;
      $('input[data-color]').value = /^#/.test(el.value) ? el.value : spec.color;
      $('input[data-color-text]').value = spec.color;
    } else {
      let val = el.type === "checkbox" ? el.checked : el.value;
      if (el.type === "number") val = parseInt(val || "0", 10);
      setKey(spec, key, val);
      if (key === "image_mode" && val !== "upload") spec.image_upload = "";
      if (key === "thumbnail_mode" && val !== "upload") spec.thumbnail_upload = "";
      if (key === "top_image_mode" && val !== "upload") spec.top_image_upload = "";
    }
    if (key === "np_layout") document.body.dataset.npLayout = el.value;
    if (key === "st_bar_style") document.body.dataset.stBar = el.value;
    if (key === "np_bar_style") document.body.dataset.npBar = el.value;
    if (key && key.startsWith("bar.")) updateBarPreview();
    updateBuilderRuleCounters();
    schedulePreview();
  });

  $("#template-select").addEventListener("change", (e) => {
    const id = e.target.value;
    if (!id) newTemplate(currentType);
    else loadTemplate(parseInt(id, 10));
  });
  $("#btn-new").addEventListener("click", () => newTemplate(currentType));
  $("#btn-reset").addEventListener("click", async () => { spec = await api("GET", "/templates/default/" + currentType).then((r) => r.spec); applySpecToForm(); schedulePreview(); toast("Reset to default"); });
  $("#btn-save").addEventListener("click", saveTemplate);
  $("#btn-delete").addEventListener("click", deleteTemplate);
  $("#btn-add-field").addEventListener("click", () => { spec.fields = spec.fields || []; if (spec.fields.length >= 25) { toast("Discord allows up to 25 fields per embed.", "bad"); return; } spec.fields.push({ name: "", value: "", inline: false }); renderFields(); schedulePreview(); });
  $("#btn-add-button").addEventListener("click", () => {
    spec.buttons = spec.buttons || [];
    spec.buttons.push({ label: "Button", style: "primary", emoji: "", url: "", custom_id: "", response_title: "", response: "", response_embeds: [], row: 1, disabled: false });
    renderButtons(); schedulePreview();
  });
  $("#btn-announce").addEventListener("click", announce);
  $("#embed-image-upload-btn")?.addEventListener("click", async () => {
    const input = $("#embed-image-upload"), status = $("#embed-image-upload-status");
    try { status.textContent = "Uploading…"; const d = await uploadDiscordImage(input); spec.image_upload = d.filename; spec.image_mode = "upload"; spec.image_url = ""; applySpecToForm(); schedulePreview(); status.textContent = d.filename; toast("Embed image uploaded"); } catch (e) { status.textContent = e.message; toast(e.message, "bad"); }
  });
  $("#embed-top-image-upload-btn")?.addEventListener("click", async () => {
    const input = $("#embed-top-image-upload"), status = $("#embed-top-image-upload-status");
    try { status.textContent = "Uploading…"; const d = await uploadDiscordImage(input); spec.top_image_upload = d.filename; spec.top_image_mode = "upload"; spec.top_image_url = ""; applySpecToForm(); schedulePreview(); status.textContent = d.filename; toast("Top image uploaded"); } catch (e) { status.textContent = e.message; toast(e.message, "bad"); }
  });
  $("#embed-thumb-upload-btn")?.addEventListener("click", async () => {
    const input = $("#embed-thumb-upload"), status = $("#embed-thumb-upload-status");
    try { status.textContent = "Uploading…"; const d = await uploadDiscordImage(input); spec.thumbnail_upload = d.filename; spec.thumbnail_mode = "upload"; spec.thumbnail_url = ""; applySpecToForm(); schedulePreview(); status.textContent = d.filename; toast("Embed thumbnail uploaded"); } catch (e) { status.textContent = e.message; toast(e.message, "bad"); }
  });
  $("#go-panels").addEventListener("click", (e) => { e.preventDefault(); const t = $('.subtab[data-sub="panels"]'); if (t) t.click(); });
}

function setType(type) {
  currentType = type;
  document.body.dataset.type = type;
  document.body.dataset.npLayout = spec.np_layout || "cards";
  renderTokens();
}

function applySpecToForm() {
  $$("[data-key]").forEach((el) => {
    if (el.dataset.colorText) { el.value = spec.color || ""; return; }
    if (el.dataset.color) { el.value = /^#[0-9a-fA-F]{6}$/.test(spec.color || "") ? spec.color : "#5865f2"; return; }
    const val = getKey(spec, el.dataset.key);
    if (el.type === "checkbox") el.checked = !!val;
    else el.value = val === undefined || val === null ? "" : val;
  });
  document.body.dataset.type = currentType;
  document.body.dataset.npLayout = spec.np_layout || "cards";
  document.body.dataset.stBar = spec.st_bar_style || "image";
  document.body.dataset.npBar = spec.np_bar_style || "image";
  renderFields();
  updateBuilderRuleCounters();
  renderButtons();
  if (currentType === "server_status") renderSrvLibs();
  updateBarPreview();
}
let _srvLibCache = null;
async function renderSrvLibs() {
  const box = $("#srv-lib-list");
  if (!box) return;
  if (!_srvLibCache) {
    try { const d = await api("GET", "/tracking/libraries"); _srvLibCache = (d.libraries || []).map((l) => l.name); }
    catch (e) { _srvLibCache = []; }
  }
  const sel = new Set(spec.srv_libraries || []);
  const all = sel.size === 0;
  box.innerHTML = _srvLibCache.length
    ? _srvLibCache.map((n) => `<label class="track-row"><input type="checkbox" data-srvlib="${escapeHtml(n)}"${all || sel.has(n) ? " checked" : ""}><span class="track-name">${escapeHtml(n)}</span></label>`).join("")
    : '<p class="muted">No libraries found — check the API key in Settings.</p>';
  box.querySelectorAll("input[data-srvlib]").forEach((cb) => (cb.onchange = () => {
    const boxes = [...box.querySelectorAll("input[data-srvlib]")];
    const checked = boxes.filter((b) => b.checked).map((b) => b.dataset.srvlib);
    spec.srv_libraries = checked.length === boxes.length ? [] : checked;
    schedulePreview();
  }));
}

function fieldCharLabel(current, max, label) {
  const n = String(current || '').length;
  const cls = n > max ? ' rule-over' : '';
  return `<span class="field-rule ${cls}">${label} · ${n} / ${max}</span>`;
}
function updateBuilderRuleCounters() {
  const limits = {title:256, description:4096, author_name:256, footer_text:2048};
  Object.entries(limits).forEach(([key, max]) => {
    const el = document.querySelector(`.rule-counter[data-count-for="${key}"]`);
    const input = document.querySelector(`[data-key="${key}"]`);
    if (!el || !input) return;
    const n = String(input.value || '').length;
    el.textContent = `${n} / ${max}`;
    el.classList.toggle('rule-over', n > max);
  });
  const fields = spec.fields || [];
  const total = fields.reduce((sum, f) => sum + String(f.name || '').length + String(f.value || '').length, 0)
    + String(spec.title || '').length + String(spec.description || '').length + String(spec.author_name || '').length + String(spec.footer_text || '').length;
  const fc = document.querySelector('#field-count');
  const tc = document.querySelector('#field-total-count');
  if (fc) { fc.textContent = `${fields.length} / 25`; fc.classList.toggle('rule-over', fields.length > 25); }
  if (tc) { tc.textContent = `${total} / 6000`; tc.classList.toggle('rule-over', total > 6000); }
}
function renderFields() {
  const list = $("#fields-list");
  if (!list) return;
  list.innerHTML = "";
  (spec.fields || []).forEach((f, i) => {
    const card = document.createElement("div");
    card.className = "discord-field-card";
    const nameValue = String(f.name || '');
    const valueValue = String(f.value || '');
    card.innerHTML = `
      <div class="discord-field-head">
        <div class="discord-field-title"><span class="drag-dot">⠿</span><b>Field ${i + 1}</b><span class="muted">${f.inline ? 'Inline' : 'Full width'}</span></div>
        <div class="discord-field-tools">
          <button type="button" class="btn icon sm field-up" data-i="${i}" title="Move up" ${i === 0 ? 'disabled' : ''}>↑</button>
          <button type="button" class="btn icon sm field-down" data-i="${i}" title="Move down" ${i === (spec.fields.length - 1) ? 'disabled' : ''}>↓</button>
          <button type="button" class="btn icon sm field-dup" data-i="${i}" title="Duplicate">⧉</button>
          <button type="button" class="rm" data-i="${i}" title="Remove">✕</button>
        </div>
      </div>
      <div class="discord-field-grid">
        <div class="field">
          <label>Name ${fieldCharLabel(nameValue, 256, 'Required')}</label>
          <input data-fkey="name" data-i="${i}" maxlength="256" value="${escapeHtml(nameValue)}" placeholder="Field name" />
        </div>
        <div class="field field-value">
          <label>Value ${fieldCharLabel(valueValue, 1024, 'Required')}</label>
          <textarea data-fkey="value" data-i="${i}" maxlength="1024" rows="3" placeholder="Field value">${escapeHtml(valueValue)}</textarea>
        </div>
      </div>
      <div class="discord-field-foot">
        <label class="check"><input type="checkbox" data-fkey="inline" data-i="${i}" ${f.inline ? 'checked' : ''} /> Inline</label>
        <span class="field-help">Names and values support Discord markdown. Empty values are rendered using a zero-width space when sent.</span>
      </div>`;

    const nameInput = card.querySelector('[data-fkey="name"]');
    const valueInput = card.querySelector('[data-fkey="value"]');
    const refreshCardCounts = () => {
      const nameLabel = card.querySelector('.field:first-child label');
      const valueLabel = card.querySelector('.field-value label');
      if (nameLabel) nameLabel.innerHTML = `Name ${fieldCharLabel(nameInput.value, 256, 'Required')}`;
      if (valueLabel) valueLabel.innerHTML = `Value ${fieldCharLabel(valueInput.value, 1024, 'Required')}`;
      updateBuilderRuleCounters();
    };
    nameInput.addEventListener('input', () => { f.name = nameInput.value; refreshCardCounts(); schedulePreview(); });
    valueInput.addEventListener('input', () => { f.value = valueInput.value; refreshCardCounts(); schedulePreview(); });
    card.querySelector('[data-fkey="inline"]').addEventListener('change', (e) => { f.inline = e.target.checked; renderFields(); schedulePreview(); });
    card.querySelector('.rm').addEventListener('click', () => { spec.fields.splice(i, 1); renderFields(); schedulePreview(); });
    card.querySelector('.field-up')?.addEventListener('click', () => { if (i > 0) { [spec.fields[i-1], spec.fields[i]] = [spec.fields[i], spec.fields[i-1]]; renderFields(); schedulePreview(); } });
    card.querySelector('.field-down')?.addEventListener('click', () => { if (i < spec.fields.length - 1) { [spec.fields[i+1], spec.fields[i]] = [spec.fields[i], spec.fields[i+1]]; renderFields(); schedulePreview(); } });
    card.querySelector('.field-dup')?.addEventListener('click', () => { spec.fields.splice(i + 1, 0, {...f}); renderFields(); schedulePreview(); });
    list.appendChild(card);
  });
  updateBuilderRuleCounters();
}

function responseEmbedDefaults() {
  return { title: "", description: "", color: "#5865F2", image_url: "", image_upload: "", thumbnail_url: "", thumbnail_upload: "", footer_text: "", footer_icon: "", show_timestamp: false, fields: [] };
}
let discordEmojiCache = null;
async function loadDiscordEmojis(force = false) {
  if (discordEmojiCache && !force) return discordEmojiCache;
  try { discordEmojiCache = await api("GET", "/discord/overview"); }
  catch (e) { discordEmojiCache = { guilds: [], ready: false }; }
  return discordEmojiCache;
}
function emojiPickerMarkup(items, i) {
  if (!items.length) return '<div class="muted" style="padding:8px">No custom Discord emojis available. Connect the bot to a server first.</div>';
  return items.map((e) => `<button type="button" class="emoji-pick" data-emoji-index="${i}" data-emoji-value="${escapeHtml(e.markup)}" title=":${escapeHtml(e.name)}:">${e.url ? `<img loading="lazy" decoding="async" src="${escapeHtml(e.url)}" alt="${escapeHtml(e.name)}">` : escapeHtml(e.name.slice(0,1))}</button>`).join("");
}
function allDiscordEmojis() {
  return (discordEmojiCache?.guilds || []).flatMap(g => (g.emojis || []).map(e => ({...e, guild_name:g.name})));
}
function toggleEmojiPicker(i, host) {
  const existing = host.querySelector('.emoji-grid');
  document.querySelectorAll('.emoji-grid').forEach(x => { if (x !== existing) x.remove(); });
  if (existing) { existing.remove(); return; }
  const grid = document.createElement('div');
  grid.className = 'emoji-grid';
  grid.innerHTML = emojiPickerMarkup(allDiscordEmojis(), i);
  host.appendChild(grid);
  grid.querySelectorAll('.emoji-pick').forEach(btn => btn.addEventListener('click', () => {
    spec.buttons[i].emoji = btn.dataset.emojiValue;
    renderButtons(); schedulePreview();
  }));
}
function renderResponseEmbeds(i, host, button) {
  const embeds = button.response_embeds || (button.response_embeds = []);
  host.innerHTML = `<div class="row between"><b>Private response embeds</b><button type="button" class="btn sm" data-add-response-embed="${i}">＋ Add embed</button></div>`;
  if (!embeds.length) {
    host.insertAdjacentHTML('beforeend', '<p class="muted" style="margin:7px 0 0">No embed responses yet. The legacy title/text response is used when empty.</p>');
    return;
  }
  embeds.forEach((e, ei) => {
    const card = document.createElement('div');
    card.className = 'response-embed-row';
    card.innerHTML = `
      <div class="row between"><b>Embed ${ei + 1}</b><button type="button" class="rm" data-remove-response-embed="${i}:${ei}" title="Remove">✕</button></div>
      <div class="row"><div class="field grow"><label>Title</label><input data-rekey="title" data-bi="${i}" data-ei="${ei}" value="${escapeHtml(e.title || '')}"></div><div class="field"><label>Color</label><input type="color" data-rekey="color" data-bi="${i}" data-ei="${ei}" value="${/^#[0-9a-fA-F]{6}$/.test(e.color || '') ? e.color : '#5865F2'}"></div></div>
      <div class="field"><label>Description</label><textarea rows="3" data-rekey="description" data-bi="${i}" data-ei="${ei}">${escapeHtml(e.description || '')}</textarea></div>
      <div class="row"><div class="field grow"><label>Image URL</label><input data-rekey="image_url" data-bi="${i}" data-ei="${ei}" value="${escapeHtml(e.image_url || '')}" placeholder="https://…"></div><div class="field upload-field"><label>Local image</label><div class="upload-control"><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" data-upload-response-image="${i}:${ei}"><button type="button" class="btn sm" data-upload-response-image-btn="${i}:${ei}">Upload</button></div><span class="upload-status muted">${escapeHtml(e.image_upload || '')}</span></div></div>
      <div class="row"><div class="field grow"><label>Thumbnail URL</label><input data-rekey="thumbnail_url" data-bi="${i}" data-ei="${ei}" value="${escapeHtml(e.thumbnail_url || '')}" placeholder="https://…"></div><div class="field upload-field"><label>Local thumbnail</label><div class="upload-control"><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" data-upload-response-thumb="${i}:${ei}"><button type="button" class="btn sm" data-upload-response-thumb-btn="${i}:${ei}">Upload</button></div><span class="upload-status muted">${escapeHtml(e.thumbnail_upload || '')}</span></div></div>
      <div class="row"><div class="field grow"><label>Footer</label><input data-rekey="footer_text" data-bi="${i}" data-ei="${ei}" value="${escapeHtml(e.footer_text || '')}"></div><label class="check"><input type="checkbox" data-rekey="show_timestamp" data-bi="${i}" data-ei="${ei}" ${e.show_timestamp ? 'checked' : ''}> Timestamp</label></div>`;
    host.appendChild(card);
  });
  host.querySelectorAll('[data-rekey]').forEach(el => {
    el.addEventListener('input', () => onResponseEmbedEdit(el));
    el.addEventListener('change', () => onResponseEmbedEdit(el));
  });
  host.querySelectorAll('[data-add-response-embed]').forEach(btn => btn.addEventListener('click', () => {
    if ((spec.buttons[i].response_embeds || []).length >= 10) { toast('Discord allows up to 10 embeds in one response.', 'bad'); return; }
    spec.buttons[i].response_embeds.push(responseEmbedDefaults()); renderButtons(); schedulePreview();
  }));
  host.querySelectorAll('[data-remove-response-embed]').forEach(btn => btn.addEventListener('click', () => {
    const [bi, ei] = btn.dataset.removeResponseEmbed.split(':').map(Number);
    spec.buttons[bi].response_embeds.splice(ei, 1); renderButtons(); schedulePreview();
  }));
  host.querySelectorAll('[data-upload-response-image-btn]').forEach(btn => btn.addEventListener('click', async () => {
    const [bi, ei] = btn.dataset.uploadResponseImageBtn.split(':').map(Number); const input = host.querySelector(`[data-upload-response-image="${bi}:${ei}"]`);
    try { const d = await uploadDiscordImage(input); spec.buttons[bi].response_embeds[ei].image_upload = d.filename; spec.buttons[bi].response_embeds[ei].image_url = ""; renderButtons(); schedulePreview(); toast("Response image uploaded"); } catch (e) { toast(e.message, "bad"); }
  }));
  host.querySelectorAll('[data-upload-response-thumb-btn]').forEach(btn => btn.addEventListener('click', async () => {
    const [bi, ei] = btn.dataset.uploadResponseThumbBtn.split(':').map(Number); const input = host.querySelector(`[data-upload-response-thumb="${bi}:${ei}"]`);
    try { const d = await uploadDiscordImage(input); spec.buttons[bi].response_embeds[ei].thumbnail_upload = d.filename; spec.buttons[bi].response_embeds[ei].thumbnail_url = ""; renderButtons(); schedulePreview(); toast("Response thumbnail uploaded"); } catch (e) { toast(e.message, "bad"); }
  }));
}
function onResponseEmbedEdit(el) {
  const bi = Number(el.dataset.bi), ei = Number(el.dataset.ei), key = el.dataset.rekey;
  const emb = spec.buttons?.[bi]?.response_embeds?.[ei];
  if (!emb) return;
  emb[key] = el.type === 'checkbox' ? el.checked : el.value;
  schedulePreview();
}
function renderButtons() {
  const list = $("#buttons-list");
  if (!list) return;
  list.innerHTML = "";
  (spec.buttons || []).forEach((b, i) => {
    const row = document.createElement("div"); row.className = "button-row";
    row.innerHTML = `
      <div class="row button-head">
        <div class="field grow"><label>Label</label><input data-bkey="label" data-i="${i}" placeholder="Button label" /></div>
        <div class="field"><label>Type</label><select data-bkey="style" data-i="${i}"><option value="primary">Primary</option><option value="secondary">Secondary</option><option value="success">Success</option><option value="danger">Danger</option><option value="link">Link</option></select></div>
        <div class="field"><label>Row</label><select data-bkey="row" data-i="${i}">${[1,2,3,4,5].map(n => `<option value="${n}">${n}</option>`).join("")}</select></div>
        <div class="field emoji-picker-wrap"><label>Emoji</label><div class="row" style="margin:0"><input data-bkey="emoji" data-i="${i}" placeholder="An emoji or &lt;:name:id&gt;" /><button type="button" class="btn sm emoji-open" data-i="${i}">Pick</button></div></div>
        <button type="button" class="rm" data-i="${i}" title="Remove">✕</button>
      </div>
      <div class="field b-link-field"><label>URL <small>(link buttons)</small></label><input data-bkey="url" data-i="${i}" placeholder="https://…" /></div>
      <div class="field b-action-field"><label>Custom ID <small>(optional; generated if blank)</small></label><input data-bkey="custom_id" data-i="${i}" placeholder="server_info" /></div>
      <div class="field b-action-field"><label>Private response title <small>(legacy simple response)</small></label><input data-bkey="response_title" data-i="${i}" placeholder="How to connect" /></div>
      <div class="field b-action-field"><label>Private response text <small>(used when no response embeds are configured)</small></label><textarea data-bkey="response" data-i="${i}" rows="3" placeholder="Only the member who clicked this button will see this."></textarea></div>
      <div class="b-action-field response-embeds-wrap"></div>
      <label class="check b-action-field"><input type="checkbox" data-bkey="disabled" data-i="${i}" /> Disabled</label>`;
    row.querySelectorAll("[data-bkey]").forEach((el) => {
      const k = el.dataset.bkey, val = b[k];
      if (el.type === "checkbox") el.checked = !!val; else el.value = val === undefined || val === null ? "" : val;
      el.addEventListener("input", () => onButtonEdit(el)); el.addEventListener("change", () => onButtonEdit(el));
    });
    row.querySelector('.emoji-open').addEventListener('click', async () => { await loadDiscordEmojis(); toggleEmojiPicker(i, row.querySelector('.emoji-picker-wrap')); });
    row.querySelector('.rm').addEventListener('click', () => { spec.buttons.splice(i, 1); renderButtons(); schedulePreview(); });
    row.querySelectorAll('.b-link-field').forEach(x => x.classList.toggle('hidden', b.style !== 'link'));
    row.querySelectorAll('.b-action-field').forEach(x => x.classList.toggle('hidden', b.style === 'link'));
    renderResponseEmbeds(i, row.querySelector('.response-embeds-wrap'), b);
    list.appendChild(row);
  });
}

function onButtonEdit(el) {
  const i = parseInt(el.dataset.i, 10);
  const k = el.dataset.bkey;
  if (!spec.buttons || !spec.buttons[i]) return;
  let val = el.type === "checkbox" ? el.checked : el.value;
  if (k === "row") val = parseInt(val || "1", 10);
  spec.buttons[i][k] = val;
  if (k === "style") renderButtons();
  schedulePreview();
}

function onFieldEdit(el) {
  const i = parseInt(el.dataset.i, 10);
  const k = el.dataset.fkey;
  if (!spec.fields[i]) return;
  spec.fields[i][k] = el.type === "checkbox" ? el.checked : el.value;
  schedulePreview();
}

function updateBarPreview() {
  const b = spec.bar || {};
  const width = Math.max(1, parseInt(b.width || 20, 10));
  const pct = 62;
  const filled = Math.round((width * pct) / 100);
  let bar = (b.filled || "█").repeat(filled) + (b.empty || "░").repeat(width - filled);
  bar = (b.prefix || "") + bar + (b.suffix || "") + (b.show_pct ? " " + pct + "%" : "");
  const el = $("#bar-preview");
  if (el) el.textContent = bar;
}

/* --------------------------------------------------- template operations */
async function refreshTemplateSelect() {
  templates = await api("GET", "/templates");
  const mine = templates.filter((t) => t.type === currentType);
  const sel = $("#template-select");
  sel.innerHTML = '<option value="">— New template —</option>';
  mine.forEach((t) => { const o = document.createElement("option"); o.value = t.id; o.textContent = t.name; sel.appendChild(o); });
  sel.value = currentTemplateId || "";
}
async function newTemplate(type) {
  currentTemplateId = null;
  currentType = type;
  $("#template-name").value = "";
  $("#template-select").value = "";
  spec = await api("GET", "/templates/default/" + type).then((r) => r.spec);
  setType(type);
  applySpecToForm();
  schedulePreview();
}
async function loadTemplate(id) {
  const t = templates.find((x) => x.id === id) || (await api("GET", "/templates/" + id));
  currentTemplateId = id;
  currentType = t.type;
  spec = t.spec;
  $("#template-name").value = t.name;
  setType(t.type);
  applySpecToForm();
  schedulePreview();
}
async function saveTemplate() {
  const name = $("#template-name").value.trim() || "Untitled";
  try {
    let saved;
    if (currentTemplateId) saved = await api("PUT", "/templates/" + currentTemplateId, { name, type: currentType, spec });
    else saved = await api("POST", "/templates", { name, type: currentType, spec });
    currentTemplateId = saved.id;
    await refreshTemplateSelect();
    toast("Template saved ✓");
  } catch (e) { toast("Save failed: " + e.message, "bad"); }
}
async function deleteTemplate() {
  if (!currentTemplateId) { newTemplate(currentType); return; }
  if (!confirm("Delete this template?")) return;
  try {
    await api("DELETE", "/templates/" + currentTemplateId);
    currentTemplateId = null;
    await refreshTemplateSelect();
    newTemplate(currentType);
    toast("Template deleted");
  } catch (e) { toast("Delete failed: " + e.message, "bad"); }
}

/* --------------------------------------------------------- announcement */
async function loadAnnChannels() {
  try { channels = await api("GET", "/channels"); } catch (e) {}
  const sel = $("#ann-channel");
  sel.innerHTML = channels.length ? "" : '<option value="">The bot is offline, so there are no channels</option>';
  channels.forEach((c) => { const o = document.createElement("option"); o.value = c.id; o.textContent = `${c.name} — ${c.guild}`; sel.appendChild(o); });
}
async function announce() {
  const el = $("#ann-result");
  const ch = $("#ann-channel").value;
  if (!ch) { toast("Pick a channel (bring the bot online first).", "bad"); return; }
  el.textContent = "Sending…"; el.className = "test-result";
  try {
    await api("POST", "/announce", { spec, channel_id: ch });
    el.textContent = "✓ Sent"; el.className = "test-result ok";
    toast("Announcement sent ✓");
  } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; toast("Send failed: " + e.message, "bad"); }
}

/* ------------------------------------------------------------- preview */
function schedulePreview() { clearTimeout(previewTimer); previewTimer = setTimeout(renderPreview, 250); }
async function renderPreview() {
  try {
    const res = await api("POST", "/preview", { type: currentType, spec });
    renderDiscord($("#discord-preview"), res.embed, res.buttons, res.top_image);
  } catch (e) {
    $("#discord-preview").innerHTML = `<div class="d-empty">Preview error: ${escapeHtml(e.message)}</div>`;
  }
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const SKELETON = '<div class="sk-grid">' + Array(6).fill('<div class="sk-card"></div>').join("") + "</div>";
/* Discord's own timestamps, <t:unix> or <t:unix:style>, drawn the way Discord shows them
   ({{np.ends_in}} is <t:unix:R>: "in 42 minutes"). Takes already-escaped text. */
function discordRelative(sec) {
  const s = Math.abs(sec), fut = sec >= 0;
  const say = (n, one, many) => n === 1 ? one : `${n} ${many}`;
  const span = s < 45 ? "a few seconds" : s < 90 ? "a minute" : s < 2700 ? say(Math.round(s / 60), "a minute", "minutes")
    : s < 5400 ? "an hour" : s < 79200 ? say(Math.round(s / 3600), "an hour", "hours") : s < 129600 ? "a day"
    : s < 2246400 ? say(Math.round(s / 86400), "a day", "days") : s < 3888000 ? "a month"
    : s < 27648000 ? say(Math.round(s / 2592000), "a month", "months") : s < 47347200 ? "a year" : say(Math.round(s / 31536000), "a year", "years");
  return fut ? `in ${span}` : `${span} ago`;
}
function discordTimes(escaped) {
  return escaped.replace(/&lt;t:(-?\d{1,13})(?::([tTdDfFR]))?&gt;/g, (m, unix, style) => {
    const d = new Date(Number(unix) * 1000);
    if (isNaN(d)) return m;
    const time = { hour: "numeric", minute: "2-digit" }, date = { year: "numeric", month: "long", day: "numeric" };
    const text = {
      t: () => d.toLocaleTimeString([], time),
      T: () => d.toLocaleTimeString([], { ...time, second: "2-digit" }),
      d: () => d.toLocaleDateString(),
      D: () => d.toLocaleDateString([], date),
      F: () => d.toLocaleString([], { weekday: "long", ...date, ...time }),
      R: () => discordRelative(Math.round((d.getTime() - Date.now()) / 1000)),
    }[style || "f"] || (() => d.toLocaleString([], { ...date, ...time }));
    return `<span class="d-time" title="${escapeHtml(d.toLocaleString([], { weekday: "long", ...date, ...time }))}">${escapeHtml(text())}</span>`;
  });
}
function md(text) {
  let t = discordTimes(escapeHtml(text));
  t = t.replace(/`([^`]+)`/g, '<span class="d-code">$1</span>');
  t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  t = t.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  t = t.replace(/__([^_]+)__/g, "<u>$1</u>");
  t = t.replace(/~~([^~]+)~~/g, "<s>$1</s>");
  t = t.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<i>$2</i>");
  return t;
}
function toHex(color) {
  const n = typeof color === "number" ? color : 0x5865f2;
  return "#" + n.toString(16).padStart(6, "0");
}
function renderDiscord(container, embed, buttons, topImage) {
  const hex = toHex(embed.color);
  const parts = [];
  parts.push(`<div class="d-embed" style="border-left-color:${hex}"><div class="d-main">`);
  if (embed.author && embed.author.name) parts.push('<div class="d-author">' + (embed.author.icon_url ? `<img loading="lazy" decoding="async" src="${escapeHtml(embed.author.icon_url)}">` : "") + escapeHtml(embed.author.name) + "</div>");
  if (embed.title) { const title = embed.url ? `<a href="${escapeHtml(embed.url)}" target="_blank" rel="noopener">${discordTimes(escapeHtml(embed.title))}</a>` : discordTimes(escapeHtml(embed.title)); parts.push(`<div class="d-title">${title}</div>`); }
  if (embed.description) parts.push(`<div class="d-desc">${md(embed.description)}</div>`);
  if (embed.fields && embed.fields.length) { parts.push('<div class="d-fields">'); embed.fields.forEach((f) => parts.push(`<div class="d-field ${f.inline ? "" : "full"}"><div class="fn">${md(f.name)}</div><div class="fv">${md(f.value)}</div></div>`)); parts.push('</div>'); }
  if (embed.image && embed.image.url) parts.push(`<div class="d-image"><img loading="lazy" decoding="async" src="${escapeHtml(embed.image.url)}"></div>`);
  const footerBits = []; if (embed.footer && embed.footer.text) footerBits.push(escapeHtml(embed.footer.text)); if (embed.timestamp) footerBits.push(new Date(embed.timestamp).toLocaleString());
  if (footerBits.length) parts.push('<div class="d-footer">' + (embed.footer && embed.footer.icon_url ? `<img loading="lazy" decoding="async" src="${escapeHtml(embed.footer.icon_url)}">` : "") + footerBits.join(" • ") + '</div>');
  parts.push('</div>');
  if (embed.thumbnail && embed.thumbnail.url) parts.push(`<div class="d-thumb"><img loading="lazy" decoding="async" src="${escapeHtml(embed.thumbnail.url)}"></div>`);
  parts.push('</div>');
  if (buttons && buttons.length) {
    const rows = {}; buttons.forEach((b) => (rows[b.row || 1] ||= []).push(b));
    parts.push('<div class="d-buttons">');
    Object.keys(rows).sort((a,b) => Number(a)-Number(b)).forEach(rk => { parts.push('<div class="d-button-row">'); rows[rk].forEach((b) => {
      const bi = buttons.indexOf(b);
      const cls = `d-btn d-btn-${escapeHtml(b.style || 'primary')}${b.disabled ? ' disabled' : ''}`;
      const emoji = b.emoji ? escapeHtml(b.emoji) + ' ' : '';
      if (b.style === 'link') parts.push(`<a class="${cls}" href="${escapeHtml(b.url || '#')}" target="_blank" rel="noopener">${emoji}${escapeHtml(b.label || 'Button')}</a>`);
      else parts.push(`<button type="button" class="${cls}" data-preview-button="${bi}">${emoji}${escapeHtml(b.label || 'Button')}</button>`);
    }); parts.push('</div>'); });
    parts.push('</div>');
  }
  const top = topImage ? `<div class="d-top-image"><img loading="lazy" decoding="async" src="${escapeHtml(topImage)}"></div>` : "";
  container.innerHTML = top + parts.join('');
  container.querySelectorAll('[data-preview-button]').forEach((el) => {
    const target = buttons[Number(el.dataset.previewButton)] || null;
    if (!target || target.disabled) return;
    el.addEventListener('click', () => showEphemeralPreview(target));
  });
}
function responseEmbedHtml(e) {
  const hex = toHex(typeof e.color === "number" ? e.color : parseInt(String(e.color || "#5865F2").replace("#", ""),16));
  const img = e.image?.url || (e.image_upload ? localUploadUrl(e.image_upload) : "");
  const thumb = e.thumbnail?.url || (e.thumbnail_upload ? localUploadUrl(e.thumbnail_upload) : "");
  return `<div class="d-embed" style="border-left-color:${hex}"><div class="d-main">${e.title ? `<div class="d-title">${discordTimes(escapeHtml(e.title))}</div>` : ""}${e.description ? `<div class="d-desc">${md(e.description)}</div>` : ""}${(e.fields||[]).length ? `<div class="d-fields">${e.fields.map(f=>`<div class="d-field ${f.inline ? "" : "full"}"><div class="fn">${md(f.name)}</div><div class="fv">${md(f.value)}</div></div>`).join("")}</div>` : ""}${img ? `<div class="d-image"><img loading="lazy" decoding="async" src="${escapeHtml(img.startsWith("local://") ? localUploadUrl(img.slice(8)) : img)}"></div>` : ""}${e.footer?.text ? `<div class="d-footer">${escapeHtml(e.footer.text)}</div>` : ""}</div>${thumb ? `<div class="d-thumb"><img loading="lazy" decoding="async" src="${escapeHtml(thumb.startsWith("local://") ? localUploadUrl(thumb.slice(8)) : thumb)}"></div>` : ""}</div>`;
}
function showEphemeralPreview(button) {
  let box = $('#ephemeral-button-preview');
  if (!box) { box = document.createElement('div'); box.id = 'ephemeral-button-preview'; box.className = 'd-ephemeral-preview'; $('#discord-preview').parentElement.appendChild(box); }
  const embeds = button.response_embeds || [];
  const legacy = embeds.length ? '' : `<div class="d-embed" style="border-left-color:#949ba4"><div class="d-main"><div class="d-title">${discordTimes(escapeHtml(button.response_title || 'Private response'))}</div><div class="d-desc">${md(button.response || 'No response configured.')}</div></div></div>`;
  box.innerHTML = `<div class="d-ephemeral-label">Only you can see this · click a button above to preview</div><div class="d-response-stack">${embeds.map(responseEmbedHtml).join('')}${legacy}</div>`;
  box.scrollIntoView({ block:'nearest', behavior:'smooth' });
}

async function loadDiscordOverview(target = "#discord-connect-content") {
  const box = $(target); if (!box) return;
  box.innerHTML = '<div class="skeleton"></div>';
  try {
    const d = await api('GET', '/discord/overview');
    if (!d.ready) {
      // Where the bot token goes depends on how Marquee runs: the desktop app keeps it in its own settings.
      const shell = window.pywebview && window.pywebview.api && window.pywebview.api.show_setup;
      const how = d.bot_state === 'bad_token'
        ? 'Discord turned the bot token down. Paste a new one in <b>Settings</b>, <b>Connection</b>, <b>Discord bot</b>.'
        : d.has_token
        ? 'The bot token is set, but the bot isn\'t online yet. If this lasts, Settings → Logs says why.'
        : d.desktop
          ? 'Add your bot token in Marquee\'s desktop settings (the tray icon, then <b>Settings</b>).'
          : 'Add the bot token in <b>Settings</b>, <b>Connection</b>, <b>Discord bot</b>. It connects straight away; nothing needs restarting.';
      box.innerHTML = `<div class="banner warn"><span>${icon('alert')}</span><span>Marquee is not connected to Discord. ${how}</span>${shell && d.desktop ? '<button type="button" class="btn" id="dc-desktop-setup">Open settings</button>' : ''}</div>
        <div class="card"><div class="card-h">Connect your Discord server</div><p class="muted">Once the bot is online, this page will show every server it can see and its custom emojis. Use the invite link here to add it to another server.</p></div>`;
      const ds = box.querySelector('#dc-desktop-setup');
      if (ds) ds.onclick = () => window.pywebview.api.show_setup();
      return;
    }
    const guilds = d.guilds || [];
    box.innerHTML = `<div class="card"><div class="row between"><div><div class="card-h">${icon('message')} Connected as ${escapeHtml(d.user || 'Discord bot')}</div><div class="muted">${guilds.length} server(s) · configured guild ${escapeHtml(d.guild_id || 'not set')}</div></div>${d.invite_url ? `<a class="btn primary" href="${escapeHtml(d.invite_url)}" target="_blank" rel="noopener">＋ Add to Discord</a>` : ''}</div></div>
      <div class="discord-guild-grid">${guilds.map(g => `<div class="discord-guild-card"><div class="discord-guild-head">${g.icon ? `<img loading="lazy" decoding="async" class="discord-guild-icon" src="${escapeHtml(g.icon)}">` : `<div class="discord-guild-icon"></div>`}<div><b>${escapeHtml(g.name)}</b><div class="muted">${g.channels} text channel(s) · ${(g.emojis||[]).length} custom emoji</div></div></div><div class="discord-emoji-grid">${(g.emojis||[]).map(e => `<button type="button" class="discord-emoji-card" data-discord-emoji="${escapeHtml(e.markup)}"><img loading="lazy" decoding="async" src="${escapeHtml(e.url)}"><span>${escapeHtml(e.name)}</span></button>`).join('')}</div></div>`).join('')}</div>`;
    box.querySelectorAll('[data-discord-emoji]').forEach(el => el.addEventListener('click', async () => { try { await navigator.clipboard.writeText(el.dataset.discordEmoji); toast('Emoji markup copied'); } catch(e) { toast(el.dataset.discordEmoji); } }));
  } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; }
}

/* Settings → Connection → Discord bot: token, server and admins, applied live
   (the bot reconnects by itself; Marquee doesn't restart). A container's
   DISCORD_TOKEN / GUILD_ID win and show read-only here. */
async function loadDiscordSettings() {
  const box = $("#settings-discord-content"); if (!box) return;
  let c;
  try { c = await api("GET", "/discord/config"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const b = c.bot || {};
  const dot = { online: "ok", connecting: "warn", bad_token: "crit", error: "crit" }[b.state] || "off";
  const chip = { ok: "Online", warn: "Connecting", crit: "Needs a new token", off: "Off" }[dot];
  const said = b.state === "online" ? `Online as <b>${escapeHtml(b.user || "your bot")}</b> in ${b.guilds} server${b.guilds === 1 ? "" : "s"}`
    : b.state === "connecting" ? "Connecting to Discord…"
    : b.state === "bad_token" || b.state === "error" ? escapeHtml(b.error || "The bot couldn't sign in.")
    : c.has_token ? "Off." : "No bot yet. Paste its token below.";
  const where = c.desktop ? "The Marquee desktop app sets this: its Settings, Discord bot."
    : (name) => `Set by the container's <code>${name}</code> variable, which wins over Settings. Change it where the container is set up (Portainer, Unraid, compose) and restart it, or remove the variable to manage it here.`;
  const lockText = (name) => (typeof where === "function" ? where(name) : where);
  const tokenBox = c.editable.token
    ? `<label class="dc-label" for="dc-s-token">Bot token</label>
       <span class="dc-secret"><input id="dc-s-token" type="password" autocomplete="off" spellcheck="false" placeholder="${c.has_token ? "Saved. Paste a new one to replace it." : "Paste the bot token"}"><button type="button" class="dc-reveal">Show</button></span>
       ${c.has_token ? '<button type="button" class="dc-link" id="dc-s-clear">Remove the token and stop the bot</button>' : `<p class="muted dc-help">In the <a href="https://discord.com/developers/applications" target="_blank" rel="noopener noreferrer">Discord Developer Portal</a>, open your app, then <b>Bot</b>, <b>Reset Token</b>, and paste it here.</p>`}`
    : `<div class="dc-locked">${icon("lock")}<div><b>The token is set ${c.desktop ? "in the desktop app" : "by the container"}</b>${lockText("DISCORD_TOKEN")}</div></div>
       ${c.desktop && window.pywebview && window.pywebview.api && window.pywebview.api.show_setup ? '<button type="button" class="btn sm" id="dc-s-desktop">Open the desktop settings</button>' : ""}`;
  const guildBox = c.editable.guild_id
    ? `<input id="dc-s-guild" inputmode="numeric" autocomplete="off" placeholder="123456789012345678" value="${escapeHtml(c.guild_id)}">
       <p class="muted dc-help">In Discord, turn on Developer Mode, then right-click your server, <b>Copy Server ID</b>.</p>`
    : `<p class="dc-line"><code>${escapeHtml(c.guild_id || "not set")}</code> ${lockText("GUILD_ID")}</p>`;
  box.innerHTML = `<div class="dc-set">
    <section class="dc-sec"><div><h4>Discord bot <span class="dc-chip dc-chip-${dot}">${chip}</span></h4>
      <p class="muted">Posts now-playing cards and server stats to your Discord server. Changes apply straight away; the bot reconnects in a few seconds.</p></div>
      <div class="dc-body"><div class="dc-status"><span class="dc-dot ${dot}"></span><span>${said}</span>${b.invite_url ? `<a class="btn sm" href="${escapeHtml(b.invite_url)}" target="_blank" rel="noopener noreferrer">${b.guilds ? "Invite to another server" : "Invite the bot"}</a>` : ""}</div>${tokenBox}</div></section>
    <section class="dc-sec"><div><h4>Your Discord server <span class="dc-opt">optional</span></h4><p class="muted">Makes slash commands show up straight away.</p></div>
      <div class="dc-body"><label class="dc-label" for="dc-s-guild">Server ID</label>${guildBox}</div></section>
    <section class="dc-sec"><div><h4>Admins <span class="dc-opt">optional</span></h4><p class="muted">Who can use the admin slash commands.</p></div>
      <div class="dc-body"><label class="dc-label" for="dc-s-admins">Discord user IDs</label>
        <input id="dc-s-admins" autocomplete="off" spellcheck="false" value="${escapeHtml((c.admins || []).join(", "))}" placeholder="Discord user IDs, comma between">
        <p class="muted dc-help">Comma between IDs. Empty means anyone with <b>Manage Server</b> in your Discord server.</p></div></section>
    <div class="dc-save"><span class="test-result" id="dc-s-result" role="status"></span><button type="button" class="btn primary" id="dc-s-save" disabled>Save changes</button></div>
  </div>`;
  const save = $("#dc-s-save"), result = $("#dc-s-result");
  const start = { guild: c.guild_id || "", admins: (c.admins || []).join(", ") };
  const changed = () => {
    const t = $("#dc-s-token"), g = $("#dc-s-guild");
    return Boolean((t && t.value.trim()) || (g && g.value.trim() !== start.guild) || $("#dc-s-admins").value.trim() !== start.admins);
  };
  box.querySelectorAll("input").forEach((i) => i.addEventListener("input", () => { save.disabled = !changed(); result.textContent = ""; }));
  const rev = box.querySelector(".dc-reveal");
  if (rev) rev.onclick = () => { const i = $("#dc-s-token"); const s = i.type === "password"; i.type = s ? "text" : "password"; rev.textContent = s ? "Hide" : "Show"; };
  const ds = $("#dc-s-desktop"); if (ds) ds.onclick = () => window.pywebview.api.show_setup();
  const send = async (body, busyText) => {
    save.disabled = true; result.className = "test-result"; result.textContent = busyText;
    try {
      const r = await api("POST", "/discord/config", body);
      const rb = r.bot || {};
      result.className = "test-result ok";
      result.textContent = r.note ? r.note
        : r.restarted && rb.state === "online" ? `Saved. The bot reconnected as ${rb.user || "your bot"}.`
        : r.restarted && !r.has_token ? "Saved. The bot is off."
        : r.restarted ? "Saved. The bot is reconnecting." : "Saved.";
      setTimeout(() => loadDiscordSettings().then(() => { const el = $("#dc-s-result"); if (el) { el.className = result.className; el.textContent = result.textContent; } }), 400);
    } catch (e) { result.className = "test-result bad"; result.textContent = e.message; save.disabled = !changed(); }
  };
  save.onclick = () => {
    const body = { admins: $("#dc-s-admins").value.trim() };
    const t = $("#dc-s-token"), g = $("#dc-s-guild");
    if (t && t.value.trim()) body.token = t.value.trim();
    if (g) body.guild_id = g.value.trim();
    send(body, body.token ? "Checking the token with Discord…" : "Saving…");
  };
  const clr = $("#dc-s-clear");
  if (clr) clr.onclick = () => { if (confirm("Remove the bot token? The bot goes offline until you add one again.")) send({ clear_token: true }, "Stopping the bot…"); };
}

/* --------------------------------------------------------------- panels */
async function loadPanels() {
  try {
    [panels, channels, templates] = await Promise.all([
      api("GET", "/panels"), api("GET", "/channels"), api("GET", "/templates"),
    ]);
  } catch (e) { toast("Load failed: " + e.message, "bad"); return; }
  const box = $("#panels-list");
  box.innerHTML = "";
  if (!panels.length) { box.innerHTML = '<p class="muted">No panels yet. Click “New panel”.</p>'; return; }
  panels.forEach((p) => {
    const ch = channels.find((c) => c.id === p.channel_id);
    const tmpl = templates.find((t) => t.id === p.template_id);
    const card = document.createElement("div");
    card.className = "card";
    card.innerHTML = `
      <h3>${typeIcon(p.type)} ${escapeHtml(p.name)} <span class="badge ${p.enabled ? "on" : "off"}">${p.enabled ? "enabled" : "paused"}</span></h3>
      <div class="meta">
        ${prettyType(p.type)} · every ${p.interval}s<br>
        channel: ${ch ? escapeHtml(ch.name) : "id " + p.channel_id}<br>
        template: ${tmpl ? escapeHtml(tmpl.name) : "built-in default"}
      </div>
      <div class="actions">
        <button class="btn primary" data-act="push">▶ Push now</button>
        <button class="btn" data-act="toggle">${p.enabled ? "⏸ Pause" : "▶ Resume"}</button>
        <button class="btn" data-act="edit">✎ Edit</button>
        <button class="btn danger" data-act="del">Delete</button>
      </div>`;
    card.querySelector('[data-act="push"]').addEventListener("click", async (e) => {
      e.target.disabled = true;
      try { const r = await api("POST", `/panels/${p.id}/push`); toast("Pushed: " + r.status); }
      catch (err) { toast("Push failed: " + err.message, "bad"); }
      e.target.disabled = false;
    });
    card.querySelector('[data-act="toggle"]').addEventListener("click", async () => {
      try { await api("PUT", "/panels/" + p.id, { ...p, enabled: !p.enabled }); loadPanels(); }
      catch (err) { toast(err.message, "bad"); }
    });
    card.querySelector('[data-act="edit"]').addEventListener("click", () => openPanelModal(p));
    card.querySelector('[data-act="del"]').addEventListener("click", async () => {
      if (!confirm("Delete this panel? Its Discord message(s) will be removed too.")) return;
      try { await api("DELETE", "/panels/" + p.id); loadPanels(); toast("Panel deleted"); }
      catch (err) {
        if (err.status !== 409) { toast(err.message, "bad"); return; }
        // Refused: the bot that posted its message isn't online to take it down. Say why, offer the way through.
        card.querySelector(".pn-refuse")?.remove();
        const box = document.createElement("div");
        box.className = "pn-refuse"; box.setAttribute("role", "alert");
        box.innerHTML = `<p>${escapeHtml(err.message)}</p><div><button class="btn danger sm" type="button" data-act="force">Remove anyway</button><button class="btn sm" type="button" data-act="keep">Keep the panel</button></div>`;
        card.appendChild(box);
        box.querySelector('[data-act="keep"]').onclick = () => box.remove();
        box.querySelector('[data-act="force"]').onclick = async (e) => {
          e.target.disabled = true;
          try { await api("DELETE", "/panels/" + p.id + "?force=true"); loadPanels(); toast("Panel removed. Its message is still in Discord, so delete it there."); }
          catch (err2) { e.target.disabled = false; toast(err2.message, "bad"); }
        };
      }
    });
    box.appendChild(card);
  });
}
function typeIcon(t) { return icon({ now_playing: "play", storage: "drive", server_status: "activity", announcement: "message", custom: "star" }[t] || "star"); }
function prettyType(t) { return { now_playing: "Now Playing", storage: "Storage", server_status: "Server Status", announcement: "Announcement", custom: "Custom" }[t] || t; }

let editingPanelId = null;
async function openPanelModal(panel) {
  editingPanelId = panel ? panel.id : null;
  $("#panel-modal-title").textContent = panel ? "Edit panel" : "New panel";
  if (!channels.length) { try { channels = await api("GET", "/channels"); } catch (e) {} }
  if (!templates.length) { try { templates = await api("GET", "/templates"); } catch (e) {} }
  const chSel = $("#pm-channel");
  chSel.innerHTML = channels.length ? "" : '<option value="">The bot is offline, so there are no channels</option>';
  channels.forEach((c) => { const o = document.createElement("option"); o.value = c.id; o.textContent = `${c.name} — ${c.guild}`; chSel.appendChild(o); });
  const type = panel ? panel.type : "now_playing";
  $("#pm-type").value = type;
  fillModalTemplates(type, panel && panel.template_id);
  $("#pm-type").onchange = () => fillModalTemplates($("#pm-type").value, null);

  $("#pm-name").value = panel ? panel.name : "";
  $("#pm-channel").value = panel ? panel.channel_id : (channels[0] && channels[0].id) || "";
  $("#pm-interval").value = panel ? panel.interval : 30;
  $("#pm-enabled").checked = panel ? panel.enabled : true;
  $("#panel-modal").classList.remove("hidden");
}
function fillModalTemplates(type, selected) {
  const tSel = $("#pm-template");
  tSel.innerHTML = '<option value="">Built-in default</option>';
  templates.filter((t) => t.type === type).forEach((t) => { const o = document.createElement("option"); o.value = t.id; o.textContent = t.name; tSel.appendChild(o); });
  tSel.value = selected || "";
}
function closePanelModal() { $("#panel-modal").classList.add("hidden"); }
async function savePanel() {
  const body = {
    name: $("#pm-name").value.trim() || prettyType($("#pm-type").value),
    type: $("#pm-type").value,
    channel_id: $("#pm-channel").value,
    template_id: $("#pm-template").value ? parseInt($("#pm-template").value, 10) : null,
    interval: parseInt($("#pm-interval").value || "30", 10),
    enabled: $("#pm-enabled").checked,
  };
  if (!body.channel_id) { toast("Pick a channel (bring the bot online first).", "bad"); return; }
  try {
    if (editingPanelId) await api("PUT", "/panels/" + editingPanelId, body);
    else await api("POST", "/panels", body);
    closePanelModal(); loadPanels(); toast("Panel saved ✓");
  } catch (e) { toast("Save failed: " + e.message, "bad"); }
}

/* ----------------------------------------------------------------- live */
function hfBar(pct) {
  const p = Math.max(0, Math.min(100, pct || 0));
  return `<div class="hf-bar"><span style="width:${p}%"></span></div>`;
}
function tag(txt) { return txt && String(txt).trim() ? `<span class="tag">${escapeHtml(txt)}</span>` : ""; }

async function loadLive() {
  const box = $("#live-content");
  box.innerHTML = SKELETON;
  let s;
  try { s = await api("GET", "/status"); } catch (e) { box.innerHTML = `<p class="muted bad">Error: ${escapeHtml(e.message)}</p>`; return; }
  const parts = [];
  const d = s.diagnostics || {};
  if (d.jellyfin_error) {
    parts.push(`<div class="banner bad">Jellyfin API error: ${escapeHtml(d.jellyfin_error)}<br>
      <span class="muted">Set a valid key in <b>Settings</b> (env changes don't override the saved key). Sessions & library stay empty until this clears.</span></div>`);
  } else if (!d.has_public_url) {
    parts.push('<div class="banner warn">ℹ No public Jellyfin URL set — data works, but Discord posters & deep links won\'t. Add it in Settings.</div>');
  }
  parts.push(`<div class="card"><div class="card-h">${s.server.status_icon} ${escapeHtml(s.server.name)}</div>
    <div class="stat-row">
      <div class="stat"><b>${s.server.stream_count}</b><span>active streams</span></div>
      <div class="stat"><b>${s.server.active_users}</b><span>watching</span></div>
      <div class="stat"><b>${s.library.movies}</b><span>movies</span></div>
      <div class="stat"><b>${s.library.series}</b><span>series</span></div>
      <div class="stat"><b>${s.library.episodes}</b><span>episodes</span></div>
    </div>
    <div class="meta">Jellyfin v${escapeHtml(String(s.server.version))} · Bot ${s.bot.ready ? "● " + escapeHtml(String(s.bot.user)) : "○ offline"} · ${s.bot.guilds} guild(s)</div></div>`);

  parts.push(`<div class="card"><div class="card-h">${icon("drive")} Storage</div>`);
  (s.storage.paths || []).forEach((p) => {
    if (!p.available) { parts.push(`<div class="storage-row"><b>${escapeHtml(p.label)}</b> <span class="muted">— unavailable (${escapeHtml(p.error || "")})</span></div>`); return; }
    parts.push(`<div class="storage-row"><div class="sr-head"><b>${escapeHtml(p.label)}</b><span class="muted">${p.free_h} free of ${p.total_h}</span></div>
      ${hfBar(p.percent)}<div class="sr-pct">${p.percent}% used</div></div>`);
  });
  parts.push("</div>");

  parts.push(`<div class="card"><div class="card-h">${icon("play")} Now Playing</div>`);
  if (!s.sessions.length) parts.push('<p class="muted">Nothing playing right now.</p>');
  s.sessions.forEach((n) => {
    parts.push(`<div class="np-card">
      ${n.poster ? `<div class="np-poster"><img loading="lazy" decoding="async" src="${escapeHtml(n.poster)}" onerror="this.style.display='none'"></div>` : '<div class="np-poster empty"></div>'}
      <div class="np-body">
        <div class="np-head">
          <div class="np-title">${n.state_icon} ${escapeHtml(n.display_title)}</div>
          <div class="np-user">${escapeHtml(n.user)}</div>
        </div>
        <div class="np-tags">
          ${tag(n.quality)}${tag(n.video)}${tag(n.audio)}${tag(n.container)}${tag(n.bitrate)}${tag(n.player)}${tag(n.device_ip)}
        </div>
        ${hfBar(n.percent)}
        <div class="np-times"><span>${n.position_h} / ${n.runtime_h}</span><span class="muted">⏳ ${n.remaining_h} left · ends ${escapeHtml(n.ends_at || "—")}</span></div>
      </div></div>`);
  });
  parts.push("</div>");
  box.innerHTML = parts.join("");
}

/* ----------------------------------------------------------- dashboard */
function fmtHours(secs) { const h = (secs || 0) / 3600; return h >= 1 ? h.toFixed(1) + "h" : Math.round((secs || 0) / 60) + "m"; }
function pctOf(pos, run) { return run ? Math.max(0, Math.min(100, Math.round((pos || 0) / run * 100))) : 0; }
function tsAgo(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}
function tile(v, l, ic) { return `<div class="tile">${ic ? `<span class="tile-ic">${icon(ic)}</span>` : ""}<b>${escapeHtml(String(fmtNum(v)))}</b><span>${escapeHtml(l)}</span></div>`; }

function fmtNum(n) { const x = Number(n); return Number.isFinite(x) ? x.toLocaleString() : (n == null ? "0" : String(n)); }
function _reduceMotion() { return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches; }
function countUp(el) {
  const raw = el.textContent.trim();
  const m = raw.match(/^([\d,]*\.?\d+)(.*)$/s);
  if (!m) return;
  const target = parseFloat(m[1].replace(/,/g, ""));
  const suffix = m[2] || "";
  const decimals = (m[1].split(".")[1] || "").length;
  if (!Number.isFinite(target) || target <= 0) return;
  const dur = 750, t0 = performance.now();
  const show = (v) => (decimals ? v.toFixed(decimals) : Math.round(v).toLocaleString()) + suffix;
  el.textContent = show(0);
  const step = (now) => {
    const t = Math.min(1, (now - t0) / dur);
    el.textContent = t < 1 ? show(target * (1 - Math.pow(1 - t, 3))) : raw;
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
function animateCounts(root) {
  if (_reduceMotion()) return;
  (root || document).querySelectorAll(".hstat-b b, .tile b").forEach(countUp);
}
function heroStat(ic, label, value, live, id) {
  return `<div class="hstat${live ? " live" : ""}"><span class="hstat-ic">${icon(ic)}</span><div class="hstat-b"><b${id ? ` id="${id}"` : ""}>${escapeHtml(String(value))}</b><span>${escapeHtml(label)}</span></div></div>`;
}
const WATCH_CARDS = [
  { key: "most_viewed_movies", title: "Most Viewed Movies", metric: "Plays", vkey: "plays", thumb: "poster", icon: "film", link: "item" },
  { key: "most_popular_movies", title: "Most Popular Movies", metric: "Users", vkey: "users", thumb: "poster", icon: "film", link: "item" },
  { key: "most_viewed_series", title: "Most Viewed Series", metric: "Plays", vkey: "plays", thumb: "poster", icon: "tv", link: "item" },
  { key: "most_popular_series", title: "Most Popular Series", metric: "Users", vkey: "users", thumb: "poster", icon: "tv", link: "item" },
  { key: "most_listened_music", title: "Most Listened Music", metric: "Plays", vkey: "plays", thumb: "poster", icon: "music", link: "item" },
  { key: "most_popular_music", title: "Most Popular Music", metric: "Users", vkey: "users", thumb: "poster", icon: "music", link: "item" },
  { key: "most_viewed_libraries", title: "Most Viewed Libraries", metric: "Plays", vkey: "plays", thumb: "icon", icon: "tv", link: "" },
  { key: "most_used_clients", title: "Most Used Clients", metric: "Plays", vkey: "plays", thumb: "icon", icon: "monitor", link: "" },
  { key: "most_active_users", title: "Most Active Users", metric: "Plays", vkey: "plays", thumb: "avatar", icon: "users", link: "user" },
  { key: "streams_by_method", title: "Concurrent Streams", metric: "Streams", vkey: "plays", thumb: "icon", icon: "chart", link: "" },
];
const WATCH_BY_KEY = Object.fromEntries(WATCH_CARDS.map((c) => [c.key, c]));
function homeVisibleCards() {
  const lay = window._homeLayout || { order: WATCH_CARDS.map((c) => c.key), hidden: [] };
  const hidden = new Set(lay.hidden || []);
  const order = (lay.order && lay.order.length ? lay.order : WATCH_CARDS.map((c) => c.key)).filter((k) => WATCH_BY_KEY[k]);
  WATCH_CARDS.forEach((c) => { if (!order.includes(c.key)) order.push(c.key); });
  return order.filter((k) => !hidden.has(k));
}
// Home re-visits render the last response at once and refresh behind it,
// instead of a skeleton + full reload every time.
let _dashCache = null, _dashGen = 0;
async function loadDashboard() {
  const box = $("#dash-content");
  const days = window._dashDays || 30;
  const gen = ++_dashGen;
  const cached = !!(_dashCache && String(_dashCache.days) === String(days));
  if (cached) renderDashboard(_dashCache.d, days, false);
  else box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/dashboard?days=" + days); }
  catch (e) { if (gen === _dashGen && !cached) box.innerHTML = `<p class="muted bad">Error: ${escapeHtml(e.message)}</p>`; return; }
  if (gen !== _dashGen) return;  // window changed meanwhile
  _dashCache = { days, d };
  renderDashboard(d, days, !cached);
}
// Home is the Mix layout, drawn by mix.js (hero, pulse strip, two columns, statistics).
function renderDashboard(d, days, fresh) { mxRenderHome(d, days, fresh); }
async function loadHomeSeerr(libraryOverview) {
  const box = $("#home-extra");
  if (!box) return;
  let d = null;
  try { d = await api("GET", "/seerr/overview"); } catch (e) {}
  const reqs = (d && d.requests) || [];
  if (!d || !d.configured || !d.connected || !reqs.length) {
    const lo = libraryOverview || {};
    box.innerHTML = '<h2 class="sec">Library Overview</h2><div class="watch-grid">'
      + loCard("Movie Libraries", "Movies", lo.movie_libs, "movie")
      + loCard("Show Libraries", "Series / Seasons / Episodes", lo.show_libs, "show") + '</div>';
    if (!window._homeExtraHTML) animateCounts(box);
    window._homeExtraHTML = box.innerHTML;
    return;
  }
  window.__seerrBase = d.base_url || window.__seerrBase || "";
  const pending = reqs.filter((r) => Number(r.status) === 1).length;
  const top = reqs.slice(0, 12);
  box.innerHTML = `<div class="row between sec-head"><h2 class="sec" style="margin:0">Seerr Requests${pending ? ` <span class="seerr-pending-pill">${pending} pending</span>` : ""}</h2><button class="btn sm" id="home-seerr-open">${icon("chevron")} Manage</button></div><div class="spc-row">${top.map((r) => seerrPosterCard(r, false)).join("")}</div>`;
  bindSeerrCards(box, top);
  window._homeExtraHTML = box.innerHTML;
  const openBtn = $("#home-seerr-open");
  if (openBtn) openBtn.onclick = () => { const nav = document.querySelector('.side-item[data-view="seerr"]'); if (nav) nav.click(); };
}
let _custOrder = [], _custHidden = new Set(), _custDragKey = null;
function openHomeCustomize() {
  const lay = window._homeLayout || { order: WATCH_CARDS.map((c) => c.key), hidden: [] };
  _custOrder = (lay.order && lay.order.length ? lay.order.slice() : WATCH_CARDS.map((c) => c.key)).filter((k) => WATCH_BY_KEY[k]);
  WATCH_CARDS.forEach((c) => { if (!_custOrder.includes(c.key)) _custOrder.push(c.key); });
  _custHidden = new Set(lay.hidden || []);
  renderCustList();
  $("#home-cust-modal").classList.remove("hidden");
}
function renderCustList() {
  const box = $("#home-cust-list");
  box.innerHTML = _custOrder.map((k, i) => {
    const c = WATCH_BY_KEY[k]; if (!c) return "";
    const on = !_custHidden.has(k);
    return `<div class="cust-row${on ? "" : " off"}" draggable="true" data-key="${k}">
      <span class="cust-drag" title="Drag to reorder">⠿</span>
      <span class="cust-ico">${icon(c.icon)}</span>
      <span class="cust-name">${escapeHtml(c.title)}</span>
      <button class="btn sm cust-mv" data-up="${k}"${i === 0 ? " disabled" : ""}>↑</button>
      <button class="btn sm cust-mv" data-down="${k}"${i === _custOrder.length - 1 ? " disabled" : ""}>↓</button>
      <label class="switch"><input type="checkbox" data-vis="${k}"${on ? " checked" : ""}><span class="slider"></span></label>
    </div>`;
  }).join("");
  box.querySelectorAll("[data-up]").forEach((b) => (b.onclick = () => custMove(b.dataset.up, -1)));
  box.querySelectorAll("[data-down]").forEach((b) => (b.onclick = () => custMove(b.dataset.down, 1)));
  box.querySelectorAll("[data-vis]").forEach((cb) => (cb.onchange = () => {
    if (cb.checked) _custHidden.delete(cb.dataset.vis); else _custHidden.add(cb.dataset.vis);
    cb.closest(".cust-row").classList.toggle("off", !cb.checked);
  }));
  box.querySelectorAll(".cust-row").forEach((row) => {
    row.addEventListener("dragstart", () => { _custDragKey = row.dataset.key; row.classList.add("dragging"); });
    row.addEventListener("dragend", () => row.classList.remove("dragging"));
    row.addEventListener("dragover", (e) => e.preventDefault());
    row.addEventListener("drop", (e) => { e.preventDefault(); custReorder(_custDragKey, row.dataset.key); });
  });
}
function custMove(key, dir) {
  const i = _custOrder.indexOf(key), j = i + dir;
  if (i < 0 || j < 0 || j >= _custOrder.length) return;
  _custOrder.splice(i, 1); _custOrder.splice(j, 0, key); renderCustList();
}
function custReorder(from, to) {
  if (!from || from === to) return;
  const fi = _custOrder.indexOf(from), ti = _custOrder.indexOf(to);
  if (fi < 0 || ti < 0) return;
  _custOrder.splice(fi, 1); _custOrder.splice(ti, 0, from); renderCustList();
}
async function saveHomeCustomize() {
  try {
    const r = await api("POST", "/home/layout", { order: _custOrder, hidden: [..._custHidden] });
    window._homeLayout = r; $("#home-cust-modal").classList.add("hidden"); toast("Home layout saved"); loadDashboard();
  } catch (e) { toast(e.message, "bad"); }
}
function wcard(title, metric, items, vkey, thumbKind, iconName, linkKind) {
  items = items || [];
  const top = items[0] || {};
  const art = thumbKind === "poster" && top.image ? `<img loading="lazy" decoding="async" class="wc-art" src="${escapeHtml(top.image)}" onerror="this.remove()">` : "";
  let thumb;
  if (thumbKind === "poster" && top.image) thumb = `<img loading="lazy" decoding="async" class="wc-thumb" src="${escapeHtml(top.image)}" onerror="this.style.visibility='hidden'">`;
  else if (thumbKind === "avatar" && top.avatar) thumb = `<img loading="lazy" decoding="async" class="wc-thumb rnd" src="${escapeHtml(top.avatar)}" onerror="this.remove()">`;
  else thumb = `<div class="wc-ico">${icon(iconName || "trophy")}</div>`;
  const rows = items.length
    ? items.map((it, i) => {
        const t = it.title || it.name || it.user_name || "?";
        const v = it[vkey];
        let attr = ' class="wr"';
        if (linkKind === "item" && it.item_id) attr = ` class="wr link" data-open-kind="item" data-open-id="${escapeHtml(it.item_id)}" data-open-name="${escapeHtml(String(t))}"`;
        else if (linkKind === "user" && it.user_id) attr = ` class="wr link" data-open-kind="user" data-open-id="${escapeHtml(it.user_id)}" data-open-name="${escapeHtml(String(t))}"`;
        return `<div${attr}><span class="wn">${i + 1}</span><span class="wt2">${escapeHtml(String(t))}</span><span class="wv">${v != null ? fmtNum(v) : "—"}</span></div>`;
      }).join("")
    : '<p class="muted">No data yet.</p>';
  return `<div class="wcard">${art}<div class="wc-inner"><div class="wc-side">${thumb}</div><div class="wc-main"><div class="wh"><span class="wt">${escapeHtml(title)}</span><span class="wm">${escapeHtml(metric)}</span></div><div class="wc-list">${rows}</div></div></div></div>`;
}
function loCard(title, metric, items, kind) {
  items = items || [];
  const rows = items.length
    ? items.map((it, i) => { const v = kind === "movie" ? it.count : `${it.series} / ${it.seasons} / ${it.episodes}`; return `<div class="wr link" data-open-kind="library" data-open-id="${escapeHtml(it.name || "")}"><span class="wn">${i + 1}</span><span class="wt2">${escapeHtml(it.name || "?")}</span><span class="wv">${escapeHtml(String(v))}</span></div>`; }).join("")
    : '<p class="muted">Run a sync on the Libraries page.</p>';
  return `<div class="wcard"><div class="wc-inner"><div class="wc-side"><div class="wc-ico">${icon(kind === "movie" ? "film" : "tv")}</div></div><div class="wc-main"><div class="wh"><span class="wt">${escapeHtml(title)}</span><span class="wm">${escapeHtml(metric)}</span></div><div class="wc-list">${rows}</div></div></div></div>`;
}
function sessionCard(n) {
  const video = `${n.play_method || "Direct"} (${n.video || ""}) ${n.bitrate || ""}`.trim();
  const audio = `${n.play_method || "Direct"} (${n.audio || ""})`.trim();
  const row = (k, v) => (v ? `<tr><td>${k}</td><td>${escapeHtml(String(v))}</td></tr>` : "");
  const openA = n.id ? ` data-open-kind="item" data-open-id="${escapeHtml(n.id)}" data-open-name="${escapeHtml(n.display_title || n.title || "")}"` : "";
  return `<div class="sess-card" data-sk="${escapeHtml(_sessKey(n))}">
    <div class="sess-top">
      ${n.poster ? `<img class="sess-poster${n.id ? " link" : ""}" src="${escapeHtml(n.poster)}" onerror="this.style.visibility='hidden'"${openA}>` : '<div class="sess-poster"></div>'}
      <div class="sess-info"><table class="sess-tbl">
        ${row("Device", n.device)}${row("Client", n.client)}${row("Container", n.container)}
        ${row("Video", video)}${row("Audio", audio)}${n.device_ip ? `<tr><td>IP Address</td><td><span class="link ip-link" data-open-kind="ip" data-open-id="${escapeHtml(n.device_ip)}">${escapeHtml(n.device_ip)}</span></td></tr>` : ""}${n.ends_at ? `<tr><td>Ends</td><td class="sess-ends">${escapeHtml(String(n.ends_at))}</td></tr>` : ""}
      </table><div class="sess-time">${escapeHtml(n.position_h || "")} / ${escapeHtml(n.runtime_h || "")}</div></div>
    </div>
    <div class="sess-bar"><span style="width:${n.percent || 0}%"></span></div>
    <div class="sess-foot"><span class="sf-title${n.id ? " link" : ""}"${openA}><span class="sf-state">${icon(n.is_paused ? "pause" : "play")}</span>${escapeHtml(n.display_title || "")}${n.se && !String(n.display_title || "").includes(n.se) ? ' <span class="muted">· ' + escapeHtml(n.se) + "</span>" : ""}</span><span class="sf-user">${escapeHtml(n.user || "")}</span></div>
  </div>`;
}
function recentRow(items) {
  if (!items || !items.length) return '<p class="muted">Nothing recently added.</p>';
  return '<div class="recent-row">' + items.map((it) => `<div class="rcard link" data-open-kind="item" data-open-id="${escapeHtml(it.id || "")}" data-open-name="${escapeHtml(it.name || "")}">${it.poster ? `<img loading="lazy" decoding="async" src="${escapeHtml(it.poster)}" onerror="this.style.visibility='hidden'">` : '<div class="rimg"></div>'}<div class="rdate">${escapeHtml(fmtDate(it.added))}</div><div class="rtitle">${escapeHtml(it.name || "")}</div><div class="rsub">${it.year || ""}${it.type ? " · " + escapeHtml(it.type) : ""}</div></div>`).join("") + "</div>";
}

/* ---- Libraries / Users / Activity / Statistics pages ---- */
function libIcon(t) { return icon({ movies: "film", tvshows: "tv", music: "music", musicvideos: "film", homevideos: "film", boxsets: "layers", books: "film" }[t] || "folder"); }
function humanBytes(n) { n = Number(n) || 0; const u = ["B", "KB", "MB", "GB", "TB", "PB"]; let i = 0; while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; } return (i < 2 ? n.toFixed(0) : n.toFixed(2)) + " " + u[i]; }
function fmtLong(secs) { secs = Math.round(Number(secs) || 0); const d = Math.floor(secs / 86400), h = Math.floor((secs % 86400) / 3600), m = Math.floor((secs % 3600) / 60); if (d) return `${d}d ${h}h`; if (h) return `${h}h ${m}m`; return `${m}m`; }
async function trackToggle(cb, path, extra, label) {
  const tracked = cb.checked;
  cb.disabled = true;
  try {
    await api("POST", path, Object.assign({ tracked }, extra));
    toast(tracked ? "Now tracking " + label : "Stopped tracking " + label);
  } catch (e) {
    cb.checked = !tracked;
    toast(e.message, "bad");
  } finally {
    cb.disabled = false;
  }
}
async function loadLibraries() {
  const box = $("#lib-content");
  box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/libraries"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const libs = d.libraries || [], c = d.counts || {}, stg = d.storage || {}, p = [];
  const status = d.syncing ? "syncing…" : (d.synced_at ? "sizes synced " + tsAgo(d.synced_at) : (d.quick ? "sizes not synced yet — click Sync" : "never synced"));
  p.push(`<div class="row between"><span class="muted">${status}</span><button class="btn" id="lib-sync"${d.syncing ? " disabled" : ""}>${icon("refresh")} Sync now</button></div>`);
  p.push(`<div class="dash-tiles">${tile(c.movies || 0, "movies")} ${tile(c.series || 0, "series")} ${tile(c.episodes || 0, "episodes")} ${tile(c.songs || 0, "songs")} ${tile(stg.total_h || "—", "total disk")} ${tile(stg.free_h || "—", "free")}</div>`);
  if (!libs.length) { p.push('<p class="muted">No libraries — check the Jellyfin API key in Settings.</p>'); }
  else {
    p.push('<div class="lib-cards">');
    libs.forEach((l) => {
      const rows = [["Type", l.type || "mixed"]];
      if (l.runtime !== undefined) rows.push(["Total Time", fmtLong((l.runtime || 0) / 1e7)]);
      if (l.files !== undefined) rows.push(["Total Files", l.files]);
      else if (l.count !== undefined) rows.push(["Items", l.count]);
      if (l.size !== undefined) rows.push(["Library Size", humanBytes(l.size)]);
      rows.push(["Total Plays", l.plays || 0]);
      rows.push(["Total Playback", fmtHours(l.secs || 0)]);
      rows.push(["Last Played", l.last_played || "N/A"]);
      rows.push(["Last Activity", l.last_activity ? tsAgo(l.last_activity) : "Never"]);
      if (l.series) rows.push(["Series", l.series]);
      if (l.seasons) rows.push(["Seasons", l.seasons]);
      if (l.episodes) rows.push(["Episodes", l.episodes]);
      const tr = rows.map(([k, v]) => `<tr><td>${k}</td><td>${escapeHtml(String(v))}</td></tr>`).join("");
      const art = l.image
        ? `<div class="lib-art" style="background-image:url('${escapeHtml(l.image)}')"><div class="lib-scrim"></div><div class="lib-art-title">${escapeHtml(l.name || "?")}</div></div>`
        : `<div class="lib-art noimg"><div class="lib-scrim"></div><div class="lib-art-title">${libIcon(l.type)} ${escapeHtml(l.name || "?")}</div></div>`;
      const trk = `<div class="track-toggle" onclick="event.stopPropagation()"><span class="muted">Tracking</span><label class="switch"><input type="checkbox" data-track-lib="${escapeHtml(l.name || "")}"${l.tracked !== false ? " checked" : ""}><span class="slider"></span></label></div>`;
      p.push(`<div class="card lib-card link" data-open-kind="library" data-open-id="${escapeHtml(l.name || "")}">${art}<div class="lib-body"><table class="tbl kv">${tr}</table>${trk}</div></div>`);
    });
    p.push('</div>');
  }
  box.innerHTML = p.join("");
  animateCounts(box);
  $$("[data-track-lib]").forEach((cb) => (cb.onchange = () => trackToggle(cb, "/tracking/library", { name: cb.dataset.trackLib }, cb.dataset.trackLib)));
  if ($("#lib-sync")) $("#lib-sync").onclick = async () => {
    try { await api("POST", "/libraries/sync"); toast("Sync started — this can take a minute; refresh to see results."); setTimeout(loadLibraries, 500); }
    catch (e) { toast(e.message, "bad"); }
  };
}
let _usersData = [];
async function loadUsers() {
  const days = ($("#users-days") && $("#users-days").value) || 30;
  const box = $("#users-content");
  box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/users?days=" + days); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  _usersData = d.users || [];
  renderUsersGrid();
}
function renderUsersGrid() {
  const box = $("#users-content");
  if (!box) return;
  if (!_usersData.length) { box.innerHTML = emptyState("users", "No user activity yet — it fills in as people watch."); return; }
  const q = ($("#users-q") && $("#users-q").value.trim().toLowerCase()) || "";
  const us = q ? _usersData.filter((u) => (u.user_name || "").toLowerCase().includes(q)) : _usersData;
  if (!us.length) { box.innerHTML = emptyState("users", "No users match your search."); return; }
  const cards = us.map((u) => {
    const initial = escapeHtml((u.user_name || "?").slice(0, 1).toUpperCase());
    const img = u.avatar ? `<img loading="lazy" decoding="async" class="user-av" src="${escapeHtml(u.avatar)}" onerror="this.remove()">` : "";
    return `<div class="user-card link" data-open-kind="user" data-open-id="${escapeHtml(u.user_id || "")}" data-open-name="${escapeHtml(u.user_name || "")}">
      <div class="user-av-wrap"><div class="user-av ph">${initial}</div>${img}${u.is_active ? '<span class="user-live"></span>' : ""}</div>
      <div class="user-name">${escapeHtml(u.user_name || "?")}</div>
      <div class="user-stats"><span><b>${fmtNum(u.plays)}</b> plays</span><span><b>${fmtHours(u.secs)}</b></span></div>
      <div class="user-seen muted">${u.is_active ? "watching now" : (u.last_seen ? "seen " + tsAgo(u.last_seen) : "no activity yet")}</div>
      ${u.user_id ? `<div class="track-toggle center" onclick="event.stopPropagation()"><span class="muted">Tracking</span><label class="switch"><input type="checkbox" data-track-user="${escapeHtml(u.user_id)}"${u.tracked !== false ? " checked" : ""}><span class="slider"></span></label></div>` : ""}
    </div>`;
  }).join("");
  box.innerHTML = `<div class="user-grid">${cards}</div>`;
  $$("[data-track-user]").forEach((cb) => (cb.onchange = () => trackToggle(cb, "/tracking/user", { user_id: cb.dataset.trackUser }, _usersData.find((u) => u.user_id === cb.dataset.trackUser)?.user_name || "user")));
}
let actPage = 1;
let actMode = "table";
function reloadActivity() { return actMode === "timeline" ? loadTimeline() : loadActivity(); }
let HOUR12 = false;
function fmtDate(iso) { if (!iso) return ""; try { return new Date(iso).toLocaleString([], { hour12: HOUR12 }); } catch (e) { return iso; } }
async function loadActivity() {
  const q = ($("#act-q") && $("#act-q").value.trim()) || "", type = ($("#act-type") && $("#act-type").value) || "", limit = ($("#act-limit") && $("#act-limit").value) || 10;
  const box = $("#act-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", `/activity?page=${actPage}&limit=${limit}&q=${encodeURIComponent(q)}&type=${encodeURIComponent(type)}`); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  if ($("#act-sub")) $("#act-sub").textContent = d.total ? `${fmtNum(d.total)} play${d.total === 1 ? "" : "s"} recorded${q ? ` matching "${q}"` : ""}, newest first.` : "Every play Marquee has recorded, newest first.";
  // Grouped like a media app: who is watching now, then each day.
  let lastGroup = "";
  const body = (d.rows || []).map((r, i) => {
    const per = pctOf(r.position_ticks, r.runtime_ticks);
    const tr = r.play_method === "Transcode";
    const group = r.active ? "Watching now" : dayLabel(r.started_at);
    let head = "";
    if (group !== lastGroup) {
      const n = (d.rows || []).filter((x) => (x.active ? "Watching now" : dayLabel(x.started_at)) === group).length;
      head = `<div class="act-grp">${r.active ? '<i class="act-live"></i>' : ""}${escapeHtml(group)} <em>${n}</em></div>`;
      lastGroup = group;
    }
    // Episodes read "Show" over "S2 E4 · Episode name"; everything else over its type.
    const shown = String(r.display_title || r.item_name || "?");
    const cut = shown.indexOf(" · ");
    const ep = r.item_type === "Episode" && (r.series_name || cut > 0);
    const title = ep ? (r.series_name || shown.slice(0, cut)) : shown;
    const sub = ep ? (r.series_name && shown.startsWith(r.series_name + " · ") ? shown.slice(r.series_name.length + 3) : cut > 0 ? shown.slice(cut + 3) : "Episode")
      : (r.item_type === "Audio" ? "Music" : r.item_type || "");
    const who = r.user_name || "?";
    const color = typeof mxColor === "function" ? mxColor(who) : "var(--series-1)";
    const state = r.active ? (per ? per + "% · watching" : "watching") : per >= 90 ? "finished · " + fmtHours(r.played_seconds) : (per ? per + "% · " : "") + fmtHours(r.played_seconds);
    const when = r.active ? "now" : clockTime(r.started_at);
    const row = `${head}<div class="act-row${r.active ? " live" : ""}" data-exp="${i}" tabindex="0" role="button" aria-expanded="false">
      ${r.poster ? `<img class="act-art" loading="lazy" decoding="async" src="${escapeHtml(r.poster)}" alt="" onerror="this.style.visibility='hidden'">` : '<span class="act-art"></span>'}
      <span class="act-ttl"><b>${escapeHtml(title)}</b><small>${escapeHtml(sub || "")}</small></span>
      <span class="act-who"><i style="background:${color}">${escapeHtml((who.trim()[0] || "?").toUpperCase())}</i>${escapeHtml(who)}</span>
      <span class="act-dev">${escapeHtml([r.client, r.device].filter(Boolean).join(" · ") || "—")}</span>
      <span class="act-opt"><span class="mq-chip mq-chip--dot ${tr ? "mq-chip--warn" : "mq-chip--ok"}">${tr ? "Transcode" : escapeHtml(r.play_method === "DirectStream" ? "Direct stream" : "Direct play")}</span></span>
      <span class="act-pr"><span class="act-trk"><i style="width:${Math.min(100, per || 0)}%"></i></span>${escapeHtml(state)}</span>
      <span class="act-when">${escapeHtml(when)}</span></div>`;
    const det = `<div class="act-det hidden" data-det="${i}"><div class="det-grid">
      <div><span>Progress</span>${per}% · ${fmtHours((r.position_ticks || 0) / 1e7)} / ${fmtHours((r.runtime_ticks || 0) / 1e7)}</div>
      <div><span>Total playback</span>${fmtHours(r.played_seconds)}</div>
      <div><span>Client</span>${escapeHtml(r.client || "—")}</div>
      <div><span>Device</span>${escapeHtml(r.device || "—")}</div>
      <div><span>IP address</span>${r.device_ip ? `<span class="link ip-link" data-open-kind="ip" data-open-id="${escapeHtml(r.device_ip)}">${escapeHtml(r.device_ip)}</span>` : "—"}</div>
      <div><span>Method</span>${escapeHtml(r.play_method || "Direct")}</div>
      <div><span>Started</span>${escapeHtml(fmtDate(r.started_at))}</div>
    </div>
    <div class="det-actions">${r.item_id ? `<button class="btn sm" data-open-kind="item" data-open-id="${escapeHtml(r.item_id)}" data-open-name="${escapeHtml(r.display_title || "")}">View item</button>` : ""}<button class="btn sm danger" data-del-pb="${r.id}">Delete record</button></div>
    </div>`;
    return row + det;
  }).join("");
  box.innerHTML = `<div class="act-list">${body || '<p class="muted act-empty">No plays recorded yet. They appear here a second or two after someone presses play.</p>'}</div>`;
  $$(".act-row").forEach((row) => {
    const toggle = () => {
      const det = $(`.act-det[data-det="${row.dataset.exp}"]`);
      if (!det) return;
      det.classList.toggle("hidden");
      row.classList.toggle("open");
      row.setAttribute("aria-expanded", row.classList.contains("open") ? "true" : "false");
    };
    row.onclick = toggle;
    row.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } };
  });
  $$("[data-del-pb]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    if (!confirm("Delete this playback record? This can't be undone.")) return;
    try { await api("DELETE", "/activity/" + b.dataset.delPb); toast("Record deleted"); loadActivity(); }
    catch (err) { toast(err.message, "bad"); }
  }));
  $("#act-pager").innerHTML = `<span class="muted">${d.total} plays</span><span>Page ${d.page} / ${d.pages} ${d.page > 1 ? '<button class="btn" id="act-prev">‹ Prev</button>' : ""} ${d.page < d.pages ? '<button class="btn" id="act-next">Next ›</button>' : ""}</span>`;
  if ($("#act-prev")) $("#act-prev").onclick = () => { actPage--; loadActivity(); };
  if ($("#act-next")) $("#act-next").onclick = () => { actPage++; loadActivity(); };
}
function dayLabel(iso) {
  try {
    const d = new Date(iso), now = new Date();
    const same = (a, b) => a.toDateString() === b.toDateString();
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (same(d, now)) return "Today";
    if (same(d, y)) return "Yesterday";
    return d.toLocaleDateString([], { weekday: "long", year: "numeric", month: "short", day: "numeric" });
  } catch (e) { return iso; }
}
function clockTime(iso) { try { return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: HOUR12 }); } catch (e) { return ""; } }
async function loadTimeline() {
  const q = ($("#act-q") && $("#act-q").value.trim()) || "", type = ($("#act-type") && $("#act-type").value) || "", limit = ($("#act-limit") && $("#act-limit").value) || 25;
  const box = $("#act-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", `/activity?page=${actPage}&limit=${limit}&q=${encodeURIComponent(q)}&type=${encodeURIComponent(type)}`); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  const rows = d.rows || [];
  if (!rows.length) { box.innerHTML = '<p class="muted">No activity recorded yet.</p>'; $("#act-pager").innerHTML = ""; return; }
  const groups = [];
  let cur = null;
  rows.forEach((r) => {
    const key = (r.started_at || "").slice(0, 10);
    if (!cur || cur.key !== key) { cur = { key, day: dayLabel(r.started_at), items: [] }; groups.push(cur); }
    cur.items.push(r);
  });
  box.innerHTML = '<div class="timeline">' + groups.map((g) => `
    <div class="tl-day"><h3 class="tl-date">${escapeHtml(g.day)}</h3><div class="tl-items">${g.items.map((r) => `
      <div class="tl-item${r.item_id ? " link" : ""}"${r.item_id ? ` data-open-kind="item" data-open-id="${escapeHtml(r.item_id)}" data-open-name="${escapeHtml(r.display_title || "")}"` : ""}>
        <span class="tl-time">${escapeHtml(clockTime(r.started_at))}</span>
        <span class="tl-dot"></span>
        ${r.poster ? `<img loading="lazy" decoding="async" class="tl-poster" src="${escapeHtml(r.poster)}" onerror="this.style.visibility='hidden'">` : '<span class="tl-poster ph"></span>'}
        <div class="tl-body"><div class="tl-title">${escapeHtml(r.display_title || "?")}</div>
        <div class="tl-sub muted">${escapeHtml(r.user_name || "?")} · ${escapeHtml(r.client || "")} · ${fmtHours(r.played_seconds)}</div></div>
      </div>`).join("")}</div></div>`).join("") + "</div>";
  $("#act-pager").innerHTML = `<span class="muted">${d.total} plays</span><span>Page ${d.page} / ${d.pages} ${d.page > 1 ? '<button class="btn" id="act-prev">‹ Prev</button>' : ""} ${d.page < d.pages ? '<button class="btn" id="act-next">Next ›</button>' : ""}</span>`;
  if ($("#act-prev")) $("#act-prev").onclick = () => { actPage--; loadTimeline(); };
  if ($("#act-next")) $("#act-next").onclick = () => { actPage++; loadTimeline(); };
}

/* ---- detail (drill-in) pages: user / library / item ---- */
let _detailBack = "dashboard";
function openDetail(kind, id, name) {
  if (!id) return;
  const active = document.querySelector(".side-item.active");
  if (active) _detailBack = active.dataset.view;
  $$(".side-item").forEach((x) => x.classList.remove("active"));
  $("#discord-subtabs").classList.add("hidden");
  showView("detail");
  window.scrollTo(0, 0);
  const scroller = document.querySelector(".content");
  if (scroller) scroller.scrollTop = 0;  // on a desktop the page area scrolls, not the window
  if (kind === "user") loadUserDetail(id, name);
  else if (kind === "library") loadLibraryDetail(id);
  else if (kind === "item") loadItemDetail(id, name);
  else if (kind === "ip") loadIpDetail(id);
}
function bindBack() {
  const b = $("#dt-back");
  if (!b) return;
  b.onclick = () => {
    const item = document.querySelector(`.side-item[data-view="${_detailBack}"]`) || document.querySelector('.side-item[data-view="dashboard"]');
    if (item) item.click();
  };
}
function detailHead(title, sub, imgHtml) {
  return `<div class="dt-head"><button class="btn dt-back" id="dt-back">${icon("back")} Back</button>${imgHtml || ""}<div class="dt-titles"><h2>${escapeHtml(title)}</h2>${sub ? `<div class="dt-sub muted">${escapeHtml(sub)}</div>` : ""}</div></div>`;
}
function heroHeader(o) {
  o = o || {};
  const bd = o.backdrop ? `<div class="dt-bd" style="background-image:url('${escapeHtml(o.backdrop)}')"></div>` : "";
  let media = "";
  if (o.poster) media = `<img loading="lazy" decoding="async" class="dt-poster" src="${escapeHtml(o.poster)}" onerror="this.remove()">`;
  else if ("avatar" in o) media = o.avatar ? `<img loading="lazy" decoding="async" class="dt-avatar" src="${escapeHtml(o.avatar)}" onerror="this.remove()">` : `<div class="dt-avatar ph">${o.icon || icon("users")}</div>`;
  else if (o.icon) media = `<div class="dt-avatar ph">${o.icon}</div>`;
  return `<div class="dt-hero${o.backdrop ? " has-bd" : ""}">${bd}<div class="dt-hero-scrim"></div>` +
    `<button class="btn dt-back" id="dt-back">${icon("back")} Back</button>` +
    `<div class="dt-hero-inner">${media}<div class="dt-titles"><h2>${escapeHtml(o.title || "")}</h2>` +
    `${o.sub ? `<div class="dt-sub">${escapeHtml(o.sub)}</div>` : ""}` +
    `${o.overview ? `<p class="dt-overview">${escapeHtml(o.overview)}</p>` : ""}</div></div></div>`;
}
function emptyState(iconName, text) {
  return `<div class="empty"><span class="empty-ic">${icon(iconName)}</span><span>${escapeHtml(text)}</span></div>`;
}
function dtRankList(items, opts) {
  opts = opts || {};
  if (!items || !items.length) return '<p class="muted">No data.</p>';
  return '<div class="wc-list">' + items.map((it, i) => {
    const t = it.title || it.name || "?";
    const v = opts.dur ? fmtHours(it.secs) : it.plays + "×";
    const attr = opts.itemLink && it.item_id
      ? ` class="wr link" data-open-kind="item" data-open-id="${escapeHtml(it.item_id)}" data-open-name="${escapeHtml(String(t))}"`
      : ' class="wr"';
    return `<div${attr}><span class="wn">${i + 1}</span><span class="wt2">${escapeHtml(String(t))}</span><span class="wv">${escapeHtml(String(v))}</span></div>`;
  }).join("") + "</div>";
}
function dtPosterStrip(items) {
  if (!items || !items.length) return emptyState("film", "Nothing here yet.");
  return '<div class="recent-row">' + items.map((it) => {
    const id = it.item_id || it.id || "";
    const title = it.series_name || it.item_name || it.display_title || it.name || it.title || "?";
    const top = it.started_at ? tsAgo(it.started_at) : (it.year || "");
    const sub = it.item_type === "Episode" && it.display_title ? it.display_title : (it.user_name || it.type || it.item_type || "");
    return `<div class="rcard link" data-open-kind="item" data-open-id="${escapeHtml(id)}" data-open-name="${escapeHtml(String(title))}">${it.poster ? `<img loading="lazy" decoding="async" src="${escapeHtml(it.poster)}" onerror="this.style.visibility='hidden'">` : '<div class="rimg"></div>'}<div class="rdate">${escapeHtml(String(top))}</div><div class="rtitle">${escapeHtml(String(title))}</div><div class="rsub">${escapeHtml(String(sub))}</div></div>`;
  }).join("") + "</div>";
}
async function loadIpDetail(ip) {
  const box = $("#detail-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", "/detail/ip?ip=" + encodeURIComponent(ip)); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  const g = d.geo;
  const where = g ? [g.city, g.region, g.country].filter(Boolean).join(", ") : "";
  const sub = d.classification + (where ? " · " + where : "");
  const p = [heroHeader({ title: ip, sub, icon: icon("drive") })];
  if (g && g.lat != null && g.lon != null) {
    p.push(`<p class="muted">Approximate location: ${g.lat.toFixed(3)}, ${g.lon.toFixed(3)} <a href="https://www.openstreetmap.org/?mlat=${g.lat}&mlon=${g.lon}#map=8/${g.lat}/${g.lon}" target="_blank" rel="noopener">view map ↗</a></p>`);
  } else if (d.classification === "Remote") {
    p.push('<p class="muted">Set a MaxMind GeoLite2-City database path in Settings → IP geolocation to resolve city/country.</p>');
  }
  p.push(`<div class="card"><div class="card-h">${icon("users")} Users from this address</div>${dtWatchers(d.users)}</div>`);
  p.push('<h2 class="sec">Recent activity</h2>' + dtPosterStrip((d.recent || []).map((r) => ({ item_id: r.item_id, item_name: r.display_title, item_type: r.item_type, user_name: r.user_name, started_at: r.started_at, poster: r.poster }))));
  box.innerHTML = p.join("");
  bindBack();
}
function dtWatchers(ws) {
  if (!ws || !ws.length) return emptyState("users", "No recorded views yet.");
  return '<div class="wc-list">' + ws.map((w) => `<div class="wr link" data-open-kind="user" data-open-id="${escapeHtml(w.user_id || "")}" data-open-name="${escapeHtml(w.user_name || "")}">${w.avatar ? `<img loading="lazy" decoding="async" class="wr-av" src="${escapeHtml(w.avatar)}" onerror="this.remove()">` : ""}<span class="wt2">${escapeHtml(w.user_name || "?")}</span><span class="wv">${w.plays}× · ${fmtHours(w.secs)}</span></div>`).join("") + "</div>";
}
async function loadUserDetail(id, name) {
  const box = $("#detail-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", "/detail/user?id=" + encodeURIComponent(id)); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  if (!d.found) { box.innerHTML = detailHead(name || "User") + '<p class="muted">No activity recorded for this user.</p>'; bindBack(); return; }
  const o = d.overview;
  const p = [heroHeader({ title: o.user_name || name || "User", sub: "First seen " + fmtDate(o.first_seen), avatar: d.avatar || "", icon: icon("users") })];
  p.push(`<div class="dash-tiles">${tile(o.plays, "plays")}${tile(fmtHours(o.secs), "watch time")}${tile(o.items, "items")}${tile(o.days, "active days")}${tile(tsAgo(o.last_seen), "last seen")}</div>`);
  p.push('<h2 class="sec">Recently Watched</h2>' + dtPosterStrip(d.last_played));
  p.push('<div class="chart-grid" style="margin-top:14px">');
  const bd = {}; (d.library_breakdown || []).forEach((r) => (bd[r.name] = r.plays));
  p.push(`<div class="card"><div class="card-h">${icon("layers")} By library</div>${donut(bd, { sub: "plays" })}</div>`);
  p.push(`<div class="card"><div class="card-h">${icon("trophy")} Most watched</div>${dtRankList(d.top_items, { itemLink: true })}</div>`);
  const ug = {}; (d.genres || []).forEach((r) => (ug[r.name] = r.plays));
  if (Object.keys(ug).length) p.push(`<div class="card"><div class="card-h">${icon("star")} Top genres</div>${donut(ug, { sub: "plays" })}</div>`);
  p.push("</div>");
  box.innerHTML = p.join("");
  bindBack();
}
async function loadLibraryDetail(name) {
  const box = $("#detail-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", "/detail/library?name=" + encodeURIComponent(name)); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  const o = d.overview || {}, meta = d.meta || {};
  const p = [heroHeader({ title: name, sub: meta.type || "Library", backdrop: d.image || "", icon: libIcon(meta.type) })];
  const tiles = [tile(o.plays || 0, "plays"), tile(fmtHours(o.secs || 0), "watch time"), tile(o.users || 0, "viewers")];
  if (meta.files !== undefined) tiles.push(tile(meta.files, "files"));
  if (meta.size !== undefined) tiles.push(tile(humanBytes(meta.size), "size"));
  if (meta.episodes) tiles.push(tile(meta.episodes, "episodes"));
  p.push(`<div class="dash-tiles">${tiles.join("")}</div>`);
  p.push('<h2 class="sec">Last Played</h2>' + dtPosterStrip(d.last_played));
  p.push('<div class="chart-grid" style="margin-top:14px">');
  p.push(`<div class="card"><div class="card-h">${icon("trophy")} Most watched</div>${dtRankList(d.top_items, { itemLink: true })}</div>`);
  const lg = {}; (d.genres || []).forEach((r) => (lg[r.name] = r.plays));
  if (Object.keys(lg).length) p.push(`<div class="card"><div class="card-h">${icon("star")} Top genres</div>${donut(lg, { sub: "plays" })}</div>`);
  p.push("</div>");
  p.push(`<div class="row between" style="margin-top:18px"><h2 class="sec" style="margin:0">Items</h2><input id="li-q" class="li-search" placeholder="Search items…"></div>`);
  p.push('<div id="li-grid"></div><div class="row between" id="li-pager"></div>');
  if ((o.plays || 0) > 0) p.push(`<div class="row" style="margin-top:16px"><button class="btn danger" id="dt-purge-lib">Purge this library's history</button></div>`);
  box.innerHTML = p.join("");
  bindBack();
  if ($("#dt-purge-lib")) $("#dt-purge-lib").onclick = async () => {
    if (!confirm("Delete all recorded playbacks for items in this library? This can't be undone.")) return;
    try { const r = await api("DELETE", "/library/" + encodeURIComponent(name) + "/history"); toast(`Deleted ${r.deleted} record(s)`); loadLibraryDetail(name); }
    catch (e) { toast(e.message, "bad"); }
  };
  _libName = name; _libItemsPage = 1;
  loadLibraryItems();
  let liq;
  if ($("#li-q")) $("#li-q").oninput = () => { clearTimeout(liq); liq = setTimeout(() => { _libItemsPage = 1; loadLibraryItems(); }, 300); };
}
let _libName = "", _libItemsPage = 1;
async function loadLibraryItems() {
  const grid = $("#li-grid");
  if (!grid) return;
  const q = ($("#li-q") && $("#li-q").value.trim()) || "";
  grid.innerHTML = SKELETON;
  const _g = (grid._gen = (grid._gen || 0) + 1);
  let d;
  try { d = await api("GET", `/library/items?name=${encodeURIComponent(_libName)}&q=${encodeURIComponent(q)}&page=${_libItemsPage}`); }
  catch (e) { if (grid._gen === _g) grid.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (grid._gen !== _g) return;  // search typed on / page changed meanwhile
  const items = d.items || [];
  if (!items.length) { grid.innerHTML = emptyState("film", "No items found."); $("#li-pager").innerHTML = ""; return; }
  grid.innerHTML = '<div class="li-grid">' + items.map((it) => `<div class="li-card link" data-open-kind="item" data-open-id="${escapeHtml(it.id || "")}" data-open-name="${escapeHtml(it.name || "")}">${it.poster ? `<img loading="lazy" decoding="async" src="${escapeHtml(it.poster)}" onerror="this.style.visibility='hidden'">` : '<div class="rimg"></div>'}<div class="rtitle">${escapeHtml(it.name || "")}</div><div class="rsub">${it.year || ""}${it.plays ? ` · ${it.plays}×` : ""}</div></div>`).join("") + "</div>";
  $("#li-pager").innerHTML = `<span class="muted">${d.total} items</span><span>Page ${d.page} / ${d.pages} ${d.page > 1 ? '<button class="btn" id="li-prev">‹ Prev</button>' : ""} ${d.page < d.pages ? '<button class="btn" id="li-next">Next ›</button>' : ""}</span>`;
  if ($("#li-prev")) $("#li-prev").onclick = () => { _libItemsPage--; loadLibraryItems(); };
  if ($("#li-next")) $("#li-next").onclick = () => { _libItemsPage++; loadLibraryItems(); };
}
async function loadItemDetail(id, name) {
  const box = $("#detail-content");
  box.innerHTML = SKELETON;
  const _g = (box._gen = (box._gen || 0) + 1);
  let d;
  try { d = await api("GET", "/detail/item?id=" + encodeURIComponent(id)); }
  catch (e) { if (box._gen === _g) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (box._gen !== _g) return;  // a newer load into this box superseded this one
  const s = d.stats || {}, meta = d.meta || {}, img = d.images || {};
  const title = meta.Name || s.series_name || s.item_name || name || "Item";
  const ep = meta.Type === "Episode";
  const kind = { Movie: "Movie", Series: "Series", Episode: "Episode", Season: "Season", Audio: "Song", MusicAlbum: "Album" }[meta.Type] || (meta.Type || "Item");
  const mins = meta.RunTimeTicks ? Math.round(meta.RunTimeTicks / 6e8) : 0;
  const runtime = mins ? (mins >= 60 ? `${Math.floor(mins / 60)} h ${mins % 60} min` : `${mins} min`) : "";
  const score = Number(meta.CommunityRating) ? Number(meta.CommunityRating).toFixed(1) : "";
  const metaBits = [
    ep && meta.SeriesName ? `<span>${escapeHtml(meta.SeriesName)}${meta.ParentIndexNumber != null ? ` · S${meta.ParentIndexNumber} E${meta.IndexNumber}` : ""}</span>` : "",
    meta.ProductionYear ? `<span>${escapeHtml(String(meta.ProductionYear))}</span>` : "",
    meta.OfficialRating ? `<span class="it-badge">${escapeHtml(meta.OfficialRating)}</span>` : "",
    runtime ? `<span>${escapeHtml(runtime)}</span>` : "",
    meta.Genres && meta.Genres.length ? `<span>${escapeHtml(meta.Genres.slice(0, 3).join(", "))}</span>` : "",
    score ? `<span class="it-score">${icon("star")}${escapeHtml(score)}</span>` : "",
  ].filter(Boolean).join("");
  const day = (iso) => { const t = new Date(iso); return isNaN(t) ? "" : t.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }); };
  const trailer = ((meta.RemoteTrailers || [])[0] || {}).Url || "";
  const imdb = (meta.ProviderIds || {}).Imdb || "";
  const live = (typeof MX !== "undefined" ? MX.sessions || [] : []).find((n) => n.id === id);
  const links = [
    live && live.jellyfin ? `<a class="it-btn it-btn--w" href="${escapeHtml(live.jellyfin)}" target="_blank" rel="noopener">${icon("external")}Open in ${escapeHtml((typeof MX !== "undefined" && MX.server) || "Jellyfin")}</a>` : "",
    trailer ? `<a class="it-btn" href="${escapeHtml(trailer)}" target="_blank" rel="noopener">${icon("play")}Trailer</a>` : "",
    imdb ? `<a class="it-btn" href="https://www.imdb.com/title/${encodeURIComponent(imdb)}/" target="_blank" rel="noopener">IMDb</a>` : "",
  ].filter(Boolean).join("");
  const bdFallback = img.poster ? ` onerror="this.onerror=null;this.classList.add('blur');this.src=this.dataset.fb"` : ` onerror="this.remove()"`;
  const p = [`<section class="it2${img.backdrop ? "" : " no-bd"}">
    ${img.backdrop || img.poster ? `<img class="it2-bd${img.backdrop ? "" : " blur"}" src="${escapeHtml(img.backdrop || img.poster)}" data-fb="${escapeHtml(img.poster || "")}" alt=""${bdFallback}>` : ""}
    <button class="btn dt-back" id="dt-back">${icon("back")} Back</button>
    <div class="it2-in">
      ${img.poster ? `<img class="it2-poster" src="${escapeHtml(img.poster)}" alt="" onerror="this.remove()">` : ""}
      <div class="it2-txt">
        <span class="it2-eyebrow">${escapeHtml(kind)}${s.first_seen ? " · first played " + escapeHtml(day(s.first_seen)) : ""}</span>
        <h1>${escapeHtml(title)}</h1>
        ${metaBits ? `<div class="it2-meta">${metaBits}</div>` : ""}
        ${meta.Overview ? `<p class="it2-ov">${escapeHtml(meta.Overview)}</p>` : ""}
        ${links ? `<div class="it2-btns">${links}</div>` : ""}
      </div>
    </div></section>`];
  const card = (dot, label, value, unit, note) => `<div class="mx-card" style="--dot:${dot}"><small><i></i>${escapeHtml(label)}</small><strong>${escapeHtml(String(value))}${unit ? `<em>${escapeHtml(unit)}</em>` : ""}</strong><span>${escapeHtml(note || "")}</span></div>`;
  const cards = [
    live ? card("var(--ok)", "Watching now", live.user || "Someone", (Number(live.percent) || 0) + "%", [live.client, live.is_transcode ? "transcoding" : "direct play"].filter(Boolean).join(" · ")) : "",
    card("var(--series-2)", "Plays", fmtNum(s.plays || 0), s.users ? `${s.users} ${s.users === 1 ? "person" : "people"}` : "", s.first_seen ? "first on " + day(s.first_seen) : "not played yet"),
    card("var(--series-1)", "Watch time", fmtHours(s.secs || 0), "", "all plays together"),
    card("var(--series-4)", "Last played", s.last_seen ? tsAgo(s.last_seen) : "—", "", s.last_seen ? day(s.last_seen) : ""),
  ].filter(Boolean).join("");
  const nW = (d.watchers || []).length, nR = (d.related || []).length;
  p.push(`<div class="it2-body"><div class="mx-cards">${cards}</div>
    <div class="it2-tabs" role="tablist"><button type="button" class="on" data-it-tab="people" role="tab">People <em>${nW}</em></button>${nR ? `<button type="button" data-it-tab="related" role="tab">More like this <em>${nR}</em></button>` : ""}</div>
    <div data-it-pane="people">${dtWatchers(d.watchers)}</div>
    ${nR ? `<div data-it-pane="related" class="hidden">${dtPosterStrip(d.related)}</div>` : ""}
    ${(s.plays || 0) > 0 ? `<div class="row it2-purge"><button class="btn danger" id="dt-purge">Purge this item's history</button></div>` : ""}
  </div>`);
  box.innerHTML = p.join("");
  bindBack();
  if (typeof mxTopbarState === "function") mxTopbarState();  // the top bar floats over the backdrop
  box.querySelectorAll("[data-it-tab]").forEach((b) => (b.onclick = () => {
    box.querySelectorAll("[data-it-tab]").forEach((x) => x.classList.toggle("on", x === b));
    box.querySelectorAll("[data-it-pane]").forEach((x) => x.classList.toggle("hidden", x.dataset.itPane !== b.dataset.itTab));
  }));
  if ($("#dt-purge")) $("#dt-purge").onclick = async () => {
    if (!confirm("Delete all recorded playbacks for this item? This can't be undone.")) return;
    try { const r = await api("DELETE", "/item/" + encodeURIComponent(id) + "/history"); toast(`Deleted ${r.deleted} record(s)`); loadItemDetail(id, name); }
    catch (e) { toast(e.message, "bad"); }
  };
}
function barChart(labels, values, opts) {
  opts = opts || {};
  const H = opts.h || 180, W = 600, padL = 26, padB = 20, padT = 10;
  const max = Math.max(1, ...values), n = values.length || 1, bw = (W - padL) / n;
  const bars = values.map((v, i) => { const h = Math.round((H - padB - padT) * v / max); return `<rect class="bar" x="${(padL + i * bw + 1).toFixed(1)}" y="${(H - padB - h).toFixed(1)}" width="${Math.max(1, bw - 2).toFixed(1)}" height="${h}" rx="1"><title>${escapeHtml(String(labels[i]))}: ${v}</title></rect>`; }).join("");
  const step = Math.ceil(n / 12);
  const xl = labels.map((l, i) => i % step === 0 ? `<text class="lbl" x="${(padL + i * bw + bw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle">${escapeHtml(String(l))}</text>` : "").join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><line class="ax" x1="${padL}" y1="${H - padB}" x2="${W}" y2="${H - padB}"/><text class="lbl" x="1" y="${padT + 6}">${max}</text>${bars}${xl}</svg>`;
}
let statMetric = "count";
let _chartSeq = 0;
const SERIES_COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)", "var(--info)", "var(--crit)", "var(--ink-muted)", "var(--ok)"];
function _niceMax(m) {
  if (m <= 4) return Math.max(1, Math.ceil(m));
  const pow = Math.pow(10, Math.floor(Math.log10(m))), r = m / pow;
  return (r <= 1 ? 1 : r <= 2 ? 2 : r <= 5 ? 5 : 10) * pow;
}
function _smoothPath(pts) {
  if (!pts.length) return "";
  // Straight segments, as in the design system: a curve through counts invents values between them.
  return "M" + pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" L");
}
function areaChart(labels, seriesMap, opts) {
  opts = opts || {};
  const H = opts.h || 250, W = 720, padL = 40, padB = 30, padT = 16;
  const names = Object.keys(seriesMap || {});
  const n = (labels && labels.length) || 1;
  let max = 1;
  names.forEach((k) => (seriesMap[k] || []).forEach((v) => { if (v > max) max = v; }));
  const nm = _niceMax(max);
  const xOf = (i) => padL + (n <= 1 ? (W - padL - 12) / 2 : (W - padL - 14) * i / (n - 1));
  const yOf = (v) => H - padB - (H - padB - padT) * (v / nm);
  const uid = "ch" + (++_chartSeq);
  let defs = "<defs>";
  names.forEach((k, si) => {
    const col = SERIES_COLORS[si % SERIES_COLORS.length];
    defs += `<linearGradient id="${uid}_${si}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${col}" stop-opacity="0.22"/><stop offset="0.9" style="stop-color:${col}" stop-opacity="0"/></linearGradient>`;
  });
  defs += "</defs>";
  let grid = "";
  for (let g = 0; g <= 3; g++) {
    const y = padT + (H - padB - padT) * g / 3;
    grid += `<line class="ax gl" x1="${padL}" y1="${y.toFixed(1)}" x2="${W}" y2="${y.toFixed(1)}"/><text class="lbl" x="${padL - 8}" y="${(y + 3).toFixed(1)}" text-anchor="end">${Math.round(nm * (3 - g) / 3)}</text>`;
  }
  let paths = "";
  names.forEach((k, si) => {
    const col = SERIES_COLORS[si % SERIES_COLORS.length];
    const vals = seriesMap[k] || [];
    const pts = vals.map((v, i) => ({ x: xOf(i), y: yOf(v) }));
    if (!pts.length) return;
    const line = _smoothPath(pts);
    const area = line + ` L${pts[pts.length - 1].x.toFixed(1)},${(H - padB).toFixed(1)} L${pts[0].x.toFixed(1)},${(H - padB).toFixed(1)} Z`;
    paths += `<path class="ch-area" d="${area}" fill="url(#${uid}_${si})"/><path class="ch-line" pathLength="1" d="${line}" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" style="stroke:${col}"/>`;
    // per-point dots are shown only on hover (see bindChartHovers)
  });
  let xl = "";
  const step = Math.max(1, Math.ceil(n / 10));
  // Every other label is marked secondary and hidden on a narrow chart (mix.js), and a step
  // label that would sit on top of the last one is skipped, so dates never pile up.
  let shown = 0;
  (labels || []).forEach((l, i) => {
    const last = i === n - 1;
    if (!last && (i % step !== 0 || n - 1 - i < step * 2)) return;
    const cls = !last && shown % 2 ? "lbl x2" : "lbl";
    shown++;
    xl += `<text class="${cls}" x="${xOf(i).toFixed(1)}" y="${H - 8}" text-anchor="${last && i > 0 ? "end" : "middle"}">${escapeHtml(String(l))}</text>`;
  });
  const chartData = {
    W, padL, padB, padT, H, nm, labels: labels || [],
    series: names.map((k, si) => ({ name: k, color: SERIES_COLORS[si % SERIES_COLORS.length], vals: seriesMap[k] || [] })),
  };
  const svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" data-chart="${escapeHtml(JSON.stringify(chartData))}">${defs}${grid}<line class="ax" x1="${padL}" y1="${(H - padB).toFixed(1)}" x2="${W}" y2="${(H - padB).toFixed(1)}"/>${paths}${xl}<rect class="ch-hit" x="${padL}" y="${padT}" width="${W - padL}" height="${H - padB - padT}" fill="transparent"/></svg>`;
  const legend = '<div class="legend">' + names.map((k, si) => `<span class="lg"><i style="background:${SERIES_COLORS[si % SERIES_COLORS.length]}"></i>${escapeHtml(k)}</span>`).join("") + "</div>";
  return svg + legend;
}
let _chartTip = null;
function _chartTipEl() {
  if (!_chartTip) { _chartTip = document.createElement("div"); _chartTip.className = "chart-tip hidden"; document.body.appendChild(_chartTip); }
  return _chartTip;
}
function bindChartHovers() {
  const NS = "http://www.w3.org/2000/svg";
  $$("svg.chart[data-chart]").forEach((svg) => {
    if (svg.dataset.bound) return;
    svg.dataset.bound = "1";
    let c;
    try { c = JSON.parse(svg.dataset.chart); } catch (e) { return; }
    const n = (c.labels && c.labels.length) || 1;
    const xOf = (i) => c.padL + (n <= 1 ? (c.W - c.padL - 12) / 2 : (c.W - c.padL - 14) * i / (n - 1));
    const yOf = (v) => c.H - c.padB - (c.H - c.padB - c.padT) * (v / c.nm);
    const g = document.createElementNS(NS, "g");
    g.setAttribute("class", "ch-hover"); g.style.opacity = "0";
    const line = document.createElementNS(NS, "line");
    line.setAttribute("class", "ch-cross"); line.setAttribute("y1", c.padT); line.setAttribute("y2", c.H - c.padB);
    g.appendChild(line);
    const dots = c.series.map((s) => {
      const dot = document.createElementNS(NS, "circle");
      dot.setAttribute("r", "4"); dot.setAttribute("stroke-width", "2");
      dot.style.fill = "var(--bg)"; dot.style.stroke = s.color;
      g.appendChild(dot); return dot;
    });
    svg.appendChild(g);
    const tip = _chartTipEl();
    const move = (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const vbX = (e.clientX - rect.left) / rect.width * c.W;
      let i = n <= 1 ? 0 : Math.round((vbX - c.padL) / ((c.W - c.padL - 14) / (n - 1)));
      i = Math.max(0, Math.min(n - 1, i));
      const cx = xOf(i);
      line.setAttribute("x1", cx); line.setAttribute("x2", cx);
      c.series.forEach((s, si) => { dots[si].setAttribute("cx", cx); dots[si].setAttribute("cy", yOf(s.vals[i] || 0)); });
      g.style.opacity = "1";
      tip.innerHTML = `<div class="ct-h">${escapeHtml(String(c.labels[i]))}</div>` +
        c.series.map((s) => `<div class="ct-r"><i style="background:${s.color}"></i><span class="ct-n">${escapeHtml(s.name)}</span><b>${s.vals[i] || 0}</b></div>`).join("");
      tip.classList.remove("hidden");
      const tr = tip.getBoundingClientRect();
      let tx = e.clientX + 14, ty = e.clientY + 14;
      if (tx + tr.width > window.innerWidth - 8) tx = e.clientX - tr.width - 14;
      if (ty + tr.height > window.innerHeight - 8) ty = e.clientY - tr.height - 14;
      tip.style.left = tx + "px"; tip.style.top = ty + "px";
    };
    svg.addEventListener("mousemove", move);
    svg.addEventListener("mouseleave", () => { g.style.opacity = "0"; tip.classList.add("hidden"); });
  });
}
function donut(dataMap, opts) {
  opts = opts || {};
  const fmt = opts.fmt || ((v) => v);
  const entries = Object.entries(dataMap || {}).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((a, [, v]) => a + v, 0);
  if (!total) return '<p class="muted">No data.</p>';
  const cx = 100, cy = 100, rad = 78, sw = 15, C = 2 * Math.PI * rad;
  const gap = entries.length > 1 ? 2.2 : 0;   // small, uniform separator
  let offset = 0, segs = "";
  entries.forEach(([k, v], i) => {
    const frac = v / total, len = frac * C, col = SERIES_COLORS[i % SERIES_COLORS.length];
    const drawn = Math.max(0.6, len - gap);   // flat caps → slivers stay thin, not fat dots
    const pct = Math.round(frac * 100);
    segs += `<circle class="dn-seg" cx="${cx}" cy="${cy}" r="${rad}" fill="none" stroke-width="${sw}" style="stroke:${col};--c:${col}" stroke-dasharray="${drawn.toFixed(2)} ${(C - drawn).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${escapeHtml(k)}: ${fmt(v)} · ${pct}%</title></circle>`;
    offset += len;
  });
  const track = `<circle cx="${cx}" cy="${cy}" r="${rad}" fill="none" stroke-width="${sw}" style="stroke:var(--surface-raised)"/>`;
  const svg = `<svg class="donut" viewBox="0 0 200 200">${track}${segs}<text x="${cx}" y="${cy - 2}" text-anchor="middle" class="dn-tot">${fmt(total)}</text><text x="${cx}" y="${cy + 18}" text-anchor="middle" class="dn-sub">${escapeHtml(opts.sub || "total")}</text></svg>`;
  const multi = entries.length > 5 ? " multi" : "";
  const legend = `<div class="legend col${multi}">` + entries.map(([k, v], i) => `<span class="lg"><i style="background:${SERIES_COLORS[i % SERIES_COLORS.length]}"></i><span class="lg-k">${escapeHtml(k)}</span><b>${fmt(v)}</b><span class="lg-p muted">${Math.round((v / total) * 100)}%</span></span>`).join("") + "</div>";
  return `<div class="donut-wrap">${svg}${legend}</div>`;
}

// Jellystat-style punch card: weekday(0-6 Mon..Sun) x hour(0-23)
function heatmap(matrix, opts) {
  opts = opts || {};
  const fmt = opts.fmt || ((v) => String(v));
  const rows = matrix || [];
  let max = 0;
  for (const r of rows) for (const v of r) if (v > max) max = v;
  if (!max) return '<p class="muted">No data.</p>';
  const wd = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const hourLabel = (h) => { if (!HOUR12) return String(h).padStart(2, "0"); const ap = h < 12 ? "a" : "p"; const hh = h % 12 || 12; return hh + ap; };
  // column header — show every 3rd hour to stay legible
  let head = '<div class="heat-row heat-head"><span class="heat-day"></span>';
  for (let h = 0; h < 24; h++) head += `<span class="heat-h">${h % 3 === 0 ? hourLabel(h) : ""}</span>`;
  head += "</div>";
  let body = "";
  for (let d = 0; d < 7; d++) {
    body += `<div class="heat-row"><span class="heat-day">${wd[d]}</span>`;
    for (let h = 0; h < 24; h++) {
      const v = (rows[d] && rows[d][h]) || 0;
      const t = v / max;
      const a = v ? (0.14 + 0.86 * Math.pow(t, 0.6)).toFixed(3) : 0;
      const title = `${wd[d]} ${hourLabel(h)} — ${fmt(v)}`;
      body += `<span class="heat-cell${v ? " on" : ""}" style="--i:${a}" title="${escapeHtml(title)}"></span>`;
    }
    body += "</div>";
  }
  const legend = `<div class="heat-legend"><span class="muted">Less</span><span class="heat-cell" style="--i:0.14"></span><span class="heat-cell" style="--i:0.4"></span><span class="heat-cell" style="--i:0.68"></span><span class="heat-cell" style="--i:1"></span><span class="muted">More</span></div>`;
  return `<div class="heat">${head}${body}</div>${legend}`;
}
let _statData = null, _statDays = 20, _statGen = 0;
async function loadStatistics() {
  const days = parseInt(($("#stat-days") && $("#stat-days").value) || 20, 10);
  const box = $("#stat-content");
  const gen = ++_statGen;
  if (!(_statData && _statDays === days)) box.innerHTML = SKELETON;  // re-visit: keep the old charts up while refreshing
  let d;
  try { d = await api("GET", "/statistics?days=" + days); } catch (e) { if (gen === _statGen) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (gen !== _statGen) return;  // a newer request (window change) superseded this one
  _statData = d; _statDays = days;
  renderStatistics(d, days);
}
// Count/Duration just re-renders: /statistics already returns both metrics.
function renderStatistics(d, days) {
  const box = $("#stat-content");
  const m = d[statMetric] || { daily: {}, weekday: {}, hour: {} };
  const toMin = (map) => { if (statMetric !== "duration") return map; const o = {}; for (const k in map) o[k] = map[k].map((v) => Math.round(v / 60)); return o; };
  const wd = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const hours = Array.from({ length: 24 }, (_, i) => i);
  const unit = statMetric === "duration" ? "minutes" : "count";
  const dLabel = days > 0 ? days + "d" : "all time";
  const trendLabel = days > 0 ? days + "d" : "last 90d";
  const seg = `<div class="row between" style="margin-bottom:12px"><div class="seg"><button class="seg-b ${statMetric === "count" ? "on" : ""}" data-m="count">Count</button><button class="seg-b ${statMetric === "duration" ? "on" : ""}" data-m="duration">Duration</button></div></div>`;
  const bind = () => box.querySelectorAll(".seg-b[data-m]").forEach((b) => (b.onclick = () => { statMetric = b.dataset.m; renderStatistics(d, days); }));
  if (!d.libraries || !d.libraries.length) { box.innerHTML = seg + '<p class="muted">No plays recorded yet — charts fill in as people watch.</p>'; bind(); return; }
  const p = [seg];
  p.push(`<div class="card"><div class="card-h">${icon("trending")} Daily play ${unit} per library · ${trendLabel}</div>${areaChart(d.day_labels, toMin(m.daily), { h: 240 })}</div>`);
  p.push('<div class="chart-grid" style="margin-top:14px">');
  p.push(`<div class="card"><div class="card-h">${icon("calendar")} By weekday</div>${areaChart(wd, toMin(m.weekday), { h: 200 })}</div>`);
  p.push(`<div class="card"><div class="card-h">${icon("clock")} By hour</div>${areaChart(hours, toMin(m.hour), { h: 200 })}</div>`);
  p.push("</div>");
  // by content type (donut) + playback method over time
  const isDur = statMetric === "duration";
  const dfmt = isDur ? (v) => fmtHours(v) : (v) => v;
  const bt = (d.by_type && d.by_type[statMetric]) || {};
  const md = (d.method_daily && d.method_daily[statMetric]) || {};
  // punch-card heatmap (weekday x hour) — full width. Pass raw values; dfmt formats tooltip.
  const hm = (d.heat && d.heat[statMetric]) || null;
  p.push(`<div class="card" style="margin-top:14px"><div class="card-h">${icon("calendar")} Activity heatmap · when people watch <small>(${HOUR12 ? "12h" : "24h"} clock)</small></div>${hm ? heatmap(hm, { fmt: dfmt }) : '<p class="muted">No data.</p>'}</div>`);
  p.push('<div class="chart-grid" style="margin-top:14px">');
  p.push(`<div class="card"><div class="card-h">${icon("layers")} By content type</div>${donut(bt, { fmt: dfmt, sub: unit })}</div>`);
  p.push(`<div class="card"><div class="card-h">${icon("monitor")} Playback method · ${trendLabel}</div>${Object.keys(md).length ? areaChart(d.day_labels, toMin(md), { h: 200 }) : '<p class="muted">No data.</p>'}</div>`);
  p.push("</div>");
  // client / device breakdown
  const cl = (d.clients && d.clients[statMetric]) || {};
  if (Object.keys(cl).length) {
    p.push('<div class="chart-grid" style="margin-top:14px">');
    p.push(`<div class="card"><div class="card-h">${icon("monitor")} Top clients &amp; devices · ${dLabel}</div>${donut(cl, { fmt: dfmt, sub: unit })}</div>`);
    p.push("</div>");
  }
  box.innerHTML = p.join("");
  bind();
  bindChartHovers();
}


/* --------------------------------------------------------------- Seerr */
function seerrStatusLabel(status) {
  const map = {1:"Pending",2:"Approved",3:"Declined"};
  return map[Number(status)] || String(status || "Unknown");
}
function seerrAvailabilityLabel(status) {
  const map = {1:"Unknown",2:"Pending",3:"Processing",4:"Partially available",5:"Available",6:"Deleted"};
  return map[Number(status)] || "Unknown";
}
function seerrMediaName(r) {
  const m = r && r.media || {};
  return (m.title || m.name || m.originalTitle || "Untitled request");
}
function seerrMediaYear(r) {
  const m = r && r.media || {};
  const d = m.releaseDate || m.firstAirDate || r.releaseDate || r.firstAirDate || r.createdAt || r.updatedAt || "";
  return String(d).slice(0, 4);
}
async function loadSeerr() {
  const box = $("#seerr-content"); if (!box) return;
  box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/seerr/overview"); window.__seerrBase = d.base_url || ""; } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (!d.configured) { box.innerHTML = `<div class="banner warn">${icon("alert")}<span>Seerr is not configured. Add the Seerr URL and API key in <b>Settings → Connection → Seerr</b>.</span></div>`; return; }
  if (!d.connected) { box.innerHTML = `<div class="banner bad">${icon("alert")}<span>Marquee could not connect to Seerr. ${escapeHtml(d.error || "Check the URL and API key.")}</span></div>`; return; }
  const main=d.main||{}, users=d.users||[], reqs=d.requests||[];
  let caps={}; try { caps = await api("GET", "/seerr/capabilities"); } catch (e) { caps={}; }
  window.__seerrCaps = caps;
  const pending=reqs.filter(r=>Number(r.status)===1).length;
  const approved=reqs.filter(r=>Number(r.status)===2).length;
  const declined=reqs.filter(r=>Number(r.status)===3).length;
  const available=reqs.filter(r=>Number((r.media||{}).status)===5).length;
  let h=[];
  h.push(`<div class="row between"><div><b>${escapeHtml(main.applicationTitle || "Seerr")}</b><div class="muted">${escapeHtml(main.applicationUrl || window.__seerrBase || "")} ${main.version ? "· v"+escapeHtml(main.version):""}</div></div><button class="btn" id="seerr-refresh">${icon("refresh")} Refresh</button></div>`);
  h.push(`<div class="seerr-admin-cap"><div><span class="muted">Request management</span><b class="${caps.manage_requests ? "ok" : "bad"}">${caps.manage_requests ? "Enabled" : "Missing MANAGE_REQUESTS / ADMIN"}</b></div><div><span class="muted">User administration</span><b class="${caps.manage_users ? "ok" : "bad"}">${caps.manage_users ? "Enabled" : "Missing MANAGE_USERS / ADMIN"}</b></div>${(!caps.manage_requests || !caps.manage_users) ? `<div class="banner warn compact">This Seerr key can connect, but it is not authorized for every admin operation. Use an API key owned by a Seerr Admin or grant the key's owner the required permissions.</div>` : ""}</div>`);
  h.push(`<div class="seerr-hero"><div class="seerr-stat"><span class="muted">Users</span><b>${users.length}</b></div><div class="seerr-stat"><span class="muted">Requests</span><b>${reqs.length}</b></div><div class="seerr-stat"><span class="muted">Pending</span><b>${pending}</b></div><div class="seerr-stat"><span class="muted">Approved</span><b>${approved}</b></div><div class="seerr-stat"><span class="muted">Available</span><b>${available}</b></div><div class="seerr-stat"><span class="muted">Declined</span><b>${declined}</b></div></div>`);
  h.push(`<section class="seerr-section"><div class="section-head"><div><div class="eyebrow">REQUEST QUEUE</div><h3>Recent Requests</h3><p class="muted">Select a request to inspect its poster, requester, availability, and moderation actions.</p></div><div class="row"><select id="seerr-filter" class="days-sel"><option value="all">All requests</option><option value="pending">Pending</option><option value="approved">Approved</option><option value="available">Available</option><option value="processing">Processing</option><option value="failed">Failed</option><option value="unavailable">Unavailable</option><option value="declined">Declined</option><option value="completed">Completed</option></select><button id="seerr-load-requests" class="btn sm">Load</button></div></div><div id="seerr-requests"></div></section>`);
  h.push(`<section class="seerr-section"><div class="section-head"><div><div class="eyebrow">IDENTITY & ACCESS</div><h3>User Administration</h3><p class="muted">Permissions and request counts for connected Seerr users.</p></div></div><div id="seerr-users"></div></section>`);
  box.innerHTML=h.join(""); $("#seerr-refresh").onclick=loadSeerr; $("#seerr-load-requests").onclick=()=>loadSeerrRequests($("#seerr-filter").value); renderSeerrRequests(reqs, caps); renderSeerrUsers(users, caps);
}
function seerrPosterUrl(r) {
  const m=r?.media||{}; const p=m.posterUrl||m.posterPath||m.poster_path||r.posterUrl||r.posterPath||r.poster_path||m.remotePoster||r.remotePoster||""; if(!p)return ""; if(/^https?:\/\//i.test(p))return p; const base=(window.__seerrBase||"").replace(/\/$/,""); return base ? base+(p.startsWith("/")?p:"/"+p) : p;
}
function seerrBackdropUrl(r) {
  const m=r?.media||{}; const p=m.backdropUrl||m.backdropPath||m.backdrop_path||r.backdropUrl||r.backdropPath||""; if(!p)return seerrPosterUrl(r); if(/^https?:\/\//i.test(p))return p; const base=(window.__seerrBase||"").replace(/\/$/,""); return base ? base+(p.startsWith("/")?p:"/"+p) : p;
}
// Overseerr-style poster card, reused by the Seerr page grid and the Home row.
function seerrPosterCard(r, canManage) {
  const st = Number(r.status), mediaStatus = Number((r.media || {}).status);
  const poster = seerrPosterUrl(r);
  const who = (r.requestedBy || {}).username || (r.requestedBy || {}).email || "Unknown";
  const pending = st === 1;
  const actions = (pending && canManage)
    ? `<div class="spc-actions"><button type="button" class="spc-btn ok" data-seerr-approve="${escapeHtml(String(r.id))}" title="Approve">✓</button><button type="button" class="spc-btn no" data-seerr-decline="${escapeHtml(String(r.id))}" title="Deny">✕</button></div>`
    : "";
  return `<div class="spc" role="button" tabindex="0" data-seerr-request-card="${escapeHtml(String(r.id))}" aria-label="${escapeHtml(seerrMediaName(r))}">
    <div class="spc-poster">${poster ? `<img src="${escapeHtml(poster)}" alt="" loading="lazy" onerror="this.style.opacity=0">` : `<div class="spc-ph">${icon(r.mediaType === "tv" ? "tv" : "film")}</div>`}
      <span class="spc-badge s-${st}">${escapeHtml(seerrStatusLabel(st))}</span>
      ${r.is4k ? '<span class="spc-4k">4K</span>' : ""}
      ${mediaStatus ? `<span class="spc-avail">${escapeHtml(seerrAvailabilityLabel(mediaStatus))}</span>` : ""}
      ${actions}
    </div>
    <div class="spc-meta"><div class="spc-title">${escapeHtml(seerrMediaName(r))}</div><div class="spc-who muted">${escapeHtml(who)}</div></div>
  </div>`;
}
function bindSeerrCards(scope, list) {
  scope.querySelectorAll("[data-seerr-request-card]").forEach((el) => {
    el.onclick = () => openSeerrRequest(el.dataset.seerrRequestCard, list.find((r) => String(r.id) === el.dataset.seerrRequestCard));
    el.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); el.click(); } };
  });
  scope.querySelectorAll("[data-seerr-approve]").forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); seerrQuickAction(b.dataset.seerrApprove, "approve"); }));
  scope.querySelectorAll("[data-seerr-decline]").forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); seerrQuickAction(b.dataset.seerrDecline, "decline"); }));
}
function renderSeerrRequests(reqs, caps = {}) {
  const box = $("#seerr-requests"); if (!box) return;
  if (!reqs.length) { box.innerHTML = '<p class="muted">No requests returned.</p>'; return; }
  const canManage = caps.manage_requests !== false;
  const top = reqs.slice(0, 60);
  box.innerHTML = `<div class="spc-grid">${top.map((r) => seerrPosterCard(r, canManage)).join("")}</div>`;
  bindSeerrCards(box, top);
}
async function openSeerrRequest(id, seed) {
  const modal=$("#seerr-request-modal"), body=$("#seerr-request-modal-content");
  if(!modal||!body)return;
  modal.classList.remove('hidden'); modal.setAttribute('aria-hidden','false'); body.innerHTML='<div class="spinner"></div>';
  let r=seed||{};
  try{const d=await api('GET',`/seerr/requests/${encodeURIComponent(id)}`); r={...r,...d};}
  catch(e){body.innerHTML=`<div class="banner bad">${escapeHtml(e.message)}</div>`;return;}
  const who=(r.requestedBy||{}).username||(r.requestedBy||{}).email||'Unknown';
  const poster=seerrPosterUrl(r), st=Number(r.status), mediaStatus=Number((r.media||{}).status);
  const can=st===1 && window.__seerrCaps?.manage_requests !== false;
  const actionHtml = can
    ? `<button class="btn primary" id="seerr-modal-approve">Approve request</button><button class="btn danger" id="seerr-modal-decline">Deny request</button>`
    : `<span class="muted">${st===1 && window.__seerrCaps && !window.__seerrCaps.manage_requests ? 'The connected Seerr key lacks MANAGE_REQUESTS/ADMIN permission.' : 'This request has already been actioned.'}</span>`;
  const overview = r.media?.overview ? `<p class="seerr-overview">${escapeHtml(r.media.overview)}</p>` : '';
  body.innerHTML=`<div class="seerr-detail-grid"><div class="seerr-detail-poster">${poster?`<img loading="lazy" decoding="async" src="${escapeHtml(poster)}" alt="${escapeHtml(seerrMediaName(r))}">`:`<div class="seerr-poster-fallback large">${icon(r.mediaType==='tv'?'tv':'film')}</div>`}</div><div class="seerr-detail-copy"><div class="eyebrow">REQUEST #${escapeHtml(String(r.id))}</div><h2 id="seerr-request-modal-title">${escapeHtml(seerrMediaName(r))}</h2><div class="seerr-detail-status"><span class="seerr-status-pill s-${st}">${escapeHtml(seerrStatusLabel(st))}</span>${mediaStatus?`<span class="seerr-mini-chip">${escapeHtml(seerrAvailabilityLabel(mediaStatus))}</span>`:''}${r.is4k?'<span class="seerr-mini-chip">4K</span>':''}</div><div class="seerr-facts"><div><span>Requested by</span><b>${escapeHtml(who)}</b></div><div><span>Type</span><b>${escapeHtml((r.media||{}).mediaType||r.mediaType||'Unknown')}</b></div><div><span>Requested</span><b>${escapeHtml(r.createdAt?fmtDate(r.createdAt):'—')}</b></div><div><span>Updated</span><b>${escapeHtml(r.updatedAt?fmtDate(r.updatedAt):'—')}</b></div></div>${overview}<div class="row" style="margin-top:18px">${actionHtml}</div></div></div>`;
  $("#seerr-modal-approve")?.addEventListener('click',()=>seerrSetRequestFromModal(id,'approve'));
  $("#seerr-modal-decline")?.addEventListener('click',()=>seerrSetRequestFromModal(id,'decline'));
}
function seerrErrToast(e){const msg=String((e&&e.message)||e);toast(msg.includes("403")||/MANAGE_REQUESTS|ADMIN/i.test(msg)?"Seerr key lacks MANAGE_REQUESTS / ADMIN permission — use an Admin API key":"Seerr action failed: "+msg,'bad');}
async function seerrSetRequestFromModal(id,status){const approving=/^app/i.test(status);const verb=approving?'approve':'deny';const done=approving?'approved':'declined';if(!confirm(`Are you sure you want to ${verb} this request?`))return;const approve=$("#seerr-modal-approve"), decline=$("#seerr-modal-decline"); if(approve)approve.disabled=true; if(decline)decline.disabled=true; try{await api('POST',`/seerr/requests/${encodeURIComponent(id)}/${status}`);toast(`Request ${done}`);closeSeerrModal();loadSeerr();}catch(e){if(approve)approve.disabled=false;if(decline)decline.disabled=false;seerrErrToast(e);}}
async function seerrQuickAction(id,status){const approving=/^app/i.test(status);const verb=approving?'approve':'deny';const done=approving?'approved':'declined';if(!confirm(`Are you sure you want to ${verb} request #${id}?`))return;try{await api('POST',`/seerr/requests/${encodeURIComponent(id)}/${status}`);toast(`Request ${done}`);loadSeerr();}catch(e){seerrErrToast(e);}}
function closeSeerrModal(){const m=$("#seerr-request-modal");if(m){m.classList.add('hidden');m.setAttribute('aria-hidden','true');}}
async function loadSeerrRequests(status){const box=$("#seerr-requests");if(!box)return;box.innerHTML='<div class="spinner"></div>';try{const d=await api("GET","/seerr/requests?status="+encodeURIComponent(status));renderSeerrRequests(d.results||[], window.__seerrCaps||{});}catch(e){box.innerHTML=`<p class="muted bad">${escapeHtml(e.message)}</p>`;}}
async function seerrSetRequest(id,status){return seerrSetRequestFromModal(id,status);}
function renderSeerrUsers(users, caps = {}){
  const box=$("#seerr-users"); if(!box) return;
  if(!users.length){box.innerHTML='<p class="muted">No users returned.</p>';return;}
  box.innerHTML=`<div style="overflow:auto"><table class="seerr-table"><thead><tr><th>User</th><th>Email</th><th>Requests</th><th>Permissions</th><th>Actions</th></tr></thead><tbody>${users.map(u=>{
    const name=u.username||u.email||(`User ${u.id}`); return `<tr><td>${escapeHtml(name)}</td><td>${escapeHtml(u.email||"")}</td><td>${escapeHtml(String(u.requestCount||0))}</td><td><input style="width:110px" type="number" data-seerr-perm="${u.id}" value="${Number(u.permissions||0)}" /></td><td><button class="btn sm" data-seerr-saveuser="${u.id}" ${caps.manage_users ? '' : 'disabled'}>Save</button> <button class="btn sm danger" data-seerr-deluser="${u.id}" ${caps.manage_users ? '' : 'disabled'}>Delete</button></td></tr>`;
  }).join("")}</tbody></table></div>`;
  $$('[data-seerr-saveuser]').forEach(b=>b.onclick=async()=>{const id=b.dataset.seerrSaveuser;const input=$(`[data-seerr-perm="${CSS.escape(id)}"]`);try{await api('POST',`/seerr/users/${id}/permissions`,{permissions:Number(input.value||0)});toast('Permissions updated');}catch(e){toast(String(e.message||e).includes('403') || /MANAGE_USERS|ADMIN/i.test(String(e.message||e)) ? 'Seerr key lacks MANAGE_USERS/ADMIN permission' : e.message,'bad');}});
  $$('[data-seerr-deluser]').forEach(b=>b.onclick=async()=>{const id=b.dataset.seerrDeluser;if(!confirm(`Delete Seerr user #${id}? This is permanent.`))return;try{await api('DELETE',`/seerr/users/${id}`);toast('User deleted');loadSeerr();}catch(e){toast(String(e.message||e).includes('403') || /MANAGE_USERS|ADMIN/i.test(String(e.message||e)) ? 'Seerr key lacks MANAGE_USERS/ADMIN permission' : e.message,'bad');}});
}

/* ---------------------------------------------------------- documentation */
const DOCS = {
  overview: { title:"How Marquee is organized", body:`<p>Marquee is a self-hosted admin console that combines Jellyfin telemetry, library analytics, Discord embed publishing, webhooks, maintenance tools, and optional Seerr administration in one interface.</p><div class="doc-grid"><div class="doc-card"><b>Web dashboard</b><p class="muted">FastAPI serves the UI and REST API. Settings and state are persisted in SQLite.</p></div><div class="doc-card"><b>Media connection</b><p class="muted">Jellyfin supplies libraries, sessions, users, metadata, artwork, and server tasks.</p></div><div class="doc-card"><b>Discord bot</b><p class="muted">The bot posts panels, runs slash commands, handles interactive buttons, and can read guild custom emojis.</p></div><div class="doc-card"><b>Seerr</b><p class="muted">Optional API-key connection for request and user administration.</p></div></div><h4>Recommended first-run order</h4><ol><li>Configure Jellyfin and test the connection.</li><li>Enable a Marquee dashboard password before exposing it beyond your trusted LAN.</li><li>Connect Discord and verify the bot can see the target guild/channel.</li><li>Build a Discord template, test the preview, then create a panel.</li><li>Connect Seerr only when you want request/user administration from Marquee.</li></ol>`},
  connections:{title:"Connections",body:`<h4>Jellyfin</h4><p>Use <b>Settings → Connection</b>. The internal URL is what the Marquee container can reach. The public URL is used for clickable artwork/details links in Discord. Save an API key and use <b>Test connection</b>.</p><h4>Discord</h4><p>Use <b>Settings → Connection → Discord</b> to verify the bot is configured, inspect guild access, channels, and custom emojis, and copy an invite link. The bot requires access to the guild and the permissions needed for the panel/channel you plan to use.</p><h4>Seerr</h4><p>Use <b>Settings → Connection → Seerr connection</b>. Enter the base Seerr URL without <code>/api/v1</code> and a Seerr API key. Marquee sends the key as <code>X-Api-Key</code>.</p>`},
  dashboard:{title:"Home & Analytics",body:`<p><b>Home</b> is the at-a-glance view. It combines current sessions, recent media, storage, playback totals, top titles, users, libraries, and client activity.</p><h4>Statistics</h4><p>Statistics focuses on trends over the selected window. Use it to answer questions such as what is watched most, which libraries are most used, and which clients/devices are active.</p><h4>Activity</h4><p>Activity is the operational timeline/table for individual playback records. Search by title or user and drill into items, IP activity, and playback details when available.</p>`},
  libraries:{title:"Libraries",body:`<p><b>Libraries → Media Libraries</b> shows Jellyfin library inventory, artwork, content counts, disk usage, playback totals, and recent activity. <b>Sync now</b> refreshes the library snapshot used for detailed statistics.</p><p>Each library card has a <b>Tracking</b> toggle — turn it off to skip that library on the next sync (user tracking is the toggle on each Users card). Existing history is always retained.</p>`},
  users:{title:"Users & Activity",body:`<p><b>Users</b> summarizes playback activity by media-server user. <b>Activity</b> is the detailed operational record. Users can be filtered by time range and activity can be searched.</p><p>Marquee's Discord authorization list in Settings controls which Discord user IDs are allowed to use admin-oriented bot commands.</p>`},
  discord:{title:"Discord & Embed Studio",body:`<h4>Builder workflow</h4><ol><li>Pick a Discord builder type such as Now Playing, Server, or Announce.</li><li>Edit the embed basics, fields, images, live-data tokens, and buttons.</li><li>Use the live preview before sending.</li><li>Save reusable templates and create a Panel for an ongoing message.</li></ol><h4>Buttons</h4><p>Interaction buttons can use a custom ID and one or more private-response embeds. Those responses are ephemeral, so only the member who clicked sees them. Link buttons instead open a URL.</p><h4>Emojis</h4><p>Settings → Connection → Discord loads custom emojis from guilds visible to the bot. Select an emoji in the picker or copy its Discord markup for use in a button/embed.</p><h4>Panels vs Broadcast</h4><p>A <b>Panel</b> is a persistent, automatically refreshed Discord message. <b>Broadcast</b> is for one-off announcements/toasts. Webhooks are a separate outbound integration for event or schedule delivery.</p>`},
  broadcast:{title:"Broadcast",body:`<p>Broadcast is the fast path for one-off Jellytoast-style notices. Configure the title, message, placement, size, animation and icon, then send or save a preset. Presets are local to Marquee; they do not replace Discord templates.</p>`},
  settings:{title:"Settings",body:`<h4>Connection</h4><p>Media server, Seerr, security, and Marquee API keys live here.</p><h4>Preferences</h4><p>Timezone, 12/24-hour display, refresh interval, and appearance themes.</p><h4>Server</h4><p>Live Jellyfin system information, plugins, and server tasks. Dangerous actions such as restart/shutdown require confirmation.</p><h4>Tasks</h4><p>Controls recorder and library-sync cadence and shows scheduler status.</p><h4>Tracking</h4><p>Inline now — each card on the <b>Users</b> and <b>Libraries</b> pages has a Tracking toggle. Turning a source off stops new recording/sync for it; history is kept.</p><h4>Maintenance</h4><p>Backups, restores, Playback Reporting/Jellystat imports, and duplicate-play repair.</p><h4>Documentation</h4><p>This guide explains the whole app and should be the first place to check after an upgrade or when onboarding another admin.</p><h4>Logs</h4><p>Use logs to investigate connection failures, bot issues, task errors, and background jobs.</p>`},
  seerr:{title:"Seerr administration",body:`<p>Marquee's <b>Seerr</b> section is an admin companion to Seerr. It is designed around Seerr's documented API-key authentication and admin permission model.</p><div class="doc-grid"><div class="doc-card"><b>Connection</b><p class="muted">Test URL/API key and display the current Seerr instance.</p></div><div class="doc-card"><b>Requests</b><p class="muted">Review recent requests and approve or decline pending requests.</p></div><div class="doc-card"><b>Users</b><p class="muted">View users, inspect request counts, and update numeric permission bitmasks.</p></div><div class="doc-card"><b>System</b><p class="muted">Surface the application title, URL, and version available from Seerr settings.</p></div></div><p class="muted">Seerr's API is documented at docs.seerr.dev. Marquee only performs actions exposed by the connected API and your Seerr permissions control what succeeds.</p>`},
  maintenance:{title:"Maintenance & reliability",body:`<p>Back up the SQLite database before major migrations or imports. Scheduled backups can run automatically and retained copies are visible in Maintenance.</p><p>History imports are designed to preserve live-recorded history. Duplicate-play repair targets split live sessions without rewriting imported history.</p><h4>Upgrade practice</h4><ol><li>Back up the database.</li><li>Deploy the new Marquee container.</li><li>Watch Logs and the status pills for several minutes.</li><li>Test Jellyfin, Discord, and Seerr connections.</li><li>Open a representative Discord panel and verify its buttons.</li></ol>`},
  security:{title:"Security",body:`<p>Do not expose Marquee publicly without authentication. Enable the dashboard password before putting it behind a public hostname or reverse proxy. Treat Jellyfin and Seerr API keys as privileged credentials.</p><p>Marquee masks stored API keys in the UI. Keep backups protected because the database can contain integration configuration and application state.</p>`},
  troubleshooting:{title:"Troubleshooting",body:`<h4>Jellyfin is red</h4><p>Confirm the internal URL is reachable <i>from the Marquee container</i>, not just from your browser. Test the saved API key.</p><h4>Discord bot is offline</h4><p>Check the token in Settings, Connection, Discord bot: it says whether Discord accepted it. Saving a new token reconnects the bot without a restart. A container's <code>DISCORD_TOKEN</code> variable wins over Settings when it is set. Then check the bot appears in Discord and can see the channel.</p><h4>Buttons work in preview but not in Discord</h4><p>Confirm the panel was saved after the button changes and that the bot is still connected. The interaction custom ID must resolve to an active stored action.</p><h4>Seerr will not connect</h4><p>Use the base URL only, confirm the API key is an administrator-capable key, and check Logs for the exact HTTP status returned by Seerr.</p><h4>Stats look stale</h4><p>Check Tasks and Logs, then run a library sync. Recorder and library-sync intervals are configurable under Settings.</p>`}
};
function loadDocs(section="overview") {
  const body=$("#docs-body"); if(!body) return; const d=DOCS[section]||DOCS.overview; body.innerHTML=`<h3>${escapeHtml(d.title)}</h3>${d.body}`; $$(".doc-nav button").forEach(b=>b.classList.toggle("on",b.dataset.doc===section));
}
function loadDocumentation(){ loadDocs("overview"); }
/* ------------------------------------------------------------- settings */
function npSlimList(ss) {
  if (!ss || !ss.length) return '<p class="muted">Nothing playing.</p>';
  return ss.map((n) => `<div class="np-slim">${n.poster ? `<img loading="lazy" decoding="async" src="${escapeHtml(n.poster)}" onerror="this.style.display='none'">` : ""}
    <div class="m"><b>${n.state_icon || "▶"} ${escapeHtml(n.display_title)}</b>
    <span class="muted" style="font-size:12px">${escapeHtml(n.user)} · ${n.percent}% · ${escapeHtml(n.position_h)} / ${escapeHtml(n.runtime_h)}</span></div></div>`).join("");
}
function sparkline(rows) {
  const map = {}; (rows || []).forEach((r) => (map[r.day] = r.plays));
  const days = []; const now = new Date();
  for (let i = 13; i >= 0; i--) { const dt = new Date(now); dt.setDate(now.getDate() - i); const k = dt.toISOString().slice(0, 10); days.push({ k, v: map[k] || 0 }); }
  const max = Math.max(1, ...days.map((x) => x.v));
  const W = 280, H = 70, bw = W / days.length;
  const bars = days.map((x, i) => { const h = Math.round((H - 6) * x.v / max); return `<rect x="${(i * bw + 2).toFixed(1)}" y="${(H - h).toFixed(1)}" width="${(bw - 4).toFixed(1)}" height="${h}" rx="2"><title>${x.k}: ${x.v}</title></rect>`; }).join("");
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${bars}</svg><div class="spark-x">${days[0].k.slice(5)} → ${days[13].k.slice(5)}</div>`;
}
function dashStorage(storage) {
  const ps = (storage && storage.paths) || [];
  if (!ps.length) return '<p class="muted">No volumes.</p>';
  return ps.map((pp) => pp.available
    ? `<div class="storage-row"><div class="sr-head"><b>${escapeHtml(pp.label)}</b><span class="muted">${pp.free_h} free of ${pp.total_h}</span></div>${hfBar(pp.percent)}</div>`
    : `<div class="storage-row"><b>${escapeHtml(pp.label)}</b> <span class="muted">unavailable</span></div>`).join("");
}
function rankList(items) {
  if (!items || !items.length) return '<p class="muted">No plays recorded yet.</p>';
  return items.map((it, i) => `<div class="rank"><span class="n">${i + 1}</span>${it.image ? `<img loading="lazy" decoding="async" class="rk-img" src="${escapeHtml(it.image)}" onerror="this.remove()">` : ""}<span class="t">${escapeHtml(it.title || "?")}</span><span class="v">${it.plays}× · ${fmtHours(it.secs)}</span></div>`).join("");
}
function userRank(us) {
  if (!us || !us.length) return '<p class="muted">No plays recorded yet.</p>';
  return us.map((u, i) => `<div class="rank"><span class="n">${i + 1}</span><span class="t">${escapeHtml(u.user_name || "?")}</span><span class="v">${u.plays}× · ${fmtHours(u.secs)}</span></div>`).join("");
}
function activityList(rows) {
  if (!rows || !rows.length) return '<p class="muted">No activity recorded yet — it fills in as people watch.</p>';
  return rows.map((r) => {
    const per = pctOf(r.position_ticks, r.runtime_ticks);
    const right = r.active ? '<span class="live">● live</span>' : tsAgo(r.last_seen || r.started_at);
    return `<div class="act"><span class="who">${escapeHtml(r.user_name || "?")}</span><span class="ttl">${escapeHtml(r.display_title || "?")} <span class="muted">${per}%</span></span><span class="when">${right}</span></div>`;
  }).join("");
}
function posterRow(items) {
  if (!items || !items.length) return '<p class="muted">Nothing recently added.</p>';
  return '<div class="poster-row">' + items.map((it) => `<div class="poster">${it.poster ? `<img loading="lazy" decoding="async" src="${escapeHtml(it.poster)}" onerror="this.style.visibility='hidden'">` : '<div style="width:92px;height:138px"></div>'}<div class="pt">${escapeHtml(it.name || "")}</div><div class="py">${it.year || ""} · ${escapeHtml(it.type || "")}</div></div>`).join("") + "</div>";
}

/* ------------------------------------------------------------- settings */
let _hourFmt = "24";
function setHourFmt(v) {
  _hourFmt = v === "12" ? "12" : "24";
  HOUR12 = _hourFmt === "12";
  $$("#hour-seg .seg-b").forEach((b) => b.classList.toggle("on", b.dataset.hf === _hourFmt));
}
let _setTab = "connection";
function setSettingsTab(name) {
  _setTab = name;
  $$("#set-tabs .set-tab").forEach((b) => b.classList.toggle("on", b.dataset.settab === name));
  $$(".set-sections > .set-card").forEach((c) => c.classList.toggle("hidden", c.dataset.settab !== name));
  if (name === "server") loadServerTab();
  if (name === "drives") loadDrivesTab();
  if (name === "tasks") loadLiveStatus();
  if (name === "updates" && typeof upOpen === "function") upOpen();
}
async function loadServerTab() {
  loadSrvSystem();
  loadSrvPlugins();
  loadSrvTasks();
}
async function loadSrvSystem() {
  const box = $("#srv-system"); if (!box) return;
  box.innerHTML = '<div class="spinner"></div>';
  let d;
  try { d = await api("GET", "/jellyfin/system"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (!d || !Object.keys(d).length) { box.innerHTML = emptyState("info", "No system info — check the Jellyfin connection."); return; }
  const rows = [
    ["Server", d.ServerName], ["Version", d.Version], ["Product", d.ProductName],
    ["Operating system", d.OperatingSystemDisplayName || d.OperatingSystem],
    ["Architecture", d.SystemArchitecture], ["Server ID", d.Id],
    ["Local address", d.LocalAddress],
    ["Pending restart", d.HasPendingRestart ? "yes" : "no"],
    ["Can self-restart", d.CanSelfRestart ? "yes" : "no"],
    ["Package", d.PackageName],
  ].filter(([, v]) => v != null && v !== "");
  const pending = d.HasPendingRestart
    ? `<div class="banner warn" style="margin-bottom:14px">${icon("alert")} <span>This Jellyfin server has a <b>pending restart</b> — restart it to finish applying updates/plugins.</span></div>`
    : "";
  box.innerHTML = pending + `<table class="tbl kv">${rows.map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td>${escapeHtml(String(v))}</td></tr>`).join("")}</table>
    <div class="row" style="margin-top:14px">
      <button class="btn" id="srv-scan">${icon("refresh")} Scan all libraries</button>
      <button class="btn danger" id="srv-restart">Restart server</button>
      <button class="btn danger" id="srv-shutdown">Shut down server</button>
      <span id="srv-power-result" class="test-result"></span>
    </div>`;
  const power = (action, msg, okMsg) => async () => {
    if (!confirm(msg)) return;
    const el = $("#srv-power-result"); el.textContent = "Sending…"; el.className = "test-result";
    try { await api("POST", "/jellyfin/" + action); el.textContent = okMsg; el.className = "test-result ok"; toast(okMsg); }
    catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
  };
  $("#srv-scan").onclick = power("scan", "Trigger a scan of all Jellyfin libraries now?", "✓ Library scan started");
  $("#srv-restart").onclick = power("restart", "Restart the Jellyfin server now? Any active streams will be interrupted.", "✓ Restart requested");
  $("#srv-shutdown").onclick = power("shutdown", "Shut down the Jellyfin server now? It won't restart until started manually.", "✓ Shutdown requested");
}
async function loadSrvPlugins() {
  const box = $("#srv-plugins"); if (!box) return;
  box.innerHTML = '<div class="spinner"></div>';
  let d;
  try { d = await api("GET", "/jellyfin/plugins"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const ps = (d.plugins || []).slice().sort((a, b) => (a.Name || "").localeCompare(b.Name || ""));
  if (!ps.length) { box.innerHTML = emptyState("layers", "No plugins installed."); return; }
  box.innerHTML = `<div class="plug-list">${ps.map((p) => {
    const active = (p.Status || "Active") === "Active";
    return `<div class="plug"><span class="plug-dot ${active ? "on" : "off"}"></span>
      <div class="plug-main"><div class="plug-name">${escapeHtml(p.Name || "?")} <span class="muted plug-ver">v${escapeHtml(String(p.Version || "?"))}</span></div>
      ${p.Description ? `<div class="muted plug-desc">${escapeHtml(p.Description)}</div>` : ""}</div>
      <span class="pill-sm ${active ? "dir" : ""}">${escapeHtml(p.Status || "Active")}</span></div>`;
  }).join("")}</div>`;
}
let _srvTasksTimer = null;
async function loadSrvTasks() {
  const box = $("#srv-tasks"); if (!box) return;
  if (!box.children.length) box.innerHTML = '<div class="spinner"></div>';
  let d;
  try { d = await api("GET", "/jellyfin/tasks"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const tasks = (d.tasks || []).slice().sort((a, b) => (a.Category || "").localeCompare(b.Category || "") || (a.Name || "").localeCompare(b.Name || ""));
  if (!tasks.length) { box.innerHTML = emptyState("clock", "No scheduled tasks."); return; }
  const anyRunning = tasks.some((t) => t.State === "Running");
  box.innerHTML = tasks.map((t) => {
    const running = t.State === "Running";
    const pct = running && t.CurrentProgressPercentage != null ? Math.round(t.CurrentProgressPercentage) : null;
    const last = t.LastExecutionResult || {};
    const lastTxt = last.Status ? `${escapeHtml(last.Status)}${last.EndTimeUtc ? " · " + tsAgo(last.EndTimeUtc) : ""}` : "never run";
    return `<div class="srv-task">
      <div class="srv-task-main"><div class="srv-task-name">${escapeHtml(t.Name || "?")}${running ? ` <span class="live">● ${pct != null ? pct + "%" : "running"}</span>` : ""}</div>
      <div class="muted srv-task-meta">${escapeHtml(t.Category || "")} · last: ${lastTxt}</div>
      ${running && pct != null ? `<div class="srv-prog"><span style="width:${pct}%"></span></div>` : ""}</div>
      ${running
        ? `<button class="btn sm danger" data-stoptask="${escapeHtml(t.Id)}">Stop</button>`
        : `<button class="btn sm" data-runtask="${escapeHtml(t.Id)}">Run</button>`}
    </div>`;
  }).join("");
  $$("[data-runtask]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api("POST", `/jellyfin/tasks/${encodeURIComponent(b.dataset.runtask)}/run`); toast("Task started"); setTimeout(loadSrvTasks, 700); }
    catch (e) { toast(e.message, "bad"); b.disabled = false; }
  }));
  $$("[data-stoptask]").forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/jellyfin/tasks/${encodeURIComponent(b.dataset.stoptask)}/stop`); toast("Task stopped"); setTimeout(loadSrvTasks, 700); }
    catch (e) { toast(e.message, "bad"); }
  }));
  // auto-refresh while any task is running (and only while on the Server tab)
  clearTimeout(_srvTasksTimer);
  const onServer = _setTab === "server" && $("#view-settings") && $("#view-settings").classList.contains("active");
  if (anyRunning && onServer) _srvTasksTimer = setTimeout(loadSrvTasks, 2500);
}
async function loadSettings() {
  setSettingsTab(_setTab);
  let s;
  try { s = await api("GET", "/settings"); } catch (e) { toast(e.message, "bad"); return; }
  $("#s-internal").value = s.jellyfin_internal_url || "";
  $("#s-public").value = s.jellyfin_public_url || "";
  $("#s-apikey").value = "";
  $("#s-apikey").placeholder = s.has_api_key ? "•••••• (unchanged)" : "not set";
  renderJfCred(s.jellyfin_credential);
  $("#s-deeplink").value = s.deep_link_template || "";
  if ($("#s-linklabel")) $("#s-linklabel").value = s.link_label || "";
  $("#s-paths").value = (s.storage_paths || []).join(", ");
  $("#s-geolite").value = s.geolite_db_path || "";
  $("#s-seerr-url").value = s.seerr_url || "";
  $("#s-seerr-key").value = "";
  $("#s-seerr-key").placeholder = s.has_seerr_api_key ? "•••••• (unchanged)" : "not set";
  $("#s-interval").value = s.default_interval || 30;
  $("#s-tz").value = s.tz || "UTC";
  $("#s-recint").value = s.recorder_interval || 20;
  $("#s-libhrs").value = s.library_sync_hours || 6;
  $("#s-backuphrs").value = s.backup_hours != null ? s.backup_hours : 0;
  $("#s-backupkeep").value = s.backup_keep || 7;
  setHourFmt(s.hour_format);
  setServerType(s.server_type);
  loadTasks();
  loadBackups();
  loadKeys();
  loadAuthUI();
  loadLogs();
  loadDiscordSettings();
}
async function loadAuthUI() {
  const body = $("#auth-body"), badge = $("#auth-badge");
  if (!body) return;
  let st;
  try { st = await api("GET", "/auth/status"); } catch (e) { return; }
  if (badge) { badge.textContent = st.enabled ? "● login on" : "● open"; badge.className = "pill " + (st.enabled ? "ok" : "warn"); }
  const openWarn = $(".set-warn");  // "Without a password, anyone on your network…"
  if (openWarn) openWarn.hidden = Boolean(st.enabled);
  const minLen = st.min_length || 10;
  const weakNote = st.weak
    ? `<div class="banner warn">${icon("alert")} <span>Your password is shorter than ${minLen} characters. Choose a longer one, especially since Marquee can be reached from outside your home.</span></div>`
    : "";
  if (!st.enabled) {
    body.innerHTML = `<div class="row">
        <div class="field grow"><label>New password</label><input id="auth-new" type="password" autocomplete="new-password" placeholder="at least ${minLen} characters" /></div>
        <div class="field grow"><label>Confirm</label><input id="auth-confirm" type="password" autocomplete="new-password" /></div>
      </div><div class="hero-send"><button id="auth-enable" class="btn primary"><span data-icon="lock"></span> Enable login</button></div>`;
  } else {
    body.innerHTML = `${weakNote}<div class="row">
        <div class="field grow"><label>Current password</label><input id="auth-cur" type="password" autocomplete="current-password" /></div>
        <div class="field grow"><label>New password</label><input id="auth-new" type="password" autocomplete="new-password" placeholder="at least ${minLen} characters" /></div>
        <div class="field grow"><label>Confirm</label><input id="auth-confirm" type="password" autocomplete="new-password" /></div>
      </div><div class="hero-send"><button id="auth-change" class="btn primary">Change password</button><button id="auth-disable" class="btn danger">Disable login</button><button id="auth-logout" class="btn">Log out</button></div>`;
  }
  body.querySelectorAll("[data-icon]").forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
  const val = (id) => { const el = $("#" + id); return el ? el.value : ""; };
  const enable = $("#auth-enable");
  if (enable) enable.onclick = async () => {
    const np = val("auth-new");
    if (np.length < minLen) return toast(`Use at least ${minLen} characters`, "bad");
    if (np !== val("auth-confirm")) return toast("Passwords don't match", "bad");
    try { await api("POST", "/auth/password", { new_password: np }); toast("Login enabled"); loadAuthUI(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const change = $("#auth-change");
  if (change) change.onclick = async () => {
    const np = val("auth-new");
    if (!val("auth-cur")) return toast("Enter your current password", "bad");
    if (!np) return toast("Enter a new password", "bad");
    if (np.length < minLen) return toast(`Use at least ${minLen} characters`, "bad");
    if (np !== val("auth-confirm")) return toast("Passwords don't match", "bad");
    try { await api("POST", "/auth/password", { new_password: np, current_password: val("auth-cur") }); toast("Password changed. Other devices are signed out."); loadAuthUI(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const disable = $("#auth-disable");
  if (disable) disable.onclick = async () => {
    if (!val("auth-cur")) return toast("Enter your current password", "bad");
    if (!confirm("Disable login? The dashboard will be open to anyone who can reach it.")) return;
    try { await api("POST", "/auth/password", { new_password: "", current_password: val("auth-cur") }); toast("Login disabled"); loadAuthUI(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const logout = $("#auth-logout");
  if (logout) logout.onclick = async () => { try { await api("POST", "/auth/logout"); } catch (e) {} location.href = "/login"; };
}
// Marquee is for Jellyfin only: the setting is always "jellyfin".
let _serverType = "jellyfin";
function setServerType() { _serverType = "jellyfin"; }
async function loadKeys() {
  const box = $("#keys-list");
  if (!box) return;
  let d;
  try { d = await api("GET", "/keys"); } catch (e) { box.innerHTML = ""; return; }
  const ks = d.keys || [];
  if (!ks.length) { box.innerHTML = '<p class="muted">No API keys.</p>'; return; }
  box.innerHTML = ks.map((k) => `<div class="wh-row"><div class="wh-main"><div class="wh-name">${escapeHtml(k.name)}</div><div class="muted wh-url">${escapeHtml(k.masked || "")} · created ${escapeHtml(fmtDate(k.created_at))}${k.last_used ? " · used " + tsAgo(k.last_used) : ""}</div></div><button class="btn sm danger" data-delkey="${k.id}">Delete</button></div>`).join("");
  $$("[data-delkey]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this API key? Any tool using it will stop working.")) return;
    try { await api("DELETE", "/keys/" + b.dataset.delkey); toast("Key deleted"); loadKeys(); }
    catch (e) { toast(e.message, "bad"); }
  }));
}
async function createKey() {
  const name = prompt("Name this API key (e.g. 'home-assistant'):", "");
  if (name === null) return;
  try {
    const r = await api("POST", "/keys", { name: name.trim() });
    prompt("Copy your new API key now — it won't be shown again:", r.key);
    loadKeys();
  } catch (e) { toast(e.message, "bad"); }
}
function settingsBody() {
  return {
    jellyfin_internal_url: $("#s-internal").value.trim(),
    jellyfin_public_url: $("#s-public").value.trim(),
    jellyfin_api_key: $("#s-apikey").value || null,
    deep_link_template: $("#s-deeplink").value.trim(),
    link_label: ($("#s-linklabel") && $("#s-linklabel").value.trim()) || "",
    storage_paths: $("#s-paths").value.split(",").map((x) => x.trim()).filter(Boolean),
    // Admins are saved with the Discord bot card (/api/discord/config); left out, they stay as they are.
    default_interval: parseInt($("#s-interval").value || "30", 10),
    tz: $("#s-tz").value.trim() || "UTC",
    hour_format: _hourFmt,
    recorder_interval: parseInt($("#s-recint").value || "20", 10),
    library_sync_hours: parseInt($("#s-libhrs").value || "6", 10),
    backup_hours: parseInt($("#s-backuphrs").value || "0", 10),
    backup_keep: parseInt($("#s-backupkeep").value || "7", 10),
    server_type: _serverType,
    geolite_db_path: $("#s-geolite").value.trim(),
    seerr_url: $("#s-seerr-url").value.trim(),
    seerr_api_key: $("#s-seerr-key").value || null,
  };
}
async function loadBackups() {
  const box = $("#backup-files");
  if (!box) return;
  let d;
  try { d = await api("GET", "/backup/files"); } catch (e) { box.innerHTML = ""; return; }
  const files = d.files || [];
  if (!files.length) { box.innerHTML = '<p class="muted">No server-side backups yet.</p>'; return; }
  box.innerHTML = files.map((f) => `<div class="wh-row"><div class="wh-main"><div class="wh-name">${escapeHtml(f.name)}</div><div class="muted wh-url">${humanBytes(f.size)} · ${escapeHtml(fmtDate(f.mtime))}</div></div>
    <div class="row" style="margin:0"><a class="btn sm" href="/api/backup/file/${encodeURIComponent(f.name)}">Download</a><button class="btn sm" data-restore="${escapeHtml(f.name)}">Restore</button><button class="btn sm danger" data-delbk="${escapeHtml(f.name)}">Delete</button></div></div>`).join("");
  $$("[data-restore]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Restore this backup? It REPLACES the current database. This can't be undone.")) return;
    try { await api("POST", "/backup/restore/" + encodeURIComponent(b.dataset.restore)); toast("Database restored — reloading…"); setTimeout(() => location.reload(), 1200); }
    catch (e) { toast(e.message, "bad"); }
  }));
  $$("[data-delbk]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this backup file?")) return;
    try { await api("DELETE", "/backup/file/" + encodeURIComponent(b.dataset.delbk)); toast("Backup deleted"); loadBackups(); }
    catch (e) { toast(e.message, "bad"); }
  }));
}
/* Marquee's own Jellyfin API key (1.0.1). Once it has switched: one quiet line. While it's still a
   sign-in it couldn't switch (or not an admin): the server's sentence, and Switch now when it can.
   The paste-a-key field is the Jellyfin API key field right below. Otherwise nothing shows. */
function renderJfCred(c) {
  const box = $("#jf-cred"); if (!box) return;
  c = c || {};
  const st = c.status || "";
  if (c.kind === "api_key" && (st === "switched" || st === "left_alone")) {
    box.className = "jf-cred ok"; box.hidden = false;
    box.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg><span>${escapeHtml(c.message || "Marquee uses its own Jellyfin API key.")}</span>`;
    return;
  }
  if (st === "failed" || st === "not_admin") {
    box.className = "jf-cred warn"; box.hidden = false;
    box.innerHTML = `<span class="jf-cred-msg">${escapeHtml(c.message || "Marquee is signed in to Jellyfin instead of using an API key. Paste an API key below.")}</span>` +
      (c.can_switch ? '<button type="button" class="btn sm" id="jf-cred-switch">Switch now</button>' : "") +
      '<span class="test-result" id="jf-cred-result" role="status"></span>';
    const b = $("#jf-cred-switch");
    if (b) b.onclick = async () => {
      b.disabled = true; b.textContent = "Switching…";
      try { renderJfCred(await api("POST", "/jellyfin/credential/switch")); }
      catch (e) { b.disabled = false; b.textContent = "Switch now"; const r = $("#jf-cred-result"); if (r) { r.className = "test-result bad"; r.textContent = e.message; } }
    };
    return;
  }
  box.hidden = true; box.innerHTML = "";
}
// Right after a save the check is still running ("unknown"): look again a moment later.
function recheckJfCred(c) {
  if (!c || c.kind !== "unknown") return;
  [1500, 4000].forEach((ms) => setTimeout(async () => { try { renderJfCred(await api("GET", "/jellyfin/credential")); } catch (e) {} }, ms));
}
async function saveSettings() {
  const el = $("#save-result");
  if (el) { el.textContent = "Saving…"; el.className = "test-result"; }
  try {
    const saved = await api("POST", "/settings", settingsBody());
    if (saved && saved.jellyfin_credential) { renderJfCred(saved.jellyfin_credential); recheckJfCred(saved.jellyfin_credential); }
    if (el) { el.textContent = "✓ Saved"; el.className = "test-result ok"; }
    toast("Settings saved");
    pollHealth();
    loadTasks();
  } catch (e) {
    if (el) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
    toast("Save failed: " + e.message, "bad");
  }
}
async function loadTasks() {
  const box = $("#tasks-list");
  if (!box) return;
  let d;
  try { d = await api("GET", "/tasks"); } catch (e) { box.innerHTML = ""; return; }
  box.innerHTML = (d.tasks || []).map((t) => `<div class="task">
    <div class="task-main"><div class="task-name">${escapeHtml(t.name)}${t.running ? ' <span class="live">● running</span>' : ""}</div>
    <div class="muted task-desc">${escapeHtml(t.desc)}</div></div>
    <div class="task-meta"><span class="muted">${escapeHtml(t.interval)}</span><span class="task-last">last run ${t.last_run ? tsAgo(t.last_run) : "never"}</span></div>
    ${t.runnable ? `<button class="btn task-run" data-task="${escapeHtml(t.key)}"${t.running ? " disabled" : ""}>Run now</button>` : '<span class="task-auto muted">automatic</span>'}
  </div>`).join("");
  $$(".task-run").forEach((b) => (b.onclick = async () => {
    b.disabled = true; b.textContent = "Running…";
    try { await api("POST", "/tasks/run", { task: b.dataset.task }); toast("Task started"); setTimeout(loadTasks, 800); }
    catch (e) { toast(e.message, "bad"); b.disabled = false; b.textContent = "Run now"; }
  }));
}
async function loadLogs() {
  const box = $("#logs-view");
  if (!box) return;
  const level = ($("#log-level") && $("#log-level").value) || "ALL";
  let d;
  try { d = await api("GET", "/logs?limit=200&level=" + level); } catch (e) { box.innerHTML = ""; return; }
  const lines = d.lines || [];
  if (!lines.length) { box.innerHTML = '<div class="muted" style="padding:8px">No log lines.</div>'; return; }
  box.innerHTML = lines.map((l) => `<div class="log-line lv-${escapeHtml((l.level || "").toLowerCase())}"><span class="log-t">${escapeHtml(fmtDate(l.time))}</span><span class="log-lv">${escapeHtml(l.level)}</span><span class="log-nm">${escapeHtml(l.name)}</span><span class="log-msg">${escapeHtml(l.msg)}</span></div>`).join("");
}

/* ---- about ---- */
// Marquee's home on GitHub: source, releases, licence and where to report a problem.
const MX_REPO = "https://github.com/DesyncStudios/Marquee";
async function loadAbout() {
  const box = $("#about-content");
  if (!box) return;
  box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/about"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const rows = [
    ["Version", d.version],
    ["Python", d.python],
    ["Platform", d.platform],
    ["Discord bot", d.bot_connected ? "connected" : "not connected"],
    ["Recorded playbacks", d.total_playbacks != null ? d.total_playbacks : "—"],
  ];
  const links = (d.links || []).map((l) => `<a class="btn" href="${escapeHtml(l.url)}" target="_blank" rel="noopener">${escapeHtml(l.label)}</a>`).join(" ");
  const repo = [["Source code", MX_REPO], ["Latest release", MX_REPO + "/releases/latest"], ["Licence", MX_REPO + "/blob/main/LICENSE"], ["Report a problem", MX_REPO + "/issues"]]
    .map(([t, u]) => `<a class="btn" href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`).join(" ");
  box.innerHTML = `<div class="about-card">
    <div class="about-brand"><img loading="lazy" decoding="async" src="/static/img/marquee-full.svg?v=58" width="48" height="48" alt=""><div><h3>${escapeHtml(d.name || "Marquee")}</h3><div class="muted">${escapeHtml(d.tagline || "")}</div></div></div>
    <p class="about-desc">${escapeHtml(d.description || "")}</p>
    <table class="tbl kv">${rows.map(([k, v]) => `<tr><td>${k}</td><td>${escapeHtml(String(v))}</td></tr>`).join("")}</table>
    <h4 class="about-sub">Marquee on GitHub</h4>
    <div class="row about-links">${repo}</div>
    <div class="row" style="margin-top:14px">${links}</div>
    <div class="about-maker">
      <span class="muted">Made by</span>
      <img class="desync-mark desync-on-dark" src="/static/img/desync_wordmark_white.png?v=67" width="188" height="48" alt="Desync Studios">
      <img class="desync-mark desync-on-light" src="/static/img/desync_wordmark_black.png?v=67" width="188" height="48" alt="Desync Studios">
      <span class="muted about-copy">${escapeHtml(d.copyright || "© 2026 Desync Studios")}</span>
    </div>
  </div>`;
}

/* ---- broadcast (Jellytoast) ---- */
function bcAppearance() {
  return {
    BackgroundColor: $("#bc-bg-t").value.trim() || "#1f1f23",
    TextColor: $("#bc-text-t").value.trim() || "#ffffff",
    AccentColor: $("#bc-accent-t").value.trim() || "#00a4dc",
    Position: $("#bc-position").value,
    Size: $("#bc-size").value,
    Animation: $("#bc-anim").value,
    DurationMs: parseInt($("#bc-duration").value || "6000", 10),
    Dismissible: $("#bc-dismissible").checked,
    Icon: { Kind: $("#bc-icon-kind").value, Value: $("#bc-icon-value").value.trim() },
  };
}
function bcBody() {
  const mode = $("#bc-target").value;
  const userIds = mode === "users" ? $$("#bc-user-list input[type=checkbox]").filter((c) => c.checked).map((c) => c.dataset.uid) : [];
  return {
    Title: $("#bc-title").value.trim(),
    Message: $("#bc-message").value.trim(),
    Appearance: bcAppearance(),
    Target: { Mode: mode, UserIds: userIds },
    SendNativeFallback: $("#bc-native").checked,
  };
}
function bcRenderPreview() {
  const a = bcAppearance(), title = $("#bc-title").value || "Toast title", msg = $("#bc-message").value || "Your message appears here.";
  const box = $("#bc-preview");
  if (!box) return;
  let iconHtml = "";
  if (a.Icon.Kind === "emoji" && a.Icon.Value) iconHtml = `<div class="bc-ic">${escapeHtml(a.Icon.Value)}</div>`;
  else if (a.Icon.Kind === "url" && a.Icon.Value) iconHtml = `<div class="bc-ic"><img loading="lazy" decoding="async" src="${escapeHtml(a.Icon.Value)}" onerror="this.remove()"></div>`;
  box.style.background = a.BackgroundColor; box.style.color = a.TextColor;
  box.className = "bc-toast size-" + a.Size;
  box.innerHTML = `<span class="bc-accent" style="background:${escapeHtml(a.AccentColor)}"></span>${iconHtml}<div class="bc-body"><div class="bc-title">${escapeHtml(title)}</div><div class="bc-msg">${escapeHtml(msg)}</div></div>${a.Dismissible ? '<span class="bc-x">×</span>' : ""}`;
}
async function loadBroadcast() {
  bcRenderPreview();
  loadBcSessions();
  loadBcPresets();
}
async function loadBcSessions() {
  const box = $("#bc-sessions"), ul = $("#bc-user-list");
  if (box) box.innerHTML = SKELETON;
  let d;
  try { d = await api("GET", "/toast/sessions"); }
  catch (e) { if (box) box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; if (ul) ul.innerHTML = ""; return; }
  const ss = d.sessions || [];
  if (box) box.innerHTML = ss.length ? ss.map((s) => `<div class="bc-sess"><b>${escapeHtml(s.UserName || "?")}</b> <span class="muted">${escapeHtml(s.Client || "")} · ${escapeHtml(s.DeviceName || "")}</span>${s.NowPlaying ? `<div class="muted">▶ ${escapeHtml(s.NowPlaying)}</div>` : ""}</div>`).join("") : '<p class="muted">No active sessions.</p>';
  // unique users for targeting
  const seen = {}; const users = [];
  ss.forEach((s) => { const id = s.UserId; if (id && !seen[id]) { seen[id] = 1; users.push({ id, name: s.UserName || id }); } });
  if (ul) ul.innerHTML = users.length ? users.map((u) => `<label class="track-row"><input type="checkbox" data-uid="${escapeHtml(u.id)}"><span class="track-name">${escapeHtml(u.name)}</span></label>`).join("") : '<p class="muted">No users online to target.</p>';
}
async function loadBcPresets() {
  const box = $("#bc-presets");
  if (!box) return;
  let d;
  try { d = await api("GET", "/toast/presets"); } catch (e) { box.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  const ps = d.presets || [];
  if (!ps.length) { box.innerHTML = '<p class="muted">No presets saved.</p>'; return; }
  box.innerHTML = ps.map((p) => `<div class="wh-row"><div class="wh-main"><div class="wh-name">${escapeHtml(p.Name || p.Title || "Preset")}</div><div class="muted wh-url">${escapeHtml(p.Title || "")}</div></div><div class="row" style="margin:0"><button class="btn sm" data-sendpreset="${escapeHtml(p.Id)}">Send</button><button class="btn sm danger" data-delpreset="${escapeHtml(p.Id)}">Delete</button></div></div>`).join("");
  $$("[data-sendpreset]").forEach((b) => (b.onclick = async () => {
    try { const r = await api("POST", `/toast/presets/${encodeURIComponent(b.dataset.sendpreset)}/send`); toast(`Sent to ${r.Delivered ?? 0} client(s)`); }
    catch (e) { toast(e.message, "bad"); }
  }));
  $$("[data-delpreset]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this preset?")) return;
    try { await api("DELETE", "/toast/presets/" + encodeURIComponent(b.dataset.delpreset)); toast("Preset deleted"); loadBcPresets(); }
    catch (e) { toast(e.message, "bad"); }
  }));
}
async function sendToast() {
  const el = $("#bc-result");
  const b = bcBody();
  if (!b.Title && !b.Message) { el.textContent = "Add a title or message first."; el.className = "test-result bad"; return; }
  el.textContent = "Sending…"; el.className = "test-result";
  try {
    const r = await api("POST", "/toast/send", b);
    el.textContent = `✓ Delivered to ${r.Delivered ?? 0} of ${r.Subscribers ?? 0} client(s)`;
    el.className = "test-result ok";
    toast("Toast sent");
  } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
}
async function saveToastPreset() {
  const name = prompt("Preset name:", $("#bc-title").value || "");
  if (name === null) return;
  const b = bcBody(); b.Name = name.trim();
  try { await api("POST", "/toast/presets", b); toast("Preset saved"); loadBcPresets(); }
  catch (e) { toast(e.message, "bad"); }
}

/* ---- webhooks ---- */
const WH_EVENT_LABELS = { playback_started: "Playback started", playback_ended: "Playback ended", media_recently_added: "Recently added", storage_alert: "Drive & RAID alert", arr_arrival: "New on the server (Sonarr/Radarr)" };
let _whEditId = null;
/* A Discord address is a secret (1.0.2): the server sends a hint instead, and names the channel and server on request. */
const whIsDiscord = (w) => (typeof w.discord === "boolean" ? w.discord : /discord(app)?\.com\/api\/webhooks\//i.test(w.url || ""));
const _whWhere = {};
function whWhereText(w) {
  if (!whIsDiscord(w)) return w.url || "";
  const i = (_whWhere[w.id] && _whWhere[w.id].ok !== false ? _whWhere[w.id] : null) || w.where;
  if (i && i.channel) return i.server ? `${i.channel} · ${i.server}` : i.channel;
  if (i && i.name) return i.name;
  return w.url_hint || "Discord channel";
}
async function loadWebhooks() {
  const box = $("#webhooks-list");
  if (!box) return;
  let d;
  try { d = await api("GET", "/webhooks"); } catch (e) { box.innerHTML = ""; return; }
  const ws = d.webhooks || [];
  if (!ws.length) { box.innerHTML = '<p class="muted">No webhooks yet.</p>'; return; }
  box.innerHTML = ws.map((w) => {
    const disc = whIsDiscord(w);
    const trig = w.trigger_type === "scheduled" ? `cron ${escapeHtml(w.schedule || "")}` : (WH_EVENT_LABELS[w.event_type] || w.event_type || "event");
    return `<div class="wh-row link" data-wh="${w.id}">
      <span class="wh-dot ${w.enabled ? "on" : ""}"></span>
      <div class="wh-main"><div class="wh-name">${escapeHtml(w.name)} ${disc ? '<span class="pill-sm dir">Discord</span>' : '<span class="pill-sm">Generic</span>'}</div>
      <div class="muted wh-url" data-wh-where="${w.id}">${escapeHtml(whWhereText(w))}</div></div>
      <div class="wh-meta"><span>${escapeHtml(trig)}</span><span class="muted">${w.last_triggered ? "fired " + tsAgo(w.last_triggered) : "never fired"}</span></div>
    </div>`;
  }).join("");
  $$(".wh-row").forEach((r) => (r.onclick = () => { const w = ws.find((x) => x.id == r.dataset.wh); if (w) openWebhookModal(w); }));
  ws.filter((w) => whIsDiscord(w) && !_whWhere[w.id] && !(w.where && w.where.channel)).forEach((w) => api("GET", `/webhooks/${w.id}/discord`).then((i) => {
    _whWhere[w.id] = i;
    const el = document.querySelector(`[data-wh-where="${w.id}"]`); if (el) el.textContent = whWhereText(w);
  }).catch(() => {}));
}
function whSyncTrigger() {
  const scheduled = $("#wh-trigger").value === "scheduled";
  $(".wh-event").classList.toggle("hidden", scheduled);
  $(".wh-sched").classList.toggle("hidden", !scheduled);
  $(".wh-arr").classList.toggle("hidden", scheduled || $("#wh-event").value !== "arr_arrival");
}
function openWebhookModal(w) {
  _whEditId = w ? w.id : null;
  $("#wh-modal-title").textContent = w ? "Edit webhook" : "New webhook";
  $("#wh-name").value = w ? w.name : "";
  // A saved Discord address never comes back: leaving the field empty keeps it.
  $("#wh-url").value = w && !whIsDiscord(w) ? (w.url || "") : "";
  $("#wh-url").placeholder = w && whIsDiscord(w) ? `Saved (${whWhereText(w)}). Paste a new one to change it` : "https://discord.com/api/webhooks/…";
  const f = (w && w.filters) || {};
  $("#wh-source").value = f.source || "";
  $("#wh-tags").value = (f.tags || []).join(", ");
  $("#wh-trigger").value = w ? w.trigger_type : "event";
  $("#wh-event").value = (w && w.event_type) || "playback_started";
  $("#wh-schedule").value = (w && w.schedule) || "";
  $("#wh-method").value = (w && w.method) || "POST";
  $("#wh-retries").value = w ? w.max_retries : 3;
  $("#wh-retry").checked = w ? !!w.retry_on_failure : false;
  $("#wh-enabled").checked = w ? !!w.enabled : true;
  $("#wh-headers").value = w && w.headers ? JSON.stringify(w.headers, null, 2) : "";
  $("#wh-payload").value = w && w.payload ? JSON.stringify(w.payload, null, 2) : "";
  $("#wh-result").textContent = "";
  $("#wh-delete").style.display = w ? "" : "none";
  whSyncTrigger();
  $("#wh-modal").classList.remove("hidden");
}
function closeWebhookModal() { $("#wh-modal").classList.add("hidden"); }
function webhookBody() {
  const parseJSON = (s, label) => { s = s.trim(); if (!s) return null; try { return JSON.parse(s); } catch (e) { throw new Error(label + " is not valid JSON"); } };
  return {
    name: $("#wh-name").value.trim(),
    url: $("#wh-url").value.trim(),
    method: $("#wh-method").value,
    enabled: $("#wh-enabled").checked,
    trigger_type: $("#wh-trigger").value,
    event_type: $("#wh-trigger").value === "event" ? $("#wh-event").value : null,
    schedule: $("#wh-trigger").value === "scheduled" ? $("#wh-schedule").value.trim() : null,
    headers: parseJSON($("#wh-headers").value, "Headers"),
    payload: parseJSON($("#wh-payload").value, "Payload"),
    retry_on_failure: $("#wh-retry").checked,
    max_retries: parseInt($("#wh-retries").value || "3", 10),
    filters: $("#wh-trigger").value === "event" && $("#wh-event").value === "arr_arrival"
      ? { source: $("#wh-source").value, tags: $("#wh-tags").value.split(",").map((t) => t.trim()).filter(Boolean) }
      : null,
  };
}
async function saveWebhook() {
  let body;
  try { body = webhookBody(); } catch (e) { $("#wh-result").textContent = "✗ " + e.message; $("#wh-result").className = "test-result bad"; return; }
  try {
    if (_whEditId) await api("PUT", "/webhooks/" + _whEditId, body);
    else await api("POST", "/webhooks", body);
    toast("Webhook saved"); closeWebhookModal(); loadWebhooks();
  } catch (e) { $("#wh-result").textContent = "✗ " + e.message; $("#wh-result").className = "test-result bad"; }
}
async function deleteWebhook() {
  if (!_whEditId) return;
  try { await api("DELETE", "/webhooks/" + _whEditId); toast("Webhook deleted"); closeWebhookModal(); loadWebhooks(); }
  catch (e) { toast(e.message, "bad"); }
}
async function testWebhook() {
  const el = $("#wh-result");
  if (!_whEditId) { el.textContent = "Save the webhook first, then test."; el.className = "test-result"; return; }
  el.textContent = "Sending test…"; el.className = "test-result";
  try {
    const r = await api("POST", "/webhooks/" + _whEditId + "/test");
    if (r.ok) { el.textContent = "✓ Delivered (HTTP " + r.status + ")"; el.className = "test-result ok"; }
    else { el.textContent = "✗ " + (r.error || "failed"); el.className = "test-result bad"; }
    loadWebhooks();
  } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
}
async function testSeerrConnection(){
  const el=$("#seerr-test-result"); if(!el)return; el.textContent="Testing…";el.className="test-result";
  const url=$("#s-seerr-url").value.trim(), key=$("#s-seerr-key").value;
  try{const r=await api("POST","/seerr/test",{url,api_key:key||null}); if(r.ok){el.textContent=`✓ ${r.title}${r.version?" · v"+r.version:""}`;el.className="test-result ok";}else{el.textContent="✗ "+r.error;el.className="test-result bad";}}catch(e){el.textContent="✗ "+e.message;el.className="test-result bad";}
}
async function testConnection() {
  const el = $("#test-result");
  el.textContent = "Testing…"; el.className = "test-result";
  const b = settingsBody();
  try {
    const r = await api("POST", "/jellyfin/test", { internal_url: b.jellyfin_internal_url, public_url: b.jellyfin_public_url, api_key: b.jellyfin_api_key });
    if (r.ok && r.authed) {
      el.textContent = `✓ ${r.server_name} (v${r.version}) — key OK` + (r.has_public_url ? "" : " · no public URL yet");
      el.className = "test-result ok";
    } else if (r.ok && !r.authed) {
      el.textContent = `Reached ${r.server_name}, but the API key is unauthorized${r.auth_error ? " — " + r.auth_error : ""}`;
      el.className = "test-result bad";
    } else { el.textContent = "✗ " + r.error; el.className = "test-result bad"; }
  } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
}

/* ------------------------------------------------- live sessions (SSE) */
// Home's session cards follow Jellyfin as it reports changes (the server uses
// Jellyfin's websocket, or polls if that's unavailable). Same streams → move
// the bars and clocks in place; a start / stop / pause / new item → redraw.
let _liveES = null;
function _sessKey(n) { return String((n && (n.session_id || n.id)) || "") + "|" + ((n && n.user) || ""); }
function _sessShape(list) {
  return (list || []).map((n) => [_sessKey(n), n.id, n.is_paused ? 1 : 0, n.poster, n.display_title, n.se, n.play_method,
    n.video, n.audio, n.bitrate, n.container, n.device, n.client, n.device_ip].join("~")).join("^");
}
function sessionsHTML(list) {
  return list && list.length ? `<div class="sess-grid">${list.map(sessionCard).join("")}</div>`
    : '<p class="muted" style="margin:0 0 6px">No active sessions found</p>';
}
function renderSessions(list) {
  const box = $("#dash-sessions");
  if (!box) return;
  const shape = _sessShape(list);
  if (box.dataset.shape === shape) {
    const byKey = new Map((list || []).map((n) => [_sessKey(n), n]));
    box.querySelectorAll(".sess-card").forEach((el) => {
      const n = byKey.get(el.dataset.sk);
      if (!n) return;
      const bar = el.querySelector(".sess-bar span"); if (bar) bar.style.width = (n.percent || 0) + "%";
      const t = el.querySelector(".sess-time"); if (t) t.textContent = `${n.position_h || ""} / ${n.runtime_h || ""}`;
      const e = el.querySelector(".sess-ends"); if (e) e.textContent = n.ends_at || "";
    });
  } else {
    box.innerHTML = sessionsHTML(list);
    box.dataset.shape = shape;
  }
  const hs = $("#hs-streams");
  if (hs) {
    hs.textContent = fmtNum((list || []).length);
    const card = hs.closest(".hstat"); if (card) card.classList.toggle("live", (list || []).length > 0);
  }
}
function homeLiveWanted() {
  // Every page shows who is streaming in its top bar, so the feed runs while the window is visible.
  return document.visibilityState === "visible";
}
function startLive() {
  if (_liveES || !window.EventSource || !homeLiveWanted()) return;
  _liveES = new EventSource("/api/live/stream");  // reconnects by itself (server sends retry: 5000)
  _liveES.addEventListener("sessions", (ev) => {
    if (!homeLiveWanted()) { stopLive(); return; }
    let d;
    try { d = JSON.parse(ev.data); } catch (e) { return; }
    mxLive(d);  // mix.js: Home hero, pulse strip, Live server
    if (_dashCache) _dashCache.d.sessions = d.sessions || [];
  });
}
function stopLive() { if (_liveES) { _liveES.close(); _liveES = null; } }
document.addEventListener("visibilitychange", () => (homeLiveWanted() ? startLive() : stopLive()));

/* --------------------------------------------------- drive & RAID health */
const SEV_CLASS = { ok: "ok", info: "info", warn: "warn", crit: "bad" };
const SEV_WORD = { ok: "Healthy", info: "Busy", warn: "Warning", crit: "Needs attention" };
function codeInline(t) { return escapeHtml(t || "").replace(/`([^`]+)`/g, "<code>$1</code>"); }
function healthStrip(h) {
  const sev = SEV_CLASS[h.severity] || "ok";
  const chips = (h.arrays || []).map((a) => `<span class="hchip ${SEV_CLASS[a.severity] || ""}">${escapeHtml(a.name)} · ${escapeHtml((a.level || "").toUpperCase())} · ${escapeHtml(a.size_h || "")} · ${escapeHtml(a.status)}${a.status === "degraded" || a.status === "rebuilding" ? ` ${a.active_disks}/${a.raid_disks}` : ""}</span>`);
  const temps = (h.drives || []).map((d) => d.temp_c).filter((t) => t != null);
  if (temps.length) chips.push(`<span class="hchip${Math.max(...temps) >= (h.temp_warn || 50) ? " warn" : ""}">${Math.round(Math.min(...temps))}–${Math.round(Math.max(...temps))}°C</span>`);
  const sync = (h.arrays || []).find((a) => a.sync_percent != null);
  const bar = sync ? `<div class="hbar"><span style="width:${Number(sync.sync_percent) || 0}%"></span></div><div class="muted small">${escapeHtml(sync.sync_label || "Sync")} ${Math.round(sync.sync_percent)}%${sync.sync_speed_h ? " · " + escapeHtml(sync.sync_speed_h) : ""}${sync.eta_h ? " · ETA " + escapeHtml(sync.eta_h) : ""}</div>` : "";
  return `<div class="health-strip ${sev}"><div class="hs-main"><span class="hs-ic">${icon("drive")}</span><div class="hs-body"><div><b>Drives</b> <span class="muted">· ${escapeHtml(h.summary || "")}</span></div><div class="hchips">${chips.join("")}</div>${bar}</div></div><button class="btn sm" data-open-drives>Details ${icon("chevron")}</button></div>`;
}
async function loadHomeHealth() {
  const box = $("#dash-health");
  if (!box) return;
  let h;
  try { h = await api("GET", "/storage/health"); } catch (e) { return; }
  // Nothing worth a strip until there are arrays (or something is wrong).
  const html = (!h.md_available && h.severity === "ok") ? "" : healthStrip(h);
  window._homeHealthHTML = html;
  const cur = $("#dash-health");
  if (!cur) return;
  cur.innerHTML = html;
  const b = cur.querySelector("[data-open-drives]"); if (b) b.onclick = openDrivesSettings;
}
function openDrivesSettings() {
  _setTab = "drives";
  const nav = document.querySelector('.side-item[data-view="settings"]');
  if (nav) nav.click();
}
function drvMemberChip(m) {
  const cls = m.faulty ? "bad" : m.in_sync ? "ok" : m.spare ? "" : "warn";
  const word = m.faulty ? "faulty" : m.in_sync ? "in sync" : m.spare ? "spare" : "rebuilding";
  return `<span class="hchip ${cls}" title="${escapeHtml((m.flags || []).join(", "))}">${escapeHtml(m.device)} · ${word}</span>`;
}
async function loadDrivesTab() {
  const st = $("#drv-status");
  if (!st) return;
  const _g = (st._gen = (st._gen || 0) + 1);
  let h;
  try { h = await api("GET", "/storage/health"); }
  catch (e) { if (st._gen === _g) st.innerHTML = `<p class="muted bad">${escapeHtml(e.message)}</p>`; return; }
  if (st._gen !== _g) return;
  const badge = $("#drv-badge");
  if (badge) {
    badge.className = "set-live sev-" + (SEV_CLASS[h.severity] || "ok");
    badge.innerHTML = `<span class="status-dot"></span> ${escapeHtml(h.md_available || h.drive_health_available ? SEV_WORD[h.severity] || h.severity : "No arrays yet")}`;
  }
  const p = [];
  (h.hints || []).forEach((x) => p.push(`<div class="banner">${icon("info")} <span>${codeInline(x)}</span></div>`));
  if ((h.arrays || []).length) {
    p.push('<div class="drv-arrays">' + h.arrays.map((a) => {
      const prog = a.sync_percent != null
        ? `<div class="hbar"><span style="width:${Number(a.sync_percent) || 0}%"></span></div><div class="muted small">${escapeHtml(a.sync_label)} ${a.sync_percent}%${a.sync_speed_h ? " · " + escapeHtml(a.sync_speed_h) : ""}${a.eta_h ? " · ETA " + escapeHtml(a.eta_h) : ""}</div>` : "";
      const mism = a.mismatch_cnt ? `<div class="muted small">Last check found ${fmtNum(a.mismatch_cnt)} mismatched sectors</div>` : "";
      return `<div class="drv-array ${SEV_CLASS[a.severity] || ""}"><div class="row between"><b>${escapeHtml(a.name)} <span class="muted">· ${escapeHtml((a.level || "").toUpperCase())} · ${escapeHtml(a.size_h)}</span></b><span class="pill ${SEV_CLASS[a.severity] || ""}">${escapeHtml(a.status)}</span></div><div class="muted small">${a.active_disks} of ${a.raid_disks} drives in sync · state ${escapeHtml(a.array_state)}</div>${prog}${mism}<div class="hchips">${(a.members || []).map(drvMemberChip).join("")}</div></div>`;
    }).join("") + "</div>");
    if ((h.hidden_arrays || []).length) p.push(`<p class="muted small">Hidden: ${h.hidden_arrays.map(escapeHtml).join(", ")} (DSM system/swap mirrors)</p>`);
  }
  if ((h.drives || []).length) {
    // Windows rates each drive itself and has no mdadm arrays: show that verdict instead.
    const rated = !!h.drive_health_available && !(h.arrays || []).length;
    const lastCell = (d) => rated
      ? `<td class="${d.health === "Unhealthy" ? "bad" : d.health === "Warning" ? "warn" : ""}">${escapeHtml(d.health || "—")}${d.status && d.status !== "OK" ? ` <span class="muted">${escapeHtml(d.status)}</span>` : ""}</td>`
      : `<td>${(d.arrays || []).map((m) => escapeHtml(m.array) + (m.faulty ? " (faulty)" : "")).join(", ") || '<span class="muted">—</span>'}</td>`;
    p.push(`<table class="tbl drv-tbl"><thead><tr><th>Drive</th><th>Model</th><th>Size</th><th>Temp</th><th>${rated ? "Health" : "Arrays"}</th></tr></thead><tbody>`
      + h.drives.map((d) => `<tr class="${d.faulty ? "bad" : ""}"><td><b>${escapeHtml(d.name)}</b> <span class="muted">${escapeHtml(d.kind || "")}</span></td><td>${escapeHtml(d.model)}</td><td>${escapeHtml(d.size_h)}</td><td class="${d.temp_c != null && d.temp_c >= (h.temp_warn || 50) ? "warn" : ""}">${d.temp_c != null ? Math.round(d.temp_c) + "°C" : '<span class="muted">—</span>'}</td>${lastCell(d)}</tr>`).join("")
      + "</tbody></table>");
  }
  const vols = ((h.storage || {}).paths || []);
  if (vols.length) {
    p.push('<div class="drv-vols">' + vols.map((v) => `<div class="drv-vol"><div class="row between"><span><b>${escapeHtml(v.label)}</b> <span class="muted">${escapeHtml(v.path)}</span></span><span class="muted">${v.available ? `${escapeHtml(v.free_h)} free of ${escapeHtml(v.total_h)}` : escapeHtml(v.error || "unavailable")}</span></div>${v.available ? `<div class="hbar ${v.percent >= (h.space_warn || 90) ? "warn" : ""}"><span style="width:${v.percent}%"></span></div>` : ""}</div>`).join("") + "</div>");
  }
  p.push(`<p class="muted small">Checked ${escapeHtml(tsAgo(h.last_run || h.updated_at))}.</p>`);
  st.innerHTML = p.join("");

  const al = $("#drv-alerts");
  if (al) {
    const list = h.alerts || [];
    al.innerHTML = list.length ? list.map((a) => `<div class="drv-alert ${SEV_CLASS[a.severity] || ""}"><div class="row between"><b>${escapeHtml(a.title)}</b><span class="muted small">${escapeHtml(tsAgo(a.at))}</span></div><div class="muted">${escapeHtml(a.text)}</div></div>`).join("")
      : '<p class="muted">No alerts yet. Everything that changes shows up here and in your alert channel.</p>';
  }

  const s = h.settings || {};
  $("#drv-mention").value = s.health_alert_mention || "";
  $("#drv-temp").value = s.health_temp_warn || 50;
  $("#drv-space").value = s.health_space_warn || 90;
  $("#drv-interval").value = s.health_interval || 60;
  $("#drv-checks").checked = s.health_notify_checks !== false;
  $("#drv-hide-small").checked = s.health_hide_small_arrays !== false;
  $("#drv-enabled").checked = s.health_enabled !== false;
  const sel = $("#drv-channel");
  if (sel && !sel._filled) {
    let chans = [];
    try { chans = await api("GET", "/channels"); } catch (e) {}
    chans.forEach((c) => { const o = document.createElement("option"); o.value = c.id; o.textContent = `${c.name} — ${c.guild}`; sel.appendChild(o); });
    sel._filled = chans.length > 0;
  }
  if (sel) {
    const want = s.health_alert_channel_id || "";
    if (want && ![...sel.options].some((o) => o.value === want)) { const o = document.createElement("option"); o.value = want; o.textContent = "Channel " + want; sel.appendChild(o); }
    sel.value = want;
  }
}
async function saveDrives() {
  const num = (id, dflt) => { const v = parseInt($(id).value, 10); return Number.isFinite(v) ? v : dflt; };
  const body = {
    health_alert_channel_id: $("#drv-channel").value || "",
    health_alert_mention: $("#drv-mention").value.trim(),
    health_temp_warn: num("#drv-temp", 50),
    health_space_warn: num("#drv-space", 90),
    health_interval: num("#drv-interval", 60),
    health_notify_checks: $("#drv-checks").checked,
    health_hide_small_arrays: $("#drv-hide-small").checked,
    health_enabled: $("#drv-enabled").checked,
  };
  try { await api("POST", "/settings/patch", body); toast("Drive alert settings saved"); loadDrivesTab(); }
  catch (e) { toast(e.message, "bad"); }
}
async function testDrives() {
  try { await api("POST", "/storage/health/test"); toast("Test alert sent"); }
  catch (e) { toast(e.message, "bad"); }
}

/* --------------------------------------------------- live sessions toggle */
async function loadLiveStatus() {
  const el = $("#live-status");
  if (!el) return;
  let s;
  try { s = await api("GET", "/live/status"); } catch (e) { return; }
  const cb = $("#s-live"); if (cb) cb.checked = !!s.enabled;
  if (!s.enabled) el.textContent = "Off — sessions are polled every recorder interval.";
  else if (s.mode === "websocket") el.textContent = `Connected — ${fmtNum(s.messages || 0)} pushes received${s.connected_for != null ? " · up " + fmtLong(s.connected_for) : ""}.`;
  else el.textContent = "Polling for now" + (s.last_error ? ` — websocket: ${s.last_error}` : "") + ". It keeps retrying in the background.";
}
async function toggleLive(e) {
  try { await api("POST", "/settings/patch", { live_sessions: e.target.checked }); toast(e.target.checked ? "Live sessions on" : "Live sessions off"); }
  catch (err) { e.target.checked = !e.target.checked; toast(err.message, "bad"); }
  setTimeout(loadLiveStatus, 1500);
}

/* ------------------------------------------------------------- health */
function setPill(id, text, status) { const el = $("#" + id); el.textContent = text; el.className = "pill " + status; }
async function pollHealth() {
  try {
    const h = await api("GET", "/health");
    if (h.hour_format) HOUR12 = h.hour_format === "12";
    // No token saved at all reads "not set up" rather than "offline" (when the server says so).
    setPill("pill-bot", "● bot", h.bot_ready ? "ok" : h.bot_configured === false ? "" : "bad");
    if (!h.seerr_configured) setPill("pill-seerr", "● seerr", "warn");
    else setPill("pill-seerr", "● seerr", "ok");
    // /health never makes a network call; it reports the last *known* state
    // (null = not known yet, so leave whatever the dashboard set).
    if (!h.jellyfin_configured) setPill("pill-jf", "● jellyfin", "warn");
    else if (h.jellyfin_state === "offline") setPill("pill-jf", "● offline", "bad");
    else if (h.jellyfin_state === "bad_key") setPill("pill-jf", "● bad key", "bad");
    else if (h.jellyfin_state === "ok") setPill("pill-jf", "● jellyfin", "ok");
    if ($("#pill-live")) setPill("pill-live", h.live === "websocket" ? "● live" : "● polling", h.live === "websocket" ? "ok" : "warn");
    const sh = h.storage_health;
    if ($("#pill-disks")) setPill("pill-disks", "● disks", sh === "crit" ? "bad" : sh === "warn" ? "warn" : sh ? "ok" : "warn");
  } catch (e) {}
}

/* --------------------------------------------------------------- init */
async function init() {
  setupNav();
  $$('[data-seerr-modal-close]').forEach((el) => el.addEventListener('click', closeSeerrModal));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSeerrModal(); });
  $$("[data-icon]").forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
  applyTheme(currentTheme());
  bindBuilder();
  const on = (id, ev, fn) => { const el = $("#" + id); if (el) el.addEventListener(ev, fn); };
  on("btn-discord-refresh", "click", () => loadDiscordOverview());
  on("btn-seerr-refresh", "click", loadSeerr);
  $$(".doc-nav button").forEach((b) => b.onclick = () => loadDocs(b.dataset.doc));
  loadDocs("overview");
  on("btn-seerr-test", "click", testSeerrConnection);
  on("btn-new-panel", "click", () => openPanelModal(null));
  on("pm-cancel", "click", closePanelModal);
  on("pm-save", "click", savePanel);
  on("btn-refresh-live", "click", loadLive);
  on("btn-save-settings", "click", saveSettings);
  on("btn-test", "click", testConnection);
  on("users-days", "change", loadUsers);
  on("users-q", "input", renderUsersGrid);
  on("stat-days", "change", loadStatistics);
  on("btn-logs", "click", loadLogs);
  on("log-level", "change", loadLogs);
  on("btn-backup-run", "click", async () => {
    try { const r = await api("POST", "/backup/run"); toast("Backup created: " + r.created); loadBackups(); loadTasks(); }
    catch (e) { toast(e.message, "bad"); }
  });
  on("btn-import-pr", "click", async () => {
    const el = $("#import-result"); const btn = $("#btn-import-pr");
    el.textContent = "Importing… (this can take a moment)"; el.className = "test-result";
    btn.disabled = true;
    try {
      const r = await api("POST", "/import/playback-reporting");
      el.textContent = r.note ? r.note : `✓ Imported ${r.imported} record(s)`;
      el.className = "test-result " + (r.note ? "" : "ok");
      toast(`Imported ${r.imported} record(s)`);
    } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
    btn.disabled = false;
  });
  on("import-js-file", "change", async (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const el = $("#import-js-result");
    el.textContent = "Importing… (large backups take a moment)"; el.className = "test-result";
    try {
      const fd = new FormData(); fd.append("file", f);
      const res = await fetch("/api/import/jellystat", { method: "POST", body: fd });
      const r = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(r.detail || ("HTTP " + res.status));
      el.textContent = r.note ? r.note : `✓ Imported ${r.imported} of ${r.found} record(s)`;
      el.className = "test-result " + (r.note ? "" : "ok");
      toast(`Imported ${r.imported || 0} record(s) from Jellystat`);
    } catch (err) { el.textContent = "✗ " + err.message; el.className = "test-result bad"; }
    e.target.value = "";
  });
  on("btn-dedupe", "click", async () => {
    const el = $("#dedupe-result"), btn = $("#btn-dedupe");
    if (!confirm("Merge duplicate live-recorded plays into single watches? This edits history (imported data is untouched).")) return;
    el.textContent = "Repairing…"; el.className = "test-result"; btn.disabled = true;
    try {
      const r = await api("POST", "/maintenance/dedupe");
      el.textContent = `✓ Merged ${r.merged} duplicate row(s) · ${r.remaining} plays remain`;
      el.className = "test-result ok";
      toast(`Merged ${r.merged} duplicate play(s)`);
    } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
    btn.disabled = false;
  });
  on("btn-import-js-server", "click", async () => {
    const el = $("#import-jss-result"), path = ($("#import-js-path").value || "").trim();
    el.textContent = "Importing…"; el.className = "test-result";
    try {
      const r = await api("POST", "/import/jellystat-file", { path });
      el.textContent = r.note ? r.note : `✓ Imported ${r.imported} of ${r.found} record(s)`;
      el.className = "test-result " + (r.note ? "" : "ok");
      if (!r.note) toast(`Imported ${r.imported} record(s) from Jellystat`);
    } catch (e) { el.textContent = "✗ " + e.message; el.className = "test-result bad"; }
  });
  on("restore-file", "change", async (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const el = $("#restore-result");
    if (!confirm(`Restore from ${f.name}? It REPLACES the current database. This can't be undone.`)) { e.target.value = ""; return; }
    el.textContent = "Uploading…"; el.className = "test-result";
    try {
      const fd = new FormData(); fd.append("file", f);
      const res = await fetch("/api/backup/restore-upload", { method: "POST", body: fd });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || ("HTTP " + res.status));
      el.textContent = "✓ Restored — reloading…"; el.className = "test-result ok";
      setTimeout(() => location.reload(), 1200);
    } catch (err) { el.textContent = "✗ " + err.message; el.className = "test-result bad"; }
    e.target.value = "";
  });
  $$("#hour-seg .seg-b").forEach((b) => (b.onclick = () => setHourFmt(b.dataset.hf)));
  $$("#set-tabs .set-tab").forEach((b) => (b.onclick = () => setSettingsTab(b.dataset.settab)));
  on("btn-srv-refresh", "click", loadServerTab);
  on("btn-new-key", "click", createKey);
  // broadcast (Jellytoast)
  const bcColorPair = (pick, text) => {
    const p = $("#" + pick), t = $("#" + text);
    if (!p || !t) return;
    p.addEventListener("input", () => { t.value = p.value; bcRenderPreview(); });
    t.addEventListener("input", () => { if (/^#[0-9a-fA-F]{6}$/.test(t.value)) p.value = t.value; bcRenderPreview(); });
  };
  bcColorPair("bc-accent", "bc-accent-t");
  bcColorPair("bc-bg", "bc-bg-t");
  bcColorPair("bc-text", "bc-text-t");
  ["bc-title", "bc-message", "bc-position", "bc-size", "bc-anim", "bc-duration", "bc-icon-kind", "bc-icon-value", "bc-dismissible"].forEach((id) => {
    const el = $("#" + id);
    if (el) el.addEventListener("input", bcRenderPreview);
  });
  on("bc-target", "change", () => $(".bc-users").classList.toggle("hidden", $("#bc-target").value !== "users"));
  on("bc-send", "click", sendToast);
  on("bc-save-preset", "click", saveToastPreset);
  on("bc-refresh-sessions", "click", loadBcSessions);
  on("btn-new-webhook", "click", () => openWebhookModal(null));
  on("wh-trigger", "change", whSyncTrigger);
  on("wh-event", "change", whSyncTrigger);
  on("wh-cancel", "click", closeWebhookModal);
  on("wh-save", "click", saveWebhook);
  on("wh-delete", "click", deleteWebhook);
  on("wh-test", "click", testWebhook);
  on("act-type", "change", () => { actPage = 1; reloadActivity(); });
  on("act-limit", "change", () => { actPage = 1; reloadActivity(); });
  let aq;
  on("act-q", "input", () => { clearTimeout(aq); aq = setTimeout(() => { actPage = 1; reloadActivity(); }, 300); });
  $$("#act-mode .seg-b").forEach((b) => (b.onclick = () => { actMode = b.dataset.mode; $$("#act-mode .seg-b").forEach((x) => x.classList.toggle("on", x === b)); actPage = 1; reloadActivity(); }));
  // delegated drill-in: any element with data-open-kind opens a detail page
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-open-kind]");
    if (!el) return;
    openDetail(el.dataset.openKind, el.dataset.openId, el.dataset.openName || "");
  });

  // mobile nav drawer
  const navToggle = $("#nav-toggle"), sidebar = $(".sidebar"), navBackdrop = $("#nav-backdrop");
  const closeNav = () => { if (sidebar) sidebar.classList.remove("open"); if (navBackdrop) navBackdrop.classList.remove("open"); if (navToggle) navToggle.classList.remove("open"); };
  if (navToggle && sidebar) navToggle.addEventListener("click", () => {
    const open = sidebar.classList.toggle("open");
    if (navBackdrop) navBackdrop.classList.toggle("open", open);
    navToggle.classList.toggle("open", open);
  });
  if (navBackdrop) navBackdrop.addEventListener("click", closeNav);
  $$(".side-item").forEach((b) => b.addEventListener("click", closeNav));

  // Marquee no longer installs as a home-screen web app: drop any worker an older version registered.
  if ("serviceWorker" in navigator) {
    try { navigator.serviceWorker.getRegistrations().then((rs) => rs.forEach((r) => r.unregister())).catch(() => {}); } catch (e) {}
  }
  on("drv-save", "click", saveDrives);
  on("drv-test", "click", testDrives);
  on("s-live", "change", toggleLive);
  on("home-cust-cancel", "click", () => $("#home-cust-modal").classList.add("hidden"));
  on("home-cust-save", "click", saveHomeCustomize);
  on("home-cust-reset", "click", () => { _custOrder = WATCH_CARDS.map((c) => c.key); _custHidden = new Set(); renderCustList(); });

  // Home first: the layout is tiny; the token catalog is only for the builder.
  try { window._homeLayout = await api("GET", "/home/layout"); } catch (e) {}
  loadDashboard();
  loadTokenCatalog().catch(() => {});
  pollHealth();
  // Poll only while the tab is visible; catch up at once when it comes back.
  let healthTimer = setInterval(pollHealth, 10000);
  document.addEventListener("visibilitychange", () => {
    clearInterval(healthTimer);
    if (document.visibilityState === "visible") { pollHealth(); healthTimer = setInterval(pollHealth, 10000); }
  });
}
document.addEventListener("DOMContentLoaded", init);
