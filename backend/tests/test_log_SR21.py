"""SR-21 / AGENTS.md section 8 item 1: library logs carry codes only.

uvicorn and starlette log free text (exception messages, request lines,
addresses). They are routed through a handler that keeps the logger name,
the level and the exception type name, and drops the message.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import pytest

from app.core.log import route_library_logs

CANARY = "CANARY-LIBRARY-LOG-91c2"
LIBRARY_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi", "starlette")


@pytest.fixture
def routed() -> Iterator[None]:
    root = logging.getLogger()
    saved_root = (list(root.handlers), root.level)
    saved = {
        name: (
            list(logging.getLogger(name).handlers),
            logging.getLogger(name).level,
            logging.getLogger(name).propagate,
        )
        for name in LIBRARY_LOGGERS
    }
    route_library_logs()
    try:
        yield
    finally:
        root.handlers[:] = saved_root[0]
        root.setLevel(saved_root[1])
        for name, (handlers, level, propagate) in saved.items():
            logger = logging.getLogger(name)
            logger.handlers[:] = handlers
            logger.setLevel(level)
            logger.propagate = propagate


def _lines(err: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in err.splitlines() if line.strip()]


@pytest.mark.usefixtures("routed")
def test_SR21_library_error_is_logged_as_codes_without_its_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    try:
        raise ValueError(CANARY)
    except ValueError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application %s", CANARY)
    err = capsys.readouterr().err
    assert CANARY not in err
    [record] = _lines(err)
    assert record["code"] == "library_log"
    assert record["level"] == "error"
    assert record["logger"] == "uvicorn.error"
    assert record["exception"] == "ValueError"


@pytest.mark.usefixtures("routed")
@pytest.mark.parametrize("name", ["uvicorn.access", "starlette", "some.other.library"])
def test_SR21_every_library_logger_is_routed(capsys: pytest.CaptureFixture[str], name: str) -> None:
    logging.getLogger(name).warning("client said %s", CANARY)
    err = capsys.readouterr().err
    assert CANARY not in err
    [record] = _lines(err)
    assert (record["code"], record["level"], record["logger"]) == ("library_log", "warning", name)
    assert "exception" not in record


@pytest.mark.usefixtures("routed")
def test_SR21_library_info_chatter_is_not_logged(capsys: pytest.CaptureFixture[str]) -> None:
    logging.getLogger("uvicorn.error").info("Uvicorn running on %s", CANARY)
    assert capsys.readouterr().err == ""
