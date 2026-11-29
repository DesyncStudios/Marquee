"""In-memory ring buffer of recent log records, for the Settings → Logs viewer.

A single :class:`RingHandler` is attached to the root logger at startup; the API
reads the last N records back out. Kept tiny and dependency-free.
"""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timezone

_BUFFER: "deque[dict]" = deque(maxlen=800)


class RingHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            _BUFFER.append({
                "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="seconds"),
                "level": record.levelname,
                "name": record.name,
                "msg": record.getMessage(),
            })
        except Exception:  # never let logging break the app
            pass


def install() -> None:
    root = logging.getLogger()
    if any(isinstance(h, RingHandler) for h in root.handlers):
        return
    h = RingHandler()
    h.setLevel(logging.INFO)
    root.addHandler(h)


def recent(limit: int = 200, level: str | None = None) -> list[dict]:
    items = list(_BUFFER)
    if level and level != "ALL":
        order = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
        floor = order.get(level.upper(), 0)
        items = [r for r in items if order.get(r["level"], 0) >= floor]
    return items[-limit:][::-1]  # newest first
