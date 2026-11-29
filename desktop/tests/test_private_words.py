"""desktop/ goes public with the repo: no private server, bot or personal value in it.

The words live in a file kept OUTSIDE the repo (MARQUEE_PRIVATE_WORDS, or
~/.marquee-private-words.txt), the same list tests/test_deploy_files.py uses,
so the list itself is never published. Without that file this check does nothing.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "build", "__pycache__"}     # local environment and build scratch, never published
SUFFIXES = {".py", ".js", ".css", ".html", ".md", ".txt", ".json", ".svg", ".iss", ".ps1", ".spec"}


def _private_words() -> re.Pattern:
    path = Path(os.environ.get("MARQUEE_PRIVATE_WORDS") or Path.home() / ".marquee-private-words.txt")
    try:
        words = [w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip()]
    except OSError:
        words = []
    return re.compile("|".join(re.escape(w) for w in words), re.I) if words else re.compile(r"(?!x)x")


def test_no_private_words_in_desktop_files():
    private = _private_words()
    hits = []
    for p in DESKTOP.rglob("*"):
        rel = p.relative_to(DESKTOP)
        if not p.is_file() or p.suffix not in SUFFIXES or SKIP_DIRS.intersection(rel.parts):
            continue
        if private.search(p.read_text(encoding="utf-8", errors="replace")):
            hits.append(str(rel))
    assert not hits, f"private words in: {hits}"
