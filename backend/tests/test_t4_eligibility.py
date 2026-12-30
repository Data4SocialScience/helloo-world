"""SR-11. A hold or exclusion carries no action text."""

from dataclasses import replace
from datetime import date
from unittest.mock import create_autospec
from uuid import uuid4

import pytest

from app.content.reads import CardCandidate, Claim, Condition, Variant
from app.records import FamilyTransaction, Result, Role

FACT = uuid4()
Q = uuid4()


def sample(kind="safety_critical", **changes):
    condition = Condition(1, kind, FACT, Q, "eq", False, False, None, "fixture", "boolean")
    card = CardCandidate(
        version_id=uuid4(),
        card_id=uuid4(),
        revision=2,
        reviewed_hash=b"a" * 32,
        review_date=date.max,
        age_min_months=60,
        age_max_months=191,
        content_class=3,
        title="fixture",
        claims=(Claim(1, "action", "general", "fixture", True, uuid4()),),
        conditions=(condition,),
        variants=(Variant("general", ()), Variant("less_time", (1,))),
        exclusions=("blocked",),
        red_flags=(),
        events=(),
        facets=(),
        contexts=(),
        techniques=(),
        adaptations=(),
        incompatible_cards=(),
        examples=("fixture",),
        disclosure="fixture",
    )
    return replace(card, **changes)


def fact(value, *, answered=True, concern=False):
    from app.content.eligibility import FactInput

    return FactInput(value=value, answered=answered, concern=concern)


def decide(card, facts, **kw):
    from app.content.eligibility import assess

    params = dict(
        age_months=60,
        bands=(True, True, True),
        active_exclusions=frozenset(),
        family_excluded=False,
    )
    return assess(card, {k: fact(v) for k, v in facts.items()}, **(params | kw))


@pytest.mark.parametrize("value", [None, "unknown", "declined", 0, [], float("nan")])
def test_F02_AC07_unknown_safety_never_becomes_false(value):
    card = sample()
    result = decide(card, {FACT: value})
    assert result.status == "held" and result.questions == ((Q, FACT),)
    assert result.variants == () and "fixture" not in repr(result)


def test_F02_AC07_explicit_false_and_exclusion():
    card = sample()
    assert decide(card, {FACT: False}).status == "eligible"
    assert decide(card, {FACT: True}).status == "excluded"
    exclusion = replace(card.conditions[0], exclusion=True)
    assert decide(replace(card, conditions=(exclusion,)), {FACT: False}).status == "excluded"
    assert decide(card, {uuid4(): False}).status == "held"


@pytest.mark.parametrize("kind", ["applicability", "personalisation"])
def test_F02_AC08_unknown_noncritical_general(kind):
    card = sample(kind)
    assert decide(card, {}).variants == ("general",)
    assert decide(card, {FACT: False}).variants == ("general", "less_time")
    assert decide(card, {FACT: True}).variants == ("general",)


@pytest.mark.parametrize(
    "age,bands,allowed",
    [
        (59, (True, True, True), False),
        (60, (True, False, False), True),
        (107, (False, True, True), False),
        (108, (False, True, False), True),
        (144, (True, True, False), False),
        (191, (False, False, True), True),
        (192, (True, True, True), False),
    ],
)
def test_F02_AC07_band_and_family_exclusions_precede_clarification(age, bands, allowed):
    card = sample()
    assert decide(card, {}, age_months=age, bands=bands).status == (
        "held" if allowed else "excluded"
    )
    assert decide(card, {}, family_excluded=True).status == "excluded"
    assert decide(card, {}, active_exclusions={"blocked"}).status == "excluded"
    assert decide(replace(card, age_min_months=61), {}).status == "excluded"


def test_F07_AC09_AC19_recheck_locks_before_read_and_refuses_changed_snapshot(monkeypatch):
    from app.content import eligibility

    card = sample()
    tx = create_autospec(FamilyTransaction, instance=True)
    tx.role = Role.APP
    seen = []

    def execute(stmt, params):
        seen.append(stmt)
        return Result([], 0)

    tx.execute.side_effect = execute

    def changed(transaction, version):
        assert transaction is tx and version == card.version_id
        assert "pg_advisory_xact_lock_shared" in seen[0]
        return replace(card, reviewed_hash=b"b" * 32)

    monkeypatch.setattr(eligibility, "read_card", changed)
    result = eligibility.recheck(
        tx,
        card.version_id,
        card.reviewed_hash,
        {FACT: fact(False)},
        age_months=60,
        bands=(True, True, True),
        active_exclusions=frozenset(),
    )
    assert result.status == "excluded" and result.variants == ()


@pytest.mark.parametrize(
    "op,expected,value,status",
    [
        ("gte", 1, 0, "excluded"),
        ("lte", 1, 0, "eligible"),
        ("gte", 0, False, "held"),
        ("exists", None, 0, "eligible"),
        ("exists", None, "unknown", "held"),
        ("in", ("one", "two"), "two", "eligible"),
        ("in", ("one", "two"), "other", "excluded"),
    ],
)
def test_F02_AC07_typed_operators(op, expected, value, status):
    card = sample()
    c = replace(
        card.conditions[0],
        operator=op,
        value=expected,
        value_type="list" if op == "in" else "number",
    )
    assert decide(replace(card, conditions=(c,)), {FACT: value}).status == status


def test_F07_AC19_family_stop_applies_to_the_card_not_just_one_version(monkeypatch):
    from app.content import eligibility

    card = sample()
    tx = create_autospec(FamilyTransaction, instance=True)
    tx.role = Role.APP
    tx.execute.side_effect = [Result([], 0), Result([(1,)], 1)]
    monkeypatch.setattr(eligibility, "read_card", lambda *_: card)
    decision = eligibility.recheck(
        tx,
        card.version_id,
        card.reviewed_hash,
        {FACT: fact(False)},
        age_months=60,
        bands=(True, True, True),
        active_exclusions=frozenset(),
    )
    assert decision.status == "excluded"
    assert tx.execute.call_args.args[1] == (card.card_id,)
    assert "reinstated_at IS NULL" in tx.execute.call_args.args[0]


def scoped(card, item):
    from app.content.eligibility import assess

    return assess(
        card,
        {FACT: item},
        age_months=60,
        bands=(True, True, True),
        active_exclusions=set(),
        family_excluded=False,
    )


def test_F02_AC07_missing_provenance_cannot_open_a_card():
    with pytest.raises(TypeError):
        scoped(sample(), False)
    from app.content.eligibility import FactInput

    with pytest.raises(TypeError):
        FactInput(value=False)
    with pytest.raises(TypeError):
        FactInput(value=False, answered=1, concern=False)


@pytest.mark.parametrize("exclusion", [True, False])
def test_F02_AC07_mention_can_block_but_only_answer_can_clear(exclusion):
    card = sample()
    c = replace(card.conditions[0], exclusion=exclusion)
    card = replace(card, conditions=(c,))
    safe = exclusion
    held = scoped(card, fact(safe, answered=False))
    assert held.status == "held" and held.questions == ((Q, FACT),)
    assert scoped(card, fact(not safe, answered=False)).status == "excluded"
    assert scoped(card, fact(safe)).status == "eligible"
    for value in (safe, None):
        for answered in (True, False):
            assert scoped(card, fact(value, answered=answered, concern=True)).status == "excluded"


@pytest.mark.parametrize(
    "value", [["other", "one"], ("one",), {"one"}, frozenset({"two"}), ["unknown", "one"]]
)
def test_F02_AC07_any_member_counts_for_lists(value):
    for kind in ("applicability", "safety_critical"):
        card = sample(kind)
        c = replace(card.conditions[0], value_type="list", operator="in", value=("one", "two"))
        assert (
            decide(replace(card, conditions=(replace(c, exclusion=True),)), {FACT: value}).status
            == "excluded"
        )
        assert decide(replace(card, conditions=(c,)), {FACT: value}).status == "eligible"


@pytest.mark.parametrize("value", [[], (), set(), [" "], ["not_sure"], ["Unknown"]])
def test_F02_AC07_empty_list_is_unknown_even_for_exists(value):
    card = sample()
    c = replace(card.conditions[0], value_type="list", operator="exists", value=None)
    card = replace(card, conditions=(c,))
    assert decide(card, {FACT: value}).status == "held"
    assert decide(card, {FACT: ("one",)}).status == "eligible"


@pytest.mark.parametrize("value", ["unknown", "Unknown", "not_sure", " Declined "])
def test_F02_AC07_reserved_code_never_disproves_exclusion(value):
    card = sample()
    c = replace(card.conditions[0], value_type="code", value="one", exclusion=True)
    assert decide(replace(card, conditions=(c,)), {FACT: value}).status == "held"


def test_F02_AC08_card_requirement_and_variant_selector():
    card = sample("applicability", variants=(Variant("general", ()), Variant("less_time", ())))
    assert decide(card, {FACT: True}).status == "excluded"
    assert decide(card, {}).variants == ("general",)
    assert decide(card, {FACT: False}).variants == ("general",)
    extra = replace(card.conditions[0], number=2, fact_version_id=uuid4())
    card = replace(sample("applicability"), conditions=(*card.conditions, extra))
    assert decide(card, {FACT: False}).variants == ("general",)


def test_F07_AC19_recheck_requires_answer_and_app_role(monkeypatch):
    from app.content import eligibility

    card = sample()
    tx = create_autospec(FamilyTransaction, instance=True)
    tx.execute.return_value = Result([], 0)
    monkeypatch.setattr(eligibility, "read_card", lambda *_: card)

    def check():
        return eligibility.recheck(
            tx,
            card.version_id,
            card.reviewed_hash,
            {FACT: fact(False, answered=False)},
            age_months=60,
            bands=(True, True, True),
            active_exclusions=set(),
        )

    tx.role = None
    assert check().status == "excluded"
    tx.execute.assert_not_called()
    tx.role = Role.APP
    assert check().status == "held"


def test_F02_AC07_empty_list_cannot_clear_safety_exclusion():
    card = sample("safety_critical")
    rule = replace(
        card.conditions[0], value_type="list", operator="in", value=("one", "two"), exclusion=True
    )
    assert decide(replace(card, conditions=(rule,)), {FACT: []}).status == "held"
