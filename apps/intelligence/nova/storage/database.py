"""Encrypted SQLCipher connection lifecycle and backup manager."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

import sqlcipher3

from nova.storage.keyring_dpapi import (
    EncryptionKeyError,
    KeyProtector,
    load_or_create_master_key_hex,
    resolve_default_data_dir,
)
from nova.storage.migrations import apply_migrations

logger = logging.getLogger("nova.storage")


class DatabaseUnavailableError(Exception):
    """Raised when the encrypted SQLCipher database cannot be opened or queried."""


class EncryptedDatabase:
    """Thread-safe SQLCipher database wrapper with DPAPI key protection."""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        key_file: Path | None = None,
        protector: KeyProtector | None = None,
        key_hex_override: str | None = None,
    ) -> None:
        data_dir = resolve_default_data_dir()
        self.db_path = db_path or (data_dir / "nova.db")
        self.key_file = key_file or (self.db_path.parent / "nova.key.dpapi")
        self._protector = protector
        self._key_hex_override = key_hex_override
        self._lock = threading.RLock()
        self._conn: Any = None
        self._key_hex: str | None = None

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def open(self) -> None:
        """Open and verify the encrypted SQLCipher database and run migrations."""
        with self._lock:
            if self._conn is not None:
                return

            if self._key_hex_override is not None:
                key_hex = self._key_hex_override
            else:
                key_hex = load_or_create_master_key_hex(
                    db_path=self.db_path,
                    key_file=self.key_file,
                    protector=self._protector,
                )

            if len(key_hex) != 64 or any(c not in "0123456789abcdefABCDEF" for c in key_hex):
                raise EncryptionKeyError("Invalid SQLCipher hex key format.")

            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlcipher3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlcipher3.Row
            try:
                # Set raw 256-bit key BEFORE any other database operation.
                conn.execute(f"PRAGMA key = \"x'{key_hex}'\";")
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute("SELECT count(*) FROM sqlite_master;").fetchone()
                conn.execute("PRAGMA journal_mode = WAL;")
                apply_migrations(conn)
            except sqlcipher3.DatabaseError as exc:
                conn.close()
                raise EncryptionKeyError(
                    f"Failed to unlock encrypted database '{self.db_path}': {exc}"
                ) from exc
            except Exception as exc:
                conn.close()
                raise DatabaseUnavailableError(
                    f"Database initialization failed for '{self.db_path}': {exc}"
                ) from exc

            self._conn = conn
            self._key_hex = key_hex
            logger.info("Encrypted SQLCipher database opened at %s", self.db_path)

    def connection(self) -> Any:
        with self._lock:
            if self._conn is None:
                raise DatabaseUnavailableError("Encrypted database is not open.")
            return self._conn

    def create_encrypted_backup(self, backup_path: Path) -> Path:
        """Export an encrypted SQLCipher copy of the live database via sqlcipher_export."""
        with self._lock:
            conn = self.connection()
            if self._key_hex is None:
                raise EncryptionKeyError("Database key is unavailable for backup.")
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            if backup_path.exists():
                backup_path.unlink()
            escaped_path = str(backup_path).replace("'", "''")
            conn.execute(f"ATTACH DATABASE '{escaped_path}' AS nova_backup KEY \"x'{self._key_hex}'\";")
            try:
                conn.execute("SELECT sqlcipher_export('nova_backup');")
            finally:
                conn.execute("DETACH DATABASE nova_backup;")
            return backup_path

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
                self._key_hex = None
