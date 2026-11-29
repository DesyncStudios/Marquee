"""The library scan keeps what it saved when Jellyfin doesn't answer.

Found by the 1.0.0 upgrade test: with Jellyfin down, the scan read "no
libraries" and replaced the item-to-library map (14,154 rows) with nothing.
"""
import asyncio
from types import SimpleNamespace

from app.jellyfin.client import JellyfinError
from app.stats.library_sync import LibrarySync


class DB:
    def __init__(self):
        self.items = [("old", "Movies", "movies", "")]
        self.meta = {"library_stats": {"libraries": [{"name": "Movies"}]}}

    async def replace_item_library(self, rows):
        self.items = list(rows)

    async def set_meta(self, key, data):
        self.meta[key] = data


class FakeJF:
    def __init__(self, folders_fail=False, scan_fail=False):
        self.folders_fail, self.scan_fail = folders_fail, scan_fail

    async def get_virtual_folders(self, strict=False):
        if self.folders_fail:
            if strict:
                raise JellyfinError("Cannot reach Jellyfin")
            return []
        return [{"id": "m", "name": "Movies", "type": "movies"}]

    async def scan_library(self, lid, strict=False):
        if self.scan_fail:
            if strict:
                raise JellyfinError("Jellyfin stopped answering")
            return {"files": 0, "size": 0, "runtime": 0, "items": []}
        return {"files": 1, "size": 5, "runtime": 7, "items": [("new", "A film", "Movie", "Drama")]}

    async def count_items(self, lid, kind):
        return 0


def run(jf):
    db = DB()
    app = SimpleNamespace(jellyfin=jf, db=db, settings=SimpleNamespace(excluded_libraries=[]))
    ok = asyncio.run(LibrarySync(app).sync())
    return ok, db


def test_jellyfin_down_keeps_the_saved_map():
    ok, db = run(FakeJF(folders_fail=True))
    assert ok is False and db.items == [("old", "Movies", "movies", "")]
    assert db.meta["library_stats"] == {"libraries": [{"name": "Movies"}]}


def test_jellyfin_gone_part_way_keeps_the_saved_map():
    ok, db = run(FakeJF(scan_fail=True))
    assert ok is False and db.items == [("old", "Movies", "movies", "")]


def test_a_good_scan_replaces_the_map():
    ok, db = run(FakeJF())
    assert ok is True and db.items == [("new", "Movies", "movies", "Drama")]
    assert db.meta["library_stats"]["libraries"][0]["files"] == 1
