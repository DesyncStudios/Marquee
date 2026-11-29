"""Slash commands (convenience — the web UI is the primary interface).

* ``/nowplaying`` and ``/storage`` are public ephemeral snapshots.
* ``/marquee_panel`` and ``/marquee_refresh`` are admin-only and manage the
  persistent panels.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands

from .panels import _nowplaying_files, _storage_files_async, refresh_panel, render_panel

if TYPE_CHECKING:
    from ..state import AppState
    from .client import MarqueeBot

log = logging.getLogger("marquee.commands")

_PANEL_CHOICES = [
    app_commands.Choice(name="Now Playing", value="now_playing"),
    app_commands.Choice(name="Storage", value="storage"),
    app_commands.Choice(name="Server Status", value="server_status"),
    app_commands.Choice(name="Custom", value="custom"),
]


def setup_commands(bot: "MarqueeBot", app: "AppState") -> None:
    tree = bot.tree

    def is_admin(interaction: discord.Interaction) -> bool:
        ids = app.settings.authorized_user_ids
        if ids:
            return interaction.user.id in ids
        perms = getattr(interaction.user, "guild_permissions", None)
        return bool(perms and (perms.administrator or perms.manage_guild))

    async def _send_snapshot(interaction: discord.Interaction, panel_type: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            embed, view, result = await render_panel(app, panel_type, None)
            # The default storage/now-playing embeds point at a generated image
            # (attachment://storage.png etc.) — it has to be attached here too.
            files = None
            if result.get("attach_storage"):
                files = await _storage_files_async(result)
            elif result.get("attach_nowplaying"):
                files = await _nowplaying_files(app, result)
            if (result.get("attach_storage") or result.get("attach_nowplaying")) and not files:
                embed.set_image(url=None)
            await interaction.followup.send(embed=embed, view=view or discord.utils.MISSING,
                                            files=files or discord.utils.MISSING, ephemeral=True)
        except Exception as exc:
            log.warning("snapshot %s failed: %s", panel_type, exc)
            await interaction.followup.send(f"Marquee couldn't show that just now: {exc}", ephemeral=True)

    @tree.command(name="nowplaying", description="Show what's playing on Jellyfin right now")
    async def nowplaying(interaction: discord.Interaction):
        await _send_snapshot(interaction, "now_playing")

    @tree.command(name="storage", description="Show Jellyfin server storage usage")
    async def storage(interaction: discord.Interaction):
        await _send_snapshot(interaction, "storage")

    @tree.command(name="marquee_refresh", description="Force-refresh all Marquee panels (admin)")
    async def marquee_refresh(interaction: discord.Interaction):
        if not is_admin(interaction):
            await interaction.response.send_message("Only server admins can do that.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        panels = await app.db.list_panels()
        ok = 0
        errors: list[str] = []
        for panel in panels:
            try:
                await refresh_panel(app, panel, force=True)
                ok += 1
            except Exception as exc:
                errors.append(f"#{panel['id']}: {exc}")
        msg = f"Marquee refreshed {ok} of {len(panels)} of its messages."
        if errors:
            msg += "\n" + "\n".join(errors[:5])
        await interaction.followup.send(msg, ephemeral=True)

    @tree.command(name="marquee_panel", description="Create a live panel in a channel (admin)")
    @app_commands.describe(type="Which panel to create", channel="Target channel (defaults to here)")
    @app_commands.choices(type=_PANEL_CHOICES)
    async def marquee_panel(
        interaction: discord.Interaction,
        type: app_commands.Choice[str],
        channel: discord.TextChannel | None = None,
    ):
        if not is_admin(interaction):
            await interaction.response.send_message("Only server admins can do that.", ephemeral=True)
            return
        target = channel or interaction.channel
        if not isinstance(target, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message("Pick a text channel.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        panel_id = await app.db.create_panel(
            name=type.name,
            type_=type.value,
            channel_id=str(target.id),
            template_id=None,
            interval=app.settings.default_interval,
            enabled=True,
        )
        panel = await app.db.get_panel(panel_id)
        try:
            await refresh_panel(app, panel, force=True)
            await interaction.followup.send(
                f"Marquee now posts **{type.name}** in {target.mention}. Change how it looks in the Marquee app.",
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(
                f"Marquee set that up but couldn't post it yet: {exc}", ephemeral=True
            )
