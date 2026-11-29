"""The fake Jellyfin from fakejf_local.py, plus a Recently Added list and generated
poster / backdrop images, so the Android widgets have real pictures to load."""
import io
import runpy
import sys
from pathlib import Path

from aiohttp import web
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONT = str(HERE.parent.parent / "app" / "render" / "fonts" / "Geist-600.ttf")

RECENT = [
    ("rec-1", "Night Train", "Movie", 2025, (196, 92, 60)),
    ("rec-2", "Harbor Lights", "Series", 2024, (52, 120, 168)),
    ("rec-3", "The Long Field", "Movie", 2023, (88, 140, 84)),
    ("rec-4", "Static", "Movie", 2025, (126, 84, 160)),
    ("rec-5", "Low Tide", "Series", 2022, (40, 150, 150)),
    ("rec-6", "Paper Moon City", "Movie", 2021, (180, 150, 60)),
]
COLORS = {r[0]: (r[1], r[4]) for r in RECENT}
COLORS.update({"movie-1": ("The Test Movie", (170, 70, 90)), "series-1": ("Fake Show", (60, 110, 170)),
               "season-1": ("Fake Show", (60, 110, 170)), "ep-7": ("Fake Show", (60, 110, 170))})


def picture(item_id: str, kind: str) -> bytes:
    title, color = COLORS.get(item_id, (item_id, (90, 90, 110)))
    w, h = (600, 900) if kind == "Primary" else (1280, 720)
    im = Image.new("RGB", (w, h), color)
    d = ImageDraw.Draw(im)
    for y in range(h):  # darken toward the bottom
        a = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(c * (1 - 0.65 * a)) for c in color))
    d.ellipse([w * 0.15, h * 0.12, w * 0.85, h * 0.12 + w * 0.7], fill=tuple(min(255, c + 60) for c in color))
    f = ImageFont.truetype(FONT, int(w * 0.09))
    d.text((w * 0.08, h * 0.78), title, font=f, fill=(245, 245, 245))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


async def image(request):
    return web.Response(body=picture(request.match_info["id"], request.match_info["kind"]), content_type="image/jpeg")


async def items(request):
    if "DateCreated" in request.query.get("SortBy", ""):
        return web.json_response({"Items": [
            {"Id": i, "Name": n, "Type": t, "ProductionYear": y, "DateCreated": "2026-11-27T20:00:00Z",
             "ImageTags": {"Primary": f"tag-{i}"}, "BackdropImageTags": [f"bd-{i}"]}
            for i, n, t, y, _ in RECENT], "TotalRecordCount": len(RECENT)})
    return web.json_response({"Items": [], "TotalRecordCount": 0})


# Reuse the original app (routes and the scripted sessions), then add ours before it starts.
orig = (HERE / "fakejf_local.py").read_text(encoding="utf-8")
orig = orig.replace('app.router.add_get("/Items", j({"Items": [], "TotalRecordCount": 0}))\n', "")
orig = orig.replace("import sys; web.run_app(", "RUN = lambda: web.run_app(")
ns = runpy.run_path  # noqa: F841 (kept simple: exec in a namespace)
g: dict = {"__name__": "fakejf"}
exec(compile(orig, "fakejf_local.py", "exec"), g)
app = g["app"]
app.router.add_get("/Items", items)
app.router.add_get("/Items/{id}/Images/{kind}", image)
app.router.add_get("/Items/{id}/Images/{kind}/{index}", image)

# First-run setup's "Sign in" path: user "admin", password "admin" is an administrator.
KEYS: list = []


async def sign_in(request):
    body = await request.json()
    if body.get("Username") != "admin" or body.get("Pw") != "admin":
        return web.Response(status=401)
    return web.json_response({"AccessToken": "fake-session", "User": {"Name": "admin", "Policy": {"IsAdministrator": True}}})


async def keys_list(request):
    return web.json_response({"Items": [{"AppName": "Marquee", "AccessToken": k, "DateCreated": "2026-11-28T00:00:00Z"}
                                        for k in KEYS], "TotalRecordCount": len(KEYS)})


async def keys_add(request):
    KEYS.append("fake-marquee-key")
    return web.Response(status=204)


async def logout(request):
    return web.Response(status=204)


app.router.add_post("/Users/AuthenticateByName", sign_in)
app.router.add_get("/Auth/Keys", keys_list)
app.router.add_post("/Auth/Keys", keys_add)
app.router.add_post("/Sessions/Logout", logout)
# FAKEJF_HOST=0.0.0.0 lets other containers reach it (default: this machine only).
import os  # noqa: E402

web.run_app(app, host=os.environ.get("FAKEJF_HOST", "127.0.0.1"),
            port=int(sys.argv[1]) if len(sys.argv) > 1 else 8096, print=None)
