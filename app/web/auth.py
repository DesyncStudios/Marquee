"""Optional password gate for the dashboard.

Auth is *opt-in*: with no password set, Marquee behaves exactly as before (open
on the LAN). Once a password is set (Settings, Connection, Login & security), every request needs
either a valid session cookie or a valid ``x-api-token``. Designed for reaching
the dashboard safely over a Tailscale/WireGuard tunnel.

Pure standard library — no extra dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

COOKIE_NAME = "mq_session"
DEFAULT_TTL = 30 * 24 * 3600  # 30 days
_ITERATIONS = 120_000


def _pbkdf2(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = _pbkdf2(password, salt)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    if not stored or not password:
        return False
    try:
        salt_b64, dk_b64 = stored.split("$", 1)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
    except Exception:
        return False
    return hmac.compare_digest(_pbkdf2(password, salt), expected)


def new_secret() -> str:
    return os.urandom(32).hex()


def make_token(secret: str, ttl: int = DEFAULT_TTL) -> str:
    exp = str(int(time.time()) + ttl)
    sig = hmac.new(secret.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def check_token(secret: str, token: str) -> bool:
    if not secret or not token:
        return False
    try:
        exp_s, sig = token.split(".", 1)
        exp = int(exp_s)
    except Exception:
        return False
    if exp < int(time.time()):
        return False
    good = hmac.new(secret.encode(), exp_s.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)


# ------------------------------------------------------------- hardening
# Marquee can be reachable from the internet (e.g. through a Cloudflare tunnel),
# so the password check is throttled per client and overall, new passwords must
# be long enough to survive guessing, and the session cookie is marked Secure
# whenever the browser reached us over HTTPS.
import ipaddress
from collections import OrderedDict, deque

MIN_PASSWORD = 10
_COMMON = {"password", "password1", "marquee", "jellyfin", "letmein", "welcome", "qwerty",
           "1234567890", "12345678910", "admin", "administrator", "changeme", "iloveyou"}


def password_problem(pw: str) -> str | None:
    """Why a NEW password isn't acceptable, or None."""
    if len(pw) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if pw.lower() in _COMMON or len(set(pw)) < 4:
        return "That password is too easy to guess. Try a short phrase."
    return None


# Peers whose forwarded headers we believe: this machine, the LAN and Docker
# networks. Spelled out, because ipaddress.is_private also counts reserved
# documentation ranges that are not ours.
_LOCAL_NETS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")]


def _is_private(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host in ("localhost", "testclient")
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip in net for net in _LOCAL_NETS)


def client_ip(request) -> str:
    """The real client address.

    Through the Cloudflare tunnel the TCP peer is cloudflared (a private /
    Docker address) and Cloudflare puts the visitor in ``CF-Connecting-IP``.
    Forwarded headers are only believed from a private peer, so nobody on the
    internet can choose their own identity to dodge the throttle.
    """
    peer = request.client.host if request.client else ""
    if _is_private(peer):
        for name in ("cf-connecting-ip", "x-real-ip"):
            v = (request.headers.get(name) or "").strip()
            if v:
                return v[:64]
        xff = request.headers.get("x-forwarded-for") or ""
        if xff.strip():
            return xff.split(",")[0].strip()[:64]
    return peer or "unknown"


def is_https(request) -> bool:
    """Did the browser reach us over HTTPS (directly or via a TLS-terminating proxy)?"""
    if request.url.scheme == "https":
        return True
    peer = request.client.host if request.client else ""
    if not _is_private(peer):
        return False
    if (request.headers.get("x-forwarded-proto") or "").lower().startswith("https"):
        return True
    return '"https"' in (request.headers.get("cf-visitor") or "")


def via_proxy(request) -> bool:
    """True when the request came through a forwarding proxy (e.g. the tunnel)."""
    return bool(request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for"))


# ------------------------------------------------------------- first-run setup
# Until setup is done Marquee has no password, so setup only listens to a
# browser (or the desktop app) that reaches it directly on the network:
#   * any forwarding header means a proxy or tunnel is in between, so no;
#   * the peer must be a private, loopback or link-local address, so no
#     internet visitor through a router port-forward;
#   * the Host header must be an IP address or a local name, which stops a
#     web page from using DNS rebinding to drive setup from your own browser;
#   * a browser's Origin, when sent, must be this same host.
# A LAN-only reverse proxy is refused too: opening the server's own address
# once is cheaper than trusting what any proxy says about who is behind it.
_FORWARD_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip",
                    "cf-connecting-ip", "cf-ray", "cf-visitor", "true-client-ip", "x-client-ip",
                    "x-cluster-client-ip", "fastly-client-ip", "via", "tailscale-user-login")
_LINK_LOCAL = [ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("fe80::/10")]
_LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".localhost")

SETUP_REFUSALS = {
    "proxy": "Setup only works when you open Marquee directly on your network, not through a proxy or "
             "tunnel. Open the server's own address once, like http://192.168.1.50:8099.",
    "public": "Setup only works from a device on the same network as the server. Open Marquee at the "
              "server's own address from home, like http://192.168.1.50:8099.",
    "host": "Open Marquee at the server's IP address or its local name (like http://192.168.1.50:8099) "
            "to set it up.",
    "origin": "That request came from another website, so Marquee ignored it.",
}


def _peer_is_local(peer: str) -> bool:
    if _is_private(peer):
        return True
    try:
        ip = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip in net for net in _LINK_LOCAL)


def _host_is_local(host: str) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if host == "localhost" or host == "testserver" or "." not in host:  # 'tower', 'nas', 'synology'
        return True
    return host.endswith(_LOCAL_SUFFIXES)


def _split_host(value: str) -> str:
    v = (value or "").strip()
    if v.startswith("["):
        return v[1:].split("]", 1)[0]
    return v.split(":", 1)[0] if v.count(":") == 1 else v


def setup_refusal(request) -> str | None:
    """Why this request may not run first-run setup ('proxy', 'public', 'host', 'origin'), or None."""
    headers = request.headers
    if any(headers.get(h) for h in _FORWARD_HEADERS):
        return "proxy"
    peer = request.client.host if request.client else ""
    if not _peer_is_local(peer):
        return "public"
    host_header = headers.get("host") or ""
    if not _host_is_local(_split_host(host_header)):
        return "host"
    origin = headers.get("origin")
    if origin:  # "null" (a sandboxed frame or a file) is another site too
        from urllib.parse import urlparse

        o = urlparse(origin)
        if (o.netloc or "").lower() != host_header.strip().lower():
            return "origin"
    return None


class LoginLimiter:
    """Failed-password throttle.

    * Each client gets ``FREE_FAILS`` wrong passwords per ``WINDOW``; after
      that it is locked out, starting at ``BASE_LOCK`` and doubling with every
      further failure up to ``MAX_LOCK``.
    * Across all clients, more than ``GLOBAL_LIMIT`` failures per window slows
      every attempt down (``slow()``) instead of locking the owner out, so a
      distributed guesser can't lock you out of your own dashboard.
    * A correct password clears that client's record.
    """

    FREE_FAILS = 5
    WINDOW = 15 * 60
    BASE_LOCK = 60
    MAX_LOCK = 60 * 60
    GLOBAL_LIMIT = 30
    MAX_CLIENTS = 5000

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._fails: "OrderedDict[str, deque]" = OrderedDict()
        self._locked: dict[str, float] = {}
        self._global: deque = deque()

    def _prune(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.WINDOW:
            q.popleft()

    def retry_after(self, key: str) -> int:
        """Seconds this client must wait before trying again (0 = go ahead)."""
        until = self._locked.get(key, 0.0)
        left = until - self._clock()
        if left <= 0:
            self._locked.pop(key, None)
            return 0
        return int(left) + 1

    def failed(self, key: str) -> tuple[int, int]:
        """Record a wrong password. Returns (recent failures, lock seconds or 0)."""
        now = self._clock()
        q = self._fails.get(key)
        if q is None:
            q = self._fails[key] = deque()
            while len(self._fails) > self.MAX_CLIENTS:
                old, _ = self._fails.popitem(last=False)
                self._locked.pop(old, None)
        self._fails.move_to_end(key)
        q.append(now)
        self._prune(q, now)
        self._global.append(now)
        self._prune(self._global, now)
        n = len(q)
        if n <= self.FREE_FAILS:
            return n, 0
        lock = min(self.MAX_LOCK, self.BASE_LOCK * (2 ** (n - self.FREE_FAILS - 1)))
        self._locked[key] = now + lock
        return n, lock

    def succeeded(self, key: str) -> None:
        self._fails.pop(key, None)
        self._locked.pop(key, None)

    def slow(self) -> bool:
        """True while failures from everyone together are above the global limit."""
        self._prune(self._global, self._clock())
        return len(self._global) >= self.GLOBAL_LIMIT


def wait_text(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    return f"{round(seconds / 60)} minutes"
