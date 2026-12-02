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
    (
        2,
        "002_m3_agent_ledger",
        [
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
                objective TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'queued', 'planning', 'awaiting_approval', 'executing',
                    'verifying', 'completed', 'failed', 'cancelled'
                )),
                plan_json TEXT NOT NULL DEFAULT '[]',
                plan_rationale TEXT,
                model TEXT NOT NULL,
                provider TEXT NOT NULL,
                max_steps INTEGER NOT NULL,
                max_tool_calls INTEGER NOT NULL,
                max_runtime_sec REAL NOT NULL,
                step_count INTEGER NOT NULL DEFAULT 0,
                tool_call_count INTEGER NOT NULL DEFAULT 0,
                approval_required_count INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                updated_at TEXT NOT NULL,
                summary TEXT,
                verification_status TEXT,
                verification_summary TEXT,
                error_code TEXT,
                error_message TEXT
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_tasks_started_at
            ON tasks(started_at DESC);
            """,
            """
            CREATE TABLE IF NOT EXISTS task_steps (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                step_index INTEGER NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'pending', 'in_progress', 'awaiting_approval',
                    'completed', 'failed', 'cancelled', 'skipped'
                )),
                detail TEXT,
                started_at TEXT,
                completed_at TEXT
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_task_steps_task
            ON task_steps(task_id, step_index);
            """,
            """
            CREATE TABLE IF NOT EXISTS tool_invocations (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                step_index INTEGER NOT NULL,
                tool_name TEXT NOT NULL,
                sanitized_args_json TEXT NOT NULL,
                category TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                reversible INTEGER NOT NULL,
                permission_decision TEXT NOT NULL CHECK(permission_decision IN (
                    'allow', 'deny', 'approved_by_user', 'rejected_by_user', 'pending'
                )),
                decision_reason TEXT,
                approved_by TEXT,
                status TEXT NOT NULL CHECK(status IN (
                    'pending', 'awaiting_approval', 'running',
                    'completed', 'denied', 'failed', 'cancelled'
                )),
                result_summary TEXT,
                output_hash TEXT,
                error_code TEXT,
                error_message TEXT,
                started_at TEXT,
                completed_at TEXT,
                duration_ms REAL
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_tool_invocations_task
            ON tool_invocations(task_id, step_index, started_at);
            """,
            """
            CREATE TABLE IF NOT EXISTS approval_requests (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                invocation_id TEXT NOT NULL REFERENCES tool_invocations(id) ON DELETE CASCADE,
                tool_name TEXT NOT NULL,
                target_resource TEXT NOT NULL,
                reason TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                reversible INTEGER NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'cancelled')),
                decided_by TEXT,
                created_at TEXT NOT NULL,
                decided_at TEXT
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_approval_requests_task
            ON approval_requests(task_id, created_at);
            """,
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_audit_events_task
            ON audit_events(task_id, created_at);
            """,
        ],
    ),
    (
        3,
        "003_m4_voice_preferences",
        [
            """
            CREATE TABLE IF NOT EXISTS voice_preferences (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                voice_enabled INTEGER NOT NULL DEFAULT 1,
                microphone_enabled INTEGER NOT NULL DEFAULT 0,
                input_device_id TEXT,
                input_device_name TEXT,
                output_device_id TEXT,
                output_device_name TEXT,
                stt_model TEXT NOT NULL DEFAULT 'small.en',
                stt_language TEXT NOT NULL DEFAULT 'en',
                tts_voice TEXT NOT NULL DEFAULT 'af_heart',
                tts_speed REAL NOT NULL DEFAULT 1.0,
                auto_speak_responses INTEGER NOT NULL DEFAULT 1,
                wake_word_enabled INTEGER NOT NULL DEFAULT 0,
                wake_word_model_path TEXT,
                vad_silence_ms INTEGER NOT NULL DEFAULT 900,
                max_record_sec INTEGER NOT NULL DEFAULT 25,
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
            if version == 3:
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """
                    INSERT OR IGNORE INTO voice_preferences (
                        id, voice_enabled, microphone_enabled, stt_model, stt_language,
                        tts_voice, tts_speed, auto_speak_responses, wake_word_enabled,
                        vad_silence_ms, max_record_sec, updated_at
                    ) VALUES (1, 1, 0, 'small.en', 'en', 'af_heart', 1.0, 1, 0, 900, 25, ?);
                    """,
                    (now,),
                )
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?);",
                (version, name, datetime.now(timezone.utc).isoformat()),
            )
        newly_applied.append(version)

    return newly_applied
