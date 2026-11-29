// A stand-in for window.pywebview.api, so the setup screens can be opened in a
// plain browser (shell_preview.py serves them). The scenario comes from ?s=...
(() => {
  const params = new URLSearchParams(location.search);
  const S = params.get("s") || "welcome";
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  // The app's version comes from app/__init__.py in the real app; here ?version= sets it.
  const VERSION = params.get("version") || "1.0.0";
  const NEXT = VERSION.replace(/^(\d+)\.(\d+).*/, (_, a, b) => `${a}.${+b + 1}.0`);   // "a newer release" for update screens
  const local = {
    running: false, url: "http://127.0.0.1:8099", lan: false, lan_urls: ["http://192.168.1.42:8099"], port: 8099,
    has_token: false, guild_id: "", jellyfin_url: "", public_url: "", has_key: false,
    data_dir: "C:\\Users\\you\\AppData\\Local\\Marquee",
  };
  const state = {
    version: VERSION, mode: "", remote_url: "", recent: [], local, status: { phase: "idle", message: "" },
    start_with_windows: false, portable: false,
    update: { enabled: true, state: "idle", checked: Date.now() / 1000 - 3 * 3600, current: VERSION, version: "", can_install: true },
  };
  const setLocal = (more) => Object.assign(local, more);
  const cfOff = { enabled: false, has_token: false, hostname: "", tunnel: "", download: { state: "idle" }, problem: "", installed: false, state: "off" };
  const remote = {
    port: 8099, configured_port: 8099, port_moved: false, running: true, password: true, cloudflare: { ...cfOff },
    tailscale: { state: "running", dns: "desk-pc.tail1a2b3.ts.net", ip: "100.101.12.7", https: true, enabled: false },
  };
  const running = () => {
    state.mode = "local";
    setLocal({ running: true, has_token: true, guild_id: "123456789012345678", jellyfin_url: "http://localhost:8096", has_key: true });
  };
  let status = { phase: "starting", title: "Starting Marquee…", message: "The console and the Discord bot are getting ready." };

  switch (S) {
    case "welcome": break;
    case "local": break;
    case "local-none": break;
    case "discord": running(); setLocal({ has_token: false }); break;
    case "local-step": setLocal({ has_key: true, jellyfin_url: "http://localhost:8096" }); break;
    case "local-filled": running(); state.mode = "local"; break;
    case "remote": state.recent = ["http://192.168.1.50:8099", "http://nas.local:8099"]; break;
    case "settings-local": running(); remote.cloudflare = { ...cfOff, enabled: true, has_token: true, hostname: "marquee.example.com", state: "connected", connections: 4, installed: true }; break;
    case "settings-remote": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.recent = [state.remote_url]; break;
    case "settings-update": running(); Object.assign(state.update, { state: "available", version: NEXT, size: 41_900_000, published: "2026-12-04T18:00:00Z",
      notes: "Discord embeds in the new look.\nRemote access checks the tunnel route.\nFaster start on this PC." }); break;
    case "settings-downloading": running(); Object.assign(state.update, { state: "downloading", version: NEXT, size: 41_900_000, done: 17_300_000 }); break;
    case "settings-update-error": running(); Object.assign(state.update, { state: "error", version: NEXT, error: "The download didn't match what GitHub published, so it was deleted. Try again." }); break;
    case "settings-portable": running(); state.portable = true; Object.assign(state.update, { state: "available", version: NEXT, can_install: false }); break;
    case "access": running(); remote.cloudflare = { ...cfOff }; break;
    case "access-on": running();
      remote.cloudflare = { ...cfOff, enabled: true, has_token: true, hostname: "marquee.example.com", state: "connected", connections: 4, installed: true, route: { reaches: true } };
      remote.tailscale = { ...remote.tailscale, enabled: true, url: "https://desk-pc.tail1a2b3.ts.net", served_https: true }; break;
    case "access-nopw": running(); remote.password = false; remote.tailscale = { state: "not_installed" }; break;
    case "access-notrunning": state.mode = "local"; setLocal({ has_key: true }); remote.running = false; break;
    case "starting": state.mode = "local"; break;
    case "error-local": state.mode = "local";
      status = { phase: "error", kind: "local", title: "Marquee didn't start", message: "Ports 8099 to 8118 are all in use" }; break;
    case "error-remote": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099";
      status = { phase: "error", kind: "remote", title: "Can't reach 192.168.1.50:8099", message: "http://192.168.1.50:8099 answered, but not as Marquee." }; break;
    case "reconnecting": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.watch = { up: false, attempts: 7 };
      status = { phase: "reconnecting", kind: "remote", title: "Reconnecting to 192.168.1.50:8099", since: Date.now() / 1000 - 24, attempts: 7,
        message: "192.168.1.50:8099 isn't answering. Marquee keeps trying, and opens it as soon as it's back." }; break;
    case "settings-reconnecting": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.watch = { up: false, attempts: 3 }; break;
    // The server refused the app's token: the app's own sign-in (open it at #signin).
    case "signin": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.recent = [state.remote_url];
      status = { phase: "signin", url: "http://192.168.1.50:8099", name: "Home Media", message: "" }; break;
    // A server older than this app's console (open it at #starting).
    case "server-old": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.recent = [state.remote_url];
      status = { phase: "error", kind: "server_old", url: "http://192.168.1.50:8099", title: "This Marquee server needs an update",
        message: "192.168.1.50:8099 runs Marquee 0.9.0, which is older than this app. Update Marquee on the server, then try again." }; break;
    // A saved server that needs its first-run setup again (open it at #starting).
    case "setup-needed": state.mode = "remote"; state.remote_url = "http://192.168.1.50:8099"; state.recent = [state.remote_url];
      status = { phase: "setup", url: "http://192.168.1.50:8099", name: "Home Media", message: "" }; break;
  }
  state.status = status;
  state.notify = true;
  // Marquee servers "on the network": ?found=0 for none, else one or two.
  const FOUND = [
    { url: "http://192.168.1.50:8099", id: "a1", name: "Home Media", version: VERSION, bot_ready: true, jellyfin_state: "ok", setup_needed: false },
    { url: "http://192.168.1.77:8099", id: "b2", name: "", version: "", bot_ready: false, jellyfin_state: null, setup_needed: false },
  ].slice(0, params.get("found") === null ? 0 : +params.get("found"));

  const api = {
    state: async () => JSON.parse(JSON.stringify(state)),
    detect_jellyfin: async () => { await wait(150); return S === "local-none" ? { found: false } : { found: true, url: "http://localhost:8096", name: "Home Media", version: "10.11.2" }; },
    test_jellyfin: async (url, key) => ({ ok: true, url: url || "http://localhost:8096", name: "Home Media", version: "10.11.2", key_ok: !!key }),
    test_server: async (url) => ({ ok: true, url }),
    jellyfin_sign_in: async (url, user, pw) => { await wait(400); return pw ? { ok: true, url: url || "http://localhost:8096", name: "Home Media", version: "10.11.2", key: "k".repeat(32), key_ok: true }
      : { ok: false, error: "Jellyfin didn't accept that user name and password." }; },
    start_local: async () => ({ ok: true, starting: true }),
    status: async () => status,
    // ?fresh=1: the server needs setup; ?pw=1: it has a password (the right one is "a long phrase").
    connect_remote: async (url, pw) => params.get("fresh") ? { ok: false, code: "setup", url: url || "http://192.168.1.50:8099", name: "Home Media" }
      : params.get("pw") && pw !== "a long phrase" ? (pw ? { ok: false, code: "password", error: "That password isn't right." }
        : { ok: false, code: "need_password", url: url || "http://192.168.1.50:8099", name: "Home Media" })
      : params.get("pw") ? { ok: true } : { ok: false, error: "Nothing answered at http://192.168.1.50:8099." },
    open_current: async (path) => ({ ok: true, path }),
    find_servers: async () => { await wait(700); return JSON.parse(JSON.stringify(FOUND)); },
    // A fresh server's setup (docs/setup-api.md); ?s=srvsetup opens it.
    server_setup: async () => ({ ok: true, done: false, allowed: params.get("refused") ? false : true,
      refusal: params.get("refused") ? { code: "proxy", message: "Open the server's own address (http://<server>:8099) from a computer at home to set it up." } : null,
      claimed: false, mine: false, next: params.get("ssnext") || "jellyfin", steps: {}, server_name: "" }),
    server_detect: async () => { await wait(600); return params.get("nojf")
      ? { ok: true, found: [], tried: [{ url: "http://jellyfin:8096", text: "no such name on this network" }, { url: "http://192.168.1.50:8096", text: "nothing answered" }] }
      : { ok: true, found: [{ url: "http://jellyfin:8096", name: "Home Media", version: "10.11.5", how: "a container named jellyfin on the same Docker network" }], tried: [] }; },
    server_jellyfin: async (u, f) => { await wait(400); return f.method === "signin" && !f.password ? { ok: false, code: "jellyfin", error: "Jellyfin didn't accept that user name and password." }
      : { ok: true, url: f.url, name: "Home Media", version: "10.11.5" }; },
    server_password: async (u, pw, skip) => skip || (pw || "").length >= 10 ? { ok: true, password: !skip } : { ok: false, code: "password", error: "Use at least 10 characters." },
    server_discord: async (u, f, skip) => skip ? { ok: true } : { ok: true, bot: { state: "online", user: "Marquee Bot#1234", invite_url: "https://discord.com/oauth2/authorize?client_id=1" } },
    server_finish: async (u, path) => { state.finished = path || "/"; return { ok: true }; },
    // ?dcnone=1: the server has no bot yet.
    server_discord_config: async () => S === "settings-remote" ? (params.get("dcnone")
      ? { ok: true, has_token: false, token_source: "", guild_id: "", editable: { token: true, guild_id: true, admins: true }, bot: { state: "off" } }
      : { ok: true, has_token: true, token_source: "settings", guild_id: "123456789012345678",
        editable: { token: true, guild_id: true, admins: true }, bot: { state: "online", user: "Marquee Bot#1234" } })
      // Marquee on this PC: its own bot, kept by that Marquee (not running: the app says so).
      : state.mode === "local" ? (!local.running ? { ok: false, running: false }
        : local.has_token ? { ok: true, has_token: true, bot: { state: "online", user: "Marquee Bot#1234" } } : { ok: true, has_token: false, bot: { state: "off" } })
      : { ok: false },
    server_discord_save: async () => ({ ok: true, restarted: true }),
    forget_server: async () => ({ ok: true }),
    reconnect_now: async () => ({ ok: true }),
    set_notify: async (on) => on,
    set_start_with_windows: async (on) => on,
    open_link: async (u) => { (state.opened = state.opened || []).push(u); },
    open_current: async (path) => { state.finished = "console " + (path || "/"); return { ok: true }; }, copy_text: async () => true, open_data_folder: async () => {}, open_log: async () => {}, quit: async () => {},
    remote_status: async () => JSON.parse(JSON.stringify(remote)),
    set_password: async () => ({ ok: true }), cloudflare_on: async () => ({ ok: true }), cloudflare_off: async () => ({ ok: true }),
    tailscale_on: async () => ({ ok: true }), tailscale_off: async () => ({ ok: true }),
    update_status: async () => JSON.parse(JSON.stringify(state.update)),
    check_updates: async () => { await wait(300); state.update.checked = Date.now() / 1000; return JSON.parse(JSON.stringify(state.update)); },
    install_update: async () => ({ ok: true }), cancel_update: async () => ({ ok: true }), dismiss_update: async () => ({ ok: true }),
    download_update_in_browser: async () => ({ ok: true }),
    show_setup: async () => {}, open_in_browser: async () => {},
    log_tail: async () => S === "error-local" ? [
      "2026-12-04 21:14:02  INFO    marquee.desktop: Marquee Desktop starting (data in C:\\Users\\you\\AppData\\Local\\Marquee)",
      "2026-12-04 21:14:03  INFO    marquee.desktop: Starting Marquee on 127.0.0.1:8099",
      "2026-12-04 21:14:03  ERROR   marquee.desktop: Marquee stopped",
      "OSError: Ports 8099 to 8118 are all in use",
    ] : [
      "2026-12-04 21:14:02  INFO    marquee.desktop: Marquee Desktop starting (data in C:\\Users\\you\\AppData\\Local\\Marquee)",
      "2026-12-04 21:14:03  INFO    marquee.desktop: Starting Marquee on 127.0.0.1:8099",
      "2026-12-04 21:14:04  INFO    marquee.db: Database ready (schema 41)",
      "2026-12-04 21:14:04  INFO    marquee.jellyfin: Connected to Home Media (Jellyfin 10.11.2)",
    ],
  };
  state.update.repo = params.get("repo") || "";
  window.pywebview = { api };
  // ?fill=1 types a user name into first start, for renders.
  if (params.get("fill")) window.addEventListener("load", () => setTimeout(() => {
    const u = document.querySelector("#jf-user"), p = document.querySelector("#jf-pass");
    if (u) { u.value = "admin"; p.value = "hunter2hunter2"; }
  }, 900));
  // For tests (desktop/tests/test_shell_flows.py): ?click=found clicks the first server
  // found on the first screen; ?check=1 then writes what's on screen into <body data-check>.
  if (params.get("check")) window.addEventListener("load", () => setTimeout(() => {
    const q = (s) => document.querySelector(s);
    const vis = (s) => !!q(s) && !q(s).hidden;
    const txt = (s) => (q(s) || {}).textContent || "";
    const click = params.get("click");
    if (click === "found") (q("#w-ask:not([hidden]) .srv") || q("#w-found-list .srv")).click();
    if (click === "pc") q("#w-ask-pc").click();
    if (click === "server") q("#w-ask-server").click();
    if (click === "ss-go") q("#ss-go").click();
    if (click === "ss-skip") q("#ss-skip").click();
    if (click === "dc-guided-go") q("#dc-guided-go").click();
    setTimeout(() => {
      document.body.dataset.check = JSON.stringify({
        hash: location.hash, server_pane: vis("#w-server"), jf_pane: vis("#w-jf"),
        local_form: vis("#w-local"), found: (q("#w-found-list") || {children: []}).children.length,
        pw_box: vis("#rm-pw-box"), pw_in_server_pane: !!q("#w-server #rm-pw-box"), focus: (document.activeElement || {}).id || "",
        url: (q("#rm-url") || {}).value, message: txt("#w-rm-result"), local_message: txt("#w-result"),
        screen: (q(".screen.on") || {}).id || "", ss_title: txt("#ss-title"),
        ask_pane: vis("#w-ask"), ask_found: (q("#w-ask-found-list") || {children: []}).children.length, ask_found_shown: vis("#w-ask-found"),
        autostart: !!(q("#w-autostart") || {}).checked, local_warn: vis("#w-local-warn"), docker_steps: !!q("#w-server #w-docker"),
        title: txt("#w-title"), ss_step: (q("#ss-steps li.cur b") || {}).textContent || "", ss_go: txt("#ss-go"),
        ss_skip: vis("#ss-skip") ? txt("#ss-skip") : "", dc_question: txt("#ss-dc .ss-q"),
        token_field_shown: !!q("#ss-dc input"),
        dc_guided: vis("#dc-guided"), dc_guided_go: txt("#dc-guided-go"), dc_guided_state: txt("#dc-guided-state"),
        dc_form: vis("#dc-local") && !!q("#dc-token") && !!q("#dc-token").offsetParent,
        opened: state.opened || [], finished: state.finished || "", st_title: txt("#st-title"), st_err: txt("#st-err"), st_tips: txt("#st-tips"),
        st_log: vis("#st-log"),
        address_open: document.querySelectorAll("#cf-live [data-open], #ts-body [data-open]").length,
        address_copy: document.querySelectorAll("#cf-live [data-copy], #ts-body [data-copy]").length,
        address_text: txt("#cf-live") + " " + txt("#ts-body"),
      });
    }, 1500);
  }, 2000));
})();

