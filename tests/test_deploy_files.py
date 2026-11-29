"""The Docker image recipe and the deploy files: generic ones stay generic, a
server's own copy (if one is kept in deploy/) stays the same in effect, and the
entrypoint is safe to run.

In the Docker image the repo files aren't there (only app/ is copied), so these
skip; they run from a checkout, on Windows and in CI.
"""
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
needs_repo = pytest.mark.skipif(not (ROOT / "Dockerfile").exists(), reason="repo files aren't in the image")
yaml = pytest.importorskip("yaml") if (ROOT / "Dockerfile").exists() else None


def _private_words():
    """Words that must never appear in a public file: one per line in a file kept
    OUTSIDE the repo (MARQUEE_PRIVATE_WORDS, or ~/.marquee-private-words.txt), so
    the list itself is never published. Without the file this check does nothing."""
    path = Path(os.environ.get("MARQUEE_PRIVATE_WORDS") or Path.home() / ".marquee-private-words.txt")
    try:
        words = [w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip()]
    except OSError:
        words = []
    return re.compile("|".join(re.escape(w) for w in words), re.I) if words else re.compile(r"(?!x)x")


PRIVATE = _private_words()


def load(name):
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


@needs_repo
@pytest.mark.parametrize("name", ["docker-compose.yml", "portainer-stack.yml"])
def test_generic_compose_files_need_only_a_port_and_folders(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert not PRIVATE.search(text), PRIVATE.search(text)
    svc = load(name)["services"]["marquee"]
    assert svc["image"] == "ghcr.io/desyncstudios/marquee:latest"
    assert "build" not in svc and "user" not in svc and "networks" not in svc
    assert svc["ports"] == ["8099:8099"]
    assert [v.split(":")[1] for v in svc["volumes"]] == ["/config"]           # media stays optional
    assert "# - /path/to/your/media:/media:ro" in text
    assert "      # - DISCORD_TOKEN=\n" in text                                     # optional, commented out
    env = dict(e.split("=", 1) for e in svc["environment"])
    assert set(env) == {"PUID", "PGID", "TZ"}                                   # no secrets to fill in
    assert svc["extra_hosts"] == ["host.docker.internal:host-gateway"]


SERVER_COPIES = sorted(
    d for d in ((ROOT / "deploy").glob("*") if (ROOT / "deploy").exists() else [])
    if (d / "docker-compose.yml").exists() and (d / "portainer-stack.yml").exists()
)


@needs_repo
@pytest.mark.skipif(not SERVER_COPIES, reason="no server's own copy is kept in deploy/")
def test_a_servers_own_copy_is_unchanged_in_effect():
    """A kept copy of one server's stack (env-configured, older style) still has that shape."""
    for folder in SERVER_COPIES:
        for name in ("docker-compose.yml", "portainer-stack.yml"):
            doc = load(str((folder / name).relative_to(ROOT)))
            svc = doc["services"]["marquee"]
            assert svc["image"] == "marquee:latest" and svc["user"] == "1000:1000"
            net = svc["networks"][0]
            assert doc["networks"][net]["external"] is True
            env = dict(e.split("=", 1) for e in svc["environment"])
            assert env["DISCORD_TOKEN"] == "${MARQUEE_DISCORD_TOKEN}" and env["GUILD_ID"] == "${MARQUEE_GUILD_ID}"
            assert env["JELLYFIN_INTERNAL_URL"] == "http://jellyfin:8096" and env["STORAGE_PATHS"] == "/media"
            media = svc["volumes"][1]
            assert media["target"] == "/media" and media["read_only"] is True
            assert media["bind"]["create_host_path"] is False
        assert load(str((folder / "docker-compose.yml").relative_to(ROOT)))["services"]["marquee"]["build"] == "../.."


@needs_repo
def test_unraid_template():
    root = ET.parse(ROOT / "deploy/unraid/marquee.xml").getroot()
    assert root.tag == "Container" and root.get("version") == "2"
    assert root.findtext("Repository") == "ghcr.io/desyncstudios/marquee:latest"
    for tag in ("Registry", "Support", "Project", "ReadMe", "TemplateURL", "Icon"):
        assert "DesyncStudios/Marquee" in root.findtext(tag), tag
    assert "owner" not in (ROOT / "deploy/unraid/marquee.xml").read_text(encoding="utf-8")
    assert root.findtext("WebUI") == "http://[IP]:[PORT:8099]/"
    assert "host.docker.internal:host-gateway" in root.findtext("ExtraParams")
    cfg = {c.get("Target"): c for c in root.findall("Config")}
    assert set(cfg) == {"8099", "/config", "/media", "PUID", "PGID", "TZ", "DISCORD_TOKEN"}
    token = cfg["DISCORD_TOKEN"]                       # optional, hidden, empty: the app keeps it otherwise
    assert (token.get("Required"), token.get("Mask"), token.get("Display")) == ("false", "true", "advanced")
    assert not (token.text or "") and not token.get("Default")
    assert cfg["/config"].text == "/mnt/user/appdata/marquee" and cfg["/media"].get("Mode") == "ro"
    assert cfg["/media"].get("Required") == "false"
    assert (cfg["PUID"].text, cfg["PGID"].text) == ("99", "100")
    assert not PRIVATE.search((ROOT / "deploy/unraid/marquee.xml").read_text(encoding="utf-8"))


@needs_repo
def test_dockerfile():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "HEALTHCHECK" in text and "/api/healthz" in text
    assert 'ENTRYPOINT ["marquee-entrypoint"]' in text and 'CMD ["python", "-m", "app.main"]' in text
    assert "\nUSER " not in text                    # starts as root; the entrypoint drops to PUID:PGID
    assert "PUID=1000" in text and "PGID=1000" in text and 'VOLUME ["/config"]' in text
    # source-available, made by Desync Studios: never labelled with an open-source licence
    assert 'licenses="LicenseRef-PolyForm-Strict-1.0.0"' in text and 'vendor="Desync Studios"' in text
    # the cached layers come first and stay as they were
    head = text.split("# ----", 1)[0]
    assert head.index("COPY requirements.txt") < head.index("RUN pip install")
    assert "COPY app" not in head
    assert "COPY LICENSE THIRD-PARTY-NOTICES.md ./" in text          # the image carries its licence


@needs_repo
def test_licence_and_notices():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("Required Notice: Copyright 2026 Desync Studios\n\n# PolyForm Strict License 1.0.0\n")
    assert "<https://polyformproject.org/licenses/strict/1.0.0>" in text and "\r" not in text
    notices = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, version = line.partition("==")
            assert f"| {name} | {version.split(';')[0].strip()} |" in notices, name   # every locked package, its version
    for font in ("Geist", "Geist Mono", "Instrument Serif"):
        assert f"| {font} |" in notices
    assert "| pystray | 0.19.5 | LGPL-3.0 |" in notices and "WebView2Loader.dll" in notices


@needs_repo
def test_workflow_builds_both_arches_and_publishes_to_ghcr():
    wf = yaml.safe_load((ROOT / ".github/workflows/docker.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["image"]["steps"]
    pub = next(s for s in steps if s.get("name") == "Build amd64 + arm64 and publish")
    assert pub["with"]["platforms"] == "linux/amd64,linux/arm64" and pub["with"]["push"] is True
    assert pub["if"] == "github.event_name != 'pull_request'"
    name = next(s for s in steps if s.get("id") == "name")
    assert "ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/marquee" in name["run"]
    assert wf["permissions"]["packages"] == "write"
    assert any("pytest" in str(s.get("run", "")) for s in steps)
    labels = next(s for s in steps if s.get("id") == "meta")["with"]["labels"]
    assert "licenses=LicenseRef-PolyForm-Strict-1.0.0" in labels and "vendor=Desync Studios" in labels


PUBLIC_DOCS = ("README.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "THIRD-PARTY-NOTICES.md",
               "docs/docker.md", "docs/setup-api.md", "docs/discord-bot.md", "docs/reference.md")


@needs_repo
def test_nothing_calls_marquee_open_source():
    for name in PUBLIC_DOCS + ("deploy/unraid/marquee.xml", "docker-compose.yml", "portainer-stack.yml",
                               ".github/workflows/docker.yml", "Dockerfile"):
        # Saying what it isn't is fine ("source-available, not open source"); calling it that isn't.
        text = (ROOT / name).read_text(encoding="utf-8").lower().replace("not open source", "")
        assert "open source" not in text and "open-source" not in text, name


@needs_repo
def test_public_docs_have_no_placeholders_and_working_links():
    """The GitHub pages people read: no leftover placeholders, no promises 1.0.0 dropped, and every
    local link points at a file in the repo (the README's pictures under docs/img are made apart)."""
    for name in PUBLIC_DOCS:
        text = (ROOT / name).read_text(encoding="utf-8")
        for placeholder in ("[studio contact]", "[owner]", "[N]", "[date]", "ghcr.io/owner", "github.com/owner"):
            assert placeholder not in text, (name, placeholder)
        assert not PRIVATE.search(text), (name, PRIVATE.search(text))
        links = re.findall(r'(?:\]\(|src="|href="|srcset=")([^)"#\s]+)', text)
        for link in links:
            if "://" in link or link.startswith(("mailto:", "#")):
                continue
            target = (ROOT / name).parent / link
            if not target.exists():
                assert link.startswith(("docs/img/", "img/")), (name, link)
    readme = (ROOT / "README.md").read_text(encoding="utf-8").lower()
    for dropped in ("any browser", "add to home screen", "shared marquee bot", "your-server:8099"):
        assert dropped not in readme, dropped
    assert "ghcr.io/desyncstudios/marquee:latest" in readme and "docs/discord-bot.md" in readme
    assert "docs/reference.md" in readme


@needs_repo
def test_issue_forms():
    forms = ROOT / ".github/ISSUE_TEMPLATE"
    config = yaml.safe_load((forms / "config.yml").read_text(encoding="utf-8"))
    assert config["blank_issues_enabled"] is False
    assert any("security/advisories/new" in c["url"] for c in config["contact_links"])
    names = {}
    for f in sorted(forms.glob("*.yml")):
        if f.name == "config.yml":
            continue
        form = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert form["name"] and form["description"] and form["body"], f.name
        ids = [b["id"] for b in form["body"] if b["type"] != "markdown"]
        assert len(ids) == len(set(ids)), f.name
        names[f.name] = {b["id"] for b in form["body"] if (b.get("validations") or {}).get("required")}
    assert set(names) == {"bug_report.yml", "feature_idea.yml", "question.yml"}
    assert names["bug_report.yml"] == {"what-happened", "setup", "marquee-version", "jellyfin-version"}


@needs_repo
def test_entrypoint_is_posix_and_lf():
    raw = (ROOT / "docker/entrypoint.sh").read_bytes()
    assert b"\r" not in raw and raw.startswith(b"#!/bin/sh\n")
    text = raw.decode()
    assert "setpriv --reuid=" in text and 'exec "$@"' in text
    assert "[[" not in text and "function " not in text      # dash, not bash


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("sh") is None, reason="needs a POSIX shell")
@needs_repo
def test_entrypoint_as_a_fixed_user(tmp_path):
    """Started with `user:` (like stack 36) it runs the command as is, or stops with a clear message."""
    if os.geteuid() == 0:
        pytest.skip("runs as a normal user")
    script = str(ROOT / "docker/entrypoint.sh")
    ok = subprocess.run(["sh", script, "echo", "started"], env={**os.environ, "CONFIG_DIR": str(tmp_path)},
                        capture_output=True, text=True)
    assert ok.returncode == 0 and ok.stdout.strip() == "started"
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        bad = subprocess.run(["sh", script, "echo", "started"], env={**os.environ, "CONFIG_DIR": str(ro)},
                             capture_output=True, text=True)
    finally:
        ro.chmod(0o700)
    assert bad.returncode == 1 and "isn't writable" in bad.stderr and "started" not in bad.stdout


@needs_repo
@pytest.mark.skipif(PRIVATE.pattern == r"(?!x)x", reason="no private word list on this machine")
def test_no_private_words_in_public_files():
    """Code, tests, docs and deploy files that go public name no private server value.
    (A server's own copy in deploy/ is left out: keep it out of the public repo.)"""
    roots = ["app", "tests", "docs", "tools", "docker", ".github", "deploy/unraid"]
    files = ["Dockerfile", "docker-compose.yml", "portainer-stack.yml", ".env.example", ".dockerignore"]
    seen = []
    for r in roots:
        for p in (ROOT / r).rglob("*"):
            if p.is_file() and p.suffix in {".py", ".js", ".css", ".html", ".md", ".yml", ".yaml", ".xml", ".sh",
                                             ".txt", ".json", ".webmanifest", ".svg"} and "__pycache__" not in p.parts:
                seen.append(p)
    seen += [ROOT / f for f in files if (ROOT / f).exists()]
    hits = []
    for p in seen:
        m = PRIVATE.search(p.read_text(encoding="utf-8", errors="replace"))
        if m:
            hits.append(f"{p.relative_to(ROOT)}: {m.group(0)}")
    assert not hits, hits
