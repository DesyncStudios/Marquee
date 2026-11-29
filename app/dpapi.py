"""Windows DPAPI for secrets Marquee keeps on this PC (the desktop app's "On this PC" mode).

``protect`` and ``unprotect`` use CryptProtectData / CryptUnprotectData in the current Windows
user's scope, so only that user on this PC can read the result. They never show a prompt. The
result is base64 text, safe to keep in marquee.db. Elsewhere (Docker, Linux) ``available()`` is
false and nothing here is called.
"""
from __future__ import annotations

import base64
import ctypes
import sys

ENTROPY = b"Marquee: Discord bot token"   # binds the blob to this use
_UI_FORBIDDEN = 0x1


class DpapiError(Exception):
    """Windows couldn't protect or read the secret (another user's or PC's blob, or damaged)."""


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _crypt(data: bytes, encrypt: bool) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        ebuf = ctypes.create_string_buffer(ENTROPY, len(ENTROPY))
        ent = _Blob(len(ENTROPY), ctypes.cast(ebuf, ctypes.POINTER(ctypes.c_char)))
        out = _Blob()
        crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        if encrypt:
            ok = crypt32.CryptProtectData(ctypes.byref(src), ctypes.c_wchar_p("Marquee"), ctypes.byref(ent),
                                          None, None, _UI_FORBIDDEN, ctypes.byref(out))
        else:
            ok = crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent),
                                            None, None, _UI_FORBIDDEN, ctypes.byref(out))
        if not ok:
            raise DpapiError("Windows couldn't " + ("protect" if encrypt else "read") + " the secret.")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
else:  # pragma: no cover - only Windows has DPAPI
    def _crypt(data: bytes, encrypt: bool) -> bytes:
        raise DpapiError("DPAPI is only on Windows.")


def protect(text: str) -> str:
    """The secret, encrypted for this Windows user, as base64 text."""
    return base64.b64encode(_crypt(text.encode("utf-8"), True)).decode("ascii")


def unprotect(blob: str) -> str:
    """Back to the secret. Raises DpapiError when this user on this PC can't read it."""
    try:
        raw = base64.b64decode(blob.encode("ascii"), validate=True)
    except (ValueError, UnicodeError):
        raise DpapiError("That isn't a protected secret.") from None
    return _crypt(raw, False).decode("utf-8")
