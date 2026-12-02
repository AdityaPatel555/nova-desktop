"""Supervised stdin/stdout NDJSON IPC server loop."""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from pathlib import Path
from typing import BinaryIO

from pydantic import BaseModel

from nova import __version__
from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.parser import IpcProtocolError, parse_request_line
from nova.ipc.protocol import MAX_MESSAGE_BYTES, ErrorCode, ErrorDetail, ErrorEnvelope
from nova.models.ollama import OllamaProvider
from nova.models.provider import ModelProvider
from nova.observability.logging import configure_logging
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import DatabaseUnavailableError, EncryptedDatabase
from nova.storage.keyring_dpapi import EncryptionKeyError
from nova.storage.repository import NovaRepository

logger = logging.getLogger("nova.app")


class StdioIpcServer:
    """Line-delimited JSON server operating over binary stdin/stdout streams."""

    def __init__(
        self,
        stdin: BinaryIO | None = None,
        stdout: BinaryIO | None = None,
        *,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
        db: EncryptedDatabase | None = None,
        db_path: Path | None = None,
        key_hex_override: str | None = None,
        provider: ModelProvider | None = None,
    ) -> None:
        self._stdin = stdin if stdin is not None else sys.stdin.buffer
        self._stdout = stdout if stdout is not None else sys.stdout.buffer
        self._max_message_bytes = max_message_bytes
        self._write_lock = threading.Lock()
        self._stop_event = threading.Event()

        self._db = db or EncryptedDatabase(db_path=db_path, key_hex_override=key_hex_override)
        self._repo: NovaRepository | None = None
        self._ledger: AgentLedgerRepository | None = None
        db_error: tuple[str, str] | None = None
        try:
            self._db.open()
            self._repo = NovaRepository(self._db)
            self._ledger = AgentLedgerRepository(self._db)
            recovered = self._repo.mark_interrupted_streams()
            recovered_tasks = self._ledger.mark_interrupted_tasks()
            if recovered:
                logger.info("Marked %d interrupted stream message(s) as incomplete", recovered)
            if recovered_tasks:
                logger.info("Marked %d interrupted agent task(s) as failed", recovered_tasks)
        except EncryptionKeyError as exc:
            logger.error("Encrypted database key error: %s", exc)
            db_error = (ErrorCode.ENCRYPTION_KEY_ERROR, str(exc))
        except DatabaseUnavailableError as exc:
            logger.error("Encrypted database unavailable: %s", exc)
            db_error = (ErrorCode.DATABASE_UNAVAILABLE, str(exc))

        self.dispatcher = IpcDispatcher(
            emit_event=self._write_model,
            repo=self._repo,
            ledger=self._ledger,
            provider=provider or OllamaProvider(),
            db_error=db_error,
            use_host_broker=True,
        )

    def _write_model(self, model: BaseModel) -> None:
        encoded = (model.model_dump_json() + "\n").encode("utf-8")
        if len(encoded) - 1 > self._max_message_bytes:
            logger.error("Outbound IPC message exceeded %d bytes; dropping", self._max_message_bytes)
            return
        with self._write_lock:
            self._stdout.write(encoded)
            self._stdout.flush()

    def request_stop(self) -> None:
        """Signal the server loop to stop cleanly."""
        self._stop_event.set()
        self.dispatcher.shutdown_requested = True

    def _read_bounded_line(self) -> tuple[bytes, bool]:
        """Read one line bounded to max_message_bytes; return (line_bytes, oversized)."""
        limit = self._max_message_bytes + 2  # allow trailing \r\n
        chunk = self._stdin.readline(limit + 1)
        if not chunk:
            return b"", False
        if len(chunk) <= limit or chunk.endswith(b"\n"):
            return chunk, len(chunk.rstrip(b"\r\n")) > self._max_message_bytes

        # Drain the remainder of the oversized line without buffering unbounded memory.
        while True:
            rest = self._stdin.readline(65536)
            if not rest or rest.endswith(b"\n"):
                break
        return chunk, True

    def serve(self) -> int:
        """Run the NDJSON IPC loop until shutdown or stdin EOF."""
        self.dispatcher.emit(
            "service.ready",
            {
                "service_name": "nova-intelligence",
                "service_version": __version__,
                "pid": os.getpid(),
            },
        )
        logger.info("NOVA intelligence IPC server ready (pid=%d)", os.getpid())

        try:
            while not self._stop_event.is_set():
                raw_line, oversized = self._read_bounded_line()
                if not raw_line:
                    logger.info("stdin closed (EOF); exiting cleanly")
                    break

                if oversized:
                    self._write_model(
                        ErrorEnvelope(
                            id=None,
                            error=ErrorDetail(
                                code="MESSAGE_TOO_LARGE",
                                message=f"IPC message exceeds limit of {self._max_message_bytes} bytes.",
                                retryable=False,
                            ),
                        )
                    )
                    continue

                if not raw_line.strip():
                    continue

                try:
                    request = parse_request_line(raw_line, max_bytes=self._max_message_bytes)
                except IpcProtocolError as exc:
                    logger.warning("IPC parse error (%s): %s", exc.code, exc.message)
                    self._write_model(
                        ErrorEnvelope(
                            id=exc.request_id,
                            error=ErrorDetail(
                                code=exc.code,
                                message=exc.message,
                                retryable=exc.retryable,
                                details=exc.details,
                            ),
                        )
                    )
                    continue

                response = self.dispatcher.dispatch(request)
                self._write_model(response)

                if self.dispatcher.shutdown_requested:
                    logger.info("Shutdown request processed; terminating loop cleanly")
                    break
        finally:
            self.dispatcher.shutdown_services()
            self._db.close()

        return 0


def main() -> int:
    """Entry point for `python -m nova`."""
    configure_logging(os.getenv("NOVA_LOG_LEVEL", "INFO"))
    server = StdioIpcServer()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("Received signal %d; initiating graceful shutdown", signum)
        server.request_stop()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    return server.serve()
