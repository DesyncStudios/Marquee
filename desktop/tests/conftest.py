"""Every desktop test runs against a throwaway Marquee data folder, never the real one.

marquee_desktop reads %LOCALAPPDATA%\\Marquee when it's imported. The test modules used
``os.environ.setdefault("LOCALAPPDATA", <temp>)``, which does nothing on Windows (the variable
is always set), so the tests wrote this PC's real desktop.json (2026-11-29: the user's saved
server and its key were replaced by test values). Now:
- LOCALAPPDATA points at a temp folder before any test module here is imported;
- each test gets its own data folder (marquee_desktop.DATA / PREFS_FILE patched);
- a tripwire fails the run if the real desktop.json changes while the tests run.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

_REAL_LOCALAPPDATA = os.environ.get("LOCALAPPDATA") or ""
_REAL_PREFS = Path(_REAL_LOCALAPPDATA) / "Marquee" / "desktop.json" if _REAL_LOCALAPPDATA else None
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="marquee-test-")   # before marquee_desktop is imported


def _stamp(path: Path | None):
    try:
        st = path.stat()
        return st.st_mtime_ns, st.st_size
    except (OSError, AttributeError):
        return None


@pytest.fixture(autouse=True)
def _throwaway_data(monkeypatch, tmp_path):
    md = sys.modules.get("marquee_desktop")
    if md is not None:
        data = tmp_path / "MarqueeData"
        monkeypatch.setattr(md, "DATA", data)
        monkeypatch.setattr(md, "PREFS_FILE", data / "desktop.json")
        if hasattr(md, "LOG_DIR"):
            monkeypatch.setattr(md, "LOG_DIR", data / "logs")
    yield


@pytest.fixture(autouse=True, scope="session")
def _real_settings_untouched():
    before = _stamp(_REAL_PREFS)
    yield
    after = _stamp(_REAL_PREFS)
    # Marquee itself may be running and save its own settings meanwhile; a test never may.
    running = os.system('tasklist /FI "IMAGENAME eq Marquee.exe" 2>NUL | find /I "Marquee.exe" >NUL') == 0
    if before != after and not running:
        pytest.fail(f"The tests changed the real {_REAL_PREFS}: they must only use a throwaway data folder.")
