"""Backup encryption: Windows DPAPI (local) and passphrase AES-256-GCM (portable).

Two on-disk payload formats are supported:

* ``HWIS-ENC1`` - Windows Data Protection API (``CryptProtectData``). The
  operating system derives and protects the key in the current user's security
  context, so no password or key file is stored next to the backups. Backups
  encrypted this way can only be opened by the same Windows user on the same
  computer.
* ``HWIS-ENC2`` - passphrase encryption for portable backups. A random salt and
  scrypt derive a 256-bit key from the passphrase; AES-256-GCM provides
  authenticated encryption. The passphrase is never stored. The header with the
  key-derivation parameters is authenticated as associated data, so changing
  any parameter makes decryption fail.

On non-Windows systems, or if DPAPI fails, DPAPI encryption is unavailable and
the cleaner/store reject encrypted backups with a clear error instead of writing
unprotected data. Passphrase encryption needs the ``cryptography`` package; if
it is missing, creation fails closed with a clear error.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import json
import os
import secrets

from .errors import SandboxError

MAGIC = b"HWIS-ENC1\n"
PASSPHRASE_MAGIC = b"HWIS-ENC2\n"
_ENTROPY = b"HWIS-backup-encryption-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

# scrypt parameters for new passphrase payloads. 32 MiB of memory and roughly
# 50-100 ms on a desktop CPU: strong against guessing, still usable in the UI.
_SCRYPT_N = 1 << 15
_SCRYPT_R = 8
_SCRYPT_P = 1
_SALT_BYTES = 16
_NONCE_BYTES = 12
_MIN_PASSPHRASE_LENGTH = 8
_MAX_PAYLOAD_BYTES = 2 * 1024 * 1024 * 1024


class BackupCryptoError(SandboxError):
    """Backup encryption or decryption failed."""


def is_encrypted(data: bytes) -> bool:
    """True when *data* is a Windows DPAPI payload."""
    return data.startswith(MAGIC)


def is_passphrase_encrypted(data: bytes) -> bool:
    """True when *data* is a passphrase-encrypted payload."""
    return data.startswith(PASSPHRASE_MAGIC)


def encryption_kind(data: bytes) -> str:
    """Return ``dpapi``, ``passphrase`` or ``none`` for a payload."""
    if is_encrypted(data):
        return "dpapi"
    if is_passphrase_encrypted(data):
        return "passphrase"
    return "none"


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


def passphrase_encryption_available() -> bool:
    """Return True when the AES-256-GCM/scrypt backend can be imported."""
    try:
        from cryptography.exceptions import InvalidTag  # noqa: F401
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt  # noqa: F401
    except Exception:
        return False
    return True


def validate_passphrase_for_creation(passphrase: object) -> str:
    """Validate a new backup passphrase. Raises BackupCryptoError with a clear message."""
    if not isinstance(passphrase, str):
        raise BackupCryptoError("The backup passphrase must be text.")
    if len(passphrase) < _MIN_PASSPHRASE_LENGTH:
        raise BackupCryptoError(
            f"The backup passphrase needs at least {_MIN_PASSPHRASE_LENGTH} characters. "
            "No files were changed."
        )
    if len(passphrase) > 1024:
        raise BackupCryptoError("The backup passphrase is too long. Use at most 1024 characters.")
    return passphrase


def _require_passphrase_string(passphrase: object) -> str:
    if not isinstance(passphrase, str) or not passphrase:
        raise BackupCryptoError("Enter the backup passphrase. No files were changed.")
    if len(passphrase) > 1024:
        raise BackupCryptoError("The backup passphrase is too long. Use at most 1024 characters.")
    return passphrase


def _passphrase_imports():
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except Exception as exc:  # pragma: no cover - depends on installation
        raise BackupCryptoError(
            "Passphrase backup encryption needs the 'cryptography' package. "
            "It is not available on this system, so no backup was written."
        ) from exc
    return AESGCM, Scrypt, InvalidTag


def _derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    _aesgcm, Scrypt, _invalid_tag = _passphrase_imports()
    try:
        kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
        return kdf.derive(passphrase.encode("utf-8"))
    except (ValueError, MemoryError) as exc:
        raise BackupCryptoError(f"Could not derive the backup encryption key: {exc}") from exc


def protect_bytes_with_passphrase(data: bytes, passphrase: str) -> bytes:
    """Encrypt *data* with a passphrase and return an ``HWIS-ENC2`` payload."""
    if not data:
        raise BackupCryptoError("Cannot encrypt empty backup data.")
    phrase = validate_passphrase_for_creation(passphrase)
    AESGCM, _Scrypt, _invalid_tag = _passphrase_imports()
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    header = {
        "cipher": "aes-256-gcm",
        "kdf": "scrypt",
        "n": _SCRYPT_N,
        "p": _SCRYPT_P,
        "r": _SCRYPT_R,
        "salt": base64.b64encode(salt).decode("ascii"),
    }
    header_bytes = json.dumps(header, separators=(",", ":"), sort_keys=True).encode("ascii")
    associated = PASSPHRASE_MAGIC + header_bytes
    key = _derive_key(phrase, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    try:
        ciphertext = AESGCM(key).encrypt(nonce, data, associated)
    except Exception as exc:  # pragma: no cover - backend failure
        raise BackupCryptoError(f"Could not encrypt the backup data: {exc}") from exc
    return associated + b"\n" + nonce + ciphertext


def _parse_passphrase_payload(payload: bytes) -> tuple[bytes, bytes, bytes]:
    """Return (header_bytes, salt, nonce, ciphertext) without deriving a key."""
    if not is_passphrase_encrypted(payload):
        raise BackupCryptoError("The backup file is not passphrase-encrypted.")
    rest = payload[len(PASSPHRASE_MAGIC) :]
    newline = rest.find(b"\n")
    if newline <= 0:
        raise BackupCryptoError("The encrypted backup data is damaged.")
    header_bytes = rest[:newline]
    body = rest[newline + 1 :]
    if len(body) < _NONCE_BYTES + 16:
        raise BackupCryptoError("The encrypted backup data is damaged.")
    try:
        header = json.loads(header_bytes.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupCryptoError("The encrypted backup data is damaged.") from exc
    if not isinstance(header, dict):
        raise BackupCryptoError("The encrypted backup data is damaged.")
    expected = {
        "cipher": "aes-256-gcm",
        "kdf": "scrypt",
        "n": _SCRYPT_N,
        "p": _SCRYPT_P,
        "r": _SCRYPT_R,
    }
    for key, value in expected.items():
        if header.get(key) != value:
            raise BackupCryptoError("The encrypted backup data is damaged or uses unsupported settings.")
    try:
        salt_b64 = header.get("salt")
        if not isinstance(salt_b64, str):
            raise ValueError("salt")
        salt = base64.b64decode(salt_b64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise BackupCryptoError("The encrypted backup data is damaged.") from exc
    if len(salt) != _SALT_BYTES:
        raise BackupCryptoError("The encrypted backup data is damaged.")
    nonce = body[:_NONCE_BYTES]
    ciphertext = body[_NONCE_BYTES:]
    return header_bytes, salt, nonce, ciphertext


def unprotect_bytes_with_passphrase(payload: bytes, passphrase: str) -> bytes:
    """Decrypt an ``HWIS-ENC2`` payload. Raises BackupCryptoError on any problem."""
    phrase = _require_passphrase_string(passphrase)
    header_bytes, salt, nonce, ciphertext = _parse_passphrase_payload(payload)
    AESGCM, _Scrypt, InvalidTag = _passphrase_imports()
    associated = PASSPHRASE_MAGIC + header_bytes
    key = _derive_key(phrase, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, associated)
    except InvalidTag as exc:
        raise BackupCryptoError(
            "The passphrase is wrong or the encrypted backup is damaged. The backup was not changed."
        ) from exc
    except Exception as exc:  # pragma: no cover - backend failure
        raise BackupCryptoError(f"Could not decrypt the backup data: {exc}") from exc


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


def backup_encryption_self_test() -> tuple[bool, str]:
    """In-memory round-trip checks used by Diagnostics. Reads and writes no files."""
    if not passphrase_encryption_available():
        return False, "unavailable"
    try:
        phrase = secrets.token_urlsafe(18)
        sample = b"hwis-self-test-" + secrets.token_bytes(16)
        payload = protect_bytes_with_passphrase(sample, phrase)
        if unprotect_bytes_with_passphrase(payload, phrase) != sample:
            return False, "failed"
        try:
            unprotect_bytes_with_passphrase(payload, phrase + "x")
            return False, "failed"
        except BackupCryptoError:
            pass
        try:
            unprotect_bytes_with_passphrase(payload, "")  # type: ignore[arg-type]
            return False, "failed"
        except BackupCryptoError:
            pass
    except BackupCryptoError:
        return False, "failed"
    return True, "ok"


__all__ = [
    "BackupCryptoError",
    "MAGIC",
    "PASSPHRASE_MAGIC",
    "backup_encryption_self_test",
    "encryption_available",
    "encryption_kind",
    "is_encrypted",
    "is_passphrase_encrypted",
    "passphrase_encryption_available",
    "protect_bytes",
    "protect_bytes_with_passphrase",
    "unprotect_bytes",
    "unprotect_bytes_with_passphrase",
    "validate_passphrase_for_creation",
]
