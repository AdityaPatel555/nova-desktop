"""Structured JSON logging strictly targeting stderr."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*([^\s,;\"']+)"
)


def redact_sensitive(text: str) -> str:
    """Redact common secret key-value patterns from log strings."""
    return _SECRET_PATTERN.sub(r"\1=[REDACTED]", text)


class StderrJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON for stderr."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive(record.getMessage()),
        }
        correlation_id = getattr(record, "correlation_id", None)
        if correlation_id:
            payload["correlation_id"] = correlation_id
        if record.exc_info:
            payload["exception"] = redact_sensitive(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure root nova logger to write JSON strictly to sys.stderr."""
    logger = logging.getLogger("nova")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    # Replace existing handlers to avoid duplicate emissions in tests/restarts.
    logger.handlers.clear()
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(StderrJsonFormatter())
    logger.addHandler(handler)
    return logger
