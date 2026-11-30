"""Update notice: is a newer Marquee out on GitHub?

There's no app store to deliver updates, so the app asks GitHub itself, like
the Android app does (``Updates.java``). About once a day it reads the latest
release of :data:`UPDATE_REPO` and looks for a ``MarqueeSetup-<version>.exe``
newer than this one. When it finds one, the tray says so once and Settings
shows it. Nothing is downloaded or run until the person asks:

* **Download** opens the release in their browser, or
* **Install update** (after they confirm) downloads the installer here,
  checks it, and runs it. Setup closes Marquee, upgrades it in place and opens
  it again.

The check before running: the size and SHA-256 GitHub published for the file
must match, and once Marquee itself is code-signed, the installer must carry a
valid signature from the same signer.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("marquee.updates")

# The GitHub repository releases come from, as "owner/name". Empty turns update
# checks off; Android's twin is BuildInfo.UPDATE_REPO. MARQUEE_UPDATE_REPO overrides
# it ("off" turns checks off: the desktop dev checks set that, so they never call GitHub).
UPDATE_REPO = "DesyncStudios/Marquee"
_repo_override = os.environ.get("MARQUEE_UPDATE_REPO")
if _repo_override is not None:
    UPDATE_REPO = "" if _repo_override.strip().lower() in ("", "off", "none", "0", "false") else _repo_override.strip()
# Once releases are code-signed, the signer's subject (as Windows shows it,
# e.g. 'CN=Marquee, O=Marquee, ...'). When set, or when this copy of Marquee is
# itself signed, an installer without a valid matching signature is refused.
UPDATE_SIGNER = ""

API = "https://api.github.com"
SETUP_ASSET = re.compile(r"^MarqueeSetup-(\d+(?:\.\d+)*)\.exe$")
CHECK_EVERY = 24 * 3600
FIRST_CHECK_DELAY = 45          # seconds after start, so the check never slows starting
NOTES_MAX = 1200                # characters of release notes kept for Settings

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


# A pre-release comes before its release: 1.1.0.dev1 < 1.1.0a1 < 1.1.0b1 < 1.1.0rc1 < 1.1.0.
# Both spellings count: Python's ("1.1.0b1") and the dashed one ("1.1.0-beta.1").
_VERSION = re.compile(r"^\s*v?(\d+(?:\.\d+)*)(?:[-._]?(dev|alpha|a|beta|b|preview|pre|rc|c)[-._]?(\d*))?", re.I)
_PRE_RANK = {"dev": 0, "alpha": 1, "a": 1, "beta": 2, "b": 2, "preview": 3, "pre": 3, "rc": 3, "c": 3}
_FINAL = 4


def _version_key(v: str) -> tuple[list[int], int, int]:
    """(release numbers, pre-release rank, pre-release number); a final release ranks last."""
    m = _VERSION.match(v or "")
    if not m:   # not a version we know how to read: digits only, as before
        nums = [int(re.sub(r"\D", "", p) or 0) for p in (v or "").split(".")]
        return nums, _FINAL, 0
    nums = [int(p) for p in m.group(1).split(".")]
    if not m.group(2):
        return nums, _FINAL, 0
    return nums, _PRE_RANK[m.group(2).lower()], int(m.group(3) or 0)


def compare(a: str, b: str) -> int:
    """'0.10' > '0.9'; missing parts count as 0; a pre-release comes before its release
    ('1.1.0' > '1.1.0b1' > '1.0.1', and '1.1.0b2' > '1.1.0b1'), so the real release is
    offered to someone running its beta."""
    (x, xr, xn), (y, yr, yn) = _version_key(a), _version_key(b)
    n = max(len(x), len(y))
    x, y = x + [0] * (n - len(x)), y + [0] * (n - len(y))
    ka, kb = (x, xr, xn), (y, yr, yn)
    return (ka > kb) - (ka < kb)


def pick_release(rel: dict, repo: str) -> dict | None:
    """The newest MarqueeSetup-<version>.exe in a GitHub release, or None."""
    best: dict | None = None
    # GitHub owner and repository names aren't case-sensitive, and its API answers in its own
    # spelling ("DesyncStudios/Marquee"): compare without case, keep the URL as GitHub gave it.
    prefix = f"https://github.com/{repo}/releases/download/".lower()
    for a in rel.get("assets") or []:
        m = SETUP_ASSET.match(str(a.get("name") or ""))
        url = str(a.get("browser_download_url") or "")
        if not m or not url.lower().startswith(prefix):
            continue
        if best is None or compare(m.group(1), best["version"]) > 0:
            digest = str(a.get("digest") or "")
            best = {"version": m.group(1), "url": url, "name": a["name"], "size": int(a.get("size") or 0),
                    "sha256": digest[7:].lower() if digest.startswith("sha256:") else ""}
    if best is None:
        return None
    page = str(rel.get("html_url") or "")
    best["page"] = page if page.lower().startswith(f"https://github.com/{repo}/".lower()) else f"https://github.com/{repo}/releases"
    best["notes"] = str(rel.get("body") or "").strip()[:NOTES_MAX]
    best["published"] = str(rel.get("published_at") or "")
    best["title"] = str(rel.get("name") or "")
    return best


def signature(path: Path) -> tuple[str, str]:
    """(status, signer subject) from Windows' own Authenticode check."""
    import json

    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:MQ_FILE; "
          "[pscustomobject]@{ status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject } "
          "| ConvertTo-Json -Compress")
    try:
        p = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, timeout=60, creationflags=CREATE_NO_WINDOW,
                           env=dict(os.environ, MQ_FILE=str(path)), encoding="utf-8", errors="replace")
        data = json.loads((p.stdout or "").strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return "Unknown", ""
    return str(data.get("status") or "Unknown"), str(data.get("subject") or "")


def installed_dir() -> Path | None:
    """The folder Setup installed Marquee into, or None (portable, or run from source)."""
    if not getattr(sys, "frozen", False):
        return None
    here = Path(sys.executable).resolve().parent
    return here if (here / "unins000.exe").exists() else None


# Setup's entry in Settings > Apps: marquee.iss's AppId plus Inno Setup's "_is1".
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E2C5B7A-4F1D-4C3B-9A61-2D7F0E5B9C13}_is1"


def _same_path(a, b) -> bool:
    return os.path.normcase(os.path.abspath(str(a))).rstrip("\\") == os.path.normcase(os.path.abspath(str(b))).rstrip("\\")


def install_scope(where: Path) -> str:
    """'/CURRENTUSER' or '/ALLUSERS': how Setup registered the copy installed at ``where``.

    Read from Setup's own Apps entry, so an update never turns a per-user copy
    into a second, machine-wide one, or the other way round."""
    import winreg

    for root, flag in ((winreg.HKEY_CURRENT_USER, "/CURRENTUSER"), (winreg.HKEY_LOCAL_MACHINE, "/ALLUSERS")):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, UNINSTALL_KEY, 0, winreg.KEY_READ | view) as k:
                    loc = str(winreg.QueryValueEx(k, "InstallLocation")[0])
            except OSError:
                continue
            if loc and _same_path(loc, where):
                return flag
    # Not registered (copied by hand?): only a folder under Program Files means all users.
    here = Path(os.path.abspath(str(where)))
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        pf = os.environ.get(var)
        if pf and any(_same_path(pf, parent) for parent in here.parents):
            return "/ALLUSERS"
    return "/CURRENTUSER"


class Updater:
    """Checks GitHub, keeps what it found in prefs["update"], and downloads and
    runs the installer when asked. ``on_found(version)`` is called once per new
    version (the tray notification); ``quit_app()`` closes Marquee for Setup."""

    def __init__(self, prefs, current: str, folder: Path, on_found=None, quit_app=None, save=None) -> None:
        self.prefs = prefs
        self.current = current
        self.folder = folder
        self.on_found = on_found
        self.quit_app = quit_app
        self.save = save or prefs.save
        self.state = "idle"       # idle | checking | downloading | verifying | installing | error
        self.error = ""
        self.done = 0             # bytes downloaded so far
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # -- what's known --------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(UPDATE_REPO)

    def _saved(self) -> dict:
        return self.prefs.setdefault("update", {})

    def pending(self) -> dict | None:
        """A newer release from the last check, or None."""
        u = self._saved()
        if not self.enabled or not u.get("version") or not u.get("url"):
            return None
        # Only what a check of this app's own repository saved: an answer saved for another
        # repository (an older setting, a test) is never offered.
        if str(u.get("repo") or "").lower() != UPDATE_REPO.lower():
            return None
        return u if compare(u["version"], self.current) > 0 else None

    def status(self) -> dict:
        p = self.pending()
        u = self._saved()
        out = {"enabled": self.enabled, "current": self.current, "checked": u.get("checked") or 0,
               "state": self.state, "error": self.error, "can_install": installed_dir() is not None,
               "repo": UPDATE_REPO}
        if p:
            out.update(version=p["version"], size=p.get("size", 0), notes=p.get("notes", ""),
                       published=p.get("published", ""), page=p.get("page", ""), title=p.get("title", ""),
                       dismissed=u.get("dismissed") == p["version"], done=self.done)
            if out["state"] == "idle":
                out["state"] = "available"
        elif out["state"] == "idle" and out["checked"]:
            out["state"] = "current"
        return out

    # -- checking --------------------------------------------------------------
    def check(self, manual: bool = False) -> dict:
        """Ask GitHub now. Blocking (a few seconds at most); returns status()."""
        if not self.enabled:
            return self.status()
        with self._lock:
            if self.state in ("downloading", "verifying", "installing"):
                return self.status()
            self.state, self.error = "checking", ""
        try:
            found, problem = self._fetch()
        finally:
            with self._lock:
                if self.state == "checking":
                    self.state = "idle"
        u = self._saved()
        u["checked"] = time.time()
        if problem:
            if manual:
                self.state, self.error = "error", problem
            log.info("Update check: %s", problem)
        elif found:
            for k in ("version", "url", "name", "size", "sha256", "page", "notes", "published", "title"):
                u[k] = found.get(k, "")
            u["repo"] = UPDATE_REPO   # where it came from: pending() offers only this app's own
        else:
            for k in ("version", "url", "name", "size", "sha256", "page", "notes", "published", "title", "repo"):
                u.pop(k, None)
        self.save()
        p = self.pending()
        if p and u.get("notified") != p["version"]:
            u["notified"] = p["version"]
            self.save()
            log.info("Marquee %s is available (this is %s)", p["version"], self.current)
            if self.on_found:
                try:
                    self.on_found(p["version"])
                except Exception:  # noqa: BLE001 - a notice never breaks the check
                    log.exception("Update notice failed")
        return self.status()

    def _fetch(self) -> tuple[dict | None, str]:
        import httpx

        url = f"{API}/repos/{UPDATE_REPO}/releases/latest"
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": f"MarqueeDesktop/{self.current}"}
        try:
            r = httpx.get(url, headers=headers, timeout=10, follow_redirects=True)
        except httpx.HTTPError:
            return None, "Couldn't reach GitHub. Check the internet connection and try again."
        if r.status_code == 404:
            return None, ""  # no release published yet
        if r.status_code in (403, 429):
            return None, "GitHub is limiting checks from this network right now. Try again in an hour."
        if r.status_code != 200:
            return None, "GitHub didn't answer the update check properly. Try again later."
        try:
            rel = r.json()
        except ValueError:
            return None, "GitHub sent something unexpected. Try again later."
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            return None, ""
        return pick_release(rel, UPDATE_REPO), ""

    def due(self) -> bool:
        return self.enabled and time.time() - float(self._saved().get("checked") or 0) >= CHECK_EVERY

    def run_schedule(self) -> None:
        """Background loop: a first check shortly after start, then once a day."""
        if not self.enabled:
            return
        if self._stop.wait(FIRST_CHECK_DELAY):
            return
        while True:
            if self.due():
                try:
                    self.check()
                except Exception:  # noqa: BLE001
                    log.exception("Update check failed")
            if self._stop.wait(3600):
                return

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()

    def dismiss(self) -> dict:
        p = self.pending()
        if p:
            self._saved()["dismissed"] = p["version"]
            self.save()
        return self.status()

    # -- installing --------------------------------------------------------------
    def install(self) -> dict:
        """Download, check and run the installer (the person has confirmed)."""
        p = self.pending()
        if not p:
            return {"ok": False, "error": "There's no newer version to install."}
        if installed_dir() is None:
            return {"ok": False, "error": "This copy of Marquee wasn't installed with Setup. Download the update instead."}
        with self._lock:
            if self.state in ("downloading", "verifying", "installing"):
                return {"ok": True}
            self.state, self.error, self.done = "downloading", "", 0
            self._cancel.clear()
        threading.Thread(target=self._install, args=(dict(p),), name="marquee-update", daemon=True).start()
        return {"ok": True}

    def cancel(self) -> dict:
        self._cancel.set()
        return {"ok": True}

    def _fail(self, message: str) -> None:
        log.warning("Update not installed: %s", message)
        self.state, self.error = "error", message

    def _install(self, p: dict) -> None:
        try:
            path = self._download(p)
            if path is None:
                return
            self.state = "verifying"
            problem = self.verify(path, p)
            if problem:
                path.unlink(missing_ok=True)
                return self._fail(problem)
            self.state = "installing"
            self.run_setup(path)
        except Exception as exc:  # noqa: BLE001
            log.exception("Update failed")
            self._fail(f"The update didn't install: {exc}")

    def _download(self, p: dict) -> Path | None:
        import httpx

        self.folder.mkdir(parents=True, exist_ok=True)
        for old in self.folder.glob("MarqueeSetup-*"):
            try:
                old.unlink()
            except OSError:
                pass
        final = self.folder / p["name"]
        part = final.with_suffix(".part")
        try:
            with httpx.stream("GET", p["url"], timeout=30, follow_redirects=True,
                              headers={"User-Agent": f"MarqueeDesktop/{self.current}"}) as r:
                if r.status_code != 200:
                    self._fail("GitHub didn't send the download. Try again later.")
                    return None
                if not self._safe_url(str(r.url)):
                    self._fail("The download left HTTPS, so it was stopped.")
                    return None
                with open(part, "wb") as f:
                    for chunk in r.iter_bytes(256 * 1024):
                        if self._cancel.is_set():
                            break
                        f.write(chunk)
                        self.done += len(chunk)
        except (httpx.HTTPError, OSError):
            part.unlink(missing_ok=True)
            self._fail("The download stopped part way. Check the internet connection and try again.")
            return None
        if self._cancel.is_set():
            part.unlink(missing_ok=True)
            self.state, self.error, self.done = "idle", "", 0
            log.info("Update download cancelled")
            return None
        part.replace(final)
        return final

    @staticmethod
    def _safe_url(url: str) -> bool:
        return url.startswith("https://")

    @staticmethod
    def verify(path: Path, p: dict) -> str:
        """'' if the file is the installer GitHub published (and signed like this copy), else why not."""
        size = path.stat().st_size
        if p.get("size") and size != int(p["size"]):
            return "The download wasn't the size GitHub published, so it was deleted. Try again."
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                return "The download isn't a Windows program, so it was deleted."
        if p.get("sha256"):
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(block)
            if h.hexdigest() != p["sha256"]:
                return "The download didn't match what GitHub published, so it was deleted. Try again."
        want = UPDATE_SIGNER
        if getattr(sys, "frozen", False):
            status, subject = signature(Path(sys.executable))
            if status == "Valid":
                want = subject
        if want:
            status, subject = signature(path)
            if status != "Valid" or subject != want:
                return "The installer isn't signed by Marquee's publisher, so it was deleted."
        return ""

    def setup_args(self, path: Path) -> list[str]:
        """Silent upgrade in place: Setup shows its progress, closes this copy and opens Marquee after.
        The folder and the per-user / all-users choice are pinned to this copy's own install."""
        args = [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/SP-", "/relaunch=1",
                f"/LOG={self.folder / 'setup.log'}"]
        where = installed_dir()
        if where is not None:
            args += [install_scope(where), f"/DIR={where}"]
        return args

    def run_setup(self, path: Path) -> None:
        args = self.setup_args(path)
        log.info("Running %s", " ".join(args))
        subprocess.Popen(args, close_fds=True, creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        if self.quit_app:
            # Let the window show "Installing" for a moment, then get out of Setup's way.
            threading.Timer(1.5, self.quit_app).start()
