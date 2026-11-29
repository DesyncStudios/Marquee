# Marquee

[![Latest release](https://img.shields.io/github/v/release/DesyncStudios/marquee?label=release)](https://github.com/DesyncStudios/marquee/releases/latest)
[![Docker image](https://github.com/DesyncStudios/marquee/actions/workflows/docker.yml/badge.svg)](https://github.com/DesyncStudios/marquee/actions/workflows/docker.yml)
[![License: PolyForm Strict 1.0.0](https://img.shields.io/badge/license-PolyForm%20Strict%201.0.0-blue)](LICENSE)

A live admin console and Discord bot for your Jellyfin server.

**Marquee runs wherever Jellyfin runs; you only ever touch the Marquee app.**
The app is the console. Marquee itself does the work next to Jellyfin: it
records every play, reads that machine's drives and keeps the Discord bot
online.

## Get started

1. **Get the Marquee app** for Windows from
   [the latest release](https://github.com/DesyncStudios/marquee/releases/latest): `MarqueeSetup-<version>.exe`,
   or `Marquee-Portable.exe` if you'd rather not install it.
2. **Jellyfin on this PC?** Install the app and start it. It finds Jellyfin,
   asks you to sign in to Jellyfin once, and runs everything itself. That's
   all. See [Jellyfin on this PC](#jellyfin-on-this-pc-the-windows-app).
3. **Jellyfin on a separate server or NAS?** Add Marquee to that server once,
   with Docker: Compose, Portainer, Unraid, Synology or TrueNAS. See
   [Jellyfin on a server or NAS](#jellyfin-on-a-server-or-nas-docker). Then
   open the app on a PC on the same network. It finds the server and walks you
   through setup.
4. **Away from home?** A Cloudflare Tunnel or Tailscale works with either
   setup. See [Remote access](#remote-access).

The console opens only in the Marquee app. A web browser pointed at Marquee
gets a "Marquee opens in its app" page that says where to get the app. The
Android app opens a Marquee that's already set up.

## What it does

- **A live console** for your Jellyfin server:
  - who's watching right now;
  - play history and statistics, libraries and users;
  - Seerr requests;
  - Jellyfin's tasks, backups, and drive and RAID health.
- **Discord panels that keep themselves up to date:**
  - **Now Playing**, with real progress bars and buttons that open the title in
    Jellyfin;
  - **Server Status** and **Storage**;
  - one-off **Announcements**.
- **A visual builder** for every embed, with a live Discord-style preview fed
  by your real server data. Click tokens to drop in live values, and add link
  or private buttons. Interaction replies are private and keep working after
  restarts.
- **Reliable:**
  - Jellyfin errors are contained;
  - deleted messages are recreated;
  - unchanged embeds are skipped, to respect Discord's rate limits.
- **Alerts** for drives, arrays and repeated failed sign-ins, posted to a
  Discord channel and to webhooks.

---

## How it works

One Python process runs both **FastAPI** (the API the Marquee app talks to, on
port `8099`) and the **discord.py** bot, on the same event loop.

- Panels are persistent Discord messages that the bot edits on an interval.
- History, templates and panels are stored in SQLite under `/config` (or the
  app's data folder).

**Two Jellyfin URLs matter:**

| Setting | Used for | Example |
| --- | --- | --- |
| `JELLYFIN_INTERNAL_URL` | The bot's API calls (LAN/bridge) | `http://jellyfin:8096` |
| `JELLYFIN_PUBLIC_URL` | Deep links + poster images **inside Discord** | `https://jellyfin.example.com` |

Discord (and your members) load images and follow links from the public
internet, so posters/links need the **public** URL. Data-only embeds work
without it. Image URLs never include your API key.

---

## Jellyfin on a server or NAS (Docker)

Add Marquee to the machine that runs Jellyfin, once. It reads that machine's
drives, and the bot is online while it runs. (Jellyfin on a Windows PC? You
don't need Docker: use [the Windows app](#jellyfin-on-this-pc-the-windows-app).)

```bash
mkdir marquee && cd marquee
curl -fsSLO https://raw.githubusercontent.com/DesyncStudios/marquee/main/docker-compose.yml
docker compose up -d
```

1. Open the Marquee app on a Windows PC on the same network. It finds this
   server and sets it up.
2. Setup finds Jellyfin on its own, then asks for a password and offers the
   Discord bot.

The compose file has only a port, a data folder and an optional read-only
media folder; nothing else needs filling in. From then on you use the app;
nothing on the server needs touching again, except updates.

A web browser at `http://<the server's address>:8099` only shows where to get
the app.

- Portainer: paste [`portainer-stack.yml`](portainer-stack.yml) into a new stack.
- Unraid: the template in [`deploy/unraid/marquee.xml`](deploy/unraid/marquee.xml).
- Synology Container Manager and TrueNAS SCALE: step by step in
  [docs/docker.md](docs/docker.md), with updating, `PUID`/`PGID` and troubleshooting.
- The image is `ghcr.io/desyncstudios/marquee` for amd64 and arm64. To build it
  yourself: `docker build -t marquee .`
- [docs/setup-api.md](docs/setup-api.md) is the setup and discovery API the
  Marquee apps use.

Existing stacks that set `DISCORD_TOKEN`, `GUILD_ID` and the `JELLYFIN_*`
variables keep working unchanged.

### The Discord bot
Marquee posts with **your own Discord bot**: a free Discord app you make once,
in about five minutes. It runs inside your Marquee. The Marquee app's
**Discord** page walks you through it, and
**[docs/discord-bot.md](docs/discord-bot.md)** has every click, including how
to set the token in Portainer, Compose, Unraid, Synology or TrueNAS instead.

1. https://discord.com/developers/applications, **New Application**, then
   **Bot**, **Reset Token**, **Copy**. Leave the privileged intents off.
2. Paste the token on the Marquee app's Discord page. Marquee checks it with
   Discord and starts the bot straight away. Or set `DISCORD_TOKEN` in the
   container: when it's set, it wins.
3. **Add your bot to your server**, choose the channel and what to post, and
   press **Finish**.
4. Optional: your server's ID (Developer Mode, right-click the server,
   **Copy Server ID**) makes slash commands appear straight away.

---

## Using it

1. **Settings tab** → confirm the Jellyfin URLs + API key, hit **Test
   connection**. Set your storage path(s) (default `/media`).
2. **Builder tab** → pick a panel type, tweak the template, click tokens to
   insert live data, watch the preview. **Save** it as a named template.
3. **Panels tab** → **New panel** → choose type, channel, template, interval →
   **Save**. Hit **Push now** to post immediately; after that the scheduler keeps
   it updated.

### Slash commands
- `/nowplaying`, `/storage` — public ephemeral snapshots.
- `/marquee_panel` — (admin) create a panel in a channel.
- `/marquee_refresh` — (admin) force-refresh all panels.

Admin = a user ID in Settings, Discord bot, Admins, or anyone with *Manage
Server* if that list is empty.

---

## Customizing embeds — tokens

Any text field in the builder accepts `{{tokens}}`, resolved live at render
time. The full palette is in the builder (click to insert); highlights:

- **Server:** `{{server.name}}` `{{server.version}}` `{{server.stream_count}}` `{{server.active_users}}`
- **Library:** `{{library.movies}}` `{{library.series}}` `{{library.episodes}}`
- **Storage (total):** `{{storage.free_h}}` `{{storage.total_h}}` `{{storage.percent}}` `{{storage.bar}}`
- **Storage (per volume):** `{{path.label}}` `{{path.free_h}}` `{{path.bar}}`
- **Now playing (per stream):** `{{np.display_title}}` `{{np.user}}` `{{np.player}}`
  `{{np.video}}` `{{np.audio}}` `{{np.container}}` `{{np.bitrate}}` `{{np.quality}}`
  `{{np.bar}}` `{{np.percent}}` `{{np.position_h}}` `{{np.runtime_h}}` `{{np.remaining_h}}` `{{np.ends_at}}`
  `{{np.link}}` `{{np.links}}` `{{np.poster}}` `{{np.backdrop}}` `{{np.imdb}}` `{{np.tmdb}}` `{{np.trakt}}` `{{np.youtube}}`

`np.*` tokens only apply inside a now-playing item; `path.*` only inside the
Storage per-volume line.

### Now-Playing layouts
The Now-Playing panel has three layouts (Builder → Now Playing → Layout):

- **Rich cards** (default) — a Radarr-style card **per active stream** (backdrop,
  Links row, poster, progress). The bot posts **one message per stream**, created
  when a stream starts and removed when it stops.
- **Fields** — one field per stream in a single message.
- **Lines** — streams listed in the description of a single message.

---

## Configuration reference

| Env var | Default | Notes |
| --- | --- | --- |
| `DISCORD_TOKEN` | — | Bot token. Optional: set it in Settings instead. When set, it wins over Settings |
| `GUILD_ID` | — | Server ID for instant slash-command sync. Same rule as the token |
| `AUTHORIZED_USER_IDS` | *(empty)* | Admin user IDs; first start only, then Settings |
| `JELLYFIN_INTERNAL_URL` | `http://jellyfin:8096` | API base for the bot |
| `JELLYFIN_PUBLIC_URL` | *(empty)* | Public base for links + posters |
| `JELLYFIN_API_KEY` | — | Jellyfin API key |
| `STORAGE_PATHS` | `/media` | Comma-separated paths to report |
| `DEFAULT_INTERVAL` | `30` | Default panel refresh seconds (floor 10) |
| `WEB_PORT` | `8099` | Dashboard port |
| `CONFIG_DIR` | `/config` | Where the SQLite DB lives |
| `TZ` | `UTC` | Footer timestamp timezone |
| `PUID` / `PGID` | `1000` | Docker: who Marquee runs as; `/config` is made theirs on start |

None are required: a fresh Marquee is set up from the Marquee app. The Jellyfin
variables only fill in the very first start; after that Settings wins.
`DISCORD_TOKEN` and `GUILD_ID` are the other way round: when set, they win,
and Settings shows them as set by the container. Leave them out to manage the
bot in Settings (the bot restarts live; Marquee doesn't).

---

## Jellyfin on this PC (the Windows app)

Install `MarqueeSetup-<version>.exe` (or run `Marquee-Portable.exe`); no Docker
needed.

- **It runs everything itself.** Marquee and its Discord bot run inside the
  app. They connect to Jellyfin on this PC (found automatically) or anywhere
  on the network.
- **The bot stays online.** Closing the window keeps the app in the tray.
- **Your other devices can use it.** A switch lets the Marquee app on your
  phone and other computers on the network reach it too.

**The same app works with a server.** The app's screens are part of the app,
so it looks the same either way. With Jellyfin on a server or NAS, the app
asks that server's Marquee for the data, signed in with its own token.

Data goes in `%LOCALAPPDATA%\Marquee`. These are the same files as `/config`
in Docker, so a backup moves between the two.

Drive health uses Windows' own verdict for each disk; temperatures need the
app to run as administrator. Build it with `powershell -File desktop\build.ps1`.
More in [desktop/README.md](desktop/README.md).

## Remote access

Both setups work away from home:

- a **Cloudflare Tunnel** gives Marquee an address on your own domain that
  opens anywhere;
- **Tailscale** shares it privately with your own devices.

Use one or both.

- **Jellyfin on this PC:** the app sets them up itself (Settings → Remote
  access).
- **Jellyfin on a server or NAS:** point your tunnel or your tailnet at the
  server's port 8099, like any other service there.
  - Do the first setup at home: setup only answers on your own network.
  - Afterwards the app reaches Marquee through the tunnel too, with the
    password.

Set a password before Marquee can be reached from outside your network (see
[Security](#security)).

## Local development (Windows/Mac/Linux)

Requires **Python 3.11+** (the Docker image uses 3.12). Outside Docker the
defaults suit a PC: data in your app-data folder, this machine's drives and
time zone.
```bash
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
# create a .env with JELLYFIN_INTERNAL_URL (e.g. http://localhost:8096),
# JELLYFIN_API_KEY and DISCORD_TOKEN
python -m app.main        # → http://localhost:8099, opened in the Marquee app
pytest                    # run the unit tests
```

A plain browser gets the "Marquee opens in its app" page; tools/dev/README.md
says how to see the console in a browser while developing.

---

## Troubleshooting

- **Posters/links don't load in Discord** → `JELLYFIN_PUBLIC_URL` is blank or not
  reachable from the internet. The *Test connection* result warns when it's unset.
- **Storage says "Not mounted"** → your media folder isn't mounted into the
  container at `/media` (check the `source:` of that volume), or `STORAGE_PATHS`
  points somewhere not mounted. Check `docker exec marquee ls /media`.
- **Panel won't post** → the bot isn't in that server, or lacks *Send
  Messages*/*Embed Links* there. The push button and logs show the exact error.
- **Can't resolve `jellyfin`** → the external network name doesn't match. Check
  `docker network ls` and adjust the `networks:` block in `docker-compose.yml`.
- **Slash commands missing** → make sure `GUILD_ID` is set (guild sync is
  instant; global sync can take up to an hour).

## Security

Set a password in **Settings → Connection → Login & security** before Marquee
can be reached from outside your network (a Cloudflare tunnel, Tailscale or a
port forward). With no password set, the dashboard is open to anyone who can
reach it.

- **Sign-in throttling.** Each address gets 5 wrong passwords in 15 minutes;
  after that, sign-in from it pauses for 1 minute, doubling with every further
  wrong password up to an hour. A correct password resets the count. When many
  addresses fail at once, every attempt is slowed instead, so a distributed
  guesser can't lock you out. Through a Cloudflare tunnel the real visitor
  address (`CF-Connecting-IP`) is used; forwarded headers are believed only
  from your own network.
- **Lockout alerts.** The first lockout of an address is posted to the drive-alert
  Discord channel (Settings → Drives), if one is set.
- **Passwords** must be at least 10 characters and not a common word. A shorter
  password set before this rule still works, but Settings asks you to change it.
- **The Marquee apps sign in with a token of their own**, sent as
  `Authorization: Bearer`. Settings → API keys lists each one as
  "Device: ...". Remove one there to sign that app out.
- **Changing or turning off the password** needs a signed-in app (or session)
  and the current password.
  - A change signs out every other device, the other apps included. Only the
    app you changed it from stays signed in.
  - API keys made for scripts stay.
- **The session cookie** is HttpOnly, SameSite=Lax, and marked Secure whenever
  the browser reached Marquee over HTTPS (e.g. through the tunnel). Plain-HTTP
  LAN access still works.
- Every response carries `X-Frame-Options: DENY`, `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: same-origin` and a restrictive `Permissions-Policy`.
- API keys (Settings → API keys) are for scripts. Send them as `x-api-token`
  (or `Authorization: Bearer`).

**Found a security problem?** Please report it privately through
[GitHub's security advisories](https://github.com/DesyncStudios/marquee/security/advisories/new), not in a
public issue.


## Marquee layout and integrations

The dashboard is organized into Home, Libraries, Users, Activity, Statistics, Discord, Broadcast, Settings, and About. Settings now includes a Documentation tab covering the full admin workflow. Libraries has the Jellyfin library view plus a Seerr admin tab.

### Seerr
Configure Seerr under Settings → Connection → Seerr connection. Marquee uses the Seerr API key via the `X-Api-Key` header and exposes connection diagnostics, request review/approval/decline, and user permission administration under Libraries → Seerr. The connected Seerr account must have the required permissions for each action.

## Live sessions & drive health (v54)

**Live sessions.** Marquee keeps one websocket open to Jellyfin (`/socket`,
`SessionsStart`). Playback starts, pauses and stops reach the history recorder,
the Now Playing panels and the Home page within a second or two, instead of on
the next 20–30 s poll. Home's session cards update in place over server-sent
events (`/api/live/stream`). The pushed list is checked against `GET /Sessions`
after connecting and every few minutes; if they ever disagree, or the socket
drops, Marquee falls back to polling by itself. Toggle and status:
**Settings → Tasks**. The header pill shows `live` or `polling`.

**Drive & RAID health.** **Settings → Drives** reads the kernel's view of the
disks from inside the container (no privileges needed): mdadm array state,
rebuild/resync/check progress with ETA, member drives, and per-drive
temperatures. Alerts go to a Discord channel you pick, and to any webhook with
the `storage_alert` event: array degraded / healthy again, rebuild or monthly
check started / finished (with mismatch count), drive hot / cooled / gone,
volume nearly full. New panel tokens: `{{health.status}}`, `{{health.summary}}`,
`{{health.arrays}}`, `{{health.temps}}`, `{{health.max_temp}}`.

Drive temperatures need the host's `drivetemp` module:
```bash
sudo modprobe drivetemp
echo drivetemp | sudo tee /etc/modules-load.d/drivetemp.conf
```

### Notes for this version
- **No hard refresh needed after deploys any more.** `index.html` always
  revalidates; versioned assets (`?v=N`) are cached long-term, so bumping `N`
  is what ships new CSS/JS.
- **Panels no longer need Read Message History.** Messages are edited and
  deleted by id. Without that permission the old code posted a new message on
  every refresh.
- **Jellyfin restarts are handled quietly.** After a failed connection,
  Jellyfin calls fail fast for 15 s instead of each retrying (dashboard pages
  used to hang 1.5–10 s), and Now Playing cards are left alone instead of being
  wiped and re-posted.
- Statistics and scheduled (cron) webhooks use the timezone from Settings, not UTC.

## Help, bugs and ideas

- **Guides:** [Docker installs](docs/docker.md), [the Discord bot](docs/discord-bot.md),
  [the setup and app API](docs/setup-api.md).
- **Bugs and ideas:** [Issues](https://github.com/DesyncStudios/marquee/issues).
- **New versions:** [Releases](https://github.com/DesyncStudios/marquee/releases).

## License

Made by Desync Studios. © 2026 Desync Studios. Marquee is free to use and
source-available under the [PolyForm Strict License 1.0.0](LICENSE): you may
use it for any noncommercial purpose (personal use included), but not change
or redistribute it.
The parts made by others, and their licences, are listed in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
