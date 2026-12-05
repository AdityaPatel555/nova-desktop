"""Provider protocol, streaming models, and structured cancellation tokens."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Literal, Protocol

from nova.ipc.protocol import ModelInspection, OllamaStatus


class ProviderError(Exception):
    """Typed provider failure mapped directly to IPC error codes."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class CancellationToken:
    """Thread-safe cancellation token with immediate abort hooks for active I/O."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._abort_hooks: list[Callable[[], None]] = []

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def add_abort_hook(self, hook: Callable[[], None]) -> None:
        with self._lock:
            if self._event.is_set():
                hook()
                return
            self._abort_hooks.append(hook)

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            hooks = list(self._abort_hooks)
            self._abort_hooks.clear()
        for hook in hooks:
            try:
                hook()
            except Exception:  # noqa: BLE001 - best-effort socket close on cancel
                pass


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    tool_name: str | None = None
    tool_call_id: str | None = None

    def to_ollama_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = self.tool_calls
        if self.tool_name:
            data["tool_name"] = self.tool_name
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        return data


@dataclass
class ChatRequest:
    model: str
    host: str
    messages: list[ChatMessage]
    context_length: int = 4096
    keep_alive: str = "2m"
    temperature: float = 0.7
    thinking_enabled: bool = False
    tools: list[dict[str, Any]] | None = None
    format_schema: dict[str, Any] | str | None = None
    max_tokens: int | None = None
    timeout_sec: float = 60.0


@dataclass
class StreamChunk:
    delta: str
    phase: Literal["reasoning", "responding"]
    done: bool = False
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_duration_ms: float | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class ModelProvider(Protocol):
    """Abstract provider boundary enabling local Ollama today and optional future providers."""

    def health_check(self, host: str | None = None, target_model: str | None = None) -> OllamaStatus: ...

    def inspect_model(self, host: str, model: str) -> ModelInspection | None: ...

    def stream_chat(
        self,
        request: ChatRequest,
        cancel_token: CancellationToken,
    ) -> Iterator[StreamChunk]: ...
