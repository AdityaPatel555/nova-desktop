"""Safe NDJSON parser with size limits and protocol version enforcement."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from .protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_MAJOR,
    PROTOCOL_VERSION,
    VERSION_RE,
    ErrorCode,
    RequestEnvelope,
)


class IpcProtocolError(Exception):
    """Structured IPC error mapped directly to an ErrorEnvelope."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.request_id = request_id
        self.details = details


def _extract_valid_id(raw_obj: Any) -> str | None:
    if isinstance(raw_obj, dict):
        req_id = raw_obj.get("id")
        if isinstance(req_id, str) and 1 <= len(req_id) <= 128:
            return req_id
    return None


def _check_protocol_version(version: Any, request_id: str | None) -> None:
    if not isinstance(version, str):
        raise IpcProtocolError(
            ErrorCode.INVALID_REQUEST,
            "Missing or invalid 'protocol_version' field.",
            request_id=request_id,
        )
    match = VERSION_RE.match(version)
    if not match:
        raise IpcProtocolError(
            ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
            f"Invalid protocol_version '{version}'. Expected MAJOR.MINOR.",
            request_id=request_id,
        )
    major = int(match.group(1))
    if major != PROTOCOL_MAJOR:
        raise IpcProtocolError(
            ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
            f"Unsupported protocol major version {major}; expected {PROTOCOL_MAJOR}.x ({PROTOCOL_VERSION}).",
            request_id=request_id,
            details={"supported_version": PROTOCOL_VERSION, "received_version": version},
        )


def parse_request_line(
    raw_line: bytes | str,
    *,
    max_bytes: int = MAX_MESSAGE_BYTES,
) -> RequestEnvelope:
    """Validate byte size, decode UTF-8 JSON, verify version, and parse RequestEnvelope."""
    raw_bytes = raw_line if isinstance(raw_line, bytes) else raw_line.encode("utf-8")
    stripped = raw_bytes.rstrip(b"\r\n")

    if len(stripped) > max_bytes:
        raise IpcProtocolError(
            ErrorCode.MESSAGE_TOO_LARGE,
            f"IPC message size {len(stripped)} bytes exceeds limit of {max_bytes} bytes.",
        )

    if not stripped:
        raise IpcProtocolError(
            ErrorCode.INVALID_REQUEST,
            "Empty IPC message line.",
        )

    try:
        text = stripped.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IpcProtocolError(
            ErrorCode.PARSE_ERROR,
            f"Invalid UTF-8 in IPC message: {exc}",
        ) from exc

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IpcProtocolError(
            ErrorCode.PARSE_ERROR,
            f"Malformed JSON in IPC message: {exc.msg}",
        ) from exc

    if not isinstance(payload, dict):
        raise IpcProtocolError(
            ErrorCode.INVALID_REQUEST,
            "IPC message must be a JSON object.",
        )

    request_id = _extract_valid_id(payload)
    _check_protocol_version(payload.get("protocol_version"), request_id)

    try:
        return RequestEnvelope.model_validate(payload)
    except ValidationError as exc:
        raise IpcProtocolError(
            ErrorCode.INVALID_REQUEST,
            "Request envelope failed validation.",
            request_id=request_id,
            details={"errors": exc.errors(include_url=False)},
        ) from exc
