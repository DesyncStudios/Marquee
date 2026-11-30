"""House rule: no emoji in any built-in Discord message, from the own bot or the shared one.

Two checks:
1. The code that writes Marquee's own Discord messages has no emoji in it at all: the bot's
   replies, the shared bot's designs and answers, drive alerts, webhook reports, and the
   built-in designs.
2. Every built-in design, rendered with data whose optional icons are emoji (as real data
   has), comes out with none: the built-ins never use those icon tokens. A user's own design
   may still choose them.
"""
import pathlib
import re

import pytest

from app.models import default_spec
from app.render.embed import np_empty_card, render_embed, render_session_card

from test_render import _ctx  # the sample context (tests/ is on the path)

ROOT = pathlib.Path(__file__).resolve().parents[1]
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌀-⏿️‍]")
WRITERS = sorted(ROOT.glob("app/bot/*.py")) + [ROOT / p for p in (
    "app/webhooks.py", "app/discord_shared.py", "app/discord_shared_post.py", "app/discord_relay.py",
    "app/stats/health.py", "app/stats/backup_task.py", "app/alerts.py", "app/render/embed.py",
    "app/render/restyle.py", "app/models.py", "app/updates.py",
)] + sorted(ROOT.glob("app/arr/*.py"))


@pytest.mark.parametrize("path", WRITERS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_emoji_in_the_code_that_writes_discord_messages(path):
    bad = [(i, line.strip()) for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
           if EMOJI.search(line)]
    assert not bad, bad


def _text(obj) -> str:
    if isinstance(obj, dict):
        return " ".join(_text(v) for v in obj.values())
    if isinstance(obj, list):
        return " ".join(_text(v) for v in obj)
    return obj if isinstance(obj, str) else ""


def emoji_ctx():
    ctx = _ctx()
    s = ctx["sessions"][0]
    s.update(state_icon="▶️", quality="⚡ Direct Play", state_word="Now playing", playback_line="TV · 4K · Direct play",
             card_footer="Jellyfin", links_short="[Jellyfin](https://jf.example.com)")
    ctx["server"]["status_icon"] = "🟢"
    ctx["health"] = {"status": "🟢 Healthy", "arrays": "🟢 md0", "short": "md0 · 4 of 4", "summary": "", "temps": ""}
    ctx["last"] = {"sentence": "desync watched Alien 2 hours ago."}
    ctx["stats"] = {"plays_30d": 12}
    return ctx


@pytest.mark.parametrize("kind", ["now_playing", "storage", "server_status", "announcement", "custom"])
def test_every_built_in_design_renders_without_emoji(kind):
    ctx = emoji_ctx()
    spec = default_spec(kind)
    out = [render_embed(spec, ctx, kind)["embed"]]
    if kind == "now_playing":
        out.append(render_session_card(spec, ctx, ctx["sessions"][0])["embed"])
        out.append(np_empty_card(spec, ctx)["embed"])
    text = _text(out)
    assert not EMOJI.search(text), text


def test_the_shared_bots_own_messages_have_no_emoji():
    """The shared bot posts the built-in designs above (or the person's own); its own words are these."""
    from app.discord_shared_post import _reply, alert_message

    msgs = [alert_message({"severity": "warn", "title": "sdb is running hot", "text": "Check the fans."}, "Home Media"),
            _reply("Only server admins can do that.")]
    text = _text(msgs)
    assert not EMOJI.search(text), text
