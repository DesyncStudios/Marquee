# Marquee technical reference

The details behind the [README](../README.md): how Marquee works, every setting, the design tokens,
troubleshooting and the security model. For installing, see the README; for Docker installs,
[docs/docker.md](docker.md); for the Discord bot, [docs/discord-bot.md](discord-bot.md).

- [How it works](#how-it-works)
- [Configuration](#configuration)
- [The Discord bot](#the-discord-bot)
- [Designs and tokens](#designs-and-tokens)
- [Live sessions](#live-sessions)
- [Drive and RAID health](#drive-and-raid-health)
- [Sonarr and Radarr](#sonarr-and-radarr)
- [Seerr](#seerr)
- [The Windows app](#the-windows-app)
- [Remote access](#remote-access)
- [Troubleshooting](#troubleshooting)
- [Security](#security)
- [Local development](#local-development)

---

## How it works

One Python process runs both **FastAPI** (the API the Marquee apps talk to, on port `8099`) and
the **discord.py** bot, on the same event loop.

- The console opens only in the Marquee apps (Windows and Android). A web browser pointed at
  Marquee gets a "Marquee opens in its app" page that says where to get the app.
- Panels are Discord messages that the bot keeps up to date.
- History, designs, panels and settings are stored in one SQLite database under `/config` (or the
  Windows app's data folder, `%LOCALAPPDATA%\Marquee`).
- Marquee reads Jellyfin with an API key, never a user's sign-in token. If it was given a
  sign-in token, it switches to its own key by itself, so it never shows on
  Jellyfin's Devices page. Nothing is installed in Jellyfin.

**Two Jellyfin addresses matter:**

| Setting | Used for | Example |
| --- | --- | --- |
| Internal address (`JELLYFIN_INTERNAL_URL`) | Marquee's own calls to Jellyfin, on your network | `http://jellyfin:8096` |
| Public address (`JELLYFIN_PUBLIC_URL`) | Links and posters **inside Discord** | `https://jellyfin.example.com` |

Discord, and the people in your server, load images and follow links from the internet, so posters
and links need the **public** address. Messages without them work without it. Image addresses
never include your API key.

## Configuration

None of these are needed: a new Marquee is set up from the Marquee app. They exist for people who
prefer to set things in the container.

| Variable | Default | Notes |
| --- | --- | --- |
| `DISCORD_TOKEN` | none | Your bot's token. Optional: paste it on the Discord page instead. When set, it wins over the app |
| `GUILD_ID` | none | Your Discord server's ID: picks the server, and slash commands appear at once. Same rule as the token |
| `AUTHORIZED_USER_IDS` | empty | Admin Discord user IDs; first start only, then Settings |
| `JELLYFIN_INTERNAL_URL` | `http://jellyfin:8096` | Jellyfin's address on your network; first start only |
| `JELLYFIN_PUBLIC_URL` | empty | Public address for links and posters; first start only |
| `JELLYFIN_API_KEY` | none | Jellyfin API key; first start only |
| `STORAGE_PATHS` | `/media` | Comma-separated folders to report |
| `DEFAULT_INTERVAL` | `30` | Default panel refresh, in seconds (at least 10) |
| `WEB_PORT` | `8099` | Marquee's port |
| `CONFIG_DIR` | `/config` | Where the database lives |
| `TZ` | `UTC` | Time zone for statistics and message times |
| `PUID` / `PGID` | `1000` | Docker: who Marquee runs as; `/config` is made theirs on start |

The Jellyfin variables only fill in the very first start; after that, Settings wins.
`DISCORD_TOKEN` and `GUILD_ID` are the other way round: when set, they win, and the app shows them
as set by the container. Leave them out to manage the bot in the app (the bot restarts live;
Marquee doesn't).

## The Discord bot

Marquee posts with **your own Discord bot**, which runs inside your Marquee. The **Discord** page
in the app walks you through it; [docs/discord-bot.md](discord-bot.md) has every click.

**Slash commands:**

- `/nowplaying`, `/storage`: a snapshot only you can see.
- `/marquee_panel`: (admins) post a panel in a channel.
- `/marquee_refresh`: (admins) refresh every panel now.

Admins are the Discord user IDs in **Settings, Discord bot, Admins**, or anyone with *Manage
Server* while that list is empty.

The bot's invite asks for View Channels, Send Messages, Embed Links, Attach Files and Use External
Emojis (permissions `314368`). Messages are edited and deleted by id, so the bot doesn't need Read
Message History.

## Designs and tokens

The Discord page's **Advanced** section has the designer and the panel list. A design is a
Now Playing or Server status message you shape yourself, with a live preview fed by your real
server; a panel is a design posted in a channel and kept up to date.

Any text field in a design accepts `{{tokens}}`, filled in live each time the message is drawn.
The designer lists them all (click one to insert it). Highlights:

- **Server:** `{{server.name}}` `{{server.version}}` `{{server.stream_count}}` `{{server.active_users}}`
- **Library:** `{{library.movies}}` `{{library.series}}` `{{library.episodes}}`
- **Storage (total):** `{{storage.free_h}}` `{{storage.total_h}}` `{{storage.percent}}` `{{storage.bar}}`
- **Storage (per folder):** `{{path.label}}` `{{path.free_h}}` `{{path.bar}}`
- **Drive health:** `{{health.status}}` `{{health.summary}}` `{{health.arrays}}` `{{health.temps}}` `{{health.max_temp}}`
- **Now playing (per stream):** `{{np.display_title}}` `{{np.user}}` `{{np.player}}` `{{np.video}}`
  `{{np.audio}}` `{{np.container}}` `{{np.bitrate}}` `{{np.quality}}` `{{np.bar}}` `{{np.percent}}`
  `{{np.position_h}}` `{{np.runtime_h}}` `{{np.remaining_h}}` `{{np.ends_at}}` `{{np.ends_in}}`
  `{{np.link}}` `{{np.links}}` `{{np.poster}}` `{{np.backdrop}}` `{{np.imdb}}` `{{np.tmdb}}`
  `{{np.trakt}}` `{{np.youtube}}`

`np.*` tokens only apply inside a Now Playing item; `path.*` only inside the per-folder storage
line. `{{np.ends_in}}` is a Discord timestamp ("in 42 minutes") that Discord keeps current by
itself.

**Now Playing layouts:**

- **Cards** (default): one message per stream, with the backdrop, a links row, the poster and
  progress. Each is posted when a stream starts and removed when it stops.
- **Fields:** one field per stream, in a single message.
- **Lines:** the streams listed in one message.

Designs can also have link buttons, and buttons with a private reply. Replies keep working after a
restart.

## Live sessions

Marquee keeps one WebSocket open to Jellyfin (`/socket`, `SessionsStart`).
- **Fast updates:** playback starts, pauses and stops reach the history recorder, the Now Playing
  panels and Home within a second or two, instead of on the next 20–30 second poll.
- **Home:** its session cards update in place, over server-sent events (`/api/live/stream`).
- **Cross-check:** the pushed list is checked against `GET /Sessions` after connecting, and every
  few minutes. If the two ever disagree, or the socket drops, Marquee falls back to polling by
  itself.
- **Where to see it:** the toggle and status are in **Settings → Tasks**, and the header shows
  `live` or `polling`.

## Drive and RAID health

**Settings → Drives** reads the kernel's view of the disks from inside the container, with no
privileges needed:
- mdadm array state;
- rebuild, resync and check progress, with time left;
- member drives;
- each drive's temperature.

On Windows it uses Windows' own verdict for each disk; temperatures there need the app to run as
administrator.

Alerts go to a Discord channel you pick, and to any webhook with the `storage_alert` event:
- an array degraded, or healthy again;
- a rebuild or monthly check started or finished (with the mismatch count);
- a drive hot, cooled or gone;
- a volume nearly full.

Drive temperatures on Linux need the host's `drivetemp` module:

```bash
sudo modprobe drivetemp
echo drivetemp | sudo tee /etc/modules-load.d/drivetemp.conf
```

## Sonarr and Radarr

Marquee posts what's new on the server to Discord, as people read it:
- **New series:** once, when every episode is in. If imports stop for 3 days with some still
  missing, it posts anyway, as "157 of 160 episodes".
- **New season:** "Season 2 · 10 episodes".
- **New episode(s):** "S29E05 · Title", or "S02E06–E08".
- **New movie.**

**Connect** them under **Settings → Connection** (Sonarr `http://sonarr:8989`, Radarr
`http://radarr:7878`, each with its API key from its own Settings, General).

**Take over their Discord channels** with one click:
- Marquee posts to the same Discord channels, picked by the same Sonarr/Radarr tags.
- It can switch Sonarr's and Radarr's own Discord posts off, so nothing posts twice.
- It shows exactly what it will change first.

**How it works:**
- It reads their import history every minute.
- It waits 3 minutes after a download's last file.
- It skips upgrades.
- On its first start it posts nothing old, and holds every show that's still filling (some episodes
  in, under 50%). A show with nothing downloaded isn't held.

The details are in [docs/setup-api.md](setup-api.md#sonarr-and-radarr).

## Update notices

The console tells you when a newer Marquee is out, with its notes and the steps to copy.
- **How it knows:** once at start and then once a day, the server asks GitHub for the latest release
  of DesyncStudios/Marquee. It's one plain request with a 10-second timeout; nothing about you or
  your server goes with it. If GitHub doesn't answer, it tries again an hour later.
- **Turning it off:** Settings has a switch (`update_check`, on by default). Off, Marquee never asks.
- **Updating:** Marquee can't update itself. It has no access to Docker (no `docker.sock`), on
  purpose, because that access would mean control of the whole machine. Every install uses the
  `ghcr.io/desyncstudios/marquee:latest` image, so there's no version to type:
  - Portainer: Stacks, your Marquee stack, **Update the stack** with **Re-pull image** on.
  - Docker Compose: `docker compose pull && docker compose up -d`.
  - Unraid: Docker tab, Check for Updates, apply update.
  - If your image line names a version, change it to `:latest` once.
- **The Windows app** checks and installs its own updates (Settings, Updates), so its built-in
  server doesn't ask GitHub too.
- Betas aren't offered: only full releases count, and a beta is offered its full release.

The details are in [docs/setup-api.md](setup-api.md#update-notices).

## Seerr

Connect Seerr (Jellyseerr or Overseerr) under **Settings → Connection → Seerr connection**.
- **The key:** Marquee sends the Seerr API key in the `X-Api-Key` header.
- **What it offers:** connection diagnostics, reviewing, approving and declining requests, and user
  permissions, all under **Libraries → Seerr**.
- **Permissions:** the Seerr account behind the key needs the rights for each of those.

## The Windows app

Install `MarqueeSetup-<version>.exe`, or run `Marquee-Portable.exe`; no Docker needed.

- **It runs everything itself.** Marquee and its Discord bot run inside the app. They connect to
  Jellyfin on this PC (found automatically) or anywhere on the network.
- **The bot stays online.** Closing the window keeps the app in the tray.
- **Your other devices can use it.** A switch lets the Marquee app on your phone and other
  computers on the network reach it too.
- **The same app works with a server.** With Jellyfin on a server or NAS, the app asks that
  server's Marquee for the data, signed in with its own token.

Data goes in `%LOCALAPPDATA%\Marquee`. These are the same files as `/config` in Docker, so a backup
moves between the two. Build the app with `powershell -File desktop\build.ps1`; more in
[desktop/README.md](../desktop/README.md).

## Remote access

Both setups work away from home:
- a **Cloudflare Tunnel** gives Marquee an address on your own domain that opens anywhere;
- **Tailscale** shares it privately with your own devices.

Use one or both.
- **Jellyfin on this PC:** the app sets them up itself (Settings → Remote access).
- **Jellyfin on a server or NAS:** point your tunnel or your tailnet at the server's port 8099,
  like any other service there.
  - Do the first setup at home: setup only answers on your own network.
  - Afterwards the app reaches Marquee through the tunnel too, with the password.

Set a password before Marquee can be reached from outside your network. Don't forward port 8099 on
your router.

## Troubleshooting

- **Posters or links don't load in Discord:** the public Jellyfin address is blank, or not
  reachable from the internet. *Test connection* warns when it's unset.
- **Storage says "Not mounted":** your media folder isn't mounted into the container at `/media`,
  or `STORAGE_PATHS` points somewhere that isn't mounted. Check with `docker exec marquee ls /media`.
- **A panel won't post:** the bot isn't in that server, or can't post in that channel. The Discord
  page says which, and how to fix it.
- **Can't reach `jellyfin`:** the container isn't on Jellyfin's network. Use Jellyfin's address
  instead, or join its network.
- **Slash commands missing:** give Marquee your Discord server's ID. The bot's own troubleshooting
  is in [docs/discord-bot.md](discord-bot.md#troubleshooting); Docker's is in
  [docs/docker.md](docker.md#troubleshooting).

## Security

Set a password in **Settings → Connection → Login & security** before Marquee can be reached from
outside your network. With no password, the console is open to anyone on your network with the
Marquee app.

- **Sign-in throttling.**
  - Each address gets 5 wrong passwords in 15 minutes. After that, sign-in from it pauses for 1
    minute, doubling with every further wrong password, up to an hour. A correct password resets
    the count.
  - When many addresses fail at once, every attempt is slowed instead, so a distributed guesser
    can't lock you out.
  - Through a Cloudflare Tunnel the real visitor address (`CF-Connecting-IP`) is used. Forwarded
    headers are believed only from your own network.
- **Lockout alerts.** The first lockout of an address is posted to the drive-alert Discord channel
  (Settings → Drives), if one is set.
- **Passwords** must be at least 10 characters and not a common word. A shorter password set
  before this rule still works, but Settings asks you to change it.
- **The Marquee apps sign in with a token of their own**, sent as `Authorization: Bearer`.
  Settings → API keys lists each one as "Device: …". Remove one there to sign that app out.
- **Changing or turning off the password** needs a signed-in app and the current password.
  - A change signs out every other device, the other apps included. Only the app you changed it
    from stays signed in.
  - API keys made for scripts stay.
- **Secrets stay on your machine,** in Marquee's database in your data folder. The Windows app also
  encrypts the Discord bot token with Windows' own protection (DPAPI). Backups hold these secrets
  too, so keep them private.
- **Headers:** every response carries `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin` and a restrictive `Permissions-Policy`.
- **API keys** (Settings → API keys) are for scripts. Send them as `x-api-token` (or
  `Authorization: Bearer`).

Found a security problem? See [SECURITY.md](../SECURITY.md) for how to report it privately.

## Local development

Requires **Python 3.11+** (the Docker image uses 3.12). Outside Docker the defaults suit a PC: data
in your app-data folder, and this machine's drives and time zone.

```bash
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
# create a .env with JELLYFIN_INTERNAL_URL (e.g. http://localhost:8096) and JELLYFIN_API_KEY
python -m app.main        # http://localhost:8099, opened in the Marquee app
pytest                    # run the tests
```

A plain browser gets the "Marquee opens in its app" page; [tools/dev/README.md](../tools/dev/README.md)
says how to see the console in a browser while developing. The setup and discovery API the apps use
is [docs/setup-api.md](setup-api.md).

---

Made by Desync Studios. © 2026 Desync Studios.
