<p align="center">
  <img src="docs/img/banner.png" alt="Marquee: your Jellyfin server, live" width="100%">
</p>

<p align="center">
  <a href="https://github.com/DesyncStudios/Marquee/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/DesyncStudios/Marquee?label=release&color=3FD0FF"></a>
  <a href="https://github.com/DesyncStudios/Marquee/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/DesyncStudios/Marquee/total?label=downloads&color=3FD0FF"></a>
  <img alt="Jellyfin 10.10 or newer" src="https://img.shields.io/badge/Jellyfin-10.10%20or%20newer-AA5CC3">
  <img alt="Server: Windows or Docker" src="https://img.shields.io/badge/server-Windows%20%C2%B7%20Docker-2E323B">
  <img alt="Apps: Windows and Android" src="https://img.shields.io/badge/apps-Windows%20%C2%B7%20Android-2E323B">
  <a href="LICENSE"><img alt="License: PolyForm Strict 1.0.0" src="https://img.shields.io/badge/license-PolyForm%20Strict-9B8CFF"></a>
  <a href="https://buymeacoffee.com/aarondesync"><img alt="Buy me a coffee" src="https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?logo=buymeacoffee&logoColor=000000"></a>
</p>

<p align="center">
  <a href="#install"><b>Download for Windows</b></a> ·
  <a href="#docker">Run it in Docker</a> ·
  <a href="#android">Android app</a> ·
  <a href="docs/discord-bot.md">Set up the Discord bot</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <img src="docs/img/hero-apps.png" alt="Marquee's Home page in the Windows app and on Android, with a demo server" width="100%">
</p>

**Your Jellyfin server, live.** Marquee watches your Jellyfin server for you. It shows who's watching
right now, keeps every play in its own history, tells you before a drive fails, and runs your own
Discord bot, which keeps live Now Playing cards in your server's channel and posts what's new from
Sonarr and Radarr.

Install it on Windows in a minute, or in Docker next to Jellyfin, then open it from the Marquee app
on Windows or Android. Free for home use, it runs on your own machine, and there's no account.

## ✨ One app instead of four

<p align="center"><img src="docs/img/one-app.png" alt="A stats tool, a plugin, a Discord bot and a status page, replaced by one Marquee" width="100%"></p>

Most Jellyfin admins stitch together a stats tool, a plugin, a Discord bot and a status page.
Marquee does all of it with one install and one small database file, and there's nothing to add to
Jellyfin.

<a id="features"></a>
## 🎬 Features

<p align="center"><img src="docs/img/what-it-does.png" alt="Live now playing, history and statistics, the Discord bot, notifications, server health, server admin, updates and the apps" width="100%"></p>

- 📺 **Live now playing.** Every stream with its poster, progress, quality and device: direct play
  or transcoding, at a glance.
- 📊 **History and statistics.** Marquee keeps its own record of every play: top shows, busiest
  hours, every user and library. Bring your old history with you from a Jellystat backup or the
  Playback Reporting plugin.
- 🤖 **Your own Discord bot.** Now Playing, Server health and Storage posts that keep themselves up
  to date in your channel, set up in a few guided steps. Design your own panels with a live
  preview, plus slash commands and webhooks.
- 🔔 **Notifications.** New shows, seasons, episodes and movies from Sonarr and Radarr, posted to
  Discord as they arrive, in the channels you already use. Set it up on the Discord page.
- 🩺 **Server health.** Drive health, free space and Jellyfin's status, with an alert in Discord the
  moment something changes.
- 🛠️ **Server admin.** Run Jellyfin's tasks, scan libraries, restart Jellyfin, back up Marquee, and
  approve requests from Seerr (Jellyseerr or Overseerr), all from one place.
- 🔁 **Updates.** Marquee tells you when there's a new version. On Docker it's one step: every
  install uses the `:latest` image, so you **Update the stack** with **Re-pull image** on. The
  Windows app updates itself, and Android updates in one tap.
- 📱 **In your tray and in your pocket.** A Windows app that lives in your tray, and an Android app
  with home-screen widgets. The iPhone app is next.

**Also included:**
- **Broadcast:** put a message on everyone's Jellyfin screen (needs a small Jellyfin plugin).
- **Webhooks** to Discord or any web address when a play starts or ends, when something new
  arrives, or on a schedule.
- **Detail pages** for every user, library, title and IP address.
- **Alerts** for drives and RAID arrays, and when someone keeps guessing your password.
- **9 themes,** from Graphite and Daylight to Redline and Mono.
- An optional IP-to-location lookup that never leaves your machine, API keys for your own scripts,
  a log viewer and built-in docs.

## ⚖️ How it compares

| | Marquee | Jellyfin dashboard | Playback Reporting | Jellystat | Discord request bots |
|---|:---:|:---:|:---:|:---:|:---:|
| Who's watching now | ✅ | ✅ | — | ✅ | — |
| Watch history and statistics | ✅ | activity log | ✅ | ✅ | — |
| Drive health and storage alerts | ✅ | — | — | — | — |
| Live Discord panels you design | ✅ | — | — | — | — |
| Approve Seerr requests | ✅ | — | — | — | some |
| Windows app and Android widgets | ✅ | — | — | — | — |
| Extra database to run | none | none | none | PostgreSQL | varies |

Checked against each project's own docs in November 2026. Spotted something out of date? Open an
issue.

<a id="install"></a>
## 🚀 Install

> [!IMPORTANT]
> **Marquee comes in two parts.**
> - **The Marquee server** does the work. It records plays, reads the drives and keeps your Discord
>   bot online. It runs next to Jellyfin and stays on.
> - **The Marquee apps** for Windows and Android are how you see it and control it, from any PC or
>   phone at home.

**You need:** Jellyfin 10.10 or newer · a Jellyfin admin account · Windows 10 or 11, or Docker · a
Discord server, only for the bot.

Where the server goes depends on where Jellyfin runs:

| Jellyfin runs on | What to install |
|---|---|
| **Your Windows PC** | Just the [Windows app](#windows). It runs the server inside itself, bot included, so there's nothing else to set up. Everything stays online while that PC is on. |
| **A NAS, Unraid or a Linux server** (often in Docker) | The [Docker image](#docker) on that machine, next to Jellyfin. Then the Windows or Android app on any PC or phone, connected to it. |

> [!NOTE]
> The console opens only in the Marquee apps for Windows and Android. A web browser pointed at
> Marquee just shows where to get them.

<a id="windows"></a>
### 🪟 Windows

Download the installer from [the latest release](https://github.com/DesyncStudios/Marquee/releases/latest)
(`MarqueeSetup-<version>.exe`, or `Marquee-Portable.exe` if you'd rather not install it) and run it.
If Jellyfin is on this PC, Marquee finds it. Sign in with your Jellyfin admin account, and that's it.
If your Marquee server runs in Docker, the app finds that server on your network instead. Pick it
and sign in.

Windows 10 (1809 or later) and 11, 64-bit. No admin rights needed.

> [!WARNING]
> **Windows may say "Windows protected your PC".** That's SmartScreen. It warns about new apps it
> hasn't seen many people install yet. Click **More info**, then **Run anyway**. To check the file
> first, compare its checksum with the one on the release page.

<a id="android"></a>
### 🤖 Android

Download the APK from [the latest release](https://github.com/DesyncStudios/Marquee/releases/latest) on
your phone and open it. Android asks once to allow installs from your browser. Then type your
Marquee's address, sign in, and add the widgets.

Android 8 or newer. The APK is signed with this key (SHA-256):
`37:01:6D:58:54:14:B5:F0:04:B3:B1:40:8B:76:58:8E:23:9D:01:F7:2F:79:63:BF:1A:E7:1E:9F:DB:CC:B6:B0`

<a id="docker"></a>
### 🐳 Docker

For a NAS, Unraid, Synology, TrueNAS or any Linux server. Run it on the same machine as Jellyfin,
so Marquee can read that machine's drives:

```yaml
services:
  marquee:
    image: ghcr.io/desyncstudios/marquee:latest
    container_name: marquee
    restart: unless-stopped
    ports:
      - "8099:8099"
    volumes:
      - ./marquee-data:/config          # Marquee's data: keep this folder
      - /path/to/your/media:/media:ro   # CHANGE: your media, so Marquee can show free space
    environment:
      - TZ=Etc/UTC                      # CHANGE: your time zone, so stats use your hours
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

1. Save this as `docker-compose.yml` and change the two marked lines. Or download ours, with every
   option explained:
   `curl -fsSLO https://raw.githubusercontent.com/DesyncStudios/Marquee/main/docker-compose.yml`
2. Run `docker compose up -d`.
3. Open the Marquee app for Windows on a PC on the same network. It finds this server and walks you
   through setup.

The [Docker guide](docs/docker.md) covers Portainer, Unraid, Synology and TrueNAS step by step, and
updating, file permissions and drive temperatures too. Unraid users can use the template in
[`deploy/unraid`](deploy/unraid/marquee.xml).

## 🏁 After you install

1. **Connect Jellyfin.** Sign in with a Jellyfin admin account. Marquee makes its own API key and
   doesn't keep your password.
2. **Choose a password,** so only you can open the console. You can skip it at home, but you need
   it to open Marquee from outside.
3. **Add your Discord bot** if you want live posts in a channel. Optional. The **Discord** page walks
   you through it in a few minutes. [Every click](docs/discord-bot.md)
4. **Bring in your old history** from Jellystat or Playback Reporting, in Settings → Maintenance.
   Optional.
5. **Get the phone app,** and add its widgets to your home screen.

<a id="guides"></a>
## 📖 Guides

<details>
<summary>🤖 <b>Set up your Discord bot</b> · about 5 minutes</summary>

<br>

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), click **New
   Application** and name it, for example "Marquee".
2. Go to **Bot**, click **Reset Token** and copy the token. Treat it like a password. Leave the three
   "Privileged Gateway Intents" switches off: Marquee doesn't need them.
3. In Marquee, open the **Discord** page and paste the token under **Paste your bot's token**.
   Marquee checks it with Discord and starts the bot. (In Docker you can set `DISCORD_TOKEN`
   instead.)
4. Press **Add your bot to your server**, pick your server and click **Authorize**. The bot only asks
   to view channels, send messages, embed links, attach files and use external emoji.
5. Choose the channel and what to post: Now playing, Server health and Storage. Press **Finish**. The
   bot keeps them up to date from then on.

Slash commands: `/nowplaying`, `/storage`, and for admins `/marquee_panel` and `/marquee_refresh`.
Admins are the people you list in Settings, Discord bot, or anyone with Manage Server if you list
nobody.

Every click, the Docker way and troubleshooting: [docs/discord-bot.md](docs/discord-bot.md).

</details>

<details>
<summary>🌍 <b>Open Marquee away from home</b></summary>

<br>

- **Windows app:** Settings → Remote access sets it up for you. **Tailscale** keeps Marquee private
  to your own devices. A **Cloudflare Tunnel** gives it an address anyone can reach, so Marquee makes
  you set a password first.
- **Docker:** use your own Tailscale, Cloudflare Tunnel or reverse proxy, and set a password first.
  Do the first setup at home: setup only answers on your own network.
- Don't forward port 8099 on your router. The options above are safer and need no open ports.

</details>

<details>
<summary>🔁 <b>Update Marquee</b></summary>

<br>

- **Windows app:** it tells you in the tray and in Settings → Updates. Click **Install**. Your data
  stays.
- **Docker:** it's one click or two commands, with no version to type, because every install uses
  the `:latest` image. The console tells you when there's a new version (Settings → Updates).
  - Portainer: Stacks, your Marquee stack, **Update the stack** with **Re-pull image** on.
  - Docker Compose: `docker compose pull`, then `docker compose up -d`.
  - If your image line names a version, change it to `:latest` once.

  Your data stays in your `marquee-data` folder. Marquee can't update itself: it has no access to
  Docker, on purpose.
- **Android:** the app tells you, and one tap downloads and installs the new version over the old
  one. Your settings stay.

</details>

<details>
<summary>💾 <b>Back up, restore or move to a new machine</b></summary>

<br>

- Settings → Maintenance: back up now, download a backup, or restore one from the list or from a
  file.
- Automatic backups are off until you turn them on there. Every 24 hours is a good start, and
  Marquee keeps the last 7.
- To move, install Marquee on the new machine and restore your latest backup.
- A backup holds everything, keys and tokens included, so keep it as private as a password.

</details>

<details>
<summary>🗑️ <b>Uninstall</b></summary>

<br>

- **Windows:** Settings → Apps → Marquee → Uninstall. It asks whether to delete your data too, and
  keeps it unless you say so.
- **Docker:** run `docker compose down`. Delete the `marquee-data` folder if you don't want the data.
- **Jellyfin:** remove the "Marquee" API key in Jellyfin's Dashboard → API Keys.
- **Discord:** remove your bot from your server, or delete it in the Developer Portal.

</details>

<details>
<summary>📚 <b>The technical reference</b></summary>

<br>

- [Reference](docs/reference.md): how Marquee works, every setting, design tokens, live sessions,
  drive health, Seerr, troubleshooting and security.
- [Docker guide](docs/docker.md): Compose, Portainer, Unraid, Synology and TrueNAS.
- [Discord bot guide](docs/discord-bot.md): every click, and troubleshooting.
- [Setup and app API](docs/setup-api.md): what the Marquee apps call.
- [Third-party notices](THIRD-PARTY-NOTICES.md): the parts made by others, and their licences.

</details>

<a id="screenshots"></a>
## 📸 Screenshots

| | |
|:---:|:---:|
| <img src="docs/img/screen-live.png" alt="Live server: throughput, stream map and drives" width="100%"><br>**Live server:** throughput, stream map, drives | <img src="docs/img/screen-activity.png" alt="Activity: every play as it happens, with who, what and on which device" width="100%"><br>**Activity:** every play, who and on what |
| <img src="docs/img/screen-statistics.png" alt="Statistics: top shows and the prime-time heatmap" width="100%"><br>**Statistics:** top shows, prime-time heatmap | <img src="docs/img/screen-windows-setup.png" alt="The Windows app's first start" width="100%"><br>**Windows setup:** first start, two minutes |
| <img src="docs/img/screen-discord-setup.png" alt="The Discord page's guided steps for your own bot" width="100%"><br>**Discord page:** your bot, set up in a few guided steps | <img src="docs/img/screen-discord-channel.png" alt="Live Now Playing and Server health posts in a Discord channel" width="100%"><br>**In Discord:** live posts in a channel |
| <img src="docs/img/screen-android-home.png" alt="Marquee's Home page in the Android app" width="260"><br>**Android:** Home on your phone | <img src="docs/img/screen-android-widgets.png" alt="Android widgets: stats, now playing and recently added" width="260"><br>**Android widgets:** stats, now playing, recently added |

<p align="center"><img src="docs/img/screen-notifications.png" alt="Notifications on the Discord page: Sonarr and Radarr connected, and a New series post as it looks in Discord" width="70%"><br><b>Notifications:</b> Sonarr and Radarr, posted to Discord as things arrive</p>

## 🧭 How it fits together

<p align="center"><img src="docs/img/how-it-fits.png" alt="Jellyfin, Marquee on the Jellyfin machine, and the Windows app, the Android app and Discord" width="100%"></p>

- **Your Jellyfin:** Marquee reads it with an API key. Nothing is installed in Jellyfin.
- **Marquee:** on the Jellyfin machine, in the Windows app or in Docker. It keeps the history and
  runs your Discord bot.
- **Where you see it:** the Windows app, the Android app, and Discord.

<a id="faq"></a>
## ❓ FAQ

<details>
<summary><b>Is it free?</b></summary>

<br>

Yes, for home and any other noncommercial use. No account, no subscription, no ads.

</details>

<details>
<summary><b>Can I open it in a web browser?</b></summary>

<br>

No. The console opens only in the Marquee apps for Windows and Android, which keeps it simple and
safe. A browser pointed at Marquee shows where to get the apps. The iPhone app is in the works.

</details>

<details>
<summary><b>Can I change the code or share it?</b></summary>

<br>

No. You can read it and run it for free, but the license doesn't allow changes or copies, so there's
one Marquee and it always comes from here. Got an idea? Open an issue. See
[the license in plain English](#license).

</details>

<details>
<summary><b>Does it send my data anywhere?</b></summary>

<br>

No. There's no telemetry and no account. Marquee only talks to your Jellyfin, and to Discord, Seerr,
Sonarr, Radarr and webhooks if you add them. Posters on Seerr requests load from TMDB, as they do in
Seerr itself.

Once a day, Marquee asks GitHub whether there's a new version: the server, the Windows app and the
Android app. It's one plain request for the latest release, with nothing about you or your server in
it. You can turn the server's check off in Settings → Updates.

</details>

<details>
<summary><b>Do I need a Jellyfin plugin?</b></summary>

<br>

No. Marquee uses an API key and keeps its own history. Only Broadcast, which puts messages on
Jellyfin screens, needs a small plugin.

</details>

<details>
<summary><b>Why is Marquee on Jellyfin's Devices page?</b></summary>

<br>

It shouldn't be. Marquee always reads Jellyfin with its own API key, and API keys never show
up under Devices. If an older setup connected Marquee with a sign-in instead, Marquee switches
itself to its own "Marquee" API key when it starts, checks the key works, and only then signs the
old sign-in out, which removes the Devices entry. If it can't switch, for example because the
account isn't a Jellyfin admin, Settings → Connection says why and has a **Switch now** button.

</details>

<details>
<summary><b>My Discord bot stopped working. What happened?</b></summary>

<br>

Most often its token was reset, or the bot was deleted, in Discord's Developer Portal. Marquee's
Discord page then says Discord turned the token down and asks for a new one: open your bot in the
[Developer Portal](https://discord.com/developers/applications), press **Bot → Reset Token**, and
paste the new token on the Discord page.

</details>

<details>
<summary><b>Whose Discord bot is it?</b></summary>

<br>

Yours. You make it once in Discord's Developer Portal (free, about five minutes), and it runs inside
your own Marquee, so nobody else's service is involved. The **Discord** page walks you through it;
[docs/discord-bot.md](docs/discord-bot.md) has every click.

</details>

<details>
<summary><b>Does the computer have to stay on?</b></summary>

<br>

Yes, the one running Marquee. It records plays and runs the bot only while it's on, the same as
Jellyfin. The Windows app can start with Windows and waits in the tray.

</details>

<details>
<summary><b>Which media servers does it work with?</b></summary>

<br>

Jellyfin 10.10 or newer, and only Jellyfin. Plex and Emby aren't supported.

</details>

<details>
<summary><b>Where is my data?</b></summary>

<br>

In one folder on your machine: `%LOCALAPPDATA%\Marquee` on Windows, or the folder you mount at
`/config` in Docker. It holds one small database, your backups and the logs.

</details>

<details>
<summary><b>Can I open it away from home?</b></summary>

<br>

Yes. The Windows app sets up Tailscale or a Cloudflare Tunnel for you. See
[Open Marquee away from home](#guides).

</details>

<details>
<summary><b>Is it safe?</b></summary>

<br>

Marquee locks out password guessing, never saves your Jellyfin password, and needs no open ports.
The [security policy](SECURITY.md) lists what it does and how to report a problem privately.

</details>

<details>
<summary><b>Something isn't working. Where do I get help?</b></summary>

<br>

Open an [issue](https://github.com/DesyncStudios/Marquee/issues/new/choose) and pick Bug report or
Question. [Contributing](CONTRIBUTING.md) shows where to find your version and the log.

</details>

## 📰 What's changed

Every release's notes are on [Releases](https://github.com/DesyncStudios/Marquee/releases), and
[CHANGELOG.md](CHANGELOG.md) has a short summary of each version.

## 🗺️ Roadmap

What Desync Studios is looking at next. There are no dates and nothing here is promised. Each idea
has an issue: give it a 👍 to vote, because the count decides what gets built first.

- Invites and accounts: invite links that create Jellyfin users, with expiry and a welcome page
- Requests from Discord through Seerr
- A "leaving soon" report of what nobody watches
- A year in review for every user
- The iPhone app

<a id="license"></a>
## 📄 The license in plain English

Marquee is **source-available**, not open source. Anyone can read the code and use the app for free.
Desync Studios is the only one who changes it or hands out copies. The legal text is
[PolyForm Strict 1.0.0](LICENSE); this is what it means for you.

**✅ You can**
- Install and use Marquee for free at home, for a hobby, or in a school, charity or other
  noncommercial group
- Read every line of the code
- Report bugs and suggest ideas in Issues

**🚫 You can't**
- Change the code, or build your own version from it
- Share copies, changed or not. Send people to this page instead
- Sell Marquee or use it in a business
- Use the Marquee or Desync Studios names and logos for your own project

> [!NOTE]
> **What about the Fork button?** GitHub puts it on every public repository and it can't be turned
> off. A fork is a copy in someone's own account. It can't change this repository, and the license
> still applies to it, so it can't be changed or shared either. Copies that break the license can be
> taken down.

Want to use Marquee in a business? Ask Desync Studios by opening a
[Question](https://github.com/DesyncStudios/Marquee/issues/new/choose).

## ☕ Support Marquee

Marquee is free for home use, with no ads and no account. If you like it, you can buy me a coffee.
It helps keep new versions coming. It's completely optional, and Marquee works the same either way.

<p align="center">
  <a href="https://buymeacoffee.com/aarondesync"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy me a coffee" height="50"></a>
</p>

## 🤝 Who makes Marquee

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="branding/desync/desync_wordmark_white.png">
    <img src="branding/desync/desync_wordmark_black.png" alt="Desync Studios" width="260">
  </picture>
</p>

Marquee is made by Desync Studios and written with AI assistance (Claude). Nothing ships until it has
run on a real server: every change passes more than 400 automated tests and runs on Desync Studios' own Jellyfin
first. Found a bug or have an idea? [Open an issue](https://github.com/DesyncStudios/Marquee/issues/new/choose).
Marquee is developed by Desync Studios only, so pull requests are closed; see
[CONTRIBUTING.md](CONTRIBUTING.md).

---

<p align="center">
  © 2026 Desync Studios · License: <a href="LICENSE">PolyForm Strict 1.0.0</a>. Free to read and run for any
  noncommercial use. Changes and copies aren't allowed.<br>
  Marquee is an independent project. It isn't affiliated with or endorsed by the Jellyfin project or
  Discord.
</p>
