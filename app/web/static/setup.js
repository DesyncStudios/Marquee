/* First-run setup: Jellyfin, then a password, then the Discord bot (optional).
   Drives the same JSON calls as the desktop app (docs/setup-api.md). */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const svg = (d) => `<svg class="mq-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const ICON = {
    chev: svg('<path d="M9 6l6 6-6 6"/>'),
    ext: svg('<path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>'),
    info: svg('<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>'),
    lock: svg('<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>'),
  };
  const pane = $("#pane");
  const LEFT = {
    jellyfin: { title: "Connect your Jellyfin server.",
      lead: "Marquee is a live console and Discord bot for Jellyfin, running on this server. Sign in to Jellyfin once and it starts. A password and the Discord bot come next." },
    password: { title: "Choose who can open it.",
      lead: "Marquee's console is on your network now. A password keeps everyone else out, and you need one before remote access. You type it once on each device." },
    discord: { title: "Add your Discord bot.",
      lead: "It posts now-playing cards and server stats to your Discord server. Optional: Marquee works without it, and you can add it later in Settings." },
    done: { title: "Marquee is ready.",
      lead: "It's reading plays, users and libraries from Jellyfin now. History starts today; Settings, Maintenance can import older plays from Jellystat or Playback Reporting." },
  };
  const ORDER = ["jellyfin", "password", "discord"];
  let S = null;          // the last GET /api/setup
  let bot = null;        // the last Discord view (from the Discord step)

  // ------------------------------------------------------------------ calls
  async function call(method, path, body) {
    const opts = { method, headers: {}, credentials: "same-origin" };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let r;
    try { r = await fetch("/api" + path, opts); }
    catch (e) { throw Object.assign(new Error("Marquee isn't answering. Check that it's still running, then try again."), { code: "network" }); }
    let data = {};
    try { data = await r.json(); } catch (e) { /* no body */ }
    if (!r.ok) {
      if (r.status === 401) { location.href = "/login?next=/setup"; }
      throw Object.assign(new Error(data.error || data.detail || `Marquee answered HTTP ${r.status}.`),
        { code: data.code || "", status: r.status });
    }
    return data;
  }

  /** Handle refusals every step shares; returns true when it took over the page. */
  function common(err) {
    if (err.code === "done") { location.replace("/"); return true; }
    if (err.status === 403 && ["proxy", "public", "host", "origin"].includes(err.code)) {
      showRefused({ code: err.code, message: err.message }); return true;
    }
    return false;
  }

  // ------------------------------------------------------------ the left half
  function renderLeft(step) {
    const info = LEFT[step];
    const st = (S && S.steps) || {};
    const idx = ORDER.indexOf(step);
    $("#l-eyebrow").textContent = step === "done" ? "Set up · done" : `Set up · step ${idx + 1} of 3`;
    $("#l-title").textContent = info.title;
    $("#l-lead").textContent = info.lead;
    const label = { jellyfin: "Jellyfin", password: "Console access", discord: "Discord bot" };
    const status = (name) => {
      const s = st[name] || {};
      if (step === "done" || (s.done && name !== step)) {
        if (name === "jellyfin") return s.name || "connected";
        if (name === "password") return s.set ? "password" : "open";
        const b = (bot && bot.bot) || s.bot || {};
        return b.state === "online" ? "online" : s.skipped || !(bot ? bot.has_token : s.has_token) ? "skipped" : "added";
      }
      if (name === step) return name === "discord" ? "optional" : "now";
      return name === "discord" ? "optional" : "";
    };
    $("#l-steps").innerHTML = ORDER.map((name, i) => {
      const s = st[name] || {};
      const cls = name === step ? "now" : (step === "done" || s.done) ? "done" : "";
      const said = status(name);
      const quiet = said === "skipped" || said === "open" ? " quiet" : "";  // skipped isn't a success
      return `<li class="${cls}"${name === step ? ' aria-current="step"' : ""}><span class="n">0${i + 1}</span><span>${label[name]}</span><span class="st${quiet}">${esc(said)}</span></li>`;
    }).join("");
    const upto = step === "done" ? 3 : idx + 1;
    document.querySelectorAll("#l-bars span").forEach((b, i) => b.classList.toggle("on", i < upto));
    document.title = step === "done" ? "Marquee is ready" : `Set up Marquee · ${label[step]}`;
  }

  // ---------------------------------------------------------------- helpers
  function wireSecrets(root) {
    root.querySelectorAll(".reveal").forEach((b) => b.addEventListener("click", () => {
      const input = b.parentElement.querySelector("input");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      b.textContent = show ? "Hide" : "Show";
    }));
  }
  const secret = (id, label, opts = "") =>
    `<label class="mq-field"><span class="mq-label">${label}</span><span class="secret"><input class="mq-input${opts.includes("mono") ? " mono" : ""}" id="${id}" type="password" ${opts.replace("mono", "")}><button type="button" class="reveal">Show</button></span></label>`;
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.label = btn.textContent; btn.textContent = text; }
    else if (btn.dataset.label) { btn.textContent = btn.dataset.label; }
  }
  function claimNote() {
    return S && S.claimed && !S.mine
      ? `<p class="note">Setup is under way on another device. Finish it there, or restart Marquee to start over here (or wait 15 minutes).</p>` : "";
  }
  async function next() {
    S = await call("GET", "/setup");
    if (S.done) { location.replace("/"); return; }
    show(S.next);
  }
  function show(step) {
    $("#refused").hidden = true;
    $("#setup").hidden = false;
    if (step === "jellyfin") return jellyfinStep();
    if (step === "password") return passwordStep();
    if (step === "discord") return discordStep();
    return finish();
  }

  // ------------------------------------------------------------- 1. Jellyfin
  async function jellyfinStep() {
    renderLeft("jellyfin");
    pane.innerHTML = `<div class="eyebrow">Your Jellyfin server</div><span class="busy">Looking for Jellyfin on this server and your network…</span>`;
    let found = [], tried = [];
    try {
      const d = await call("POST", "/setup/jellyfin/detect", {});
      found = d.found || []; tried = d.tried || [];
    } catch (e) {
      if (common(e)) return;
    }
    renderJellyfin(found, tried);
  }

  function renderJellyfin(found, tried) {
    let pick = found.length ? 0 : -1;
    let method = "signin";
    const picks = found.length ? `<div class="picks" role="radiogroup" aria-label="Jellyfin servers found">
        ${found.map((f, i) => `<button type="button" class="pick" role="radio" data-i="${i}" aria-checked="${i === 0}">
          <span class="radio"></span><span><b>${esc(f.name)}</b><span class="sub">${esc(f.url)}</span>
          <span class="how">${esc([f.product && !/jellyfin/i.test(f.product) ? f.product : "Jellyfin", f.version].filter(Boolean).join(" "))} · ${esc(f.how)}</span></span>
          <span class="mq-chip mq-chip--ok mq-chip--dot">Found</span></button>`).join("")}
        <button type="button" class="pick" role="radio" data-i="-1" aria-checked="false"><span class="radio"></span>
          <span><b>Enter the address myself</b><span class="sub">like http://192.168.1.50:8096</span></span><span></span></button>
      </div>`
      : `<div class="summary"><span class="dot off"></span>Marquee didn't find Jellyfin on its own.${tried.length ? " It tried:" : ""}</div>
         ${tried.length ? `<ul class="tried">${tried.map((t) => `<li>${esc(t.url)} · ${esc(t.text)}</li>`).join("")}</ul>` : ""}`;
    pane.innerHTML = `<form id="jf-form" novalidate class="s-form" style="display:grid;gap:18px">
      <div class="eyebrow">Your Jellyfin server</div>
      ${claimNote()}
      ${picks}
      <label class="mq-field" id="jf-url-box"${found.length ? " hidden" : ""}><span class="mq-label">Address</span>
        <input class="mq-input mono" id="jf-url" placeholder="http://192.168.1.50:8096" autocomplete="off" spellcheck="false" inputmode="url"></label>
      <div class="mq-seg" role="group" aria-label="How to connect"><button type="button" class="mq-seg-b" data-m="signin" aria-pressed="true">Sign in</button><button type="button" class="mq-seg-b" data-m="key" aria-pressed="false">Use an API key</button></div>
      <div id="jf-signin" style="display:grid;gap:12px">
        <div class="two">
          <label class="mq-field"><span class="mq-label">Jellyfin user name</span><input class="mq-input" id="jf-user" autocomplete="username" spellcheck="false" placeholder="An administrator"></label>
          ${secret("jf-pass", "Password", 'autocomplete="current-password"')}
        </div>
        <p class="help">Use an administrator account, once. Marquee makes its own API key named <b>Marquee</b> and doesn't keep your password.</p>
      </div>
      <div id="jf-keybox" style="display:grid;gap:14px" hidden>
        <details><summary>${ICON.chev}Where do I find the API key?</summary>
          <ol class="guide">
            <li><span>In Jellyfin, open <b>Dashboard</b>, then <b>API Keys</b>.</span></li>
            <li><span>Press <b>+</b> and name the key <b>Marquee</b>.</span></li>
            <li><span>Copy the key and paste it below. Marquee checks it straight away.</span></li>
          </ol></details>
        ${secret("jf-key", "API key", 'mono autocomplete="off" spellcheck="false" placeholder="Paste the key"')}
      </div>
      <details id="jf-more"><summary>${ICON.chev}Public address<span class="opt-tag">optional</span></summary>
        <div class="fields"><label class="mq-field"><span class="mq-label">Public address</span>
          <input class="mq-input mono" id="jf-public" placeholder="https://jellyfin.example.com" autocomplete="off" spellcheck="false" inputmode="url"></label>
          <p class="help">Where links in Discord point. Leave it empty if Jellyfin is only on your network.</p></div></details>
      <p class="cause" id="jf-cause" role="alert"></p>
      <div class="go"><button type="submit" class="mq-btn mq-btn--primary mq-btn--lg" id="jf-go">Connect</button>
        ${found.length ? "" : '<button type="button" class="mq-btn mq-btn--ghost" id="jf-again">Look again</button>'}
        <span class="result" id="jf-result"></span></div>
      <p class="alt">On Windows? The Marquee desktop app can finish this for you: <b>Open a Marquee server</b> finds this one on your network.</p>
    </form>`;
    wireSecrets(pane);
    const form = $("#jf-form");
    form.querySelectorAll(".pick").forEach((p) => p.addEventListener("click", () => {
      pick = Number(p.dataset.i);
      form.querySelectorAll(".pick").forEach((q) => q.setAttribute("aria-checked", String(q === p)));
      $("#jf-url-box").hidden = pick !== -1;
      if (pick === -1) $("#jf-url").focus();
    }));
    form.querySelectorAll(".mq-seg-b").forEach((b) => b.addEventListener("click", () => {
      method = b.dataset.m;
      form.querySelectorAll(".mq-seg-b").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      $("#jf-signin").hidden = method !== "signin";
      $("#jf-keybox").hidden = method !== "key";
    }));
    const again = $("#jf-again");
    if (again) again.addEventListener("click", () => jellyfinStep());
    (found.length ? $("#jf-user") : $("#jf-url")).focus();

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const cause = $("#jf-cause"), go = $("#jf-go"), url = $("#jf-url");
      cause.textContent = "";
      url.classList.remove("is-error");
      const address = pick >= 0 ? found[pick].url : url.value.trim();
      if (!address) { cause.textContent = "Enter Jellyfin's address, like http://192.168.1.50:8096."; url.classList.add("is-error"); url.focus(); return; }
      const body = { url: address, method, public_url: $("#jf-public").value.trim() };
      if (method === "signin") { body.username = $("#jf-user").value.trim(); body.password = $("#jf-pass").value; }
      else body.api_key = $("#jf-key").value.trim();
      busy(go, true, method === "signin" ? "Signing in…" : "Checking the key…");
      try {
        await call("POST", "/setup/jellyfin", body);
        await next();
      } catch (e) {
        busy(go, false);
        if (common(e)) return;
        cause.textContent = e.message;
        if (e.code === "url" || (pick === -1 && /answered/.test(e.message))) url.classList.add("is-error");
      }
    });
  }

  // ---------------------------------------------------------- 2. the password
  function passwordStep() {
    renderLeft("password");
    const min = (S.steps.password || {}).min_length || 10;
    pane.innerHTML = `<form id="pw-form" novalidate style="display:grid;gap:18px">
      <div class="eyebrow">Console access</div>
      ${claimNote()}
      <input type="text" name="username" value="marquee" autocomplete="username" hidden>
      ${secret("pw", "Password for Marquee", `autocomplete="new-password" placeholder="At least ${min} characters; a short phrase works"`)}
      <p class="help">Not a common word, and at least ${min} characters. Marquee slows down and then pauses anyone who keeps guessing.</p>
      <p class="cause" id="pw-cause" role="alert"></p>
      <div class="go"><button type="submit" class="mq-btn mq-btn--primary mq-btn--lg" id="pw-go">Set password</button></div>
      <p class="alt">Only you use this network? <button type="button" class="link" id="pw-skip">Continue without a password</button></p>
      <p class="warnline">Without one, anyone on your network can open Marquee. You can set it later in Settings, Login &amp; security.</p>
    </form>`;
    wireSecrets(pane);
    $("#pw").focus();
    const run = async (body, btn, text) => {
      $("#pw-cause").textContent = "";
      busy(btn, true, text);
      try { await call("POST", "/setup/password", body); await next(); }
      catch (e) { busy(btn, false); if (!common(e)) { $("#pw-cause").textContent = e.message; $("#pw").focus(); } }
    };
    $("#pw-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const pw = $("#pw").value;
      if (!pw) { $("#pw-cause").textContent = "Enter a password, or continue without one."; return; }
      run({ password: pw }, $("#pw-go"), "Saving…");
    });
    $("#pw-skip").addEventListener("click", (ev) => run({ skip: true }, ev.currentTarget, "Saving…"));
  }

  // ------------------------------------------------------------ 3. the bot
  function discordStep() {
    renderLeft("discord");
    const d = S.steps.discord || {};
    if (!d.editable) {
      const b = d.bot || {};
      pane.innerHTML = `<div class="eyebrow">Your Discord bot</div>
        <div class="locked">${ICON.lock}<div><b>The container sets the bot token</b>Its <span class="code">DISCORD_TOKEN</span> variable wins over Settings, so there's nothing to fill in here. ${b.user ? `The bot is ${b.state === "online" ? "online as " + esc(b.user) : esc(b.state)}.` : ""}</div></div>
        <p class="cause" id="dc-cause" role="alert"></p>
        <div class="go"><button type="button" class="mq-btn mq-btn--primary mq-btn--lg" id="dc-go">Finish</button></div>`;
      $("#dc-go").addEventListener("click", async (ev) => {
        busy(ev.currentTarget, true, "Finishing…");
        try { bot = await call("POST", "/setup/discord", {}); await finish(); }
        catch (e) { busy(ev.currentTarget, false); if (!common(e)) $("#dc-cause").textContent = e.message; }
      });
      return;
    }
    pane.innerHTML = `<form id="dc-form" novalidate style="display:grid;gap:18px">
      <div class="eyebrow">Your Discord bot</div>
      ${claimNote()}
      <details open><summary>${ICON.chev}How do I get a bot token?</summary>
        <ol class="guide">
          <li><span>Open the Discord Developer Portal and pick your app, or press <b>New Application</b> to make one.<br>
            <a class="mq-btn mq-btn--sm" href="https://discord.com/developers/applications" target="_blank" rel="noopener noreferrer">${ICON.ext}Open the Developer Portal</a></span></li>
          <li><span>Under <b>Bot</b>, press <b>Reset Token</b> and copy it.</span></li>
          <li><span>Paste it below. Marquee checks it with Discord straight away.</span></li>
        </ol></details>
      ${secret("dc-token", "Bot token", 'mono autocomplete="off" spellcheck="false" placeholder="Paste the bot token"')}
      <div class="two">
        <label class="mq-field"><span class="mq-label">Server ID <span class="opt-tag">optional</span></span><input class="mq-input mono" id="dc-guild" inputmode="numeric" autocomplete="off" placeholder="123456789012345678"></label>
        <label class="mq-field"><span class="mq-label">Admins <span class="opt-tag">optional</span></span><input class="mq-input mono" id="dc-admins" autocomplete="off" placeholder="Discord user IDs, comma between"></label>
      </div>
      <p class="help">Server ID makes slash commands show up straight away: in Discord, turn on Developer Mode, then right-click your server, <b>Copy Server ID</b>. Admins can use the admin slash commands; leave it empty to allow anyone with <b>Manage Server</b>.</p>
      <p class="cause" id="dc-cause" role="alert"></p>
      <div class="go"><button type="submit" class="mq-btn mq-btn--primary mq-btn--lg" id="dc-go">Connect and finish</button>
        <button type="button" class="mq-btn mq-btn--ghost" id="dc-skip">Skip and finish</button><span class="result" id="dc-result"></span></div>
      <p class="alt">The last screen has the invite link that adds the bot to your server.</p>
    </form>`;
    wireSecrets(pane);
    $("#dc-token").focus();
    const run = async (body, btn, text) => {
      $("#dc-cause").textContent = "";
      busy(btn, true, text);
      try { bot = await call("POST", "/setup/discord", body); await finish(); }
      catch (e) { busy(btn, false); if (!common(e)) $("#dc-cause").textContent = e.message; }
    };
    $("#dc-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const token = $("#dc-token").value.trim();
      if (!token) { $("#dc-cause").textContent = "Paste the bot token, or skip this step."; $("#dc-token").focus(); return; }
      run({ token, guild_id: $("#dc-guild").value.trim(), admins: $("#dc-admins").value.trim() }, $("#dc-go"), "Connecting the bot…");
    });
    $("#dc-skip").addEventListener("click", (ev) => run({ skip: true }, ev.currentTarget, "Finishing…"));
  }

  // ------------------------------------------------------------- 4. finish
  async function finish() {
    const before = S;
    try {
      await call("POST", "/setup/finish", {});
    } catch (e) {
      if (common(e)) return;
      if (e.code === "password" || e.code === "jellyfin") { await next(); return; }  // a step went missing
      pane.insertAdjacentHTML("beforeend", `<p class="cause" role="alert">${esc(e.message)}</p>`);
      return;
    }
    try { bot = await call("GET", "/discord/config"); } catch (e) { /* keep what the Discord step said */ }
    done(before);
  }

  function done(before) {
    S = before;
    renderLeft("done");
    const st = (before && before.steps) || {};
    const jf = st.jellyfin || {};
    const pw = st.password || {};
    const b = (bot && bot.bot) || (st.discord || {}).bot || {};
    const hasToken = bot ? bot.has_token : (st.discord || {}).has_token;
    let botRow;
    if (b.state === "online") botRow = `<span class="dot ok"></span><span class="k">Discord bot</span><span class="v">Online as ${esc(b.user || "your bot")}, in ${b.guilds || 0} server${b.guilds === 1 ? "" : "s"}</span>`;
    else if (b.state === "connecting") botRow = `<span class="dot warn"></span><span class="k">Discord bot</span><span class="v">Connecting to Discord…</span>`;
    else if (b.state === "bad_token" || b.state === "error") botRow = `<span class="dot crit"></span><span class="k">Discord bot</span><span class="v">${esc(b.error || "It couldn't sign in.")} Settings, Discord bot.</span>`;
    else botRow = `<span class="dot off"></span><span class="k">Discord bot</span><span class="v">Not set up. Add it any time in Settings, Discord bot.</span>`;
    const pwSet = pw.set || (before && before.steps && before.steps.password && before.steps.password.set);
    const invite = hasToken && b.invite_url && !(b.guilds > 0)
      ? `<div class="mq-banner">${ICON.info}<div><b>Add the bot to your Discord server</b><span>The bot isn't in a server yet. The invite gives it the permissions Marquee needs.</span>
          <div><a class="mq-btn mq-btn--sm" href="${esc(b.invite_url)}" target="_blank" rel="noopener noreferrer">${ICON.ext}Invite the bot</a></div></div></div>` : "";
    pane.innerHTML = `<div class="eyebrow">What's set up</div>
      <div class="rows">
        <div class="r"><span class="dot ok"></span><span class="k">Jellyfin</span><span class="v">${esc(jf.name || "Connected")}${jf.url ? `<span class="mono">${esc(jf.url)}</span>` : ""}</span></div>
        <div class="r">${botRow}</div>
        <div class="r">${pwSet
          ? '<span class="dot ok"></span><span class="k">Console access</span><span class="v">Password on. This browser is signed in.</span>'
          : '<span class="dot warn"></span><span class="k">Console access</span><span class="v">No password: anyone on your network can open Marquee.</span>'}</div>
      </div>
      ${invite}
      <div class="go"><a class="mq-btn mq-btn--primary mq-btn--lg" href="/" id="open">Open Marquee</a></div>
      <p class="alt alt-text">Open Marquee from any device on your network at <span class="code">${esc(location.origin)}</span>, or in the Marquee desktop app.</p>`;
    $("#open").focus();
  }

  // ------------------------------------------------------------ refused
  function showRefused(refusal) {
    $("#setup").hidden = true;
    $("#refused").hidden = false;
    const code = refusal && refusal.code;
    $("#refused-why").textContent = code === "proxy" || code === "public"
      ? "This page reached Marquee through a proxy, a tunnel or the internet. Until setup is done Marquee has no password, so it only takes setup from a device at home that opens it directly."
      : (refusal && refusal.message) || "Open Marquee directly on your network to set it up.";
    document.title = "Set up Marquee on your network";
  }

  // --------------------------------------------------------------- start
  async function start() {
    try {
      S = await call("GET", "/setup");
    } catch (e) {
      $("#setup").hidden = false;
      pane.innerHTML = `<p class="cause" role="alert">${esc(e.message)}</p><div class="go"><button class="mq-btn" onclick="location.reload()">Try again</button></div>`;
      return;
    }
    if (S.done) { location.replace("/"); return; }
    $("#l-version").textContent = "Marquee " + (S.version || "");
    $("#l-edition").textContent = { docker: "Docker", desktop: "Desktop app", python: "Server" }[S.edition] || "";
    if (!S.allowed) { showRefused(S.refusal); return; }
    show(S.next);
  }
  start();
})();
