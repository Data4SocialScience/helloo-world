"""Slice 3 without a database: replaying the record, and fact definitions from
T4's readers. Invented values only.
"""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.guidance.types import Condition, Definition, Request
from app.understanding import registry as registry_module
from app.understanding.guidance_port import OtherScope, RecordedFacts
from app.understanding.prompts_reply import PromptOption
from app.understanding.recorded import Answered, Asked, Said, replay
from app.understanding.registry import Question, Registry
from app.understanding.types import (
    CardConditionSpec,
    Declined,
    FactOrigin,
    Known,
    Unclear,
    Unknown,
    evaluate_condition_fact,
    may_ask_clarification,
)
from tests.understanding.conftest import NOW

CONVERSATION, INCIDENT, CHILD, QUESTION, REVISION = (uuid4() for _ in range(5))
CONDITION = CardConditionSpec("safety_critical", "hurt", "eq", True, True, QUESTION)


def _registry():
    spec = registry_module.FactDefinitionSpec(
        "hurt", "boolean", safety_conditions=(CONDITION,), question_version_id=QUESTION
    )
    question = Question(
        QUESTION, "hurt", REVISION, (PromptOption("yes", True), PromptOption("no", False))
    )
    return Registry({"hurt": spec}, {QUESTION: question})


def _at(minutes):
    return NOW + timedelta(minutes=minutes)


def _answer(minutes, code, *, prompt=None, tapped=True, asked=None, question=QUESTION):
    return Answered(
        _at(minutes),
        uuid4(),
        CHILD,
        INCIDENT,
        "hurt",
        code,
        question,
        prompt or uuid4(),
        None if tapped else (0, 2),
        tapped,
        _at(minutes - 1 if asked is None else asked),
    )


def _said(minutes, code, concern, *, child=CHILD, source="parent"):
    return Said(_at(minutes), uuid4(), child, INCIDENT, "hurt", code, concern, source, (0, 2))


def _state(*events):
    memory = replay(
        events, conversation=CONVERSATION, incident=INCIDENT, child=CHILD, registry=_registry()
    )
    return memory.state_for(child_id=CHILD, incident_id=INCIDENT, fact_key="hurt")


def test_T7_a_tapped_answer_stands_from_when_it_was_asked():
    state = _state(_answer(10, "no", asked=5))
    assert isinstance(state, Known) and state.origin is FactOrigin.PROMPTED_TAP
    assert state.stands_to == _at(5)
    stands = evaluate_condition_fact(state, CONDITION, latest_words_at=_at(5))
    after_words = evaluate_condition_fact(state, CONDITION, latest_words_at=_at(6))
    assert (stands.card_effect, after_words.card_effect) == ("pass", "hold_needs_question")


def test_T7_a_second_answer_to_a_new_question_uses_the_one_recheck():
    state = _state(_answer(10, "no"), _answer(20, "no"))
    assert isinstance(state, Known) and state.reoffered
    assert may_ask_clarification(state, CONDITION, latest_words_at=_at(30)) is False


def test_T7_a_question_put_after_a_worry_is_that_rechecks():
    state = _state(_said(1, "yes", True), Asked(_at(2), CHILD, INCIDENT, "hurt"))
    assert isinstance(state, Known) and state.reoffered
    first = _state(Asked(_at(1), CHILD, INCIDENT, "hurt"), _said(2, "yes", True))
    assert isinstance(first, Known) and not first.reoffered


def test_T7_skip_is_replayed_and_never_erases_a_worry():
    assert isinstance(_state(_answer(5, "declined")), Declined)
    kept = _state(_said(1, "yes", True), _answer(5, "declined"))
    assert isinstance(kept, Known) and kept.value is True and kept.prompt_declined


def test_T7_rows_are_replayed_in_the_order_they_happened():
    events = (_said(20, "yes", True), _answer(10, "no"))
    state = _state(*events)
    assert isinstance(state, Known) and state.value is True, "the later worry wins"


def test_T7_an_answer_to_a_wording_no_longer_asked_is_held_as_a_worry():
    state = _state(_answer(5, "dunno", question=uuid4()))
    assert isinstance(state, Unclear) and state.concern_signal


def test_T7_another_persons_reassurance_is_never_a_value():
    assert isinstance(_state(_said(1, "no", False, source="someone_else")), Unknown)
    worry = _state(_said(1, None, True, source="someone_else"))
    assert isinstance(worry, Unclear) and worry.reported


def _facts():
    memory = replay(
        (_answer(10, "no"),),
        conversation=CONVERSATION,
        incident=INCIDENT,
        child=CHILD,
        registry=_registry(),
    )
    return RecordedFacts(memory, CHILD, INCIDENT, CONVERSATION, _registry())


def _scope(child):
    return Request("f", str(child), str(INCIDENT), "t", 100, True, True, True, 1)


def test_T7_the_card_check_is_answered_for_this_child_only():
    definition = Definition("hurt", str(REVISION), str(QUESTION), True)
    told = _facts().state_for(_scope(CHILD), definition, latest_words_at=_at(9))
    assert (told.origin, told.standing) == ("tap", True)
    with pytest.raises(OtherScope):
        _facts().state_for(_scope(uuid4()), definition, latest_words_at=_at(9))


def test_T7_a_safety_condition_without_its_definition_is_refused():
    facts = _facts()
    good = Condition("hurt", str(REVISION), str(QUESTION), "safety_critical", "eq", True, True)
    facts.require_safety_definitions((good,), {})
    unknown = Condition("other", str(REVISION), str(QUESTION), "safety_critical", "eq", True, True)
    with pytest.raises(ValueError):
        facts.require_safety_definitions((unknown,), {})


def _card(*conditions):
    return SimpleNamespace(conditions=conditions)


def _condition(question, kind="safety_critical", operator="eq", value=True):
    return SimpleNamespace(
        question_version_id=question,
        fact_version_id=REVISION,
        kind=kind,
        operator=operator,
        value=value,
        exclusion=True,
    )


def _read(question, value_type="boolean", options=(True, False)):
    return SimpleNamespace(
        version_id=question,
        fact=SimpleNamespace(version_id=REVISION, key="hurt", value_type=value_type),
        options=tuple(SimpleNamespace(code=str(v).lower(), value=v, label="x") for v in options),
    )


def test_T7_definitions_come_from_the_cards_conditions(monkeypatch):
    question, card = uuid4(), uuid4()
    monkeypatch.setattr(
        registry_module,
        "read_card",
        lambda tx, v: _card(_condition(question)) if v == card else None,
    )
    monkeypatch.setattr(registry_module, "read_question", lambda tx, q, f: _read(q))
    built = registry_module.build(None, (card, uuid4()))
    spec = built.definitions["hurt"]
    assert spec.safety_critical and spec.question_version_id == question
    assert spec.value_raises_concern(True) and not spec.value_raises_concern(False)
    assert built.code_for("hurt", True) == "true"
    assert built.value_for("hurt", "false") is False
    assert "behaviour" in built.definitions, "the moment's own details"


def test_T7_two_current_wordings_of_one_question_open_nothing(monkeypatch):
    first, second = uuid4(), uuid4()
    monkeypatch.setattr(
        registry_module, "read_card", lambda tx, v: _card(_condition(first), _condition(second))
    )
    monkeypatch.setattr(registry_module, "read_question", lambda tx, q, f: _read(q))
    spec = registry_module.build(None, (uuid4(),)).definitions["hurt"]
    assert spec.question_version_id is None and spec.safety_critical


def test_T7_an_unreadable_question_or_a_fact_without_a_safe_value_defines_nothing(monkeypatch):
    question = uuid4()
    monkeypatch.setattr(registry_module, "read_card", lambda tx, v: _card(_condition(question)))
    monkeypatch.setattr(registry_module, "read_question", lambda tx, q, f: None)
    assert "hurt" not in registry_module.build(None, (uuid4(),)).definitions
    monkeypatch.setattr(
        registry_module, "read_card", lambda tx, v: _card(_condition(question, operator="exists"))
    )
    monkeypatch.setattr(registry_module, "read_question", lambda tx, q, f: _read(q))
    assert "hurt" not in registry_module.build(None, (uuid4(),)).definitions
