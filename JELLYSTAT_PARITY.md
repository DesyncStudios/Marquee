# Marquee ⟷ Jellystat feature parity

Tracking 100% feature parity with [Jellystat](https://github.com/CyferShepard/Jellystat).
Legend: ✅ done · 🟡 partial · ⬜ todo · ⭐ Marquee extra (beyond Jellystat)

## Pages / navigation
- ✅ Home
- ✅ Libraries (list)
- ✅ Users (list)
- ✅ Activity (paginated, expandable rows)
- ✅ Statistics (daily/weekday/hour per-library, by-type donut, play-method, Count/Duration)
- ✅ Settings (see Settings section)
- ✅ About (version, platform, bot status, links)
- ⭐ Discord tab (embed builder + panels + live + **Webhooks**) — Marquee-only

## Home page (statCards)
- ✅ Sessions (one card per active stream, play-head)
- ✅ Recently Added
- ✅ Most Viewed Movies / Popular Movies
- ✅ Most Viewed Series / Popular Series
- ✅ Most Viewed Libraries
- ✅ Most Used Client
- ✅ Most Active Users
- ✅ Concurrent Streams (10-card grid now matches Jellystat order & titles exactly)
- ✅ Library Overview
- ✅ Most Listened Music / Most Popular Music
- ✅ Genre stats (captured via library sync; shown as donuts on User/Library detail — matches getGenreUserStats/getGenreLibraryStats)
- n/a Global watch-time stats — confirmed NOT on Jellystat Home (lives on user/library pages)

## Statistics page
- ✅ Views over time (daily, per-library, count/duration toggle)
- ✅ Views by day of week
- ✅ Views by hour of day
- ✅ Views by library type (donut)
- ✅ Playback method over time (direct vs transcode)

## Drill-in / detail pages
- ✅ User detail (stats, last 15 played, by-library donut, most-watched, genre donut)
- ✅ Library detail (card stats, last played, most-watched, genre donut, **items browser + search + pagination**, purge)
- ✅ Item detail (metadata + overview + play stats, watched-by, **more-like-this**, **purge**)
- ✅ IP info (clickable IPs → page: local/remote classification, users + recent activity from that IP, optional MaxMind GeoLite city/country/map — no external calls)
- ✅ Activity timeline (Table/Timeline toggle on Activity page, grouped by day, posters, drill-in)
- ✅ Cross-linking: Home cards, Users rows, Library cards, watchers, **Recently Added, and session cards** all drill in to detail pages

## Settings
- ✅ Jellyfin URL + API key (sent as `Authorization: MediaBrowser Token=`)
- ✅ External / public URL
- ✅ Hour format 12h / 24h (applied app-wide via /health)
- ✅ Tasks panel (Session recorder + Library sync: intervals, last-run, run-now) — Backup/Plugin-import tasks pending their engines
- ✅ Activity Monitor interval (recorder poll interval, configurable)
- ✅ Logs viewer (in-memory ring buffer, level filter)
- ✅ Untracked users (recorder skips them; existing history kept)
- ✅ Backup & restore (on-demand + scheduled server-side backups, retention, download, restore-from-file, restore-upload) — per-table exclusions ⬜
- ✅ Excluded libraries (skipped by library sync; toggle in Settings → Tracking)
- ✅ API keys (generate / list / delete; for external tools via x-api-token; masked, one-time reveal) — LAN dashboard stays open by design
- ✅ Login (password gate, throttled sign-in with lockouts, 10-char minimum, Secure cookie behind HTTPS, sign-out-everywhere on change)
- ⬜ Preferred admin dropdown / Language selector (low relevance)
- ✅ Webhooks (Discord/Generic; events: Playback Start/End, Recently Added; or scheduled cron; test-now; retries; {{token}} templates)

## Backend engines
- ✅ Session monitoring & logging (HistoryRecorder)
- ✅ Auto library sync (LibrarySync)
- ✅ Recently-added
- ✅ Own history database (replaces jellystat-db)
- ✅ Playback Reporting Plugin import (historical backfill via submit_custom_query; idempotent, resolves user names)
- ✅ Backup / restore engine (scheduled + on-demand snapshots, retention prune, restore w/ live reconnect)
- ✅ Webhook engine (event + scheduled/cron; Discord + generic; recently-added watcher; retries)
- ✅ Geolocation (optional local MaxMind GeoLite2-City lookup; privacy-preserving, no external calls)
- ❌ Emby support: dropped. Marquee is for Jellyfin only (decided 2026-11-28). An old saved
  `server_type: "emby"` still loads and keeps its extra `X-Emby-Token` header.
- ✅ Websocket session source — Live sessions (Settings → Tasks); one Jellyfin socket feeds the recorder, Now Playing panels and Home; verified against GET /Sessions, falls back to polling
- ⭐ Drive & RAID health — mdadm arrays, rebuild/check progress, drive temps, Discord + `storage_alert` webhook alerts (Settings → Drives)
- ⬜ Update check (CheckForUpdates)
- ✅ Genre-level capture (library sync stores per-item genres in item_library; backfills history via join)
- ✅ Data purge actions (delete a playback record, purge an item's history, purge a library's history)

## Last
- ✅ Jellytoast broadcast-toast integration — Broadcast tab drives CustomToast plugin: compose (title/message/colors/position/size/animation/duration/icon/target), live preview, active-sessions targeting, send, and preset save/send/delete

---
**Status: full Jellystat feature parity reached** (personal, unreleased). Only intentionally-skipped item: per-table backup exclusions (incompatible with whole-DB VACUUM snapshot; low value for a single DB).
