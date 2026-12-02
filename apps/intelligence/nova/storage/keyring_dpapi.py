"""OS-backed key protection (Windows DPAPI) with fail-closed semantics."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import secrets
import sys
from pathlib import Path
from typing import Protocol


class EncryptionKeyError(Exception):
    """Raised when the database encryption key cannot be read, decrypted, or created safely."""


class KeyProtector(Protocol):
    """Platform interface for encrypting/decrypting the database master key."""

    def protect(self, raw_bytes: bytes) -> bytes: ...
    def unprotect(self, protected_bytes: bytes) -> bytes: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class WindowsDpapiProtector:
    """Protects key material with the current Windows user's DPAPI credentials."""

    def protect(self, raw_bytes: bytes) -> bytes:
        if sys.platform != "win32":
            raise EncryptionKeyError("Windows DPAPI is only available on Windows.")
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32

        in_buf = (ctypes.c_ubyte * len(raw_bytes)).from_buffer_copy(raw_bytes)
        in_blob = _DataBlob(len(raw_bytes), in_buf)
        out_blob = _DataBlob()

        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "NOVA SQLCipher Master Key",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.GetLastError()
            raise EncryptionKeyError(f"CryptProtectData failed with Win32 error {err}.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)

    def unprotect(self, protected_bytes: bytes) -> bytes:
        if sys.platform != "win32":
            raise EncryptionKeyError("Windows DPAPI is only available on Windows.")
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32

        in_buf = (ctypes.c_ubyte * len(protected_bytes)).from_buffer_copy(protected_bytes)
        in_blob = _DataBlob(len(protected_bytes), in_buf)
        out_blob = _DataBlob()

        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        )
        if not ok:
            err = ctypes.GetLastError()
            raise EncryptionKeyError(f"CryptUnprotectData failed with Win32 error {err}.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)


def resolve_default_data_dir() -> Path:
    """Resolve user data directory outside any Git repository."""
    override = os.getenv("NOVA_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        local_app_data = os.getenv("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return base / "NOVA" / "data"
    xdg = os.getenv("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "nova"


def load_or_create_master_key_hex(
    *,
    db_path: Path,
    key_file: Path,
    protector: KeyProtector | None = None,
) -> str:
    """Load and decrypt existing DPAPI key, or create one only for a fresh database.

    Never overwrites an existing database's missing or corrupt key.
    """
    env_override = os.getenv("NOVA_DB_KEY_OVERRIDE")
    if env_override:
        if len(env_override) != 64:
            raise EncryptionKeyError("NOVA_DB_KEY_OVERRIDE must be a 64-character hex key.")
        return env_override

    active_protector = protector or WindowsDpapiProtector()

    if key_file.exists():
        protected_blob = key_file.read_bytes()
        if not protected_blob:
            raise EncryptionKeyError(f"Key file '{key_file}' is empty.")
        raw_key = active_protector.unprotect(protected_blob)
        if len(raw_key) != 32:
            raise EncryptionKeyError(
                f"Decrypted master key has unexpected length ({len(raw_key)} bytes; expected 32)."
            )
        return raw_key.hex()

    # Fail closed if an encrypted database already exists without its key file.
    if db_path.exists() and db_path.stat().st_size > 0:
        raise EncryptionKeyError(
            f"Database '{db_path}' exists but key file '{key_file}' is missing. "
            "Refusing to overwrite or discard existing encrypted data."
        )

    key_file.parent.mkdir(parents=True, exist_ok=True)
    raw_key = secrets.token_bytes(32)
    protected_blob = active_protector.protect(raw_key)
    tmp_path = key_file.with_suffix(".tmp")
    tmp_path.write_bytes(protected_blob)
    os.replace(tmp_path, key_file)
    return raw_key.hex()
