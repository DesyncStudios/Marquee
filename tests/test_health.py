"""Drive & RAID health: sysfs parsing and the alert state machine.

Builds a fake /sys tree shaped like a Synology pool assembled on Debian
(md0 system mirror, md1 swap mirror, md2 RAID5 data) — no real arrays needed.
"""
import os

from app.stats.health import collect_health, diff_alerts, fmt_eta, read_arrays

GIB = 1024 ** 3


def _w(root, rel, value):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(f"{value}\n")


def make_md(root, name, level, size_bytes, members, *, degraded=0, sync_action="idle",
            sync_completed="none", sync_speed="none", array_state="clean", mismatch=0):
    """members: list of (device, slot, state); raid_disks = number of members."""
    _w(root, f"block/{name}/size", size_bytes // 512)
    md = f"block/{name}/md"
    _w(root, f"{md}/level", level)
    _w(root, f"{md}/array_state", array_state)
    _w(root, f"{md}/raid_disks", len(members))
    _w(root, f"{md}/degraded", degraded)
    _w(root, f"{md}/sync_action", sync_action)
    _w(root, f"{md}/sync_completed", sync_completed)
    _w(root, f"{md}/sync_speed", sync_speed)
    _w(root, f"{md}/mismatch_cnt", mismatch)
    for dev, slot, state in members:
        _w(root, f"{md}/dev-{dev}/state", state)
        _w(root, f"{md}/dev-{dev}/slot", slot)


def make_drive(root, name, model="TOSHIBA HDWG480", size_bytes=8 * 1000 ** 4, temp_milli=None, hw=None):
    _w(root, f"block/{name}/size", size_bytes // 512)
    _w(root, f"block/{name}/device/model", model)
    _w(root, f"block/{name}/device/vendor", "ATA")
    _w(root, f"block/{name}/queue/rotational", 1)
    if temp_milli is not None:
        h = hw or f"hwmon_{name}"
        _w(root, f"class/hwmon/{h}/name", "drivetemp")
        _w(root, f"class/hwmon/{h}/temp1_input", temp_milli)
        os.makedirs(os.path.join(root, "class", "hwmon", h, "device", "block", name), exist_ok=True)


def synology_pool(root, *, data_members=None, degraded=0, sync_action="idle", sync_completed="none",
                  sync_speed="none", mismatch=0, temps=(38000, 39000, 40000, 41000)):
    drives = ["sda", "sdb", "sdc", "sdd"]
    for d, t in zip(drives, temps):
        make_drive(root, d, temp_milli=t)
    make_md(root, "md0", "raid1", 8 * GIB, [(f"{d}1", i, "in_sync") for i, d in enumerate(drives)])
    make_md(root, "md1", "raid1", 2 * GIB, [(f"{d}2", i, "in_sync") for i, d in enumerate(drives)])
    members = data_members or [(f"{d}5", i, "in_sync") for i, d in enumerate(drives)]
    make_md(root, "md2", "raid5", 21 * 1000 ** 4, members, degraded=degraded, sync_action=sync_action,
            sync_completed=sync_completed, sync_speed=sync_speed, mismatch=mismatch)


def snap(root, **kw):
    return collect_health([], root=str(root), **kw)


# ------------------------------------------------------------------ parsing
def test_healthy_pool(tmp_path):
    synology_pool(str(tmp_path))
    s = snap(tmp_path)
    assert s["md_available"] is True
    assert [a["name"] for a in s["arrays"]] == ["md2"]           # DSM mirrors hidden
    assert set(s["hidden_arrays"]) == {"md0", "md1"}
    md2 = s["arrays"][0]
    assert md2["status"] == "healthy" and md2["severity"] == "ok"
    assert md2["active_disks"] == 4 and md2["raid_disks"] == 4
    assert s["severity"] == "ok"
    assert s["summary"].startswith("Healthy")
    temps = {d["name"]: d["temp_c"] for d in s["drives"]}
    assert temps == {"sda": 38.0, "sdb": 39.0, "sdc": 40.0, "sdd": 41.0}
    sda = next(d for d in s["drives"] if d["name"] == "sda")
    assert {m["array"] for m in sda["arrays"]} == {"md0", "md1", "md2"}
    assert sda["kind"] == "HDD" and sda["model"] == "TOSHIBA HDWG480"


def test_show_small_arrays(tmp_path):
    synology_pool(str(tmp_path))
    s = snap(tmp_path, hide_small=False)
    assert [a["name"] for a in s["arrays"]] == ["md0", "md1", "md2"]


def test_degraded_pool(tmp_path):
    members = [("sda5", 0, "in_sync"), ("sdb5", 1, "in_sync"), ("sdc5", 2, "faulty"), ("sdd5", 3, "in_sync")]
    synology_pool(str(tmp_path), data_members=members, degraded=1)
    md2 = snap(tmp_path)["arrays"][0]
    assert md2["status"] == "degraded" and md2["severity"] == "crit"
    assert md2["active_disks"] == 3
    assert [m["device"] for m in md2["members"] if m["faulty"]] == ["sdc5"]


def test_rebuild_progress(tmp_path):
    members = [("sda5", 0, "in_sync"), ("sdb5", 1, "in_sync"), ("sde5", 2, ""), ("sdd5", 3, "in_sync")]
    total = 2 * 1000 ** 4 // 512
    synology_pool(str(tmp_path), data_members=members, degraded=1, sync_action="recover",
                  sync_completed=f"{total // 2} / {total}", sync_speed=150000)
    md2 = read_arrays(str(tmp_path))[-1]
    assert md2["status"] == "rebuilding" and md2["severity"] == "warn"
    assert md2["sync_percent"] == 50.0
    assert md2["eta_seconds"] and md2["eta_h"].endswith("m")
    assert "rebuilding 50%" in snap(tmp_path)["summary"]


def test_inactive_array(tmp_path):
    synology_pool(str(tmp_path))
    _w(str(tmp_path), "block/md2/md/array_state", "inactive")
    assert snap(tmp_path)["arrays"][0]["status"] == "inactive"


def test_no_arrays(tmp_path):
    make_drive(str(tmp_path), "sda")
    s = snap(tmp_path)
    assert s["arrays"] == [] and s["md_available"] is False
    assert s["summary"] == "No RAID arrays visible"
    assert s["temps_available"] is False


def test_fmt_eta():
    assert fmt_eta(0) == "" and fmt_eta(None) == ""
    assert fmt_eta(30) == "<1m"
    assert fmt_eta(95) == "1m"
    assert fmt_eta(3725) == "1h 2m"
    assert fmt_eta(90000) == "1d 1h"


# ------------------------------------------------------------------ alerts
def _keys(alerts):
    return [a["key"] for a in alerts]


def test_first_run_healthy_is_quiet(tmp_path):
    synology_pool(str(tmp_path))
    assert diff_alerts(None, snap(tmp_path), first_run=True) == []


def test_first_run_degraded_alerts(tmp_path):
    members = [("sda5", 0, "in_sync"), ("sdb5", 1, "in_sync"), ("sdc5", 2, "faulty"), ("sdd5", 3, "in_sync")]
    synology_pool(str(tmp_path), data_members=members, degraded=1)
    alerts = diff_alerts(None, snap(tmp_path), first_run=True)
    assert _keys(alerts) == ["array:md2:degraded"]
    assert alerts[0]["severity"] == "crit" and "sdc5" in alerts[0]["text"]


def test_degrade_rebuild_recover_sequence(tmp_path):
    root = str(tmp_path)
    synology_pool(root)
    healthy = snap(tmp_path)

    _w(root, "block/md2/md/dev-sdc5/state", "faulty")
    _w(root, "block/md2/md/degraded", 1)
    degraded = snap(tmp_path)
    a = diff_alerts(healthy, degraded)
    assert _keys(a) == ["array:md2:degraded"]
    assert diff_alerts(degraded, snap(tmp_path)) == []          # no repeats while it stays degraded

    _w(root, "block/md2/md/sync_action", "recover")
    _w(root, "block/md2/md/sync_completed", "10 / 1000")
    _w(root, "block/md2/md/sync_speed", 120000)
    rebuilding = snap(tmp_path)
    a = diff_alerts(degraded, rebuilding)
    assert _keys(a) == ["array:md2:sync:recover"] and a[0]["severity"] == "warn"

    still = snap(tmp_path)
    assert diff_alerts(rebuilding, still) == []
    assert still["arrays"][0]["_sync_started"] == rebuilding["arrays"][0]["_sync_started"]

    _w(root, "block/md2/md/sync_action", "idle")
    _w(root, "block/md2/md/sync_completed", "none")
    _w(root, "block/md2/md/degraded", 0)
    _w(root, "block/md2/md/dev-sdc5/state", "in_sync")
    a = diff_alerts(still, snap(tmp_path))
    assert _keys(a) == ["array:md2:recovered"]                  # one message, not two
    assert "Rebuild took" in a[0]["text"]


def test_monthly_check_with_mismatches(tmp_path):
    root = str(tmp_path)
    synology_pool(root)
    idle = snap(tmp_path)
    _w(root, "block/md2/md/sync_action", "check")
    _w(root, "block/md2/md/sync_completed", "1 / 100")
    checking = snap(tmp_path)
    assert checking["arrays"][0]["status"] == "checking"
    assert _keys(diff_alerts(idle, checking)) == ["array:md2:sync:check"]
    assert diff_alerts(idle, checking, notify_checks=False) == []

    _w(root, "block/md2/md/sync_action", "idle")
    _w(root, "block/md2/md/mismatch_cnt", 128)
    a = diff_alerts(checking, snap(tmp_path))
    assert _keys(a) == ["array:md2:sync-done:check"]
    assert a[0]["severity"] == "warn" and "128" in a[0]["text"]


def test_hot_drive_hysteresis(tmp_path):
    root = str(tmp_path)
    synology_pool(root, temps=(49000, 39000, 40000, 41000))
    s0 = snap(tmp_path, temp_warn=50)
    assert diff_alerts(None, s0, first_run=True) == []

    _w(root, "class/hwmon/hwmon_sda/temp1_input", 51000)
    s1 = snap(tmp_path, temp_warn=50)
    assert _keys(diff_alerts(s0, s1)) == ["drive:sda:hot"]

    _w(root, "class/hwmon/hwmon_sda/temp1_input", 49000)        # dips under the line…
    s2 = snap(tmp_path, temp_warn=50)
    assert diff_alerts(s1, s2) == []
    _w(root, "class/hwmon/hwmon_sda/temp1_input", 50500)        # …and back: no second alert
    s3 = snap(tmp_path, temp_warn=50)
    assert diff_alerts(s2, s3) == []

    _w(root, "class/hwmon/hwmon_sda/temp1_input", 45000)        # really cooled
    s4 = snap(tmp_path, temp_warn=50)
    assert _keys(diff_alerts(s3, s4)) == ["drive:sda:cool"]


def test_hidden_arrays_never_reported_gone(tmp_path):
    synology_pool(str(tmp_path))
    shown_all = snap(tmp_path, hide_small=False)
    hidden = snap(tmp_path, hide_small=True)
    assert diff_alerts(shown_all, hidden) == []


def test_drive_disappears(tmp_path):
    import shutil
    root = str(tmp_path)
    synology_pool(root)
    before = snap(tmp_path)
    shutil.rmtree(os.path.join(root, "block", "sdc"))
    keys = _keys(diff_alerts(before, snap(tmp_path)))
    assert "drive:sdc:gone" in keys
