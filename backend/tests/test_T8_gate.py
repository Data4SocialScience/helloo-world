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
card = Card("v", b"x" * 32, 60, 107, date(2030, 1, 1), True, False, (condition,), blocks)
snapshot = Snapshot(request, card, (definition,), (fact,), False, date(2026, 1, 1))


class Reader:
    def __init__(self):
        self.current = snapshot
        self.checked = False

    def read(self, scope, version):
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
    assert recheck(result.selected, reader) == "current"
    reader.current = replace(snapshot, card=replace(card, digest=b"y" * 32))
    assert recheck(result.selected, reader) == "content_changed"
    reader.current = replace(snapshot, request=replace(request, context_version=2))
    assert recheck(result.selected, reader) == "context_changed"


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
