"""Marquee's console opens in its own apps, not in a plain browser.

The Windows app (its window and its own calls) sends a User-Agent containing
``MarqueeDesktop/``; the Android app's in-app pages send ``MarqueeAndroid/``.
Those get the console pages as before. Anything else asking for a console page
(``/``, ``/settings``, ``/login``, ``/setup`` ...) gets ``get-app.html``, a page
that says Marquee opens in its app, with HTTP 200.

This is a front door, not a lock: a User-Agent is easy to fake. The password
(Settings, Connection, Login & security) stays the real protection, and the JSON
API under /api is unchanged for everyone (the apps use it, setup included).

``MARQUEE_ALLOW_BROWSER=1`` lets a browser see the console, for development,
previews and tests (tools/dev/README.md).
"""
from __future__ import annotations

import os

from fastapi.responses import FileResponse, HTMLResponse

APP_MARKERS = ("MarqueeDesktop/", "MarqueeAndroid/")
GET_APP_FILE = "get-app.html"
# Pages that differ by app or browser must not be shared between the two by a cache.
VARY = {"Vary": "User-Agent"}

# Shown until get-app.html exists (the designed page ships with the console).
_FALLBACK = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Marquee</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0B0C0F;color:#ECEEF2;
font:15px/1.5 "Segoe UI",system-ui,sans-serif}main{max-width:440px;padding:24px}h1{font-size:22px;margin:0 0 8px}
p{color:#A3A8B4;margin:0}</style></head><body><main><h1>Marquee opens in its app</h1>
<p>Open this server in the Marquee app for Windows or Android.</p></main></body></html>"""


def browser_allowed() -> bool:
    return os.environ.get("MARQUEE_ALLOW_BROWSER") == "1"


def is_app(headers) -> bool:
    """Did this request come from a Marquee app (or is the dev switch on)?"""
    if browser_allowed():
        return True
    ua = headers.get("user-agent") or ""
    return any(m in ua for m in APP_MARKERS)


def get_app_response(static_dir: str):
    headers = {"Cache-Control": "no-cache", "X-Marquee-Page": "get-app", **VARY}
    page = os.path.join(static_dir, GET_APP_FILE)
    if os.path.exists(page):
        return FileResponse(page, media_type="text/html", headers=headers)
    return HTMLResponse(_FALLBACK, headers=headers)
