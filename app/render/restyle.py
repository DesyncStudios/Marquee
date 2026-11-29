"""One-time move of saved Discord templates to the new look (approved 2026-11-27).

The built-in messages changed to the Mix look: no emoji, a plain headline,
cyan while playing and grey when paused, the server's verdict as the status
title. Saved templates of those kinds get the same treatment once:

1. each is copied first as "<name> (before the new look)", so the old design
   can be picked again on the Discord page;
2. then it takes the new built-in design, keeping the layout choices made in
   the builder (banner size, how many streams, buttons, poster, backdrop...).

Announcement and custom templates are the admin's own words and are left alone.
Runs at start-up; a meta flag makes it a one-time step.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from ..models import EmbedSpec, default_spec

log = logging.getLogger(__name__)

FLAG = "discord_mix_v1"
SUFFIX = " (before the new look)"
# Layout choices made in the builder that the new design keeps, per template kind.
KEEP = {
    "now_playing": ("np_layout", "np_image_height", "np_max_sessions", "np_link_buttons", "np_show_poster",
                    "np_show_backdrop", "np_bar_style", "np_bar_knob", "buttons", "thumbnail_mode", "thumbnail_url",
                    "thumbnail_upload", "top_image_mode", "top_image_url", "top_image_upload", "show_timestamp"),
    "server_status": ("srv_show_storage", "srv_libraries", "st_bar_style", "st_image_width", "st_bar_rounded",
                      "buttons", "top_image_mode", "top_image_url", "top_image_upload", "show_timestamp"),
    "storage": ("st_bar_style", "st_image_width", "st_bar_rounded", "st_inline", "buttons", "top_image_mode",
                "top_image_url", "top_image_upload", "show_timestamp"),
}


def restyled(kind: str, old: dict) -> dict:
    """The new built-in design for ``kind`` with the builder's layout choices kept."""
    new = default_spec(kind).model_dump()
    for key in KEEP.get(kind, ()):
        if key in old:
            new[key] = old[key]
    return EmbedSpec(**new).model_dump()  # validate the merge


async def apply_once(db) -> dict | None:
    """Back up and restyle the saved templates the first time this version starts."""
    if await db.get_meta(FLAG):
        return None
    moved = {}
    for t in await db.list_templates():
        kind = t.get("type")
        if kind not in KEEP or str(t.get("name", "")).endswith(SUFFIX):
            continue
        old = t.get("spec") or {}
        try:
            backup_id = await db.create_template(f"{t['name']}{SUFFIX}"[:100], kind, old)
            await db.update_template(t["id"], t["name"], restyled(kind, old))
            moved[str(t["id"])] = backup_id
        except Exception as exc:  # noqa: BLE001 - one bad template mustn't stop start-up
            log.warning("Could not restyle template %s: %s", t.get("id"), exc)
    record = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "backups": moved}
    await db.set_meta(FLAG, record)
    if moved:
        log.info("Discord templates moved to the new look; backups: %s", moved)
    return record
