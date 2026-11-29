"""Running outside Docker: Windows drive health, platform defaults, drive labels,
and the desktop app's one-time sign-in for its own window."""
import asyncio
import json
import time

from fastapi import FastAPI
from starlette.testclient import TestClient

from app import config as cfg
from app.state import AppState
from app.stats import health
from app.stats.health_windows import parse_disks
from app.stats.storage import _label
from app.web import auth as authmod
from app.web.api import router

TB = 1000 ** 4


def _ps(disks, counters=()):
    return json.dumps({"disks": disks, "counters": list(counters)})


def _disk(dev, health_code=0, media=4, bus=11, size=4 * TB, name="Samsung SSD 870 EVO 4TB", ops=(2,)):
    return {"DeviceId": str(dev), "FriendlyName": name, "Size": size, "MediaType": media, "BusType": bus,
            "HealthStatus": health_code, "OperationalStatus": list(ops)}


# ---------------------------------------------------------- Windows disks
def test_parse_disks_maps_windows_numbers():
    raw = _ps([_disk(1), _disk(0, media=4, bus=17, size=TB, name="Samsung SSD 970")],
              [{"DeviceId": "0", "Temperature": 41, "Wear": 3}])
    d0, d1 = parse_disks(raw)
    assert (d0["name"], d0["kind"], d0["bus"], d0["temp_c"], d0["wear"]) == ("Disk 0", "NVMe", "NVMe", 41.0, 3)
    assert (d1["name"], d1["kind"], d1["bus"], d1["temp_c"]) == ("Disk 1", "SSD", "SATA", None)
    assert d1["health"] == "Healthy" and d1["status"] == "OK" and not d1["faulty"] and d1["arrays"] == []


def test_parse_disks_single_object_bad_health_and_junk():
    raw = json.dumps({"disks": _disk(3, health_code=2, media=3, ops=(5, 0xD013)), "counters": None})
    (d,) = parse_disks(raw)
    assert d["kind"] == "HDD" and d["health"] == "Unhealthy" and d["faulty"]
    assert d["status"] == "Predictive failure, Bad blocks"
    assert parse_disks("") == [] and parse_disks("not json") == []
    assert parse_disks(_ps([_disk(9, size=0)])) == []  # empty card reader


def test_summary_and_severity_for_rated_drives():
    ok = parse_disks(_ps([_disk(0), _disk(1)]))
    assert health._summary([], [], [], ok) == "Healthy · 2 drives"
    sick = parse_disks(_ps([_disk(0), _disk(1, health_code=1)]))
    assert health._summary([], [], [], sick) == "Disk 1 warning"
    assert health._drive_severity(sick[1]) == "warn"
    # Linux drives carry no verdict: the old wording stays
    assert health._summary([], [], [], [{"name": "sda"}]) == "No RAID arrays visible"


def _snap(drives):
    return {"arrays": [], "drives": drives, "storage": {"paths": []}, "temp_warn": 50, "space_warn": 90}


def test_drive_health_alerts():
    healthy = parse_disks(_ps([_disk(1)]))
    warning = parse_disks(_ps([_disk(1, health_code=1)]))
    failing = parse_disks(_ps([_disk(1, health_code=2)]))
    assert health.diff_alerts(None, _snap(healthy), first_run=True) == []
    (a,) = health.diff_alerts(_snap(healthy), _snap(warning))
    assert a["severity"] == "warn" and a["title"] == "Disk 1 reports a problem: warning"
    (a,) = health.diff_alerts(_snap(warning), _snap(failing))
    assert a["severity"] == "crit"
    assert health.diff_alerts(_snap(failing), _snap(failing)) == []  # no repeats
    (a,) = health.diff_alerts(_snap(failing), _snap(healthy))
    assert a["severity"] == "ok" and "healthy again" in a["title"]
    (a,) = health.diff_alerts(None, _snap(failing), first_run=True)  # bad at start-up is reported
    assert a["severity"] == "crit"


def test_verdict_names_a_sick_drive():
    from app.render.context import verdict

    sick = parse_disks(_ps([_disk(0), _disk(1, health_code=2)]))
    v = verdict("Home", True, [], {"arrays": [], "drives": sick, "severity": "crit"})
    assert v["state"] == "crit" and v["verdict"] == "Disk 1 reports a problem."
    v = verdict("Home", True, [], {"arrays": [], "drives": sick[:1], "severity": "ok"})
    assert v["verdict"] == "Home is healthy." and "the drives are fine" in v["sentence"]


# -------------------------------------------------------- platform defaults
def test_defaults_in_docker(monkeypatch):
    monkeypatch.setattr(cfg, "in_docker", lambda: True)
    for k in ("CONFIG_DIR", "STORAGE_PATHS", "TZ"):
        monkeypatch.delenv(k, raising=False)
    c = cfg.load_config()
    assert c.config_dir == "/config" and c.seed_storage_paths == ["/media"] and c.tz == "UTC"


def test_defaults_on_a_pc(monkeypatch):
    monkeypatch.setattr(cfg, "in_docker", lambda: False)
    monkeypatch.setattr(cfg, "local_drives", lambda: ["C:\\", "D:\\"])
    monkeypatch.setattr(cfg, "local_timezone", lambda: "Europe/Stockholm")
    for k in ("CONFIG_DIR", "STORAGE_PATHS", "TZ"):
        monkeypatch.delenv(k, raising=False)
    c = cfg.load_config()
    assert c.config_dir.endswith("Marquee") or c.config_dir.endswith("marquee")
    assert c.seed_storage_paths == ["C:\\", "D:\\"] and c.tz == "Europe/Stockholm"
    monkeypatch.setenv("STORAGE_PATHS", "/srv/media")
    monkeypatch.setenv("CONFIG_DIR", "/data")
    c = cfg.load_config()
    assert c.seed_storage_paths == ["/srv/media"] and c.config_dir == "/data"


def test_drive_root_labels():
    assert _label("/media") == "media"
    assert _label("Q:\\") == "Q:"  # no such drive anywhere: just the letter
    assert _label("q:/") == "Q:"


# ------------------------------------------------- desktop window sign-in
class FakeDB:
    def __init__(self):
        self.meta = {}

    async def get_meta(self, key):
        return self.meta.get(key)

    async def set_meta(self, key, data):
        self.meta[key] = data


def _client(peer=("127.0.0.1", 50000), password="velvet curtain 1927"):
    state = AppState(None, FakeDB())
    asyncio.run(state.load_auth())
    asyncio.run(state.set_password(password))
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    app.state.desktop_codes = {"good-code": time.monotonic() + 60, "old-code": time.monotonic() - 1}
    return TestClient(app, client=peer, follow_redirects=False), app


def test_desktop_code_signs_in_once():
    c, app = _client()
    r = c.get("/api/auth/desktop", params={"code": "good-code", "next": "/statistics"})
    assert r.status_code == 302 and r.headers["location"] == "/statistics"
    token = r.cookies.get(authmod.COOKIE_NAME)
    assert token and authmod.check_token(app.state.marquee.auth_secret, token)
    r = c.get("/api/auth/desktop", params={"code": "good-code"})
    assert authmod.COOKIE_NAME not in r.cookies  # one-time


def test_desktop_code_refused_when_stale_remote_or_proxied():
    c, _ = _client()
    assert authmod.COOKIE_NAME not in c.get("/api/auth/desktop", params={"code": "old-code"}).cookies
    assert authmod.COOKIE_NAME not in c.get("/api/auth/desktop", params={"code": "nope"}).cookies
    proxied = c.get("/api/auth/desktop", params={"code": "good-code"}, headers={"cf-connecting-ip": "203.0.113.9"})
    assert authmod.COOKIE_NAME not in proxied.cookies
    lan, _ = _client(peer=("192.168.1.20", 50000))
    assert authmod.COOKIE_NAME not in lan.get("/api/auth/desktop", params={"code": "good-code"}).cookies
    r = c.get("/api/auth/desktop", params={"code": "good-code", "next": "//evil.example"})
    assert r.headers["location"] == "/"


def test_no_codes_in_docker():
    c, app = _client()
    del app.state.desktop_codes
    r = c.get("/api/auth/desktop", params={"code": "good-code"})
    assert r.status_code == 302 and authmod.COOKIE_NAME not in r.cookies


# ------------------------------------------------ Jellyfin images through Marquee
class _FakeResp:
    def __init__(self, status=200, ctype="image/jpeg", body=b"\xff\xd8jpeg"):
        self.status_code, self.headers, self.content = status, {"content-type": ctype}, body


class _FakeHttp:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    async def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.resp


def _img_client(resp=None):
    from types import SimpleNamespace

    http = _FakeHttp(resp or _FakeResp())
    state = SimpleNamespace(jellyfin=SimpleNamespace(internal_url="http://localhost:8096", _client=http),
                            auth_hash=None)
    app = FastAPI()
    app.include_router(router)
    app.state.marquee = state
    return TestClient(app), http


def test_jellyfin_image_passthrough():
    c, http = _img_client()
    r = c.get("/api/jfimg/Items/abc-123/Images/Primary", params={"tag": "t1", "maxHeight": "320", "api_key": "x"})
    assert r.status_code == 200 and r.content == b"\xff\xd8jpeg" and r.headers["content-type"] == "image/jpeg"
    assert "immutable" in r.headers["cache-control"]
    url, params = http.calls[0]
    assert url == "http://localhost:8096/Items/abc-123/Images/Primary"
    assert params == {"tag": "t1", "maxHeight": "320"}  # nothing else is passed on
    assert c.get("/api/jfimg/Users/u1/Images/Primary").status_code == 200
    assert c.get("/api/jfimg/Items/abc/Images/Backdrop/0").status_code == 200


def test_jellyfin_image_refuses_other_paths():
    c, http = _img_client()
    for bad in ("System/Info", "Items/abc/Download", "Items/../System/Info/Images/Primary",
                "Users/u1/Images/Backdrop", "Items/abc/Images/Primary/../../x"):
        assert c.get(f"/api/jfimg/{bad}").status_code == 404, bad
    assert http.calls == []
    c, _ = _img_client(_FakeResp(ctype="application/json", body=b"{}"))
    assert c.get("/api/jfimg/Items/abc/Images/Primary").status_code == 502
