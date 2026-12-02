"""Streaming conversation service with cancellation and encrypted persistence."""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any, Callable

from nova.chat.context import prepare_chat_messages
from nova.ipc.protocol import ErrorCode, MessageRecord
from nova.models.provider import CancellationToken, ChatRequest, ModelProvider, ProviderError
from nova.storage.repository import NovaRepository

logger = logging.getLogger("nova.chat")

EmitCallback = Callable[[str, dict[str, Any], str | None], Any]


class ConversationBusyError(Exception):
    """Raised when a conversation already has an active generation session."""


class ChatService:
    """Coordinates encrypted conversation persistence, context prep, and Ollama streaming."""

    def __init__(
        self,
        *,
        repo: NovaRepository,
        provider: ModelProvider,
        emit_event: EmitCallback,
    ) -> None:
        self._repo = repo
        self._provider = provider
        self._emit_event = emit_event
        self._lock = threading.Lock()
        self._active_sessions: dict[str, tuple[str, CancellationToken, threading.Thread]] = {}
        self._active_by_conversation: dict[str, str] = {}

    def active_session_count(self) -> int:
        with self._lock:
            return len(self._active_sessions)

    def submit(
        self,
        *,
        conversation_id: str | None,
        content: str,
        thinking_enabled: bool | None,
        session_id: str | None,
        correlation_id: str | None,
    ) -> dict[str, Any]:
        settings = self._repo.get_model_settings()
        created = False

        if conversation_id is None:
            conv = self._repo.create_conversation(
                model=settings.model,
                thinking_enabled=thinking_enabled if thinking_enabled is not None else settings.thinking_enabled,
            )
            conv_id = conv.id
            created = True
        else:
            conv_id = conversation_id
            conv, _ = self._repo.get_conversation(conv_id)

        resolved_thinking = (
            thinking_enabled if thinking_enabled is not None else conv.thinking_enabled
        )
        if thinking_enabled is not None and thinking_enabled != conv.thinking_enabled:
            self._repo.update_conversation_thinking(conv_id, thinking_enabled)

        resolved_session_id = session_id or f"sess_{uuid.uuid4().hex[:16]}"
        token = CancellationToken()

        with self._lock:
            if conv_id in self._active_by_conversation:
                raise ConversationBusyError(
                    f"Conversation '{conv_id}' already has an active generation."
                )
            user_msg, assistant_msg = self._repo.create_turn_messages(
                conversation_id=conv_id,
                user_content=content,
                model=settings.model,
            )
            _, full_history = self._repo.get_conversation(conv_id)
            worker = threading.Thread(
                target=self._run_generation,
                name=f"nova-chat-{resolved_session_id[:10]}",
                kwargs={
                    "session_id": resolved_session_id,
                    "conversation_id": conv_id,
                    "assistant_msg": assistant_msg,
                    "history": full_history,
                    "thinking_enabled": resolved_thinking,
                    "correlation_id": correlation_id,
                    "token": token,
                },
                daemon=True,
            )
            self._active_sessions[resolved_session_id] = (conv_id, token, worker)
            self._active_by_conversation[conv_id] = resolved_session_id

        worker.start()

        updated_conv, _ = self._repo.get_conversation(conv_id)
        return {
            "accepted": True,
            "session_id": resolved_session_id,
            "conversation_id": conv_id,
            "conversation_created": created,
            "conversation": updated_conv.model_dump(),
            "user_message": user_msg.model_dump(),
            "assistant_message": assistant_msg.model_dump(),
        }

    def cancel(
        self,
        *,
        session_id: str | None = None,
        conversation_id: str | None = None,
    ) -> tuple[bool, str | None]:
        with self._lock:
            target_session = session_id
            if target_session is None and conversation_id is not None:
                target_session = self._active_by_conversation.get(conversation_id)
            entry = self._active_sessions.get(target_session) if target_session else None
        if entry is None:
            return False, target_session
        _conv_id, token, _thread = entry
        token.cancel()
        return True, target_session

    def cancel_all_and_wait(self, timeout_sec: float = 2.5) -> None:
        with self._lock:
            entries = list(self._active_sessions.values())
        for _conv_id, token, _thread in entries:
            token.cancel()
        for _conv_id, _token, thread in entries:
            thread.join(timeout=timeout_sec)

    def _run_generation(
        self,
        *,
        session_id: str,
        conversation_id: str,
        assistant_msg: MessageRecord,
        history: list[MessageRecord],
        thinking_enabled: bool,
        correlation_id: str | None,
        token: CancellationToken,
    ) -> None:
        settings = self._repo.get_model_settings()
        prepared_messages = prepare_chat_messages(
            system_prompt=settings.system_prompt,
            history=history,
            context_length=settings.context_length,
        )
        request = ChatRequest(
            model=settings.model,
            host=settings.host,
            messages=prepared_messages,
            context_length=settings.context_length,
            keep_alive=settings.keep_alive,
            temperature=settings.temperature,
            thinking_enabled=thinking_enabled,
        )

        accumulated: list[str] = []
        chunk_index = 0
        reasoning_notified = 0
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_duration_ms: float | None = None

        try:
            self._emit_event(
                "conversation.started",
                {
                    "session_id": session_id,
                    "conversation_id": conversation_id,
                    "message_id": assistant_msg.id,
                    "model": settings.model,
                    "thinking_enabled": thinking_enabled,
                },
                correlation_id,
            )

            for chunk in self._provider.stream_chat(request, token):
                if token.cancelled:
                    break

                if chunk.phase == "reasoning" and not chunk.delta:
                    if reasoning_notified == 0 or reasoning_notified % 15 == 0:
                        chunk_index += 1
                        self._emit_event(
                            "conversation.delta",
                            {
                                "session_id": session_id,
                                "conversation_id": conversation_id,
                                "message_id": assistant_msg.id,
                                "delta": "",
                                "phase": "reasoning",
                                "chunk_index": chunk_index,
                            },
                            correlation_id,
                        )
                    reasoning_notified += 1
                    continue

                if chunk.delta:
                    accumulated.append(chunk.delta)
                    chunk_index += 1
                    self._emit_event(
                        "conversation.delta",
                        {
                            "session_id": session_id,
                            "conversation_id": conversation_id,
                            "message_id": assistant_msg.id,
                            "delta": chunk.delta,
                            "phase": "responding",
                            "chunk_index": chunk_index,
                        },
                        correlation_id,
                    )

                if chunk.done:
                    prompt_tokens = chunk.prompt_tokens
                    completion_tokens = chunk.completion_tokens
                    total_duration_ms = chunk.total_duration_ms

            full_text = "".join(accumulated)
            if token.cancelled:
                self._repo.finalize_assistant_message(
                    message_id=assistant_msg.id,
                    conversation_id=conversation_id,
                    content=full_text,
                    status="cancelled",
                    model=settings.model,
                )
                self._emit_event(
                    "conversation.cancelled",
                    {
                        "session_id": session_id,
                        "conversation_id": conversation_id,
                        "message_id": assistant_msg.id,
                        "partial_content": full_text,
                        "status": "cancelled",
                    },
                    correlation_id,
                )
            else:
                self._repo.finalize_assistant_message(
                    message_id=assistant_msg.id,
                    conversation_id=conversation_id,
                    content=full_text,
                    status="completed",
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_duration_ms=total_duration_ms,
                    model=settings.model,
                )
                self._emit_event(
                    "conversation.completed",
                    {
                        "session_id": session_id,
                        "conversation_id": conversation_id,
                        "message_id": assistant_msg.id,
                        "content": full_text,
                        "status": "completed",
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "total_duration_ms": total_duration_ms,
                        "model": settings.model,
                    },
                    correlation_id,
                )
        except ProviderError as exc:
            partial = "".join(accumulated)
            final_status = (
                "incomplete"
                if exc.code == ErrorCode.STREAM_INTERRUPTED and partial
                else "failed"
            )
            self._repo.finalize_assistant_message(
                message_id=assistant_msg.id,
                conversation_id=conversation_id,
                content=partial,
                status=final_status,
                model=settings.model,
                error_message=exc.message,
            )
            self._emit_event(
                "conversation.failed",
                {
                    "session_id": session_id,
                    "conversation_id": conversation_id,
                    "message_id": assistant_msg.id,
                    "partial_content": partial,
                    "status": final_status,
                    "error_code": exc.code,
                    "error_message": exc.message,
                    "retryable": exc.retryable,
                },
                correlation_id,
            )
        except Exception as exc:  # noqa: BLE001 - prevent background worker crash
            logger.exception("Unexpected error during chat streaming session %s", session_id)
            partial = "".join(accumulated)
            err_msg = f"Unexpected streaming failure: {type(exc).__name__}: {exc}"
            self._repo.finalize_assistant_message(
                message_id=assistant_msg.id,
                conversation_id=conversation_id,
                content=partial,
                status="failed",
                model=settings.model,
                error_message=err_msg,
            )
            self._emit_event(
                "conversation.failed",
                {
                    "session_id": session_id,
                    "conversation_id": conversation_id,
                    "message_id": assistant_msg.id,
                    "partial_content": partial,
                    "status": "failed",
                    "error_code": ErrorCode.INTERNAL_ERROR,
                    "error_message": err_msg,
                    "retryable": False,
                },
                correlation_id,
            )
        finally:
            with self._lock:
                self._active_sessions.pop(session_id, None)
                if self._active_by_conversation.get(conversation_id) == session_id:
                    self._active_by_conversation.pop(conversation_id, None)
