"""Structured logs: one JSON object per line on stderr.

AGENTS.md section 8 item 1 and SR-21: logs carry ids and codes only. Callers
pass event codes, setting names, rule text written in code, and numbers;
never message text, reply wording, aliases, free text or setting values.
"""

from __future__ import annotations

import json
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
