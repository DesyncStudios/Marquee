# Development helpers

`fake_jellyfin.py` is a stand-in Jellyfin for testing Marquee without a real server:
a scripted playback (Alice watches a movie, pauses, Bob starts an episode), a
Recently Added list, and generated poster and backdrop images.

```powershell
desktop\.venv\Scripts\python tools\dev\fake_jellyfin.py 8096
```

Then run Marquee against it, with throwaway data:

```powershell
$env:CONFIG_DIR = "$env:TEMP\marquee-dev"; $env:JELLYFIN_INTERNAL_URL = 'http://localhost:8096'; $env:JELLYFIN_API_KEY = 'k'; $env:WEB_HOST = '127.0.0.1'
desktop\.venv\Scripts\python -m app.main
```

Marquee's console opens only in the Marquee apps (their user agent contains
`MarqueeDesktop/` or `MarqueeAndroid/`); a plain browser gets the "Marquee runs
in its app" page. To see the console in a browser while developing or making
previews, start Marquee with the dev switch on:

```powershell
$env:MARQUEE_ALLOW_BROWSER = '1'
desktop\.venv\Scripts\python -m app.main
```

It's for development only: leave it off on a real server. With `curl`, send the
app's marker instead, for example `curl -A "MarqueeDesktop/1.0.0" http://127.0.0.1:8099/`.

The Android emulator reaches this PC's 127.0.0.1 as `10.0.2.2`, so the app's
first-start address is `10.0.2.2:8099`.

`docker_smoke.sh` runs end-to-end checks of a built image in real containers
(fresh start, an older stack, a root-owned folder, the generic compose file with
a fake Jellyfin). It sends the desktop app's marker where it checks the console.

1.0.0 has no shared Discord bot (everyone runs their own). Its client stays for
development: with a local relay running (kept privately, not in this repo),
point Marquee at it:

```powershell
$env:MARQUEE_RELAY_URL = 'http://127.0.0.1:8787'
desktop\.venv\Scripts\python -m app.main
```

`tests/test_discord_relay.py` runs the whole protocol against an in-process
fake relay, with no network.

`relay_e2e.py` runs the real Marquee (with the fake Jellyfin) against that local
relay through the whole Discord page: Add to Discord, channels, the test
message, a stream's start, pause, resume and stop edited in place, the slash
commands, removing the bot, and unlink. It writes what the fake Discord
received to `relay-e2e.json`:

```powershell
desktop\.venv\Scripts\python tools\dev\relay_e2e.py
```
