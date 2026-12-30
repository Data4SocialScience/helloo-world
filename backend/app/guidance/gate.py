from datetime import date
from math import isfinite

from .checks import complete
from .ports import InvalidRegistry, Reader, Unavailable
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
        prompted = item.origin in ("tap", "reviewed_phrase")
        unknown = item.origin in ("unknown", "declined")
        if (
            not (prompted or unknown or item.origin == "volunteered")
            or (item.standing and not prompted)
            or (unknown and item.value is not None)
            or (not unknown and not _valid(item.value))
        ):
            return GateResult("invalid_origin")
        if item.concern:
            return GateResult("concern")
        # DECISION_PENDING: D51. T7 clears standing on new words, even for a prior tap.
        answered = prompted and item.standing
        if c.kind == "safety_critical" and not answered:
            if item.origin != "declined":
                held[c.key, c.question] = None
            else:
                return GateResult("declined")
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
    if held:
        return GateResult("held", questions=tuple(held))
    if (
        decision.status != "eligible"
        or not isinstance(decision.variants, tuple)
        or card.variant not in decision.variants
    ):
        return GateResult("variant_unavailable")
    return GateResult("eligible", Selection(state))


def prepare(request: Request, version: str, digest: bytes, reader: Reader) -> GateResult:
    """One version at a time from a scoped, possibly batched reader."""
    if (
        not isinstance(request, Request)
        or not all(
            map(_id, (request.family, request.child, request.incident, request.turn, version))
        )
        or type(request.context_version) is not int
        or request.context_version < 1
        or type(request.age_months) is not int
        or not 60 <= request.age_months <= 191
        or request.band_open is not True
        or request.ordinary_allowed is not True
        or type(request.allow_placeholders) is not bool
        or not isinstance(digest, bytes)
        or len(digest) != 32
    ):
        return GateResult("invalid_request")
    try:
        state = reader.read(request, version)
        if not isinstance(state, Snapshot) or not isinstance(state.card, Card):
            return GateResult("unavailable")
        if state.request != request:
            return GateResult("context_changed")
        card = state.card
        if card.version != version or not isinstance(card.digest, bytes) or card.digest != digest:
            return GateResult("content_changed")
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
        if not _id(card.variant) or not complete(card):
            return GateResult("invalid_assembly")
        return _bindings(state, reader)
    except InvalidRegistry:
        return GateResult("invalid_registry")
    except Unavailable:
        return GateResult("unavailable")


def recheck(selected: Selection, reader: Reader) -> str:
    """T9 supplies a fresh reader under commit locks. Any change invalidates the selection."""
    old = selected.snapshot
    result = prepare(old.request, old.card.version, old.card.digest, reader)
    if result.selected is None:
        return result.reason
    new = result.selected.snapshot
    if new.card != old.card or new.definitions != old.definitions:
        return "content_changed"
    if new.evidence != old.evidence or any(
        type(now.value) is not type(before.value)
        for now, before in zip(new.evidence, old.evidence, strict=True)
    ):
        return "context_changed"
    return "current"
