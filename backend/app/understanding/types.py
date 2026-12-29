"""Core types for T7 understanding and the five-state epistemic fact model.

Unknown, unclear, contradicted, and declined facts never evaluate as false
(R8, TD section 5). Under the founder's 29 Dec 2026 condition on D51 and the
unified concern-preservation table, only a clean prompted answer to that exact
question for that confirmed child and incident can lower or clear a safety
concern; a passing remark, skip, unclear/junk extraction, failed reader, or
other child/incident turn never does.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, Protocol
from uuid import UUID

ConditionKind = Literal["safety_critical", "applicability", "personalisation"]
ConditionOperator = Literal["eq", "in", "gte", "lte", "exists"]
FactValue = str | int | bool | tuple[str, ...]


class ConcernSpecProtocol(Protocol):
    @property
    def is_safety_critical(self) -> bool: ...

    def value_raises_concern(self, value: FactValue) -> bool: ...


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
    requires_confirmation: bool = False
    prompt_declined: bool = False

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
    concern_signal: bool = False
    prompt_declined: bool = False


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

_JUNK_UNKNOWN_REASONS = frozenset(
    {
        "not_stated",
        "unverified_span",
        "type_mismatch",
        "single_word_unanchored",
        "call_failed",
    }
)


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


def strict_equals(left: object, right: object) -> bool:
    if type(left) is int and type(right) is float:
        return left == right
    return type(left) is type(right) and left == right


def evaluate_known_predicate(
    value: FactValue,
    operator: ConditionOperator,
    target: str | int | float | bool | tuple[str, ...] | None,
) -> bool:
    if operator == "exists":
        return True
    if operator == "eq":
        return strict_equals(value, target)
    if operator == "in":
        if isinstance(target, tuple):
            if isinstance(value, tuple):
                return any(strict_equals(item, allowed) for item in value for allowed in target)
            return any(strict_equals(value, allowed) for allowed in target)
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


def _is_junk_unknown(state: FactState) -> bool:
    return isinstance(state, Unknown) and state.reason in _JUNK_UNKNOWN_REASONS


def _is_concern_state(state: FactState, spec: ConcernSpecProtocol | None) -> bool:
    if isinstance(state, Unclear) and state.concern_signal:
        return True
    if isinstance(state, Known) and spec is not None and spec.is_safety_critical:
        return spec.value_raises_concern(state.value)
    return False


def merge_fact_states(
    existing: FactState | None,
    incoming: FactState,
    spec: ConcernSpecProtocol | None = None,
    *,
    same_turn: bool = False,
) -> FactState:
    """Single unified transition function for what may change what is known."""
    if existing is None or (isinstance(existing, Unknown) and existing.reason == "not_stated"):
        if isinstance(incoming, Unknown) and incoming.reason == "not_stated":
            return Unknown("not_stated")
        return incoming

    if _is_junk_unknown(incoming):
        return existing

    if spec is not None and spec.is_safety_critical:
        # 1. Explicit prompted answer to this child & incident's question:
        if isinstance(incoming, Known) and incoming.is_answered_question:
            if (
                same_turn
                and _is_concern_state(existing, spec)
                and not spec.value_raises_concern(incoming.value)
            ):
                # B2: same-turn mixed message ("no. but he got hurt") -> concern wins and asks!
                if isinstance(existing, Known):
                    return Known(
                        value=existing.value,
                        origin=existing.origin,
                        span=existing.span,
                        question_version_id=existing.question_version_id,
                        prompt_id=existing.prompt_id,
                        requires_confirmation=True,
                        prompt_declined=False,
                    )
                return existing
            return incoming

        # 2. Prompted Skip / Decline: never erases a concern; suppresses repeat nagging.
        if isinstance(incoming, Declined):
            if _is_concern_state(existing, spec):
                if isinstance(existing, Known):
                    return Known(
                        value=existing.value,
                        origin=existing.origin,
                        span=existing.span,
                        question_version_id=existing.question_version_id,
                        prompt_id=incoming.prompt_id,
                        requires_confirmation=False,
                        prompt_declined=True,
                    )
                if isinstance(existing, Unclear):
                    return Unclear(
                        reason=existing.reason,
                        span=existing.span,
                        concern_signal=True,
                        prompt_declined=True,
                    )
            return incoming

        # 3. Incoming volunteered or vetoed-signal CONCERN: always counts at once,
        #    even after Skip, after an earlier answered "no", or across two incidents!
        if _is_concern_state(incoming, spec):
            was_answered_safe = (
                isinstance(existing, Known)
                and existing.is_answered_question
                and not spec.value_raises_concern(existing.value)
            )
            was_same_turn_safe = (
                same_turn
                and isinstance(existing, Known)
                and not spec.value_raises_concern(existing.value)
            )
            prior_needed_confirm = isinstance(existing, Known) and existing.requires_confirmation
            need_confirm = was_answered_safe or was_same_turn_safe or prior_needed_confirm
            if isinstance(incoming, Known):
                return Known(
                    value=incoming.value,
                    origin=incoming.origin,
                    span=incoming.span,
                    question_version_id=incoming.question_version_id,
                    prompt_id=incoming.prompt_id,
                    requires_confirmation=need_confirm or incoming.requires_confirmation,
                    prompt_declined=False,
                )
            return incoming

        # 4. Incoming volunteered SAFE remark ("nobody was hurt"):
        if isinstance(incoming, Known) and incoming.is_volunteered:
            if _is_concern_state(existing, spec):
                if same_turn and isinstance(existing, Known):
                    return Known(
                        value=existing.value,
                        origin=existing.origin,
                        span=existing.span,
                        question_version_id=existing.question_version_id,
                        prompt_id=existing.prompt_id,
                        requires_confirmation=True,
                        prompt_declined=existing.prompt_declined,
                    )
                return existing
            if isinstance(existing, Known) and existing.is_answered_question:
                return existing
            if isinstance(existing, Declined):
                return existing
            return incoming

        # 5. Incoming non-concern Unclear / Contradicted: never replaces Known or Declined.
        if _is_concern_state(existing, spec):
            if (
                same_turn
                and isinstance(existing, Known)
                and isinstance(incoming, Unclear)
                and incoming.reason == "ambiguous_prompt_reply"
            ):
                return Known(
                    value=existing.value,
                    origin=existing.origin,
                    span=existing.span,
                    question_version_id=existing.question_version_id,
                    prompt_id=existing.prompt_id,
                    requires_confirmation=True,
                    prompt_declined=False,
                )
            return existing
        if isinstance(existing, (Known, Declined)):
            return existing
        return incoming

    # Ordinary (non-safety) fact transitions:
    if isinstance(incoming, Known) and (
        incoming.is_answered_question or incoming.origin is FactOrigin.PROFILE_OR_HOUSEHOLD
    ):
        return incoming

    if isinstance(existing, Declined):
        return existing

    if isinstance(existing, Known) and existing.is_answered_question:
        if isinstance(incoming, Known) and incoming.is_volunteered:
            if strict_equals(incoming.value, existing.value):
                return existing
            return Contradicted("prior_answer_conflict")
        if isinstance(incoming, Declined):
            return incoming
        return existing

    if isinstance(existing, Known) and existing.is_volunteered:
        if isinstance(incoming, Known) and incoming.is_volunteered:
            if strict_equals(incoming.value, existing.value):
                return incoming
            return Contradicted("duplicate_conflict")
        if isinstance(incoming, Declined):
            return incoming
        if isinstance(incoming, Unclear) and incoming.reason == "ambiguous_prompt_reply":
            return incoming
        if isinstance(incoming, Contradicted):
            return incoming
        return existing

    return incoming


@dataclass(frozen=True)
class IncidentFactMemory:
    """Conversation fact memory partitioned strictly by (child_id, incident_id).

    DECISION_PENDING: D51 - switching child or incident isolates facts to their
    own (child_id, incident_id) bucket without erasing any earlier child's state.
    """

    conversation_id: UUID
    incident_id: UUID
    child_id: UUID
    facts: Mapping[str, FactState] = field(default_factory=dict, repr=False)
    _scoped_facts: Mapping[tuple[UUID, UUID], Mapping[str, FactState]] = field(
        default_factory=dict,
        repr=False,
    )

    def _scopes_dict(self) -> dict[tuple[UUID, UUID], Mapping[str, FactState]]:
        scopes = dict(self._scoped_facts)
        current_key = (self.child_id, self.incident_id)
        if self.facts and current_key not in scopes:
            scopes[current_key] = MappingProxyType(dict(self.facts))
        return scopes

    def state_of(self, fact_key: str) -> FactState:
        scope = self._scopes_dict().get((self.child_id, self.incident_id), self.facts)
        return scope.get(fact_key, Unknown("not_stated"))

    def state_for(
        self,
        *,
        child_id: UUID,
        incident_id: UUID,
        fact_key: str,
    ) -> FactState:
        scope = self._scopes_dict().get((child_id, incident_id), {})
        return scope.get(fact_key, Unknown("not_stated"))

    def merge_turn(
        self,
        turn_facts: Mapping[str, FactState],
        *,
        active_conversation_id: UUID,
        active_incident_id: UUID,
        active_child_id: UUID,
        fact_registry: Mapping[str, ConcernSpecProtocol] | None = None,
    ) -> IncidentFactMemory:
        all_scopes = self._scopes_dict() if active_conversation_id == self.conversation_id else {}
        scope_key = (active_child_id, active_incident_id)
        merged: dict[str, FactState] = dict(all_scopes.get(scope_key, {}))

        for key, incoming in turn_facts.items():
            spec = fact_registry.get(key) if fact_registry is not None else None
            updated_state = merge_fact_states(merged.get(key), incoming, spec)
            if (
                isinstance(updated_state, Unknown)
                and updated_state.reason == "not_stated"
                and key not in merged
            ):
                continue
            merged[key] = updated_state

        frozen_current = MappingProxyType(merged)
        all_scopes[scope_key] = frozen_current
        return IncidentFactMemory(
            conversation_id=active_conversation_id,
            incident_id=active_incident_id,
            child_id=active_child_id,
            facts=frozen_current,
            _scoped_facts=MappingProxyType(all_scopes),
        )


@dataclass(frozen=True)
class HouseholdFactRecord:
    kind: Literal["other_caregivers", "practical_constraints"]
    values: tuple[str, ...] = field(repr=False)
    reporter_id: UUID = field(repr=False)
    confirmed_at: datetime = field(repr=False)


def _non_known_effect(
    kind: ConditionKind,
) -> Literal["hold_needs_question", "use_general_variant", "ignore_personalisation"]:
    if kind == "safety_critical":
        return "hold_needs_question"
    if kind == "applicability":
        return "use_general_variant"
    return "ignore_personalisation"


def evaluate_condition_fact(state: FactState, condition: CardConditionSpec) -> ConditionOutcome:
    if isinstance(state, Unclear) and state.concern_signal and condition.kind == "safety_critical":
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect="exclude",
            fact_origin=None,
            volunteered_blocked_safety_unlock=False,
        )

    if not isinstance(state, Known):
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect=_non_known_effect(condition.kind),
            fact_origin=None,
            volunteered_blocked_safety_unlock=False,
        )

    matched = evaluate_known_predicate(state.value, condition.operator, condition.value)
    raw_predicate = TriBool.TRUE if matched else TriBool.FALSE
    would_exclude = matched if condition.exclusion else (not matched)

    # DECISION_PENDING: D51 (29 Dec 2026 founder condition on Decision 6).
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
    if isinstance(state, Unclear) and state.prompt_declined:
        return False
    if isinstance(state, Known):
        if state.prompt_declined:
            return False
        if state.requires_confirmation and condition.kind == "safety_critical":
            return True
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
