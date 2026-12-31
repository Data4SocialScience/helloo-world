from dataclasses import replace
from datetime import date

import pytest

from app.guidance.gate import prepare, recheck
from app.guidance.types import (
    Assessment,
    Block,
    Card,
    Condition,
    Definition,
    Evidence,
    Request,
    Snapshot,
)

request = Request("family", "child", "incident", "turn", 90, True, True, False, 1)
condition = Condition("f", "revision", "q", "safety_critical")
definition = Definition("f", "revision", "q", True)
fact = Evidence(request, "revision", "q", False, "tap", True, False)
blocks = (Block("v", "a", "action", "A"), Block("v", "b", "caution", "B"))
card = Card("v", b"x" * 32, 60, 107, date(2030, 1, 1), True, False, (condition,), blocks, ("b",), 1)
snapshot = Snapshot(request, card, (definition,), (fact,), False, date(2026, 1, 1))


class Reader:
    def __init__(self):
        self.current = snapshot
        self.checked = False

    def read(self, scope, version, variant="general"):
        return self.current

    def require_safety_definitions(self, conditions, definitions):
        assert definitions["f"].question_version_id == "q"
        self.checked = True

    def assess(self, state, facts):
        assert self.checked
        assert facts["f"].value == state.evidence[0].value
        return Assessment("eligible", ("general",))


def gate(reader):
    return prepare(request, "v", card.digest, reader)


def test_standing_and_recheck():
    reader = Reader()
    result = gate(reader)
    assert result.selected is not None
    assert recheck(result.selected, request, reader) == "current"
    reader.current = replace(snapshot, card=replace(card, digest=b"y" * 32))
    assert recheck(result.selected, request, reader) == "content_changed"
    reader.current = replace(snapshot, request=replace(request, context_version=2))
    assert recheck(result.selected, request, reader) == "context_changed"


@pytest.mark.parametrize(
    "origin,standing", [("volunteered", False), ("tap", False), ("unknown", False)]
)
def test_F02_AC07_hold(origin, standing):
    reader = Reader()
    evidence = replace(
        fact, origin=origin, standing=standing, value=None if origin == "unknown" else False
    )
    reader.current = replace(snapshot, evidence=(evidence,))
    result = gate(reader)
    assert result.selected is None
    assert result.questions == (("f", "q"),)
    assert "action" not in repr(result)


@pytest.mark.parametrize(
    "changes",
    [
        dict(definitions=()),
        dict(definitions=(replace(definition, safety=False),)),
        dict(evidence=()),
        dict(evidence=(False,)),
        dict(evidence=(replace(fact, origin=None),)),
        dict(evidence=(replace(fact, concern=True),)),
        dict(evidence=(replace(fact, question="old"),)),
        dict(evidence=(replace(fact, scope=replace(request, child="other")),)),
        dict(family_excluded=True),
        dict(card=replace(card, servable=False)),
        dict(card=replace(card, version="old")),
        dict(card=replace(card, age_min=91)),
        dict(card=replace(card, review_date=snapshot.today)),
        dict(card=replace(card, placeholder=True)),
    ],
)
def test_F02_AC08_closed(changes):
    reader = Reader()
    reader.current = replace(snapshot, **changes)
    result = gate(reader)
    assert result.selected is None
    assert result.reason != "eligible"


def test_recheck_distinguishes_false_from_zero():
    reader = Reader()
    chosen = gate(reader).selected
    reader.current = replace(snapshot, evidence=(replace(fact, value=0),))
    assert recheck(chosen, request, reader) == "context_changed"


def test_missing_conditions_do_not_bypass_registry():
    reader = Reader()
    reader.current = replace(snapshot, card=replace(card, conditions=()))
    assert gate(reader).reason == "unexpected_binding"


@pytest.mark.parametrize("origin", ["reviewed_phrase", "tap"])
def test_current_answer_and_withdrawal(origin):
    reader = Reader()
    reader.current = replace(snapshot, evidence=(replace(fact, origin=origin),))
    chosen = gate(reader).selected
    assert chosen is not None
    reader.current = replace(reader.current, family_excluded=True)
    assert recheck(chosen, request, reader) == "content_changed"


def test_owner_veto_and_list_values():
    class Veto(Reader):
        def assess(self, state, facts):
            assert facts["f"].value == ("one", "two")
            assert not facts["f"].answered
            return Assessment("excluded", ())

    reader = Veto()
    reader.current = replace(
        snapshot,
        card=replace(card, conditions=(replace(condition, kind="applicability"),)),
        definitions=(replace(definition, safety=False),),
        evidence=(replace(fact, origin="volunteered", standing=False, value=("one", "two")),),
    )
    assert gate(reader).reason == "excluded"


def test_registry_failure_is_visible():
    from app.guidance.ports import InvalidRegistry

    class Reject(Reader):
        def require_safety_definitions(self, conditions, definitions):
            raise InvalidRegistry

    assert gate(Reject()).reason == "invalid_registry"


@pytest.mark.parametrize(
    "changes",
    [
        dict(age_months=59),
        dict(age_months=192),
        dict(band_open=False),
        dict(ordinary_allowed=False),
        dict(family=""),
    ],
)
def test_invalid_scope(changes):
    assert (
        prepare(replace(request, **changes), "v", card.digest, Reader()).reason == "invalid_request"
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(turn="new"),
        dict(ordinary_allowed=False),
        dict(band_open=False),
        dict(context_version=2),
    ],
)
def test_echo_recheck(change):
    class Echo(Reader):
        def read(self, scope, version, variant="general"):
            return replace(snapshot, request=scope, evidence=(replace(fact, scope=scope),))

    assert recheck(gate(Echo()).selected, replace(request, **change), Echo()) == "context_changed"


@pytest.mark.parametrize(
    "status,variants,reason",
    [
        ("held", ("general",), "held"),
        ("eligible", ("less_time",), "variant_unavailable"),
        ("excluded", ("general",), "excluded"),
    ],
)
def test_veto(status, variants, reason):
    class Owner(Reader):
        def assess(self, state, facts):
            return Assessment(status, variants)

    result = gate(Owner())
    assert result.reason == reason
    assert result.selected is None


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(card=replace(card, age_max=89)), "age"),
        (dict(card=replace(card, digest=b"z" * 32)), "content_changed"),
        (dict(definitions=(definition, definition)), "invalid_definition"),
        (dict(evidence=(fact, fact)), "invalid_evidence"),
        (
            dict(card=replace(card, conditions=(replace(condition, kind="bad"),))),
            "invalid_condition",
        ),
        (dict(evidence=(replace(fact, value=float("nan")),)), "invalid_origin"),
        (dict(evidence=(replace(fact, value=None),)), "invalid_origin"),
    ],
)
def test_guard_codes(changes, reason):
    reader = Reader()
    reader.current = replace(snapshot, **changes)
    assert gate(reader).reason == reason


@pytest.mark.parametrize(
    "bad",
    [
        blocks[1:],
        (blocks[0], replace(blocks[1], kind="action")),
        (replace(blocks[0], version="x"), blocks[1]),
        (replace(blocks[0], text=" "), blocks[1]),
        (replace(blocks[0], text=chr(8203)), blocks[1]),
        (replace(blocks[0], claim=""), blocks[1]),
        (blocks[0], replace(blocks[1], claim="a")),
        (blocks[0], replace(blocks[1], kind="x")),
    ],
)
def test_assembly(bad):
    reader = Reader()
    reader.current = replace(snapshot, card=replace(card, blocks=bad))
    assert gate(reader).reason == "invalid_assembly"


@pytest.mark.parametrize("value", ["unknown", " NOT_SURE ", "declined", ("unknown",)])
def test_uncertain(value):
    reader = Reader()
    reader.current = replace(snapshot, evidence=(replace(fact, value=value),))
    result = gate(reader)
    assert result.reason == ("declined" if value == "declined" else "held")
    assert result.questions == (("f", "q"),)


def test_concern_without_value():
    reader = Reader()
    reader.current = replace(
        snapshot,
        evidence=(replace(fact, value=None, origin="volunteered", standing=False, concern=True),),
    )
    assert gate(reader).reason == "concern"
    assert gate(reader).questions == (("f", "q"),)


def test_failure_and_version():
    from app.guidance.ports import ReaderFailure

    class Broken(Reader):
        def read(self, *args):
            raise self.error

    for error in (ReaderFailure(), RuntimeError("private")):
        reader = Broken()
        reader.error = error
        assert gate(reader).reason == "unavailable"
    assert gate(None).reason == "unavailable"
    assert prepare(request, "", card.digest, Reader()).reason == "invalid_request"
    assert "family" not in repr(snapshot)


def test_recheck_each_dependency():
    reader = Reader()
    chosen = gate(reader).selected
    reader.current = replace(snapshot, card=replace(card, age_max=99))
    assert recheck(chosen, request, reader) == "content_changed"
    reader.current = replace(snapshot, evidence=(replace(fact, origin="reviewed_phrase"),))
    assert recheck(chosen, request, reader) == "context_changed"
    plain = replace(
        snapshot, card=replace(card, conditions=(replace(condition, kind="applicability"),))
    )
    reader.current = plain
    chosen = gate(reader).selected
    reader.current = replace(plain, definitions=(replace(definition, safety=False),))
    assert recheck(chosen, request, reader) == "content_changed"


def test_variant_and_required_caution():
    class Variant(Reader):
        def read(self, scope, version, variant):
            return replace(snapshot, card=replace(card, variant=variant, required_cautions=("b",)))

        def assess(self, state, facts):
            return Assessment("eligible", ("less_time",))

    chosen = prepare(request, "v", card.digest, Variant(), "less_time").selected
    assert recheck(chosen, request, Variant()) == "current"
    reader = Reader()
    reader.current = replace(
        snapshot, card=replace(card, blocks=blocks[:1], required_cautions=("b",))
    )
    assert gate(reader).reason == "invalid_assembly"


def test_consistent_foreign_snapshot():
    other = replace(request, child="another")
    reader = Reader()
    reader.current = replace(snapshot, request=other, evidence=(replace(fact, scope=other),))
    assert gate(reader).reason == "context_changed"


def test_unrecognised_owner_status():
    class Owner(Reader):
        def assess(self, state, facts):
            return Assessment("invented", ("general",))

    assert gate(Owner()).reason == "invalid_assessment"


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(card=replace(card, age_max=89)), "content_changed"),
        (dict(card=replace(card, content_class=3)), "content_changed"),
        (dict(evidence=(replace(fact, standing=False),)), "context_changed"),
        (dict(evidence=(replace(fact, concern=True),)), "context_changed"),
    ],
)
def test_recheck_codes(changes, reason):
    reader = Reader()
    chosen = gate(reader).selected
    reader.current = replace(snapshot, **changes)
    if "card" in changes and changes["card"].content_class == 3:
        assert gate(reader).reason == "invalid_assembly"
    assert recheck(chosen, request, reader) == reason


@pytest.mark.parametrize("age", [89, 107])
def test_concern_precedes_age_and_decline(age):
    reader = Reader()
    other = replace(condition, key="g", question="q2", revision="r2")
    reader.current = replace(
        snapshot,
        card=replace(card, conditions=(condition, other), age_max=age),
        definitions=(definition, Definition("g", "r2", "q2", True)),
        evidence=(
            replace(fact, value=None, origin="declined", standing=False),
            replace(fact, revision="r2", question="q2", concern=True),
        ),
    )
    assert gate(reader).reason == "concern"
    assert gate(reader).questions == (("g", "q2"),)


def test_unprompted_cannot_stand():
    reader = Reader()
    reader.current = replace(snapshot, evidence=(replace(fact, origin="volunteered"),))
    assert gate(reader).reason == "invalid_origin"
