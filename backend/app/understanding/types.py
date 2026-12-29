"""Core types for T7 understanding and the five-state epistemic fact model.

Unknown, unclear, contradicted, and declined facts never evaluate as false
(R8, TD section 5). Under the founder's 29 Dec 2026 condition on D51, a
volunteered remark that lowers concern stays tagged as volunteered and never
satisfies a safety-critical card condition or clears an open safety concern.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

ConditionKind = Literal["safety_critical", "applicability", "personalisation"]
ConditionOperator = Literal["eq", "in", "gte", "lte", "exists"]
FactValue = str | int | bool | tuple[str, ...]


class TriBool(StrEnum):
    """Three-valued condition truth value; forbids implicit Python bool()."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError("TriBool has no implicit truthiness; compare explicitly")


class FactOrigin(StrEnum):
    """How a known fact entered the turn or incident (DECISION_PENDING: D51)."""

    PROMPTED_TAP = "prompted_tap"
    PROMPTED_TEXT = "prompted_text"
    VOLUNTEERED = "volunteered"
    PROFILE_OR_HOUSEHOLD = "profile_or_household"


@dataclass(frozen=True)
class SafetyClearance:
    """Issued only after T6 input safety completed without switching to F03."""

    cleared: bool
    held_tier: Literal["none", "concern"] = "none"

    def __post_init__(self) -> None:
        if self.cleared is not True or self.held_tier not in ("none", "concern"):
            raise ValueError("routine understanding requires valid safety clearance")


@dataclass(frozen=True)
class SpanRange:
    """Zero-based half-open Unicode codepoint range [start, end) in message.text."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise ValueError("span offsets must be integers")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("span offsets must satisfy 0 <= start < end")


class _NoBool:
    def __bool__(self) -> bool:
        raise TypeError("FactState has no implicit truthiness; inspect state explicitly")


@dataclass(frozen=True)
class Known(_NoBool):
    """A verified stated or profile-derived fact (SR-21: repr hides value)."""

    value: FactValue = field(repr=False)
    origin: FactOrigin
    span: SpanRange | None = None
    question_version_id: UUID | None = None
    prompt_id: UUID | None = None

    def __repr__(self) -> str:
        return f"Known(origin={self.origin.value!r})"

    @property
    def is_answered_question(self) -> bool:
        return self.origin in (FactOrigin.PROMPTED_TAP, FactOrigin.PROMPTED_TEXT)

    @property
    def is_volunteered(self) -> bool:
        return self.origin is FactOrigin.VOLUNTEERED


@dataclass(frozen=True)
class Unknown(_NoBool):
    reason: Literal[
        "not_stated",
        "unverified_span",
        "type_mismatch",
        "single_word_unanchored",
        "expired",
        "stale_household",
        "call_failed",
    ] = "not_stated"


@dataclass(frozen=True)
class Unclear(_NoBool):
    reason: Literal[
        "model_uncertain",
        "negation_clipped",
        "ambiguous_prompt_reply",
        "hypothetical_or_hearsay",
    ]
    span: SpanRange | None = None


@dataclass(frozen=True)
class Contradicted(_NoBool):
    reason: Literal[
        "duplicate_conflict",
        "age_mismatch",
        "caregiver_conflict",
        "prior_answer_conflict",
    ]


@dataclass(frozen=True)
class Declined(_NoBool):
    prompt_id: UUID
    question_version_id: UUID


FactState = Known | Unknown | Unclear | Contradicted | Declined


@dataclass(frozen=True)
class CardConditionSpec:
    kind: ConditionKind
    fact_key: str
    operator: ConditionOperator
    value: str | int | float | bool | tuple[str, ...] | None
    exclusion: bool = False
    question_version_id: UUID | None = None


@dataclass(frozen=True)
class ConditionOutcome:
    predicate: TriBool
    card_effect: Literal[
        "pass",
        "exclude",
        "hold_needs_question",
        "use_general_variant",
        "ignore_personalisation",
    ]
    fact_origin: FactOrigin | None
    volunteered_blocked_safety_unlock: bool = False


@dataclass(frozen=True)
class IncidentFactMemory:
    """Per-(conversation, incident, child) memory of verified facts across turns.

    DECISION_PENDING: D51 - volunteered facts stay marked VOLUNTEERED and cannot
    unlock safety-critical conditions; a prompted answer upgrades the entry.
    """

    conversation_id: UUID
    incident_id: UUID
    child_id: UUID
    facts: Mapping[str, FactState] = field(default_factory=dict, repr=False)

    def state_of(self, fact_key: str) -> FactState:
        raise NotImplementedError

    def merge_turn(
        self,
        turn_facts: Mapping[str, FactState],
        *,
        active_conversation_id: UUID,
        active_incident_id: UUID,
        active_child_id: UUID,
    ) -> IncidentFactMemory:
        raise NotImplementedError


@dataclass(frozen=True)
class HouseholdFactRecord:
    kind: Literal["other_caregivers", "practical_constraints"]
    values: tuple[str, ...] = field(repr=False)
    reporter_id: UUID = field(repr=False)
    confirmed_at: datetime = field(repr=False)


def evaluate_condition_fact(state: FactState, condition: CardConditionSpec) -> ConditionOutcome:
    raise NotImplementedError


def may_ask_clarification(state: FactState, condition: CardConditionSpec) -> bool:
    raise NotImplementedError


def resolve_household_facts(
    records: tuple[HouseholdFactRecord, ...],
    *,
    now: datetime,
    stale_after_days: int,
) -> dict[str, FactState]:
    raise NotImplementedError
