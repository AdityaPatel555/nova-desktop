"""Conversation, message, and model settings repository over SQLCipher."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from nova.ipc.protocol import (
    ConversationDetail,
    ConversationSummary,
    MessageRecord,
    ModelSettings,
    VoicePreferences,
)
from nova.storage.database import EncryptedDatabase


class ConversationNotFoundError(Exception):
    """Raised when a conversation ID does not exist."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _auto_title(content: str) -> str:
    cleaned = " ".join(content.strip().split())
    if len(cleaned) <= 48:
        return cleaned or "New conversation"
    return cleaned[:45].rstrip() + "..."


class NovaRepository:
    """Data-access repository for encrypted conversations, messages, and settings."""

    def __init__(self, db: EncryptedDatabase) -> None:
        self._db = db

    def mark_interrupted_streams(self) -> int:
        """Mark any leftover 'streaming' messages from a prior unclean exit as 'incomplete'."""
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                cur = conn.execute(
                    """
                    UPDATE messages
                    SET status = 'incomplete',
                        error_message = COALESCE(error_message, 'Stream interrupted by previous application exit.')
                    WHERE status = 'streaming';
                    """
                )
                return int(cur.rowcount or 0)

    def get_model_settings(self) -> ModelSettings:
        with self._db.lock:
            conn = self._db.connection()
            row = conn.execute(
                """
                SELECT provider, model, host, context_length, keep_alive,
                       temperature, thinking_enabled, system_prompt
                FROM model_preferences WHERE id = 1;
                """
            ).fetchone()
            if row is None:
                return ModelSettings()
            return ModelSettings(
                provider=row["provider"],
                model=row["model"],
                host=row["host"],
                context_length=int(row["context_length"]),
                keep_alive=row["keep_alive"],
                temperature=float(row["temperature"]),
                thinking_enabled=bool(row["thinking_enabled"]),
                system_prompt=row["system_prompt"],
            )

    def update_model_settings(self, updates: dict[str, Any]) -> ModelSettings:
        with self._db.lock:
            current = self.get_model_settings()
            merged = ModelSettings.model_validate({**current.model_dump(), **updates})
            now = _utc_now()
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    UPDATE model_preferences
                    SET provider = ?, model = ?, host = ?, context_length = ?,
                        keep_alive = ?, temperature = ?, thinking_enabled = ?,
                        system_prompt = ?, updated_at = ?
                    WHERE id = 1;
                    """,
                    (
                        merged.provider,
                        merged.model,
                        merged.host.rstrip("/"),
                        merged.context_length,
                        merged.keep_alive,
                        merged.temperature,
                        int(merged.thinking_enabled),
                        merged.system_prompt,
                        now,
                    ),
                )
            return merged

    def get_voice_preferences(self) -> VoicePreferences:
        with self._db.lock:
            conn = self._db.connection()
            row = conn.execute(
                """
                SELECT voice_enabled, microphone_enabled, input_device_id, input_device_name,
                       output_device_id, output_device_name, stt_model, stt_language,
                       tts_voice, tts_speed, auto_speak_responses, wake_word_enabled,
                       wake_word_model_path, vad_silence_ms, max_record_sec
                FROM voice_preferences WHERE id = 1;
                """
            ).fetchone()
            if row is None:
                return VoicePreferences()
            return VoicePreferences(
                voice_enabled=bool(row["voice_enabled"]),
                microphone_enabled=bool(row["microphone_enabled"]),
                input_device_id=row["input_device_id"],
                input_device_name=row["input_device_name"],
                output_device_id=row["output_device_id"],
                output_device_name=row["output_device_name"],
                stt_model=row["stt_model"],
                stt_language=row["stt_language"],
                tts_voice=row["tts_voice"],
                tts_speed=float(row["tts_speed"]),
                auto_speak_responses=bool(row["auto_speak_responses"]),
                wake_word_enabled=bool(row["wake_word_enabled"]),
                wake_word_model_path=row["wake_word_model_path"],
                vad_silence_ms=int(row["vad_silence_ms"]),
                max_record_sec=int(row["max_record_sec"]),
            )

    def update_voice_preferences(self, updates: dict[str, Any]) -> VoicePreferences:
        with self._db.lock:
            current = self.get_voice_preferences()
            merged = VoicePreferences.model_validate({**current.model_dump(), **updates})
            now = _utc_now()
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    UPDATE voice_preferences
                    SET voice_enabled = ?, microphone_enabled = ?, input_device_id = ?,
                        input_device_name = ?, output_device_id = ?, output_device_name = ?,
                        stt_model = ?, stt_language = ?, tts_voice = ?, tts_speed = ?,
                        auto_speak_responses = ?, wake_word_enabled = ?, wake_word_model_path = ?,
                        vad_silence_ms = ?, max_record_sec = ?, updated_at = ?
                    WHERE id = 1;
                    """,
                    (
                        int(merged.voice_enabled),
                        int(merged.microphone_enabled),
                        merged.input_device_id,
                        merged.input_device_name,
                        merged.output_device_id,
                        merged.output_device_name,
                        merged.stt_model,
                        merged.stt_language,
                        merged.tts_voice,
                        float(merged.tts_speed),
                        int(merged.auto_speak_responses),
                        int(merged.wake_word_enabled),
                        merged.wake_word_model_path,
                        int(merged.vad_silence_ms),
                        int(merged.max_record_sec),
                        now,
                    ),
                )
            return merged

    def list_conversations(
        self,
        *,
        limit: int = 100,
        search: str | None = None,
    ) -> list[ConversationSummary]:
        with self._db.lock:
            conn = self._db.connection()
            if search and search.strip():
                term = search.strip()
                like_term = f"%{term}%"
                # Use safe FTS5 phrase matching + title LIKE fallback.
                fts_query = '"' + term.replace('"', '""') + '"'
                rows = conn.execute(
                    """
                    SELECT c.id, c.title, c.created_at, c.updated_at, c.model,
                           c.provider, c.thinking_enabled,
                           COUNT(m.id) AS message_count
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    WHERE c.title LIKE ?
                       OR c.id IN (
                           SELECT DISTINCT conversation_id
                           FROM messages_fts
                           WHERE messages_fts MATCH ?
                       )
                    GROUP BY c.id
                    ORDER BY c.updated_at DESC
                    LIMIT ?;
                    """,
                    (like_term, fts_query, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.id, c.title, c.created_at, c.updated_at, c.model,
                           c.provider, c.thinking_enabled,
                           COUNT(m.id) AS message_count
                    FROM conversations c
                    LEFT JOIN messages m ON m.conversation_id = c.id
                    GROUP BY c.id
                    ORDER BY c.updated_at DESC
                    LIMIT ?;
                    """,
                    (limit,),
                ).fetchall()

            return [
                ConversationSummary(
                    id=r["id"],
                    title=r["title"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                    model=r["model"],
                    provider=r["provider"],
                    thinking_enabled=bool(r["thinking_enabled"]),
                    message_count=int(r["message_count"]),
                )
                for r in rows
            ]

    def create_conversation(
        self,
        *,
        title: str | None = None,
        model: str | None = None,
        thinking_enabled: bool | None = None,
    ) -> ConversationDetail:
        with self._db.lock:
            settings = self.get_model_settings()
            conv_id = f"conv_{uuid.uuid4().hex[:16]}"
            now = _utc_now()
            resolved_title = (title or "New conversation").strip() or "New conversation"
            resolved_model = model or settings.model
            resolved_thinking = (
                thinking_enabled if thinking_enabled is not None else settings.thinking_enabled
            )

            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    INSERT INTO conversations (
                        id, title, created_at, updated_at, model, provider, thinking_enabled
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        conv_id,
                        resolved_title,
                        now,
                        now,
                        resolved_model,
                        settings.provider,
                        int(resolved_thinking),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO conversation_settings (
                        conversation_id, thinking_enabled, context_length, temperature, system_prompt
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    (
                        conv_id,
                        int(resolved_thinking),
                        settings.context_length,
                        settings.temperature,
                        settings.system_prompt,
                    ),
                )

            return ConversationDetail(
                id=conv_id,
                title=resolved_title,
                created_at=now,
                updated_at=now,
                model=resolved_model,
                provider=settings.provider,
                thinking_enabled=resolved_thinking,
                message_count=0,
            )

    def get_conversation(self, conversation_id: str) -> tuple[ConversationDetail, list[MessageRecord]]:
        with self._db.lock:
            conn = self._db.connection()
            row = conn.execute(
                """
                SELECT id, title, created_at, updated_at, model, provider, thinking_enabled
                FROM conversations WHERE id = ?;
                """,
                (conversation_id,),
            ).fetchone()
            if row is None:
                raise ConversationNotFoundError(f"Conversation '{conversation_id}' not found.")

            msg_rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, created_at, status,
                       prompt_tokens, completion_tokens, total_duration_ms, model, error_message
                FROM messages
                WHERE conversation_id = ?
                ORDER BY created_at ASC, rowid ASC;
                """,
                (conversation_id,),
            ).fetchall()

            messages = [
                MessageRecord(
                    id=m["id"],
                    conversation_id=m["conversation_id"],
                    role=m["role"],
                    content=m["content"],
                    created_at=m["created_at"],
                    status=m["status"],
                    prompt_tokens=m["prompt_tokens"],
                    completion_tokens=m["completion_tokens"],
                    total_duration_ms=m["total_duration_ms"],
                    model=m["model"],
                    error_message=m["error_message"],
                )
                for m in msg_rows
            ]

            detail = ConversationDetail(
                id=row["id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                model=row["model"],
                provider=row["provider"],
                thinking_enabled=bool(row["thinking_enabled"]),
                message_count=len(messages),
            )
            return detail, messages

    def rename_conversation(self, conversation_id: str, title: str) -> ConversationSummary:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Conversation title cannot be empty.")
        with self._db.lock:
            conn = self._db.connection()
            now = _utc_now()
            with conn:
                cur = conn.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?;",
                    (clean_title, now, conversation_id),
                )
                if cur.rowcount == 0:
                    raise ConversationNotFoundError(f"Conversation '{conversation_id}' not found.")
            detail, _ = self.get_conversation(conversation_id)
            return ConversationSummary(**detail.model_dump())

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                cur = conn.execute("DELETE FROM conversations WHERE id = ?;", (conversation_id,))
                return (cur.rowcount or 0) > 0

    def update_conversation_thinking(self, conversation_id: str, thinking_enabled: bool) -> None:
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    "UPDATE conversations SET thinking_enabled = ?, updated_at = ? WHERE id = ?;",
                    (int(thinking_enabled), _utc_now(), conversation_id),
                )
                conn.execute(
                    "UPDATE conversation_settings SET thinking_enabled = ? WHERE conversation_id = ?;",
                    (int(thinking_enabled), conversation_id),
                )

    def create_turn_messages(
        self,
        *,
        conversation_id: str,
        user_content: str,
        model: str,
    ) -> tuple[MessageRecord, MessageRecord]:
        """Atomically persist user message and streaming assistant placeholder."""
        with self._db.lock:
            conn = self._db.connection()
            detail, existing_msgs = self.get_conversation(conversation_id)
            now_user = _utc_now()
            now_assistant = _utc_now()
            user_id = f"msg_{uuid.uuid4().hex[:16]}"
            assistant_id = f"msg_{uuid.uuid4().hex[:16]}"

            with conn:
                if len(existing_msgs) == 0 and detail.title == "New conversation":
                    conn.execute(
                        "UPDATE conversations SET title = ?, updated_at = ?, model = ? WHERE id = ?;",
                        (_auto_title(user_content), now_assistant, model, conversation_id),
                    )
                else:
                    conn.execute(
                        "UPDATE conversations SET updated_at = ?, model = ? WHERE id = ?;",
                        (now_assistant, model, conversation_id),
                    )

                conn.execute(
                    """
                    INSERT INTO messages (
                        id, conversation_id, role, content, created_at, status, model
                    ) VALUES (?, ?, 'user', ?, ?, 'completed', NULL);
                    """,
                    (user_id, conversation_id, user_content, now_user),
                )
                conn.execute(
                    """
                    INSERT INTO messages (
                        id, conversation_id, role, content, created_at, status, model
                    ) VALUES (?, ?, 'assistant', '', ?, 'streaming', ?);
                    """,
                    (assistant_id, conversation_id, now_assistant, model),
                )

            user_msg = MessageRecord(
                id=user_id,
                conversation_id=conversation_id,
                role="user",
                content=user_content,
                created_at=now_user,
                status="completed",
            )
            assistant_msg = MessageRecord(
                id=assistant_id,
                conversation_id=conversation_id,
                role="assistant",
                content="",
                created_at=now_assistant,
                status="streaming",
                model=model,
            )
            return user_msg, assistant_msg

    def finalize_assistant_message(
        self,
        *,
        message_id: str,
        conversation_id: str,
        content: str,
        status: str,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_duration_ms: float | None = None,
        model: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._db.lock:
            conn = self._db.connection()
            now = _utc_now()
            with conn:
                conn.execute(
                    """
                    UPDATE messages
                    SET content = ?, status = ?, prompt_tokens = ?, completion_tokens = ?,
                        total_duration_ms = ?, model = COALESCE(?, model), error_message = ?
                    WHERE id = ?;
                    """,
                    (
                        content,
                        status,
                        prompt_tokens,
                        completion_tokens,
                        total_duration_ms,
                        model,
                        error_message,
                        message_id,
                    ),
                )
                conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?;",
                    (now, conversation_id),
                )
