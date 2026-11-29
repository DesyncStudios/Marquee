from app.models import EmbedSpec
from app.render.embed import render_embed


def test_top_image_is_rendered_as_separate_message_asset():
    spec = EmbedSpec(
        title="Hello",
        top_image_mode="upload",
        top_image_upload="banner.png",
    )
    out = render_embed(spec, {}, "announcement")
    assert out["top_image"] == "local://banner.png"
    assert out["hash"]


def test_top_image_url_is_rendered():
    spec = EmbedSpec(
        title="Hello",
        top_image_mode="url",
        top_image_url="https://example.com/banner.jpg",
    )
    out = render_embed(spec, {}, "announcement")
    assert out["top_image"] == "https://example.com/banner.jpg"
