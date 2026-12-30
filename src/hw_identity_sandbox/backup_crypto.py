"""Optional backup encryption with Windows DPAPI (CryptProtectData).

Windows Data Protection API is an operating-system cryptographic service. It
derives and protects the key in the current user's security context, so no
password or separate key file is stored next to the backups. Backups encrypted
on one Windows account cannot be decrypted by another account or computer.

On non-Windows systems, or if DPAPI fails, encryption is unavailable and the
cleaner/store reject encrypted backups with a clear error instead of writing
unprotected data.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import os

from .errors import SandboxError

MAGIC = b"HWIS-ENC1\n"
_ENTROPY = b"HWIS-backup-encryption-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class BackupCryptoError(SandboxError):
    """Backup encryption or decryption failed."""


def is_encrypted(data: bytes) -> bool:
    return data.startswith(MAGIC)


def encryption_available() -> bool:
    """Return True when Windows DPAPI can be used on this host."""
    if os.name != "nt":
        return False
    try:
        ctypes.WinDLL("crypt32", use_last_error=True)
        ctypes.WinDLL("kernel32", use_last_error=True)
        return True
    except (AttributeError, OSError):
        return False


if os.name == "nt":
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _call_dpapi(data: bytes, *, protect: bool) -> bytes:
        if not data:
            raise BackupCryptoError("Cannot encrypt or decrypt empty backup data.")
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        buffer = ctypes.create_string_buffer(data, len(data))
        entropy_buffer = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
        input_blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        entropy_blob = _DataBlob(len(_ENTROPY), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
        output_blob = _DataBlob()
        if protect:
            function = crypt32.CryptProtectData
            function.argtypes = [
                ctypes.POINTER(_DataBlob),
                wintypes.LPCWSTR,
                ctypes.POINTER(_DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            function.restype = wintypes.BOOL
            ok = function(
                ctypes.byref(input_blob),
                "Hardware Identity Sandbox backup",
                ctypes.byref(entropy_blob),
                None,
                None,
                _CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        else:
            function = crypt32.CryptUnprotectData
            function.argtypes = [
                ctypes.POINTER(_DataBlob),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(_DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            function.restype = wintypes.BOOL
            ok = function(
                ctypes.byref(input_blob),
                None,
                ctypes.byref(entropy_blob),
                None,
                None,
                _CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        if not ok:
            error_code = ctypes.get_last_error()
            action = "encrypt" if protect else "decrypt"
            raise BackupCryptoError(
                f"Windows DPAPI could not {action} the backup data (error {error_code}). "
                "Encrypted backups can only be opened by the same Windows user on the same computer."
            )
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            if output_blob.pbData:
                kernel32.LocalFree(output_blob.pbData)
else:  # pragma: no cover - the app targets Windows

    def _call_dpapi(data: bytes, *, protect: bool) -> bytes:
        raise BackupCryptoError("Backup encryption needs Windows DPAPI. It is not available on this system.")


def protect_bytes(data: bytes) -> bytes:
    """Encrypt bytes with DPAPI and return an ASCII-armoured payload."""
    if not encryption_available():
        raise BackupCryptoError("Backup encryption needs Windows DPAPI. It is not available on this system.")
    protected = _call_dpapi(data, protect=True)
    return MAGIC + base64.b64encode(protected)


def unprotect_bytes(payload: bytes) -> bytes:
    """Decrypt an armoured DPAPI payload. Raises BackupCryptoError on any problem."""
    if not is_encrypted(payload):
        raise BackupCryptoError("The backup file is not encrypted.")
    if not encryption_available():
        raise BackupCryptoError("This backup is encrypted and needs Windows DPAPI to open.")
    try:
        raw = base64.b64decode(payload[len(MAGIC) :], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupCryptoError("The encrypted backup data is damaged.") from exc
    return _call_dpapi(raw, protect=False)


__all__ = [
    "BackupCryptoError",
    "MAGIC",
    "encryption_available",
    "is_encrypted",
    "protect_bytes",
    "unprotect_bytes",
]
