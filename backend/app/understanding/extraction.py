"""Moment and card-fact extraction post-processing (R6, R7, R8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from app.understanding.child import ParticipantEntry
from app.understanding.spans import (
    has_clipped_negation,
    has_double_negation_in_span,
    has_negation_in_span,
    has_question_or_hedge,
    has_wish_or_hearsay,
    is_unanchored_single_token,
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


@dataclass(frozen=True)
class FactDefinitionSpec:
    fact_key: str
    value_type: Literal["boolean", "number", "code", "list", "span_only"]
    allowed_codes: frozenset[str] = frozenset()
    age_bands: frozenset[str] = frozenset({"5-8", "9-11", "12-15"})
    safety_conditions: tuple[CardConditionSpec, ...] = ()
    concerning_values: frozenset[FactValue] = frozenset()
    marks_spiritual_meaning: bool = False

    @property
    def is_safety_critical(self) -> bool:
        return bool(self.safety_conditions or self.concerning_values)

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


def _verify_one_field(
    raw: RawExtractedField,
    spec: FactDefinitionSpec,
    message: str,
) -> tuple[FactState, tuple[type, FactValue] | None]:
    if raw.span is None:
        if raw.value is None:
            return Unknown("not_stated"), None
        return Unknown("unverified_span"), None

    loc = locate_span(raw.span, message)
    if loc.span is None:
        return Unknown("unverified_span"), None

    quoted_text = message[loc.span.start : loc.span.end]
    valid_type, typed_value = _coerce_typed_value(raw.value, spec, quoted_text)
    if not valid_type:
        return Unknown("type_mismatch"), None

    candidate_sig: tuple[type, FactValue] = (type(typed_value), typed_value)
    is_concern_val = spec.is_safety_critical and spec.value_raises_concern(typed_value)

    if is_unanchored_single_token(message, loc.span):
        return Unknown("single_word_unanchored"), None

    if raw.polarity == "uncertain":
        return Unclear("model_uncertain", span=loc.span), candidate_sig

    if raw.attribution in ("third_party", "hypothetical") or has_wish_or_hearsay(message, loc.span):
        return Unclear("hypothetical_or_hearsay", span=loc.span), candidate_sig

    if has_question_or_hedge(message, loc.span):
        return Unclear("model_uncertain", span=loc.span), candidate_sig

    span_has_neg = has_negation_in_span(quoted_text)
    if spec.value_type != "span_only":
        if raw.polarity == "negated" and not span_has_neg:
            return Unclear("negation_clipped", span=loc.span), candidate_sig
        if spec.value_type == "boolean":
            if raw.polarity == "affirmed" and span_has_neg:
                return Unclear("model_uncertain", span=loc.span), candidate_sig
            if (raw.polarity == "negated") != (typed_value is False):
                return Unclear("model_uncertain", span=loc.span), candidate_sig
        elif raw.polarity == "negated" or span_has_neg:
            return Unclear("negation_clipped", span=loc.span), candidate_sig

        if has_double_negation_in_span(quoted_text):
            return (
                Unclear(
                    "negation_clipped",
                    span=loc.span,
                    concern_signal=is_concern_val,
                ),
                candidate_sig,
            )

    if has_clipped_negation(message, loc.span):
        return (
            Unclear(
                "negation_clipped",
                span=loc.span,
                concern_signal=is_concern_val,
            ),
            candidate_sig,
        )

    return (
        Known(
            value=typed_value,
            origin=FactOrigin.VOLUNTEERED,
            span=loc.span,
        ),
        candidate_sig,
    )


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
    if len(sigs) >= 2:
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

    for incident in incidents:
        grouped_in_incident: dict[str, list[tuple[FactState, tuple[type, FactValue] | None]]] = {}
        for raw in incident.fields:
            if raw.fact in _FORBIDDEN_INFERENCE_KEYS or raw.fact not in fact_registry:
                continue
            spec = fact_registry[raw.fact]
            if (
                active_age_band is not None
                and spec.age_bands
                and active_age_band not in spec.age_bands
            ):
                continue
            verified_pair = _verify_one_field(raw, spec, message)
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
    )
