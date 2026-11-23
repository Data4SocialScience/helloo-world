"""Structured logs: one JSON object per line on stderr.

AGENTS.md section 8 item 1 and SR-21: logs carry ids and codes only. Callers
pass event codes, setting names, rule text written in code, and numbers;
never message text, reply wording, aliases, free text or setting values.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Literal

Level = Literal["info", "warning", "error"]
Field = str | int | bool


def log_event(code: str, level: Level = "info", **fields: Field) -> None:
    record: dict[str, Field] = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "level": level,
        "code": code,
    }
    record.update(fields)
    sys.stderr.write(json.dumps(record, ensure_ascii=True) + "\n")
    sys.stderr.flush()


class CodesOnlyHandler(logging.Handler):
    """Writes a library log record as codes only: the logger name, the level
    and the exception type name. The message, its arguments and the traceback
    are dropped, because libraries put free text there (SR-21)."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.levelno >= logging.ERROR:
                level: Level = "error"
            elif record.levelno >= logging.WARNING:
                level = "warning"
            else:
                level = "info"
            fields: dict[str, Field] = {"logger": record.name}
            if record.exc_info and record.exc_info[0] is not None:
                fields["exception"] = record.exc_info[0].__name__
            log_event("library_log", level, **fields)
        except Exception:  # noqa: BLE001 - logging must never raise
            self.handleError(record)

    def handleError(self, record: logging.LogRecord) -> None:
        # The default prints the record's message and arguments to stderr.
        return None


# Loggers that uvicorn and starlette configure or write to.
_LIBRARY_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi", "starlette")


def route_library_logs() -> None:
    """Route every standard-library log record through CodesOnlyHandler.

    Warnings and errors only: library information messages carry nothing a
    code can say. Library loggers lose their own handlers and propagate to
    the root logger, so nothing reaches Python's last-resort handler, which
    would print the message text.
    """
    root = logging.getLogger()
    root.handlers[:] = [CodesOnlyHandler()]
    root.setLevel(logging.WARNING)
    for name in _LIBRARY_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.setLevel(logging.NOTSET)
        logger.propagate = True
