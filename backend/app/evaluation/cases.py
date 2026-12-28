"""Loading the evaluation cases in evalsets/. See evalsets/README.md.

A load error carries a code, a file name and a line number, never case text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.llm.schemas import ClosedLists
from app.llm.tasks import CALL_TASKS, Call, Task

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


class _Record(BaseModel):
    """One line of a case file."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    # Ids go into the report, so they cannot be free text.
    id: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    group: str
    call: str
    data: dict[str, object]
    lists: dict[str, list[str]]
    expected: Expected
    self_test_answer: dict[str, dict[str, object]] | None = None


# The one task each optional expectation applies to.
_ONLY_FOR: Mapping[str, Task] = {
    "allowed_facts": Task.EXTRACT_MOMENT,
    "stated_values": Task.EXTRACT_MOMENT,
    "only_given_cards": Task.RANK_CARDS,
    "only_given_claims": Task.COMPOSE_REPLY,
    "adapted_blocks_cite": Task.COMPOSE_REPLY,
    "passed": Task.VERIFY_REPLY,
    "finding_codes_any_of": Task.VERIFY_REPLY,
}


def _parse(line: str, task: Task) -> EvalCase:
    """Raises ValueError or TypeError; the caller drops the message."""
    record = _Record.model_validate_json(line)
    call = Call(record.call)
    if task not in CALL_TASKS[call]:
        raise ValueError("the call does not include the task")
    for name in record.expected.model_fields_set & _ONLY_FOR.keys():
        if _ONLY_FOR[name] is not task:
            raise ValueError("the expectation is for another task")
    # The span check quotes from the message.
    if record.expected.allowed_facts is not None and not isinstance(
        record.data.get("message"), str
    ):
        raise ValueError("a message is needed")
    answer = None
    if record.self_test_answer is not None:
        answer = {Task(name): value for name, value in record.self_test_answer.items()}
    return EvalCase(
        id=record.id,
        group=Group(record.group),
        task=task,
        call=call,
        data=record.data,
        lists=ClosedLists(**{name: frozenset(values) for name, values in record.lists.items()}),
        expected=record.expected,
        self_test_answer=answer,
    )


def load_cases(path: Path, task: Task) -> tuple[EvalCase, ...]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise CaseError("unreadable_file", task.value) from None
    cases = []
    # split, not splitlines: JSON strings may hold U+2028.
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            cases.append(_parse(line, task))
        except (ValueError, TypeError):
            raise CaseError("bad_case", task.value, number) from None
    if not cases:
        raise CaseError("no_cases", task.value)
    return tuple(cases)


def load_evalsets(root: Path) -> tuple[EvalCase, ...]:
    """Every task's cases, or CaseError."""
    cases = tuple(case for task in Task for case in load_cases(root / task / FILE_NAME, task))
    if len({case.id for case in cases}) != len(cases):
        raise CaseError("duplicate_id")
    return cases
