"""Finding Jellyfin and getting Marquee its own API key, for first-run setup.

Inside Docker, Marquee can't know where Jellyfin is, so setup tries the usual
places at once, each on port 8096:

1. ``http://jellyfin:8096``: a container named ``jellyfin`` on the same Docker network.
2. The address the browser used to open Marquee: Jellyfin usually runs on the
   same server, so ``http://<that address>:8096``.
3. ``http://host.docker.internal:8096``: this server, through Docker (the
   generic compose file maps the name; Docker Desktop has it built in).
4. Docker's network gateway, read from ``/proc/net/route``: this server again.
5. ``http://localhost:8096``, outside Docker only.

Signing in mirrors the desktop app's first start: an administrator signs in
once, Marquee reuses the newest API key named "Marquee" or makes one, then
signs that session out. The password is never stored and the key is never
sent back to the browser.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct
from urllib.parse import urlparse

import httpx

from ..config import in_docker

PORT = 8096
APP_NAME = "Marquee"
DEFAULT_URL = "http://jellyfin:8096"
# Tests swap in an httpx.MockTransport here; None means the real network.
TRANSPORT = None


class SetupError(Exception):
    """A message that can be shown as is."""


def normalize_url(raw: str) -> str:
    """'192.168.1.50:8096/web/#/home' -> 'http://192.168.1.50:8096'. '' when it isn't an address."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "http://" + raw
    try:
        u = urlparse(raw)
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.hostname:
        return ""
    path = u.path or ""
    if "/web" in path:  # an address copied from Jellyfin's own pages
        path = path.split("/web", 1)[0]
    try:
        netloc = u.netloc.rsplit("@", 1)[-1]  # never keep user:pass@
        u.port  # noqa: B018 - raises on a bad port
    except ValueError:
        return ""
    return f"{u.scheme}://{netloc}{path.rstrip('/')}"


def with_default_port(url: str) -> list[str]:
    """The address as typed, then with :8096 when no port was given."""
    out = [url]
    u = urlparse(url)
    if u.scheme == "http" and u.port is None:
        host = f"[{u.hostname}]" if ":" in (u.hostname or "") else u.hostname
        out.append(f"http://{host}:{PORT}{u.path}")
    return out


def gateway_ip(route_file: str = "/proc/net/route") -> str | None:
    """The default gateway (Linux): in a Docker bridge network that is this server."""
    try:
        with open(route_file) as fh:
            next(fh, None)
            for line in fh:
                parts = line.split()
                if len(parts) >= 3 and parts[1] == "00000000":
                    return socket.inet_ntoa(struct.pack("<L", int(parts[2], 16)))
    except (OSError, ValueError):
        return None
    return None


def host_from_header(host_header: str | None) -> str | None:
    """The host part of a Host header ('192.168.1.50:8099' -> '192.168.1.50')."""
    h = (host_header or "").strip()
    if not h:
        return None
    if h.startswith("["):  # [IPv6]:port
        return h[1:].split("]", 1)[0] or None
    if h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h or None


def _fmt(host: str) -> str:
    try:
        if isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address):
            return f"[{host}]"
    except ValueError:
        pass
    return host


def candidates(request_host: str | None, saved_url: str = "") -> list[dict]:
    """Where to look, in order of preference, without duplicates."""
    docker = in_docker()
    out: list[dict] = []

    def add(url: str, how: str) -> None:
        url = normalize_url(url)
        if url and all(c["url"] != url for c in out):
            out.append({"url": url, "how": how})

    if saved_url and saved_url.rstrip("/") != DEFAULT_URL:
        add(saved_url, "the address already in Marquee's settings")
    if docker:
        add(DEFAULT_URL, "a container named jellyfin on the same Docker network")
    host = request_host
    if host:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host.lower() == "localhost"
        if not (loopback and docker):  # localhost inside a container is the container itself
            add(f"http://{_fmt(host)}:{PORT}", "the server you opened Marquee on")
    if docker:
        add(f"http://host.docker.internal:{PORT}", "this server, through Docker")
        gw = gateway_ip()
        if gw:
            add(f"http://{gw}:{PORT}", "this server, through Docker's network")
    else:
        add(f"http://localhost:{PORT}", "this computer")
    return out


def _name_failed(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(s in text for s in ("name or service not known", "nodename nor servname", "name resolution",
                                   "getaddrinfo failed", "no address associated", "name does not resolve"))


INFO_PATH = "/System/Info/Public"


def _base_of(final: httpx.URL) -> str | None:
    """'https://host/jellyfin/System/Info/Public' -> 'https://host/jellyfin' (None if it isn't that page)."""
    path = final.path or ""
    if not path.lower().endswith(INFO_PATH.lower()):
        return None
    host = _fmt(final.host)
    port = f":{final.port}" if final.port else ""
    return f"{final.scheme}://{host}{port}{path[: -len(INFO_PATH)]}".rstrip("/")


async def probe(client: httpx.AsyncClient, url: str) -> dict:
    """Ask one address for Jellyfin's public info (no key needed).

    Follows redirects (an http address that sends everything to https, say) and
    answers with the address Jellyfin was really found at, so the key check and
    the sign-in go there directly: a POST isn't redirected the same way. A
    redirect to another host is reported as ``moved`` instead: Marquee won't
    quietly send a password somewhere the person didn't type.
    """
    host = (urlparse(url).hostname or "").lower()
    target = httpx.URL(url + INFO_PATH)
    try:
        for _hop in range(6):  # follow redirects one at a time, and only on this host
            r = await client.get(target, follow_redirects=False)
            if not r.is_redirect:
                break
            nxt = target.join(r.headers.get("location") or "")
            if (nxt.host or "").lower() != host:   # never even contact the other host
                return {"url": url, "result": "moved", "moved_to": _base_of(nxt) or str(nxt).removesuffix(INFO_PATH)}
            target = nxt
        else:
            return {"url": url, "result": "not_jellyfin"}
    except httpx.ConnectError as exc:
        return {"url": url, "result": "no_name" if _name_failed(exc) else "no_answer"}
    except httpx.HTTPError:
        return {"url": url, "result": "no_answer"}
    final = url
    if str(target) != url + INFO_PATH:
        base = _base_of(target)
        if base is None:
            return {"url": url, "result": "not_jellyfin", "moved_to": str(target)}
        final = base
    try:
        data = r.json() if r.status_code == 200 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("Id"):
        out = {"url": url, "result": "not_jellyfin"}
        if final != url:
            out["moved_to"] = final
        return out
    product = str(data.get("ProductName") or "Jellyfin Server")
    if "emby" in product.lower():
        # Marquee is for Jellyfin only: an Emby server answers like any other server
        # that isn't Jellyfin. (An old saved server_type "emby" still loads; that's
        # the settings, not setup.)
        out = {"url": url, "result": "not_jellyfin"}
        if final != url:
            out["moved_to"] = final
        return out
    found = {"url": final, "result": "found", "id": str(data["Id"]), "name": str(data.get("ServerName") or "Jellyfin"),
             "version": str(data.get("Version") or ""), "product": product, "server_type": "jellyfin"}
    if final != url:
        found["typed"] = url
    return found


RESULT_TEXT = {
    "found": "found",
    "no_name": "no such name on this network",
    "no_answer": "nothing answered",
    "not_jellyfin": "answered, but it isn't Jellyfin",
    "moved": "sends Marquee to another address",
}


def _result_text(res: dict) -> str:
    if res["result"] == "moved":
        return f"sends Marquee to {res['moved_to']}"
    if res["result"] == "found" and res.get("typed"):
        return f"found at {res['url']}"
    return RESULT_TEXT.get(res["result"], res["result"])


async def detect(request_host: str | None, saved_url: str = "", timeout: float = 2.5) -> dict:
    """Try every candidate at once. ``found`` lists each server once (by its Jellyfin id)."""
    cands = candidates(request_host, saved_url)
    async with httpx.AsyncClient(transport=TRANSPORT, timeout=httpx.Timeout(timeout, connect=min(timeout, 2.0)),
                                 follow_redirects=True, headers={"Accept": "application/json"}) as client:
        results = await asyncio.gather(*(probe(client, c["url"]) for c in cands))
    found: list[dict] = []
    tried: list[dict] = []
    for cand, res in zip(cands, results):
        tried.append({"url": cand["url"], "how": cand["how"], "result": res["result"],
                      "text": _result_text(res)})
        if res["result"] != "found":
            continue
        same = next((f for f in found if f["id"] == res["id"]), None)
        if same:
            same["also_at"].append(cand["url"])
        else:
            found.append({**res, "how": cand["how"], "also_at": []})
    return {"found": found, "tried": tried}


def _headers(token: str = "", device_id: str = "marquee-server") -> dict:
    from .. import __version__

    value = (f'MediaBrowser Client="Marquee", Device="Marquee Server", DeviceId="{device_id}", '
             f'Version="{__version__}"')
    if token:
        value += f', Token="{token}"'
    return {"Authorization": value, "Accept": "application/json"}


async def check(url: str, api_key: str = "", timeout: float = 8.0) -> dict:
    """Is Jellyfin at ``url``, and (when given) does it take ``api_key``? Raises SetupError."""
    async with httpx.AsyncClient(transport=TRANSPORT, timeout=timeout, follow_redirects=True) as client:
        info = None
        typed = url
        seen = []
        for u in with_default_port(url):
            res = await probe(client, u)
            seen.append(res)
            if res["result"] == "found":
                info, url = res, res["url"]   # where Jellyfin really answered (after any redirect)
                break
        if info is None:
            moved = next((r for r in seen if r["result"] == "moved"), None)
            if moved:
                raise SetupError(f"That address sends Marquee to {moved['moved_to']}, so use that one.")
            wrong = next((r for r in seen if r["result"] == "not_jellyfin"), None)
            if wrong and wrong.get("moved_to"):
                raise SetupError(f"That address sends Marquee to {wrong['moved_to']}, and that isn't Jellyfin. "
                                 "Use the address you open Jellyfin at in a browser.")
            if wrong:
                raise SetupError(f"{typed} answered, but it isn't Jellyfin. Use the address you open "
                                 "Jellyfin at in a browser.")
            raise SetupError(f"Nothing answered at {typed}. Check that Jellyfin is running, and use the "
                             "address you open it at in a browser (with :8096 on your network).")
        if api_key:
            try:
                r = await client.get(url + "/System/Info", headers=_headers(api_key))
            except httpx.HTTPError:
                raise SetupError(f"Jellyfin stopped answering at {url}. Try again.") from None
            if r.status_code in (401, 403):
                raise SetupError("Jellyfin turned that API key down. Copy it again from Dashboard, API Keys.")
            if r.status_code != 200:
                raise SetupError(f"Jellyfin couldn't check the API key just now (it answered with error "
                                 f"{r.status_code}). Try again.")
    return {**info, "url": url}


async def sign_in(url: str, username: str, password: str, device_id: str = "marquee-server") -> dict:
    """Sign in as an administrator once and get Marquee's own API key.

    Returns ``check()``'s answer plus ``key``. Raises SetupError with a message
    the person can act on.
    """
    if not (username or "").strip():
        raise SetupError("Enter your Jellyfin user name.")
    info = await check(url)
    url = info["url"]  # where Jellyfin really answers: a redirect is resolved before the password is sent
    anon = _headers(device_id=device_id)
    # No redirects here: a POST that gets redirected loses its body (and the
    # password must not follow a redirect it wasn't typed for).
    async with httpx.AsyncClient(transport=TRANSPORT, timeout=15, follow_redirects=False) as client:
        try:
            r = await client.post(url + "/Users/AuthenticateByName",
                                  json={"Username": username.strip(), "Pw": password or ""}, headers=anon)
        except httpx.HTTPError:
            raise SetupError(f"Nothing answered at {url}. Is Jellyfin running?") from None
        if r.status_code in (400, 401, 403):
            raise SetupError("Jellyfin didn't accept that user name and password.")
        if 300 <= r.status_code < 400:
            where = r.headers.get("location") or "another address"
            raise SetupError(f"{url} sends the sign-in to {where}. Use the address you open Jellyfin at "
                             "in a browser, or use an API key instead.")
        if r.status_code != 200:
            raise SetupError(f"Jellyfin couldn't sign in just now (it answered with error {r.status_code}). "
                             "Try again, or use an API key instead.")
        try:
            data = r.json()
        except ValueError:
            raise SetupError(f"{url} answered, but it doesn't look like Jellyfin.") from None
        token = str(data.get("AccessToken") or "")
        auth = _headers(token, device_id)
        try:
            if not ((data.get("User") or {}).get("Policy") or {}).get("IsAdministrator"):
                raise SetupError("That account isn't a Jellyfin administrator. Marquee needs an admin account "
                                 "once, to make its own key.")

            async def marquee_keys() -> list[dict]:
                resp = await client.get(url + "/Auth/Keys", headers=auth)
                body = resp.json() if resp.status_code == 200 else {}
                items = body.get("Items") if isinstance(body, dict) else None
                return sorted((k for k in items or [] if k.get("AppName") == APP_NAME and k.get("AccessToken")),
                              key=lambda k: str(k.get("DateCreated") or ""))

            keys = await marquee_keys()
            if not keys:
                await client.post(url + "/Auth/Keys", params={"app": APP_NAME}, headers=auth)
                keys = await marquee_keys()
            if not keys:
                raise SetupError("Jellyfin didn't make an API key. Make one in Dashboard, API Keys, and paste it instead.")
            key = str(keys[-1]["AccessToken"])
        except (httpx.HTTPError, ValueError):
            raise SetupError("Jellyfin stopped answering part way. Try again.") from None
        finally:
            try:  # end the sign-in session; the API key stays
                await client.post(url + "/Sessions/Logout", headers=auth)
            except httpx.HTTPError:
                pass
    checked = await check(url, key)
    return {**checked, "key": key}
