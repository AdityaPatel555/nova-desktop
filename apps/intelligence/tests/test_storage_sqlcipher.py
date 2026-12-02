"""Tests for SQLCipher encrypted storage, Windows DPAPI key protection, migrations, and FTS5."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import sqlcipher3

from nova.storage.database import EncryptedDatabase
from nova.storage.keyring_dpapi import EncryptionKeyError, WindowsDpapiProtector
from nova.storage.repository import ConversationNotFoundError, NovaRepository


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI is Windows-only")
def test_dpapi_roundtrip_and_fail_closed_when_key_missing(tmp_path: Path) -> None:
    db_path = tmp_path / "nova.db"
    key_file = tmp_path / "nova.key.dpapi"

    db = EncryptedDatabase(db_path=db_path, key_file=key_file, protector=WindowsDpapiProtector())
    db.open()
    repo = NovaRepository(db)
    conv = repo.create_conversation(title="Secret Project Alpha")
    repo.create_turn_messages(
        conversation_id=conv.id,
        user_content="Classified secret phrase xyzzy_9911",
        model="qwen3.5:9b",
    )
    db.close()

    # Raw bytes on disk must NEVER be plaintext SQLite or contain raw conversation text.
    raw_bytes = db_path.read_bytes()
    assert not raw_bytes.startswith(b"SQLite format 3")
    assert b"Classified secret phrase xyzzy_9911" not in raw_bytes

    wal_path = tmp_path / "nova.db-wal"
    if wal_path.exists():
        assert b"Classified secret phrase xyzzy_9911" not in wal_path.read_bytes()

    # Reopening with DPAPI key works cleanly.
    db2 = EncryptedDatabase(db_path=db_path, key_file=key_file, protector=WindowsDpapiProtector())
    db2.open()
    repo2 = NovaRepository(db2)
    detail, msgs = repo2.get_conversation(conv.id)
    assert detail.title == "Secret Project Alpha"
    assert msgs[0].content == "Classified secret phrase xyzzy_9911"
    db2.close()

    # Wrong key fails closed without corrupting data.
    wrong_key = "0" * 64
    db_wrong = EncryptedDatabase(db_path=db_path, key_hex_override=wrong_key)
    with pytest.raises(EncryptionKeyError):
        db_wrong.open()

    # Missing key file while DB exists must fail closed and NOT overwrite existing DB.
    key_file.unlink()
    db_missing = EncryptedDatabase(db_path=db_path, key_file=key_file, protector=WindowsDpapiProtector())
    with pytest.raises(EncryptionKeyError):
        db_missing.open()
    assert db_path.read_bytes() == raw_bytes


def test_sqlcipher_migrations_crud_fts5_backup_and_interrupted_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    key_hex = "a1b2c3d4" * 8

    db = EncryptedDatabase(db_path=db_path, key_hex_override=key_hex)
    db.open()
    repo = NovaRepository(db)

    # Default seeded settings match M2 baseline
    settings = repo.get_model_settings()
    assert settings.model == "qwen3.5:9b"
    assert settings.context_length == 4096
    assert settings.temperature == 0.7
    assert settings.thinking_enabled is False

    updated = repo.update_model_settings({"thinking_enabled": True, "context_length": 8192})
    assert updated.thinking_enabled is True
    assert updated.context_length == 8192

    # Auto-titling and conversation lifecycle
    conv = repo.create_conversation()
    user_msg, asst_msg = repo.create_turn_messages(
        conversation_id=conv.id,
        user_content="Explain how SQLCipher protects data at rest",
        model="qwen3.5:9b",
    )
    assert user_msg.status == "completed"
    assert asst_msg.status == "streaming"

    # FTS5 search finds encrypted message content
    hits = repo.list_conversations(search="SQLCipher")
    assert len(hits) == 1
    assert hits[0].id == conv.id

    # Mark interrupted streams on restart
    recovered = repo.mark_interrupted_streams()
    assert recovered == 1
    _, msgs_after = repo.get_conversation(conv.id)
    assert msgs_after[1].status == "incomplete"

    # Rename and encrypted backup
    renamed = repo.rename_conversation(conv.id, "Encryption Notes")
    assert renamed.title == "Encryption Notes"

    backup_path = tmp_path / "backup.db"
    db.create_encrypted_backup(backup_path)
    assert not backup_path.read_bytes().startswith(b"SQLite format 3")

    # Backup opens with same key and fails without key
    conn_bad = sqlcipher3.connect(str(backup_path))
    with pytest.raises(sqlcipher3.DatabaseError):
        conn_bad.execute("SELECT count(*) FROM conversations;").fetchall()
    conn_bad.close()

    db_backup = EncryptedDatabase(db_path=backup_path, key_hex_override=key_hex)
    db_backup.open()
    b_detail, b_msgs = NovaRepository(db_backup).get_conversation(conv.id)
    assert b_detail.title == "Encryption Notes"
    assert len(b_msgs) == 2
    db_backup.close()

    # Delete cascades cleanly
    assert repo.delete_conversation(conv.id) is True
    with pytest.raises(ConversationNotFoundError):
        repo.get_conversation(conv.id)

    db.close()
