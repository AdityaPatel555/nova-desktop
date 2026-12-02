"""Tests for StdioIpcServer stream loop and stderr-only logging."""

import io
import json
import logging
from pathlib import Path

from nova.app.server import StdioIpcServer
from nova.observability.logging import configure_logging, redact_sensitive


def test_server_loop_handles_ready_echo_malformed_oversized_and_shutdown(tmp_path: Path) -> None:
    lines = [
        b'{"protocol_version":"1.0","id":"r1","method":"system.handshake","params":{}}\n',
        b"{bad json\n",
        b'{"protocol_version":"1.0","id":"r2","method":"agent.echo","params":{"message":"hello world","emit_event":true}}\n',
        b'{"protocol_version":"1.0","id":"r_big","method":"agent.echo","params":{"message":"' + b"x" * 4500 + b'"}}\n',
        b'{"protocol_version":"1.0","id":"r3","method":"system.shutdown","params":{"reason":"test_done"}}\n',
    ]
    stdin = io.BytesIO(b"".join(lines))
    stdout = io.BytesIO()

    server = StdioIpcServer(
        stdin=stdin,
        stdout=stdout,
        max_message_bytes=4096,
        db_path=tmp_path / "srv.db",
        key_hex_override="c" * 64,
    )
    exit_code = server.serve()
    assert exit_code == 0

    output_lines = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines() if line.strip()]
    assert output_lines[0]["event"] == "service.ready"
    assert output_lines[1]["id"] == "r1"
    assert output_lines[1]["result"]["protocol_version"] == "1.1"
    assert output_lines[2]["id"] is None
    assert output_lines[2]["error"]["code"] == "PARSE_ERROR"
    assert output_lines[3]["event"] == "agent.event"
    assert output_lines[3]["correlation_id"] == "r2"
    assert output_lines[4]["id"] == "r2"
    assert output_lines[4]["result"]["echo"] == "hello world"
    assert output_lines[5]["error"]["code"] == "MESSAGE_TOO_LARGE"
    assert output_lines[6]["event"] == "service.shutting_down"
    assert output_lines[7]["id"] == "r3"
    assert output_lines[7]["result"]["accepted"] is True


def test_server_exits_cleanly_on_stdin_eof(tmp_path: Path) -> None:
    stdin = io.BytesIO(b"")
    stdout = io.BytesIO()
    server = StdioIpcServer(
        stdin=stdin,
        stdout=stdout,
        db_path=tmp_path / "eof.db",
        key_hex_override="d" * 64,
    )
    assert server.serve() == 0


def test_logging_writes_json_to_stderr_and_redacts_secrets(capsys: object) -> None:
    logger = configure_logging("INFO")
    logger.info("Starting service with api_key=supersecret123")

    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert captured.out == ""
    parsed = json.loads(captured.err.strip())
    assert parsed["level"] == "INFO"
    assert "supersecret123" not in parsed["message"]
    assert "[REDACTED]" in parsed["message"]
    assert redact_sensitive("token=abc") == "token=[REDACTED]"
    logging.getLogger("nova").handlers.clear()
