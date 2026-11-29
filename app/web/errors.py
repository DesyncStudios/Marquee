"""One error shape for the setup, device and Discord-settings calls.

Every refusal is ``{"ok": false, "code": "...", "error": "<one plain sentence>",
"detail": "<the same sentence>"}`` with a fitting HTTP status. ``error`` is what
the desktop app shows; ``detail`` is what the console's own fetch helper reads.
"""
from __future__ import annotations

import functools

from fastapi.responses import JSONResponse


class Problem(Exception):
    def __init__(self, message: str, code: str = "invalid", status: int = 400) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status

    def response(self) -> JSONResponse:
        return JSONResponse({"ok": False, "code": self.code, "error": self.message, "detail": self.message},
                            status_code=self.status)


def answers(fn):
    """Route decorator: a raised Problem becomes its JSON answer."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except Problem as p:
            return p.response()
    return wrapper
