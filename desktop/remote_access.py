"""Reach Marquee on this PC from outside the home: Cloudflare Tunnel and Tailscale.

**Cloudflare Tunnel** gives Marquee a web address on the person's own domain
(``https://marquee.example.com``) that works from any device. They create a
tunnel in the Cloudflare dashboard, paste its token here, and point the
tunnel's public hostname at ``http://localhost:<port>``. Marquee downloads
``cloudflared`` (Cloudflare's own signed program) the first time, checks the
signature, and runs it hidden for as long as Marquee runs on this PC, inside a
Windows job so it never outlives Marquee. The token is a secret: it is stored
encrypted (DPAPI) and handed to cloudflared through its environment, never on
a command line other programs can read.

**Tailscale** keeps Marquee private: only devices signed in to the same
Tailscale network can open it. Tailscale has to be installed and signed in on
this PC already; Marquee then asks it to serve the local web page on the
tailnet (``tailscale serve``), over HTTPS when the tailnet has certificates on,
and plain HTTP (still encrypted by Tailscale itself) when not.

Both talk to the local web page on 127.0.0.1, so neither needs the "other
computers on my network" switch.
"""
from __future__ import annotations

import base64
import binascii
import ctypes
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("marquee.remote")

CREATE_NO_WINDOW = 0x08000000
CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
TAILSCALE_PATHS = (r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe")


# ------------------------------------------------------------------ helpers
def _run(args: list[str], timeout: float = 15.0, env: dict | None = None) -> tuple[int, str]:
    """Run a hidden command -> (exit code, stdout+stderr). Never raises."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env,
                           creationflags=CREATE_NO_WINDOW, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return -1, out + "\n(timed out)"
    except OSError as exc:
        return -2, str(exc)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Job:
    """A Windows job object that kills its processes when Marquee exits, even on a crash."""

    def __init__(self) -> None:
        self.handle = None
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.restype = wintypes.HANDLE

            class Basic(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class Io(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class Extended(ctypes.Structure):
                _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            job = k32.CreateJobObjectW(None, None)
            info = Extended()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if job and k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
                self.handle = job
        except Exception:  # pragma: no cover - not Windows
            self.handle = None

    def add(self, proc: subprocess.Popen) -> None:
        if self.handle:
            try:
                ctypes.windll.kernel32.AssignProcessToJobObject(wintypes.HANDLE(self.handle),
                                                                wintypes.HANDLE(int(proc._handle)))
            except Exception:
                pass


# --------------------------------------------------------- Cloudflare Tunnel
_TOKEN_RE = re.compile(r"eyJ[A-Za-z0-9_\-+/=]{40,}")


def extract_token(text: str) -> str:
    """The tunnel token from what was pasted: the token itself, or the whole
    install command from the dashboard (``cloudflared.exe service install eyJ...``)."""
    text = (text or "").strip()
    m = _TOKEN_RE.search(text)
    return m.group(0) if m else ""


def token_info(token: str) -> dict | None:
    """Decode a tunnel token -> {'account', 'tunnel'} without the secret, or None if it isn't one."""
    try:
        raw = token + "=" * (-len(token) % 4)
        data = json.loads(base64.b64decode(raw.replace("-", "+").replace("_", "/")))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not all(k in data for k in ("a", "t", "s")):
        return None
    return {"account": str(data["a"]), "tunnel": str(data["t"])}


def normalize_hostname(raw: str) -> str:
    """'https://marquee.example.com/' -> 'marquee.example.com'."""
    raw = (raw or "").strip().lower()
    raw = re.sub(r"^[a-z]+://", "", raw).split("/")[0].split(":")[0]
    return raw if re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", raw) else ""


def _explain_cloudflared(line: str) -> str:
    """cloudflared's log line -> a sentence for the person, or ''."""
    low = line.lower()
    if "token" in low and ("not valid" in low or "invalid" in low or "couldn't decode" in low):
        return "Cloudflare didn't accept that token. Copy it again from the tunnel's install command."
    if "unauthorized" in low or "failed to get tunnel" in low or "tunnel not found" in low:
        return "Cloudflare turned the token down: the tunnel may have been deleted, or its token was refreshed."
    if "no such host" in low or "dial tcp" in low and "connection refused" not in low:
        return "This PC couldn't reach Cloudflare. Check the internet connection."
    return ""


class CloudflareTunnel:
    def __init__(self, bin_dir: Path) -> None:
        self.bin_dir = Path(bin_dir)
        self.exe = self.bin_dir / "cloudflared.exe"
        self.proc: subprocess.Popen | None = None
        self.metrics_port = 0
        self.lines: deque[str] = deque(maxlen=60)
        self.problem = ""
        self.download = {"state": "", "percent": 0, "error": ""}
        self._job = _Job()
        self._lock = threading.Lock()
        self._check_cache: tuple[float, str, dict] | None = None

    # -- the program ----------------------------------------------------------
    @property
    def installed(self) -> bool:
        return self.exe.exists()

    def fetch(self) -> bool:
        """Download cloudflared and keep it only if Cloudflare signed it."""
        import httpx

        self.bin_dir.mkdir(parents=True, exist_ok=True)
        part = self.bin_dir / "cloudflared.download"
        self.download = {"state": "downloading", "percent": 0, "error": ""}
        try:
            with httpx.stream("GET", CLOUDFLARED_URL, follow_redirects=True, timeout=60) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length") or 0)
                done = 0
                with open(part, "wb") as fh:
                    for chunk in r.iter_bytes(1 << 16):
                        fh.write(chunk)
                        done += len(chunk)
                        if total:
                            self.download["percent"] = int(done * 100 / total)
        except Exception as exc:  # noqa: BLE001
            part.unlink(missing_ok=True)
            self.download = {"state": "error", "percent": 0, "error": f"Couldn't download cloudflared: {exc}"}
            return False
        self.download["state"] = "checking"
        ok, who = verify_signature(part)
        if not ok:
            part.unlink(missing_ok=True)
            self.download = {"state": "error", "percent": 0,
                             "error": f"The downloaded cloudflared wasn't signed by Cloudflare ({who}), so it was deleted."}
            return False
        part.replace(self.exe)
        log.info("cloudflared downloaded and verified (%s)", who)
        self.download = {"state": "done", "percent": 100, "error": ""}
        return True

    def version(self) -> str:
        if not self.installed:
            return ""
        code, out = _run([str(self.exe), "--version"], timeout=10)
        m = re.search(r"version (\S+)", out)
        return m.group(1) if m else ""

    # -- running ----------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, token: str) -> None:
        with self._lock:
            self._stop_locked()
            self.problem = ""
            self.lines.clear()
            self.metrics_port = _free_port()
            env = dict(os.environ)
            env["TUNNEL_TOKEN"] = token  # not on the command line: other programs can read those
            args = [str(self.exe), "tunnel", "--no-autoupdate", "--metrics", f"127.0.0.1:{self.metrics_port}", "run"]
            self.proc = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW,
                                         text=True, encoding="utf-8", errors="replace")
            self._job.add(self.proc)
            threading.Thread(target=self._read, args=(self.proc,), name="cloudflared-log", daemon=True).start()
            log.info("cloudflared started (metrics on 127.0.0.1:%s)", self.metrics_port)

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout or ():
            line = line.rstrip()
            if not line:
                continue
            self.lines.append(line)
            why = _explain_cloudflared(line)
            if why:
                self.problem = why
            if " ERR " in line or "error" in line.lower() and "level=error" in line.lower():
                log.warning("cloudflared: %s", line[-300:])
            elif "Registered tunnel connection" in line:
                self.problem = ""
                log.info("cloudflared: %s", line[-200:])

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def connections(self) -> int:
        """Live connections to Cloudflare's edge (cloudflared's /ready), 0 when none."""
        if not self.running or not self.metrics_port:
            return 0
        import httpx

        try:
            r = httpx.get(f"http://127.0.0.1:{self.metrics_port}/ready", timeout=2)
            return int((r.json() or {}).get("readyConnections") or 0)
        except Exception:
            return 0

    def check_route(self, hostname: str) -> dict:
        """Does https://<hostname> reach this Marquee? Cached for 30 s."""
        if not hostname:
            return {}
        now = time.monotonic()
        if self._check_cache and self._check_cache[1] == hostname and now - self._check_cache[0] < 30:
            return self._check_cache[2]
        import httpx

        try:
            r = httpx.get(f"https://{hostname}/api/healthz", timeout=8, follow_redirects=False)
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if r.status_code == 200 and isinstance(body, dict) and "bot_ready" in body:
                out = {"reaches": True}
            elif r.status_code in (502, 503, 530):
                out = {"reaches": False, "why": f"{hostname} answers, but Cloudflare can't reach Marquee through the tunnel. "
                                                "Check the public hostname's service is HTTP and localhost with Marquee's port."}
            elif r.status_code in (301, 302, 303, 307, 401, 403):
                out = {"reaches": False, "why": f"{hostname} asks for a sign-in before Marquee (Cloudflare Access?). "
                                                "That's fine if you set it up; Marquee's own check just can't see past it."}
            else:
                out = {"reaches": False, "why": f"{hostname} answered HTTP {r.status_code}, not Marquee."}
        except Exception as exc:  # noqa: BLE001
            out = {"reaches": False, "why": f"{hostname} doesn't answer yet ({exc.__class__.__name__}). "
                                            "Check the tunnel has this public hostname. New addresses can take a minute."}
        self._check_cache = (now, hostname, out)
        return out


def verify_signature(path: Path) -> tuple[bool, str]:
    """(signed by Cloudflare and valid, signer subject) via Windows' own Authenticode check."""
    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:MQ_FILE; "
          "[pscustomobject]@{ status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject } "
          "| ConvertTo-Json -Compress")
    env = dict(os.environ, MQ_FILE=str(path))
    code, out = _run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=60, env=env)
    try:
        data = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, "no signature information"
    subject = data.get("subject") or "unsigned"
    ok = data.get("status") == "Valid" and re.search(r"\bO=\"?Cloudflare", subject) is not None
    return ok, subject


# --------------------------------------------------------------- Tailscale
def tailscale_exe() -> str:
    found = shutil.which("tailscale") or shutil.which("tailscale.exe")
    if found:
        return found
    for p in TAILSCALE_PATHS:
        if os.path.exists(p):
            return p
    return ""


def parse_tailscale_status(raw: str) -> dict:
    """``tailscale status --json`` -> what Marquee needs to know."""
    try:
        data = json.loads(raw)
    except ValueError:
        return {"state": "error", "message": "Tailscale answered with something Marquee couldn't read."}
    backend = data.get("BackendState") or ""
    me = data.get("Self") or {}
    dns = str(me.get("DNSName") or "").rstrip(".")
    ips = me.get("TailscaleIPs") or []
    out = {"state": {"Running": "running", "NeedsLogin": "needs_login", "Stopped": "stopped",
                     "NeedsMachineAuth": "needs_approval", "Starting": "starting"}.get(backend, backend.lower() or "error"),
           "dns": dns, "ip": next((i for i in ips if "." in i), ips[0] if ips else ""),
           "https": bool(data.get("CertDomains")), "tailnet": (data.get("CurrentTailnet") or {}).get("Name", "")}
    return out


def parse_serve_status(raw: str, port: int) -> dict:
    """``tailscale serve status --json`` -> {'url': ..., 'https': bool} when it serves our port, else {}."""
    try:
        data = json.loads(raw or "{}") or {}
    except ValueError:
        return {}
    target = f"127.0.0.1:{port}"
    for hostport, web in (data.get("Web") or {}).items():
        for path, handler in ((web or {}).get("Handlers") or {}).items():
            proxy = str((handler or {}).get("Proxy") or "")
            if proxy.endswith(target) or proxy.endswith(f"localhost:{port}"):
                host, _, p = hostport.rpartition(":")
                https = bool(((data.get("TCP") or {}).get(p) or {}).get("HTTPS"))
                scheme = "https" if https else "http"
                default = (https and p == "443") or (not https and p == "80")
                return {"url": f"{scheme}://{host}" + ("" if default else f":{p}"), "https": https, "port": p}
    return {}


_SERVE_LINK = re.compile(r"https://login\.tailscale\.com/\S+")


class Tailscale:
    def status(self) -> dict:
        exe = tailscale_exe()
        if not exe:
            return {"state": "not_installed"}
        code, out = _run([exe, "status", "--json"], timeout=10)
        if code != 0 and not out.strip().startswith("{"):
            if "not running" in out.lower() or "failed to connect" in out.lower():
                return {"state": "stopped", "message": "Tailscale is installed but not running."}
            return {"state": "error", "message": out.strip()[-300:]}
        return parse_tailscale_status(out)

    def served(self, port: int) -> dict:
        exe = tailscale_exe()
        if not exe:
            return {}
        code, out = _run([exe, "serve", "status", "--json"], timeout=10)
        return parse_serve_status(out, port) if code == 0 else {}

    def share(self, port: int, https: bool) -> dict:
        """Serve 127.0.0.1:<port> on the tailnet. -> {'ok', 'url' | 'error', 'link'}."""
        exe = tailscale_exe()
        if not exe:
            return {"ok": False, "error": "Tailscale isn't installed on this PC."}
        flag = "--https=443" if https else "--http=80"
        code, out = _run([exe, "serve", "--bg", "--yes", flag, f"http://127.0.0.1:{port}"], timeout=20)
        if code != 0 and "unknown flag" in out and "--yes" in out:  # older Tailscale: no --yes
            code, out = _run([exe, "serve", "--bg", flag, f"http://127.0.0.1:{port}"], timeout=20)
        link = _SERVE_LINK.search(out)
        if code != 0 or link:
            if link:
                return {"ok": False, "link": link.group(0),
                        "error": "Your tailnet has to allow sharing (Tailscale Serve) first. Open the link, turn it on, then try again."}
            if https and ("cert" in out.lower() or "https" in out.lower()):
                return self.share(port, https=False)
            return {"ok": False, "error": out.strip()[-300:] or f"tailscale serve failed ({code})"}
        got = self.served(port)
        return {"ok": True, "url": got.get("url", ""), "https": got.get("https", https)}

    def unshare(self) -> None:
        exe = tailscale_exe()
        if exe:
            for flag in ("--https=443", "--http=80"):
                _run([exe, "serve", flag, "off"], timeout=10)
