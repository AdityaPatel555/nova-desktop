"""Unit tests for IPC NDJSON parser and protocol validation."""

import pytest

from nova.ipc.parser import IpcProtocolError, parse_request_line
from nova.ipc.protocol import ErrorCode


def test_parse_valid_request() -> None:
    line = b'{"protocol_version":"1.0","id":"req_1","method":"agent.echo","params":{"message":"hi"}}\n'
    req = parse_request_line(line)
    assert req.protocol_version == "1.0"
    assert req.id == "req_1"
    assert req.method == "agent.echo"
    assert req.params == {"message": "hi"}


def test_parse_malformed_json() -> None:
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(b'{"protocol_version":"1.0",')
    assert exc_info.value.code == ErrorCode.PARSE_ERROR
    assert exc_info.value.request_id is None


def test_parse_invalid_utf8() -> None:
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(b"\xff\xfe\xfd")
    assert exc_info.value.code == ErrorCode.PARSE_ERROR


def test_parse_non_object_json() -> None:
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(b"[1, 2, 3]")
    assert exc_info.value.code == ErrorCode.INVALID_REQUEST


def test_parse_oversized_message() -> None:
    oversized = b'{"protocol_version":"1.0","id":"req_big","method":"agent.echo","params":{"message":"' + b"a" * 200 + b'"}}'
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(oversized, max_bytes=128)
    assert exc_info.value.code == ErrorCode.MESSAGE_TOO_LARGE


def test_parse_incompatible_major_version_preserves_request_id() -> None:
    line = b'{"protocol_version":"2.0","id":"req_v2","method":"system.health","params":{}}'
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(line)
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_PROTOCOL_VERSION
    assert exc_info.value.request_id == "req_v2"


def test_parse_rejects_extra_envelope_fields() -> None:
    line = b'{"protocol_version":"1.0","id":"req_extra","method":"system.health","unexpected":1}'
    with pytest.raises(IpcProtocolError) as exc_info:
        parse_request_line(line)
    assert exc_info.value.code == ErrorCode.INVALID_REQUEST
    assert exc_info.value.request_id == "req_extra"
