"""Versioned SQLite/SQLCipher schema migrations for NOVA M2."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

DEFAULT_SYSTEM_PROMPT = (
    "You are NOVA, a calm, accurate local-first desktop AI assistant. "
    "Answer clearly and concisely. Do not claim to have executed desktop tools or external actions."
)

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "001_initial_m2",
        [
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                model TEXT NOT NULL,
                provider TEXT NOT NULL,
                thinking_enabled INTEGER NOT NULL DEFAULT 0
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('system', 'user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('streaming', 'completed', 'cancelled', 'failed', 'incomplete')),
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                total_duration_ms REAL,
                model TEXT,
                error_message TEXT
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
            ON messages(conversation_id, created_at);
            """,
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                message_id UNINDEXED,
                conversation_id UNINDEXED,
                content
            );
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_messages_ai AFTER INSERT ON messages BEGIN
                INSERT INTO messages_fts(message_id, conversation_id, content)
                VALUES (new.id, new.conversation_id, new.content);
            END;
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_messages_au AFTER UPDATE OF content ON messages BEGIN
                DELETE FROM messages_fts WHERE message_id = old.id;
                INSERT INTO messages_fts(message_id, conversation_id, content)
                VALUES (new.id, new.conversation_id, new.content);
            END;
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_messages_ad AFTER DELETE ON messages BEGIN
                DELETE FROM messages_fts WHERE message_id = old.id;
            END;
            """,
            """
            CREATE TABLE IF NOT EXISTS conversation_settings (
                conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
                thinking_enabled INTEGER,
                context_length INTEGER,
                temperature REAL,
                system_prompt TEXT
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS model_preferences (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                host TEXT NOT NULL,
                context_length INTEGER NOT NULL,
                keep_alive TEXT NOT NULL,
                temperature REAL NOT NULL,
                thinking_enabled INTEGER NOT NULL,
                system_prompt TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """,
        ],
    ),
]


def apply_migrations(conn: Any) -> list[int]:
    """Apply pending SQLCipher schema migrations safely inside transactions."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );
        """
    )
    rows = conn.execute("SELECT version FROM schema_migrations;").fetchall()
    applied = {int(row[0]) for row in rows}
    newly_applied: list[int] = []

    for version, name, statements in MIGRATIONS:
        if version in applied:
            continue
        with conn:
            for stmt in statements:
                conn.execute(stmt)
            if version == 1:
                now = datetime.now(timezone.utc).isoformat()
                default_host = os.getenv("NOVA_OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
                default_model = os.getenv("NOVA_OLLAMA_MODEL", "qwen3.5:9b")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO model_preferences (
                        id, provider, model, host, context_length, keep_alive,
                        temperature, thinking_enabled, system_prompt, updated_at
                    ) VALUES (1, 'ollama', ?, ?, 4096, '2m', 0.7, 0, ?, ?);
                    """,
                    (default_model, default_host, DEFAULT_SYSTEM_PROMPT, now),
                )
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?);",
                (version, name, datetime.now(timezone.utc).isoformat()),
            )
        newly_applied.append(version)

    return newly_applied
