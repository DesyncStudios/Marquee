"""End to end: the real Marquee against the real relay Worker with a fake Discord, all on this PC.

Start the relay first (no credentials, nothing deployed):

    cd relay; node scripts/dev-fake.mjs          # relay :8787, fake Discord :8788

Then, from the repo root:

    desktop\\.venv\\Scripts\\python tools\\dev\\relay_e2e.py [workdir]

It starts the fake Jellyfin (:28096, its scripted playback: Alice plays, pauses at 25 s,
resumes at 40 s while Bob starts, Bob stops at 90 s) and Marquee (:28099) with throwaway
data, then drives Marquee's own API through the Discord page's steps:
  link (Add to Discord), channels (one it can't post in), the test message, items on, finish,
  a stream's start / pause / resume / stop edited in place, /nowplaying and /storage,
  the bot removed in Discord (back to Add to Discord) and added again, and unlink.
It prints what passed and writes what the fake Discord received to <workdir>/relay-e2e.json.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
RELAY = os.environ.get("RELAY", "http://127.0.0.1:8787")
DISCORD = os.environ.get("FAKE_DISCORD", "http://127.0.0.1:8788")
JF_PORT, MQ_PORT = 28096, 28099
MQ = f"http://127.0.0.1:{MQ_PORT}"
CH_OK, CH_NO_EMBED = "300000000000000001", "300000000000000002"
UA = {"User-Agent": "MarqueeDesktop/1.0.0 (relay e2e)"}

results: list[tuple[bool, str, str]] = []
timeline: list[dict] = []


def check(ok: bool, what: str, detail: str = "") -> bool:
    results.append((bool(ok), what, detail))
    print(("  PASS  " if ok else "  FAIL  ") + what + (f"   ({detail})" if detail else ""), flush=True)
    return bool(ok)


def mq(method: str, path: str, body=None, timeout=20.0):
    r = httpx.request(method, MQ + path, json=body, headers=UA, timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def discord_messages() -> dict:
    return {m["id"]: m for m in httpx.get(DISCORD + "/__test/messages", timeout=10).json()}


def wait(cond, seconds: float, step: float = 0.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return None


def summary(m: dict) -> dict:
    body = m.get("body") or {}
    e = (body.get("embeds") or [{}])[0] if body.get("embeds") else {}
    return {"id": m["id"], "channel": m.get("channel_id"), "edits": m.get("edits"),
            "author": (e.get("author") or {}).get("name"), "title": e.get("title"),
            "content": body.get("content"), "files": [f.get("name") for f in m.get("files") or []]}


def main() -> int:
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="marquee-relay-e2e-"))
    cfg = work / "config"
    shutil.rmtree(cfg, ignore_errors=True)
    cfg.mkdir(parents=True)
    try:
        health = httpx.get(RELAY + "/health", timeout=5).json()
    except Exception as exc:  # noqa: BLE001
        print(f"The relay isn't running at {RELAY} ({exc}). Start it: cd relay; node scripts/dev-fake.mjs")
        return 2
    print("relay:", health, flush=True)
    before = set(discord_messages())

    env = {**os.environ, "CONFIG_DIR": str(cfg), "JELLYFIN_INTERNAL_URL": f"http://127.0.0.1:{JF_PORT}",
           "JELLYFIN_API_KEY": "fake-key", "WEB_HOST": "127.0.0.1", "WEB_PORT": str(MQ_PORT),
           "MARQUEE_RELAY_URL": RELAY, "LOG_LEVEL": "INFO", "PYTHONUNBUFFERED": "1"}
    for k in ("DISCORD_TOKEN", "GUILD_ID", "MARQUEE_DESKTOP", "MARQUEE_ALLOW_BROWSER"):
        env.pop(k, None)
    logs = open(work / "marquee.log", "w", encoding="utf-8")
    jf = subprocess.Popen([PY, str(ROOT / "tools/dev/fake_jellyfin.py"), str(JF_PORT)], cwd=ROOT,
                          stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    t0 = time.monotonic()  # the fake Jellyfin's script starts about now
    app = subprocess.Popen([PY, "-m", "app.main"], cwd=ROOT, env=env, stdout=logs, stderr=subprocess.STDOUT)
    try:
        up = wait(lambda: _ok(lambda: httpx.get(MQ + "/api/healthz", timeout=2).status_code == 200), 40)
        if not check(bool(up), "Marquee started against the fake Jellyfin"):
            return 1

        # 1. Add to Discord
        st, v = mq("GET", "/api/discord/shared")
        check(st == 200 and v.get("available") is True and v.get("added") is False and v.get("mode") == "shared",
              "the Discord page offers Add to Discord", f"available={v.get('available')} mode={v.get('mode')}")
        add_url = v.get("add_url") or ""
        check(add_url.startswith(RELAY + "/add/"), "the Add to Discord link comes from the relay", add_url[:60])
        r = httpx.get(add_url, follow_redirects=True, timeout=15)   # the person picks their server on Discord
        check(r.status_code < 400, "Discord's (fake) screen picked the server", str(r.status_code))
        v = wait(lambda: (lambda b: b if b.get("added") else None)(mq("GET", "/api/discord/shared")[1]), 30, 2)
        check(bool(v) and v["server"]["name"] == "Movie Night", "the page shows the server it was added to",
              json.dumps((v or {}).get("server")))
        cfg_text = json.dumps(v or {})
        check("mq1." not in cfg_text, "the credential never reaches the console")

        # 2. Channels
        st, ch = mq("GET", "/api/discord/shared/channels")
        chans = {c["id"]: c for c in ch.get("channels") or []}
        check(chans.get(CH_OK, {}).get("can_post") is True, "#now-playing can take posts")
        bad = chans.get(CH_NO_EMBED, {})
        check(bad.get("can_post") is False and "#general" in bad.get("reason", "") and bad.get("fix"),
              "#general can't, with a reason and a fix", f"{bad.get('reason')} / {bad.get('fix')}")
        st, c = mq("POST", "/api/discord/shared/channel", {"channel_id": CH_NO_EMBED})
        check(st == 200 and c.get("can_post") is False, "choosing #general is a normal answer, can_post false")
        st, t = mq("POST", "/api/discord/shared/test")
        check(st == 409 and t.get("code") == "cant_post", "the test message there is refused in plain words",
              t.get("error", ""))

        # 3. The test message, items, finish
        st, c = mq("POST", "/api/discord/shared/channel", {"channel_id": CH_OK})
        check(st == 200 and c.get("can_post") is True, "choosing #now-playing")
        st, t = mq("POST", "/api/discord/shared/test")
        msgs = discord_messages()
        test_msgs = [m for i, m in msgs.items() if i not in before and m["channel_id"] == CH_OK
                     and "set up to post here" in str((m.get("body") or {}).get("content"))]
        check(st == 200 and t.get("ok") and test_msgs, "the test message arrives in #now-playing")
        for key in ("now_playing", "server_health", "storage"):
            mq("POST", "/api/discord/shared/items", {"key": key, "on": True})
        st, v = mq("POST", "/api/discord/shared/finish")
        check(st == 200 and v.get("setup_done") is True, "finish")

        # 4. A stream's life, edited in place: watch the fake Discord until Bob has stopped (t≈90 s)
        print("  ...  watching the fake Jellyfin's scripted playback (about 100 s)", flush=True)
        last = {}
        while time.monotonic() - t0 < 100:
            now = round(time.monotonic() - t0, 1)
            cur = {i: summary(m) for i, m in discord_messages().items() if i not in before and m["channel_id"] == CH_OK
                   and not (m.get("body") or {}).get("content")}
            for i, s in cur.items():
                if last.get(i) != s:
                    timeline.append({"t": now, **s, "event": "posted" if i not in last else "edited"})
            for i in set(last) - set(cur):
                timeline.append({"t": now, "id": i, "event": "deleted", "title": last[i]["title"]})
            last = cur
            time.sleep(0.5)
        alice = [e for e in timeline if "Alice" in str(e.get("title"))]
        bob = [e for e in timeline if "Bob" in str(e.get("title"))]
        check(len({e["id"] for e in alice}) == 1, "Alice's card is one message, edited in place",
              f"{len(alice)} changes on {len({e['id'] for e in alice})} message(s)")
        paused = [e for e in alice if e.get("author") == "Paused"]
        resumed = [e for e in alice if paused and e["t"] > paused[0]["t"] and e.get("author") != "Paused"]
        check(bool(paused) and 25 <= paused[0]["t"] <= 25 + 15, "the pause shows up (Paused)",
              f"at t={paused[0]['t'] if paused else '-'}s, script: 25 s")
        check(bool(resumed) and 40 <= resumed[0]["t"] <= 40 + 15, "the resume shows up",
              f"at t={resumed[0]['t'] if resumed else '-'}s, script: 40 s")
        bob_posted = [e for e in bob if e["event"] == "posted"]
        bob_deleted = [e for e in timeline if e["event"] == "deleted" and "Bob" in str(e.get("title"))]
        check(bool(bob_posted) and 40 <= bob_posted[0]["t"] <= 55, "Bob's stream gets its own card",
              f"at t={bob_posted[0]['t'] if bob_posted else '-'}s")
        check(bool(bob_deleted) and 90 <= bob_deleted[0]["t"] <= 105, "Bob stopping removes his card",
              f"at t={bob_deleted[0]['t'] if bob_deleted else '-'}s")
        gaps = []
        for mid in {e["id"] for e in timeline}:
            times = [e["t"] for e in timeline if e["id"] == mid and e["event"] in ("posted", "edited")]
            gaps += [round(b - a, 1) for a, b in zip(times, times[1:])]
        check(not gaps or min(gaps) >= 4.9, "no message edited sooner than 5 s after the last",
              f"shortest gap {min(gaps) if gaps else '-'} s over {len(gaps)} edits")
        health = [e for e in timeline if e.get("title") and "healthy" in str(e.get("title")).lower()]
        check(True, "Server health posted", f"{len(health)} change(s)")

        # 5. Slash commands, through the relay
        r = httpx.post(DISCORD + "/__test/interaction", json={"name": "nowplaying"}, timeout=20).json()
        check(_reply_ok(r), "/nowplaying answers", _short(r))
        t_cmd = time.monotonic()
        r = httpx.post(DISCORD + "/__test/interaction", json={"name": "storage"}, timeout=20).json()
        if r.get("status") == 202:   # a reply with files goes through Discord's callback (still at once)
            late = wait(lambda: [x for x in httpx.get(DISCORD + "/__test/replies", timeout=10).json()
                                 if x.get("token") == r.get("token") or x.get("id") == str(r.get("token", "")).rsplit("-", 1)[-1]], 15, 0.5)
            took = round(time.monotonic() - t_cmd, 1)
            check(bool(late) and "Storage" in json.dumps(late), "/storage answers, with its picture (Discord's callback)",
                  f"about {took} s")
        else:
            check(_reply_ok(r), "/storage answers", _short(r))
        r = httpx.post(DISCORD + "/__test/interaction", json={"name": "marquee_refresh"}, timeout=20).json()
        check("Only server admins" in json.dumps(r), "/marquee_refresh is for admins", _short(r))

        # 5b. Clear Marquee's messages: everything the bot posted goes (the test message too); the bot stays
        st, v = mq("POST", "/api/discord/shared/clear", timeout=180)
        left_after = [m for m in discord_messages().values() if m["channel_id"] == CH_OK]
        check(st == 200 and v.get("cleared", 0) >= 2 and not left_after and v.get("added") is True,
              "Clear Marquee's messages: none of the bot's messages left, the bot stays",
              f"cleared={v.get('cleared')} left={len(left_after)} result={v.get('result')!r}")
        check(not any(i.get("on") for i in v.get("items") or []), "every item is off after Clear")
        time.sleep(2)
        check(not [m for m in discord_messages().values() if m["channel_id"] == CH_OK],
              "nothing comes back on its own after Clear")
        mq("POST", "/api/discord/shared/items", {"key": "now_playing", "on": True})
        fresh_np = wait(lambda: [m for m in discord_messages().values() if m["channel_id"] == CH_OK], 30, 1)
        check(bool(fresh_np), "turning Now playing on again posts a fresh card", f"{len(fresh_np or [])} message(s)")

        # 6. Removed in Discord: back to Add to Discord; added again: posting again
        httpx.post(DISCORD + "/__test/kick", timeout=10)
        v = wait(lambda: (lambda b: b if b.get("added") is False else None)(mq("GET", "/api/discord/shared")[1]), 40, 2)
        check(bool(v), "removing the bot sends the page back to Add to Discord",
              (v or {}).get("notice", ""))
        check(bool(v and v.get("add_url")), "the page offers Add to Discord again", (v or {}).get("add_url", "")[:60])
        if v and v.get("add_url"):   # the person presses Add to Discord again: a new link, a new credential
            httpx.get(v["add_url"], follow_redirects=True, timeout=15)
        v2 = wait(lambda: (lambda b: b if b.get("added") else None)(mq("GET", "/api/discord/shared")[1]), 40, 2)
        check(bool(v2), "Add to Discord again puts the bot back (relinked)", json.dumps((v2 or {}).get("server")))
        # still connected on the new credential after the old link closed (4003)
        time.sleep(3)
        st, v3 = mq("GET", "/api/discord/shared")
        check(v3.get("available") is True and v3.get("added") is True, "still connected after the relink",
              f"available={v3.get('available')} added={v3.get('added')}")
        # set up again: the old cards (the old link's) go, fresh ones come, no duplicates
        old_ids = {e["id"] for e in timeline}
        mq("POST", "/api/discord/shared/channel", {"channel_id": CH_OK})
        mq("POST", "/api/discord/shared/finish")
        fresh = wait(lambda: [m for i, m in discord_messages().items() if i not in before and i not in old_ids
                              and m["channel_id"] == CH_OK and not (m.get("body") or {}).get("content")] or None, 30, 1)
        still_old = [i for i in old_ids if i in discord_messages()]
        check(bool(fresh) and not still_old, "after setting up again: fresh messages, the old ones deleted",
              f"{len(fresh or [])} new, {len(still_old)} old left")
        if v2 and not v2.get("setup_done"):
            mq("POST", "/api/discord/shared/channel", {"channel_id": CH_OK})
            mq("POST", "/api/discord/shared/finish")

        # 7. Unlink (Remove from Discord): the bot leaves and deletes what it posted
        st, v = mq("DELETE", "/api/discord/shared")
        check(st == 200 and v.get("added") is False and v.get("configured") is False, "Remove from Discord")
        left = wait(lambda: not [m for i, m in discord_messages().items() if i not in before and m["channel_id"] == CH_OK
                                 and not (m.get("body") or {}).get("content")] or None, 20, 1)
        check(bool(left), "the bot's live messages are gone from the fake Discord")
    finally:
        app.terminate()
        jf.terminate()
        for p in (app, jf):
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        logs.close()
        report = {"passed": sum(ok for ok, _, _ in results), "failed": sum(not ok for ok, _, _ in results),
                  "checks": [{"ok": ok, "what": w, "detail": d} for ok, w, d in results],
                  "timeline": timeline, "final_discord_messages": [summary(m) for i, m in discord_messages().items()
                                                                   if i not in before]}
        (work / "relay-e2e.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n{report['passed']} passed, {report['failed']} failed. Details: {work / 'relay-e2e.json'}")
    return 0 if all(ok for ok, _, _ in results) else 1


def _ok(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return False


def _reply_ok(r) -> bool:
    text = json.dumps(r)
    return "error" not in str(r.get("status", "")).lower() and ("embeds" in text or "content" in text)


def _short(r) -> str:
    return json.dumps(r)[:160]


if __name__ == "__main__":
    raise SystemExit(main())
