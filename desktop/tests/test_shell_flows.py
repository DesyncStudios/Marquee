"""The first-start screens, clicked through in headless Microsoft Edge with the
preview's stand-in app (desktop/dev/mock_api.js). Skipped without Edge.

The bug this guards: on the first screen, clicking a found server that has a
password showed "Type it, then connect again" under the *local* form, with no
password field anywhere on screen.
"""
from __future__ import annotations

import html
import json
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parent.parent / "dev"
sys.path.insert(0, str(DEV))
import shell_preview  # noqa: E402

EDGE = next((e for e in shell_preview.EDGE if Path(e).exists()), None)
pytestmark = pytest.mark.skipif(EDGE is None, reason="Microsoft Edge isn't installed")


@pytest.fixture(scope="module")
def base():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = shell_preview.serve(port)
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def screen_after(base: str, query: str, hash: str = "") -> dict:
    """Open the screens with ?query (and #hash), let the stand-in click and look, return what it saw."""
    profile = tempfile.mkdtemp(prefix="marquee-edge-")
    out = subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}",
                          "--window-size=1360,880", "--virtual-time-budget=9000", "--dump-dom", f"{base}/?{query}&check=1{hash}"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout
    m = re.search(r'data-check="([^"]*)"', out)
    assert m, "the page didn't report back (script error?)"
    return json.loads(html.unescape(m.group(1)))


def test_found_server_with_a_password_opens_the_password_field(base):
    st = screen_after(base, "s=welcome&found=1&pw=1&click=found")
    assert st["hash"] == "#remote" and st["server_pane"] and not st["jf_pane"], st
    assert st["pw_box"] and st["pw_in_server_pane"] and st["focus"] == "rm-pw", st
    assert st["url"] == "http://192.168.1.50:8099", st
    assert "has a password" in st["message"] and not st["local_message"], st


def test_first_screen_asks_where_jellyfin_is(base):
    st = screen_after(base, "s=welcome&found=0")
    assert st["ask_pane"] and not st["jf_pane"] and not st["server_pane"] and st["title"] == "Where is your Jellyfin?", st
    assert not st["ask_found_shown"], st


def test_a_marquee_found_on_the_network_is_offered_on_the_first_screen(base):
    st = screen_after(base, "s=welcome&found=1")
    assert st["ask_pane"] and st["ask_found_shown"] and st["ask_found"] == 1, st


def test_on_this_pc_runs_marquee_here_with_start_with_windows_on(base):
    st = screen_after(base, "s=welcome&found=0&click=pc")
    assert st["hash"] == "#local" and st["jf_pane"] and st["local_form"] and not st["ask_pane"], st
    assert st["autostart"], "Start with Windows is on for this mode, with a switch to turn it off"


def test_on_this_pc_while_a_marquee_runs_elsewhere_warns_about_two_bots(base):
    st = screen_after(base, "s=welcome&found=1&click=pc")
    assert st["jf_pane"] and st["local_form"] and st["local_warn"], st


def test_on_another_computer_opens_the_server_pane_with_the_docker_steps(base):
    st = screen_after(base, "s=welcome&found=0&click=server")
    assert st["hash"] == "#remote" and st["server_pane"] and st["docker_steps"] and not st["ask_pane"], st


def test_a_saved_server_that_needs_setup_opens_the_setup_screens(base):
    """Desktop-app-only: a saved server that needs setup again gets the app's own setup
    screens (as Connect does), never the server's setup page in the window."""
    st = screen_after(base, "s=setup-needed", "#starting")
    assert st["hash"] == "#srvsetup" and st["screen"] == "s-srvsetup" and "Home Media" in st["ss_title"], st


def test_shared_addresses_are_copied_not_opened(base):
    """Remote access: the Cloudflare and Tailscale addresses are for the Marquee app on
    other devices, so they get Copy address and no link that opens a browser."""
    st = screen_after(base, "s=access-on", "#access")
    assert st["address_open"] == 0 and st["address_copy"] == 2, st
    assert "marquee.example.com" in st["address_text"] and "Marquee app" in st["address_text"], st


def test_the_apps_own_sign_in_when_the_server_asks_again(base):
    st = screen_after(base, "s=signin", "#signin")
    assert st["server_pane"] and st["pw_box"] and st["focus"] == "rm-pw" and st["title"] == "Sign in to Home Media.", st
    assert st["url"] == "http://192.168.1.50:8099", st


def test_a_server_older_than_the_app_says_how_to_update_it(base):
    st = screen_after(base, "s=server-old", "#starting")
    assert st["screen"] == "s-starting" and "This Marquee server needs an update" in st["st_title"], st
    assert "older than this app" in st["st_err"] and "Portainer" in st["st_tips"] and not st["st_log"], st


# -- Discord: your own bot, set up step by step on the console's Discord page --------------
def test_setup_discord_step_offers_to_set_up_your_bot_or_skip(base):
    st = screen_after(base, "s=setup-needed&ssnext=discord", "#starting")
    assert st["screen"] == "s-srvsetup" and st["ss_step"] == "Discord", st
    assert st["dc_question"] == "Set up your Discord bot" and st["ss_go"] == "Set up your Discord bot" and st["ss_skip"] == "Skip for now", st
    assert not st["token_field_shown"], "no token or Server ID on this step: the console's page guides it"


def test_set_up_your_discord_bot_finishes_setup_at_the_consoles_discord_page(base):
    st = screen_after(base, "s=setup-needed&ssnext=discord&click=ss-go", "#starting")
    assert st["finished"] == "/discord" and st["opened"] == [], st


def test_skip_for_now_goes_on_to_open_it(base):
    st = screen_after(base, "s=setup-needed&ssnext=discord&click=ss-skip", "#starting")
    assert st["ss_step"] == "Open it" and st["finished"] == "", st


def test_settings_discord_on_a_server_leads_with_the_guided_page(base):
    st = screen_after(base, "s=settings-remote&dcnone=1", "#discord")
    assert st["dc_guided"] and not st["dc_form"] and st["dc_guided_go"] == "Set up your Discord bot", st
    st = screen_after(base, "s=settings-remote", "#discord")
    assert st["dc_guided"] and "Online as Marquee Bot#1234" in st["dc_guided_state"] and st["dc_guided_go"] == "Open Marquee's Discord page", st


def test_settings_discord_button_opens_the_consoles_discord_page(base):
    st = screen_after(base, "s=settings-remote&click=dc-guided-go", "#discord")
    assert st["finished"] == "console /discord", st


def test_settings_discord_on_this_pc_leads_with_the_same_guided_page(base):
    """Marquee on this PC keeps the bot token itself now: Settings shows the same guided card, no token form."""
    st = screen_after(base, "s=discord", "#discord")   # running here, no bot yet
    assert st["dc_guided"] and not st["dc_form"] and st["dc_guided_go"] == "Set up your Discord bot", st
    st = screen_after(base, "s=settings-local", "#discord")   # running here, bot online
    assert st["dc_guided"] and "Online as" in st["dc_guided_state"] and st["dc_guided_go"] == "Open Marquee's Discord page", st
    st = screen_after(base, "s=access-notrunning", "#discord")   # set up for this PC, not running
    assert st["dc_guided"] and "isn't running on this PC" in st["dc_guided_state"], st


def test_the_screens_scripts_parse():
    """A script error leaves every screen blank: catch it before any click (needs Node, else skipped)."""
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("Node isn't installed")
    shell = (DEV.parent / "shell" / "index.html").read_text(encoding="utf-8")
    js = re.findall(r"<script>(.*?)</script>", shell, re.S)[-1]
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "shell.js"
        f.write_text(js, encoding="utf-8")
        for path in (f, DEV / "mock_api.js"):
            r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
            assert r.returncode == 0, f"{path.name}: {r.stderr.strip()[:400]}"
