"""The licence texts that travel with the Windows app (used by marquee.spec at build time).

The Docker image keeps each package's licence in its ``*.dist-info`` folder; the PyInstaller
build doesn't. So the build copies, for every Python distribution it really bundles, the
licence, copying and notice files from that distribution's metadata into
``_internal\\licenses\\<distribution>\\``, plus Python's own ``LICENSE.txt`` (which carries the
notices for the OpenSSL, libffi, SQLite and other parts of the Windows build of Python).
About → "Notices and licence texts" opens that folder.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

LICENCE_NAME = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors|copyright)([._-].*)?$")


def _dist_name(dist) -> str:
    name = dist.metadata.get("Name") or "unknown"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name)


def licence_files(module_names: set[str]) -> list[tuple[str, str]]:
    """``(source file, destination path)`` pairs for the licences of the distributions that
    provide ``module_names`` (top-level import names), and Python's own licence."""
    from importlib.metadata import distribution, packages_distributions

    owners = packages_distributions()
    names = sorted({d for m in module_names for d in owners.get(m, [])})
    out: list[tuple[str, str]] = []
    for name in names:
        try:
            dist = distribution(name)
        except Exception:  # noqa: BLE001
            continue
        folder = _dist_name(dist)
        seen = set()
        for f in dist.files or []:
            parts = Path(str(f)).parts
            if not any(p.endswith(".dist-info") for p in parts[:-1]) or not LICENCE_NAME.match(parts[-1]):
                continue
            src = Path(dist.locate_file(f))
            if not src.is_file():
                continue
            # Inside the dist-info (licenses/LICENSE, LICENSE): keep a flat, unique name.
            inside = parts[[i for i, p in enumerate(parts) if p.endswith(".dist-info")][0] + 1:]
            dest_name = "_".join(inside)
            if dest_name in seen:
                continue
            seen.add(dest_name)
            out.append((str(src), f"licenses/{folder}/{dest_name}"))
    py_licence = Path(sys.base_prefix) / "LICENSE.txt"
    if py_licence.is_file():
        out.append((str(py_licence), "licenses/Python/LICENSE.txt"))
    return out


def bundled_modules(analysis) -> set[str]:
    """Top-level import names in a PyInstaller Analysis: its pure modules and extension modules."""
    names = {entry[0].split(".")[0] for entry in analysis.pure}
    for entry in analysis.binaries:
        dest = str(entry[0]).replace("\\", "/")
        if dest.endswith((".pyd", ".so")):
            names.add(dest.split("/")[0].split(".")[0])
    # Packages collected as source files (module_collection_mode "py", like pystray) leave
    # analysis.pure for analysis.datas.
    for entry in getattr(analysis, "datas", []):
        dest = str(entry[0]).replace("\\", "/")
        if dest.endswith((".py", ".pyc")) and "/" in dest:
            names.add(dest.split("/")[0])
    return names
