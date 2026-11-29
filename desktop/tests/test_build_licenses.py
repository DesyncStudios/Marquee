"""The licence texts the Windows build bundles (desktop/build_licenses.py, used by marquee.spec)."""
from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build_licenses import bundled_modules, licence_files  # noqa: E402


def test_each_bundled_package_brings_its_licence_and_pythons_own():
    pairs = dict((dest, src) for src, dest in licence_files({"pystray", "httpx", "webview", "PIL", "os"}))
    assert "licenses/pystray/COPYING.LGPL" in pairs and "licenses/pystray/COPYING" in pairs, "pystray is LGPL v3"
    assert any(d.startswith("licenses/httpx/") for d in pairs)
    assert any(d.startswith("licenses/pywebview/") for d in pairs)
    assert any(d.startswith("licenses/pillow/") for d in pairs), "Pillow's licence lists the libraries built into it"
    assert pairs.get("licenses/Python/LICENSE.txt"), "Python's own (OpenSSL, libffi, SQLite in its Windows build)"
    assert all(Path(src).is_file() for src in pairs.values())
    assert not any("/os/" in d for d in pairs), "the standard library has no separate licence here"


def test_bundled_modules_reads_the_analysis():
    fake = types.SimpleNamespace(
        pure=[("httpx", "x", "PYMODULE"), ("httpx._client", "x", "PYMODULE"), ("pystray._win32", "x", "PYMODULE")],
        binaries=[("PIL/_imaging.cp312-win_amd64.pyd", "x", "EXTENSION"), ("python312.dll", "x", "BINARY")],
        datas=[("webview/lib/x.dll", "x", "DATA"), ("bottle_src/__init__.py", "x", "DATA")])
    assert bundled_modules(fake) == {"httpx", "pystray", "PIL", "bottle_src"}, "source-collected packages count too"
