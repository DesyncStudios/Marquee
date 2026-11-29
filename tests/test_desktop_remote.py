"""Marquee Desktop's remote access: Cloudflare tunnel tokens and Tailscale output.

Pure parsing, no network. Skipped where the desktop folder isn't present
(the Docker image's tests only mount the app).
"""
import base64
import json
import sys
from pathlib import Path

import pytest

DESKTOP = Path(__file__).resolve().parent.parent / "desktop"
if not (DESKTOP / "remote_access.py").exists():
    pytest.skip("desktop app not in this checkout", allow_module_level=True)
sys.path.insert(0, str(DESKTOP))
import remote_access as ra  # noqa: E402


def _token(a="acc123", t="5f0c1b2a-0000-4000-8000-000000000001", s="c2VjcmV0"):
    return base64.b64encode(json.dumps({"a": a, "t": t, "s": s}).encode()).decode()


# ----------------------------------------------------------- Cloudflare
def test_extract_token_from_command_or_bare():
    tok = _token()
    assert ra.extract_token(tok) == tok
    assert ra.extract_token(f"cloudflared.exe service install {tok}") == tok
    assert ra.extract_token(f"sudo cloudflared service install {tok}\n") == tok
    assert ra.extract_token("hello") == ""


def test_token_info_hides_the_secret():
    info = ra.token_info(_token())
    assert info == {"account": "acc123", "tunnel": "5f0c1b2a-0000-4000-8000-000000000001"}
    assert ra.token_info("eyJub3QiOiJhIHRva2VuIn0") is None  # JSON, but not a tunnel token
    assert ra.token_info("!!!") is None


def test_normalize_hostname():
    assert ra.normalize_hostname("https://Marquee.Example.com/") == "marquee.example.com"
    assert ra.normalize_hostname("marquee.example.com:443/x") == "marquee.example.com"
    assert ra.normalize_hostname("localhost") == ""
    assert ra.normalize_hostname("not a host") == ""


def test_cloudflared_errors_are_explained():
    assert "didn't accept" in ra._explain_cloudflared("ERR Provided Tunnel token is not valid.")
    assert "turned the token down" in ra._explain_cloudflared('ERR Register tunnel error error="Unauthorized: Failed to get tunnel"')
    assert ra._explain_cloudflared("INF Registered tunnel connection connIndex=0") == ""


# ------------------------------------------------------------ Tailscale
STATUS = {
    "BackendState": "Running",
    "Self": {"DNSName": "living-room.tail1234.ts.net.", "TailscaleIPs": ["100.101.102.103", "fd7a::1"]},
    "CertDomains": ["living-room.tail1234.ts.net"],
    "CurrentTailnet": {"Name": "someone@example.com"},
}


def test_parse_tailscale_status():
    st = ra.parse_tailscale_status(json.dumps(STATUS))
    assert st["state"] == "running" and st["dns"] == "living-room.tail1234.ts.net"
    assert st["ip"] == "100.101.102.103" and st["https"] is True
    out = ra.parse_tailscale_status(json.dumps({"BackendState": "NeedsLogin", "Self": {}}))
    assert out["state"] == "needs_login" and out["https"] is False
    assert ra.parse_tailscale_status("garbage")["state"] == "error"


def test_parse_serve_status_finds_our_port():
    https = {"TCP": {"443": {"HTTPS": True}},
             "Web": {"living-room.tail1234.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8099"}}}}}
    assert ra.parse_serve_status(json.dumps(https), 8099) == {
        "url": "https://living-room.tail1234.ts.net", "https": True, "port": "443"}
    assert ra.parse_serve_status(json.dumps(https), 8100) == {}
    http = {"TCP": {"80": {"HTTP": True}},
            "Web": {"living-room.tail1234.ts.net:80": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8099"}}}}}
    assert ra.parse_serve_status(json.dumps(http), 8099)["url"] == "http://living-room.tail1234.ts.net"
    assert ra.parse_serve_status("", 8099) == {}


def test_share_reports_the_enable_link_and_falls_back_to_http(monkeypatch):
    calls = []
    monkeypatch.setattr(ra, "tailscale_exe", lambda: "tailscale.exe")

    def fake_run(args, timeout=15.0, env=None):
        calls.append(args)
        if args[1:3] == ["serve", "status"]:
            return 0, json.dumps({"TCP": {"80": {}}, "Web": {"pc.ts.net:80": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8099"}}}}})
        if "--https=443" in args:
            return 1, "error: HTTPS cert support is not enabled/configured for your tailnet"
        return 0, ""

    monkeypatch.setattr(ra, "_run", fake_run)
    res = ra.Tailscale().share(8099, https=True)
    assert res["ok"] and res["url"] == "http://pc.ts.net" and res["https"] is False
    assert any("--http=80" in a for a in calls)

    monkeypatch.setattr(ra, "_run", lambda args, timeout=15.0, env=None: (
        1, "Serve is not enabled on your tailnet.\nTo enable, visit:\n\n  https://login.tailscale.com/f/serve?node=abc\n"))
    res = ra.Tailscale().share(8099, https=True)
    assert not res["ok"] and res["link"] == "https://login.tailscale.com/f/serve?node=abc"


def test_not_installed(monkeypatch):
    monkeypatch.setattr(ra, "tailscale_exe", lambda: "")
    assert ra.Tailscale().status() == {"state": "not_installed"}
    assert not ra.Tailscale().share(8099, https=True)["ok"]
