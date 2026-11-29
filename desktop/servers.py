"""Marquee servers: finding them on the network, and keeping an eye on the one
this window shows.

**Finding.** Docker's bridge network blocks multicast, so there's nothing to
listen for. Instead the app knocks on port 8099 across this PC's own home
networks (each a /24), 64 hosts at a time with short timeouts, which takes a
few seconds. Whatever answers ``/api/healthz`` the way Marquee does is listed.
Once servers have ``/api/identity`` (name, stable id, whether setup is
needed), that's read too.

**Watching.** A background thread asks the shown Marquee's ``/api/healthz``
every few seconds. It works the same whether Marquee runs here or on a server:
- When a server stops answering, the window shows "Reconnecting…" instead of a
  browser error page, and goes back by itself when it answers again.
- When the bot goes offline, Jellyfin can't be reached or a drive needs a
  look, the tray says so once, and again when it's fixed.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

log = logging.getLogger("marquee.servers")

DEFAULT_PORT = 8099
GRACE = 90            # seconds after (re)connecting before bot / Jellyfin problems are announced
DOWN_AFTER = 2        # failed checks in a row before a server counts as gone


def _get_json(url: str, timeout: float) -> tuple[int, dict | None]:
    import httpx

    try:
        r = httpx.get(url, timeout=timeout, follow_redirects=False)
    except httpx.HTTPError:
        return 0, None
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data if isinstance(data, dict) else None


def probe(base: str, timeout: float = 2.0) -> dict | None:
    """What a Marquee at ``base`` says about itself, or None if it isn't one."""
    status, ident = _get_json(base + "/api/identity", timeout)
    if status == 200 and ident and ident.get("app") == "marquee":
        # Early servers said server_name / setup_done; newer ones add name / setup_needed. Read either.
        if "setup_needed" in ident:
            needs_setup = bool(ident.get("setup_needed"))
        else:
            needs_setup = "setup_done" in ident and not ident.get("setup_done")
        out = {"url": base, "id": str(ident.get("id") or ""),
               "name": str(ident.get("name") or ident.get("server_name") or ""),
               "version": str(ident.get("version") or ""), "setup_needed": needs_setup,
               "password": bool(ident.get("password")),
               "api": ident.get("api") if isinstance(ident.get("api"), int) else None}
        _, health = _get_json(base + "/api/healthz", timeout)
        if health:
            out.update(bot_ready=bool(health.get("bot_ready")), jellyfin_state=health.get("jellyfin_state"))
        return out
    status, health = _get_json(base + "/api/healthz", timeout)
    if status == 200 and health and "bot_ready" in health:
        return {"url": base, "id": "", "name": "", "version": "", "setup_needed": False, "api": None,
                "bot_ready": bool(health.get("bot_ready")), "jellyfin_state": health.get("jellyfin_state")}
    return None


def home_networks(addresses: list[str], limit: int = 4) -> list[ipaddress.IPv4Network]:
    """This PC's private /24 networks, the one Windows routes through first."""
    nets: list[ipaddress.IPv4Network] = []
    for ip in addresses:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if addr.version != 4 or not addr.is_private or addr.is_loopback or addr.is_link_local:
            continue
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets[:limit]


def _port_open(ip: str, port: int, timeout: float) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((ip, port)) == 0


def scan(addresses: list[str], port: int = DEFAULT_PORT, also: list[str] | None = None,
         skip: set[str] | None = None, timeout: float = 0.5) -> list[dict]:
    """Every Marquee answering on ``port`` in this PC's home networks, plus the
    ``also`` addresses (ones used before). ``skip`` holds base URLs to leave
    out (this PC's own Marquee)."""
    skip = skip or set()
    hosts: list[tuple[str, int]] = []
    for base in also or []:   # used before, newest first: these win when one server answers twice
        u = urlparse(base)
        if u.hostname:
            hosts.append((u.hostname, u.port or (443 if u.scheme == "https" else 80)))
    for net in home_networks(addresses):
        hosts += [(str(h), port) for h in net.hosts()]
    seen: set[tuple[str, int]] = set()
    hosts = [h for h in hosts if not (h in seen or seen.add(h))]

    def check(hp: tuple[str, int]) -> dict | None:
        host, p = hp
        base = f"http://{host}:{p}"
        if base in skip:
            return None
        try:
            if not _port_open(host, p, timeout):
                return None
        except OSError:
            return None
        return probe(base, timeout=2.0)

    found: list[dict] = []
    with ThreadPoolExecutor(max_workers=64) as pool:
        for res in pool.map(check, hosts):
            if res:
                found.append(res)
    # The same server can answer on two addresses (two network cards): keep one per id.
    out, ids = [], set()
    for f in found:
        if f["id"] and f["id"] in ids:
            continue
        ids.add(f["id"])
        out.append(f)
    return out


class ServerAPI:
    """The desktop app's calls to a Marquee server (docs/setup-api.md, api 1).

    Sends the app's bearer token when it has one, and the setup claim
    (``X-Setup-Token``) once a setup step handed one out. Never raises: a
    network failure comes back like a refusal, ``{"ok": False, "code":
    "network", "error": ...}``, so the screens show one kind of message.
    """

    def __init__(self, base: str, token: str = "", setup_token: str = "", agent: str = "MarqueeDesktop") -> None:
        self.base = base.rstrip("/")
        self.token = token
        self.setup_token = setup_token
        self.agent = agent

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 20.0) -> dict:
        import httpx

        headers = {"Accept": "application/json", "User-Agent": self.agent}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.setup_token:
            headers["X-Setup-Token"] = self.setup_token
        kw: dict = {"headers": headers, "timeout": timeout, "follow_redirects": False}
        if method != "GET":
            kw["json"] = body or {}   # httpx sets Content-Type: application/json
        try:
            r = httpx.request(method, self.base + path, **kw)
        except httpx.HTTPError:
            host = urlparse(self.base).netloc
            return {"ok": False, "code": "network", "status": 0,
                    "error": f"{host} didn't answer. Check the server is on and on this network."}
        try:
            data = r.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return {"ok": False, "code": "http", "status": r.status_code,
                    "error": "That address didn't answer the way a Marquee server does. Check it's your Marquee's address."}
        data.setdefault("ok", r.status_code < 400)
        data["status"] = r.status_code
        if data.get("setup_token"):
            self.setup_token = str(data["setup_token"])
        return data

    # The calls, in the order setup uses them.
    def identity(self) -> dict:
        return self.call("GET", "/api/identity", timeout=6)

    def setup_state(self) -> dict:
        return self.call("GET", "/api/setup", timeout=8)

    def detect(self) -> dict:
        return self.call("POST", "/api/setup/jellyfin/detect", timeout=15)

    def test_jellyfin(self, url: str, api_key: str = "") -> dict:
        return self.call("POST", "/api/setup/jellyfin/test", {"url": url, "api_key": api_key})

    def jellyfin(self, body: dict) -> dict:
        return self.call("POST", "/api/setup/jellyfin", body, timeout=30)

    def password(self, password: str = "", device_name: str = "", skip: bool = False) -> dict:
        return self.call("POST", "/api/setup/password", {"skip": True} if skip else
                         {"password": password, "device_name": device_name})

    def discord(self, body: dict) -> dict:
        return self.call("POST", "/api/setup/discord", body, timeout=30)

    def finish(self, device_name: str = "") -> dict:
        return self.call("POST", "/api/setup/finish", {"device_name": device_name} if device_name and not self.token else {})

    def device(self, name: str, password: str = "") -> dict:
        return self.call("POST", "/api/auth/device", {"name": name, "password": password} if password else {"name": name})

    def forget_device(self) -> dict:
        return self.call("DELETE", "/api/auth/device")

    def handoff(self) -> dict:
        return self.call("POST", "/api/auth/handoff", timeout=8)

    def alerts(self, since: str = "") -> dict:
        return self.call("GET", "/api/alerts" + (f"?since={since}" if since else ""), timeout=10)

    def discord_config(self) -> dict:
        return self.call("GET", "/api/discord/config", timeout=10)

    def save_discord(self, body: dict) -> dict:
        return self.call("POST", "/api/discord/config", body, timeout=30)


class Watch:
    """Asks the shown Marquee's /api/healthz in the background and reports what changed.

    ``on_event(kind, info)`` gets one of:
    ``down`` / ``up`` (a server stopped or started answering; remote only),
    ``bot`` (info["ok"]), ``jellyfin`` (info["ok"], info["state"]), ``drives`` (info["severity"]).
    """

    FIELDS = ("bot_ready", "jellyfin_state", "storage_health")

    def __init__(self, on_event) -> None:
        self.on_event = on_event
        self.url = ""
        self.remote = False
        self.up: bool | None = None
        self.fails = 0
        self.attempts = 0
        self.down_since = 0.0
        self.up_since = 0.0
        self.health: dict = {}
        self._seen: dict = {}       # field -> value already announced
        self._pending: dict = {}    # field -> (value, polls seen in a row)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="marquee-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def follow(self, url: str, remote: bool, up: bool | None = None) -> None:
        """Watch this Marquee from now on ('' to stop watching)."""
        with self._lock:
            self.url, self.remote = (url or "").rstrip("/"), remote
            self.up, self.fails, self.attempts = up, 0, 0
            self.down_since = time.time() if up is False else 0.0
            self.up_since = time.time() if up else 0.0
            self.health, self._seen, self._pending = {}, {}, {}
        self._wake.set()

    def poke(self) -> None:
        """Check again now (the Try now button)."""
        self._wake.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {"url": self.url, "remote": self.remote, "up": self.up, "attempts": self.attempts,
                    "down_since": self.down_since, "health": dict(self.health)}

    # -- the loop ------------------------------------------------------------
    def _interval(self) -> float:
        if not self.url:
            return 3600
        if self.up is False or self.up is None:
            return min(10.0, 2.0 + self.attempts)   # quick at first, then every 10 s
        return 3.0 if self.fails else 10.0         # one missed answer: look again soon

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self._interval())
            self._wake.clear()
            if self._stop.is_set():
                return
            if self.url:
                try:
                    self.check_once()
                except Exception:  # noqa: BLE001 - the watch never dies
                    log.exception("Health check failed")

    def check_once(self) -> None:
        url = self.url
        status, health = _get_json(url + "/api/healthz", 4.0)
        ok = status == 200 and bool(health) and "bot_ready" in health
        events: list[tuple[str, dict]] = []
        with self._lock:
            if url != self.url:
                return  # switched while asking
            if ok:
                self.fails = 0
                if self.up is not True:
                    was_down = self.up is False
                    self.up, self.up_since, self.attempts = True, time.time(), 0
                    if self.remote and was_down:
                        events.append(("up", {"url": url}))
                self.health = health
                events += self._changes(health)
            else:
                self.fails += 1
                self.attempts += 1
                if self.up is not False and (self.fails >= DOWN_AFTER or self.up is None):
                    self.up, self.down_since = False, time.time()
                    self._pending = {}
                    if self.remote:
                        events.append(("down", {"url": url}))
        for kind, info in events:
            try:
                self.on_event(kind, info)
            except Exception:  # noqa: BLE001
                log.exception("Watch event handler failed")

    def _changes(self, health: dict) -> list[tuple[str, dict]]:
        """Bot / Jellyfin / drive changes, each confirmed by two checks in a row,
        and problems only after the grace period (the bot takes a while to log in)."""
        out = []
        settled = time.time() - self.up_since >= GRACE
        for field in self.FIELDS:
            value = health.get(field)
            if field == "jellyfin_state" and value is None:
                continue  # not known yet
            prev, n = self._pending.get(field, (object(), 0))
            n = n + 1 if value == prev else 1
            self._pending[field] = (value, n)
            if n < 2:
                continue
            first = field not in self._seen
            if not first and self._seen[field] == value:
                continue
            bad = (field == "bot_ready" and not value) or (field == "jellyfin_state" and value != "ok") or \
                  (field == "storage_health" and value in ("warn", "crit"))
            if first and not bad:
                self._seen[field] = value   # starting out fine: nothing to say
                continue
            if bad and not settled:
                continue                    # give it time before calling it a problem
            self._seen[field] = value
            if field == "bot_ready":
                out.append(("bot", {"ok": bool(value)}))
            elif field == "jellyfin_state":
                out.append(("jellyfin", {"ok": value == "ok", "state": value}))
            elif not first or bad:
                out.append(("drives", {"severity": value}))
        return out
