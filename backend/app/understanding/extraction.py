"""Moment and card-fact extraction post-processing (R6, R7, R8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from app.core.log import log_event
from app.understanding.child import ParticipantEntry
from app.understanding.spans import (
    has_adjacent_hedge_or_wish,
    has_adjacent_place_negation,
    has_clipped_negation,
    has_degree_word,
    has_double_negation_in_span,
    has_negation_in_span,
    has_question_or_hedge,
    has_touching_negation,
    has_wish_or_hearsay,
    is_someone_elses_account,
    is_unanchored_single_token,
    is_wished_for,
    locate_span,
)
from app.understanding.types import (
    CardConditionSpec,
    Contradicted,
    FactOrigin,
    FactState,
    FactValue,
    Known,
    Unclear,
    Unknown,
    evaluate_known_predicate,
    merge_fact_states,
    strict_equals,
)

MOMENT_FIELD_CODES: frozenset[str] = frozenset(
    {
        "behaviour",
        "antecedent",
        "consequence",
        "setting",
        "people",
        "frequency",
        "parent_response",
    }
)

_FORBIDDEN_INFERENCE_KEYS: frozenset[str] = frozenset(
    {
        "motive",
        "cause",
        "personality",
        "trait",
        "traits",
        "score",
        "level",
        "diagnosis",
    }
)

SourceLabel = Literal[
    "parent_noticed",
    "child_said_as_reported_by_parent",
    "child_chose",
]
EntryType = Literal["challenge", "positive", "question"]
SqlEntryType = Literal["incident", "win", "observation"]

_SQL_ENTRY_TYPES: Mapping[EntryType, SqlEntryType] = MappingProxyType(
    {
        "challenge": "incident",
        "positive": "win",
        "question": "observation",
    }
)


class UndefinedSafetyFact(ValueError):
    """A safety fact without a usable reviewed definition. Carries a code only."""

    def __init__(self, fact_key: str, problem: str) -> None:
        log_event("safety_fact_undefined", "error", fact=fact_key, problem=problem)
        super().__init__(f"safety_fact_undefined: {problem}")


@dataclass(frozen=True)
class FactDefinitionSpec:
    fact_key: str
    value_type: Literal["boolean", "number", "code", "list", "span_only"]
    allowed_codes: frozenset[str] = frozenset()
    age_bands: frozenset[str] = frozenset({"5-8", "9-11", "12-15"})
    safety_conditions: tuple[CardConditionSpec, ...] = ()
    concerning_values: frozenset[FactValue] = frozenset()
    marks_spiritual_meaning: bool = False
    # Fail closed: a fact is a safety fact unless its definition says otherwise.
    safety_critical: bool = True
    # The reviewed question's current version; an answer to another one does nothing.
    question_version_id: UUID | None = None

    def __post_init__(self) -> None:
        defined = bool(self.safety_conditions or self.concerning_values)
        if not self.safety_critical:
            if defined:
                raise UndefinedSafetyFact(self.fact_key, "ordinary_with_safety_condition")
            return
        if not defined:
            raise UndefinedSafetyFact(self.fact_key, "no_concerning_value")
        for cond in self.safety_conditions:
            if cond.operator != "exists" and cond.value is None:
                raise UndefinedSafetyFact(self.fact_key, "condition_without_value")
        possible: tuple[FactValue, ...] = ()
        if self.value_type == "boolean":
            possible = (True, False)
        elif self.value_type == "code":
            possible = tuple(sorted(self.allowed_codes))
        if possible and all(self.value_raises_concern(value) for value in possible):
            raise UndefinedSafetyFact(self.fact_key, "every_value_concerning")

    @property
    def is_safety_critical(self) -> bool:
        return self.safety_critical

    def value_raises_concern(self, value: FactValue) -> bool:
        if any(strict_equals(value, item) for item in self.concerning_values):
            return True
        for cond in self.safety_conditions:
            matched = evaluate_known_predicate(value, cond.operator, cond.value)
            if matched if cond.exclusion else (not matched):
                return True
        return False

    def value_lowers_concern(self, value: FactValue) -> bool:
        return self.is_safety_critical and not self.value_raises_concern(value)


def require_safety_definitions(
    conditions: tuple[CardConditionSpec, ...],
    fact_registry: Mapping[str, FactDefinitionSpec],
) -> None:
    """T8 calls this when it builds the registry from published cards: a safety
    condition on a fact that is missing or declared ordinary is refused."""
    for condition in conditions:
        if condition.kind != "safety_critical":
            continue
        spec = fact_registry.get(condition.fact_key)
        if spec is None or not spec.is_safety_critical:
            raise UndefinedSafetyFact(condition.fact_key, "condition_without_definition")
        if condition.question_version_id is None or spec.question_version_id is None:
            raise UndefinedSafetyFact(condition.fact_key, "question_version_missing")


@dataclass(frozen=True)
class RawExtractedField:
    fact: str
    value: str | int | bool | list[str] | None = field(repr=False)
    span: str | None = field(repr=False)
    polarity: Literal["affirmed", "negated", "uncertain"] = "affirmed"
    attribution: Literal[
        "parent_observed",
        "child_relayed",
        "child_chose",
        "third_party",
        "hypothetical",
    ] = "parent_observed"


@dataclass(frozen=True)
class RawIncidentInput:
    entry_type: EntryType
    source_label: SourceLabel
    fields: tuple[RawExtractedField, ...]
    participants: tuple[ParticipantEntry, ...] = ()
    event_time_span: str | None = field(default=None, repr=False)
    primary_child_id: UUID | None = None


@dataclass(frozen=True)
class VerifiedMoment:
    reporter_id: UUID
    source_label: SourceLabel
    entry_type: EntryType
    sql_entry_type: SqlEntryType
    event_at: datetime | None
    reported_at: datetime
    prompted: bool
    participants: tuple[ParticipantEntry, ...]
    moment_fields: Mapping[str, FactState] = field(repr=False)
    primary_child_id: UUID | None = None

    def journey_visible_fields(self) -> dict[str, FactState]:
        """F05-AC02: details not stated are omitted from Journey projection."""
        return {key: state for key, state in self.moment_fields.items() if isinstance(state, Known)}


@dataclass(frozen=True)
class ExtractionOutcome:
    moments: tuple[VerifiedMoment, ...]
    card_facts: Mapping[str, FactState] = field(repr=False)
    # Concerns per incident with the reader's child for it, whoever is active.
    safety_concerns: tuple[tuple[UUID | None, Mapping[str, FactState]], ...] = field(
        default=(), repr=False
    )
    safety_proposed: bool = False


def _coerce_typed_value(
    raw_value: str | int | bool | list[str] | None,
    spec: FactDefinitionSpec,
    quoted_text: str,
) -> tuple[bool, FactValue]:
    kind = spec.value_type
    if kind == "span_only":
        if raw_value is None or type(raw_value) is str:
            return True, quoted_text
        return False, ""
    if kind == "boolean":
        if type(raw_value) is bool:
            return True, raw_value
        return False, False
    if kind == "number":
        if type(raw_value) is int:
            return True, raw_value
        return False, 0
    if kind == "code":
        if type(raw_value) is str and (not spec.allowed_codes or raw_value in spec.allowed_codes):
            return True, raw_value
        return False, ""
    if kind == "list":
        if (
            isinstance(raw_value, list)
            and all(type(item) is str for item in raw_value)
            and (not spec.allowed_codes or all(item in spec.allowed_codes for item in raw_value))
        ):
            return True, tuple(raw_value)
        return False, ()
    return False, ""


_Verified = tuple[FactState, tuple[type, FactValue] | None]


def _verify_safety_field(
    raw: RawExtractedField, spec: FactDefinitionSpec, message: str
) -> _Verified:
    """Anything proposed about a safety fact is a concern, unless it is a clean,
    verified statement by the parent of the value that is not concerning.

    The checks here choose what to record. A mistake in them changes a label:
    no volunteered state opens a card held for safety.
    """
    if raw.span is None and raw.value is None:
        return Unknown("not_stated"), None

    loc = locate_span(raw.span, message) if raw.span is not None else None
    span = loc.span if loc is not None else None
    valid_type = False
    typed: FactValue = False
    if span is not None:
        valid_type, typed = _coerce_typed_value(raw.value, spec, message[span.start : span.end])
    if span is None or not valid_type:
        return Unclear("model_uncertain", span=span, concern_signal=True), None

    signature: tuple[type, FactValue] = (type(typed), typed)
    quoted = message[span.start : span.end]

    # Someone else's account stays theirs, whatever else is doubtful about it.
    reported = raw.attribution == "third_party" or is_someone_elses_account(message, span)

    def concern(
        reason: Literal["model_uncertain", "hypothetical_or_hearsay", "negation_clipped"],
    ) -> _Verified:
        return Unclear(reason, span=span, concern_signal=True, reported=reported), signature

    if is_unanchored_single_token(message, span):
        # A bare "no" that belongs to something else says nothing either way.
        if not spec.value_raises_concern(typed):
            return Unknown("single_word_unanchored"), None
        return concern("model_uncertain")
    if raw.polarity == "uncertain":
        return concern("model_uncertain")
    if raw.attribution in ("third_party", "hypothetical") or has_wish_or_hearsay(message, span):
        return concern("hypothetical_or_hearsay")
    if has_question_or_hedge(message, span):
        return concern("model_uncertain")

    span_has_neg = has_negation_in_span(quoted)
    if spec.value_type == "boolean":
        if raw.polarity == "affirmed" and span_has_neg:
            return concern("model_uncertain")
        if (raw.polarity == "negated") != (typed is False):
            return concern("model_uncertain")
    elif raw.polarity == "negated" and spec.value_type != "span_only":
        return concern("negation_clipped")
    if raw.polarity == "negated" and not span_has_neg and spec.value_type != "span_only":
        return concern("negation_clipped")
    if has_double_negation_in_span(quoted) or has_clipped_negation(message, span):
        return concern("negation_clipped")
    if typed is False and span_has_neg and has_degree_word(message, span):
        return concern("model_uncertain")

    return Known(value=typed, origin=FactOrigin.VOLUNTEERED, span=span), signature


def _verify_ordinary_field(
    raw: RawExtractedField, spec: FactDefinitionSpec, message: str
) -> _Verified:
    """An ordinary fact keeps what the message plainly says. A question does not
    take it away. What someone else said, or a wish, is not the parent's
    observation; the record cannot yet mark it, so it stays unclear."""
    if raw.span is None:
        if raw.value is None:
            return Unknown("not_stated"), None
        return Unknown("unverified_span"), None

    span = locate_span(raw.span, message).span
    if span is None:
        return Unknown("unverified_span"), None

    quoted = message[span.start : span.end]
    valid_type, typed = _coerce_typed_value(raw.value, spec, quoted)
    if not valid_type:
        return Unknown("type_mismatch"), None
    signature: tuple[type, FactValue] = (type(typed), typed)

    if is_unanchored_single_token(message, span):
        return Unknown("single_word_unanchored"), None
    reported = raw.attribution == "third_party" or is_someone_elses_account(message, span)
    if raw.polarity == "uncertain":
        return Unclear("model_uncertain", span=span, reported=reported), signature
    if (
        raw.attribution in ("third_party", "hypothetical")
        or has_adjacent_hedge_or_wish(message, span)
        or is_wished_for(message, span)
        or is_someone_elses_account(message, span)
    ):
        return Unclear("hypothetical_or_hearsay", span=span, reported=reported), signature

    span_has_neg = has_negation_in_span(quoted)
    negated = False
    if spec.value_type == "boolean":
        if (raw.polarity == "affirmed" and span_has_neg) or (
            (raw.polarity == "negated") != (typed is False)
        ):
            return Unclear("model_uncertain", span=span), signature
        negated = (raw.polarity == "negated" and not span_has_neg) or has_clipped_negation(
            message, span
        )
        negated = negated or has_double_negation_in_span(quoted)
    elif spec.value_type == "span_only":
        negated = (raw.polarity == "negated" and not span_has_neg) or has_touching_negation(
            message, span
        )
    else:
        negated = (
            raw.polarity == "negated" or span_has_neg or has_adjacent_place_negation(message, span)
        )
    if negated:
        return Unclear("negation_clipped", span=span), signature

    return Known(value=typed, origin=FactOrigin.VOLUNTEERED, span=span), signature


def _merge_entries_for_fact(
    entries: list[tuple[FactState, tuple[type, FactValue] | None]],
    spec: FactDefinitionSpec,
) -> FactState:
    meaningful = [
        (st, sig)
        for st, sig in entries
        if not (isinstance(st, Unknown) and st.reason == "not_stated")
    ]
    if not meaningful:
        return Unknown("not_stated")
    if len(meaningful) == 1:
        return meaningful[0][0]

    if spec.is_safety_critical:
        current: FactState | None = None
        for st, _ in meaningful:
            current = merge_fact_states(current, st, spec, same_turn=True)
        return current if current is not None else Unknown("not_stated")

    sigs = [sig for _, sig in meaningful if sig is not None]
    # Two different quotes from one message are both said, not a contradiction.
    if len(sigs) >= 2 and spec.value_type != "span_only":
        first_sig = sigs[0]
        if any(other != first_sig for other in sigs[1:]):
            return Contradicted("duplicate_conflict")
    states = [st for st, _ in meaningful]
    if any(isinstance(st, Contradicted) for st in states):
        return Contradicted("duplicate_conflict")
    for st in states:
        if isinstance(st, Unclear):
            return st
    knowns = [st for st in states if isinstance(st, Known)]
    return knowns[0] if knowns else states[0]


def _is_concern(state: FactState, spec: FactDefinitionSpec) -> bool:
    if isinstance(state, Unclear):
        return state.concern_signal
    return isinstance(state, Known) and spec.value_raises_concern(state.value)


def verify_extractions(
    *,
    incidents: tuple[RawIncidentInput, ...],
    message: str,
    fact_registry: Mapping[str, FactDefinitionSpec],
    reporter_id: UUID,
    reported_at: datetime,
    prompted: bool,
    active_child_id: UUID | None = None,
    active_age_band: Literal["5-8", "9-11", "12-15"] | None = None,
) -> ExtractionOutcome:
    allowed_keys = tuple(key for key in fact_registry if key not in _FORBIDDEN_INFERENCE_KEYS)
    moments: list[VerifiedMoment] = []
    per_fact_for_active_child: dict[str, list[tuple[FactState, tuple[type, FactValue] | None]]] = {
        key: [] for key in allowed_keys
    }

    safety_concerns: list[tuple[UUID | None, Mapping[str, FactState]]] = []
    safety_proposed = False

    for incident in incidents:
        grouped_in_incident: dict[str, list[tuple[FactState, tuple[type, FactValue] | None]]] = {}
        for raw in incident.fields:
            if raw.fact in _FORBIDDEN_INFERENCE_KEYS or raw.fact not in fact_registry:
                continue
            spec = fact_registry[raw.fact]
            if spec.is_safety_critical:
                # Never dropped for the child's age: that would drop a concern.
                safety_proposed = True
                verified_pair = _verify_safety_field(raw, spec, message)
            elif (
                active_age_band is not None
                and spec.age_bands
                and active_age_band not in spec.age_bands
            ):
                continue
            else:
                verified_pair = _verify_ordinary_field(raw, spec, message)
            grouped_in_incident.setdefault(raw.fact, []).append(verified_pair)

        resolved_incident: dict[str, FactState] = {}
        applies_to_active_child = (
            active_child_id is None
            or incident.primary_child_id is None
            or incident.primary_child_id == active_child_id
        )
        for key, pairs in grouped_in_incident.items():
            merged = _merge_entries_for_fact(pairs, fact_registry[key])
            resolved_incident[key] = merged
            if applies_to_active_child:
                rep_sig = next((sig for _, sig in pairs if sig is not None), None)
                per_fact_for_active_child[key].append(
                    (merged, None if isinstance(merged, Contradicted) else rep_sig)
                )

        concerns = {
            key: state
            for key, state in resolved_incident.items()
            if fact_registry[key].is_safety_critical and _is_concern(state, fact_registry[key])
        }
        if concerns:
            safety_concerns.append((incident.primary_child_id, MappingProxyType(concerns)))

        moment_fields: dict[str, FactState] = {
            code: resolved_incident.get(code, Unknown("not_stated")) for code in MOMENT_FIELD_CODES
        }
        moments.append(
            VerifiedMoment(
                reporter_id=reporter_id,
                source_label=incident.source_label,
                entry_type=incident.entry_type,
                sql_entry_type=_SQL_ENTRY_TYPES[incident.entry_type],
                event_at=None,
                reported_at=reported_at,
                prompted=prompted,
                participants=incident.participants,
                moment_fields=MappingProxyType(moment_fields),
                primary_child_id=incident.primary_child_id,
            )
        )

    card_facts: dict[str, FactState] = {
        key: _merge_entries_for_fact(pairs, fact_registry[key])
        for key, pairs in per_fact_for_active_child.items()
    }
    return ExtractionOutcome(
        moments=tuple(moments),
        card_facts=MappingProxyType(card_facts),
        safety_concerns=tuple(safety_concerns),
        safety_proposed=safety_proposed,
    )
