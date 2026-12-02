"""Regression tests for Remediation C: chunked streaming and bounded file reads."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from nova.models.provider import CancellationToken
from nova.security.policy import normalize_approved_roots
from nova.tools import file_tools
from nova.tools.file_tools import FileReadInput, file_read_handler
from nova.tools.registry import ToolExecutionContext


def _ctx(ws: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        task_id="task_read_1",
        invocation_id="inv_read_1",
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=ws,
        cancel_token=CancellationToken(),
    )


def test_small_file_line_ranges_fencing_and_secret_redaction(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    body = "line1\nline2 secret=sk-abcdef1234567890123456\nline3\nline4\n"
    p = ws / "notes.txt"
    p.write_bytes(body.encode("utf-8"))
    expected_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()

    out_all = file_read_handler(FileReadInput(path="notes.txt", start_line=1, end_line=10, max_bytes=4096), _ctx(ws))
    assert out_all.total_lines == 4
    assert out_all.start_line == 1
    assert out_all.end_line == 4
    assert out_all.truncated is False
    assert out_all.sha256 == expected_sha
    assert "[BEGIN_UNTRUSTED_TOOL_OUTPUT" in out_all.content
    assert "[REDACTED_SECRET]" in out_all.content
    assert "sk-abcdef1234567890123456" not in out_all.content

    out_mid = file_read_handler(FileReadInput(path="notes.txt", start_line=2, end_line=3, max_bytes=4096), _ctx(ws))
    assert out_mid.start_line == 2
    assert out_mid.end_line == 3
    assert out_mid.total_lines == 4
    assert out_mid.truncated is True
    assert "line3" in out_mid.content
    assert "line4" not in out_mid.content

    empty = ws / "empty.txt"
    empty.write_text("", encoding="utf-8")
    out_empty = file_read_handler(FileReadInput(path="empty.txt"), _ctx(ws))
    assert out_empty.total_lines == 0
    assert out_empty.truncated is False
    assert out_empty.sha256 == hashlib.sha256(b"").hexdigest()


def test_large_file_streams_without_read_bytes_and_enforces_max_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    line = ("0123456789abcdef" * 4) + "\n"
    raw = (line * 45_000).encode("utf-8")  # ~2.9 MB text file
    big = ws / "big.log"
    big.write_bytes(raw)
    expected_sha = hashlib.sha256(raw).hexdigest()

    def _forbid_read_bytes(_self: Path) -> bytes:
        raise AssertionError("Path.read_bytes must not be used for bounded streaming reads")

    monkeypatch.setattr(Path, "read_bytes", _forbid_read_bytes)

    out = file_read_handler(FileReadInput(path="big.log", start_line=5, end_line=25, max_bytes=512), _ctx(ws))
    assert out.total_lines == 45_000
    assert out.start_line == 5
    assert out.end_line == 25
    assert out.truncated is True
    assert out.sha256 == expected_sha
    assert "... [truncated]" in out.content

    # Exceeding MAX_STREAM_READ_BYTES fails closed cleanly without returning misleading metadata
    monkeypatch.setattr(file_tools, "MAX_STREAM_READ_BYTES", 1024 * 1024)
    with pytest.raises(ValueError, match="exceeds maximum allowed read limit"):
        file_read_handler(FileReadInput(path="big.log"), _ctx(ws))


def test_utf8_multibyte_boundaries_across_chunks_and_byte_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    # Force tiny read chunks (17 bytes) and CRLF split boundaries across 4-byte emoji + CJK
    monkeypatch.setattr(file_tools, "_READ_CHUNK_SIZE", 17)

    text = "alpha 🚀日本語テスト\r\nbeta ééé 🚀🚀🚀\r\ngamma final line\n"
    raw = text.encode("utf-8")
    p = ws / "utf8.txt"
    p.write_bytes(raw)

    # Cut right inside multibyte characters near max_bytes=256 (minimum Field bound)
    long_utf8 = ("🚀日本語é" * 60) + "\nsecond\n"
    p2 = ws / "utf8_long.txt"
    p2.write_bytes(long_utf8.encode("utf-8"))

    out1 = file_read_handler(FileReadInput(path="utf8.txt", start_line=1, end_line=10, max_bytes=1024), _ctx(ws))
    assert out1.total_lines == 3
    assert out1.sha256 == hashlib.sha256(raw).hexdigest()
    assert "\ufffd" not in out1.content
    assert "🚀日本語テスト" in out1.content

    out2 = file_read_handler(FileReadInput(path="utf8_long.txt", start_line=1, end_line=5, max_bytes=256), _ctx(ws))
    assert out2.truncated is True
    assert "\ufffd" not in out2.content
    assert "... [truncated]" in out2.content


def test_binary_rejection_and_concurrent_file_modification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    bfile = ws / "blob.bin"
    bfile.write_bytes((b"header text " * 200) + b"\x00\xff\x00" + (b"tail" * 200))

    with pytest.raises(ValueError, match="binary"):
        file_read_handler(FileReadInput(path="blob.bin"), _ctx(ws))

    # Simulate file growing beyond stream limit after initial fstat
    growing = ws / "growing.log"
    growing.write_text("short initial\n", encoding="utf-8")
    monkeypatch.setattr(file_tools, "MAX_STREAM_READ_BYTES", 500)

    orig_read = os.read
    calls = 0

    def _growing_read(fd: int, n: int) -> bytes:
        nonlocal calls
        calls += 1
        data = orig_read(fd, n)
        if calls == 1:
            return b"x" * 600
        return data

    monkeypatch.setattr(os, "read", _growing_read)
    with pytest.raises(ValueError, match="grew beyond maximum allowed read limit"):
        file_read_handler(FileReadInput(path="growing.log"), _ctx(ws))

    # Simulate file truncating mid-stream: sha256 matches exact bytes read, zero crash
    monkeypatch.setattr(file_tools, "MAX_STREAM_READ_BYTES", 1024 * 1024)
    shrinking = ws / "shrink.log"
    shrinking.write_text("lineA\nlineB\nlineC\n", encoding="utf-8")
    shrink_calls = 0

    def _shrink_read(fd: int, n: int) -> bytes:
        nonlocal shrink_calls
        shrink_calls += 1
        if shrink_calls == 1:
            return b"lineA\n"
        return b""

    monkeypatch.setattr(os, "read", _shrink_read)
    out_shrink = file_read_handler(FileReadInput(path="shrink.log", start_line=1, end_line=10), _ctx(ws))
    assert out_shrink.total_lines == 1
    assert out_shrink.sha256 == hashlib.sha256(b"lineA\n").hexdigest()
