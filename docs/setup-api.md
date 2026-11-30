# Marquee setup, discovery and app API

Marquee runs wherever Jellyfin runs, and people only touch the Marquee app:

- **Jellyfin on the same PC:** the Windows app runs Marquee inside itself.
- **Jellyfin on a separate server or NAS:** Marquee runs there in Docker, added
  once. The app finds it on the network and sets it up.

Either way the app shows **its own screens** and asks Marquee only for data.
This document is the part of that API made for the apps: finding servers,
first-run setup, the app's token, the tray's alerts and the Discord bot. Every
other `/api` call the console makes works the same way with the app's token
(see [A token for the app](#a-token-for-the-app)). The Android app uses the
same API.

Contract version `api: 1` (see [The `api` number](#the-api-number)). Every
path is under the server's address, for example `http://192.168.1.50:8099`.
The same calls work on the Marquee that runs inside the Windows app.

**The server never needs to send console pages to an app.** It still serves
them, for the Android app's in-app pages, behind a gate on the user agent:

- A request whose `User-Agent` contains `MarqueeDesktop/` (the Windows app) or
  `MarqueeAndroid/` (the Android app) gets the console.
- Anything else asking for a console page (`/`, `/settings`, `/login`,
  `/setup` ...) gets a "Marquee opens in its app" page. It comes with HTTP 200
  and the header `X-Marquee-Page: get-app`.

This is a front door, not a lock: a user agent is easy to fake, and the
password stays the real protection. Everything under `/api` is the same for
every client.

- [Errors](#errors)
- [Finding Marquee servers](#finding-marquee-servers), and [the `api` number](#the-api-number)
- [First-run setup](#first-run-setup)
- [A token for the app](#a-token-for-the-app)
- [Alerts for the tray](#alerts-for-the-tray)
- [Marquee's Jellyfin key](#marquees-jellyfin-key)
- [Discord bot settings](#discord-bot-settings)
- [The Discord page](#the-discord-page)
- [Sonarr and Radarr](#sonarr-and-radarr)
- [Rules for clients](#rules-for-clients)
- [Changes from the Desktop session's proposal](#changes-from-the-desktop-sessions-proposal)

---

## Errors

Every call in this document answers a refusal the same way, with a fitting
HTTP status:

```json
{"ok": false, "code": "password", "error": "Use at least 10 characters.", "detail": "Use at least 10 characters."}
```

- `error` is one plain sentence that says what to do. Show it as it is.
- `code` is for the client's logic (which field to highlight, which screen to show).
- `detail` is the same sentence, for the console's own fetch helper.
- Successful answers carry `"ok": true`.

Statuses: `400` something to fix, `401` sign in first (or a wrong password),
`403` setup refused for this client, `409` not now (setup done, claimed by
another device, a step missing, a value the container sets), `415` not JSON.

---

## Finding Marquee servers

### `GET /api/identity`

Says that this is a Marquee and nothing else. No sign-in, no data or
settings, `Access-Control-Allow-Origin: *`, and it answers even when Jellyfin
is down.

```json
{
  "app": "marquee",
  "name": "Home server",
  "version": "1.0.0",
  "api": 1,
  "id": "5c9660a1e389cce3",
  "setup_needed": false,
  "setup_done": true,
  "password": true,
  "edition": "docker"
}
```

| Field | Meaning |
|---|---|
| `app` | Always `"marquee"`. Anything else on port 8099 isn't Marquee. |
| `name` | Jellyfin's server name once Jellyfin is connected, else `"Marquee"`. |
| `version` | Marquee's version. |
| `api` | This contract's version, a whole number. See [The `api` number](#the-api-number). |
| `id` | A random id made on first start and kept in the database, so it survives restarts, image updates and a new IP address. Use it to recognise a server again and to list it once when it answers at several addresses. |
| `setup_needed` | `true` on a fresh server: offer "Set it up" instead of "Open". (`setup_done` is the same, inverted.) |
| `password` | `true` when the console asks for a password. |
| `edition` | `docker`, `desktop` (inside the desktop app) or `python` (run from source). |

`GET /api/healthz` (no sign-in, no outside calls) now also carries the same
`id`, so a reconnect can confirm it reached the same server. Its
`bot_configured` is `true` when a Discord bot token is set, so a client can say
"not set up" rather than "offline". (`discord_shared` is gone with the shared
bot.)

### The `api` number

`api` says which calls a server has, so an app knows what it can rely on.

- **It goes up only when the apps need something new:** a call or field an
  app depends on, or a change an older app would get wrong. Then the app can
  tell a server that has it from one that doesn't.
- **Additions an app can do without don't change it.** That means a new
  optional field, a new call the apps don't use, or a page change.
- **Nothing in this document is removed or changed incompatibly while `api`
  only grows.**
- **An app built for `api: N` works with any server that reports `N` or more.**
  A server that reports less is older than the app. Say that it needs
  updating, rather than guessing.
- The number is the same in `/api/identity` and `GET /api/setup`.

| `api` | Marquee | What it has |
|---|---|---|
| 1 | 1.0.0 | Everything in this document: identity and discovery, first-run setup, app tokens, the alerts feed, Discord bot settings. The app's token works on every console call. |
| 2 | 1.0.2 | Sonarr & Radarr arrivals: `/api/arr/*`, webhook `filters` and masked Discord addresses (`/api/webhooks/{id}/discord`). Update notices: `/api/updates` and the `update_check` setting (a 1.1.0b1 test build answers 404 there, which means no notice). The apps still accept api 1 servers; the console shows the Sonarr & Radarr page only at api 2 or more. |

### How the desktop app finds servers

Docker's default bridge network doesn't pass multicast or broadcast, so a
Marquee in Docker can't announce itself. The app looks for it:

1. Take each private IPv4 network the PC is on, as the /24 around the PC's own
   address. Skip VPN and virtual adapters (Hyper-V, WSL, VirtualBox, Docker Desktop).
2. `GET http://<address>:8099/api/identity` on every host, about 64 at a time,
   0.4 s to connect and 1 s overall. A /24 takes two to three seconds.
3. Keep answers where `app` is `"marquee"`; list each `id` once.
4. Also try the last known address and port, and `localhost`.
5. A server whose address changed (DHCP) is found again by its `id`.

8099 is the default port; keep a "Type the address" field for others.

---

## First-run setup

A fresh Marquee (no Jellyfin key, no password, setup never finished) sends
every console page to `/setup` in the apps. The Windows app runs these steps
with the calls below, in this order (a Docker install is set up from there; a
browser at `/setup` gets the "Marquee opens in its app" page):

1. **Jellyfin.** Required.
2. **Password** for the console. Recommended; can be skipped.
3. **Discord bot.** Optional; can be skipped.
4. **Finish.** Closes setup for good.

Installs configured before this existed (a Jellyfin key or a password in the
database, or Jellyfin variables in the container) count as set up and never
see it. Inside the desktop app (`MARQUEE_DESKTOP=1`) setup is always done: the
app runs its own first start.

### Who may claim a fresh server

The answer to "who may set up a fresh server", for both the web and the app:

1. **Only a device on the same network, reaching Marquee directly.** Any
   request that came through a proxy or tunnel, from a non-private address,
   with a non-local Host name, or from another website is refused (table
   below).
2. **The first device to save a step owns setup.** Its first saving call
   (`/jellyfin`, `/password`, `/discord` or `/finish`; not `detect` or `test`)
   answers with a `setup_token` and, for browsers, an `mq_setup` cookie. Every
   later saving call must carry it: the cookie, or the header
   `X-Setup-Token: <setup_token>` from an app. Another device gets `409` with
   code `claimed`: "Setup is under way on another device. Finish it there, or
   restart Marquee to start over here (or wait 15 minutes)."
   - The claim lapses after 15 minutes without a call, and a restart clears it.
   - A call that fails gives a claim it just took back.
3. **The password is step 2.** Once it's set, every setup call also needs the
   normal sign-in (the session cookie the password step sets, or the app's
   token), so from then on the server is protected the usual way.
4. **`finish` closes setup for good:** every setup call answers `409`, code
   `done`, from then on.

**No setup code in the logs.** It was considered and left out. On a NAS,
finding a container's log is harder for most people than the threat it
guards against, and the rules above already cover the real risks: someone
reaching setup from the internet or through a tunnel before the owner does,
a web page driving setup through the owner's own browser, and two devices
setting it up at once.

| Refusal `code` (403) | When |
|---|---|
| `proxy` | Any forwarding header is present (`Forwarded`, `X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `X-Real-IP`, `CF-Connecting-IP`, `CF-Ray`, `CF-Visitor`, `True-Client-IP`, `Via`, `Tailscale-User-Login` and similar): a Cloudflare tunnel, a reverse proxy (even one at home) or Tailscale Serve. |
| `public` | The client address isn't private, loopback or link-local: the internet through a port-forward, or a Tailscale `100.x` address. |
| `host` | The `Host` header isn't an IP address, `localhost`, a one-word name (`tower`, `nas`) or a local name (`.local`, `.lan`, `.home`, `.home.arpa`, `.internal`, `.localdomain`). Stops DNS rebinding. |
| `origin` | A browser sent an `Origin` that isn't this same host (another website, or `null`). Apps send no `Origin`. |

Someone behind a reverse proxy connects the app to the server's own address
once (`http://<server>:8099`); after setup the proxy works as normal.

### `GET /api/setup`

Where setup stands. No sign-in, no secrets.

```json
{
  "ok": true,
  "done": false,
  "allowed": true,
  "refusal": null,
  "claimed": true,
  "mine": true,
  "next": "password",
  "steps": {
    "jellyfin": {"done": true, "url": "http://jellyfin:8096", "public_url": "", "name": "Home server"},
    "password": {"done": false, "set": false, "skipped": false, "min_length": 10},
    "discord": {"done": false, "skipped": false, "has_token": false, "token_source": "", "editable": true,
                "bot": {"state": "off", "user": null, "user_id": null, "guilds": 0, "error": "", "invite_url": null}}
  },
  "app": "marquee", "version": "1.0.0", "api": 1, "server_name": "Home server", "edition": "docker"
}
```

- `allowed`: may **this** client run setup? When `false`, `refusal` is
  `{"code", "message"}` to show.
- `claimed` / `mine`: whether a device owns setup, and whether it's this one.
- `next`: `jellyfin`, `password`, `discord` or `finish` (`null` once done).
- `steps` is `null` once setup is done.
- `steps.discord.editable` is `false` when the container's `DISCORD_TOKEN`
  already sets the bot: the Discord step then needs no input (send `{}`).

### `POST /api/setup/jellyfin/detect`

Body `{}`. Saves nothing. Looks for Jellyfin from **the server's** point of
view, all at once, each on port 8096, answering within about 3 seconds:

1. `http://jellyfin:8096`: a container named `jellyfin` on the same Docker network.
2. `http://<the Host this request used>:8096`: Jellyfin on the server Marquee is on.
3. `http://host.docker.internal:8096`: this server, through Docker.
4. `http://<Docker's network gateway>:8096`: this server again.
5. `http://localhost:8096`, outside Docker only.

An address already in Marquee's settings comes first, if it isn't the default.

```json
{
  "ok": true,
  "found": [
    {"url": "http://jellyfin:8096", "result": "found", "id": "f3c1...", "name": "Home server",
     "version": "10.11.5", "product": "Jellyfin Server", "server_type": "jellyfin",
     "how": "a container named jellyfin on the same Docker network",
     "also_at": ["http://192.168.1.50:8096"]}
  ],
  "tried": [
    {"url": "http://jellyfin:8096", "how": "...", "result": "found", "text": "found"},
    {"url": "http://host.docker.internal:8096", "how": "...", "result": "no_answer", "text": "nothing answered"}
  ]
}
```

Each Jellyfin is listed once (by its Jellyfin id) at the best address, with
the others in `also_at`. `result` is `found`, `no_name` ("no such name on
this network"), `no_answer` ("nothing answered") or `not_jellyfin` ("answered,
but it isn't Jellyfin"); `text` says it in words for a "Marquee tried:" list.
Marquee is for Jellyfin only: a server whose `ProductName` says Emby is
`not_jellyfin` here, and `test` and `/api/setup/jellyfin` refuse it the same way.

### `POST /api/setup/jellyfin/test`

`{"url": "...", "api_key": "..."}` (`api_key` optional). Saves nothing.

```json
{"ok": true, "url": "http://192.168.1.50:8096", "name": "Home server", "version": "10.11.5",
 "product": "Jellyfin Server", "key_ok": true}
```

`url` may be typed loosely (`192.168.1.50`, `192.168.1.50:8096`, or an address
copied from Jellyfin's pages, `.../web/#/home`); without a port, `:8096` is
tried too, and the answer's `url` is the one that worked. Errors (code
`jellyfin`): "Nothing answered at ... Check that Jellyfin is running, and use
the address you open it at in a browser, with :8096." / "Jellyfin turned that
API key down. Copy it again from Dashboard, API Keys."

### `POST /api/setup/jellyfin`

Connects Jellyfin and saves it. Two ways, as in the desktop app's first start:

```json
{"url": "http://jellyfin:8096", "method": "signin", "username": "admin", "password": "...",
 "public_url": "https://jellyfin.example.com"}
```

```json
{"url": "http://192.168.1.50:8096", "method": "key", "api_key": "...", "public_url": ""}
```

- `signin` does what the desktop app's `jellyfin_sign_in` does: signs in
  once, refuses an account that isn't an administrator, reuses the newest API
  key named **Marquee** or makes one (`POST /Auth/Keys?app=Marquee`), then
  signs that session out (`POST /Sessions/Logout`). The password is never
  stored and the key is never sent back.
- `public_url` (optional): where links in Discord point. Empty if Jellyfin is
  only on your network.
- Saving claims setup (see above).

```json
{"ok": true, "url": "http://jellyfin:8096", "name": "Home server", "version": "10.11.5",
 "product": "Jellyfin Server", "public_url": "https://jellyfin.example.com",
 "setup_token": "q3V...  (only on the call that claimed setup)"}
```

Errors (code `jellyfin` unless said): "Enter Jellyfin's address, like
http://192.168.1.50:8096." (`url`) · "Jellyfin didn't accept that user name and
password." · "That account isn't a Jellyfin administrator. Marquee needs an
admin account once, to make its own key." · "Jellyfin didn't make an API key.
Make one in Dashboard, API Keys, and paste it instead." · "Paste the API key."
(`api_key`).

Marquee starts its first library scan straight away. Calling this again
replaces the connection (until `finish`).

### `POST /api/setup/password`

```json
{"password": "a short phrase works", "device_name": "Marquee Desktop on DESK-PC"}
```

```json
{"skip": true}
```

- At least 10 characters and not a common word; same rules as Settings
  (code `password`: "Use at least 10 characters." / "That password is too easy
  to guess. Try a short phrase.").
- Signs this client in (the `mq_session` cookie). From now on every setup call
  needs that sign-in, or an app token.
- `device_name` (optional, for apps) also makes the app's own token, so it
  needs no second call:

```json
{"ok": true, "password": true,
 "device": {"id": 3, "name": "Marquee Desktop on DESK-PC", "token": "mqd_..."}}
```

- `skip` leaves the console open to anyone on the network, as Marquee was
  before passwords existed. Settings, Security can add one later.

### `POST /api/setup/discord`

```json
{"token": "...", "guild_id": "123456789012345678", "admins": "234567890123456789, 345678901234567890"}
```

```json
{"skip": true}
```

- The token is checked with Discord first. One Discord turns down is a `400`
  with code `bad_token`; one that doesn't look like a token, code `token`. If
  Discord doesn't answer, it's saved anyway and the answer has a `note`.
- `guild_id` (optional): the Discord server, so slash commands show at once.
- `admins` (optional): Discord user IDs, a list or a comma-separated string.
  Empty means anyone with Manage Server.
- **IDs are strings.** Discord IDs don't fit in a JavaScript number.
- The bot starts at once. The answer is the [Discord view](#get-apidiscordconfig)
  plus `"ok": true`, after waiting up to 6 seconds for the bot to sign in, so
  `bot.state` is usually `online` already. `bot.invite_url` adds the bot to a
  server: show it next. `bot.user` is the bot's name.

### `POST /api/setup/finish`

Body `{}`. Needs Jellyfin, and the password step done or skipped. Closes
setup for good.

```json
{"ok": true, "done": true, "password": true, "next": "/"}
```

A client may also do the password step here in one go
(`{"password": "...", "device_name": "..."}` or `{"no_password": true}`), and
`{"device_name": "..."}` alone makes an app token when a password exists.
Errors: code `jellyfin` (409) "Connect Jellyfin first." · code `password` (409)
"Set a password, or skip that step, first."

---

## A token for the app

The app shows its own screens and makes every call with a token of its own.
These two headers go on every call:

```
Authorization: Bearer mqd_...
User-Agent: MarqueeDesktop/1.0.0 (Windows)
```

**The token works everywhere the `mq_session` cookie works, the same way.**
It covers:
- every `/api` call;
- the live stream `GET /api/live/stream` (server-sent events);
- posters through `/api/jfimg/...` and Discord uploads;
- backup download and restore upload;
- Seerr, Discord and Settings;
- the static files, and the console pages.

`x-api-token: <token>` is the same thing for scripts.

**What the answers mean:**
- **A good token:** `GET /api/auth/status` answers
  `{"enabled": true, "authed": true, ...}`.
- **A `401` means the token is no good** (removed, or ended by a password
  change). Nothing else answers 401: a call that fails for another reason
  answers with its own error (`400`, `404`, `409`, `500`...).
- **No password on the server:** every call works without a token. One sent
  anyway is ignored, and `/api/auth/status` says
  `{"enabled": false, "authed": true}`.

### Getting, keeping and ending a token

1. **Getting one.** Two ways:
   - During setup, `POST /api/setup/password` (or `/finish`) with
     `device_name` answers with `device.token`.
   - On a server that's already set up, `POST /api/auth/device` with the
     password (below).

   When someone turns the password on later in Settings, the app has no token
   yet: get one the same way, with the new password.
2. **Keeping it.**
   - Tokens don't expire, so there's nothing to renew.
   - To rotate one, `POST /api/auth/device` with the current token (no password
     needed), then `DELETE /api/auth/device` with the old one.
   - "Last used" is written at most once a minute.
3. **When it ends:**
   - someone removes it in Settings, API keys;
   - the app calls `DELETE /api/auth/device`;
   - **or the password is changed or turned off.** Then every app's token ends,
     except the token of the app that made the change (while a password stays
     on). The session cookies end at the same time. API keys made for scripts
     stay.
4. **After a `401`:**
   - ask for the password and get a new token with `POST /api/auth/device`;
   - don't retry the old one in a loop.
5. **Signing out.**
   - An app signs out with `DELETE /api/auth/device`, then forgets the token.
   - `POST /api/auth/logout` only clears a session cookie.

**Changing the password from the app:**
- Call `POST /api/auth/password` with the token,
  `{"current_password": "...", "new_password": "..."}`.
- The current password is always required.
- A caller that came with a token keeps it and gets no cookie.

### `POST /api/auth/device`

```json
{"name": "Marquee Desktop on DESK-PC", "password": "..."}
```

- Allowed with a signed-in session, an existing token, or the password (the
  password goes through the same throttle as the sign-in page).
- A server without a password answers `409`, code `no_password`: every call
  works without a token there.
- Answer: `{"ok": true, "id": 3, "name": "Marquee Desktop on DESK-PC", "token": "mqd_..."}`.
  The token is shown once; keep it encrypted (DPAPI).
- Tokens appear in the console's Settings, API keys, as
  "Device: Marquee Desktop on DESK-PC", with when they were last used, and
  can be revoked there.

### `DELETE /api/auth/device`

With the bearer token: revokes that token (the app forgets this server).

### `POST /api/auth/handoff`

For a window that shows the server's own pages (the Android app's in-app
pages). It turns the token into that window's session cookie. The Windows app
shows its own screens and doesn't need it.

With the bearer token (or a session). Returns a one-time code, good for 60
seconds:

```json
{"ok": true, "code": "...", "expires_in": 60, "url": "/api/auth/desktop?code=...&next=/"}
```

Open `<server><url>` in the window (change `next` to any console page, like
`/live`). It sets the session cookie and redirects, so the window never shows
the sign-in page. A code works once.

---

## Alerts for the tray

### `GET /api/alerts?since=<cursor>`

Behind the sign-in (bearer token). Poll every 30 seconds; show each item once.

```json
{
  "cursor": "a1b2c3d4:17",
  "reset": false,
  "items": [
    {"id": "a1b2c3d4-17", "time": "2026-11-28T05:16:44+00:00", "level": "warn",
     "title": "Jellyfin isn't answering", "text": "Cannot reach Jellyfin at http://jellyfin:8096: ...",
     "path": "/live", "key": "jellyfin"}
  ]
}
```

- First call: `since` empty gives everything held (the last 200). Then send
  back the `cursor` you got.
- After a restart the cursor's first part changes: an old cursor gets every
  item held, with `"reset": true`.
- `level`: `info`, `warn` or `crit`. `path` is the console page a click opens.
  `key` groups items about the same thing (`bot`, `jellyfin`, `drives`,
  `backup`, `auth`).

What it reports:

| What | Items |
|---|---|
| Discord bot | "The Discord bot is offline" (warn), "Discord turned the bot token down" (crit), "The Discord bot is back online" (info) |
| Jellyfin | "Jellyfin isn't answering" (warn), "Jellyfin is back" (info) |
| Drives and RAID | the same alerts the Discord alert channel gets (a degraded array, a hot drive, a nearly full volume...) |
| Backups | "A scheduled backup failed" (warn) |
| Sign-in | "Repeated failed sign-ins" (warn), with the address |
| New version | **Not yet.** Needs the published repo; planned like the desktop app's update check. |

The bot and Jellyfin are checked every 15 seconds, and a change must hold for
two checks (30 s) before it's reported, so a blip isn't news.

---

## Marquee's Jellyfin key

Since 1.0.1 Marquee always reaches Jellyfin with a real **API key**, never a user's sign-in token.
A sign-in token is a row on Jellyfin's Dashboard → Devices page that every request keeps fresh; an
API key never is. Older Marquees could hold a sign-in token (whatever was pasted as
`JELLYFIN_API_KEY`).

On start (and again a few times while Jellyfin doesn't answer), and whenever the Jellyfin address
or key is saved, Marquee checks its credential against GET /Auth/Keys:

- **An API key:** nothing to do.
- **A sign-in token with admin rights:** Marquee switches it for its own key, in this order:
  1. it makes a key (POST /Auth/Keys?app=Marquee) and reads the new one back;
  2. it checks the key works (GET /System/Info and GET /Sessions);
  3. it saves the key, and the client and the live socket reconnect with it;
  4. only then it signs the old token out (POST /Sessions/Logout), which removes its Devices row.

  It only signs out a sign-in that Marquee itself made (its Devices row says app Marquee). Another app's sign-in
  is left alone, and the message says so. If any step before 4 fails, nothing is signed out: the
  old token stays, and the next start or **Switch now** tries again. A sign-out that fails after
  the switch is retried at the next start.
- **A sign-in token without admin rights:** it can't make a key. The message asks for an API key.

`GET /api/settings` (and the answer to `POST /api/settings`) carries the state, never a token:

```json
"jellyfin_credential": {"kind": "sign_in", "status": "failed", "can_switch": true,
                        "message": "Marquee is signed in as a user instead of using an API key, and couldn't switch to one just now. Press Switch now to try again, or paste an API key from Jellyfin → Dashboard → API Keys."}
```

- **`kind`:** `api_key`, `sign_in`, or `unknown` (not checked yet, Jellyfin not answering, or the
  key is wrong: *Test connection* says which).
- **`status`:**
  - `""`: nothing to say;
  - `switched`: switched and the old sign-in signed out;
  - `left_alone`: switched, and another app's sign-in left in place;
  - `failed`: a sign-in that couldn't be switched yet;
  - `not_admin`: a sign-in without admin rights.
- **`message`:** one plain sentence to show in Settings → Connection, or `""`.
- **`can_switch`:** show **Switch now** (`true` while it's a sign-in).

| Call | Answer |
|---|---|
| `GET /api/jellyfin/credential` | the `jellyfin_credential` object |
| `POST /api/jellyfin/credential/switch` | **Switch now**: checks again and switches if it can; the object afterwards |

## Discord bot settings

With a session or the bearer token.

### Which value wins

For the **bot token** and the **Discord server ID**:

1. A container variable, `DISCORD_TOKEN` or `GUILD_ID`, when it's set and not
   empty. Those were the only way to set them before, so existing deploys keep
   working exactly as they did. Settings shows them as set by the container,
   read-only.
2. Otherwise the value saved in Settings, which can change at any time; the
   bot restarts by itself in a few seconds, the container doesn't.

**Admins** (`AUTHORIZED_USER_IDS`) were already kept in Settings: the
variable only fills them in on the very first start.

Inside the desktop app, an app that passes its own copy (before 1.0.0) keeps
managing it there (`token_source: "desktop"`, read-only). The 1.0.0 app passes
none and hands its copy over once with `POST /api/discord/own/token`; from then
on Marquee keeps it, as in Docker.

### `GET /api/discord/config`

```json
{
  "ok": true,
  "has_token": true,
  "token_source": "settings",
  "guild_id": "123456789012345678",
  "guild_source": "settings",
  "admins": ["234567890123456789"],
  "editable": {"token": true, "guild_id": true, "admins": true},
  "env": {"token": "DISCORD_TOKEN", "guild_id": "GUILD_ID", "admins": "AUTHORIZED_USER_IDS"},
  "desktop": false,
  "bot": {"state": "online", "user": "Marquee Bot#1234", "user_id": "999000111222333444", "guilds": 1,
          "error": "", "invite_url": "https://discord.com/oauth2/authorize?client_id=...&scope=bot%20applications.commands&permissions=314368"}
}
```

- `token_source` / `guild_source`: `env`, `desktop`, `settings`, or `""` (not set).
- `bot.state`: `off` (no token), `connecting`, `online`, `bad_token` (Discord
  refused it; `error` says what to do) or `error`. `bot.user` is the bot's name.
  (`standby` exists only in development builds with the shared bot.)
- The token itself is never in any answer or log line.

### `POST /api/discord/config`

Any of these keys; only those sent change.

```json
{"token": "...", "guild_id": "123456789012345678", "admins": ["234567890123456789"]}
```

```json
{"clear_token": true}
```

- Changing the token or server restarts the bot live; the answer waits up to
  6 seconds for it and has `"restarted": true`.
- A field a container variable sets answers `409`, code `locked`, naming the
  variable. Sending back the value it already has is fine.
- Other codes: `token`, `bad_token`, `guild_id`, `admins`.

### `POST /api/discord/restart`

Reconnects with the same token. Answer: the Discord view.

---

## The Discord page

The console's simple Discord page, with **your own bot** (1.0.0 has no shared bot; everyone makes
their own in Discord's Developer Portal: [the Discord bot guide](discord-bot.md)). The steps:

1. **Make your Discord bot** (a guide in the page; nothing is sent).
2. **Paste your bot's token**, unless `DISCORD_TOKEN` (or an older desktop app) sets it.
3. **Add your bot to your server**, and which server, if the bot is in more than one.
4. **Where should Marquee post?**
5. **What should it post?** Now playing, Server health and Storage, all in one channel.
6. **Finish**, then the everyday page.

The items live on Marquee's own machinery, so a setup made before 1.0.0 shows as already set up:
- **Now playing** and **Server health** are a panel of that kind (`now_playing`, `server_status`).
  Off takes its message down and disables the panel, so on again keeps its settings. Panels made by
  hand under Advanced keep working alongside.
- **Storage** is the drive-alert channel (`health_alert_channel_id`).

All of these need the sign-in. Every `reason`, `fix`, `result`, `notice`, `token_where` and
`error` is one plain sentence to show as it is.

### `GET /api/discord/own`

Cheap (no call to Discord), so it's safe to ask every 3 seconds while waiting for the add to finish.

```json
{"configured": true, "token_editable": true, "token_where": "",
 "bot": {"state": "online", "name": "Movie Night", "id": "999000111222333444",
         "avatar": "https://cdn.discordapp.com/avatars/...png", "error": ""},
 "invite_url": "https://discord.com/oauth2/authorize?client_id=999000111222333444&scope=bot%20applications.commands&permissions=314368",
 "added": true,
 "servers": [{"id": "123", "name": "Home Media", "icon": null}],
 "server": {"id": "123", "name": "Home Media", "icon": null},
 "channel": {"id": "456", "name": "marquee", "can_post": true, "reason": "", "fix": ""},
 "channel_reason": "",
 "items": [{"key": "now_playing", "on": true, "last_posted": "2026-11-29 10:02:00", "last_error": "", "design": null},
           {"key": "server_health", "on": true, "last_posted": "2026-11-29 10:02:00", "last_error": "", "design": 7},
           {"key": "storage", "on": false, "last_posted": null, "last_error": "", "design": null}],
 "setup_done": true, "notice": "",
 "guide_url": "https://github.com/DesyncStudios/Marquee/blob/main/docs/discord-bot.md",
 "available": true, "reason": "", "mode": "own"}
```

Since 1.0.3 each item also has `channel`: `{id, name, can_post, reason, fix}` where it posts (Now playing and Server health: the panel's channel; Storage: the drive-alert channel), or `null` when it's off or its channel is gone. The key is always there, so the console can tell a 1.0.3 server from an older one. With the bot offline, the last known name is shown.

- **`configured`:** a token is set (saved in Marquee, `DISCORD_TOKEN`, or an older desktop app).
- **`token_editable`:** `false` when `DISCORD_TOKEN` (or an older desktop app) sets the token.
  Then **`token_where`** says where to change it, for example "Your bot's token is set where
  Marquee's container is set up (DISCORD_TOKEN, in Portainer, Unraid or compose). Change it there
  and restart Marquee."
- **`bot`:** `state` is `off` (no token), `connecting`, `online`, `bad_token` (Discord turned it
  down) or `error`, with `error` as one sentence. `name`, `id` and `avatar` come from Discord
  (saved when the token was checked, so they show before the bot is online); `avatar` is a full
  image URL or `null`.
- **`invite_url`:** adds the bot to a server: scopes `bot` and `applications.commands`,
  permissions `314368` (View Channels, Send Messages, Embed Links, Attach Files, Use External
  Emojis). `""` until the bot's id is known.
- **`added`:** the bot is in at least one server (while it's offline: the last known server).
- **`servers` / `server`:** every server the bot is in, and the one Marquee uses: `GUILD_ID` when
  it's set, else the one chosen with `/server`, else the only one. `server` is `null` when the bot
  is in several and none is chosen (step 3 asks "Which server?"), or before it's added.
- **`channel`:** where Marquee posts: the one chosen here, else where its items already post.
  `can_post` is checked live, on the right to see the channel, send messages, show links and attach
  files. It always has its `name`. While the bot is offline it's the last one seen (with `can_post`
  as last known).
- **`channel_reason`:** when `channel` is `null` even though Marquee had one, a sentence that says
  why, so the page can ask "Where should Marquee post?" again:
  - the channel was deleted: "#name isn't in your Discord server any more. Choose another channel
    for Marquee.";
  - the bot is offline and hasn't seen the channel's name yet: "Marquee shows where it posts once
    your bot is online.".

  It's `""` otherwise, including before there's a token (the token step comes first).
- **`items`:** `design` is the item's design (template id) or `null` for the built-in one.
- **`setup_done`:** needs a token (saved, or `DISCORD_TOKEN`), and then Finish, or any item already
  on (an existing setup). Panels in an older database without a token don't count: the page asks
  for the token.
- **`notice`:** a sentence to show once, or `""` (for example after a token Discord couldn't
  check yet).
- **`guide_url`:** the Discord bot guide (docs/discord-bot.md) on GitHub.
- **`available` / `reason`:** the bot is online; when it isn't, `reason` says why ("Add your
  bot's token to start it.", "Your bot is starting. This takes a few seconds.", or the bot's
  error).
- **Before 1.0.0** the call isn't there (404): show the older Discord pages.

### The other calls

| Call | Body | Answer |
|---|---|---|
| `POST /api/discord/own/token` | `{"token": "..."}` | Checks it with Discord, saves it (never shown back), starts the bot and waits up to 8 seconds for it to sign in. The GET answer. |
| `POST /api/discord/own/server` | `{"server_id": "123"}` | The GET answer. Only needed when the bot is in more than one server. |
| `GET /api/discord/own/channels` | | `{"channels": [{id, name, category, can_post, reason, fix}]}`, in Discord's order |
| `POST /api/discord/own/channel` | `{"channel_id": "456"}` | the `channel` object (`can_post: false` is a normal answer). Items already on move there. |
| `POST /api/discord/own/test` | | `{"ok": true}`, after posting "Marquee is set up to post here." |
| `POST /api/discord/own/items` | `{"key": "now_playing", "on": true}`, optionally `"channel_id": "456"` (1.0.3) | `{"ok": true, "items": [...]}`; on posts at once. With `channel_id`, only that post goes there: its old message comes down (what can't be deleted stays) and the bot posts it fresh. 404 `channel` when the channel is gone, 409 `cant_post` with the fix when the bot can't post there. Storage keeps its channel in `health_alert_channel_id`. |
| `POST /api/discord/own/design` | `{"key": "now_playing", "template_id": 5}` (`null` for the built-in design) | `{"ok": true, "items": [...]}` |
| `POST /api/discord/own/finish` | | the GET answer, `setup_done: true` |
| `POST /api/discord/own/clear` | | **Clear Marquee's messages:** the bot takes down what it posted (every panel's messages, the test messages and Storage heads-ups it remembers, by id; and, where the bot happens to have Read Message History, its other messages among the latest 100 in each channel Marquee used) and turns every item and panel off. The invite doesn't ask for Read Message History. The bot stays. Other people's messages are never touched. The GET answer plus `cleared` (how many came down), `not_deleted` (how many Discord didn't let it delete: still up), `more` (always `false`) and `result`: "Marquee took its messages down. Turn something on to post again.", "Marquee took its other messages down, but Discord didn't let it delete N of them. Delete those in Discord yourself." ("that one" for 1), "Marquee took its messages down, but it couldn't look in every channel it used, so a few may still be there." or "Marquee had no messages up in your Discord server." |
| `DELETE /api/discord/own` | | **Remove Marquee from your Discord:** the same as Clear, then the bot leaves `server`. The token stays saved, so the invite link adds it back. The GET answer plus `left: true`, `not_deleted` and `result`: "Marquee left your Discord server and took its messages down.", or, when Discord didn't let it delete some, "Marquee left your Discord server, but Discord didn't let it delete N of its messages first. Delete those in Discord yourself." |

Refusal codes:

| Code | Status | When |
|---|---|---|
| `token` | 400 | it doesn't look like a bot token (an ID, the Client Secret, empty) |
| `bad_token` | 400 | Discord turned it down |
| `locked` | 409 | the container (or an older desktop app) sets the token: `error` is the `token_where` sentence; or `GUILD_ID` picks another server |
| `unreachable` | 503 | Discord couldn't be reached to check the token; nothing was saved |
| `bot_offline` | 503 | "Your bot isn't online. Check its token, and that Marquee is running." |
| `not_added` | 409 | add the bot to a server first |
| `server` | 404, 409 | the bot isn't in that server; or it's in several and none is chosen |
| `channel` | 400, 404, 409 | no channel sent; it isn't in the server any more; or none is chosen yet |
| `cant_post` | 409 | from `/test` and `/items`; `error` is the channel's `fix` sentence |
| `send` | 502 | Discord didn't take the test message |
| `unavailable` | 503 | Discord didn't let the bot leave; nothing is forgotten |
| `item`, `on` | 400 | a bad value (`item` also for Storage's design: heads-ups always use Marquee's own look) |
| `design` | 400, 404 | that design is for something else, or it's gone |

`/api/discord/shared/*` is the shared bot's, kept for development (`MARQUEE_RELAY_URL`). Without a
relay address it answers `{"available": false, "configured": false, "mode": "own"}` and makes no
call at all.

## Sonarr and Radarr

Since 1.0.2 Marquee can post what's new on the server to Discord, from Sonarr and Radarr: **New
series** (once, when every episode is in), **New season**, **New episode(s)** and **New movie**. It
reads their import history every minute and posts through the webhook event `arr_arrival`.

**Settings** (in `GET /api/settings` and `POST /api/settings`, next to Seerr's):

| Field | Meaning |
|---|---|
| `sonarr_url`, `radarr_url` | e.g. `http://sonarr:8989`, `http://radarr:7878` |
| `sonarr_api_key`, `radarr_api_key` | Sent blank to keep the saved one. Always `""` in answers; `has_sonarr_api_key` / `has_radarr_api_key` say whether one is saved. On this PC (the desktop app) they're DPAPI-encrypted at rest. |
| `arrivals_hold_new` | `true` (default): a show still filling posts once, when it's complete |
| `arrivals_quiet_days` | `3` (1–30): a held show posts anyway after this many days with no new episodes |
| `arrivals_series`, `arrivals_seasons`, `arrivals_episodes`, `arrivals_movies` | `true` each: post that kind (`arrivals_episodes` covers one episode and several). A held show still moves on when its series post is off. |

Fields left out of `POST /api/settings` keep their saved values. A page that saves only these
fields uses `POST /api/settings/patch` with just them: a blank key keeps the saved one, addresses
lose a trailing `/`, and the quiet days are kept within 1–30. The answer is the settings view
(keys blank, `has_*_api_key` set).

**Calls** (all behind the sign-in gate; no answer carries an API key or a Discord address):

| Call | Body | Answer |
|---|---|---|
| `POST /api/arr/sonarr/test`, `POST /api/arr/radarr/test` | `{"url", "api_key"}`, either optional (the saved ones are used) | `{"ok": true, "app": "Sonarr", "version": "4.0.20.3014"}` or `{"ok": false, "error": "<sentence>"}` |
| `GET /api/arr/status` | | per app: `configured`, `version` (read about once an hour, `""` until then), `primed_at` (when Marquee started reading, `null` until then), `waiting` (downloads still settling), `last_post`, `error` (a sentence or `""`); Sonarr also `held`: `[{"title", "have", "total", "since"}]`, the shows waiting to be complete |
| `GET /api/arr/tags` | | `{"sonarr": ["anime", "doc", "tv"], "radarr": [...]}`, for the webhook's "Only these tags" |
| `GET /api/arr/takeover` | | **The take-over preview.** Per app: `ok`, `error`, `turn_off_note` (one sentence for the confirmation), `connections: [{"name", "tags", "webhook": "add" \| "exists" \| "no_address", "posts_on": ["series added", "downloaded", "import complete", "upgraded"]}]`. It changes nothing: show it before the button. |
| `POST /api/arr/takeover` | `{"turn_off": true}` (the "Turn off their own Discord posts" box, on by default) | Per app: `{"added", "already", "turned_off", "failed": [names], "error"}` |

**The take-over,** only when the person clicks:
1. For each of Sonarr's and Radarr's Discord connections, Marquee adds a webhook with the same
   Discord address: event `arr_arrival`, named e.g. "Sonarr · Discord", with filters for that app
   and the connection's tags. An address it already posts to is skipped.
2. With `turn_off`, their own posts are switched off on that connection:
   - Sonarr: series added, downloaded, import complete, upgraded;
   - Radarr: **all of its Discord posts**, movie added included. Marquee's New movie replaces
     them. Every `on…` switch that's on goes off; the read-only `supportsOn…` fields stay.

   It's saved with `forceSave`, so they don't send a test message. The connections stay, so
   turning those back on in Sonarr/Radarr undoes it. A connection whose Marquee webhook couldn't be
   made is left on.

**Webhooks:** `arr_arrival` is in `GET /api/webhooks`' `events`.

**A Discord webhook's address is a secret.**
- It's never returned whole: the webhook answers carry `"url": ""`, `"discord": true`, a
  `url_hint` (the host and "••••": "discord.com/api/webhooks/••••") and `where`
  (`{"name", "channel", "server"}` once Marquee has looked them up, else `null`; the list looks
  them up in the background for its next answer).
- `PUT /api/webhooks/{id}` with a blank `url` keeps the saved address.
- `GET /api/webhooks/{id}/discord` says where it posts:
  `{"ok", "name", "channel": "#tv", "server": "Home Media", "channel_id", "server_id"}`. The names
  come from the bot when it's in that server; otherwise only the ids are filled in.
- Addresses never appear in a log line, and in the desktop app they're DPAPI-encrypted at rest.
- Every Discord post reads as Marquee: its name and its avatar.
- Other (non-Discord) addresses come back as they are, with `"discord": false`.

A webhook also gains `filters` (`arr_arrival` only, `null` = everything):

```json
{"filters": {"source": "sonarr", "tags": ["tv"]}}
```

- `source`: `sonarr`, `radarr` or `""` (both).
- `tags`: tag labels. Empty means every tag; otherwise the item needs at least one of them (any
  case).

**What's posted** (since 1.0.4, Discord webhooks get the layout of Sonarr's and Radarr's own Discord
posts, no emoji; other addresses get the data as JSON):

- a green bar; the kind as the author line, with Marquee's icon; the title, linked;
- one plain line (below); a **Links** field: The TVDB / Trakt / IMDB for shows, TMDB / Trakt / IMDB
  for movies, then Jellyfin when Marquee found the title there;
- the poster at the side and the wide fanart below (each only when Sonarr or Radarr has one); no
  footer. Posted as "Marquee" with Marquee's avatar.

| `kind` | Author | Title | The one line |
|---|---|---|---|
| `series` | New series | Face Off (2011) | "13 seasons · 160 episodes" (or "· 157 of 160 episodes") |
| `season` | New season | Face Off | "Season 5 · 13 episodes" |
| `episode` | New episode | South Park | "S29E05 · Title" |
| `episodes` | New episodes | South Park | "S02E06–E08" |
| `movie` | New movie | Hot Fuzz | "2007 · 2h 1m" |

The data also carries `source`, `tags` (labels), `line`, `lines`, `overview`, `poster`, `fanart`,
`ids` (`tvdb`, `tmdb`, `imdb`), `link` and `link_label`.

**Jellyfin:** when Jellyfin's public address (`jellyfin_public_url`) or a link template is set, and
Jellyfin already has the show or movie (matched by its TVDB/TMDB/IMDb id, else by its exact name and
year), the title links to it and "Jellyfin" (the link label in Settings) ends the Links field.
Otherwise the title links to the TVDB or TMDB page. Discord webhooks can't carry buttons.

**When:**
- **First start:** Marquee starts reading from then on and posts nothing older. With
  `arrivals_hold_new`, every show that's still filling (some episodes in, under 50 %) is held, and so is
  any show added later. A held show with nothing in and no import is let go without a post.
- **Batching:** imports are batched per download, and posted once the newest file is 3 minutes old.
- **Upgrades** (a better copy of a file already there) are skipped.

## Update notices

Since 1.0.2. Once at start (30 seconds in) and then once a day, the server asks GitHub for the latest
release of DesyncStudios/Marquee. If GitHub didn't answer, it asks again an hour later.

**What is sent:** one `GET https://api.github.com/repos/DesyncStudios/Marquee/releases/latest`,
10-second timeout, with `Accept`, `X-GitHub-Api-Version` and `User-Agent: Marquee`. No version, server
id, address, cookie or token. The answer is kept in memory; nothing is written to the database.

**Which releases count:** drafts and pre-releases are skipped (GitHub's "latest" never returns them).
Versions compare like the Windows app's: `dev < a < b < rc < final`, so `1.0.3 > 1.0.3b2 > 1.0.3b1 >
1.0.2`, and `v1.0.3`, `1.0.3` and `1.0.3-beta.1` / `1.0.3b1` are read alike.

**The switch:** the `update_check` setting, on by default. It's in `GET /api/settings`, and
`POST /api/settings/patch {"update_check": false}` turns it off. Off, the server never asks, and
`/api/updates` shows no release.

**No version to type:** every install file (docker-compose.yml, portainer-stack.yml, the Unraid
template, the TrueNAS steps) uses `ghcr.io/desyncstudios/marquee:latest`, and CI publishes `:latest`
with every release tag. So the steps are the same for every release: one click in Portainer or
Unraid, or two commands with Compose.

### `GET /api/updates`

Signed in. Answers at once from memory; it never waits for GitHub.

```json
{
  "current": "1.0.2",
  "managed_by": "server",
  "enabled": true,
  "latest": "1.0.3",
  "newer": true,
  "notes": "## What's new\n\n- Smaller fixes",
  "release_url": "https://github.com/DesyncStudios/Marquee/releases/tag/v1.0.3",
  "published_at": "2026-12-05T17:00:00Z",
  "image": "ghcr.io/desyncstudios/marquee:1.0.3",
  "checked_at": "2026-12-05T18:00:00Z",
  "error": "",
  "can_self_update": false,
  "how": "Marquee can't update itself: it has no access to Docker (no docker.sock), on purpose. Copy one of these steps instead.",
  "steps": [
    {"id": "portainer", "title": "Portainer",
     "text": "Stacks, your Marquee stack, Update the stack with Re-pull image turned on. Its image line stays:",
     "path": ["Stacks", "your Marquee stack", "Update the stack", "Re-pull image: on"],
     "copy": "image: ghcr.io/desyncstudios/marquee:latest"},
    {"id": "compose", "title": "Docker Compose",
     "text": "In the folder with your docker-compose.yml:",
     "copy": "docker compose pull && docker compose up -d"},
    {"id": "unraid", "title": "Unraid",
     "text": "Docker tab, Check for Updates, then apply update on Marquee.", "copy": ""},
    {"id": "pinned", "title": "Pinned to a version?",
     "text": "If your image line names a version, change it to :latest once.", "copy": ""}
  ]
}
```

- **`newer`** is the one to show a notice on. `latest` is GitHub's latest release, even when it isn't
  newer (then `steps` is `[]` and `how` is `""`).
- **`steps`** never name a version. A step with a `copy` value is a card with a Copy button
  (Portainer, Compose); a step with `copy: ""` is a plain line (Unraid, and the one for people who
  pinned a version).
- **`notes`** is the release's markdown, HTML comments dropped, cut at a line near 1200 characters
  (ending `…` when cut). Render it as markdown, with links opening outside the app.
- **`image`** names the release itself, `ghcr.io/desyncstudios/marquee:<latest>`, for reference;
  `""` until a release is known. The steps use `:latest`.
- **`error`** is a sentence to show quietly ("Couldn't reach GitHub. Marquee tries again in an hour.").
  What was found before stays in the answer.
- **`latest: null`** means no release is known yet: not checked yet, GitHub down on the first try,
  no release published, or the switch off (`enabled: false`).
- **`managed_by: "app"`**: the desktop app's own server. The Windows app updates itself, so the
  server doesn't ask GitHub; `latest` is `null`, and `how` says "The Windows app updates Marquee
  itself: open Settings, Updates in the app." Point there instead of showing steps.
- **`can_self_update`** is always `false`: no Docker socket, by design.

### `POST /api/updates/check`

Signed in. "Check now": asks GitHub at once (at most once a minute; sooner, it answers what it has)
and returns the same shape as `GET /api/updates`. With the switch off, or `managed_by: "app"`, it
asks nothing.

## Rules for clients

- Send `Content-Type: application/json` on every setup `POST`, even `{}`.
- A browser page calls from the server's own address (same origin). An app
  calls directly and sends no `Origin`.
- Send `Authorization: Bearer <token>` and the app's user agent
  (`MarqueeDesktop/<version>` or `MarqueeAndroid/<version>`) on every call.
  Treat a `401` as "the token is gone", and nothing else as that.
- Check `api` in `/api/identity` before relying on a call
  ([The `api` number](#the-api-number)).
- Keep the `setup_token` until `finish`, and send it as `X-Setup-Token`.
- Show `error` texts as they are.
- Treat every ID (server, user, bot, alert) as a string.
- Never log or store what the person typed into a token or password field.
  Store the app's own token encrypted.

## Changes from the Desktop session's proposal

The note `desktop-needs-from-server.md` (2026-11-27) was the input; this is
what was built:

| Proposed | Built |
|---|---|
| `GET /api/identity` with `app, version, id, name, setup_needed, password` | As proposed, plus `api`, `edition` and `setup_done`. |
| `/api/healthz` gains `id` | Done. |
| `/api/setup/jellyfin/detect`, `/test` | As proposed; detect also lists what it tried. |
| `/api/setup/jellyfin/sign-in` | `POST /api/setup/jellyfin` with `"method": "signin"` (or `"key"`), one call for both ways. |
| `/api/setup/password`, `/discord`, `/finish` | As proposed. `/password` can also mint the app token (`device_name`). Order: Jellyfin, password, Discord, finish. |
| Errors `{ok:false, error}` | As proposed, plus `code` and `detail`. |
| Who claims a fresh server: (a) log code, (b) password first, or both | Direct-on-the-network only, the first device to save a step claims it, and the password (step 2) then locks it. No log code. |
| `POST /api/auth/device`, `POST /api/auth/handoff` | As proposed, plus `DELETE /api/auth/device`. Tokens are listed and revoked with the API keys in Settings. |
| `GET /api/alerts?since=` | As proposed, except "a new server image": not until the repo is published. |
| Discord settings over bearer | `GET/POST /api/discord/config`, `POST /api/discord/restart`. |

---

Made by Desync Studios. © 2026 Desync Studios.
