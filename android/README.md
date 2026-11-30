# Marquee for Android

Marquee on your phone, as a native app: what's playing, the drives, the
Discord bot and the controls you need away from your PC. App ID `app.marquee`,
Android 8 and newer. Version 1.0.2. Made by Desync Studios.

## The app

Five tabs along the bottom (the selected one gets the logo's short cyan bar;
Live shows a cyan count while someone watches):

| Tab | Shows |
|---|---|
| Home | The verdict ("Home Media is healthy. 2 people are watching…"), what's playing with its artwork edge to edge and a full-width play-head, the other streams, the server's pulse (throughput, streams, plays, drives as thin bars), Recently added, Most watched, the latest activity |
| Live | Throughput for the last minute, then every stream: artwork, poster, play-head with time left and when it ends, viewer, device, direct play or transcoding, bitrate, video, audio, address; "Send message" and "Open title"; what ended today |
| Activity | Who watched what, grouped by day, with today's plays by hour; search and Films / Series / Music |
| Discord | Is your bot online (Marquee posts with your own Discord bot; when it isn't set up or can't connect, a button opens the Discord page to set it up), "Refresh everything in Discord", each panel's switch and Push, a quick announcement to any channel, a test of the drive alerts |
| Server | Drives and arrays as drive bays (temperature, in sync or not), storage, services, the controls (scan, back up, hold to restart Jellyfin) and the alert log |

- **Item pages** (tap any poster): the backdrop, the title in Instrument
  Serif, plays, watch time, viewers, who watched and the last episodes played,
  "Open in Jellyfin", trailer, IMDb, More like this. The poster you tapped flies
  into place.
- **Library** (Home → Recently added → Library, or More): every library as
  a tab, its totals, search, and a poster grid that loads more as you scroll.
- **More** (••• at the top right): Library; Marquee's console pages
  (Statistics, Users, Seerr, Discord, Broadcast, Settings) under a native top bar (Back,
  Reload) with the console's own menu and tab bar hidden; Server address; Add a
  widget; About; Sign out (when Marquee has a password).
- **The console is the app's own.** The app never shows a page a Marquee
  server serves. Its console pages are the app's copy of Marquee's console
  (`app/web/static`, bundled into the APK when it's built, so it always matches
  the app's version), served on the phone by a small loopback server
  (`ConsoleServer`). Only their data comes from Marquee: the console's `/api`
  requests go through the app, with the app's sign-in and
  `MarqueeAndroid/<version>` added, and the sign-in never reaches the page. A
  per-run secret cookie that only the app's web view gets keeps other apps on
  the phone out. The console's sign-in (`/login`) is the app's own sign-in
  screen, and Log out in the console signs the app out. On connecting, and
  each time a console page opens, the app reads `/api/identity`: it needs
  console API 1 or newer ("This Marquee server needs an update" otherwise),
  and a newer Marquee still connects, with a note to update the app.
- **About**: the version, "Made by Desync Studios" with the studio's wordmark
  (48 dp tall, the only place it appears), © 2026 Desync Studios, the licence
  (source available, PolyForm Strict 1.0.0) with links to the `LICENSE` and the
  source on GitHub, the font licences, the releases page, and the app's signing
  certificate to check a download against.
- **Sign-in** is native: when Marquee asks for its password, the app asks once
  and the app, its console pages and the widgets stay signed in for 30 days.
- Pull down on any tab to refresh. The last data stays on screen (and on disk,
  so the app opens instantly); a strip above the tab bar says when Marquee
  can't be reached. Every action answers in plain words ("Scan started").
- Plays and play-heads move live: the app follows Marquee's live feed
  (`/api/live/stream`) while it's open.
- The look is the Mix (Graphite): Geist for the interface, Geist Mono for every
  number and time, Instrument Serif only for titles of things. The logo never
  changes colour; while something plays its bars move gently. Artwork never
  tints the interface. No emoji anywhere. With Remove animations on, nothing
  moves.

## Widgets

Each widget has layouts for several sizes: Android 12+ switches between them
as you resize; older Android picks the one that fits.

| Widget | Sizes |
|---|---|
| Now playing | Strip (2×1, 4×1): poster, title, who and when it ends · Card (4×2): the backdrop, poster, the title in Instrument Serif, a play-head along the bottom edge · Tall (4×3+): artwork on top, the other streams below. Nobody watching: the newest addition |
| Server stats | 2×1: watching and Mb/s · 4×1: watching, Mb/s, plays in 30 days, drives · 2×2: all four, large |
| Recently added | 3 posters (narrow) · 5 (4×1) · 5 with titles (4×2) · two rows of 5 (taller). Tap a poster for its page |
| Server controls | Icons (3×1) · icons and labels (4×1) · 2×2 grid: scan, back up, restart Jellyfin (asks first), refresh |

Launchers don't let widgets use an app's own fonts, so the titles and numbers
are drawn as pictures in Instrument Serif and Geist Mono (with the words kept
for screen readers). Widgets refresh every 30 minutes, when the app opens, with
Refresh on the controls widget, and every 3 minutes while someone is watching.
Images come through Marquee (`/api/jfimg/...`), so posters load even when
Jellyfin itself is only reachable from the machine it runs on.

## Building

```powershell
powershell -ExecutionPolicy Bypass -File android\build.ps1
```

No Gradle and no Android Studio: the SDK's own tools run in order (aapt2,
javac, d8, zipalign, apksigner), plus bundletool for the Play bundle. The
build copies the console from `app\web\static` into the APK as
`assets/console` (never edit a copy: change the console there). It first runs
`tests\run-tests.ps1`: plain-Java tests against fake servers on the PC (no
device needed), such as Connect telling a Jellyfin address from Marquee's. Needs
Java 17+ and an Android SDK (`ANDROID_HOME`, or `%LOCALAPPDATA%\Android\Sdk`)
with build-tools 36+, `platforms/android-36`, and `bundletool.jar` in
`<sdk>\bundletool` (only for `-Bundle`). Targets Android 16 (API 36).

Output: `dist\Marquee-Android-<version>.apk`. The version lives in
`src/app/marquee/BuildInfo.java` (raise `VERSION_CODE` every release and never lower it, or phones
won't take it as an update). `-Bundle` also makes an `.aab` for app stores.
`art\` holds a 512 px icon and a 1024 × 500 banner for the README and release
pages (`art\make_play_art.py` redraws them).

## Releasing on GitHub

Attach `Marquee-Android-<version>.apk` to the GitHub release. In the notes,
give the signing certificate's SHA-256 (the build prints it), so people can
check their download is the real one:

```
37:01:6d:58:54:14:b5:f0:04:b3:b1:40:8b:76:58:8e:23:9d:01:f7:2f:79:63:bf:1a:e7:1e:9f:db:cc:b6:b0
```

Releases live at https://github.com/DesyncStudios/Marquee/releases. The app
reads that repository's latest release (`BuildInfo.UPDATE_REPO`) at most once a
day (or when About → Check for updates is pressed) and offers a newer
`Marquee-Android-<version>.apk` on Home, so every release must attach the APK
under exactly that name. Versions compare with pre-releases before their
release: `1.1.0` > `1.1.0b2` > `1.1.0b1` > `1.0.1` (`1.1.0-beta.2` reads the
same as `1.1.0b2`). A release marked as a pre-release on GitHub isn't offered.

**One-tap updates** (`Updater`, `UpdateRules`, `UpdateFiles`). Update on Home:
- downloads the APK inside the app, only from the repository's own release
  downloads (`…/DesyncStudios/Marquee/releases/download/…`), over HTTPS, and
  only through GitHub's download hosts on the way;
- checks its size and SHA-256 against what GitHub publishes: the asset's
  `digest` (GitHub adds it to every upload), or a `SHA256SUMS.txt` attached to
  the release. A release with neither isn't installed;
- checks the APK is `app.marquee`, has a higher versionCode, and is signed with
  the same certificate as the running copy (the one above);
- then opens Android's own install screen through `UpdateFiles` (a read-only
  content provider for the one checked file). The person still confirms
  there, and Android asks once to let Marquee install apps
  (`REQUEST_INSTALL_PACKAGES`).

Progress and every problem show in plain words on the same bar.

Installing: open the APK on the phone; Android asks once to allow installs
from that app (the browser or Files). Later versions install over the old one
and keep its settings and widgets, as long as they're signed with the same key.

**Signing.** Every version must be signed with the same key, or phones refuse
to update. The first build makes one in `Documents\Marquee\android-signing`
(RSA 4096, valid 100 years) and stores its random password encrypted for your
Windows account. Back that folder up, and keep the password
(`android\show-key-password.ps1` shows it) in a password manager: on another
PC, set `MARQUEE_KEYSTORE` and `MARQUEE_KEYSTORE_PASSWORD`. Never commit them.

## Licence

Source available under the PolyForm Strict License 1.0.0 (`LICENSE` in
https://github.com/DesyncStudios/Marquee): free to read and to run; changed
copies and redistribution aren't allowed. © 2026 Desync Studios.
The fonts are under the SIL Open Font License 1.1 (`OFL-*.txt`, also bundled in
`res/raw` for the About screen). The Desync Studios wordmark
(`res/drawable-nodpi/desync_wordmark_white.png`, a scaled copy of
`branding/desync`) isn't covered by Marquee's licence; all rights reserved by
Desync Studios. It appears only on the About screen: not in the launcher icon,
the splash, the tab bar or the widgets.

## Layout

- `AndroidManifest.xml`; `res/` (Graphite colours, the line icons `i_*` as
  vector drawables, Geist, Geist Mono and Instrument Serif in `res/font`, the
  widget layouts in three or four sizes each).
- `src/app/marquee/`
  - `MainActivity`: the tabs, back, insets, the offline strip; `Screen` and the
    five tabs (`HomeScreen`, `LiveScreen`, `ActivityScreen`, `DiscordScreen`,
    `ServerScreen`); `MoreSheet`
  - `ItemActivity`, `LibraryActivity`, `WebActivity` (the console's pages,
    `window.MarqueeApp` bridge, downloads), `ConsoleServer` (the bundled
    console on loopback, and its `/api` passed on to Marquee), `SignInActivity`,
    `SetupActivity` (Connect; `ServerProbe` spots a Jellyfin address
    typed there by mistake), `AboutActivity`
  - `Hub`: all data, kept on disk, the live feed and the one-second sampler
  - `Api` (Marquee's web API, sign-in, image bytes), `Images` (memory and disk
    cache), `K` (colours, type, building blocks), `Fmt`, `Rows`
  - Views: `PulseBars`, `Timeline`, `Poster`, `Art`, `LogoView`, `DriveBays`,
    `BottomNav`, `RefreshScroll`, `Toggle`, `HoldButton`, `LoadLine`, `Notice`
  - `Widgets` and the four widget classes; `ActionActivity` (the controls
    widget's buttons)

## Testing on the emulator

`tools\fake_jellyfin_rich.py` is a stand-in Jellyfin with two libraries,
posters, item details, similar items, users and two scripted streams (one
direct, one transcoding that pauses now and then). Run it and a throwaway
Marquee from source on their own ports, then seed some history:

```powershell
desktop\.venv\Scripts\python android\tools\fake_jellyfin_rich.py 8196
```

```powershell
$env:CONFIG_DIR = "$env:TEMP\marquee-android-test"; $env:JELLYFIN_INTERNAL_URL = 'http://localhost:8196'; $env:JELLYFIN_API_KEY = 'k'; $env:WEB_HOST = '127.0.0.1'; $env:WEB_PORT = '8199'; desktop\.venv\Scripts\python -m app.main
```

```powershell
desktop\.venv\Scripts\python -I android\tools\seed_test_marquee.py "$env:TEMP\marquee-android-test"
```

In the app, connect to `10.0.2.2:8199` (the emulator's name for this PC).
