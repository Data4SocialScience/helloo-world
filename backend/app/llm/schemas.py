"""Strict output schemas, one per task, and the closed lists that come in with
each call. No clinical list is held in code (founder record 11)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.llm.tasks import Task


@dataclass(frozen=True)
class ClosedLists:
    """Allowed values for one call, from reviewed data. An empty set allows
    nothing."""

    tiers: frozenset[str] = field(default_factory=frozenset)
    rule_ids: frozenset[str] = field(default_factory=frozenset)
    trigger_codes: frozenset[str] = field(default_factory=frozenset)
    resolution_options: frozenset[str] = field(default_factory=frozenset)
    intents: frozenset[str] = field(default_factory=frozenset)
    facts: frozenset[str] = field(default_factory=frozenset)
    child_refs: frozenset[str] = field(default_factory=frozenset)
    event_types: frozenset[str] = field(default_factory=frozenset)
    card_ids: frozenset[str] = field(default_factory=frozenset)
    claim_ids: frozenset[str] = field(default_factory=frozenset)


class InvalidAnswer(Exception):
    """Carries error type codes only: never a value or a field path."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        super().__init__(",".join(codes))
        self.codes = codes


def output_schema(tasks: Sequence[Task], lists: ClosedLists) -> str:
    raise NotImplementedError


def parse_answer(text: str, tasks: Sequence[Task], lists: ClosedLists) -> dict[Task, BaseModel]:
    """The whole answer is valid, or InvalidAnswer. Never a partial result."""
    raise NotImplementedError
