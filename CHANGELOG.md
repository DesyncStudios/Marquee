# Changelog

A short summary of each Marquee release. The full notes and downloads are on
[Releases](https://github.com/DesyncStudios/Marquee/releases).

## 1.0.4 (2026-11-30)

- **Bigger Sonarr and Radarr posts.** New shows, seasons, episodes and movies now look like
  Sonarr's and Radarr's own Discord posts: the poster, the wide show picture across the bottom,
  a green bar, and a **Links** line (The TVDB / Trakt / IMDB, or TMDB / Trakt / IMDB for movies),
  ending in **Jellyfin** when the title is already there.
- Movies show "2016 · 1h 56m" under the title, and titles that already end in their year don't
  say it twice.

## 1.0.3 (2026-11-30)

- **Pick a channel for each Discord post.** Now playing, Server health and storage alerts each
  have their own channel on the Discord page. Moving one posts it fresh in the new channel.
- **Panels recover by themselves.** If a panel's message can't be edited, for example because a
  different bot posted it, Marquee posts a fresh one instead of getting stuck.

## 1.0.2 (2026-11-29)

- **Notifications from Sonarr and Radarr.** New shows, seasons, episodes and movies are posted to
  Discord as they arrive, in the channels you already use. Set it up on the Discord page.
- **Update notices.** The console tells you when there's a new version, with the release notes and
  the steps to copy (Settings → Updates). You can turn the daily check off.
- **Updates without a version to type.** Docker installs use the `:latest` image: in Portainer,
  **Update the stack** with **Re-pull image** on, or `docker compose pull` and `docker compose up -d`.
- **One-tap updates on Android.**
- Discord webhook addresses stay private: the console shows the channel's name, never the address.

## 1.0.1 (2026-11-29)

- Marquee switches itself to its own Jellyfin API key, so it no longer shows on Jellyfin's Devices
  page.
- A plain message when Discord turns the bot's token down, with how to reset it.
- Repository links fixed.

## 1.0.0 (2026-11-29)

- First release: live now playing, history and statistics, your own Discord bot, server health and
  admin, the Windows app and the Android app.
