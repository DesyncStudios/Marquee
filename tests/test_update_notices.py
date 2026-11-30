"""Update notices (1.0.2): the server asks GitHub's latest release once at start and once a day,
and tells the console when a newer Marquee is out, with steps to copy (it can't update itself).
A fake GitHub stands in; no test reaches the internet."""
import asyncio
import importlib.util
import json
import pathlib
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import updates
from app.models import Settings
from app.updates import UpdateChecker, compare

from test_setup_api import make_client, make_state  # noqa: F401
from test_setup_api import fakes  # noqa: F401 (autouse)

T0 = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)
ROOT = pathlib.Path(__file__).resolve().parents[1]


def release(tag="v1.0.3", **over):
    rel = {"tag_name": tag, "name": f"Marquee {tag}", "draft": False, "prerelease": False,
           "html_url": f"https://github.com/DesyncStudios/Marquee/releases/tag/{tag}",
           "published_at": "2026-12-05T17:00:00Z",
           "body": "<!-- written from the release template -->\n## What's new\n\n- Sonarr & Radarr arrivals\n"
                   "- Update notices\n\r\n\r\n\r\n- Smaller fixes"}
    rel.update(over)
    return rel


class FakeGitHub:
    def __init__(self, answer=None, status=200, down=False):
        self.answer, self.status, self.down = answer if answer is not None else release(), status, down
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("no route to host")
        return httpx.Response(self.status, json=self.answer)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def github(monkeypatch):
    gh = FakeGitHub()
    monkeypatch.setattr(updates, "TRANSPORT", httpx.MockTransport(gh))
    monkeypatch.delenv("MARQUEE_DESKTOP", raising=False)
    return gh


def checker(current, settings=None, clock=None):
    state = make_state(settings=settings)
    writes = []

    async def no_writes(key, data):
        writes.append(key)

    state.db.set_meta = no_writes
    u = UpdateChecker(state, now=clock or Clock(T0), current=current)
    state.updates = u
    return state, u, writes


# --------------------------------------------------------------- versions
@pytest.mark.parametrize("newer,older", [
    ("1.1.0", "1.1.0b2"), ("1.1.0b2", "1.1.0b1"), ("1.1.0b1", "1.0.1"), ("1.1.0rc1", "1.1.0b9"),
    ("1.1.0b1", "1.1.0a3"), ("1.1.0a1", "1.1.0.dev4"), ("1.0.10", "1.0.9"), ("1.1", "1.0.9"),
    ("v1.1.0", "1.1.0-beta.2"), ("1.1.0-rc.1", "1.1.0b2"),
])
def test_versions_order_like_the_windows_app(newer, older):
    assert compare(newer, older) == 1 and compare(older, newer) == -1
    if not (ROOT / "desktop" / "updates.py").exists():
        pytest.skip("the Windows app's code isn't in this copy (the server image)")
    spec = importlib.util.spec_from_file_location("desktop_updates", ROOT / "desktop" / "updates.py")
    desktop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(desktop)
    assert desktop.compare(newer, older) == compare(newer, older)


@pytest.mark.parametrize("a,b", [("1.1.0", "v1.1.0"), ("1.1.0b1", "1.1.0-beta.1"), ("1.1", "1.1.0")])
def test_the_same_version_spelled_two_ways(a, b):
    assert compare(a, b) == 0


# ------------------------------------------------------------- the answer
def test_a_newer_release_is_offered_with_steps_to_copy(github):
    state, u, writes = checker("1.0.2")
    out = asyncio.run(u.check())
    assert out["current"] == "1.0.2" and out["latest"] == "1.0.3" and out["newer"] is True
    assert out["image"] == "ghcr.io/desyncstudios/marquee:1.0.3"
    assert out["release_url"] == "https://github.com/DesyncStudios/Marquee/releases/tag/v1.0.3"
    assert out["published_at"] == "2026-12-05T17:00:00Z" and out["checked_at"] == "2026-12-05T18:00:00Z"
    assert out["notes"].startswith("## What's new") and "template" not in out["notes"] and "\n\n\n" not in out["notes"]
    assert out["managed_by"] == "server" and out["can_self_update"] is False and "docker.sock" in out["how"]
    copy = {s["id"]: s["copy"] for s in out["steps"]}
    assert copy["portainer"] == "image: ghcr.io/desyncstudios/marquee:latest"
    assert copy["compose"] == "docker compose pull && docker compose up -d"
    assert [s["id"] for s in out["steps"]] == ["portainer", "compose", "unraid", "pinned"]
    assert "1.0.3" not in json.dumps(out["steps"])                       # no version to type
    assert copy["unraid"] == copy["pinned"] == "" and ":latest once" in out["steps"][3]["text"]
    assert writes == []                                                   # kept in memory only


def test_the_same_version_is_not_news(github):
    github.answer = release("v1.0.3")
    out = asyncio.run(checker("1.0.3")[1].check())
    assert out["latest"] == "1.0.3" and out["newer"] is False and out["steps"] == [] and out["how"] == ""


def test_an_older_release_is_not_news(github):
    github.answer = release("v1.0.1")
    out = asyncio.run(checker("1.0.2")[1].check())
    assert out["latest"] == "1.0.1" and out["newer"] is False and out["steps"] == []


def test_a_beta_is_offered_the_final_release(github):
    out = asyncio.run(checker("1.0.3b1")[1].check())
    assert out["latest"] == "1.0.3" and out["newer"] is True
    assert out["steps"][0]["copy"] == "image: ghcr.io/desyncstudios/marquee:latest"


@pytest.mark.parametrize("over", [{"draft": True}, {"prerelease": True}, {"tag_name": "nightly"},
                                  {"tag_name": "v1.2.0; rm -rf /"}])
def test_drafts_pre_releases_and_odd_tags_are_ignored(github, over):
    github.answer = release(**over)
    out = asyncio.run(checker("1.0.2")[1].check())
    assert out["latest"] is None and out["newer"] is False and out["image"] == "" and out["error"] == ""


def test_a_release_page_elsewhere_falls_back_to_the_releases_list(github):
    github.answer = release(html_url="https://example.com/fake")
    assert asyncio.run(checker("1.0.2")[1].check())["release_url"] == "https://github.com/DesyncStudios/Marquee/releases"


def test_long_notes_are_cut_at_a_line(github):
    github.answer = release(body="\n".join(f"- change number {i} with a few words" for i in range(200)))
    notes = asyncio.run(checker("1.0.2")[1].check())["notes"]
    assert len(notes) <= updates.NOTES_MAX + 3 and notes.endswith("\n\n…")
    assert notes.splitlines()[-3].startswith("- change number")


# ---------------------------------------------------------- what is sent
def test_the_check_is_one_plain_get_with_nothing_about_this_server(github):
    asyncio.run(checker("1.0.2")[1].check())
    (r,) = github.requests
    assert r.method == "GET" and str(r.url) == "https://api.github.com/repos/DesyncStudios/Marquee/releases/latest"
    assert r.content == b"" and "cookie" not in r.headers and "authorization" not in r.headers
    assert r.headers["user-agent"] == "Marquee"
    assert not any("1.0.2" in v for v in r.headers.values())


# ------------------------------------------------------------- failures
def test_github_down_is_a_quiet_retry_an_hour_later(github):
    github.down = True
    clock = Clock(T0)
    state, u, writes = checker("1.0.1", clock=clock)
    out = asyncio.run(u.check())
    assert out["latest"] is None and out["newer"] is False and "Couldn't reach GitHub" in out["error"]
    clock.t = T0 + timedelta(minutes=59)
    assert u.due() is False
    clock.t = T0 + timedelta(hours=1)
    assert u.due() is True
    github.down = False
    out = asyncio.run(u.check())
    assert out["error"] == "" and out["newer"] is True
    github.down = True                                    # a later failure keeps what was found
    clock.t += timedelta(days=1)
    out = asyncio.run(u.check())
    assert out["latest"] == "1.0.3" and out["newer"] is True and out["error"]
    assert writes == []


@pytest.mark.parametrize("status,words", [(403, "limiting"), (429, "limiting"), (500, "didn't answer")])
def test_github_saying_no(github, status, words):
    github.status = status
    out = asyncio.run(checker("1.0.2")[1].check())
    assert words in out["error"] and out["latest"] is None


def test_no_release_yet_is_not_an_error(github):
    github.status = 404
    out = asyncio.run(checker("1.0.2")[1].check())
    assert out["error"] == "" and out["latest"] is None


# ------------------------------------------------------------- schedule
def test_once_at_start_then_once_a_day_and_check_now_once_a_minute(github):
    clock = Clock(T0)
    state, u, writes = checker("1.0.1", clock=clock)
    assert u.due() is True
    asyncio.run(u.check())
    clock.t = T0 + timedelta(hours=23, minutes=59)
    assert u.due() is False
    clock.t = T0 + timedelta(hours=24)
    assert u.due() is True
    asyncio.run(u.check(manual=True))
    asyncio.run(u.check(manual=True))                    # again within the minute: not asked
    assert len(github.requests) == 2


# ------------------------------------------------------------- turned off
def test_turned_off_it_never_asks(github):
    state, u, writes = checker("1.0.1", settings=Settings(jellyfin_api_key="", update_check=False))
    assert u.due() is False
    out = asyncio.run(u.check(manual=True))
    assert github.requests == [] and out["enabled"] is False and out["latest"] is None and out["newer"] is False


def test_the_switch_and_the_answer_through_the_api(github):
    state, u, writes = checker("1.0.2")
    client = make_client(state)
    assert client.get("/api/settings").json()["update_check"] is True
    out = client.post("/api/updates/check").json()
    assert out["newer"] is True and client.get("/api/updates").json()["latest"] == "1.0.3"
    assert client.post("/api/settings/patch", json={"update_check": False}).status_code == 200
    assert state.settings.update_check is False
    off = client.get("/api/updates").json()
    assert off["enabled"] is False and off["latest"] is None and off["steps"] == []
    asked = len(github.requests)
    client.post("/api/updates/check")
    assert len(github.requests) == asked


def test_in_the_desktop_app_the_windows_app_does_it(github, monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state, u, writes = checker("1.0.3b1")
    out = asyncio.run(u.check(manual=True))
    assert github.requests == [] and out["managed_by"] == "app" and out["latest"] is None
    assert "Settings, Updates" in out["how"] and out["steps"] == []
    assert u.due() is False


def test_the_answer_is_plain_json(github):
    out = asyncio.run(checker("1.0.2")[1].check())
    assert set(out) == {"current", "managed_by", "enabled", "latest", "newer", "notes", "release_url",
                        "published_at", "image", "checked_at", "error", "can_self_update", "steps", "how"}
    json.dumps(out)
