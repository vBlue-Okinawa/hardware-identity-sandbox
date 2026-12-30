"""Logging setup and diagnostic helpers. Logs never include raw identifier values."""

from __future__ import annotations

import logging
import sys
import uuid
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Deque

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class MemoryLogHandler(logging.Handler):
    """Keep recent formatted log lines in memory for the Diagnostics page."""

    def __init__(self, maxlen: int = 300) -> None:
        super().__init__(level=logging.INFO)
        self._lines: Deque[str] = deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._lines.append(self.format(record))
        except Exception:  # pragma: no cover - logging must never crash the app
            self.handleError(record)

    def lines(self) -> list[str]:
        return list(self._lines)


def configure_logging(log_dir: Path, *, console: bool = False) -> tuple[logging.Logger, MemoryLogHandler]:
    """Create a dedicated logger with a rotating file and memory buffer.

    Each service gets its own logger name. This keeps two services from
    closing each other's log files when they stop.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"hw_identity_sandbox.{uuid.uuid4().hex}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)

    file_handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    memory_handler = MemoryLogHandler()
    memory_handler.setFormatter(formatter)
    logger.addHandler(memory_handler)

    if console and sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setLevel(logging.WARNING)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return logger, memory_handler


def close_logging(logger: logging.Logger) -> None:
    """Close and remove all handlers so log files are released on Windows."""
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    try:
        logging.Logger.manager.loggerDict.pop(logger.name, None)
    except Exception:
        pass


def shorten_session_id(session_id: str) -> str:
    """Return a short, readable session tag for the interface."""
    compact = session_id.replace("-", "")
    return compact[:8].upper()
