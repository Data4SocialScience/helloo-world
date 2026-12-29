"""Core types for T7 understanding and the five-state epistemic fact model.

Unknown, unclear, contradicted, and declined facts never evaluate as false
(R8, TD section 5). Under the founder's 29 Dec 2026 condition on D51, a
volunteered remark that lowers concern stays tagged as volunteered and never
satisfies a safety-critical card condition or clears an open safety concern.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal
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
        return self.facts.get(fact_key, Unknown("not_stated"))

    def merge_turn(
        self,
        turn_facts: Mapping[str, FactState],
        *,
        active_conversation_id: UUID,
        active_incident_id: UUID,
        active_child_id: UUID,
        fact_registry: Mapping[str, Any] | None = None,
    ) -> IncidentFactMemory:
        _ = fact_registry
        same_scope = (
            active_conversation_id,
            active_incident_id,
            active_child_id,
        ) == (self.conversation_id, self.incident_id, self.child_id)
        merged: dict[str, FactState] = dict(self.facts) if same_scope else {}

        for key, incoming in turn_facts.items():
            if isinstance(incoming, Unknown) and incoming.reason == "not_stated" and key in merged:
                continue
            existing = merged.get(key)
            if isinstance(existing, Known) and existing.is_answered_question:
                if isinstance(incoming, Known) and incoming.is_volunteered:
                    if type(incoming.value) is type(existing.value) and (
                        incoming.value == existing.value
                    ):
                        continue
                    merged[key] = Contradicted("prior_answer_conflict")
                    continue
            if isinstance(existing, Declined):
                if not (isinstance(incoming, Known) and incoming.is_answered_question):
                    continue
            merged[key] = incoming

        return IncidentFactMemory(
            conversation_id=active_conversation_id,
            incident_id=active_incident_id,
            child_id=active_child_id,
            facts=MappingProxyType(merged),
        )


@dataclass(frozen=True)
class HouseholdFactRecord:
    kind: Literal["other_caregivers", "practical_constraints"]
    values: tuple[str, ...] = field(repr=False)
    reporter_id: UUID = field(repr=False)
    confirmed_at: datetime = field(repr=False)


def _strict_equals(left: object, right: object) -> bool:
    if type(left) is bool or type(right) is bool:
        return type(left) is bool and type(right) is bool and left is right
    if type(left) is int and isinstance(right, (int, float)) and type(right) is not bool:
        return left == right
    return type(left) is type(right) and left == right


def _evaluate_known_predicate(
    value: FactValue,
    operator: ConditionOperator,
    target: str | int | float | bool | tuple[str, ...] | None,
) -> bool:
    if operator == "exists":
        return True
    if operator == "eq":
        return _strict_equals(value, target)
    if operator == "in":
        if isinstance(target, tuple):
            if isinstance(value, tuple):
                return any(_strict_equals(item, allowed) for item in value for allowed in target)
            return any(_strict_equals(value, allowed) for allowed in target)
        if isinstance(value, tuple) and type(target) is str:
            return target in value
        return False
    if operator == "gte":
        if type(value) is int and isinstance(target, (int, float)) and type(target) is not bool:
            return value >= target
        return False
    if operator == "lte":
        if type(value) is int and isinstance(target, (int, float)) and type(target) is not bool:
            return value <= target
        return False
    return False


def _non_known_effect(
    kind: ConditionKind,
) -> Literal["hold_needs_question", "use_general_variant", "ignore_personalisation"]:
    if kind == "safety_critical":
        return "hold_needs_question"
    if kind == "applicability":
        return "use_general_variant"
    return "ignore_personalisation"


def evaluate_condition_fact(state: FactState, condition: CardConditionSpec) -> ConditionOutcome:
    if not isinstance(state, Known):
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect=_non_known_effect(condition.kind),
            fact_origin=None,
            volunteered_blocked_safety_unlock=False,
        )

    matched = _evaluate_known_predicate(state.value, condition.operator, condition.value)
    raw_predicate = TriBool.TRUE if matched else TriBool.FALSE
    would_exclude = matched if condition.exclusion else (not matched)

    # DECISION_PENDING: D51 (29 Dec 2026 founder condition on Decision 6).
    # A volunteered remark that raises concern counts immediately, while one that
    # lowers concern never unlocks a safety-critical card hold.
    if condition.kind == "safety_critical" and state.origin is FactOrigin.VOLUNTEERED:
        if would_exclude:
            return ConditionOutcome(
                predicate=raw_predicate,
                card_effect="exclude",
                fact_origin=state.origin,
                volunteered_blocked_safety_unlock=False,
            )
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect="hold_needs_question",
            fact_origin=state.origin,
            volunteered_blocked_safety_unlock=True,
        )

    if not would_exclude:
        return ConditionOutcome(
            predicate=raw_predicate,
            card_effect="pass",
            fact_origin=state.origin,
            volunteered_blocked_safety_unlock=False,
        )

    if condition.kind == "personalisation":
        failed_effect: Literal["exclude", "ignore_personalisation"] = "ignore_personalisation"
    else:
        failed_effect = "exclude"
    return ConditionOutcome(
        predicate=raw_predicate,
        card_effect=failed_effect,
        fact_origin=state.origin,
        volunteered_blocked_safety_unlock=False,
    )


def may_ask_clarification(state: FactState, condition: CardConditionSpec) -> bool:
    if isinstance(state, Declined):
        return False
    if isinstance(state, Known):
        return evaluate_condition_fact(state, condition).volunteered_blocked_safety_unlock
    return True


def resolve_household_facts(
    records: tuple[HouseholdFactRecord, ...],
    *,
    now: datetime,
    stale_after_days: int,
) -> dict[str, FactState]:
    grouped: dict[str, list[HouseholdFactRecord]] = {}
    for record in records:
        grouped.setdefault(record.kind, []).append(record)

    resolved: dict[str, FactState] = {}
    max_age = timedelta(days=stale_after_days)
    for kind, entries in grouped.items():
        latest_by_reporter: dict[UUID, HouseholdFactRecord] = {}
        for item in entries:
            prev = latest_by_reporter.get(item.reporter_id)
            if prev is None or item.confirmed_at >= prev.confirmed_at:
                latest_by_reporter[item.reporter_id] = item

        distinct_sets = {frozenset(item.values) for item in latest_by_reporter.values()}
        if len(distinct_sets) > 1:
            resolved[kind] = Contradicted("caregiver_conflict")
            continue

        newest = max(entries, key=lambda item: item.confirmed_at)
        if now - newest.confirmed_at > max_age:
            resolved[kind] = Unknown("stale_household")
        else:
            resolved[kind] = Known(
                value=newest.values,
                origin=FactOrigin.PROFILE_OR_HOUSEHOLD,
            )
    return resolved
