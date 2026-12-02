"""Pydantic IPC v1.0 message envelopes and method contracts."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PROTOCOL_VERSION = "1.0"
PROTOCOL_MAJOR = 1
MAX_MESSAGE_BYTES = 1_048_576  # 1 MiB per NDJSON message line
VERSION_RE = re.compile(r"^([0-9]+)\.([0-9]+)$")


class ErrorCode:
    PARSE_ERROR = "PARSE_ERROR"
    MESSAGE_TOO_LARGE = "MESSAGE_TOO_LARGE"
    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_PROTOCOL_VERSION = "UNSUPPORTED_PROTOCOL_VERSION"
    METHOD_NOT_FOUND = "METHOD_NOT_FOUND"
    INVALID_PARAMS = "INVALID_PARAMS"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    SHUTTING_DOWN = "SHUTTING_DOWN"
    CANCELLED = "CANCELLED"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestEnvelope(StrictModel):
    protocol_version: str = Field(pattern=r"^[0-9]+\.[0-9]+$")
    id: str = Field(min_length=1, max_length=128)
    method: str = Field(min_length=1, max_length=128)
    params: dict[str, Any] = Field(default_factory=dict)


class ResponseEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    id: str
    result: dict[str, Any]


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    id: str | None
    error: ErrorDetail


class EventEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    event: str
    sequence: int = Field(ge=1)
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class HandshakeParams(StrictModel):
    client_name: str = "nova-desktop"
    client_version: str = "0.1.0"
    supported_versions: list[str] = Field(default_factory=lambda: [PROTOCOL_VERSION])


class HandshakeResult(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    service_name: str = "nova-intelligence"
    service_version: str
    python_version: str
    pid: int
    capabilities: list[str]
    methods: list[str]


class OllamaStatus(BaseModel):
    reachable: bool
    base_url: str
    target_model: str
    target_model_installed: bool
    installed_models: list[str] = Field(default_factory=list)
    error: str | None = None


class HealthResult(BaseModel):
    status: Literal["healthy", "degraded"]
    protocol_version: str = PROTOCOL_VERSION
    pid: int
    uptime_seconds: float
    ollama: OllamaStatus


class EchoParams(StrictModel):
    message: str = Field(min_length=1, max_length=16384)
    emit_event: bool = True


class EchoResult(BaseModel):
    echo: str
    correlation_id: str
    received_at: str
    pid: int


class ShutdownParams(StrictModel):
    reason: str = "host_requested"


class ShutdownResult(BaseModel):
    accepted: bool
    reason: str
