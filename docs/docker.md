# Running Marquee in Docker

Marquee runs wherever Jellyfin runs, and you only ever touch the Marquee app.

1. **Get the [Marquee app](../README.md#get-started)** for Windows.
2. **Jellyfin on a Windows PC?** You don't need Docker. Install the app; it
   runs everything itself.
3. **Jellyfin on a separate server or NAS?** That's what this page is for.
   It covers Unraid, Synology, TrueNAS, and a Debian or Ubuntu box.
   - Add Marquee there once, with one of the guides below.
   - Then open the Marquee app on a PC on the same network. It finds the server
     and walks you through setup.
   - After that, nothing on the server needs touching again, except updates.

**Put Marquee on the same machine as Jellyfin.** It reads that machine's own
drives for storage and drive health. The Discord bot is online only while
Marquee runs, so it belongs on the machine that's always on.

Every install below needs the same three things, and nothing else:

| | What | Default |
|---|---|---|
| Port | where the Marquee app reaches it | `8099` |
| Data folder | Marquee's database, backups and uploads (`/config`) | a folder or volume you pick |
| Media folder | optional, read-only (`/media`), for how full the drives are | none |

Then open the Marquee app on a Windows PC on the same network. It finds this
server and sets it up. Setup finds Jellyfin on its own, then asks for a password
and offers the Discord bot.

The console opens in the Marquee apps: the Windows app, and the Android app
once the server is set up. A web browser at `http://<the server's address>:8099`
only shows where to get the app.

Away from home, a Cloudflare Tunnel or Tailscale pointed at port 8099 works
too, once setup is done at home. See
[Remote access](../README.md#remote-access).

- [Docker Compose](#docker-compose)
- [Portainer](#portainer)
- [Unraid](#unraid)
- [Synology (Container Manager)](#synology-container-manager)
- [TrueNAS SCALE](#truenas-scale)
- [Updating](#updating)
- [The Discord bot](#the-discord-bot)
- [Settings you can set in Docker](#settings-you-can-set-in-docker)
- [Troubleshooting](#troubleshooting)

The image is `ghcr.io/desyncstudios/marquee`, for amd64 and arm64 (Raspberry Pi 4/5,
Apple-silicon and ARM NAS boxes). `latest` is the newest release; `edge`
follows the main branch.

---

## Docker Compose

1. Make a folder for Marquee, for example `~/marquee`, and save
   [`docker-compose.yml`](../docker-compose.yml) in it.
2. Optional: to show drive space, uncomment the media line and put your media
   folder on the left, for example `- /srv/media:/media:ro`.
3. Start it:

   ```sh
   docker compose up -d
   docker compose logs marquee
   ```

   The log names the server's address.
4. Open the Marquee app on a PC on the same network. It finds the server; if
   it doesn't, type the address from the log.

The data goes to `./marquee-data` next to the file. Marquee runs as
`PUID`/`PGID` 1000 and makes that folder its own on first start; set them to
your own numbers (`id` shows them) if you'd like the files to be yours.

## Portainer

1. **Stacks**, **Add stack**, name it `marquee`.
2. **Web editor**: paste [`portainer-stack.yml`](../portainer-stack.yml).
3. Optional: uncomment the media line and set your media folder.
4. **Deploy the stack**, then open the Marquee app on a PC on the same network:
   it finds the server.

It keeps the data in a Docker volume named `marquee_config`. No environment
variables are needed.

## Unraid

Once Marquee is in Community Applications: **Apps**, search **Marquee**,
**Install**. Until then, add the template by hand:

1. Save [`deploy/unraid/marquee.xml`](../deploy/unraid/marquee.xml) as
   `/boot/config/plugins/dockerMan/templates-user/my-marquee.xml` (the flash
   drive's `config/plugins/dockerMan/templates-user` folder).
2. **Docker**, **Add Container**, pick **marquee** from the Template list.
3. Check **Media** points at your media share (`/mnt/user/` by default), then
   **Apply**.
4. Open the Marquee app on a PC on the same network: it finds the server.
   (Marquee's **WebUI** link shows where to get the app.)

The template runs Marquee as `99:100` (Unraid's `nobody:users`, which owns
`appdata`) and keeps its data in `/mnt/user/appdata/marquee`.

## Synology (Container Manager)

DSM 7.2 or newer.

1. In **File Station**, make a folder for it, for example `docker/marquee`.
2. Open **Container Manager**, **Project**, **Create**.
   - Project name: `marquee`
   - Path: the folder from step 1
   - Source: **Create docker-compose.yml**, and paste
     [`docker-compose.yml`](../docker-compose.yml).
3. In the pasted text, set `PUID` and `PGID` to your DSM user's numbers. Over
   SSH, `id` shows them (often `1026` and `100`). Optional: uncomment the media
   line, for example `- /volume1/video:/media:ro`.
4. **Next**, **Done**. Container Manager pulls the image and starts it.
5. Open the Marquee app on a PC on the same network: it finds the server.

If DSM's firewall is on, allow port 8099 (**Control Panel**, **Security**,
**Firewall**).

## TrueNAS SCALE

TrueNAS SCALE 24.10 (Electric Eel) or newer, where apps run in Docker.

1. Make a dataset for the data, for example `apps/marquee`. TrueNAS's apps
   user is `568`, so give that dataset to `apps` (or use your own numbers below).
2. **Apps**, **Discover Apps**, the three-dot menu, **Install via YAML**.
3. Name it `marquee` and paste [`docker-compose.yml`](../docker-compose.yml) with:
   - `./marquee-data` changed to the dataset's path, for example
     `/mnt/tank/apps/marquee`;
   - `PUID=568` and `PGID=568`;
   - optional: the media line, for example `- /mnt/tank/media:/media:ro`.
4. **Save**, then open the Marquee app on a PC on the same network: it finds
   the server.

On the **Custom App** form instead: image `ghcr.io/desyncstudios/marquee`, tag
`latest`, port 8099 to 8099, a host path for `/config`, an optional
read-only host path for `/media`, and the variables `PUID`, `PGID` and `TZ`.

---

## Updating

| Install | How |
|---|---|
| Compose | `docker compose pull && docker compose up -d` |
| Portainer | **Stacks**, your Marquee stack, **Update the stack** with **Re-pull image** on |
| Unraid | **Docker**, **Check for Updates**, **Apply update** |
| Synology | the project, **Action**, **Build** (it pulls the new image) |
| TrueNAS | the app, **Update** |

Every install here uses `ghcr.io/desyncstudios/marquee:latest`, so updating is
that one click or those two commands, with no version to type. If your image
line names a version, change it to `:latest` once. The Marquee app
tells you when a new version is out.

Marquee keeps everything in `/config`, so an update never loses settings or
history. Settings, Maintenance has backups too.

## The Discord bot

Marquee posts to Discord with your own bot, which you make once in Discord's
Developer Portal. The Marquee app's **Discord** page walks you through it.
**[The Discord bot guide](discord-bot.md)** has every click, and the exact lines
for each install above if you'd rather keep the token in the container
(`DISCORD_TOKEN`). The compose and stack files already have that line,
commented out; on Unraid it's the **Discord bot token** field under **Show more
settings**.

## Settings you can set in Docker

None are needed. Everything is set up from the Marquee app. These exist for people
who prefer to set things in the container:

| Variable | What it does |
|---|---|
| `PUID`, `PGID` | Who Marquee runs as (default 1000, 1000). It makes `/config` theirs on start. With the container's `user:` set instead, it runs as that user and only checks that `/config` is writable. |
| `TZ` | Time zone for clock times, like `Europe/Berlin` (default UTC). |
| `DISCORD_TOKEN` | Your bot's token ([the Discord bot guide](discord-bot.md)). **When set, it wins over the app**, and the app shows it as set by the container. Leave it out to paste the token in the app instead. |
| `GUILD_ID` | Your Discord server ID, for slash commands straight away. Same rule as the token. |
| `AUTHORIZED_USER_IDS` | Discord user IDs for the admin slash commands. Fills in Settings on the very first start only; Settings can change them later. |
| `JELLYFIN_INTERNAL_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_PUBLIC_URL` | Fill in Jellyfin on the very first start (then setup is skipped). After that, Settings wins: change them there. |
| `STORAGE_PATHS` | Folders to show drive space for, comma-separated (default `/media`). |
| `WEB_PORT` | The port inside the container (default 8099). Change the published port instead. |
| `LOG_LEVEL` | `INFO` (default) or `DEBUG`. |

Drive temperatures on Linux need the kernel's `drivetemp` module on the host
(`sudo modprobe drivetemp`, and add `drivetemp` to `/etc/modules-load.d/` to
keep it). RAID arrays (mdadm) show without anything extra.

## Troubleshooting

**"Finish setup on your network."** Setup only works when the Marquee app
reaches the server directly, not through a reverse proxy, a Cloudflare tunnel or
Tailscale. Connect the app to `http://<server>:8099` from a PC at home once and
finish there; afterwards the proxy works with the password. See [the setup rules](setup-api.md#who-may-run-setup).

**Marquee doesn't find Jellyfin.** Type the address you open Jellyfin at, with
`:8096`, for example `http://192.168.1.50:8096`. If Jellyfin is in another
compose stack, its container name works only when both are on the same Docker
network; the server's own address always works.

**"Marquee can't keep its database there."** The data folder belongs to
someone else. Set `PUID` and `PGID` to the folder owner's numbers (`ls -ln`
shows them), or give the folder to Marquee's user:
`sudo chown -R 1000:1000 /path/to/marquee-data`.

**The app doesn't find the server.** Check the container is running
(`docker compose ps`), the published port is free, and a firewall allows it.
`docker compose logs marquee` names the address; type it into the app if the
server isn't listed.

**A browser shows "Marquee opens in its app".** That's expected: the console
opens in the Marquee app for Windows or Android, not in a web browser.

**An older Marquee stack.** Nothing to change: stacks that set
`DISCORD_TOKEN`, `GUILD_ID` and the Jellyfin variables, or run with
`user: "1000:1000"`, keep working as before.

---

Made by Desync Studios. © 2026 Desync Studios. Marquee is free to use and
source-available under the [PolyForm Strict License 1.0.0](../LICENSE).
Bug reports and ideas go to the repo's [Issues](https://github.com/DesyncStudios/Marquee/issues).
