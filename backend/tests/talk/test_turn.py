"""The order of one message (F02-S03 to S12), against stand-ins."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import pytest

from app.llm.budget import ReplyBudget
from app.records import FamilyScope
from app.talk.ports import (
    Busy,
    Changed,
    Checked,
    Cleared,
    Finding,
    Gone,
    Label,
    LeaseLost,
    NoAnswer,
    Paused,
    Removed,
    Reused,
    SafetyMoved,
    Stored,
    StoredSafety,
    Turn,
    Unassessed,
)
from app.talk.turn import Answer, Failed, Help, Outcome, Refused, run
from tests.talk.standins import ADVICE, CANARY, DRAFT, HELP, NOTICE, World

TURN = Turn(FamilyScope(uuid4()), uuid4(), CANARY)


def go(world: World) -> Outcome:
    return asyncio.run(run(TURN, world.ports(), ReplyBudget(10)))


def test_one_message_in_order_ends_with_the_gate() -> None:
    world = World()
    outcome = go(world)
    assert isinstance(outcome, Answer)
    assert outcome.answer.blocks == (ADVICE,)
    assert world.calls == [
        "admit",
        "open",
        "start",
        "assess",
        "finish",
        "answer",
        "commit",
        "label",
        "current",
    ]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"admits": False}, Failed("storage_unavailable")),
        ({"assessment": Unassessed("timeout")}, Failed("model_unavailable")),
        ({"assessment": Cleared(uuid4(), "none")}, Failed("model_unavailable")),
        ({"assessment": "clear"}, Failed("model_unavailable")),
        ({"answering": NoAnswer("output_check")}, Failed("model_unavailable")),
        ({"answering": DRAFT}, Failed("model_unavailable")),
        ({"answering": Checked(uuid4(), DRAFT)}, Failed("model_unavailable")),
        ({"commitment": SafetyMoved()}, Failed("model_unavailable", superseded=True)),
        ({"commitment": Changed()}, Failed("model_unavailable")),
        ({"is_current": False}, Failed("model_unavailable", superseded=True)),
    ],
    ids=[
        "not_admitted",
        "not_assessed",
        "cleared_for_another_message",
        "not_a_clearance",
        "output_check_failed",
        "unchecked_draft",
        "checked_for_another_message",
        "safety_moved",
        "content_changed",
        "concern_before_sending",
    ],
)
def test_without_each_step_no_advice_comes_out(change: dict[str, Any], expected: Failed) -> None:
    world = World()
    for name, value in change.items():
        setattr(world, name, value)
    assert go(world) == expected


@pytest.mark.parametrize(
    "assessment",
    [{"assessment": Unassessed("x")}, {"assessment": Cleared(uuid4(), "none")}],
    ids=["failed", "another_message"],
)
def test_nothing_is_composed_or_saved_without_a_clearance(assessment: dict[str, Any]) -> None:
    world = World()
    world.assessment = assessment["assessment"]
    go(world)
    assert "answer" not in world.calls and "commit" not in world.calls
    assert world.cancelled == 1 and "release" in world.calls


@pytest.mark.parametrize("answering", [DRAFT, Checked(uuid4(), DRAFT)], ids=["unchecked", "theirs"])
def test_a_draft_not_checked_for_this_message_is_never_saved(answering: object) -> None:
    world = World()
    world.answering = answering
    assert go(world) == Failed("model_unavailable")
    assert "commit" not in world.calls


def test_a_concern_in_the_message_gets_help_with_no_storage_in_front_of_it() -> None:
    world = World()
    world.assessment = Finding(TURN.message, "hit")

    async def scenario() -> None:
        outcome = await run(TURN, world.ports(), ReplyBudget(10))
        assert isinstance(outcome, Help) and outcome.reply is HELP
        assert world.cancelled == 1
        assert world.calls == ["admit", "open", "start", "assess", "help"]
        await outcome.sent()
        assert world.calls[-1] == "release"

    asyncio.run(scenario())


def test_a_concern_found_in_the_draft_gets_help_and_saves_no_advice() -> None:
    world = World()
    world.answering = Finding(TURN.message, "output")
    outcome = go(world)
    assert isinstance(outcome, Help)
    assert "commit" not in world.calls and "release" not in world.calls


def test_a_finding_for_another_message_is_not_a_clearance() -> None:
    world = World()
    world.assessment = Finding(uuid4(), "hit")
    assert isinstance(go(world), Help)
    assert "answer" not in world.calls


@pytest.mark.parametrize(
    ("opening", "expected"),
    [
        (Paused("storage_off"), Refused(403, "not_allowed", "storage_off")),
        (Paused("consent_required"), Refused(403, "not_allowed", "consent_required")),
        (Reused(), Refused(409, "id_reused")),
        (Gone(), Refused(404, "not_found")),
        (Busy(True, 3), Refused(409, "in_progress", "same_message", 3)),
    ],
)
def test_refusals_call_no_model(opening: Any, expected: Refused) -> None:
    world = World()
    world.opening = opening
    assert go(world) == expected
    assert world.calls == ["admit", "open"]


def test_a_second_message_is_safety_checked_while_the_first_is_busy() -> None:
    world = World()
    world.opening = Busy(False, 3)
    assert go(world) == Refused(409, "in_progress", "other_message", 3)
    assert world.calls == ["admit", "open", "lane"]

    urgent = World()
    urgent.opening = Busy(False, 3)
    urgent.lane_finds = True
    assert isinstance(go(urgent), Help)

    broken = World()
    broken.opening = Busy(False, 3)
    broken.broken = {"lane"}
    assert go(broken) == Refused(409, "in_progress", "other_message", 3)


def test_a_request_that_lost_its_slot_sends_nothing_and_leaves_the_slot() -> None:
    world = World()
    world.commitment = LeaseLost()
    assert go(world) == Refused(409, "in_progress", "superseded", 1)
    assert "release" not in world.calls


def test_a_message_deleted_while_answered_is_gone() -> None:
    world = World()
    world.commitment = Removed()
    assert go(world) == Refused(404, "not_found")
    assert "release" in world.calls and "current" not in world.calls


def test_a_late_concern_marks_the_saved_answer_as_overtaken() -> None:
    world = World()
    world.is_current = False
    assert go(world) == Failed("model_unavailable", superseded=True)
    assert world.calls[-2:] == ["current", "mark_superseded"]
    assert "release" not in world.calls  # the commit released it


@pytest.mark.parametrize("label", ["withdrawn", "being_reviewed"])
def test_advice_withdrawn_while_being_written_is_replaced_by_the_notice(label: Label) -> None:
    world = World()
    world.labelled = label
    outcome = go(world)
    assert isinstance(outcome, Answer)
    assert outcome.answer.blocks == (NOTICE,) and outcome.answer.label == label


def stored(**changes: Any) -> Stored:
    values: dict[str, Any] = {
        "turn": TURN.message,
        "reply_id": uuid4(),
        "conversation_id": uuid4(),
        "kind": "guidance",
        "blocks": (ADVICE,),
        "cards": (("version", 1),),
        "child": "child",
        "gated": (1, 0),
        "superseded": False,
        **changes,
    }
    return Stored(**values)


def test_a_retry_replays_the_saved_answer_without_calling_a_model() -> None:
    world = World()
    world.opening = stored()
    outcome = go(world)
    assert isinstance(outcome, Answer)
    assert world.calls == ["admit", "open", "label", "detected_since", "current"]


@pytest.mark.parametrize(
    ("since", "marked", "writes"),
    [(True, False, 1), (False, True, 0)],
    ids=["found_since", "already_marked"],
)
def test_a_retry_never_replays_advice_from_before_a_concern(
    since: bool, marked: bool, writes: int
) -> None:
    world = World()
    world.opening = stored(superseded=marked)
    world.since = since
    assert go(world) == Failed("model_unavailable", superseded=True)
    assert world.calls.count("mark_superseded") == writes


def test_a_retry_of_a_message_that_got_help_gets_help_again() -> None:
    world = World()
    world.opening = StoredSafety("recorded")
    assert isinstance(go(world), Help)
    assert world.calls == ["admit", "open", "help"]


@pytest.mark.parametrize(
    ("port", "expected"),
    [
        ("admit", Failed("storage_unavailable")),
        ("open", Failed("storage_unavailable")),
        ("commit", Failed("storage_unavailable")),
        ("start", Failed("model_unavailable")),
        ("assess", Failed("model_unavailable")),
        ("finish", Failed("model_unavailable")),
        ("answer", Failed("model_unavailable")),
        ("label", Failed("model_unavailable")),
        ("current", Failed("model_unavailable")),
    ],
)
def test_a_failing_port_gives_no_advice_and_logs_no_words(
    port: str, expected: Failed, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World()
    world.broken = {port}
    outcome = go(world)
    assert outcome == expected
    assert CANARY not in repr(outcome)
    assert CANARY not in capsys.readouterr().err
    if port in ("start", "assess", "finish", "answer", "commit"):
        assert "release" in world.calls


def test_a_cancelled_request_frees_the_slot() -> None:
    world = World()

    async def scenario() -> None:
        world.wait = asyncio.Event()
        task = asyncio.create_task(run(TURN, world.ports(), ReplyBudget(10)))
        while "assess" not in world.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert world.calls[-1] == "release" and world.cancelled == 1

    asyncio.run(scenario())


def test_the_words_never_appear_in_a_turns_description() -> None:
    assert CANARY not in repr(TURN)
