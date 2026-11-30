"""Discord with your own bot: the guided page's steps, run by the bot inside this Marquee.

Since 1.0.0 everyone runs their own Discord bot (made in Discord's Developer Portal, see
docs/discord-bot.md). The console's simple Discord page calls ``/api/discord/own/*``
(app/web/discord_own_api.py; the contract is ``docs/setup-api.md#the-discord-page``):

1. The **token**: checked with Discord and saved in Marquee's settings, never shown back. A
   ``DISCORD_TOKEN`` container variable (or the desktop app) wins and is read-only here.
2. **Add your bot to your server**: the bot's invite link (bot + applications.commands,
   permissions 314368, from the bot's id).
3. **Which server**: ``GUILD_ID`` if set, else the one chosen here, else the only one.
4. **Where to post**: that server's text channels, each with "can post here" or the fix.
5. **What to post** (items), on Marquee's existing machinery, so an older setup shows as it is:
   * Now playing / Server health: an enabled panel of that kind (the panel scheduler keeps it
     current). Off takes its message down and disables the panel, so on again keeps its settings.
     Panels made by hand in Advanced keep working alongside;
   * Storage: the drive-alert channel (heads-ups when a drive needs attention).
6. **Finish**. Then the everyday page.

**Clear Marquee's messages** takes down what the bot posted (every panel's messages, the test
messages and Storage heads-ups it remembers, and, where it happens to have Read Message History,
its other messages among the latest 100 in each channel Marquee used) and turns every item and
panel off (none is deleted); the bot stays. The invite doesn't ask for Read Message History
(a decision, 2026-11-29): messages from before 1.0 are deleted by hand. Any message Discord
doesn't let it delete is counted, and the result sentence says so. **Remove Marquee from your Discord** does the same, then
the bot leaves the server; the token stays saved, so the invite link adds it back.

Every ``reason``, ``fix``, ``result``, ``notice`` and error is one plain sentence shown as it is.
"""
from __future__ import annotations

import logging
from typing import Any

from .discord_shared import DESIGN_TYPES, ITEMS, TEST_TEXT, channel_check
from .web.errors import Problem

log = logging.getLogger("marquee.discord_own")

META_KEY = "discord_own"
PANEL_OF = {"now_playing": "now_playing", "server_health": "server_status"}   # item -> panel type
WORDS = {"now_playing": "Now playing", "server_health": "Server health", "storage": "Storage"}
OFFLINE = "Your bot isn't online. Check its token, and that Marquee is running."
NO_TOKEN = "Add your bot's token to start it."
STARTING = "Your bot is starting. This takes a few seconds."
CHANNEL_LATER = "Marquee shows where it posts once your bot is online."
UNREACHABLE = "Marquee can't reach Discord right now. Try again in a moment."
LEAVE_FAILED = "Marquee can't reach Discord right now, so the bot couldn't leave. Try again in a moment."
HISTORY = 100      # recent messages looked at per channel when clearing
REMEMBER = 50      # test messages and heads-ups remembered per channel, for Clear
TOKEN_WAIT = 8.0   # seconds to wait for a new token's bot to sign in
# Where the "put the token in Portainer or Docker instead" guide lives (docs/discord-bot.md).
GUIDE_URL = "https://github.com/DesyncStudios/Marquee/blob/main/docs/discord-bot.md"
STATES = ("off", "connecting", "online", "bad_token", "error")


def _icon(guild) -> str | None:
    icon = getattr(guild, "icon", None)
    return str(getattr(icon, "url", "") or "") or None


def _server(guild) -> dict:
    return {"id": str(guild.id), "name": str(guild.name or "Discord"), "icon": _icon(guild)}


def _iso(stamp: str) -> str | None:
    """A database time ("2026-11-29T10:02:00+00:00", or SQLite's "2026-11-29 10:02:00", UTC) as
    "2026-11-29T10:02:00Z"."""
    s = str(stamp or "").strip().replace(" ", "T", 1)
    if not s:
        return None
    if s.endswith("+00:00"):
        return s[:-6] + "Z"
    return s if (s.endswith("Z") or "+" in s[10:] or "-" in s[19:]) else s + "Z"


def _avatar(user) -> str | None:
    av = getattr(user, "display_avatar", None) or getattr(user, "avatar", None)
    return str(getattr(av, "url", "") or "") or None


class OwnDiscord:
    def __init__(self, state) -> None:
        self.state = state
        self.meta: dict = {}
        self._loaded = False

    # ---------------------------------------------------------- saved state
    async def ensure_loaded(self) -> None:
        if not self._loaded:
            raw = await self.state.db.get_meta(META_KEY)
            self.meta = dict(raw) if isinstance(raw, dict) else {}
            self._loaded = True

    async def _save(self, **changes) -> None:
        self.meta = {**self.meta, **changes}
        await self.state.db.set_meta(META_KEY, self.meta)

    async def remember(self, channel_id, message_id) -> None:
        """A test message or heads-up the bot posted, so Clear can take it down by id later."""
        await self.ensure_loaded()
        posted = {k: list(v) for k, v in (self.meta.get("posted") or {}).items()}
        ids = posted.setdefault(str(channel_id), [])
        ids.append(str(message_id))
        posted[str(channel_id)] = ids[-REMEMBER:]
        await self._save(posted=posted)

    # ---------------------------------------------------------------- bot
    def _bot(self):
        bot = getattr(self.state, "bot", None)
        return bot if (bot is not None and bot.is_ready()) else None

    def _need_bot(self):
        bot = self._bot()
        if bot is None:
            raise Problem(OFFLINE, "bot_offline", 503)
        return bot

    def _guilds(self) -> list:
        bot = self._bot()
        return list(getattr(bot, "guilds", None) or []) if bot else []

    def _guild(self):
        """The server Marquee uses: GUILD_ID if set, else the one chosen here, else the only one."""
        guilds = self._guilds()
        for sid in (str(self.state.discord_guild_id or ""), str(self.meta.get("server_id") or "")):
            hit = next((g for g in guilds if sid and str(g.id) == sid), None)
            if hit is not None:
                return hit
        return guilds[0] if len(guilds) == 1 else None

    def _need_guild(self):
        self._need_bot()
        guild = self._guild()
        if guild is None:
            if self._guilds():
                raise Problem("Choose which Discord server Marquee posts in.", "server", 409)
            raise Problem("Add your bot to your Discord server first.", "not_added", 409)
        return guild

    @staticmethod
    def _text_channels(guild) -> list:
        chans = list(getattr(guild, "text_channels", None) or [])

        def order(c):
            cat = getattr(c, "category", None)
            return (getattr(cat, "position", -1) if cat is not None else -1, getattr(c, "position", 0))

        return sorted(chans, key=order)

    @staticmethod
    def _check(guild, channel) -> dict:
        p = channel.permissions_for(guild.me)
        return channel_check({"name": channel.name, "view": p.view_channel, "send": p.send_messages,
                              "links": p.embed_links, "attach": p.attach_files})

    def _find_channel(self, guild, channel_id: str):
        return next((c for c in self._text_channels(guild) if str(c.id) == str(channel_id)), None)

    # ------------------------------------------------------------- the items
    async def _panels(self) -> list[dict]:
        return list(await self.state.db.list_panels())

    async def _panel_off(self, panel: dict) -> None:
        """Its messages come down and it stops posting; the panel and its settings stay."""
        from .bot.panels import delete_all_panel_messages

        await delete_all_panel_messages(self.state, panel)
        await self.state.db.update_panel(panel["id"], enabled=False, message_id=None, messages=None,
                                         last_render_hash=None)

    def _alert_channel(self) -> str:
        return str(getattr(self.state.settings, "health_alert_channel_id", "") or "")

    def _items(self, panels: list[dict]) -> list[dict]:
        out = []
        for key in ITEMS:
            if key in PANEL_OF:
                mine = [p for p in panels if p.get("type") == PANEL_OF[key] and p.get("enabled")]
                last = _iso(max((p.get("updated_at") or "" for p in mine), default=""))
                design = next((p.get("template_id") for p in mine if p.get("template_id")), None)
                out.append({"key": key, "on": bool(mine), "last_posted": last, "last_error": "", "design": design})
            else:
                out.append({"key": key, "on": bool(self._alert_channel()), "last_posted": None,
                            "last_error": "", "design": None})
        return out

    def _item_channel_id(self, key: str, panels: list[dict]) -> str:
        """Where one item posts (1.0.3): its enabled panel's channel (the first, if several), or for
        Storage the drive-alert channel."""
        if key not in PANEL_OF:
            return self._alert_channel()
        mine = sorted((p for p in panels if p.get("type") == PANEL_OF[key] and p.get("enabled")
                       and p.get("channel_id")), key=lambda p: p["id"])
        return str(mine[0]["channel_id"]) if mine else ""

    async def _items_view(self, panels: list[dict]) -> list[dict]:
        """The items, each with ``channel`` {id, name, can_post, reason, fix} or ``None`` (off, or its
        channel can't be found). The key is always there: the console reads it as "1.0.3 or later"."""
        items = self._items(panels)
        for item in items:
            cid = self._item_channel_id(item["key"], panels) if item["on"] else ""
            item["channel"] = (await self._channel_view(cid))[0] if cid else None
        return items

    async def _target_channel(self, channel_id: str):
        """A channel picked for one item: there, and the bot can post in it."""
        guild = self._need_guild()
        ch = self._find_channel(guild, channel_id)
        if ch is None:
            raise Problem("That channel isn't in your Discord server any more. Choose another one.", "channel", 404)
        check = self._check(guild, ch)
        if not check["can_post"]:
            raise Problem(check["fix"] or check["reason"], "cant_post", 409)
        names = dict(self.meta.get("channel_names") or {})
        if names.get(str(ch.id)) != ch.name:
            names[str(ch.id)] = ch.name
            await self._save(channel_names=names)
        return ch

    def _channel_id(self, panels: list[dict]) -> str:
        """Where Marquee posts: the one chosen here, else where its items already post."""
        chosen = (self.meta.get("channel") or {}).get("id")
        if chosen:
            return str(chosen)
        live = sorted((p for p in panels if p.get("type") in PANEL_OF.values() and p.get("enabled")
                       and p.get("channel_id")), key=lambda p: p["id"])
        if live:
            return str(live[0]["channel_id"])   # an older setup: its first item's channel
        return self._alert_channel()

    def _known_name(self, cid: str) -> str:
        """The channel's name as last seen: chosen here, or seen while the bot was online."""
        chosen = self.meta.get("channel") or {}
        if str(chosen.get("id") or "") == cid and chosen.get("name"):
            return str(chosen["name"])
        return str((self.meta.get("channel_names") or {}).get(cid) or "")

    async def _channel_view(self, cid: str) -> tuple[dict | None, str]:
        """``(channel, why it's null)``. The channel always has its name; when the name can't be
        known (no token yet, the bot offline and never seen it, the channel deleted) it's ``None``,
        with a plain sentence when there's something to say, so the page asks where to post."""
        if not cid or not self.state.discord_token:
            return None, ""                              # the token step comes first
        if self._bot() is None:                          # offline: the last known name, if any
            name = self._known_name(cid)
            if name:
                return {"id": cid, "name": name, "can_post": True, "reason": "", "fix": ""}, ""
            return None, CHANNEL_LATER
        guild = self._guild()
        if guild is None:
            return None, ""                              # "Which server?" comes first
        ch = self._find_channel(guild, cid)
        if ch is None:
            name = self._known_name(cid)
            return None, ((f"#{name} isn't" if name else "The channel Marquee posted in isn't")
                          + " in your Discord server any more. Choose another channel for Marquee.")
        names = dict(self.meta.get("channel_names") or {})
        if names.get(cid) != ch.name:
            names[cid] = ch.name
            await self._save(channel_names=names)
        return {"id": str(ch.id), "name": ch.name, **self._check(guild, ch)}, ""

    # ---------------------------------------------------------------- view
    def _bot_view(self) -> dict:
        st = self.state.bot_runner.status()
        meta = self.state.discord_meta or {}
        state = st.get("state") if st.get("state") in STATES else "error"
        user = getattr(self._bot(), "user", None)
        name = (getattr(user, "display_name", None) or st.get("user")) if user is not None else None
        return {"state": state, "name": name or meta.get("bot_name") or None,
                "id": st.get("user_id") or meta.get("bot_id") or None,
                "avatar": (_avatar(user) if user is not None else None) or meta.get("bot_avatar") or None,
                "error": st.get("error") or "", "invite_url": st.get("invite_url") or ""}

    def _token_where(self) -> str:
        if self.state.discord_editable("token"):
            return ""
        if getattr(self.state, "desktop", False):
            return "Your bot's token is set in the Marquee desktop app. Change it there: Settings, Discord bot."
        return ("Your bot's token is set where Marquee's container is set up (DISCORD_TOKEN, in Portainer, "
                "Unraid or compose). Change it there and restart Marquee.")

    async def view(self) -> dict:
        """The GET /api/discord/own body."""
        await self.ensure_loaded()
        panels = await self._panels()
        bot = self._bot_view()
        invite = bot.pop("invite_url")
        online = bot["state"] == "online" and self._bot() is not None
        has_token = bool(self.state.discord_token)
        if online:
            reason = ""
        elif not has_token:
            reason = NO_TOKEN
        elif bot["state"] == "connecting":
            reason = STARTING
        else:
            reason = bot["error"] or OFFLINE
        guild = self._guild() if online else None
        servers = [_server(g) for g in self._guilds()]
        saved = self.meta.get("server") or None
        server = _server(guild) if guild is not None else (saved if not online else None)
        if guild is not None and server != saved:
            await self._save(server=server, server_id=server["id"])
        items = await self._items_view(panels)
        channel, channel_reason = await self._channel_view(self._channel_id(panels))
        return {
            "configured": has_token,
            "token_editable": bool(self.state.discord_editable("token")),
            # where the token comes from, never the token: "settings" (saved in Marquee), "env",
            # "desktop" (an older desktop app passes its copy) or "" (none yet)
            "token_source": self.state.discord_token_source or "",
            "token_where": self._token_where(),
            "bot": bot,
            "invite_url": invite,
            "added": bool(servers) if online else bool(saved),
            "servers": servers,
            "server": server,
            "channel": channel,
            "channel_reason": channel_reason,
            "items": items,
            # a token is needed: older panels alone (a database with no token) aren't a setup
            "setup_done": has_token and (bool(self.meta.get("setup_done")) or any(i["on"] for i in items)),
            "notice": "",
            "guide_url": GUIDE_URL,
            "available": online,
            "reason": reason,
            "mode": "own",
        }

    # ---------------------------------------------------------------- steps
    async def set_token(self, token: str) -> dict:
        from .bot import runner as botrunner
        from .web.discord_api import save_discord_config

        if not self.state.discord_editable("token"):
            raise Problem(self._token_where(), "locked", 409)
        token = botrunner.clean_token(token)
        problem = botrunner.token_problem(token)
        if problem:
            raise Problem(problem, "token", 400)
        saved = await save_discord_config(self.state, {"token": token}, wait=TOKEN_WAIT, refuse_unreachable=True)
        out = await self.view()
        if saved.get("note"):
            out["notice"] = saved["note"]
        return out

    async def choose_server(self, server_id: str) -> dict:
        await self.ensure_loaded()
        self._need_bot()
        guild = next((g for g in self._guilds() if str(g.id) == str(server_id or "")), None)
        if guild is None:
            raise Problem("Your bot isn't in that Discord server. Add it there first.", "server", 404)
        gid = str(self.state.discord_guild_id or "")
        if gid and gid != str(guild.id) and any(str(g.id) == gid for g in self._guilds()):
            raise Problem("Marquee's container setup picks the Discord server for it. Change it there and "
                          "restart Marquee.", "locked", 409)
        if str(self.meta.get("server_id") or "") != str(guild.id):
            await self._save(server_id=str(guild.id), server=_server(guild), channel=None)
        return await self.view()

    async def channels(self) -> list[dict]:
        await self.ensure_loaded()
        guild = self._need_guild()
        out = []
        for ch in self._text_channels(guild):
            cat = getattr(ch, "category", None)
            out.append({"id": str(ch.id), "name": ch.name, "category": str(getattr(cat, "name", "") or ""),
                        **self._check(guild, ch)})
        return out

    async def choose_channel(self, channel_id: str) -> dict:
        await self.ensure_loaded()
        channel_id = str(channel_id or "").strip()
        if not channel_id:
            raise Problem("Choose a channel for Marquee.", "channel", 400)
        guild = self._need_guild()
        ch = self._find_channel(guild, channel_id)
        if ch is None:
            raise Problem("That channel isn't in your Discord server any more. Choose another one.", "channel", 404)
        check = self._check(guild, ch)
        await self._save(channel={"id": channel_id, "name": ch.name}, server=_server(guild), server_id=str(guild.id))
        if check["can_post"]:
            await self._move_items(channel_id)
        return {"id": channel_id, "name": ch.name, **check}

    async def _move_items(self, channel_id: str) -> None:
        """Items already on follow the channel: their messages come down and are posted again there."""
        from .bot.panels import delete_all_panel_messages, refresh_panel

        for p in await self._panels():
            if p.get("type") in PANEL_OF.values() and p.get("enabled") and str(p.get("channel_id")) != channel_id:
                await delete_all_panel_messages(self.state, p)
                await self.state.db.update_panel(p["id"], channel_id=channel_id, message_id=None, messages=None,
                                                 last_render_hash=None)
                fresh = await self.state.db.get_panel(p["id"])
                if fresh:
                    await _refresh(refresh_panel, self.state, fresh)
        if self._alert_channel() and self._alert_channel() != channel_id:
            await self._set_alert_channel(channel_id)

    async def _need_channel(self):
        guild = self._need_guild()
        cid = self._channel_id(await self._panels())
        ch = self._find_channel(guild, cid) if cid else None
        if ch is None:
            raise Problem("Choose where Marquee posts first.", "channel", 409)
        check = self._check(guild, ch)
        if not check["can_post"]:
            raise Problem(check["fix"] or check["reason"], "cant_post", 409)
        return guild, ch

    async def test(self) -> dict:
        await self.ensure_loaded()
        _, ch = await self._need_channel()
        try:
            msg = await ch.send(TEST_TEXT)
        except Exception:  # noqa: BLE001 - Discord's own errors become one plain sentence
            log.info("Test message failed", exc_info=True)
            raise Problem("Discord didn't take the message. Try again in a moment.", "send", 502) from None
        await self.remember(ch.id, msg.id)
        return {"ok": True}

    async def set_item(self, key: str, on: bool, channel_id=None) -> dict:
        """Turn one item on or off. With ``channel_id`` (1.0.3), it posts in that channel: an item
        already on elsewhere is taken down there and posted fresh by the bot in the new one."""
        from .bot.panels import delete_all_panel_messages, refresh_panel

        await self.ensure_loaded()
        if key not in ITEMS:
            raise Problem("Marquee can post Now playing, Server health or Storage.", "item", 400)
        cid = str(channel_id or "").strip()
        target = await self._target_channel(cid) if on and cid else None
        if key == "storage":
            if on:
                ch = target if target is not None else (await self._need_channel())[1]
                await self._set_alert_channel(str(ch.id))
            else:
                await self._set_alert_channel("")
            return {"ok": True, "items": await self._items_view(await self._panels())}
        panels = await self._panels()
        kind = PANEL_OF[key]
        live = [p for p in panels if p.get("type") == kind and p.get("enabled")]
        if on and live and target is not None:
            for p in live:
                if str(p.get("channel_id")) == str(target.id):
                    continue
                await delete_all_panel_messages(self.state, p)    # what it can't delete (another bot's) stays
                await self.state.db.update_panel(p["id"], channel_id=str(target.id), message_id=None,
                                                 messages=None, last_render_hash=None)
                fresh = await self.state.db.get_panel(p["id"])
                if fresh:
                    await _refresh(refresh_panel, self.state, fresh)
        elif on and not live:
            ch = target if target is not None else (await self._need_channel())[1]
            resting = next((p for p in panels if p.get("type") == kind), None)
            if resting is not None:        # turned off before: on again keeps its settings
                await delete_all_panel_messages(self.state, resting)
                await self.state.db.update_panel(resting["id"], enabled=True, channel_id=str(ch.id),
                                                 message_id=None, messages=None, last_render_hash=None)
                pid = resting["id"]
            else:
                pid = await self.state.db.create_panel(
                    name=WORDS[key], type_=kind, channel_id=str(ch.id),
                    template_id=(self.meta.get("designs") or {}).get(key),
                    interval=int(getattr(self.state.settings, "default_interval", 30) or 30), enabled=True)
            panel = await self.state.db.get_panel(pid)
            if panel:
                await _refresh(refresh_panel, self.state, panel)
        elif not on and live:
            self._need_bot()                  # only the bot can take its messages down
            for p in live:
                await self._panel_off(p)
        return {"ok": True, "items": await self._items_view(await self._panels())}

    async def set_design(self, key: str, template_id) -> dict:
        await self.ensure_loaded()
        if key not in DESIGN_TYPES:
            raise Problem("Storage heads-ups always use Marquee's own look.", "item", 400)
        tid = None
        if template_id not in (None, "", 0):
            try:
                tmpl = await self.state.db.get_template(int(template_id))
            except (TypeError, ValueError):
                tmpl = None
            if not tmpl:
                raise Problem("That design isn't there any more. Choose another one.", "design", 404)
            if tmpl.get("type") != DESIGN_TYPES[key]:
                raise Problem("That design is for something else. Choose one made for this.", "design", 400)
            tid = int(template_id)
        designs = dict(self.meta.get("designs") or {})
        if tid is None:
            designs.pop(key, None)
        else:
            designs[key] = tid
        await self._save(designs=designs)
        for p in await self._panels():
            if p.get("type") == PANEL_OF[key]:
                await self.state.db.update_panel(p["id"], template_id=tid, last_render_hash=None)
        return {"ok": True, "items": await self._items_view(await self._panels())}

    async def finish(self) -> dict:
        await self.ensure_loaded()
        if not self._channel_id(await self._panels()):
            raise Problem("Choose where Marquee posts first.", "channel", 409)
        await self._save(setup_done=True)
        return await self.view()

    async def _set_alert_channel(self, channel_id: str) -> None:
        s = self.state.settings
        if str(getattr(s, "health_alert_channel_id", "") or "") != channel_id:
            await self.state.save_settings(s.model_copy(update={"health_alert_channel_id": channel_id}))

    # ----------------------------------------------------- clear and remove
    async def _channel(self, channel_id):
        """The channel to delete in: ``(channel, None)``; ``(None, True)`` when it's gone (so are
        its messages); ``(None, False)`` when the bot can't reach it any more."""
        import discord

        bot = getattr(self.state, "bot", None)
        try:
            cid = int(channel_id)
        except (TypeError, ValueError):
            return None, True
        ch = bot.get_channel(cid) if bot is not None else None
        if ch is not None:
            return ch, None
        try:
            return await bot.fetch_channel(cid), None
        except discord.NotFound:
            return None, True
        except Exception:  # noqa: BLE001 - no access any more
            return None, False

    @staticmethod
    async def _delete(channel, message_id) -> bool:
        """Delete one of the bot's messages by id. True when it's gone (or already was)."""
        import discord

        try:
            mid = int(message_id)
        except (TypeError, ValueError):
            return True
        try:
            msg = channel.get_partial_message(mid) if hasattr(channel, "get_partial_message") \
                else await channel.fetch_message(mid)
            await msg.delete()
            return True
        except discord.NotFound:
            return True
        except Exception:  # noqa: BLE001 - Discord didn't let it (or didn't answer)
            log.info("Couldn't delete a Discord message", exc_info=True)
            return False

    async def _take_down(self, by_channel: dict[str, set[str]]) -> tuple[set[str], int]:
        gone: set[str] = set()
        left = 0
        for cid, ids in by_channel.items():
            ch, vanished = await self._channel(cid)
            if ch is None:
                if vanished:
                    gone |= ids
                else:
                    left += len(ids)
                continue
            for mid in sorted(ids):
                if await self._delete(ch, mid):
                    gone.add(mid)
                else:
                    left += 1
        return gone, left

    async def _clear(self, guild) -> dict:
        """Every message the bot posted for Marquee comes down, and every item and panel goes off.
        ``left`` counts the ones Discord didn't let it delete (they're still up)."""
        from .bot.panels import _load_messages

        panels = await self._panels()
        used = {str(p.get("channel_id")) for p in panels if p.get("channel_id")}
        used |= {c for c in (self._alert_channel(), (self.meta.get("channel") or {}).get("id")) if c}
        mine: dict[str, set[str]] = {}
        for p in panels:                           # every panel's messages, by id
            ids = ({str(p["message_id"])} if p.get("message_id") else set())
            ids |= {str((i or {}).get("id")) for i in _load_messages(p).values() if (i or {}).get("id")}
            if ids:
                mine.setdefault(str(p.get("channel_id")), set()).update(ids)
        posted = self.meta.get("posted") or {}
        for cid, ids in posted.items():            # test messages and heads-ups, by id
            mine.setdefault(str(cid), set()).update(str(i) for i in ids)
        for p in panels:                           # off first, so nothing posts again meanwhile
            await self.state.db.update_panel(p["id"], enabled=False, message_id=None, messages=None,
                                             last_render_hash=None)
        await self._set_alert_channel("")
        gone, left = await self._take_down(mine)
        await self._save(posted={})
        me = getattr(getattr(self.state, "bot", None), "user", None)
        skipped = []
        for cid in sorted(used | set(posted)):
            ch = self._find_channel(guild, cid)
            if ch is None or me is None:
                continue
            if not getattr(ch.permissions_for(guild.me), "read_message_history", False):
                continue                           # it may not look back; what it remembers is down
            try:
                async for msg in ch.history(limit=HISTORY):
                    if getattr(msg.author, "id", None) == me.id and str(msg.id) not in gone:
                        if await self._delete(ch, msg.id):
                            gone.add(str(msg.id))
                        else:
                            left += 1
            except Exception:  # noqa: BLE001 - couldn't read that channel's history after all
                skipped.append({"channel_id": cid})
        return {"deleted": len(gone), "left": left, "more": False, "skipped": skipped}

    async def clear_messages(self) -> dict:
        await self.ensure_loaded()
        guild = self._need_guild()
        res = await self._clear(guild)
        out = await self.view()
        gone, left, skipped = int(res["deleted"]), int(res["left"]), res["skipped"]
        out["cleared"], out["not_deleted"], out["more"] = gone, left, False
        if left:
            out["result"] = (f"Marquee took its other messages down, but Discord didn't let it delete {left} "
                             f"of them. Delete {'that one' if left == 1 else 'those'} in Discord yourself.")
        elif skipped:
            out["result"] = ("Marquee took its messages down, but it couldn't look in every channel it used, "
                             "so a few may still be there.")
        elif gone:
            out["result"] = "Marquee took its messages down. Turn something on to post again."
        else:
            out["result"] = "Marquee had no messages up in your Discord server."
        return out

    async def remove(self) -> dict:
        """Take the messages down, then the bot leaves the server. The token stays saved."""
        await self.ensure_loaded()
        guild = self._need_guild()
        res = await self._clear(guild)
        try:
            await guild.leave()
        except Exception:  # noqa: BLE001
            log.info("Leaving the Discord server failed", exc_info=True)
            raise Problem(LEAVE_FAILED, "unavailable", 503) from None
        await self._save(server_id=None, server=None, channel=None, setup_done=False)
        out = await self.view()
        left = int(res["left"])
        out["left"], out["not_deleted"] = True, left
        if left:
            out["result"] = (f"Marquee left your Discord server, but Discord didn't let it delete {left} of its "
                             f"messages first. Delete {'that one' if left == 1 else 'those'} in Discord yourself.")
        elif res["skipped"]:
            out["result"] = ("Marquee left your Discord server and took its messages down, but it couldn't look "
                             "in every channel it used, so a few may still be there.")
        else:
            out["result"] = "Marquee left your Discord server and took its messages down."
        return out

async def _refresh(refresh_panel, state, panel: dict) -> None:
    try:
        await refresh_panel(state, panel, force=True)
    except Exception:  # noqa: BLE001 - the scheduler tries again on its own
        log.info("Posting the new item failed for now", exc_info=True)


def get(state) -> OwnDiscord:
    od = getattr(state, "own_discord", None)
    if od is None:
        od = OwnDiscord(state)
        state.own_discord = od
    return od


async def remember(state, channel_id, message_id) -> None:
    """For other senders (the Storage heads-up): never raises."""
    try:
        await get(state).remember(channel_id, message_id)
    except Exception:  # noqa: BLE001
        log.debug("Couldn't note a posted message", exc_info=True)


__all__: list[Any] = ["OwnDiscord", "get", "remember"]
