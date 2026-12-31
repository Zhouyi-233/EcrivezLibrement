"""Windows DPAPI (CryptProtectData) secret encryption for at-rest API keys.

Zero third-party dependencies: binds encrypted blobs to the current Windows user
account so API keys are never stored in plaintext inside config.json.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import sys

DPAPI_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _win32_protect(raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "EcrivezLibrement API Key",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(blob_out.pbData)


def _win32_unprotect(cipher: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    buf = ctypes.create_string_buffer(cipher, len(cipher))
    blob_in = _DATA_BLOB(len(cipher), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(blob_out.pbData)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a non-empty secret with Windows DPAPI, returning 'dpapi:<base64>'."""
    secret = (plaintext or "").strip()
    if not secret:
        return ""
    if secret.startswith(DPAPI_PREFIX):
        return secret
    if sys.platform != "win32":
        return secret
    protected = _win32_protect(secret.encode("utf-8"))
    return DPAPI_PREFIX + base64.b64encode(protected).decode("ascii")


def decrypt_secret(stored: str) -> str:
    """Decrypt a DPAPI-protected secret; passes legacy plaintext through safely."""
    value = (stored or "").strip()
    if not value:
        return ""
    if not value.startswith(DPAPI_PREFIX):
        # Legacy plaintext config: still readable and will auto-upgrade on next save
        return value
    if sys.platform != "win32":
        return ""
    b64_part = value[len(DPAPI_PREFIX) :]
    try:
        cipher = base64.b64decode(b64_part.encode("ascii"), validate=True)
        return _win32_unprotect(cipher).decode("utf-8")
    except Exception:
        # Different Windows user/machine or corrupted blob -> fail safe to empty string
        return ""
