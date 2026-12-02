"""IPC method dispatcher for NOVA intelligence service."""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import ValidationError

from nova import __version__
from nova.ipc.parser import IpcProtocolError
from nova.ipc.protocol import (
    PROTOCOL_VERSION,
    EchoParams,
    EchoResult,
    ErrorCode,
    ErrorDetail,
    ErrorEnvelope,
    EventEnvelope,
    HandshakeParams,
    HandshakeResult,
    HealthResult,
    OllamaStatus,
    RequestEnvelope,
    ResponseEnvelope,
    ShutdownParams,
    ShutdownResult,
)
from nova.models.ollama import check_ollama_availability

logger = logging.getLogger("nova.ipc")

EventEmitter = Callable[[EventEnvelope], None]
OllamaChecker = Callable[[], OllamaStatus]

SUPPORTED_METHODS = [
    "system.handshake",
    "system.health",
    "agent.echo",
    "system.shutdown",
]

METHOD_ALIASES = {
    "service.health": "system.health",
    "service.shutdown": "system.shutdown",
}


class IpcDispatcher:
    """Dispatches validated IPC requests to M1 handlers."""

    def __init__(
        self,
        *,
        emit_event: EventEmitter | None = None,
        ollama_checker: OllamaChecker | None = None,
        start_monotonic: float | None = None,
    ) -> None:
        self._emit_event = emit_event
        self._ollama_checker = ollama_checker or check_ollama_availability
        self._start_monotonic = start_monotonic if start_monotonic is not None else time.monotonic()
        self._sequence = 0
        self.shutdown_requested = False

    def next_sequence(self) -> int:
        self._sequence += 1
        return self._sequence

    def emit(
        self,
        event: str,
        payload: dict[str, Any] | None = None,
        *,
        correlation_id: str | None = None,
    ) -> EventEnvelope:
        envelope = EventEnvelope(
            protocol_version=PROTOCOL_VERSION,
            event=event,
            sequence=self.next_sequence(),
            correlation_id=correlation_id,
            payload=payload or {},
        )
        if self._emit_event is not None:
            self._emit_event(envelope)
        return envelope

    def dispatch(self, request: RequestEnvelope) -> ResponseEnvelope | ErrorEnvelope:
        """Dispatch a validated RequestEnvelope and return ResponseEnvelope or ErrorEnvelope."""
        canonical_method = METHOD_ALIASES.get(request.method, request.method)

        if self.shutdown_requested and canonical_method != "system.shutdown":
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.SHUTTING_DOWN,
                    message="Service is shutting down and cannot accept new requests.",
                    retryable=False,
                ),
            )

        handlers = {
            "system.handshake": self._handle_handshake,
            "system.health": self._handle_health,
            "agent.echo": self._handle_echo,
            "system.shutdown": self._handle_shutdown,
        }

        handler = handlers.get(canonical_method)
        if handler is None:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.METHOD_NOT_FOUND,
                    message=f"Unknown method '{request.method}'.",
                    retryable=False,
                ),
            )

        try:
            result = handler(request)
            return ResponseEnvelope(id=request.id, result=result)
        except ValidationError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.INVALID_PARAMS,
                    message=f"Invalid parameters for '{request.method}'.",
                    retryable=False,
                    details={"errors": exc.errors(include_url=False)},
                ),
            )
        except IpcProtocolError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=exc.code,
                    message=exc.message,
                    retryable=exc.retryable,
                    details=exc.details,
                ),
            )
        except Exception as exc:  # noqa: BLE001 - intentional safe boundary
            logger.exception("Unhandled error dispatching %s", request.method, extra={"correlation_id": request.id})
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.INTERNAL_ERROR,
                    message=f"Internal error handling '{request.method}': {type(exc).__name__}",
                    retryable=False,
                ),
            )

    def _handle_handshake(self, request: RequestEnvelope) -> dict[str, Any]:
        params = HandshakeParams.model_validate(request.params)
        if params.supported_versions and PROTOCOL_VERSION not in params.supported_versions:
            major_compatible = any(v.split(".", 1)[0] == "1" for v in params.supported_versions)
            if not major_compatible:
                raise IpcProtocolError(
                    ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
                    f"Client supported_versions {params.supported_versions} incompatible with {PROTOCOL_VERSION}.",
                    request_id=request.id,
                )

        result = HandshakeResult(
            protocol_version=PROTOCOL_VERSION,
            service_version=__version__,
            python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            pid=os.getpid(),
            capabilities=["ipc-ndjson-v1", "ollama-health-check"],
            methods=list(SUPPORTED_METHODS),
        )
        return result.model_dump()

    def _handle_health(self, _request: RequestEnvelope) -> dict[str, Any]:
        ollama = self._ollama_checker()
        status = "healthy" if ollama.reachable else "degraded"
        uptime = max(0.0, round(time.monotonic() - self._start_monotonic, 3))
        result = HealthResult(
            status=status,
            pid=os.getpid(),
            uptime_seconds=uptime,
            ollama=ollama,
        )
        return result.model_dump()

    def _handle_echo(self, request: RequestEnvelope) -> dict[str, Any]:
        params = EchoParams.model_validate(request.params)
        if params.emit_event:
            self.emit(
                "agent.event",
                {"kind": "echo.received", "message": params.message},
                correlation_id=request.id,
            )
        result = EchoResult(
            echo=params.message,
            correlation_id=request.id,
            received_at=datetime.now(timezone.utc).isoformat(),
            pid=os.getpid(),
        )
        return result.model_dump()

    def _handle_shutdown(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ShutdownParams.model_validate(request.params)
        self.shutdown_requested = True
        self.emit(
            "service.shutting_down",
            {"reason": params.reason},
            correlation_id=request.id,
        )
        result = ShutdownResult(accepted=True, reason=params.reason)
        return result.model_dump()
