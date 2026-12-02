"""Tests for ChatService, IPC conversation lifecycle, active cancellation, and real Qwen streaming."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Iterator

import pytest

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import (
    ErrorCode,
    ErrorEnvelope,
    EventEnvelope,
    ModelInspection,
    OllamaStatus,
    RequestEnvelope,
    ResponseEnvelope,
)
from nova.models.ollama import OllamaProvider, check_ollama_availability
from nova.models.provider import CancellationToken, ChatRequest, ProviderError, StreamChunk
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository


class _MockStreamingProvider:
    def __init__(self, *, slow: bool = False, fail_after_chunk: bool = False) -> None:
        self._slow = slow
        self._fail_after_chunk = fail_after_chunk
        self.started_event = threading.Event()

    def health_check(self, host: str | None = None, target_model: str | None = None) -> OllamaStatus:
        return OllamaStatus(
            reachable=True,
            base_url=host or "http://localhost:11434",
            target_model=target_model or "qwen3.5:9b",
            target_model_installed=True,
            installed_models=["qwen3.5:9b"],
        )

    def inspect_model(self, host: str, model: str) -> ModelInspection | None:
        return ModelInspection(model=model, family="qwen35", parameter_size="9.0B", capabilities=["completion", "thinking"])

    def stream_chat(self, request: ChatRequest, cancel_token: CancellationToken) -> Iterator[StreamChunk]:
        self.started_event.set()
        if request.thinking_enabled:
            yield StreamChunk(delta="", phase="reasoning", done=False)
        yield StreamChunk(delta="First ", phase="responding", done=False)
        if self._fail_after_chunk:
            raise ProviderError(ErrorCode.STREAM_INTERRUPTED, "Simulated stream drop", retryable=True)
        if self._slow:
            for _ in range(50):
                if cancel_token.cancelled:
                    return
                time.sleep(0.05)
        yield StreamChunk(delta="second.", phase="responding", done=False)
        yield StreamChunk(delta="", phase="responding", done=True, prompt_tokens=10, completion_tokens=2, total_duration_ms=50.0)


def _make_dispatcher(tmp_path: Path, provider: object) -> tuple[IpcDispatcher, list[EventEnvelope], EncryptedDatabase]:
    events: list[EventEnvelope] = []
    db = EncryptedDatabase(db_path=tmp_path / "chat.db", key_hex_override="e" * 64)
    db.open()
    repo = NovaRepository(db)
    disp = IpcDispatcher(emit_event=events.append, repo=repo, provider=provider)  # type: ignore[arg-type]
    return disp, events, db


def test_ipc_conversation_submit_stream_persist_and_settings(tmp_path: Path) -> None:
    provider = _MockStreamingProvider()
    disp, events, db = _make_dispatcher(tmp_path, provider)

    # Update settings
    upd = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_set",
            method="settings.update",
            params={"thinking_enabled": True, "temperature": 0.4},
        )
    )
    assert isinstance(upd, ResponseEnvelope)
    assert upd.result["settings"]["thinking_enabled"] is True

    # Submit conversation turn (auto-creates conversation)
    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_sub",
            method="conversation.submit",
            params={"content": "Explain Markdown tables"},
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    assert sub.result["accepted"] is True
    conv_id = sub.result["conversation_id"]

    # Wait for background completion event
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if any(e.event == "conversation.completed" for e in events):
            break
        time.sleep(0.02)

    completed = [e for e in events if e.event == "conversation.completed"]
    assert len(completed) == 1
    assert completed[0].payload["content"] == "First second."
    assert completed[0].payload["completion_tokens"] == 2

    # Verify history persisted across fresh repository instance
    got = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_get",
            method="conversation.get",
            params={"conversation_id": conv_id},
        )
    )
    assert isinstance(got, ResponseEnvelope)
    msgs = got.result["messages"]
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["content"] == "First second."
    assert msgs[1]["status"] == "completed"

    db.close()


def test_ipc_active_cancellation_and_busy_guard(tmp_path: Path) -> None:
    provider = _MockStreamingProvider(slow=True)
    disp, events, db = _make_dispatcher(tmp_path, provider)

    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_slow",
            method="conversation.submit",
            params={"content": "Long response"},
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    conv_id = sub.result["conversation_id"]
    session_id = sub.result["session_id"]
    assert provider.started_event.wait(timeout=2.0)

    # Concurrent submit on same conversation must return CONVERSATION_BUSY
    busy = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_busy",
            method="conversation.submit",
            params={"conversation_id": conv_id, "content": "Duplicate"},
        )
    )
    assert isinstance(busy, ErrorEnvelope)
    assert busy.error.code == ErrorCode.CONVERSATION_BUSY

    # Cancel active generation
    cancel_res = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_can",
            method="conversation.cancel",
            params={"session_id": session_id},
        )
    )
    assert isinstance(cancel_res, ResponseEnvelope)
    assert cancel_res.result["cancelled"] is True

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if any(e.event == "conversation.cancelled" for e in events):
            break
        time.sleep(0.02)

    cancelled_evts = [e for e in events if e.event == "conversation.cancelled"]
    assert len(cancelled_evts) == 1
    assert cancelled_evts[0].payload["partial_content"] == "First "

    got = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_after",
            method="conversation.get",
            params={"conversation_id": conv_id},
        )
    )
    assert isinstance(got, ResponseEnvelope)
    assert got.result["messages"][1]["status"] == "cancelled"
    db.close()


def test_real_qwen_streaming_and_thinking_separation(tmp_path: Path) -> None:
    """Real local Ollama + qwen3.5:9b streaming integration test (skips only if Ollama offline)."""
    status = check_ollama_availability()
    if not status.reachable or not status.target_model_installed:
        pytest.skip("Local Ollama qwen3.5:9b not reachable")

    provider = OllamaProvider()
    disp, events, db = _make_dispatcher(tmp_path, provider)

    # Normal mode (thinking=False) against real qwen3.5:9b
    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_real_qwen",
            method="conversation.submit",
            params={"content": "Reply with the exact word NOVA_M2_OK and nothing else.", "thinking_enabled": False},
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    conv_id = sub.result["conversation_id"]

    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        if any(e.event in ("conversation.completed", "conversation.failed") for e in events):
            break
        time.sleep(0.05)

    completed = [e for e in events if e.event == "conversation.completed"]
    assert len(completed) == 1, f"Expected real Qwen completion, got events: {[e.event for e in events]}"
    assert "NOVA_M2_OK" in completed[0].payload["content"]
    assert completed[0].payload["completion_tokens"] is not None

    # Verify DB persistence after closing and reopening SQLCipher DB
    db.close()
    db2 = EncryptedDatabase(db_path=tmp_path / "chat.db", key_hex_override="e" * 64)
    db2.open()
    repo2 = NovaRepository(db2)
    detail, msgs = repo2.get_conversation(conv_id)
    assert len(msgs) == 2
    assert "NOVA_M2_OK" in msgs[1].content
    assert detail.model == "qwen3.5:9b"

    # Also test real thinking=True mode and models.inspect against live Ollama
    events2: list[EventEnvelope] = []
    disp2 = IpcDispatcher(emit_event=events2.append, repo=repo2, provider=provider)
    insp = disp2.dispatch(RequestEnvelope(protocol_version="1.1", id="req_insp", method="models.inspect", params={}))
    assert isinstance(insp, ResponseEnvelope)
    assert insp.result["model_info"]["model"] == "qwen3.5:9b"
    assert "thinking" in insp.result["model_info"]["capabilities"]

    sub_think = disp2.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="req_think",
            method="conversation.submit",
            params={
                "content": "What is 17 + 25? Reply with just the number 42.",
                "thinking_enabled": True,
            },
        )
    )
    assert isinstance(sub_think, ResponseEnvelope)
    deadline2 = time.monotonic() + 60.0
    while time.monotonic() < deadline2:
        if any(e.event in ("conversation.completed", "conversation.failed") for e in events2):
            break
        time.sleep(0.05)

    think_deltas = [e for e in events2 if e.event == "conversation.delta"]
    assert any(e.payload.get("phase") == "reasoning" and e.payload.get("delta") == "" for e in think_deltas)
    think_done = [e for e in events2 if e.event == "conversation.completed"]
    assert len(think_done) == 1
    assert "42" in think_done[0].payload["content"]
    assert "Thinking Process" not in think_done[0].payload["content"]
    db2.close()
