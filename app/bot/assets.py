"""Helpers for attaching Marquee-managed local images to Discord."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable


LOCAL_PREFIX = "local://"


def local_filename(ref: str | None) -> str | None:
    value = str(ref or "").strip()
    if not value.startswith(LOCAL_PREFIX):
        return None
    name = value[len(LOCAL_PREFIX):].replace("\\", "/").lstrip("/")
    if not name or "/" in name or name == "." or name == "..":
        return None
    return name


def upload_root(app) -> Path:
    return Path(app.config.config_dir) / "uploads" / "discord"


def local_upload_path(app, ref: str | None) -> Path | None:
    name = local_filename(ref)
    if not name:
        return None
    root = upload_root(app).resolve()
    path = (root / name).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return None
    return path if path.is_file() else None


def _replace_ref_in_embed(app, embed_dict: dict, key: str, seen: set[str]):
    holder = embed_dict.get(key) or {}
    ref = holder.get("url") if isinstance(holder, dict) else None
    name = local_filename(ref)
    if not name:
        return []
    path = local_upload_path(app, ref)
    if not path:
        # Broken local reference: remove it rather than making Discord reject
        # the entire message.
        embed_dict[key] = None
        return []
    holder["url"] = f"attachment://{name}"
    embed_dict[key] = holder
    if name not in seen:
        seen.add(name)
        try:
            from discord import File
            return [File(str(path), filename=name)]
        except OSError:
            embed_dict[key] = None
    return []


def prepare_embed_attachments(app, embed_dict: dict, seen: set[str] | None = None):
    """Mutate local image refs into attachment:// URLs and return Discord.File objects."""
    seen = seen if seen is not None else set()
    files = []
    files.extend(_replace_ref_in_embed(app, embed_dict, "image", seen))
    files.extend(_replace_ref_in_embed(app, embed_dict, "thumbnail", seen))
    return files


def iter_upload_names(embed_dicts: Iterable[dict]):
    for ed in embed_dicts:
        for key in ("image", "thumbnail"):
            holder = ed.get(key) or {}
            name = local_filename(holder.get("url") if isinstance(holder, dict) else None)
            if name:
                yield name


def prepare_top_image(app, ref: str | None, seen: set[str] | None = None):
    """Prepare a top-of-message image. Local uploads become Discord attachments.

    The classic Discord Embed API cannot position an image above the embed
    header; Marquee implements a visual "top image" as the message attachment
    immediately preceding the embed. Remote URLs are emitted as message content
    so Discord can render the image above the embed when the URL is publicly
    reachable.
    """
    from discord import File
    seen = seen if seen is not None else set()
    value = str(ref or "").strip()
    if not value:
        return None, []
    name = local_filename(value)
    if name:
        path = local_upload_path(app, value)
        if not path or name in seen:
            return None, []
        seen.add(name)
        try:
            return None, [File(str(path), filename=name)]
        except OSError:
            return None, []
    if value.startswith(("http://", "https://")):
        return value, []
    return None, []
