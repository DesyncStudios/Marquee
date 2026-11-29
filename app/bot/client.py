"""Discord client for Marquee.

Uses a minimal-intents ``discord.Client`` plus an app-command tree (slash
commands only — no message-content intent needed). Commands are synced to the
configured guild in ``setup_hook`` for instant availability.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord

from .assets import prepare_embed_attachments
from ..render.embed import _color_to_int
from discord import app_commands

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger("marquee.bot")


class MarqueeBot(discord.Client):
    def __init__(self, app: "AppState") -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.emojis_and_stickers = True  # needed to read the guild's custom emojis
        super().__init__(intents=intents)
        self.app = app
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        from .commands import setup_commands

        setup_commands(self, self.app)
        guild_id = self.app.discord_guild_id  # the container's GUILD_ID, else the one saved in Settings
        try:
            if guild_id:
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                log.info("Synced slash commands to guild %s", guild_id)
            else:
                await self.tree.sync()
                log.info("Synced global slash commands (may take up to 1h to appear)")
        except discord.DiscordException as exc:  # non-fatal
            log.warning("Could not sync slash commands: %s", exc)

    async def on_ready(self) -> None:
        log.info("Logged in as %s — in %d guild(s)", self.user, len(self.guilds))

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Handle embed-builder interaction buttons with private responses."""
        data = interaction.data or {}
        custom_id = data.get("custom_id") if isinstance(data, dict) else None
        if not custom_id or not str(custom_id).startswith("marquee:"):
            return

        action = await self.app.db.get_button_action(str(custom_id))
        if not action:
            try:
                await interaction.response.send_message(
                    "This button is no longer set up.", ephemeral=True
                )
            except discord.HTTPException:
                pass
            return

        title = (action.get("title") or "").strip()
        response = (action.get("response") or "").strip()
        raw_embeds = action.get("response_embeds") or []
        try:
            embeds = []
            files = []
            seen = set()
            for raw in raw_embeds[:10]:
                files.extend(prepare_embed_attachments(self.app, raw, seen))
                e = discord.Embed(
                    title=(raw.get("title") or "")[:256] or None,
                    description=(raw.get("description") or "")[:4096] or None,
                    color=discord.Color(_color_to_int(raw.get("color"))),
                    url=(raw.get("url") or "")[:2048] or None,
                )
                author = raw.get("author") or {}
                if author.get("name"):
                    e.set_author(name=author.get("name")[:256], url=author.get("url") or None, icon_url=author.get("icon_url") or None)
                footer = raw.get("footer") or {}
                if footer.get("text"):
                    e.set_footer(text=footer.get("text")[:2048], icon_url=footer.get("icon_url") or None)
                if (raw.get("thumbnail") or {}).get("url"):
                    e.set_thumbnail(url=raw["thumbnail"]["url"])
                if (raw.get("image") or {}).get("url"):
                    e.set_image(url=raw["image"]["url"])
                for field in (raw.get("fields") or [])[:25]:
                    e.add_field(name=(field.get("name") or "​")[:256], value=(field.get("value") or "​")[:1024], inline=bool(field.get("inline")))
                if raw.get("timestamp"):
                    try:
                        from datetime import datetime
                        e.timestamp = datetime.fromisoformat(raw["timestamp"])
                    except (ValueError, TypeError):
                        pass
                embeds.append(e)
            if not embeds:
                embeds = [discord.Embed(
                    title=title[:256] or None,
                    description=response[:4096] or "No response configured.",
                    color=discord.Color(0x5865F2),
                )]
            await interaction.response.send_message(embeds=embeds[:10], files=files or None, ephemeral=True)
        except discord.HTTPException as exc:
            log.warning("Button interaction %s failed: %s", custom_id, exc)
