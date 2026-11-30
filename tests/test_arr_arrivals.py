"""Sonarr & Radarr "New on the server" posts (1.0.2): app/arr.

A fake Sonarr and Radarr (v3 API), built from the record shapes read on a real server on
2026-11-29, and a clock the tests move. Each test is one case of the map: priming, a pack, singles,
a range, a whole season from singles, a held show (complete, and the quiet fallback), a new show,
upgrades, movies (Radarr's shape, read defensively), filters, the embeds and the take-over.
"""
import asyncio
import json
import logging
import sys
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.arr import arrivals as arr_mod
from app.arr import client as arr_client
from app.arr import takeover
from app.arr.embed import discord_body
from app.models import Settings
from app.webhooks import filter_matches

from test_setup_api import FakeDB, fakes, make_client, make_state  # noqa: F401 (fakes: autouse)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
WEBHOOK_SECRET = "https://discord.com/api/webhooks/111/SECRET-sonarr-tv"


def iso(dt):
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def stats(have, total, seasons=1):
    return {"episodeFileCount": have, "episodeCount": total, "totalEpisodeCount": total,
            "percentOfEpisodes": (100.0 * have / total) if total else 0.0, "seasonCount": seasons}


class FakeArr:
    """Sonarr or Radarr, v3: system/status, history/since, series/movie, tag, notification."""

    def __init__(self, kind):
        self.kind = kind
        self.series, self.movies, self.history = {}, {}, []
        self.tags = {1: "tv", 2: "doc", 3: "movies"}
        self.notifications = []
        self.puts = []
        self.down = False
        self.next_id = 1000

    def add_series(self, sid, title, have, total, *, year=2011, tag=1, added=T0 - timedelta(days=30), seasons=None):
        self.series[sid] = {"id": sid, "title": title, "year": year, "added": iso(added), "tags": [tag],
                            "overview": f"{title} overview. " * 30,
                            "images": [{"coverType": "poster", "remoteUrl": f"https://img/{sid}/poster.jpg"},
                                       {"coverType": "fanart", "remoteUrl": f"https://img/{sid}/fanart.jpg"}],
                            "statistics": stats(have, total, len(seasons or [1])),
                            "seasons": [{"seasonNumber": n, "statistics": st} for n, st in (seasons or {}).items()]}

    def imported(self, when, sid, season, episode, *, dl="dl-1", release="SingleEpisode", title=None):
        self.next_id += 1
        s = self.series[sid]
        self.history.append({"id": self.next_id, "date": iso(when), "eventType": "downloadFolderImported",
                             "seriesId": sid, "episodeId": sid * 10000 + season * 100 + episode, "downloadId": dl,
                             "sourceTitle": "x", "data": {"releaseType": release, "importedPath": "/tv/x"},
                             "series": {**{k: s[k] for k in ("id", "title", "year", "added", "tags", "overview", "images")},
                                        **{k: s[k] for k in ("tvdbId", "imdbId", "tmdbId") if k in s}},
                             "episode": {"seasonNumber": season, "episodeNumber": episode,
                                         "title": title or f"Episode {episode}", "overview": "What happens."}})

    def deleted(self, when, sid, season, episode, reason="Upgrade"):
        self.next_id += 1
        self.history.append({"id": self.next_id, "date": iso(when), "eventType": "episodeFileDeleted",
                             "seriesId": sid, "episodeId": sid * 10000 + season * 100 + episode,
                             "data": {"reason": reason}})

    def movie_imported(self, when, mid, *, with_movie=True, dl="m-1"):
        self.next_id += 1
        rec = {"id": self.next_id, "date": iso(when), "eventType": "downloadFolderImported", "movieId": mid,
               "downloadId": dl, "data": {"releaseType": "Unknown"}}
        if with_movie:
            rec["movie"] = self.movies[mid]
        self.history.append(rec)

    def __call__(self, request: httpx.Request):
        if self.down:
            raise httpx.ConnectError("[Errno 111] Connection refused")
        if request.headers.get("x-api-key") != f"{self.kind}-key":
            return httpx.Response(401)
        path, q = request.url.path.replace("/api/v3", ""), request.url.params
        if path == "/system/status":
            return httpx.Response(200, json={"appName": self.kind.capitalize(), "version": "4.0.20.3014"})
        if path == "/history/since":
            since = q.get("date")
            return httpx.Response(200, json=[r for r in self.history
                                             if r["eventType"] == q.get("eventType") and r["date"] >= since])
        if path == "/series":
            return httpx.Response(200, json=list(self.series.values()))
        if path.startswith("/series/"):
            s = self.series.get(int(path.rsplit("/", 1)[1]))
            return httpx.Response(200, json=s) if s else httpx.Response(404)
        if path.startswith("/movie/"):
            mv = self.movies.get(int(path.rsplit("/", 1)[1]))
            return httpx.Response(200, json=mv) if mv else httpx.Response(404)
        if path == "/tag":
            return httpx.Response(200, json=[{"id": i, "label": label} for i, label in self.tags.items()])
        if path == "/notification" and request.method == "GET":
            return httpx.Response(200, json=self.notifications)
        if path.startswith("/notification/") and request.method == "PUT":
            assert q.get("forceSave") == "true"                        # no test post to Discord
            body = json.loads(request.content)
            self.puts.append(body)
            return httpx.Response(202, json=body)
        return httpx.Response(404)


class Hooks:
    """Stands in for WebhookManager: what would be posted."""

    def __init__(self):
        self.sent = []

    async def dispatch_event(self, event, data):
        assert event == "arr_arrival"
        self.sent.append(data)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def arr(monkeypatch):
    sonarr, radarr = FakeArr("sonarr"), FakeArr("radarr")

    def route(request):
        return (sonarr if request.url.port == 8989 else radarr)(request)

    monkeypatch.setattr(arr_client, "TRANSPORT", httpx.MockTransport(route))
    state = make_state(settings=Settings(sonarr_url="http://sonarr:8989", sonarr_api_key="sonarr-key",
                                         radarr_url="http://radarr:7878", radarr_api_key="radarr-key"))
    state.webhooks = Hooks()
    clock = Clock(T0)
    poller = arr_mod.ArrivalsPoller(state, now=clock)

    def tick(at=None):
        if at is not None:
            clock.t = at
        asyncio.run(poller.tick())
        return state.webhooks.sent

    return sonarr, radarr, state, tick, poller


def primed(arr):
    sonarr, radarr, state, tick, poller = arr
    sonarr.add_series(1, "Scrubs", 182, 182, year=2001, seasons={1: stats(24, 24), 2: stats(22, 22), 3: stats(22, 22)})
    sonarr.add_series(2, "Face Off", 16, 160, seasons={1: stats(10, 10)})
    sonarr.add_series(3, "South Park", 320, 330, year=1997, seasons={29: stats(4, 10), 2: stats(18, 18)})
    sonarr.imported(T0 - timedelta(hours=2), 3, 29, 1)               # the backlog: never posted
    tick(T0)
    return arr


# ------------------------------------------------------------------- priming
def test_first_start_posts_nothing_old_and_holds_shows_still_filling(arr):
    sonarr, radarr, state, tick, poller = primed(arr)
    assert state.webhooks.sent == []
    m = state.db.meta["arrivals"]["sonarr"]
    assert set(m["held"]) == {"2"}                                    # Face Off, 10% complete
    tick(T0 + timedelta(minutes=10))
    assert state.webhooks.sent == []                                  # still no backlog posts
    st = asyncio.run(poller.status())
    assert st["sonarr"]["held"][0]["title"] == "Face Off" and st["sonarr"]["configured"] is True


def test_an_import_just_before_the_first_start_is_backlog_too(arr):
    sonarr, radarr, state, tick, poller = arr
    sonarr.add_series(3, "South Park", 320, 330, year=1997)
    sonarr.imported(T0 - timedelta(seconds=40), 3, 29, 2, dl="just-before")   # inside the re-read window
    tick(T0)
    assert tick(T0 + timedelta(minutes=10)) == []


# ----------------------------------------------------------- not held: posts
def test_a_season_pack_is_one_new_season_post_after_it_settles(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    for n in range(1, 11):                                            # 10 files over about 3 minutes
        sonarr.imported(T0 + timedelta(minutes=1, seconds=18 * n), 1, 2, n, dl="pack-2", release="SeasonPack")
    last = T0 + timedelta(minutes=1, seconds=180)
    assert tick(last + timedelta(seconds=60)) == []                   # not settled yet
    sent = tick(last + timedelta(seconds=181))
    assert len(sent) == 1
    p = sent[0]
    assert (p["kind"], p["title"], p["line"]) == ("season", "Scrubs", "Season 2 · 10 episodes")
    assert p["source"] == "sonarr" and p["tags"] == ["tv"] and p["poster"].endswith("/poster.jpg")
    assert tick(last + timedelta(minutes=30)) == sent                 # posted once


def test_a_single_episode(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.imported(T0 + timedelta(minutes=1), 3, 29, 5, dl="one", title="Grounded Vindaloop")
    sent = tick(T0 + timedelta(minutes=5))
    assert [(p["kind"], p["title"], p["line"]) for p in sent] == [("episode", "South Park", "S29E05 · Grounded Vindaloop")]
    assert sent[0]["overview"] == "What happens."


def test_several_episodes_from_one_download_are_one_post_with_a_range(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    for n in (6, 7, 8):
        sonarr.imported(T0 + timedelta(minutes=1), 3, 29, n, dl="multi", release="MultiEpisode")
    sent = tick(T0 + timedelta(minutes=5))
    assert len(sent) == 1 and sent[0]["kind"] == "episodes" and sent[0]["line"] == "S29E06–E08"
    assert sent[0]["lines"] == ["E06 · Episode 6", "E07 · Episode 7", "E08 · Episode 8"]
    assert arr_mod.episodes_line(2, [6, 8, 10]) == "S02E06, E08, E10"


def test_singles_that_complete_a_season_read_as_a_new_season(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.series[3]["seasons"].append({"seasonNumber": 30, "statistics": stats(3, 3)})
    for n in (1, 2, 3):
        sonarr.imported(T0 + timedelta(minutes=1), 3, 30, n, dl="s30")
    sent = tick(T0 + timedelta(minutes=5))
    assert [(p["kind"], p["line"]) for p in sent] == [("season", "Season 30 · 3 episodes")]


def test_imports_without_a_download_id_batch_by_ten_minutes(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.imported(T0 + timedelta(minutes=11), 3, 29, 6, dl="")
    sonarr.imported(T0 + timedelta(minutes=12), 3, 29, 7, dl="")
    sent = tick(T0 + timedelta(minutes=16))
    assert len(sent) == 1 and sent[0]["line"] == "S29E06–E07"


# ------------------------------------------------------------------ upgrades
def test_an_upgrade_is_not_news(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.deleted(T0 + timedelta(minutes=1), 3, 2, 4)
    sonarr.imported(T0 + timedelta(minutes=1, seconds=5), 3, 2, 4, dl="better")
    assert tick(T0 + timedelta(minutes=6)) == []


def test_a_season_pack_that_replaces_a_couple_of_singles_is_still_a_new_season(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    for n in (1, 2):
        sonarr.deleted(T0 + timedelta(minutes=1), 1, 3, n)
    for n in range(1, 11):
        sonarr.imported(T0 + timedelta(minutes=1, seconds=n), 1, 3, n, dl="pack-3", release="SeasonPack")
    sent = tick(T0 + timedelta(minutes=6))
    assert [(p["kind"], p["line"]) for p in sent] == [("season", "Season 3 · 10 episodes")]


# --------------------------------------------------------------- held shows
def test_a_held_show_posts_once_when_its_last_episode_is_in(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    for n in range(1, 11):                                            # Face Off keeps filling: no posts
        sonarr.imported(T0 + timedelta(minutes=1, seconds=n), 2, 1, n, dl="fo-1", release="SeasonPack")
    assert tick(T0 + timedelta(minutes=6)) == []
    sonarr.series[2]["statistics"] = stats(160, 160, 13)              # all in
    sonarr.imported(T0 + timedelta(minutes=20), 2, 13, 10, dl="fo-13")
    sent = tick(T0 + timedelta(minutes=25))
    assert len(sent) == 1
    p = sent[0]
    assert (p["kind"], p["title"], p["line"]) == ("series", "Face Off (2011)", "13 seasons · 160 episodes")
    assert p["fanart"].endswith("/fanart.jpg") and len(p["overview"]) <= 300
    assert "2" not in state.db.meta["arrivals"]["sonarr"]["held"]
    sonarr.imported(T0 + timedelta(minutes=40), 2, 14, 1, dl="fo-14", title="Finale")   # announced now: normal
    assert tick(T0 + timedelta(minutes=45))[-1]["line"] == "S14E01 · Finale"


def test_a_held_show_posts_anyway_after_three_quiet_days(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.series[2]["statistics"] = stats(157, 160, 13)
    sonarr.imported(T0 + timedelta(minutes=1), 2, 6, 1, dl="fo-6")
    tick(T0 + timedelta(minutes=6))
    assert tick(T0 + timedelta(days=2)) == []                         # still quiet for under 3 days
    sent = tick(T0 + timedelta(days=3, minutes=2))
    assert [(p["kind"], p["line"]) for p in sent] == [("series", "13 seasons · 157 of 160 episodes")]


def test_a_show_added_after_priming_is_held_until_complete(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    sonarr.add_series(4, "Severance", 0, 19, year=2022, added=T0 + timedelta(minutes=1), seasons={1: stats(0, 9)})
    sonarr.imported(T0 + timedelta(minutes=2), 4, 1, 1, dl="sev-1")
    assert tick(T0 + timedelta(minutes=7)) == []
    assert "4" in state.db.meta["arrivals"]["sonarr"]["held"]
    sonarr.series[4]["statistics"] = stats(19, 19, 2)
    sent = tick(T0 + timedelta(minutes=20))
    assert [(p["kind"], p["line"]) for p in sent] == [("series", "2 seasons · 19 episodes")]


def test_holding_can_be_turned_off(arr):
    sonarr, radarr, state, tick, _ = arr
    state.settings.arrivals_hold_new = False
    sonarr.add_series(2, "Face Off", 16, 160)
    tick(T0)
    assert state.db.meta["arrivals"]["sonarr"]["held"] == {}


# -------------------------------------------------------------------- Radarr
def test_a_movie_import_is_a_new_movie_post(arr):
    sonarr, radarr, state, tick, _ = arr
    radarr.movies[7] = {"id": 7, "title": "Arrival", "year": 2016, "overview": "Linguists.", "tags": [3],
                        "images": [{"coverType": "fanart", "remoteUrl": "https://img/7/fanart.jpg"}]}
    radarr.movies[8] = {"id": 8, "title": "Dune", "year": 2021, "overview": "Spice.", "tags": [3], "images": []}
    tick(T0)
    radarr.movie_imported(T0 + timedelta(minutes=1), 7)
    radarr.movie_imported(T0 + timedelta(minutes=1), 8, with_movie=False, dl="m-2")   # shape unverified: read it
    sent = tick(T0 + timedelta(minutes=5))
    assert sorted((p["kind"], p["title"], p["line"], p["source"]) for p in sent) == [
        ("movie", "Arrival", "2016", "radarr"), ("movie", "Dune", "2021", "radarr")]
    assert next(p for p in sent if p["title"].startswith("Arrival"))["tags"] == ["movies"]


def test_a_movie_upgrade_is_not_news(arr):
    sonarr, radarr, state, tick, _ = arr
    radarr.movies[7] = {"id": 7, "title": "Arrival", "year": 2016, "tags": [], "images": []}
    tick(T0)
    radarr.next_id += 1
    radarr.history.append({"id": radarr.next_id, "date": iso(T0 + timedelta(minutes=1)), "eventType": "movieFileDeleted",
                           "movieId": 7, "data": {"reason": "Upgrade"}})
    radarr.movie_imported(T0 + timedelta(minutes=1, seconds=3), 7)
    assert tick(T0 + timedelta(minutes=5)) == []


# --------------------------------------------------------- errors, settings
def test_sonarr_not_answering_changes_nothing(arr, caplog):
    sonarr, radarr, state, tick, poller = primed(arr)
    cursor = state.db.meta["arrivals"]["sonarr"]["cursor"]
    sonarr.down = True
    assert tick(T0 + timedelta(minutes=5)) == []
    assert state.db.meta["arrivals"]["sonarr"]["cursor"] == cursor
    assert "Sonarr didn't answer" in asyncio.run(poller.status())["sonarr"]["error"]
    sonarr.down = False
    tick(T0 + timedelta(minutes=6))
    assert asyncio.run(poller.status())["sonarr"]["error"] == ""


def test_settings_keep_the_keys_out_of_answers(arr):
    sonarr, radarr, state, tick, _ = arr
    client = make_client(state)
    body = client.get("/api/settings").json()
    assert body["sonarr_url"] == "http://sonarr:8989" and body["has_sonarr_api_key"] is True
    assert body["sonarr_api_key"] == "" and body["radarr_api_key"] == "" and "sonarr-key" not in json.dumps(body)
    assert body["arrivals_hold_new"] is True and body["arrivals_quiet_days"] == 3


def test_the_test_button(arr):
    sonarr, radarr, state, tick, _ = arr
    client = make_client(state)
    assert client.post("/api/arr/sonarr/test", json={}).json() == {"ok": True, "app": "Sonarr", "version": "4.0.20.3014"}
    bad = client.post("/api/arr/sonarr/test", json={"api_key": "wrong"}).json()
    assert bad["ok"] is False and "turned the API key down" in bad["error"]
    wrong_app = client.post("/api/arr/radarr/test", json={"url": "http://sonarr:8989", "api_key": "sonarr-key"}).json()
    assert wrong_app == {"ok": False, "error": "That address is Sonarr, not Radarr."}
    assert client.post("/api/arr/lidarr/test", json={}).status_code == 404


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is only on Windows")
def test_on_this_pc_the_keys_are_kept_encrypted(monkeypatch):
    monkeypatch.setenv("MARQUEE_DESKTOP", "1")
    state = make_state()
    asyncio.run(state.save_settings(state.settings.model_copy(update={"sonarr_api_key": "sonarr-key"})))
    saved = state.db.settings
    assert saved["sonarr_api_key"].startswith("dpapi:") and "sonarr-key" not in json.dumps(saved)
    again = make_state()
    again.db = state.db
    asyncio.run(again.load_settings())
    assert again.settings.sonarr_api_key == "sonarr-key"


# ------------------------------------------------------- filters and embeds
def test_webhook_filters_pick_their_own_posts():
    post = {"source": "sonarr", "tags": ["TV"]}
    assert filter_matches({"filters": None}, "arr_arrival", post)
    assert filter_matches({"filters": {"source": "sonarr", "tags": ["tv"]}}, "arr_arrival", post)
    assert not filter_matches({"filters": {"source": "radarr", "tags": []}}, "arr_arrival", post)
    assert not filter_matches({"filters": {"source": "", "tags": ["anime"]}}, "arr_arrival", post)
    assert filter_matches({"filters": {"source": "radarr"}}, "playback_started", post)   # only arrivals filter


def test_the_posts_look_like_sonarr_and_radarr_posts():
    """1.0.4: the old Sonarr/Radarr Discord post: green bar, kind as the author, the title linked,
    one plain line, a Links field, the poster at the side, the wide fanart below, no footer."""
    from app.webhooks import AVATAR_URL

    season = discord_body({"kind": "season", "source": "sonarr", "title": "Face Off", "line": "Season 5 · 13 episodes",
                           "overview": "Artists.", "poster": "https://img/p.jpg", "fanart": "https://img/f.jpg",
                           "ids": {"tvdb": "247616", "imdb": "tt1746193"}, "triggeredAt": "x"})
    e = season["embeds"][0]
    assert season["username"] == "Marquee" and season["avatar_url"] == AVATAR_URL
    assert e["author"] == {"name": "New season", "icon_url": AVATAR_URL} and e["color"] == 0x2ECC71
    assert e["title"] == "Face Off" and e["url"] == "https://www.thetvdb.com/?tab=series&id=247616"
    assert e["description"] == "Season 5 · 13 episodes"                                  # one plain line
    assert e["fields"] == [{"name": "Links", "inline": False, "value":
                            "[The TVDB](https://www.thetvdb.com/?tab=series&id=247616) / "
                            "[Trakt](https://trakt.tv/search/tvdb/247616?id_type=show) / "
                            "[IMDB](https://www.imdb.com/title/tt1746193/)"}]
    assert e["thumbnail"]["url"] == "https://img/p.jpg" and e["image"]["url"] == "https://img/f.jpg"
    assert "footer" not in e and "timestamp" not in e

    eps = discord_body({"kind": "episodes", "source": "sonarr", "title": "South Park", "line": "S02E06–E08",
                        "lines": ["E06 · A", "E07 · B"], "ids": {"tvdb": "75897"}})["embeds"][0]
    assert eps["author"]["name"] == "New episodes" and eps["description"] == "S02E06–E08"
    assert "image" not in eps and "thumbnail" not in eps                                  # no art: none drawn

    movie = discord_body({"kind": "movie", "source": "radarr", "title": "Arrival", "line": "2016 · 1h 56m",
                          "poster": "https://img/mp.jpg", "fanart": "https://img/mf.jpg",
                          "ids": {"tmdb": "329865", "imdb": "tt2543164"},
                          "link": "https://watch.example.com/web/#/details?id=x", "link_label": "Open in Jellyfin"})
    m = movie["embeds"][0]
    assert m["author"]["name"] == "New movie" and m["url"] == "https://watch.example.com/web/#/details?id=x"
    assert m["fields"][0]["value"] == ("[TMDB](https://www.themoviedb.org/movie/329865) / "
                                       "[Trakt](https://trakt.tv/search/tmdb/329865?id_type=movie) / "
                                       "[IMDB](https://www.imdb.com/title/tt2543164/) / "
                                       "[Jellyfin](https://watch.example.com/web/#/details?id=x)")
    odd = discord_body({"kind": "movie", "source": "radarr", "title": "X", "ids": {"tmdb": "1) [x](y", "imdb": "bad"}})
    assert "fields" not in odd["embeds"][0] and "url" not in odd["embeds"][0]            # odd ids: no links


def test_every_kind_carries_its_art_ids_and_a_movie_its_runtime():
    info = {"title": "Face Off", "year": 2011, "poster": "https://img/p", "fanart": "https://img/f",
            "ids": {"tvdb": "247616"}, "overview": ""}
    for post in (arr_mod.season_post(info, 5, 13),
                 arr_mod.episodes_post(info, 2, [{"episode": 6, "title": "A"}, {"episode": 7, "title": "B"}]),
                 arr_mod.episodes_post(info, 2, [{"episode": 6, "title": "A"}])):
        assert (post["poster"], post["fanart"]) == ("https://img/p", "https://img/f"), post["kind"]
    m = arr_mod._movie_info({"title": "Arrival", "year": 2016, "runtime": 116, "tmdbId": 329865, "imdbId": "tt2543164",
                             "images": [{"coverType": "fanart", "remoteUrl": "https://img/mf"}]})
    p = arr_mod.movie_post(m)
    assert (p["title"], p["line"], p["fanart"]) == ("Arrival", "2016 · 1h 56m", "https://img/mf")
    assert arr_mod.movie_line(2016, 45) == "2016 · 45m" and arr_mod.movie_line(0, 0) == ""
    assert arr_mod._title_year("The Paper (2025)", 2025) == "The Paper (2025)"            # Sonarr's own year: once
    assert arr_mod._title_year("Face Off", 2011) == "Face Off (2011)"

def test_the_webhook_api_takes_the_new_event_and_its_filter(arr):
    sonarr, radarr, state, tick, _ = arr
    from app.webhooks import EVENT_TYPES
    assert "arr_arrival" in EVENT_TYPES


# ------------------------------------------------------------------ take-over
class HookDB(FakeDB):
    def __init__(self):
        super().__init__()
        self.hooks = []

    async def list_webhooks(self):
        return [dict(h) for h in self.hooks]

    async def create_webhook(self, data):
        if "fail-create" in data.get("name", ""):
            raise RuntimeError("disk full")
        self.hooks.append({**data, "id": len(self.hooks) + 1})
        return len(self.hooks)


def _discord(nid, name, tag_ids, url, **on):
    flags = {"onGrab": False, "onDownload": True, "onUpgrade": True, "onImportComplete": True, "onSeriesAdd": True,
             "onMovieAdded": True, "onRename": False}
    flags.update(on)
    return {"id": nid, "name": name, "implementation": "Discord", "implementationName": "Discord",
            "tags": tag_ids, "fields": [{"name": "webHookUrl", "value": url}, {"name": "username", "value": "Sonarr"}],
            **flags}


def test_take_over_previews_then_moves_the_channels_and_quiets_theirs(arr, caplog):
    caplog.set_level(logging.INFO)
    sonarr, radarr, state, tick, _ = arr
    state.db = HookDB()
    sonarr.notifications = [_discord(1, "Discord", [1], WEBHOOK_SECRET),
                            _discord(2, "Docuseries", [2], "https://discord.com/api/webhooks/222/SECRET-doc", onUpgrade=False),
                            {"id": 3, "name": "Plex", "implementation": "PlexServer", "fields": []}]
    radarr.notifications = [_discord(5, "Movies", [3], "https://discord.com/api/webhooks/555/SECRET-movies",
                                     onUpgrade=False, onImportComplete=False, onSeriesAdd=False,
                                     onHealthIssue=True, onManualInteractionRequired=True,
                                     supportsOnGrab=True, supportsOnHealthIssue=True)]
    client = make_client(state)
    pv = client.get("/api/arr/takeover").json()
    assert [(c["name"], c["tags"], c["webhook"]) for c in pv["sonarr"]["connections"]] == [
        ("Discord", ["tv"], "add"), ("Docuseries", ["doc"], "add")]
    assert pv["sonarr"]["connections"][0]["posts_on"] == ["series added", "downloaded", "import complete", "upgraded"]
    assert pv["radarr"]["connections"][0]["posts_on"] == ["downloaded", "movie added", "health issue",
                                                           "manual interaction required"]
    assert pv["radarr"]["turn_off_note"] == ("Turns off all of Radarr's own Discord posts, movie added included. "
                                             "Marquee's New movie replaces them.")
    assert pv["sonarr"]["turn_off_note"].startswith("Turns off Sonarr's own Discord posts for series added")
    assert not sonarr.puts and not state.db.hooks                    # a preview changes nothing
    r = client.post("/api/arr/takeover", json={"turn_off": True}).json()
    assert r["sonarr"] == {"added": 2, "already": 0, "turned_off": 2, "failed": [], "error": ""}
    assert r["radarr"]["added"] == 1 and r["radarr"]["turned_off"] == 1
    hook = state.db.hooks[0]
    assert hook["name"] == "Sonarr · Discord" and hook["event_type"] == "arr_arrival" and hook["url"] == WEBHOOK_SECRET
    assert hook["filters"] == {"source": "sonarr", "tags": ["tv"]}
    quiet = sonarr.puts[0]
    assert (quiet["onSeriesAdd"], quiet["onDownload"], quiet["onImportComplete"], quiet["onUpgrade"]) == (False,) * 4
    assert quiet["fields"] == sonarr.notifications[0]["fields"] and quiet["name"] == "Discord"   # the rest kept
    moved = radarr.puts[0]                                           # every Radarr post event off...
    assert not [k for k, v in moved.items() if k.startswith("on") and v is True]
    assert moved["supportsOnGrab"] is True and moved["supportsOnHealthIssue"] is True   # ...not what it can do
    for secret in ("SECRET-sonarr-tv", "SECRET-doc", "SECRET-movies"):
        assert secret not in json.dumps(pv) + json.dumps(r) + caplog.text
    again = client.post("/api/arr/takeover", json={"turn_off": False}).json()
    assert again["sonarr"]["added"] == 0 and again["sonarr"]["already"] == 2 and again["sonarr"]["turned_off"] == 0


def test_take_over_leaves_their_posts_on_when_marquee_couldnt_take_the_channel(arr):
    sonarr, radarr, state, tick, _ = arr
    state.db = HookDB()
    sonarr.notifications = [_discord(1, "fail-create", [1], WEBHOOK_SECRET)]
    r = asyncio.run(takeover.run(state, turn_off=True))
    assert r["sonarr"]["failed"] == ["fail-create"] and r["sonarr"]["turned_off"] == 0 and not sonarr.puts


# ------------------------------------------------- kinds on/off, versions, the partial save
def test_a_kind_switched_off_isnt_posted_and_a_held_show_still_moves_on(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    state.settings.arrivals_seasons = False
    state.settings.arrivals_series = False
    for n in range(1, 11):
        sonarr.imported(T0 + timedelta(minutes=1, seconds=n), 1, 2, n, dl="pack-2", release="SeasonPack")
    sonarr.series[2]["statistics"] = stats(160, 160, 13)              # Face Off complete: no post, but unheld
    sonarr.imported(T0 + timedelta(minutes=1), 2, 13, 10, dl="fo-13")
    assert tick(T0 + timedelta(minutes=6)) == []
    assert "2" not in state.db.meta["arrivals"]["sonarr"]["held"]
    sonarr.imported(T0 + timedelta(minutes=10), 3, 29, 5, dl="one", title="Still on")
    assert [p["line"] for p in tick(T0 + timedelta(minutes=14))] == ["S29E05 · Still on"]


def test_the_status_carries_each_apps_version(arr):
    sonarr, radarr, state, tick, poller = primed(arr)
    st = asyncio.run(poller.status())
    assert st["sonarr"]["version"] == "4.0.20.3014" and st["radarr"]["version"] == "4.0.20.3014"


def test_the_page_saves_only_its_own_fields_through_patch(arr):
    sonarr, radarr, state, tick, _ = arr
    client = make_client(state)
    before = client.get("/api/settings").json()
    r = client.post("/api/settings/patch", json={"sonarr_url": " http://sonarr:8989/ ", "sonarr_api_key": "",
                                                 "radarr_api_key": " new-radarr-key ", "arrivals_quiet_days": 99,
                                                 "arrivals_movies": False, "arrivals_hold_new": False})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["sonarr_url"] == "http://sonarr:8989" and v["arrivals_quiet_days"] == 30
    assert v["arrivals_movies"] is False and v["arrivals_hold_new"] is False and v["arrivals_series"] is True
    assert state.settings.sonarr_api_key == "sonarr-key"             # blank kept the saved key
    assert state.settings.radarr_api_key == "new-radarr-key"
    assert v["sonarr_api_key"] == "" and v["has_radarr_api_key"] is True and "new-radarr-key" not in r.text
    assert v["jellyfin_internal_url"] == before["jellyfin_internal_url"] and v["tz"] == before["tz"]   # untouched
    assert client.post("/api/settings/patch", json={"jellyfin_api_key": "x"}).status_code == 400


# ------------------------------------------------------------ "Open in Jellyfin"
class FakeJellyfin:
    def __init__(self, public_url="https://watch.example.com"):
        self.public_url, self.deep_link_template, self.link_label = public_url, "", "Jellyfin"
        self.items = [{"Id": "jf-scrubs", "Name": "Scrubs", "ProductionYear": 2001, "ProviderIds": {"Tvdb": "76156"}},
                      {"Id": "jf-other", "Name": "Scrubs", "ProductionYear": 2009, "ProviderIds": {}}]
        self.searched = []

    async def _get(self, path, params=None):
        self.searched.append((path, dict(params or {})))
        return {"Items": [i for i in self.items if params["searchTerm"].lower() in i["Name"].lower()]}

    async def get_system_info(self):
        return {"Id": "srv-1"}

    def deep_link(self, item_id, server_id=None):
        return f"{self.public_url}/web/#/details?id={item_id}&serverId={server_id}"


def test_arrivals_link_to_jellyfin_when_a_public_address_is_set(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    state.jellyfin = FakeJellyfin()
    sonarr.series[1]["tvdbId"] = 76156
    for n in range(1, 11):
        sonarr.imported(T0 + timedelta(minutes=1, seconds=n), 1, 2, n, dl="pack-2", release="SeasonPack")
    p = tick(T0 + timedelta(minutes=6))[-1]
    assert p["link"] == "https://watch.example.com/web/#/details?id=jf-scrubs&serverId=srv-1"   # by TVDB id
    assert p["link_label"] == "Open in Jellyfin"
    e = discord_body({**p, "triggeredAt": "x"})["embeds"][0]
    assert e["url"] == p["link"] and e["fields"][0]["value"].endswith(f" / [Jellyfin]({p['link']})")
    assert e["fields"][0]["value"].startswith("[The TVDB](https://www.thetvdb.com/?tab=series&id=76156)")
    path, params = state.jellyfin.searched[0]
    assert path == "/Items" and params["IncludeItemTypes"] == "Series" and params["searchTerm"] == "Scrubs"


def test_no_public_address_or_no_match_means_no_link(arr):
    sonarr, radarr, state, tick, _ = primed(arr)
    state.jellyfin = FakeJellyfin(public_url="")
    sonarr.imported(T0 + timedelta(minutes=1), 3, 29, 5, dl="one")
    p = tick(T0 + timedelta(minutes=5))[-1]
    assert p["link"] == "" and "url" not in discord_body({**p, "triggeredAt": "x"})["embeds"][0]
    assert state.jellyfin.searched == []                              # not even asked
    state.jellyfin = FakeJellyfin()                                   # public, but South Park isn't there yet
    sonarr.imported(T0 + timedelta(minutes=10), 3, 29, 6, dl="two")
    assert tick(T0 + timedelta(minutes=14))[-1]["link"] == ""


# ---------------------------------------------------------- saved state, quietly
def count_writes(state):
    """Counts the poller's saves (the fake database keeps what it's given either way)."""
    writes, real = [], state.db.set_meta

    async def counted(key, data):
        writes.append(key)
        await real(key, data)

    state.db.set_meta = counted
    return writes


@pytest.mark.parametrize("settings", [Settings(), Settings(sonarr_url="http://sonarr:8989"),
                                      Settings(radarr_api_key="radarr-key")])
def test_with_nothing_set_the_poller_calls_nothing_and_saves_nothing(monkeypatch, settings):
    def no_calls(request):
        raise AssertionError(f"called {request.url.host}")

    monkeypatch.setattr(arr_client, "TRANSPORT", httpx.MockTransport(no_calls))
    state = make_state(settings=settings)
    writes = count_writes(state)
    poller = arr_mod.ArrivalsPoller(state, now=Clock(T0))
    for _ in range(3):
        asyncio.run(poller.tick())
    status = asyncio.run(poller.status())
    assert status["sonarr"]["configured"] is False and status["radarr"]["configured"] is False
    assert writes == [] and "arrivals" not in state.db.meta


def test_a_quiet_minute_saves_nothing_and_news_is_saved(arr):
    sonarr, radarr, state, tick, poller = primed(arr)
    writes = count_writes(state)
    tick(T0 + timedelta(minutes=1))                    # the held show's first look stores its counts
    held = state.db.meta["arrivals"]["sonarr"]["held"]["2"]
    assert (held["have"], held["total"]) == (16, 160) and "checked" not in held
    writes.clear()
    for minute in (2, 3, 7, 8, 13):                    # rechecks of the held show, same counts
        tick(T0 + timedelta(minutes=minute))
    assert writes == []
    again = arr_mod.ArrivalsPoller(state, now=lambda: T0 + timedelta(minutes=14))   # after a restart
    asyncio.run(again.tick())
    assert writes == []
    sonarr.imported(T0 + timedelta(minutes=14), 3, 29, 5, dl="new")
    tick(T0 + timedelta(minutes=15))                   # a new import: saved
    assert writes == ["arrivals"]
    assert tick(T0 + timedelta(minutes=19))[-1]["display_title"] == "South Park"


# ------------------------------------------------------ the waiting list, honestly
def test_the_first_start_holds_only_shows_with_episodes_coming_in(arr):
    """Seen on a real server: shows with no files at all were held at "0 of ?" for good."""
    sonarr, radarr, state, tick, poller = arr
    sonarr.add_series(2, "Face Off", 16, 160)                                  # filling: held
    sonarr.add_series(5, "Death Note", 0, 39)                                  # unmonitored, nothing in
    sonarr.series[5]["statistics"] = {**stats(0, 0), "totalEpisodeCount": 39}
    sonarr.add_series(6, "Tim Burton: Life in the Line", 0, 4)                 # wanted, never found
    tick(T0)
    held = state.db.meta["arrivals"]["sonarr"]["held"]
    assert set(held) == {"2"} and (held["2"]["have"], held["2"]["total"]) == (16, 160)   # counts from the start
    shown = asyncio.run(poller.status())["sonarr"]["held"]
    assert [(h["title"], h["have"], h["total"]) for h in shown] == [("Face Off", 16, 160)]


def test_a_hold_with_nothing_in_is_let_go_without_a_post(arr):
    """What the first 1.0.2 test build saved: shows held with 0 of 0 episodes and no import."""
    sonarr, radarr, state, tick, poller = primed(arr)
    sonarr.add_series(5, "Bad Education", 0, 36)
    sonarr.series[5]["statistics"] = {**stats(0, 0), "totalEpisodeCount": 36}
    state.db.meta["arrivals"]["sonarr"]["held"]["5"] = {"since": iso(T0), "last_import": None,
                                                         "title": "Bad Education", "have": 0, "total": 0}
    assert tick(T0 + timedelta(minutes=1)) == []
    held = state.db.meta["arrivals"]["sonarr"]["held"]
    assert "5" not in held and "2" in held                                     # Face Off is still filling
    sonarr.imported(T0 + timedelta(minutes=2), 5, 1, 1, dl="be-1", title="Pilot")   # later files post as usual
    assert tick(T0 + timedelta(minutes=7))[-1]["line"] == "S01E01 · Pilot"


def test_the_total_is_all_episodes_when_none_are_monitored(arr):
    sonarr, radarr, state, tick, poller = arr
    sonarr.add_series(7, "Pee-Wee as Himself", 1, 2)
    sonarr.series[7]["statistics"] = {"episodeFileCount": 1, "episodeCount": 0, "totalEpisodeCount": 2,
                                      "percentOfEpisodes": 0.0}
    tick(T0)
    h = state.db.meta["arrivals"]["sonarr"]["held"]["7"]
    assert (h["have"], h["total"]) == (1, 2)
