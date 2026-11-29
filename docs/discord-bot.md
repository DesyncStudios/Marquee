# Your Discord bot

Marquee posts to Discord with **your own bot**: a free Discord app that you make once, in about five
minutes. The bot runs inside your Marquee, so it's online whenever Marquee is running, and only
you control it.

You need:
- a Discord account;
- a Discord server where you have **Manage Server** (your own server is fine);
- Marquee, already set up (the [Docker guide](docker.md), or the Windows app).

The steps:
1. [Make the bot in Discord's Developer Portal](#1-make-the-bot)
2. [Give Marquee the bot's token](#2-give-marquee-the-token), in the Marquee app or in Docker
3. [Add the bot to your server](#3-add-the-bot-to-your-server)
4. [Choose the channel and what to post](#4-choose-the-channel-and-what-to-post)

Then: [slash commands](#slash-commands), [clearing or removing it](#clear-or-remove),
[a new token](#a-new-token) and [troubleshooting](#troubleshooting).

The Marquee app's **Discord** page walks you through the same steps, one card at a time:
"Make your Discord bot", "Paste your bot's token", "Add your bot to your server", "Where should
Marquee post?" and "What should it post?". This page has every click, for when you want them.

---

## 1. Make the bot

1. Open **https://discord.com/developers/applications** in a web browser and sign in with your
   Discord account.
2. Press **New Application** (top right).
3. Type a **name**. This is the name people see in Discord, so pick something like `Marquee` or
   your server's name. Tick the box to agree to Discord's terms, and press **Create**.
4. Optional, a picture: on **General Information**, press the **App Icon** square, pick an image
   and press **Save Changes**. The Marquee app's Discord page offers Marquee's own picture to
   download (`marquee-bot.png`), if you want it.
5. In the menu on the left, open **Bot**.
6. Under **Token**, press **Reset Token**, then **Yes, do it!**. Discord may ask for your password
   or a two-factor code first.
7. Press **Copy**. That long line (three parts with dots between them) is your bot's token.
   - **Keep it secret, like a password.** Anyone who has it can control your bot.
   - Discord shows it only once. If you lose it, press Reset Token again: the old one stops
     working and you paste the new one into Marquee.
   - It isn't the **Application ID**, the **Public Key** or the **Client Secret**. Marquee tells
     you if you paste one of those by mistake.
8. Further down on the same page, under **Privileged Gateway Intents**, leave all three switches
   **off** (Presence Intent, Server Members Intent, Message Content Intent). Marquee doesn't need
   them.

**Recommended: keep the bot private,** so nobody else can add it to their server. While it's
public, anyone who finds its link can add it, and its slash commands would answer them with your
server's information.
1. In the left menu, open **Installation**. Under **Install Link**, choose **None** and press
   **Save Changes**. (Discord refuses a private bot that still has an install link.)
2. Open **Bot** again, turn **Public Bot** off, and press **Save Changes**.

You can still add a private bot to your own servers: Marquee's link in step 3 works for you.

---

## 2. Give Marquee the token

There are two ways. Pick one.

| | In the Marquee app | In Docker (`DISCORD_TOKEN`) |
|---|---|---|
| Good for | most people | people who keep all settings in their stack |
| Where the token is kept | in Marquee's database, never shown again | in your stack or template, in plain text |
| Changing it | paste a new one; the bot restarts by itself | change the line and restart the container |

**Which one wins:** a `DISCORD_TOKEN` variable that is set and not empty always wins. The Marquee
app then shows the token as set by the container and can't change it. To manage it in the app
instead, remove the variable and restart the container.

Stacks that already set `DISCORD_TOKEN` keep working exactly as before: there's nothing to change.

### In the Marquee app (recommended)

1. Open the Marquee app and go to **Discord** (on Windows also **Settings, Discord bot, Set up your
   Discord bot**).
2. On **Paste your bot's token**, paste it and press the button to save.
3. Marquee checks the token with Discord and starts the bot. In a few seconds the page shows your
   bot's name and picture, online.

If it says Discord didn't accept the token, see [troubleshooting](#troubleshooting).

### Portainer

1. **Stacks**, then your Marquee stack (`marquee`), then the **Editor** tab.
2. Find the `environment:` lines and add one line under them, with the same indent as the others,
   and your token right after the `=`, with no spaces or quotes:

   ```yaml
       environment:
         - PUID=1000
         - PGID=1000
         - TZ=Etc/UTC
         - DISCORD_TOKEN=paste-your-token-here
   ```

   Marquee's own stack file already has this line, commented out: remove the `# ` in front of
   `- DISCORD_TOKEN=` and paste the token after the `=`.
3. Optional, the same way: `- GUILD_ID=` your server's ID (it picks the server and makes slash
   commands appear at once; see [slash commands](#slash-commands)).
4. Press **Update the stack**. Marquee restarts with the bot.

### Docker Compose

1. Open `docker-compose.yml` in Marquee's folder.
2. Under `environment:`, remove the `# ` in front of `- DISCORD_TOKEN=` (or add the line) and paste
   the token right after the `=`:

   ```yaml
         - DISCORD_TOKEN=paste-your-token-here
   ```

3. In that folder, run:

   ```sh
   docker compose up -d
   ```

   Compose recreates the container with the new setting. (With `docker run`, add
   `-e DISCORD_TOKEN=paste-your-token-here`.)

### Unraid

1. **Docker** tab: click Marquee's icon, then **Edit**.
2. Press **Show more settings** near the bottom (or switch the top right from **Basic View** to
   **Advanced View**).
3. Paste the token into **Discord bot token**. It's hidden as you type.
4. Press **Apply**. Unraid restarts Marquee with the bot.

On an older Marquee template without that field: at the bottom press **Add another Path, Port,
Variable, Label or Device**, choose **Config Type: Variable**, then **Name** `Discord bot token`,
**Key** `DISCORD_TOKEN`, **Value** the token, press **Add**, then **Apply**.

### Synology (Container Manager)

1. **Container Manager**, **Project**, select **marquee**, and stop it (**Action**, **Stop**).
2. Open the project's **YAML Configurations** and press **Edit**.
3. Under `environment:`, remove the `# ` in front of `- DISCORD_TOKEN=` (or add the line) and paste
   the token right after the `=`.
4. **Save**, then start the project again (Container Manager offers to rebuild it: say yes). The
   exact button names vary a little between DSM versions.

### TrueNAS SCALE

1. **Apps**, then **marquee**, then **Edit**.
2. Installed from YAML: under `environment:`, remove the `# ` in front of `- DISCORD_TOKEN=` (or add
   the line) and paste the token right after the `=`.
   Installed with the Custom App form: under **Environment Variables** press **Add**, with
   **Name** `DISCORD_TOKEN` and **Value** the token.
3. **Save** (or **Update**). TrueNAS restarts Marquee with the bot.

### Windows app, Marquee on this PC

There's no container: paste the token in the app (**Discord**, or **Settings, Discord bot**), as
above. The app keeps the token for the Marquee it runs.

---

## 3. Add the bot to your server

### From the Marquee app (easiest)

1. On the **Discord** page, **Add your bot to your server** shows a button once the bot is online.
   Press it. Discord's own page opens.
2. Under **Add to server**, pick your server. Only servers where you have Manage Server are listed.
3. Press **Continue**. Discord lists what the bot may do: View Channels, Send Messages, Embed Links,
   Attach Files and Use External Emojis. Leave them all ticked.
4. Press **Authorize**, and answer Discord's "I am human" check if it shows one.
5. Back in the Marquee app, the page moves on by itself. If the bot is in more than one server, it
   asks which one Marquee should use.

### By hand

The link is:

```
https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot%20applications.commands&permissions=314368
```

Put your bot's **Application ID** (Developer Portal, **General Information**, **Application ID**,
**Copy**) in place of `APPLICATION_ID`, open the link and follow steps 2 to 4 above.

Or build the same link in the Developer Portal:
1. **OAuth2**, then **OAuth2 URL Generator**.
2. **Scopes:** tick `bot` and `applications.commands`.
3. **Bot Permissions:** tick **View Channels**, **Send Messages**, **Embed Links**, **Attach Files**
   and **Use External Emojis**.
4. **Integration Type:** **Guild Install**.
5. **Copy** the **Generated URL** at the bottom and open it.

For a public bot, Discord's own install button works too: **Installation**, tick **Guild
Install** under **Installation Contexts**, choose **Discord Provided Link**, and under **Default
Install Settings** add the scopes `applications.commands` and `bot` with the five permissions
above. **Save Changes**.

**What the permissions are for**

| Permission | Why |
|---|---|
| View Channels | to see the channel it posts in |
| Send Messages | to post |
| Embed Links | for the cards Marquee posts |
| Attach Files | for posters, the play-head picture and the storage pictures |
| Use External Emojis | for custom emoji in your own designs |

Marquee doesn't need more than these. **Clear Marquee's messages** takes down everything this
Marquee posts without reading the channel's history. Messages a much older Marquee posted (before
1.0) are deleted by hand in Discord.

---

## 4. Choose the channel and what to post

1. **Where should Marquee post?** lists your server's text channels, each with "can post here", or
   what's missing and how to fix it. Pick one.
   - The fix is always in Discord: right-click the channel, **Edit Channel**, **Permissions**, add
     your bot (or its role) with the **+**, and allow **View Channel**, **Send Messages**, **Embed
     Links** and **Attach Files**. **Save Changes**, and the list updates.
2. Optional: **Send a test message**. "Marquee is set up to post here." shows in the channel.
3. **What should it post?**
   - **Now playing:** who's watching what, kept up to date.
   - **Server health:** streams, libraries, plays and drives, in one message.
   - **Storage:** a heads-up when a drive needs attention.
4. Press **Finish**. The everyday page shows what's posting and lets you change it at any time.

Panels you make under **Advanced** (other kinds, other channels, your own designs) keep working
alongside.

---

## Slash commands

Your bot also answers these in Discord:
- `/nowplaying` and `/storage`: a snapshot only you can see.
- `/marquee_panel` and `/marquee_refresh`: for admins.

They can take a while to show up the first time. To have them straight away, give Marquee your
server's ID:
1. In Discord: **User Settings**, **Advanced**, turn on **Developer Mode**.
2. Right-click your server's icon, **Copy Server ID**.
3. Paste it in the Marquee app (**Settings, Discord bot, Server ID**), or set `GUILD_ID` in Docker.
   Like the token, the variable wins when it's set.

**Admins** are the Discord user IDs in **Settings, Discord bot, Admins** (right-click a person,
**Copy User ID**), or anyone with Manage Server while that list is empty. `AUTHORIZED_USER_IDS` in
Docker fills that list in on the very first start only.

---

## Clear or remove

On the Discord page:
- **Clear Marquee's messages:** the bot takes down what it posted and everything is turned off. If
  Discord doesn't let it delete some of them, it says how many, so you can delete those yourself.
  The bot stays in your server; turn something on to post again.
- **Remove Marquee from your Discord:** the same, then the bot leaves your server. Its token
  stays in Marquee, so **Add your bot to your server** adds it back.

To get rid of the bot completely: remove it from your server as above, then in the Developer
Portal open your application, **General Information**, **Delete App**. Then remove the token from
Marquee (or the `DISCORD_TOKEN` line).

---

## A new token

If the token leaked, or you lost it: Developer Portal, **Bot**, **Reset Token**, **Copy**. The old
one stops working at once. Then:
- **In the app:** paste the new one on the Discord page (or **Settings, Discord bot**).
- **In Docker:** change the `DISCORD_TOKEN` line and restart (Portainer: **Update the stack**;
  Unraid: **Apply**; Compose: `docker compose up -d`).

One token runs one bot in one place. Don't use the same token in two Marquees: they'd keep
pushing each other off.

---

## Troubleshooting

| What you see | What to do |
|---|---|
| "Discord turned your bot's token down" | The token was reset, or only part of it was copied. Press **Reset Token**, **Copy**, and paste it again. |
| "That's an ID, not the token" or "That doesn't look like a bot token" | You copied the Application ID, Public Key or Client Secret. The token is on the **Bot** page, under **Reset Token**. |
| "Marquee can't reach Discord right now" | Marquee's server can't reach discord.com. Check its internet connection, then try again. |
| The app says the token is set by the container | `DISCORD_TOKEN` is set in your stack or template. Change it there, or remove it to manage the token in the app. |
| You changed `DISCORD_TOKEN` and nothing happened | The container needs a restart: Portainer **Update the stack**, Unraid **Apply**, Compose `docker compose up -d`. |
| The bot is offline in Discord | Marquee isn't running, or the token was reset. The Discord page says which. In the container's logs, `Discord bot starting` means it started. |
| Your server isn't in Discord's list when adding the bot | You need **Manage Server** on it. Ask the server's owner to add the bot with the same link. |
| The bot isn't in any server after adding it | Press **Authorize** on Discord's page and finish its check, then look again. |
| A channel says Marquee can't post there | Follow the fix shown under it (**Edit Channel**, **Permissions**). |
| Posts have no pictures | Allow **Attach Files** and **Embed Links** in that channel. |
| Links in posts don't open Jellyfin | Set Jellyfin's public address in **Settings, Connection** (or `JELLYFIN_PUBLIC_URL`). |
| Slash commands don't show up | Give Marquee your server's ID (above). If they still don't show, add the bot again with the link from step 3: it needs `applications.commands`. |
| An error mentions "intents" | Marquee needs none. Leave the three **Privileged Gateway Intents** off on the **Bot** page. |
| Clear says Discord didn't let it delete some messages | The bot lost its rights in that channel, or Discord didn't answer. Delete those messages in Discord yourself (hover over one, **...**, **Delete Message**). |

Still stuck? The container's logs (Portainer **Containers**, **marquee**, **Logs**; Unraid: the
icon, **Logs**) say what the bot is doing. They never show the token.

---

Made by Desync Studios. © 2026 Desync Studios.
