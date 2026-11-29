# PyInstaller spec for Marquee.exe (one file, no console). Built by build.ps1.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
HERE = Path(SPECPATH)

datas = [
    (str(ROOT / "app" / "web" / "static"), "app/web/static"),
    (str(ROOT / "app" / "render" / "fonts"), "app/render/fonts"),
    (str(HERE / "shell"), "desktop/shell"),
    (str(HERE / "marquee.ico"), "desktop"),   # the tray icon's small sizes
]
# Licences that travel with the app (Settings, Updates, About: "Notices and licence texts"):
# the project's third-party notices here; every bundled package's licence files and Python's
# own are added after the Analysis below (build_licenses.py).
for _f in ("LICENSE", "THIRD-PARTY-NOTICES.md"):   # Marquee's own licence, and the notices
    if (ROOT / _f).exists():
        datas.append((str(ROOT / _f), "licenses"))
datas += collect_data_files("tzdata")    # time zones (Windows has no database of its own)
datas += collect_data_files("webview")   # WebView2 loader and the pywebview JS bridge
datas += collect_data_files("discord")   # discord.py ships a few data files

hiddenimports = (
    collect_submodules("app")            # Marquee imports parts of itself lazily
    + collect_submodules("uvicorn")      # uvicorn picks its protocols by name at runtime
    + collect_submodules("tzdata")
    + ["remote_access", "updates", "servers", "tzlocal", "pystray._win32", "aiosqlite", "python_multipart", "multipart", "clr", "webview.platforms.winforms",
       "webview.platforms.edgechromium"]
)

a = Analysis(
    [str(HERE / "marquee_desktop.py")],
    pathex=[str(ROOT), str(HERE)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "_tkinter", "pytest", "_pytest", "anyio.pytest_plugin", "IPython", "matplotlib", "numpy",
              "webview.platforms.cef", "webview.platforms.gtk", "webview.platforms.qt", "webview.platforms.cocoa",
              "webview.platforms.android"],
    noarchive=False,
    # pystray is LGPL v3: it ships as plain .py files in _internal\pystray (not inside the
    # archive), so anyone can swap in their own build of it.
    module_collection_mode={"pystray": "py"},
)
import sys as _sys

_sys.path.insert(0, str(HERE))
from build_licenses import bundled_modules, licence_files  # noqa: E402

a.datas += [(dest, src, "DATA") for src, dest in licence_files(bundled_modules(a))]
pyz = PYZ(a.pure)
common = dict(icon=str(HERE / "marquee.ico"), version=str(HERE / "version_info.txt"), console=False,
              debug=False, strip=False,
              upx=False)  # UPX-packed exes are flagged by antivirus far more often

# 1. The installed app: a folder (dist\Marquee\Marquee.exe + _internal). Starts
#    faster than the one-file build because nothing is unpacked at each launch.
#    The installer (marquee.iss) packs this folder.
exe_dir = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Marquee", **common)
COLLECT(exe_dir, a.binaries, a.datas, name="Marquee", strip=False, upx=False)

# 2. The portable app: one file to run without installing (dist\Marquee-Portable.exe).
EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Marquee-Portable", runtime_tmpdir=None,
    bootloader_ignore_signals=False, **common)
