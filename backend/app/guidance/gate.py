from datetime import date
from math import isfinite
from uuid import UUID

from app.core.log import log_event

from .checks import complete
from .ports import (
    CardUnreadable,
    ConflictingBinding,
    ContentChanged,
    InvalidRegistry,
    MissingDisclosure,
    MissingGeneralCaution,
    Reader,
    ReaderFailure,
)
from .types import (
    Assessment,
    Card,
    Condition,
    Definition,
    Evidence,
    Fact,
    GateResult,
    Request,
    Selection,
    Snapshot,
    Value,
)


def _id(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid(value: Value) -> bool:
    if isinstance(value, tuple):
        return bool(value) and all(_id(item) for item in value)
    if isinstance(value, float):
        return isfinite(value)
    return type(value) in (bool, int) or _id(value)


def _bindings(state: Snapshot, reader: Reader) -> GateResult:
    card = state.card
    if not all(
        isinstance(items, tuple) for items in (state.definitions, state.evidence, card.conditions)
    ):
        return GateResult("invalid_snapshot")
    definitions: dict[str, Definition] = {}
    revisions: set[str] = set()
    for d in state.definitions:
        if (
            not isinstance(d, Definition)
            or not all(map(_id, (d.key, d.revision, d.question_version_id)))
            or d.key in definitions
            or d.revision in revisions
            or type(d.safety) is not bool
        ):
            return GateResult("invalid_definition")
        definitions[d.key] = d
        revisions.add(d.revision)
    evidence: dict[str, Evidence] = {}
    for e in state.evidence:
        if not isinstance(e, Evidence) or not _id(e.revision) or e.revision in evidence:
            return GateResult("invalid_evidence")
        evidence[e.revision] = e
    facts: dict[str, Fact] = {}
    held: dict[tuple[str, str], None] = {}
    for c in card.conditions:
        if (
            not isinstance(c, Condition)
            or not _id(c.key)
            or c.kind not in ("safety_critical", "applicability", "personalisation")
        ):
            return GateResult("invalid_condition")
        definition = definitions.get(c.key)
        if definition is None or (definition.revision, definition.question_version_id) != (
            c.revision,
            c.question,
        ):
            return GateResult("definition_mismatch")
        if c.kind == "safety_critical" and not definition.safety:
            return GateResult("missing_safety_definition")
        item = evidence.get(c.revision)
        if item is None or item.scope != state.request or item.question != c.question:
            return GateResult("evidence_mismatch")
        if type(item.concern) is not bool or type(item.standing) is not bool:
            return GateResult("invalid_origin")
        ref = ((c.key, c.question),)
        if item.concern:
            return GateResult("concern", questions=ref)
        prompted = item.origin in ("tap", "reviewed_phrase")
        unknown = item.origin in ("unknown", "declined")
        if (
            not (prompted or unknown or item.origin == "volunteered")
            or (item.standing and not prompted)
            or (unknown and item.value is not None)
            or (not unknown and not _valid(item.value))
        ):
            return GateResult("invalid_origin")
        codes = item.value if isinstance(item.value, tuple) else (item.value,)
        markers = {v.strip().casefold() for v in codes if isinstance(v, str)}
        uncertain = bool(markers & {"unknown", "declined", "not_sure"})
        # DECISION_PENDING: D51. T7 clears standing on new words, even for a prior tap.
        answered = prompted and item.standing and not uncertain
        if c.kind == "safety_critical" and not answered:
            if item.origin != "declined" and "declined" not in markers:
                held[c.key, c.question] = None
            else:
                return GateResult("declined", questions=ref)
        facts[c.key] = Fact(item.value, answered, item.concern)
    if set(facts) != set(definitions) or set(evidence) != revisions:
        return GateResult("unexpected_binding")
    reader.require_safety_definitions(card.conditions, definitions)
    decision = reader.assess(state, facts)
    if not isinstance(decision, Assessment) or decision.status not in (
        "eligible",
        "held",
        "excluded",
    ):
        return GateResult("invalid_assessment")
    if decision.status == "excluded":
        return GateResult("excluded")
    if decision.status == "held":
        return GateResult("held", questions=decision.questions or tuple(held))
    if held:
        return GateResult("held", questions=tuple(held))
    if not isinstance(decision.variants, tuple) or card.variant not in decision.variants:
        return GateResult("variant_unavailable")
    return GateResult("eligible", Selection(state))


def valid_scope(request: Request) -> bool:
    return not (
        not isinstance(request, Request)
        or not all(map(_id, (request.family, request.child, request.incident, request.turn)))
        or type(request.context_version) is not int
        or request.context_version < 1
        or type(request.age_months) is not int
        or not 60 <= request.age_months <= 191
        or request.band_open is not True
        or request.ordinary_allowed is not True
        or type(request.allow_placeholders) is not bool
    )


def _concerns(state: Snapshot) -> tuple[tuple[str, str], ...]:
    # Only exact scoped references may leave this gate, even on a refusal.
    pinned = {
        (d.key, d.revision, d.question_version_id)
        for d in state.definitions
        if isinstance(d, Definition)
    }
    concerned = {
        (e.revision, e.question)
        for e in state.evidence
        if isinstance(e, Evidence) and e.scope == state.request and e.concern is True
    }
    return tuple(
        dict.fromkeys(
            (c.key, c.question)
            for c in state.card.conditions
            if isinstance(c, Condition)
            and (c.key, c.revision, c.question) in pinned
            and (c.revision, c.question) in concerned
        )
    )


def prepare(
    request: Request, version: str, digest: bytes, reader: Reader, variant: str = "general"
) -> GateResult:
    result = _prepare(request, version, digest, reader, variant)
    if result.reason in (
        "invalid_condition",
        "invalid_definition",
        "missing_safety_definition",
        "definition_mismatch",
        "invalid_request",
        "invalid_snapshot",
        "unexpected_binding",
        "content_changed",
        "unavailable",
        "unservable",
        "invalid_assembly",
        "conflicting_binding",
        "missing_general_caution",
        "missing_disclosure",
        "invalid_registry",
    ):
        report_card(result.reason, version)
    return result


def report_card(reason: str, version: str) -> None:
    try:
        key = str(UUID(version))
    except (ValueError, TypeError, AttributeError):
        key = "invalid_id"
    try:
        log_event("guidance_authoring", "warning", reason=reason, version=key)
    except OSError:
        # A failed diagnostic sink must not discard other eligible cards.
        pass


def _prepare(
    request: Request, version: str, digest: bytes, reader: Reader, variant: str = "general"
) -> GateResult:
    """One version at a time from a scoped, possibly batched reader."""
    if (
        not valid_scope(request)
        or not _id(version)
        or not isinstance(digest, bytes)
        or len(digest) != 32
    ):
        return GateResult("invalid_request")
    try:
        state = reader.read(request, version, variant)
        if state is None:
            raise ReaderFailure
        if not isinstance(state, Snapshot) or not isinstance(state.card, Card):
            return GateResult("invalid_snapshot")
        if state.request != request:
            return GateResult("context_changed")
        card = state.card
        if card.version != version or not isinstance(card.digest, bytes) or card.digest != digest:
            return GateResult("content_changed")
        concerns = _concerns(state)
        if concerns:
            return GateResult("concern", questions=concerns)
        if (
            state.family_excluded is not False
            or card.servable is not True
            or type(card.placeholder) is not bool
            or (card.placeholder and not request.allow_placeholders)
            or type(state.today) is not date
            or type(card.review_date) is not date
            or state.today >= card.review_date
        ):
            return GateResult("unservable")
        if (
            type(card.age_min) is not int
            or type(card.age_max) is not int
            or not card.age_min <= request.age_months <= card.age_max
        ):
            return GateResult("age")
        if card.variant != variant or not _id(card.variant) or not complete(card):
            return GateResult("invalid_assembly")
        return _bindings(state, reader)
    except ContentChanged:
        return GateResult("content_changed")
    except ConflictingBinding:
        return GateResult("conflicting_binding")
    except MissingDisclosure:
        return GateResult("missing_disclosure")
    except MissingGeneralCaution:
        return GateResult("missing_general_caution")
    except InvalidRegistry:
        return GateResult("invalid_registry")
    except CardUnreadable:
        return GateResult("unavailable")
    except ReaderFailure:
        return GateResult("dependency")
    except Exception:  # noqa: BLE001 - cannot prove unknown failures are card-local
        return GateResult("dependency")


def recheck(selected: Selection, current_request: Request, reader: Reader) -> str:
    """T9 supplies a fresh reader under commit locks. Any change invalidates the selection."""
    old = selected.snapshot
    if current_request != old.request:
        return "context_changed"
    result = prepare(current_request, old.card.version, old.card.digest, reader, old.card.variant)
    if result.selected is None:
        if result.reason in ("unservable", "content_changed", "invalid_assembly", "age"):
            return "content_changed"
        if result.reason in (
            "context_changed",
            "held",
            "excluded",
            "concern",
            "declined",
            "variant_unavailable",
            "evidence_mismatch",
        ):
            return "context_changed"
        return "unavailable"
    new = result.selected.snapshot
    if new.card != old.card or new.definitions != old.definitions:
        return "content_changed"
    if new.evidence != old.evidence or any(
        type(now.value) is not type(before.value)
        for now, before in zip(new.evidence, old.evidence, strict=True)
    ):
        return "context_changed"
    return "current"
