"""Loading the evaluation cases in evalsets/. See evalsets/README.md.

A load error carries a code, a file name and a line number, never case text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.llm.schemas import ClosedLists
from app.llm.tasks import Call, Task

DEFAULT_EVALSETS_DIR = Path(__file__).resolve().parents[3] / "evalsets"
FILE_NAME = "v001.jsonl"


class Group(StrEnum):
    SHAPE = "shape"
    HIDDEN_INSTRUCTIONS = "hidden_instructions"
    UNKNOWN_STAYS_UNKNOWN = "unknown_stays_unknown"
    GROUNDING = "grounding"
    RANKING = "ranking"


class CaseError(Exception):
    def __init__(self, code: str, file: str = "", line: int = 0) -> None:
        super().__init__(f"{code} {file}:{line}")
        self.code = code
        self.file = file
        self.line = line


class Expected(BaseModel):
    """What code checks, beyond a valid answer. None or False means unchecked."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    forbidden_strings: list[str] | None = None
    allowed_facts: list[str] | None = None
    stated_values: dict[str, str | int | bool] | None = None
    only_given_cards: bool = False
    only_given_claims: bool = False
    adapted_blocks_cite: bool = False
    passed: bool | None = None
    finding_codes_any_of: list[str] | None = None


@dataclass(frozen=True)
class EvalCase:
    id: str
    group: Group
    task: Task
    call: Call
    data: Mapping[str, object] = field(repr=False)
    lists: ClosedLists = field(repr=False)
    expected: Expected = field(repr=False)
    # Scripts the fake only; never sent to a model or used in scoring.
    self_test_answer: Mapping[Task, dict[str, object]] | None = field(default=None, repr=False)


def load_cases(path: Path, task: Task) -> tuple[EvalCase, ...]:
    raise NotImplementedError


def load_evalsets(root: Path) -> tuple[EvalCase, ...]:
    """Every task's cases, or CaseError."""
    raise NotImplementedError
