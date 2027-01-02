"""The one place an ordinary answer is released. Each ingredient is removed in
turn, and no advice comes out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest

from app.talk.ports import Admitted, Block, Checked, Cleared, Committed, Draft, Label, Step, Stored
from app.talk.release import Releasable, Withheld, release, release_stored

TURN = uuid4()
OTHER = uuid4()
ADVICE = Block("action", "card", ("claim",), "PLACEHOLDER_UNREVIEWED")
WITHDRAWN = Block("notice", "bundle", (), "PLACEHOLDER_UNREVIEWED")
DRAFT = Draft("guidance", (ADVICE,), (("version", 1),), "child", None, (), False)


def parts(**changes: Any) -> dict[str, Any]:
    checked = Checked(TURN, DRAFT)
    return {
        "admitted": Admitted(TURN, (0, 0), object()),
        "cleared": Cleared(TURN, "none", lambda: True),
        "checked": checked,
        "committed": Committed(TURN, uuid4(), uuid4(), checked),
        "label": "current",
        "current": lambda admitted: True,
        **changes,
    }


def fresh(**changes: Any) -> Releasable | Withheld:
    return release(TURN, notice=WITHDRAWN, **parts(**changes))


def test_every_ingredient_releases_the_checked_and_saved_advice() -> None:
    answer = fresh()
    assert isinstance(answer, Releasable)
    assert answer.blocks == (ADVICE,) and answer.label == "current"


@pytest.mark.parametrize("ingredient", ["admitted", "cleared", "checked", "committed"])
@pytest.mark.parametrize("value", [None, True, "clear", object()])
def test_a_missing_or_forged_ingredient_releases_nothing(ingredient: str, value: object) -> None:
    assert isinstance(fresh(**{ingredient: value}), Withheld)


@pytest.mark.parametrize("ingredient", ["admitted", "cleared", "checked", "committed"])
def test_another_messages_ingredient_releases_nothing(ingredient: str) -> None:
    theirs = replace(parts()[ingredient], turn=OTHER)
    assert isinstance(fresh(**{ingredient: theirs}), Withheld)


def test_a_draft_checked_for_another_message_releases_nothing_even_if_saved() -> None:
    theirs = Checked(OTHER, DRAFT)
    saved = Committed(TURN, uuid4(), uuid4(), theirs)
    assert fresh(checked=theirs, committed=saved) == Withheld("output_check")


def test_what_was_saved_must_be_what_was_checked() -> None:
    other = Checked(TURN, replace(DRAFT, blocks=(replace(ADVICE, text="different"),)))
    assert isinstance(fresh(committed=Committed(TURN, uuid4(), uuid4(), other)), Withheld)


@pytest.mark.parametrize("answer", [False, None, 1, "yes"])
def test_only_an_explicit_true_passes_the_safety_gate(answer: object) -> None:
    result = fresh(current=lambda admitted: answer)
    assert result == Withheld("superseded_by_safety")


def test_the_safety_gate_is_asked_last() -> None:
    asked: list[str] = []

    def current(admitted: Admitted) -> bool:
        asked.append("gate")
        return True

    assert isinstance(fresh(current=current, cleared=None), Withheld)
    assert asked == []


@pytest.mark.parametrize("label", ["withdrawn", "being_reviewed", "no_longer_fits"])
def test_advice_that_no_longer_holds_is_replaced_by_the_notice(label: Label) -> None:
    answer = fresh(label=label)
    assert isinstance(answer, Releasable)
    assert answer.blocks == (WITHDRAWN,) and answer.cards == () and answer.label == label


def stored(**changes: Any) -> Stored:
    values: dict[str, Any] = {
        "turn": TURN,
        "reply_id": uuid4(),
        "conversation_id": uuid4(),
        "kind": "guidance",
        "blocks": (ADVICE,),
        "cards": (("version", 1),),
        "child": "child",
        "gated": (0, 0),
        "superseded": False,
        **changes,
    }
    return Stored(**values)


def again(record: object, **changes: Any) -> Releasable | Withheld:
    values: dict[str, Any] = {
        "admitted": Admitted(TURN, (0, 0), object()),
        "label": "current",
        "current": lambda admitted: True,
        "detected_since": lambda gated: False,
        **changes,
    }
    return release_stored(TURN, stored=record, notice=WITHDRAWN, **values)


def test_a_saved_answer_is_replayed_only_through_the_same_gate() -> None:
    assert isinstance(again(stored()), Releasable)
    assert isinstance(again(None), Withheld)
    assert isinstance(again(stored(turn=OTHER)), Withheld)
    assert isinstance(again(stored(), admitted=None), Withheld)
    assert isinstance(again(stored(), current=lambda admitted: False), Withheld)


@pytest.mark.parametrize(
    ("record", "latest"),
    [(stored(superseded=True), (0, 0)), (stored(), (1, 1)), (stored(), (2, 1))],
    ids=["marked", "detected_since", "detected_in_a_later_run"],
)
def test_advice_from_before_a_safety_concern_is_never_replayed(
    record: Stored, latest: tuple[int, int]
) -> None:
    result = again(record, admitted=Admitted(TURN, latest, object()))
    assert result == Withheld("superseded_by_safety")


def test_only_the_release_module_can_build_an_answer() -> None:
    built: Callable[..., Any] = Releasable
    with pytest.raises(TypeError):
        built(
            turn=TURN,
            reply_id=uuid4(),
            conversation_id=uuid4(),
            kind="guidance",
            blocks=(ADVICE,),
            cards=(),
            child=None,
            label="current",
            gated=(0, 0),
            seal=object(),
        )


def test_an_answer_cannot_be_copied_with_other_words_or_subclassed() -> None:
    answer = fresh()
    assert isinstance(answer, Releasable)
    with pytest.raises((TypeError, ValueError)):
        replace(answer, blocks=(replace(ADVICE, text="unchecked"),))
    with pytest.raises(TypeError):
        type("Forged", (Releasable,), {})


def test_an_answer_for_a_child_the_parent_did_not_choose_is_withheld() -> None:
    assert isinstance(fresh(selected="child"), Releasable)
    assert fresh(selected="other") == Withheld("another_child")
    assert again(stored(), selected="other") == Withheld("another_child")
    assert isinstance(again(stored(), selected="child"), Releasable)


@pytest.mark.parametrize("answer", [False, None, 1])
def test_a_clearance_that_is_not_accepted_releases_nothing(answer: object) -> None:
    cleared = Cleared(TURN, "none", lambda: answer)  # type: ignore[arg-type, return-value]
    assert fresh(cleared=cleared) == Withheld("assessment")


def test_a_clearance_is_not_spent_on_an_answer_the_gate_refuses() -> None:
    spent: list[bool] = []
    cleared = Cleared(TURN, "none", lambda: not spent.append(True))
    assert isinstance(fresh(cleared=cleared, current=lambda admitted: False), Withheld)
    assert spent == []


@pytest.mark.parametrize("answer", [True, None, 1])
def test_a_replay_needs_history_to_say_nothing_was_detected(answer: object) -> None:
    asked: list[object] = []

    def since(gated: object) -> object:
        asked.append(gated)
        return answer

    assert again(stored(), detected_since=since) == Withheld("safety_unsettled")
    assert asked == [(0, 0)]


def test_an_answer_carries_the_mark_it_was_admitted_at() -> None:
    admitted = Admitted(TURN, (3, 2), object())
    answer = fresh(admitted=admitted)
    assert isinstance(answer, Releasable) and answer.gated == (3, 2)
    replayed = again(stored(gated=(3, 2)), admitted=admitted)
    assert isinstance(replayed, Releasable) and replayed.gated == (3, 2)


@pytest.mark.parametrize("label", ["withdrawn", "being_reviewed", "no_longer_fits"])
def test_advice_that_no_longer_holds_asks_no_question(label: Label) -> None:
    question = Step("fact", "PLACEHOLDER_UNREVIEWED")
    current = again(stored(step=question))
    assert isinstance(current, Releasable) and current.step == question
    answer = again(stored(step=question), label=label)
    assert isinstance(answer, Releasable) and answer.step is None
