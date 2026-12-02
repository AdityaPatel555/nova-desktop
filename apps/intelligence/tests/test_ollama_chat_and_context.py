"""Unit tests for Ollama streaming provider, thinking filter, errors, and context budgeting."""

from __future__ import annotations

import json
import socket

import pytest

from nova.chat.context import prepare_chat_messages
from nova.ipc.protocol import ErrorCode, MessageRecord
from nova.models.ollama import OllamaProvider
from nova.models.provider import CancellationToken, ChatMessage, ChatRequest, ProviderError


class _FakeHttpResponse:
    def __init__(self, status: int, lines: list[bytes], reason: str = "OK") -> None:
        self.status = status
        self.reason = reason
        self._lines = list(lines)
        self._idx = 0

    def readline(self) -> bytes:
        if self._idx >= len(self._lines):
            return b""
        val = self._lines[self._idx]
        self._idx += 1
        return val

    def read(self, _amt: int = -1) -> bytes:
        return b"".join(self._lines)


class _FakeHttpConn:
    def __init__(self, resp: _FakeHttpResponse | Exception) -> None:
        self._resp = resp
        self.closed = False
        self.sock = None
        self.last_body: dict | None = None

    def request(self, _method: str, _path: str, body: bytes, headers: dict) -> None:
        self.last_body = json.loads(body.decode("utf-8"))

    def getresponse(self) -> _FakeHttpResponse:
        if isinstance(self._resp, Exception):
            raise self._resp
        return self._resp

    def close(self) -> None:
        self.closed = True


def _sample_request(*, thinking: bool = False) -> ChatRequest:
    return ChatRequest(
        model="qwen3.5:9b",
        host="http://localhost:11434",
        messages=[ChatMessage(role="user", content="Hello")],
        context_length=4096,
        keep_alive="2m",
        temperature=0.7,
        thinking_enabled=thinking,
    )


def test_ollama_streaming_filters_thinking_and_preserves_content() -> None:
    lines = [
        json.dumps({"message": {"role": "assistant", "content": "", "thinking": "SECRET CHAIN"}, "done": False}).encode() + b"\n",
        json.dumps({"message": {"role": "assistant", "content": "Hello "}, "done": False}).encode() + b"\n",
        json.dumps({"message": {"role": "assistant", "content": "world!"}, "done": False}).encode() + b"\n",
        json.dumps({
            "message": {"role": "assistant", "content": ""},
            "done": True,
            "prompt_eval_count": 14,
            "eval_count": 3,
            "total_duration": 150_000_000,
        }).encode() + b"\n",
    ]
    conn = _FakeHttpConn(_FakeHttpResponse(200, lines))
    provider = OllamaProvider(connection_factory=lambda _h, _t: (conn, "/api/chat"))

    chunks = list(provider.stream_chat(_sample_request(thinking=True), CancellationToken()))
    assert conn.last_body is not None
    assert conn.last_body["think"] is True
    assert conn.last_body["keep_alive"] == "2m"
    assert conn.last_body["options"]["num_ctx"] == 4096

    assert chunks[0].phase == "reasoning"
    assert chunks[0].delta == ""
    assert "SECRET CHAIN" not in "".join(c.delta for c in chunks)
    assert "".join(c.delta for c in chunks) == "Hello world!"
    assert chunks[-1].done is True
    assert chunks[-1].prompt_tokens == 14
    assert chunks[-1].completion_tokens == 3
    assert chunks[-1].total_duration_ms == 150.0


def test_ollama_error_mappings() -> None:
    # Model not found (404)
    conn_404 = _FakeHttpConn(_FakeHttpResponse(404, [b'{"error":"model not found"}'], reason="Not Found"))
    p_404 = OllamaProvider(connection_factory=lambda _h, _t: (conn_404, "/api/chat"))
    with pytest.raises(ProviderError) as exc_404:
        list(p_404.stream_chat(_sample_request(), CancellationToken()))
    assert exc_404.value.code == ErrorCode.MODEL_NOT_FOUND

    # Malformed chunk JSON
    conn_bad = _FakeHttpConn(_FakeHttpResponse(200, [b"{broken json\n"]))
    p_bad = OllamaProvider(connection_factory=lambda _h, _t: (conn_bad, "/api/chat"))
    with pytest.raises(ProviderError) as exc_bad:
        list(p_bad.stream_chat(_sample_request(), CancellationToken()))
    assert exc_bad.value.code == ErrorCode.OLLAMA_MALFORMED_RESPONSE

    # Stream interrupted before done=true
    conn_cut = _FakeHttpConn(_FakeHttpResponse(200, [
        json.dumps({"message": {"role": "assistant", "content": "partial"}, "done": False}).encode() + b"\n"
    ]))
    p_cut = OllamaProvider(connection_factory=lambda _h, _t: (conn_cut, "/api/chat"))
    with pytest.raises(ProviderError) as exc_cut:
        list(p_cut.stream_chat(_sample_request(), CancellationToken()))
    assert exc_cut.value.code == ErrorCode.STREAM_INTERRUPTED

    # Timeout
    conn_to = _FakeHttpConn(socket.timeout("timed out"))
    p_to = OllamaProvider(connection_factory=lambda _h, _t: (conn_to, "/api/chat"))
    with pytest.raises(ProviderError) as exc_to:
        list(p_to.stream_chat(_sample_request(), CancellationToken()))
    assert exc_to.value.code == ErrorCode.GENERATION_TIMEOUT

    # Connection error
    conn_down = _FakeHttpConn(ConnectionRefusedError("refused"))
    p_down = OllamaProvider(connection_factory=lambda _h, _t: (conn_down, "/api/chat"))
    with pytest.raises(ProviderError) as exc_down:
        list(p_down.stream_chat(_sample_request(), CancellationToken()))
    assert exc_down.value.code == ErrorCode.OLLAMA_UNREACHABLE


def test_context_budget_trims_oldest_turns_and_ignores_failed_messages() -> None:
    history = [
        MessageRecord(id="m1", conversation_id="c1", role="user", content="A" * 900, created_at="1", status="completed"),
        MessageRecord(id="m2", conversation_id="c1", role="assistant", content="B" * 900, created_at="2", status="completed"),
        MessageRecord(id="m3", conversation_id="c1", role="assistant", content="ERR", created_at="3", status="failed"),
        MessageRecord(id="m4", conversation_id="c1", role="user", content="Recent question", created_at="4", status="completed"),
    ]
    # Small context budget (600 tokens) should drop oldest large turns, skip failed m3, keep system + newest user turn.
    prepared = prepare_chat_messages(system_prompt="System prompt.", history=history, context_length=600)
    assert prepared[0].role == "system"
    contents = [m.content for m in prepared]
    assert "ERR" not in contents
    assert "A" * 900 not in contents
    assert "Recent question" in contents
