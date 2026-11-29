"""Seeds a throwaway test Marquee (on 127.0.0.1:8199) with four days of history, a library sync and three Discord panels.

    python -I android/tools/seed_test_marquee.py <its CONFIG_DIR>
"""
import json
import random
import sqlite3
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONFIG = Path(sys.argv[1])
BASE = "http://127.0.0.1:8199"


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")


db = next(CONFIG.rglob("*.db"))
con = sqlite3.connect(db)
cols = [r[1] for r in con.execute("PRAGMA table_info(playbacks)")]
print("db", db, "columns", cols)
random.seed(7)
users = [("u-alice", "Alice", "Living Room TV", "Jellyfin Android TV", "192.168.1.50"),
         ("u-bob", "Bob", "iPhone", "Jellyfin iOS", "84.21.10.7"),
         ("u-carol", "Carol", "Living Room", "Android TV", "192.168.1.61"),
         ("u-dan", "Dan", "Bedroom TV", "Jellyfin Web", "192.168.1.72")]
films = [("film-lf", "The Long Field", 2023), ("film-st", "Static", 2025), ("film-pm", "Paper Moon City", 2021),
         ("film-nl", "Northern Line", 2024), ("film-qh", "Quiet Hours", 2020), ("film-nt", "Night Train", 2025)]
series = [("hl", "Harbor Lights"), ("lt", "Low Tide"), ("gh", "Glasshouse"), ("sw", "Saltwater")]
now = datetime.now(timezone.utc)
rows = []
for day in range(0, 4):
    for k in range(random.randint(3, 6)):
        u = random.choice(users)
        start = (now - timedelta(days=day)).replace(hour=random.randint(17, 23), minute=random.randint(0, 59), second=0)
        if day == 0 and start > now - timedelta(minutes=20):
            start = now - timedelta(hours=random.randint(1, 5))
        if random.random() < 0.55:
            code, name = random.choice(series)
            s, e = random.randint(1, 2), random.randint(1, 8)
            item = f"ep-{code}-{s}{e}"
            secs = random.randint(1800, 3200)
            row = dict(item_id=item, item_name=f"Chapter {s}{e}", item_type="Episode", series_name=name,
                       display_title=f"{name} · S{s:02d}E{e:02d} · Chapter {s}{e}", series_id=f"series-{code}", season_id=f"season-{code}-{s}")
        else:
            fid, name, year = random.choice(films)
            secs = random.randint(4000, 7400)
            row = dict(item_id=fid, item_name=name, item_type="Movie", series_name="", display_title=f"{name} ({year})")
        row.update(session_key=f"seed-{day}-{k}", user_name=u[1], user_id=u[0], client=u[3], device=u[2], device_ip=u[4],
                   play_method=random.choice(["DirectPlay", "DirectPlay", "Transcode"]), started_at=start.isoformat(timespec="seconds"),
                   ended_at=(start + timedelta(seconds=secs)).isoformat(timespec="seconds"),
                   last_seen=(start + timedelta(seconds=secs)).isoformat(timespec="seconds"), played_seconds=secs, active=0,
                   position_ticks=secs * 10_000_000, runtime_ticks=secs * 10_000_000)
        rows.append({k: v for k, v in row.items() if k in cols})
for r in rows:
    con.execute(f"INSERT INTO playbacks ({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))
con.commit()
print("seeded", len(rows), "plays")
print(call("POST", "/api/libraries/sync"))
for name, typ in (("Now playing", "now_playing"), ("Server status", "server_status"), ("Storage", "storage")):
    try:
        print(call("POST", "/api/panels", {"name": name, "type": typ, "channel_id": "111", "interval": 30, "enabled": typ != "storage"}))
    except Exception as e:
        print("panel", name, e)
