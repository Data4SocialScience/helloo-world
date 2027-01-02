"""Between the record and the module's memory. Pure: no database, no clock.

What the module remembers is not stored. `replay` rebuilds it from what was
said and answered, oldest first, through the same rules a live turn uses.
`writes` turns one turn's result into the rows to keep.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.understanding.codebook import DerivedTagSet
from app.understanding.extraction import MOMENT_FIELD_CODES, VerifiedMoment
from app.understanding.registry import Registry
from app.understanding.service import UnderstandingTurnResult
from app.understanding.types import (
    Declined,
    FactOrigin,
    FactState,
    IncidentFactMemory,
    Known,
    SpanRange,
    Unclear,
    Unknown,
)

# --- What the record holds ----------------------------------------------------------


@dataclass(frozen=True)
class Said:
    """A passing fact or worry. `child` is None while it is not known which."""

    at: datetime
    message: UUID
    child: UUID | None
    incident: UUID
    fact_key: str
    code: str | None = field(repr=False)
    concern: bool = field(repr=False)
    source: str = "parent"
    span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Answered:
    at: datetime
    message: UUID
    child: UUID
    incident: UUID
    fact_key: str
    code: str = field(repr=False)
    question_version: UUID
    prompt: UUID
    # None for a tap, which has no words.
    span: tuple[int, int] | None
    tapped: bool
    asked_at: datetime


@dataclass(frozen=True)
class Asked:
    at: datetime
    child: UUID
    incident: UUID
    fact_key: str


type Event = Said | Answered | Asked

_ORDER = {Asked: 0, Said: 1, Answered: 2}


def _span(value: tuple[int, int] | None) -> SpanRange | None:
    return None if value is None else SpanRange(*value)


def _said(event: Said, registry: Registry) -> FactState | None:
    theirs = event.source == "someone_else"
    value = None if event.code is None else registry.value_for(event.fact_key, event.code)
    if value is not None and not theirs:
        return Known(value=value, origin=FactOrigin.VOLUNTEERED, span=_span(event.span))
    if not event.concern:
        return None
    return Unclear(
        "hypothetical_or_hearsay" if theirs else "model_uncertain",
        span=_span(event.span),
        concern_signal=True,
        reported=theirs,
    )


def _answered(event: Answered, registry: Registry) -> FactState | None:
    if event.code == "declined":
        return Declined(event.prompt, event.question_version)
    value = registry.value_for(event.fact_key, event.code)
    spec = registry.definitions.get(event.fact_key)
    if value is None:
        # An answer to a wording no longer asked: it opens nothing, and on a
        # safety fact it is held as a worry because its meaning cannot be read.
        if spec is not None and spec.safety_critical:
            return Unclear("ambiguous_prompt_reply", concern_signal=True)
        return None
    return Known(
        value=value,
        origin=FactOrigin.PROMPTED_TAP if event.tapped else FactOrigin.PROMPTED_TEXT,
        span=_span(event.span),
        question_version_id=event.question_version,
        prompt_id=event.prompt,
        # Until the next words: a tap covers what had been said when it was asked.
        stands_to=event.asked_at if event.tapped else event.at,
    )


def replay(
    events: Iterable[Event],
    *,
    conversation: UUID,
    incident: UUID,
    child: UUID | None,
    registry: Registry,
) -> IncidentFactMemory:
    memory = IncidentFactMemory(conversation, incident, child)
    last: dict[tuple[UUID, UUID, str], UUID] = {}
    for event in sorted(events, key=lambda item: (item.at, _ORDER[type(item)])):
        spec = registry.definitions.get(event.fact_key)
        if isinstance(event, Asked):
            if spec is not None and spec.safety_conditions:
                memory = memory.mark_asked(event.child, event.incident, spec.safety_conditions[0])
            continue
        state = _said(event, registry) if isinstance(event, Said) else _answered(event, registry)
        if state is None:
            continue
        if event.child is None:
            memory = memory.with_pending_concern({event.fact_key: state}, event.incident)
            continue
        key = (event.child, event.incident, event.fact_key)
        memory = memory.record(
            event.child,
            event.incident,
            event.fact_key,
            state,
            spec,
            same_turn=last.get(key) == event.message,
        )
        last[key] = event.message
    return memory


# --- What one turn keeps ------------------------------------------------------------


@dataclass(frozen=True)
class Detail:
    field_code: str
    span: tuple[int, int]
    source: str


@dataclass(frozen=True)
class Label:
    kind: str
    code: str
    slot: int
    codebook: int
    # Both None for a label the code made itself.
    model_version: int | None = None
    prompt_version: int | None = None


@dataclass(frozen=True)
class Moment:
    entry_type: str
    source_label: str
    prompted: bool
    participants: tuple[tuple[UUID, str], ...]
    details: tuple[Detail, ...] = field(repr=False)
    labels: tuple[Label, ...] = ()


@dataclass(frozen=True)
class Answer:
    child: UUID
    incident: UUID
    prompt: UUID
    question_version: UUID
    code: str = field(repr=False)
    span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Fact:
    child: UUID | None
    fact_revision: UUID
    code: str | None = field(repr=False)
    concern: bool = field(repr=False)
    source: str = "parent"
    span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Writes:
    incident: UUID
    new_incident: bool
    moments: tuple[Moment, ...] = ()
    answer: Answer | None = None
    facts: tuple[Fact, ...] = ()
    # The open question the parent's words passed by.
    passed_by: UUID | None = None


_LABEL_CODE = re.compile(r"[A-Za-z0-9_]+\Z")
_SOURCES = {"child_said_as_reported_by_parent": "child", "child_chose": "child"}


def _pair(span: SpanRange | None) -> tuple[int, int] | None:
    return None if span is None else (span.start, span.end)


def _moment(
    moment: VerifiedMoment,
    tags: DerivedTagSet | None,
    child: UUID | None,
    model_version: int | None,
) -> Moment:
    said = {
        code: state
        for code, state in moment.moment_fields.items()
        if not (isinstance(state, Unknown) and state.reason == "not_stated")
    }
    theirs = bool(said) and all(
        isinstance(state, Unclear) and state.reported for state in said.values()
    )
    label = "someone_else_said" if theirs else moment.source_label
    details = []
    for code, state in sorted(said.items()):
        if isinstance(state, Known):
            source = _SOURCES.get(label, "parent")
        elif isinstance(state, Unclear) and state.reported:
            source = "someone_else"
        else:
            continue  # a wish, a doubt or a denial is not a detail
        if state.span is not None and code in MOMENT_FIELD_CODES:
            details.append(Detail(code, (state.span.start, state.span.end), source))
    participants = {entry.child_id: entry.role for entry in moment.participants}
    if child is not None:
        participants[child] = "subject"
    return Moment(
        moment.sql_entry_type,
        label,
        moment.prompted,
        tuple(participants.items()),
        tuple(details),
        _labels(tags, model_version),
    )


def _labels(tags: DerivedTagSet | None, model_version: int | None) -> tuple[Label, ...]:
    if tags is None:
        return ()
    codes: list[tuple[str, str, int | None, int | None]] = [
        *(("facet", code, None, None) for code in tags.facets),
        *(("area", code, None, None) for code in tags.areas),
    ]
    provenance = tags.provenance
    if tags.canonical_event_code and model_version and provenance is not None:
        number = re.sub(r"\D", "", provenance.prompt_version)
        if number:
            codes.append(("event_type", tags.canonical_event_code, model_version, int(number)))
    slots: dict[str, int] = {}
    labels = []
    for kind, code, model, prompt in codes:
        if not _LABEL_CODE.match(code):
            continue
        slot = slots.get(kind, 0)
        slots[kind] = slot + 1
        labels.append(Label(kind, code, slot, tags.codebook_version, model, prompt))
    return tuple(labels)


def _fact(
    key: str, state: FactState, child: UUID | None, said_by: str, registry: Registry
) -> Fact | None:
    """A card's fact or a worry, as the row that keeps it; None says nothing."""
    question = registry.question_for(key)
    spec = registry.definitions.get(key)
    if question is None or spec is None or key in MOMENT_FIELD_CODES:
        return None
    if isinstance(state, Known):
        code = registry.code_for(key, state.value)
        concern = spec.safety_critical and spec.value_raises_concern(state.value)
        span = _pair(state.span)
        if not concern and (code is None or span is None):
            return None
        return Fact(child, question.fact_revision, code, concern, said_by, span)
    if isinstance(state, Unclear) and state.concern_signal:
        source = "someone_else" if state.reported else said_by
        return Fact(child, question.fact_revision, None, True, source, _pair(state.span))
    return None


def writes(
    result: UnderstandingTurnResult,
    *,
    incident: UUID,
    new_incident: bool,
    child: UUID | None,
    open_prompt: tuple[UUID, UUID | None, UUID | None, UUID | None] | None,
    registry: Registry,
    model_version: int | None = None,
) -> Writes:
    """`child` is the confirmed child; `open_prompt` is (id, child, incident,
    question version) of the question that was open when the words arrived."""
    tags = result.incident_tags
    moments = tuple(
        _moment(moment, tags[i] if i < len(tags) else None, child, model_version)
        for i, moment in enumerate(result.moments)
    )
    said_by = _SOURCES.get(result.moments[0].source_label, "parent") if result.moments else "parent"

    reply = result.prompt_resolution
    answer = None
    passed_by = None
    if open_prompt is not None:
        prompt, asked_child, asked_incident, question = open_prompt
        if reply.status in ("answered", "declined") and asked_child and question:
            state = reply.fact_state
            code = "declined" if reply.status == "declined" else reply.selected_option_code
            if code is None:
                # A typed "skip" carries no option.
                code = "declined"
            span = _pair(state.span) if isinstance(state, Known) else None
            answer = Answer(asked_child, asked_incident or incident, prompt, question, code, span)
        elif reply.status == "unrelated_new_turn":
            passed_by = prompt

    facts: list[Fact] = []
    if child is not None:
        for key, state in result.stated.items():
            made = _fact(key, state, child, said_by, registry)
            if made is not None:
                facts.append(made)
        # A typed reply that could not be taken but worries is kept as a worry.
        if (
            reply.status == "needs_confirmation"
            and reply.fact_key is not None
            and isinstance(reply.fact_state, Unclear)
            and reply.fact_state.concern_signal
            and reply.fact_key not in result.stated
        ):
            made = _fact(reply.fact_key, reply.fact_state, child, said_by, registry)
            if made is not None:
                facts.append(made)
    for key, state in result.unsure_concerns.items():
        made = _fact(key, state, None, said_by, registry)
        if made is not None:
            facts.append(made)
    return Writes(incident, new_incident, moments, answer, tuple(facts), passed_by)
