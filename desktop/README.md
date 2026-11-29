# Marquee Desktop (Windows)

Marquee for Windows: a standalone app with its own screens. Marquee runs
wherever Jellyfin runs, and people only ever touch the app:
- **Jellyfin on this PC**: the app runs Marquee and its Discord bot itself.
- **Jellyfin on a server or NAS**: Marquee runs in Docker next to Jellyfin, and
  the app connects to it.

Either way the window shows the console **bundled with the app** (the same
version as the app), never pages loaded from a server. The console opens only
in Marquee's apps, this one and the Android app. A browser that visits a
Marquee address gets a page pointing to the apps.

- **`MarqueeSetup-<version>.exe`**: the installer. It installs for you only (no
  admin prompt) into `%LOCALAPPDATA%\Programs\Marquee`, adds Marquee to the
  Start menu and to Settings → Apps, and can add a desktop shortcut and start
  Marquee when you sign in. Running a newer installer upgrades in place, even
  while Marquee runs: it asks Marquee to close first.
- **`Marquee-Portable.exe`**: the same app in one file, to run without
  installing. It starts a few seconds slower, because it unpacks itself each time.

## First start

The first screen asks **Where is your Jellyfin?** A Marquee already running on
the network is listed under it, and one click opens it.

**On this PC.** Marquee looks for Jellyfin on this PC and fills in its address,
or you type one in (another computer, or Docker: `http://192.168.1.50:8096`).
Then you sign in with a Jellyfin **administrator** account, once:
- Marquee reuses the newest API key named "Marquee", or makes one, then signs
  that session out. The password is never stored.
- **Use an API key** is there for anyone who'd rather paste a key from
  Dashboard → API Keys.

**Start Marquee with Windows** is on by default here, with a switch to turn it
off: Marquee runs on this PC, so the bot is online while it runs. **Connect and
start** checks it all and starts Marquee. The Discord bot and who can open the
console wait in Settings until you want them. If a Marquee already runs on the
network, a note warns that two with the same Discord bot would answer
everything twice.

**On another computer or server.** Marquee servers found on the network, the
address to type, and *Marquee isn't on your server yet?* with the three Docker
steps (Portainer: Add stack, paste the compose file, deploy). A server that
still needs its first-run setup is set up right here, in the app's own screens.

## Two ways to run

**On this PC** (the default). Marquee and its Discord bot run inside the app.
Settings → **Connection** has Jellyfin and who can open the console.
**Discord bot** opens Marquee's Discord page, which walks through your own bot one
step at a time: making it in Discord, pasting its token, adding it to your
server and choosing what it posts. The token is kept by the Marquee running
here, encrypted for your Windows account. A token an older version of the app
kept is moved there once, the first time Marquee starts (the app's copy goes
only after Marquee confirms it saved it; if Discord or Marquee isn't answering,
it's tried again every minute, and a token pasted on the Discord page meanwhile
wins).

- Closing the window hides it to the tray, so the bot stays online. Quit from
  the tray menu.
- Marquee listens at `http://localhost:8099` on this PC, for this window.
  *This PC and my network* lets the Marquee app on your phone and other
  computers reach it at this PC's address too (Windows asks once about the
  firewall).
- If port 8099 is taken, the next free port is used.
- The window is always signed in to the Marquee it runs: with a password set,
  the app makes its own key for it in-process.

**On a server.** For a Marquee you run in Docker next to Jellyfin, so it's
online around the clock. Enter its address (`http://192.168.1.50:8099`), or
pick it from the list, and the app opens it. If it has a password, you type it
once: the app gets a key of its own from the server and keeps it encrypted.
Nothing else runs on this PC.

Switch any time at the bottom of Settings → **Connection**. Switching away
from *On this PC* stops it there, and its data stays for when you switch back.

## Marquee on a server

The app is meant to be as good with a Docker Marquee as with one on this PC
(`servers.py`, `console_proxy.py`).

- **The app's own console.** The window loads the console from the app's
  bundled copy, on a private loopback address of its own (`console_proxy.py`).
  The console's `/api/*` calls are passed on to the server, streamed (the live
  feed, posters, backup downloads and uploads included), with the app's key as
  `Authorization: Bearer` and the app's user agent. The key never reaches the
  page, and no server cookie is used. Only the app's window can use that
  address: it needs a per-run secret cookie, the right Host, and no cross-site
  Origin.
- **Never a server's pages.** The server's sign-in, setup and get-the-app
  pages never show. When the server refuses the app's key (its password
  changed, or the key was removed in its Settings → API keys), the window goes
  to the app's own **Sign in** screen. **Sign out** in the console signs the app
  out: its key is revoked on the server.
- **Versions.** On connect the app reads `/api/identity`. A server whose `api`
  is older than the app's console needs (below 1, or none) gets *This Marquee
  server needs an update*, with how: in Portainer, Update the stack with
  Re-pull image on. A server newer than the app opens as usual, and the tray
  suggests updating the app, once per server version.

- **Finding servers.** First start and Settings → Connection look for Marquee on
  this PC's home network. They knock on port 8099 across each /24, which takes
  2–3 s; Docker's bridge network blocks multicast, so there's nothing to listen
  for.
  - Servers found are listed with their name, address and version, and whether
    the bot is online. One click opens one.
  - When a server is found, first start leads with it.
  - Typing an address stays as the fallback.
  - Servers with `/api/identity` show their name, and **Needs setup** when fresh.
- **Reconnecting.** A background watch asks the shown Marquee's `/api/healthz`.
  It checks every 10 s, and every 3 s after a missed answer.
  - When a server stops answering, the window shows *Reconnecting to …* with
    the attempt count and a **Try now** button, instead of a browser error page.
  - It goes back to the same console page by itself when the server answers
    again.
  - A server that's down when the app starts is waited for the same way.
  - The tray says *Reconnecting…*, and notifies when the connection drops and
    when it's back.
- **Tray notifications**, in both modes: the bot went offline or is back,
  Jellyfin unreachable or the key refused, a drive needs a look, and each fix.
  - Each one is confirmed by two checks.
  - Problems wait 90 s after a start, while the bot logs in.
  - Settings → General → **Notifications** turns them off.
- **With the server's API** (`docs/setup-api.md`, api 1; `servers.ServerAPI`):
  - **A fresh server is set up in the app's own screens.** The steps:
    1. Jellyfin as the server sees it: what the server found, or an address,
       then sign in or paste an API key.
    2. A password, or skip it.
    3. Discord (optional): **Set up your Discord bot** finishes setup and opens
       Marquee's Discord page, which walks through it; or **Skip for now**.
    4. Open it.

    The setup claim (`X-Setup-Token`) stays in the app's memory and is never
    shown to the page. Another device gets the server's "under way on another
    device" message.
  - **The app's own token.** The password step, or the server's password typed
    once in the app (`POST /api/auth/device`), gives this PC a token, stored
    encrypted (DPAPI) per server in `desktop.json`. The console lists it under
    Settings → API keys as "Marquee Desktop on <PC>", where it can be revoked.
  - **The window is signed in by the app.** The console's calls carry the app's
    token (`console_proxy.py`); there's no web sign-in page and no session
    cookie. A revoked token is forgotten, and the app's own Sign in screen asks
    for the password again.
  - **The server's alerts in the tray:** `/api/alerts` every 30 s, each item
    once. The first look only notes where things stand. While the feed works,
    the health check's bot, Jellyfin and drive notices stay quiet so nothing is
    said twice.
  - **Settings → Discord bot** shows where the server's bot stands (online,
    token turned down, not online yet, not set up) and opens Marquee's Discord
    page, the one place the bot is set up, in both modes.
  - **A server that moved.** A server that stays gone for 45 s is looked for by
    its id, in case its address changed, and the app follows it.

## The window

- The title bar matches the app's Graphite ground in either Windows theme. The
  exact colour needs Windows 11; Windows 10 gets its dark title bar.
- The window remembers its size and place, and whether it was maximized. It
  shrinks to fit a smaller screen, and opens centred again if its monitor is
  gone.
- Right-click in a text field gives Cut, Copy, Paste and Select all. The
  browser's own items (Back, Reload, Print, Inspect) never show.
- **Ctrl+,** opens these settings from any page, the console included.
  **Ctrl+R** or **F5** reloads the page.
- The window's user agent is WebView2's own with `MarqueeDesktop/<version>`
  added, for every page it loads. That's how a Marquee server knows to show it
  the console rather than the get-the-app page. Links to other sites (Jellyfin's
  API keys, Discord's developer portal, Tailscale, GitHub) open in the browser;
  a Marquee address never does.
- The tray menu's first line says where Marquee runs. It also has **Install
  Marquee x.y.z…** while an update is waiting.

## Remote access

Settings → **Remote access** opens Marquee on this PC to the Marquee app on
your phone or other computers away from home. Use one way or both. Once it's
on, the address shows with **Copy address**: add it as a server in the Marquee
app on the other device.

**Cloudflare Tunnel**: a web address on your own domain (`https://marquee.example.com`)
that works anywhere, with nothing else to install.

1. In Cloudflare: **Zero Trust → Networks → Tunnels → Create a tunnel**, type *Cloudflared*.
2. On the install step, copy the command shown and paste it into Marquee (it
   picks the token out). Enter the address you'll use.
3. Back in Cloudflare, add a **public hostname**: that address, service **HTTP**,
   URL `localhost:8099`.

Marquee downloads `cloudflared` from Cloudflare the first time, keeps it only if
Windows confirms Cloudflare signed it, and runs it hidden whenever Marquee runs
here. The token is stored encrypted and never appears on a command line. It
then checks the address really reaches this Marquee and says so. Because the
address is public, Marquee asks for a password first, right on that screen.

**Tailscale**: private. Only your own devices signed in to your Tailscale
network can open it, and nothing is public. Install Tailscale on this PC and
sign in, then switch on *Share Marquee on my tailnet*. Marquee uses `tailscale
serve`, so it gets `https://<this-pc>.<tailnet>.ts.net` when the tailnet has
HTTPS certificates on, and `http://` (still encrypted by Tailscale) when not. If
your tailnet needs Serve allowed first, Marquee shows the link to do it.

Both reach the page on 127.0.0.1, so the network switch isn't needed for them.
Switching Marquee to *On a server* turns the Tailscale share off and stops the
tunnel.

## Updates

There's no app store, so Marquee asks GitHub itself (`updates.py`):
- About once a day, starting 45 seconds after Marquee opens, it reads the latest
  release of `UPDATE_REPO`. It looks for a `MarqueeSetup-<version>.exe` newer
  than the running version.
- `UPDATE_REPO` is `DesyncStudios/marquee` (https://github.com/DesyncStudios/marquee).
  Empty turns checks off, like Android's `BuildInfo.UPDATE_REPO`. The
  `MARQUEE_UPDATE_REPO` variable overrides it; the dev checks set it to `off`, so
  they never call GitHub.
- **About** (Settings → Updates) links the source, issues and the licence, and
  **Notices and licence texts** opens the folder that ships with the app
  (`_internal\licenses`): the project's `THIRD-PARTY-NOTICES.md`, Python's own
  `LICENSE.txt`, and the licence files of every package the build bundles, one
  folder each (collected at build time by `build_licenses.py`). pystray is LGPL v3, so it ships as plain source files in
  `_internal\pystray` (not inside the exe's archive), where it can be replaced.
- When it finds one, the tray shows a notification once for that version, the
  tray menu gets **Install Marquee x.y.z…**, and Settings → **Updates** shows the
  version, its size and its release notes.
- **Download from GitHub** opens the release page in the browser.
- **Install update** asks first. Then it downloads the installer to
  `%LOCALAPPDATA%\Marquee\updates`, checks its size and the SHA-256 GitHub
  publishes for it, and runs Setup silently (`/SILENT /relaunch=1`). Setup
  closes Marquee, upgrades it in place and opens it again (`--updated`). The
  tray then says it was updated.
- Once releases are signed, an installer without a valid signature from the
  same signer is refused. A signed Marquee checks this by itself; set
  `UPDATE_SIGNER` to make it explicit (see `SIGNING.md`).
- The portable exe and a run from source can't install updates themselves.
  They offer the download only.

## Where things are

`%LOCALAPPDATA%\Marquee`, opened by the tray menu's **Open data folder**:

| | |
|---|---|
| `marquee.db`, `backups\`, `uploads\` | Marquee's data: the same files as `/config` in Docker, so a backup restores either way |
| `desktop.json` | The app's choices. The tunnel token and the app's key for each server are encrypted for your Windows account (DPAPI). The Discord bot token is kept by Marquee itself |
| `bin\cloudflared.exe` | Cloudflare's tunnel program, once remote access through Cloudflare is on |
| `WebView\` | The window's cookies and sign-ins |
| `logs\marquee.log` | Everything Marquee, the bot, the web server and cloudflared log |

Uninstalling asks whether to delete this folder too; the answer defaults to keep.

**Start with Windows** (installer, tray menu or Settings) adds Marquee to your
sign-in items; it starts in the tray.

## Drive health on Windows

Windows rates every physical disk itself (Healthy, Warning, Unhealthy, from
SMART). Marquee shows that verdict per disk and alerts when it changes. Disk
temperatures are only shared with programs running as administrator, so they
show when Marquee is started that way. The drives listed under storage are this
PC's own (recovery partitions under 4 GB are left out); change them in
Settings → Storage.

## Building

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build.ps1
```

Needs Python 3.12 (`py -3.12`) and, for the installer, Inno Setup 6.5 or newer
(`winget install JRSoftware.InnoSetup`). The first run creates `desktop\.venv`
with the packages from `requirements.lock` plus `requirements-desktop.txt`
(pywebview, pystray, tzdata, tzlocal, PyInstaller). It writes:

- `dist\MarqueeSetup-<version>.exe`, from `marquee.iss` and the art drawn by `make_installer_art.py`
- `dist\Marquee-Portable.exe`
- `dist\Marquee\`, the installed layout the installer packs

The version comes from `app/__init__.py`. Run from source without building:
`desktop\.venv\Scripts\python desktop\marquee_desktop.py`.

Nothing is code-signed yet, so the first time Windows SmartScreen says *Windows
protected your PC*: **More info → Run anyway**. `SIGNING.md` covers the ways
to sign that fit a source-available licence (PolyForm Strict 1.0.0): staying
unsigned for now, Azure Artifact Signing, or a classic OV certificate. It gives
the steps, and says why the open-source signing programs don't apply.

### Testing

- `desktop\.venv\Scripts\python -m pytest desktop\tests -q` runs the update
  checks against a stand-in GitHub, plus the window API's guard and window
  sizing.
- `desktop\.venv\Scripts\python desktop\dev\server_setup_test.py` runs a fresh
  Marquee server from `app/` (throwaway config) with `tools\dev\fake_jellyfin.py`,
  and sets it up through the app's own calls, end to end. It covers:
  - Jellyfin sign-in and the claim lock
  - the password and the app's token
  - skipping Discord, then finish
  - the signed-in window and the alert feed
  - a second PC's password prompt, and revoking a token
- `desktop\.venv\Scripts\python desktop\dev\upgrade_test.py <older setup> <newer setup>`
  installs the older version with a user's data, upgrades it while it runs,
  then checks:
  - one Apps entry, with the new version
  - the saved servers, the DPAPI tokens, the window's sign-ins and the
    database all survive
  - the new version starts and notices the update
  - uninstalling keeps the data.

  `build.ps1` only replaces the installer of the version it builds, so older
  installers stay in `dist` for this test.
- `desktop\.venv\Scripts\python desktop\dev\reconnect_test.py` runs the built
  app against a stand-in server that's down at start, comes up, stops and comes
  back. It checks that the app goes in, shows Reconnecting and goes back by itself.
- `desktop\.venv\Scripts\python desktop\dev\console_window_check.py [--size 960x640]`
  opens the console in the built app's real window (it pops up on screen),
  against a server run from `app/` and the fake Jellyfin. It reads the page
  through WebView2's DevTools port, so nothing else on screen is captured.
  - Server mode goes through a stand-in for a server from before the redesign:
    the same API, its own old pages. The window must show the app's own (new)
    console, its calls must carry the app's key, and the server's pages must
    never be asked for.
  - This-PC mode starts Marquee from the app's first screen and checks the window
    shows the app's own console, not the local Marquee's pages.
  - In both, a plain browser ends on the get-the-app page while the API still
    answers, and the window's user agent says MarqueeDesktop.
  - On every console page: no scrollbar, nothing wider than the window. Back in
    the top bar on an item page, Ctrl+K and Ctrl+, the window minimum, and no
    errors in the app's log. Pictures of each page, and of Home at 960x640 and
    1280x800, go to a temp folder.
- `desktop\.venv\Scripts\python desktop\dev\installer_test.py` tests the built
  installer end to end, in temp folders: install, run, second launch, upgrade
  while running, the in-app update (download, check, Setup, reopen), and
  uninstall while running. Marquee's window opens on screen during it.
- `desktop\.venv\Scripts\python desktop\dev\shell_preview.py` serves the setup
  screens in a browser with a stand-in for the app (`mock_api.js`, one
  scenario per `?s=`). `--shoot <folder>` renders every screen with headless
  Edge, at 1360x880 and at the 960x640 minimum.

## How it fits together

- `console_proxy.py`: the console in the window. It serves the bundled console
  and passes its `/api` calls on to the Marquee in use, with the app's key; it
  answers `/login`, `/setup` and sign-out with the app's own screens.
- `marquee_desktop.py`: the window (pywebview on Edge WebView2), the tray icon
  (pystray), Marquee itself running on its own event loop in a thread, a small
  loopback server for the setup screen, and the named signals (`Local\MarqueeDesktopShow`
  from a second launch, `Local\MarqueeDesktopQuit` from Setup).
- `remote_access.py`: Cloudflare Tunnel (download, signature check, cloudflared
  in a kill-on-close job, its status) and Tailscale (`status`, `serve`).
- `updates.py`: the update notice. It checks GitHub's latest release, then
  downloads, checks and runs Setup.
- `shell/index.html`: every screen the app draws itself, in the Mix look. It
  loads `mix.css` and the fonts from `app/web/static`.
  - First start is one split screen: Jellyfin found or typed in, sign in, start.
    `#remote` swaps it to the server address.
  - Once set up, a sidebar like the console's has the status, **Open
    Marquee**, and the Connection, Discord bot, Remote access, General and
    Updates pages. Settings are ruled two-column rows, and Save turns on only
    when something changed.
  - The start-up and error screen shows the live log.
  - The Jellyfin and server field groups move between first start and Settings
    → Connection. Hash routes: `#remote`, `#connection`, `#discord`, `#access`,
    `#general`, `#updates`, `#starting`. Older `#settings` and `#local` still work.
- The screens talk to the app through `window.pywebview.api`. pywebview offers
  that to every page the window shows, so anything that reads or changes
  settings refuses unless the request comes from the setup screen.
