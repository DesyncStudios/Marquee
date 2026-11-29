from app.models import EmbedSpec
from app.render.embed import render_embed


def test_builder_buttons_render_private_and_link_actions():
    spec = EmbedSpec(
        title="Welcome",
        buttons=[
            {
                "label": "Home Media",
                "style": "primary",
                "response_title": "Home Media",
                "response": "Only the person who clicked this should see it.",
                "row": 1,
            },
            {
                "label": "Cottageseerr",
                "style": "secondary",
                "response_title": "Cottageseerr",
                "response": "Second private response.",
                "row": 1,
            },
            {
                "label": "Open site",
                "style": "link",
                "url": "https://example.com",
                "row": 2,
            },
        ],
    )

    out = render_embed(spec, {"storage": {}}, "announcement")
    buttons = out["buttons"]

    assert len(buttons) == 3
    assert buttons[0]["custom_id"].startswith("marquee:")
    assert buttons[0]["response_title"] == "Home Media"
    assert buttons[1]["custom_id"] != buttons[0]["custom_id"]
    assert buttons[2]["style"] == "link"
    assert buttons[2]["url"] == "https://example.com"


def test_button_supports_multiple_private_response_embeds():
    spec = EmbedSpec(
        title="Welcome",
        buttons=[{
            "label": "More",
            "response_embeds": [
                {"title": "First", "description": "One", "color": "#5865F2"},
                {"title": "Second", "description": "Two", "color": "#00A4DC"},
            ],
        }],
    )
    out = render_embed(spec, {"storage": {}}, "announcement")
    assert len(out["buttons"][0]["response_embeds"]) == 2
    assert out["buttons"][0]["response_embeds"][1]["title"] == "Second"


def test_button_emoji_markup_round_trips():
    spec = EmbedSpec(title="Emoji", buttons=[{"label": "Open", "emoji": "<:cottage:123456789>"}])
    out = render_embed(spec, {"storage": {}}, "announcement")
    assert out["buttons"][0]["emoji"] == "<:cottage:123456789>"


def test_color_to_int_accepts_hex_and_int():
    from app.render.embed import _color_to_int
    assert _color_to_int("#5865F2") == 0x5865F2
    assert _color_to_int("5865f2") == 0x5865F2
    assert _color_to_int("#abc") == 0xAABBCC   # shorthand expands
    assert _color_to_int(0x5865F2) == 0x5865F2  # already an int (no crash)
    assert _color_to_int(None) == 0x5865F2      # empty -> default
    assert _color_to_int("garbage") == 0x5865F2
