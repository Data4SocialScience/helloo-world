"""Core types for T7 understanding and the five-state epistemic fact model.

Unknown, unclear, contradicted, and declined facts never evaluate as false
(R8, TD section 5). Two questions are kept apart:

- what the parent said (the state's value and origin), and
- whether a card held for safety may open (``evaluate_condition_fact``).

Only a prompted answer to that exact question, for that child and incident,
opens such a card, and only while it still stands: the parent has written nothing
since the question was put. The gate checks that itself, from ``latest_words_at``,
so a turn that was cancelled, routed to safety or saved out of order cannot leave
an old answer standing. Nothing here reads the parent's words.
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

    @property
    def question_version_id(self) -> UUID | None: ...

    def value_raises_concern(self, value: FactValue) -> bool: ...


class TriBool(StrEnum):
    """Three-valued condition truth value; forbids implicit Python bool()."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError("TriBool has no implicit truthiness; compare explicitly")


class StandingAnswers(StrEnum):
    """How long a safety answer stands once the parent says more (DECISION_PENDING: D51).

    ``UNTIL_NEW_WORDS`` is the stricter rule and needs no reader and no word list.
    ``UNTIL_HARM_MENTIONED`` asks less and is only as good as the reader's notice
    of harm, which no real model has yet been measured on.
    """

    UNTIL_NEW_WORDS = "until_new_words"
    UNTIL_HARM_MENTIONED = "until_harm_mentioned"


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
    reoffered: bool = False
    # For a prompted answer: the newest parent words it covers. Words after this
    # end it. None never stands.
    stands_to: datetime | None = None

    def __repr__(self) -> str:
        return f"Known(origin={self.origin.value!r})"

    def changed(
        self,
        *,
        requires_confirmation: bool | None = None,
        prompt_id: UUID | None = None,
        prompt_declined: bool | None = None,
        reoffered: bool | None = None,
        stands_to: datetime | None = None,
    ) -> Known:
        """The same stated value with different bookkeeping."""
        return Known(
            value=self.value,
            origin=self.origin,
            span=self.span,
            question_version_id=self.question_version_id,
            prompt_id=self.prompt_id if prompt_id is None else prompt_id,
            requires_confirmation=(
                self.requires_confirmation
                if requires_confirmation is None
                else requires_confirmation
            ),
            prompt_declined=self.prompt_declined if prompt_declined is None else prompt_declined,
            reoffered=self.reoffered if reoffered is None else reoffered,
            stands_to=self.stands_to if stands_to is None else stands_to,
        )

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
    reoffered: bool = False
    # Another person's account, so the record can mark it as theirs and never as
    # something the parent saw. Who said it does not change what is known, so it
    # takes no part in comparing two states.
    reported: bool = field(default=False, compare=False)

    def changed(
        self,
        *,
        prompt_declined: bool | None = None,
        reoffered: bool | None = None,
    ) -> Unclear:
        return Unclear(
            reason=self.reason,
            span=self.span,
            concern_signal=self.concern_signal,
            prompt_declined=self.prompt_declined if prompt_declined is None else prompt_declined,
            reoffered=self.reoffered if reoffered is None else reoffered,
            reported=self.reported,
        )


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
    reoffered: bool = False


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
    may_offer_correction: bool = False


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


def _was_asked_again(state: FactState) -> bool:
    """The one re-check (or correction) of this safety question has been used."""
    return isinstance(state, (Known, Unclear, Declined)) and state.reoffered


def _merge_safety_states(
    existing: FactState,
    incoming: FactState,
    spec: ConcernSpecProtocol,
    *,
    same_turn: bool,
) -> FactState:
    existing_concern = _is_concern_state(existing, spec)

    # 1. A prompted answer to this child and incident's question.
    if isinstance(incoming, Known) and incoming.is_answered_question:
        lowers = not spec.value_raises_concern(incoming.value)
        if same_turn and existing_concern and lowers:
            # Both ways in one message: the concern wins and the app asks.
            if isinstance(existing, Known):
                return existing.changed(requires_confirmation=True, prompt_declined=False)
            return existing
        # A second answer to the question, or an answer to a concern, is the one
        # re-check. A repeat of the same tap spends nothing more.
        second = existing_concern or (
            isinstance(existing, Known)
            and existing.is_answered_question
            and existing.prompt_id != incoming.prompt_id
        )
        if second or _was_asked_again(existing):
            return incoming.changed(reoffered=True)
        return incoming

    # 2. Skip: never erases a concern, and ends the offers.
    if isinstance(incoming, Declined):
        if existing_concern and isinstance(existing, Known):
            return existing.changed(
                prompt_id=incoming.prompt_id,
                requires_confirmation=False,
                prompt_declined=True,
            )
        if existing_concern and isinstance(existing, Unclear):
            return existing.changed(prompt_declined=True)
        used = _was_asked_again(existing) or (
            isinstance(existing, Known) and existing.is_answered_question
        )
        if used and isinstance(incoming, Declined):
            return Declined(incoming.prompt_id, incoming.question_version_id, reoffered=True)
        return incoming

    # 3. A concern in words counts at once, whatever was there before.
    if _is_concern_state(incoming, spec):
        # Doubtful words never replace a concern that was plainly stated or answered.
        if existing_concern and isinstance(existing, Known) and isinstance(incoming, Unclear):
            return existing
        need_confirm = isinstance(existing, Known) and (
            existing.requires_confirmation
            or (
                (existing.is_answered_question or same_turn)
                and not spec.value_raises_concern(existing.value)
            )
        )
        reoffered = _was_asked_again(existing)
        # Skip on a concern is respected when the concern is mentioned again.
        skipped = existing_concern and (
            isinstance(existing, (Known, Unclear)) and existing.prompt_declined
        )
        if isinstance(incoming, Known):
            return incoming.changed(
                requires_confirmation=need_confirm or incoming.requires_confirmation,
                prompt_declined=skipped,
                reoffered=reoffered,
            )
        if isinstance(incoming, Unclear):
            return incoming.changed(reoffered=reoffered, prompt_declined=skipped)
        return incoming

    # 4. A passing safe remark, or something unclear: never lowers or replaces.
    if existing_concern:
        unclear_reply = (
            isinstance(incoming, Unclear) and incoming.reason == "ambiguous_prompt_reply"
        )
        if same_turn and isinstance(existing, Known):
            if unclear_reply:
                return existing.changed(requires_confirmation=True, prompt_declined=False)
            if isinstance(incoming, Known):
                return existing.changed(requires_confirmation=True)
        return existing
    if isinstance(incoming, Known) and incoming.is_volunteered:
        if isinstance(existing, Declined):
            return existing
        if isinstance(existing, Known) and existing.is_answered_question:
            return existing
        return incoming
    if isinstance(existing, (Known, Declined)):
        return existing
    return incoming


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
        return _merge_safety_states(existing, incoming, spec, same_turn=same_turn)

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

    ``pending_child_concern`` is a concern whose child is not yet certain. While
    it is set (even empty), no safety answer of any child opens a card.
    """

    conversation_id: UUID
    incident_id: UUID
    child_id: UUID | None
    # Private: read through state_for, which applies the pending rule.
    _facts: Mapping[str, FactState] = field(default_factory=dict, repr=False)
    _scoped_facts: Mapping[tuple[UUID, UUID], Mapping[str, FactState]] = field(
        default_factory=dict,
        repr=False,
    )
    pending_child_concern: Mapping[str, FactState] | None = field(default=None, repr=False)
    pending_incident_id: UUID | None = None

    def _scopes_dict(self) -> dict[tuple[UUID, UUID], Mapping[str, FactState]]:
        scopes = dict(self._scoped_facts)
        if self._facts and self.child_id is not None:
            scopes.setdefault(
                (self.child_id, self.incident_id), MappingProxyType(dict(self._facts))
            )
        return scopes

    def _with_scopes(
        self,
        scopes: dict[tuple[UUID, UUID], Mapping[str, FactState]],
    ) -> IncidentFactMemory:
        return self._rebuilt(scopes, self.pending_child_concern, self.pending_incident_id)

    def _rebuilt(
        self,
        scopes: dict[tuple[UUID, UUID], Mapping[str, FactState]],
        pending: Mapping[str, FactState] | None,
        pending_incident_id: UUID | None,
    ) -> IncidentFactMemory:
        current: Mapping[str, FactState] = {}
        if self.child_id is not None:
            current = scopes.get((self.child_id, self.incident_id), {})
        return IncidentFactMemory(
            conversation_id=self.conversation_id,
            incident_id=self.incident_id,
            child_id=self.child_id,
            _facts=current,
            _scoped_facts=MappingProxyType(scopes),
            pending_child_concern=pending,
            pending_incident_id=pending_incident_id,
        )

    def with_pending_concern(
        self,
        concern: Mapping[str, FactState],
        incident_id: UUID,
    ) -> IncidentFactMemory:
        """Add a concern whose child is not yet certain."""
        merged = {**(self.pending_child_concern or {}), **concern}
        return self._rebuilt(self._scopes_dict(), MappingProxyType(merged), incident_id)

    def state_of(self, fact_key: str) -> FactState:
        return self.state_for(
            child_id=self.child_id, incident_id=self.incident_id, fact_key=fact_key
        )

    def state_for(
        self,
        *,
        child_id: UUID | None,
        incident_id: UUID,
        fact_key: str,
    ) -> FactState:
        scope = self._scopes_dict().get((child_id, incident_id), {}) if child_id else {}
        state: FactState = scope.get(fact_key, Unknown("not_stated"))
        if self.pending_child_concern is None:
            return state
        if fact_key in self.pending_child_concern:
            return self.pending_child_concern[fact_key]
        if isinstance(state, Known) and state.is_answered_question:
            return state.changed(requires_confirmation=True)
        return state

    def void_standing_answers(self) -> IncidentFactMemory:
        """End every prompted answer, for every child and incident.

        Each stays recorded as what the parent answered; none opens a card held
        for safety until it is given again. T9 also calls this when the safety
        route takes a message and understanding is cancelled.
        """

        def ended(state: FactState) -> FactState:
            if isinstance(state, Known) and state.is_answered_question:
                return state.changed(requires_confirmation=True)
            return state

        scopes: dict[tuple[UUID, UUID], Mapping[str, FactState]] = {
            key: MappingProxyType({name: ended(state) for name, state in scope.items()})
            for key, scope in self._scopes_dict().items()
        }
        return self._with_scopes(scopes)

    def carry_standing(
        self,
        previous_words_at: datetime,
        words_at: datetime,
    ) -> IncidentFactMemory:
        """Words that say nothing to end an answer: it now covers them too.

        An answer that was already overtaken (a message this memory never saw)
        stays overtaken.
        """

        def carried(state: FactState) -> FactState:
            if (
                isinstance(state, Known)
                and state.stands_to is not None
                and state.stands_to >= previous_words_at
            ):
                return state.changed(stands_to=words_at)
            return state

        scopes: dict[tuple[UUID, UUID], Mapping[str, FactState]] = {
            key: MappingProxyType({name: carried(state) for name, state in scope.items()})
            for key, scope in self._scopes_dict().items()
        }
        return self._with_scopes(scopes)

    def record(
        self,
        child_id: UUID,
        incident_id: UUID,
        fact_key: str,
        incoming: FactState,
        spec: ConcernSpecProtocol | None,
        *,
        same_turn: bool,
    ) -> IncidentFactMemory:
        """One thing said or answered, applied by the same rules as a live turn."""
        scopes = self._scopes_dict()
        scope = dict(scopes.get((child_id, incident_id), {}))
        scope[fact_key] = merge_fact_states(
            scope.get(fact_key), incoming, spec, same_turn=same_turn
        )
        scopes[(child_id, incident_id)] = MappingProxyType(scope)
        return self._with_scopes(scopes)

    def resolve_pending_concern(
        self,
        child_ids: tuple[UUID, ...],
        *,
        fact_registry: Mapping[str, ConcernSpecProtocol],
    ) -> IncidentFactMemory:
        """The parent said which children (empty: none with a profile).

        The concern is added to what is already known; it replaces nothing that
        was stated or answered.
        """
        if self.pending_child_concern is None or self.pending_incident_id is None:
            return self
        scopes = self._scopes_dict()
        for child_id in child_ids:
            key = (child_id, self.pending_incident_id)
            scope = dict(scopes.get(key, {}))
            for name, concern in self.pending_child_concern.items():
                scope[name] = merge_fact_states(scope.get(name), concern, fact_registry.get(name))
            scopes[key] = MappingProxyType(scope)
        return self._rebuilt(scopes, None, None)

    def mark_asked(
        self,
        child_id: UUID,
        incident_id: UUID,
        condition: CardConditionSpec,
    ) -> IncidentFactMemory:
        """Record that a re-check or correction has been offered (once only).

        Safe to call for any question shown: a first question spends nothing.
        """
        fact_key = condition.fact_key

        def spent(state: FactState) -> FactState:
            if isinstance(state, Known) and (
                state.is_answered_question or _would_exclude(state.value, condition)
            ):
                return state.changed(reoffered=True)
            if isinstance(state, Unclear) and state.concern_signal:
                return state.changed(reoffered=True)
            return state

        pending = self.pending_child_concern
        if pending is not None and fact_key in pending:
            marked = {**pending, fact_key: spent(pending[fact_key])}
            return self._rebuilt(
                self._scopes_dict(), MappingProxyType(marked), self.pending_incident_id
            )
        scopes = self._scopes_dict()
        scope = dict(scopes.get((child_id, incident_id), {}))
        state = scope.get(fact_key)
        if state is None:
            return self
        scope[fact_key] = spent(state)
        scopes[(child_id, incident_id)] = MappingProxyType(scope)
        return self._with_scopes(scopes)

    def merge_turn(
        self,
        turn_facts: Mapping[str, FactState],
        *,
        active_conversation_id: UUID,
        active_incident_id: UUID,
        active_child_id: UUID,
        fact_registry: Mapping[str, ConcernSpecProtocol] | None = None,
    ) -> IncidentFactMemory:
        same = active_conversation_id == self.conversation_id
        all_scopes = self._scopes_dict() if same else {}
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
            _facts=frozen_current,
            _scoped_facts=MappingProxyType(all_scopes),
            pending_child_concern=self.pending_child_concern if same else None,
            pending_incident_id=self.pending_incident_id if same else None,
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


def _would_exclude(value: FactValue, condition: CardConditionSpec) -> bool:
    matched = evaluate_known_predicate(value, condition.operator, condition.value)
    return matched if condition.exclusion else (not matched)


def may_offer_correction(state: FactState, condition: CardConditionSpec) -> bool:
    """A concern may be offered for correction once; Skip ends it."""
    if condition.kind != "safety_critical":
        return False
    if isinstance(state, Unclear):
        return state.concern_signal and not (state.prompt_declined or state.reoffered)
    if isinstance(state, Known) and state.origin is not FactOrigin.PROFILE_OR_HOUSEHOLD:
        return _would_exclude(state.value, condition) and not (
            state.prompt_declined or state.reoffered
        )
    return False


def _no_longer_stands(
    state: Known,
    condition: CardConditionSpec,
    latest_words_at: datetime,
) -> bool:
    # Only an answer opens: household or profile information never does.
    if state.requires_confirmation or not state.is_answered_question:
        return True
    # An unknown version, or an unknown time, never opens a card.
    if condition.question_version_id is None:
        return True
    if state.question_version_id != condition.question_version_id:
        return True
    return state.stands_to is None or latest_words_at > state.stands_to


def evaluate_condition_fact(
    state: FactState,
    condition: CardConditionSpec,
    *,
    latest_words_at: datetime,
) -> ConditionOutcome:
    """Whether a card may be shown on this fact.

    ``latest_words_at`` is when the parent last wrote anything in this
    conversation, whatever happened to that message, read when the card is
    checked. It is required: there is no way to ask without it.
    """
    offer = may_offer_correction(state, condition)
    if isinstance(state, Unclear) and state.concern_signal and condition.kind == "safety_critical":
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect="exclude",
            fact_origin=None,
            may_offer_correction=offer,
        )

    if not isinstance(state, Known):
        return ConditionOutcome(
            predicate=TriBool.UNKNOWN,
            card_effect=_non_known_effect(condition.kind),
            fact_origin=None,
        )

    matched = evaluate_known_predicate(state.value, condition.operator, condition.value)
    raw_predicate = TriBool.TRUE if matched else TriBool.FALSE
    would_exclude = _would_exclude(state.value, condition)

    if condition.kind == "safety_critical" and not would_exclude:
        # DECISION_PENDING: D51 (29 Dec 2026 founder condition on Decision 6).
        volunteered = state.origin is FactOrigin.VOLUNTEERED
        if volunteered or _no_longer_stands(state, condition, latest_words_at):
            return ConditionOutcome(
                predicate=TriBool.UNKNOWN,
                card_effect="hold_needs_question",
                fact_origin=state.origin,
                volunteered_blocked_safety_unlock=volunteered,
            )

    if not would_exclude:
        card_effect: Literal["pass", "exclude", "ignore_personalisation"] = "pass"
    elif condition.kind == "personalisation":
        card_effect = "ignore_personalisation"
    else:
        card_effect = "exclude"
    return ConditionOutcome(
        predicate=raw_predicate,
        card_effect=card_effect,
        fact_origin=state.origin,
        may_offer_correction=offer,
    )


def may_ask_clarification(
    state: FactState,
    condition: CardConditionSpec,
    *,
    latest_words_at: datetime,
) -> bool:
    if isinstance(state, Declined):
        return False
    if isinstance(state, Unclear):
        if state.prompt_declined:
            return False
        if state.concern_signal and condition.kind == "safety_critical":
            return may_offer_correction(state, condition)
        return True
    if isinstance(state, Known):
        if state.prompt_declined:
            return False
        if condition.kind != "safety_critical":
            return False
        outcome = evaluate_condition_fact(state, condition, latest_words_at=latest_words_at)
        if outcome.card_effect == "hold_needs_question":
            # One re-check; after that the parent gets general help.
            return not state.reoffered
        return outcome.may_offer_correction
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
