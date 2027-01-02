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
    SavedHelp,
    Stored,
    StoredSafety,
    Turn,
    Unassessed,
)
from app.talk.turn import Answer, Concern, Failed, Help, Outcome, Refused, drain, run
from tests.talk.standins import ADVICE, CANARY, DRAFT, HELP, LIMITS, NOTICE, OPENED, World

TURN = Turn(FamilyScope(uuid4()), uuid4(), CANARY)
SAVED = SavedHelp(uuid4(), uuid4(), "PLACEHOLDER_UNREVIEWED")


def go(world: World, budget: float = 10, turn: Turn = TURN) -> Outcome:
    return asyncio.run(run(turn, world.ports(), ReplyBudget(budget), LIMITS))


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
    assert world.used == 1


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"admits": False}, Failed("storage_unavailable")),
        ({"assessment": Unassessed("timeout")}, Failed("model_unavailable")),
        ({"assessment": Cleared(uuid4(), "none", lambda: True)}, Failed("model_unavailable")),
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
    [{"assessment": Unassessed("x")}, {"assessment": Cleared(uuid4(), "none", lambda: True)}],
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
        outcome = await run(TURN, world.ports(), ReplyBudget(10), LIMITS)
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
def test_words_nobody_assessed_are_safety_checked_before_a_refusal(
    opening: Any, expected: Refused
) -> None:
    world = World()
    world.opening = opening
    assert go(world) == expected
    assert world.calls == ["admit", "open", "lane"]

    urgent = World()
    urgent.opening, urgent.lane_finds = opening, True
    assert isinstance(go(urgent), Help)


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
        "gated": (0, 0),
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
    assert world.given["label"] == DRAFT.cards


@pytest.mark.parametrize(
    ("latest", "gated", "marked", "writes"),
    [((1, 2), (1, 1), False, 1), ((2, 1), (1, 1), False, 1), ((1, 1), (1, 1), True, 0)],
    ids=["found_since", "found_in_a_later_run", "already_marked"],
)
def test_a_retry_never_replays_advice_from_before_a_concern(
    latest: tuple[int, int], gated: tuple[int, int], marked: bool, writes: int
) -> None:
    world = World()
    world.mark = latest
    world.opening = stored(gated=gated, superseded=marked)
    assert go(world) == Failed("model_unavailable", superseded=True)
    assert world.calls.count("mark_superseded") == writes


@pytest.mark.parametrize(
    "latest", [(0, 0), (1, 1)], ids=["no_concern_ever", "the_same_concern_after_a_restart"]
)
def test_a_restart_with_no_new_concern_replays_the_answer(latest: tuple[int, int]) -> None:
    world = World()
    world.mark = latest
    world.opening = stored(gated=latest)
    assert isinstance(go(world), Answer)


def test_a_retry_of_a_message_that_got_help_is_shown_it_not_detected_again() -> None:
    world = World()
    world.opening = StoredSafety(SAVED)
    outcome = go(world)
    assert isinstance(outcome, Help) and outcome.reply is HELP
    assert world.calls == ["admit", "open", "replay"]
    assert world.given["replay"] == SAVED
    assert outcome.saved_as == (SAVED.reply_id, SAVED.conversation_id)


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
    if port in ("admit", "open"):
        assert "lane" in world.calls
    if port == "start":
        assert "assess" in world.calls


def test_a_cancelled_request_frees_the_slot() -> None:
    world = World()

    async def scenario() -> None:
        world.wait = asyncio.Event()
        task = asyncio.create_task(run(TURN, world.ports(), ReplyBudget(10), LIMITS))
        while "assess" not in world.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert world.calls[-1] == "release" and world.cancelled == 1

    asyncio.run(scenario())


def test_the_words_never_appear_in_a_turns_description() -> None:
    assert CANARY not in repr(TURN)


@pytest.mark.parametrize("broken", [{"admit"}, {"open"}, set()], ids=["admit", "open", "pending"])
def test_F02_AC47_a_concern_gets_help_when_storage_cannot_be_used(broken: set[str]) -> None:
    world = World()
    world.broken, world.admits, world.lane_finds = broken, bool(broken), True
    outcome = go(world)
    assert isinstance(outcome, Help) and outcome.reply is HELP
    assert "commit" not in world.calls


def test_a_broken_understanding_part_never_stops_the_safety_check() -> None:
    world = World()
    world.broken = {"start"}
    world.assessment = Finding(TURN.message, "hit")
    assert isinstance(go(world), Help)


@pytest.mark.parametrize("where", ["assessment", "draft", "lane", "stored"], ids=str)
def test_a_concern_survives_a_failing_help_step(
    where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World()
    world.broken = {"replay"} if where == "stored" else {"help"}
    if where == "assessment":
        world.assessment = Finding(TURN.message, "hit")
    elif where == "draft":
        world.answering = Finding(TURN.message, "output")
    elif where == "lane":
        world.opening, world.lane_finds = Busy(False, 1), True
    else:
        world.opening = StoredSafety(SAVED)

    async def scenario() -> None:
        outcome = await run(TURN, world.ports(), ReplyBudget(10), LIMITS)
        assert isinstance(outcome, Concern)
        await outcome.sent()

    asyncio.run(scenario())
    assert CANARY not in capsys.readouterr().err
    assert ("release" in world.calls) == (where in ("assessment", "draft"))


def test_a_failing_cancel_never_replaces_help() -> None:
    world = World()
    world.assessment = Finding(TURN.message, "hit")
    world.cancel = lambda: (_ for _ in ()).throw(RuntimeError(CANARY))  # type: ignore[method-assign]
    assert isinstance(go(world), Help)


@pytest.mark.parametrize("where", ["assessment", "draft"])
def test_help_is_written_before_anything_is_saved_or_freed(where: str) -> None:
    world = World()
    if where == "assessment":
        world.assessment = Finding(TURN.message, "hit")
    else:
        world.answering = Finding(TURN.message, "output")

    async def scenario() -> None:
        outcome = await run(TURN, world.ports(), ReplyBudget(10), LIMITS)
        assert isinstance(outcome, Help)
        assert "release" not in world.calls and world.delivered == 0
        await outcome.sent()
        assert world.calls[-2:] == ["help_delivered", "release"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("slow", "expected"),
    [
        ("admit", Failed("storage_unavailable")),
        ("open", Failed("storage_unavailable")),
        ("assess", Failed("model_unavailable")),
        ("finish", Failed("model_unavailable")),
        ("answer", Failed("model_unavailable")),
        ("commit", Failed("storage_unavailable")),
        ("label", Failed("model_unavailable")),
    ],
)
def test_no_step_is_waited_for_beyond_its_time(slow: str, expected: Failed) -> None:
    world = World()
    world.hangs = {slow}

    async def scenario() -> Outcome:
        return await asyncio.wait_for(run(TURN, world.ports(), ReplyBudget(0.3), LIMITS), 5)

    assert asyncio.run(scenario()) == expected
    if slow in ("admit", "open"):
        assert "lane" in world.calls


def test_a_slow_save_cannot_hold_up_a_message_about_danger() -> None:
    world = World()
    world.hangs, world.lane_finds = {"open"}, True
    assert isinstance(go(world), Help)


def test_a_slot_taken_after_the_wait_ended_is_freed() -> None:
    world = World()

    async def slow(turn: Turn, admitted: object) -> object:
        await asyncio.sleep(0.3)
        return OPENED

    world.open = slow  # type: ignore[method-assign, assignment]

    async def scenario() -> None:
        assert await run(TURN, world.ports(), ReplyBudget(10), LIMITS) == Failed(
            "storage_unavailable"
        )
        for _ in range(100):
            if "release" in world.calls:
                return
            await asyncio.sleep(0.02)
        raise AssertionError("the late slot was never freed")

    asyncio.run(scenario())


def test_a_spent_deadline_sends_and_saves_nothing() -> None:
    world = World()
    assert go(world, budget=0) == Failed("model_unavailable")
    assert "commit" not in world.calls


@pytest.mark.parametrize("path", ["fresh", "replay"])
def test_delivery_is_recorded_only_after_the_answer_is_written(path: str) -> None:
    world = World()
    if path == "replay":
        world.opening = stored()

    async def scenario() -> None:
        outcome = await run(TURN, world.ports(), ReplyBudget(10), LIMITS)
        assert isinstance(outcome, Answer)
        assert "mark_delivered" not in world.calls
        await outcome.sent()
        assert world.given["delivered"] == outcome.answer.reply_id

    asyncio.run(scenario())


def test_an_answer_for_another_child_is_not_sent() -> None:
    chosen = Turn(TURN.family, TURN.message, CANARY, child=uuid4())
    for opening in (OPENED, stored(child=str(uuid4()))):
        world = World()
        world.opening = opening
        assert go(world, turn=chosen) == Failed("model_unavailable")


@pytest.mark.parametrize(
    "label",
    ["withdrawn", "being_reviewed", "did_not_help", "no_longer_fits", "superseded"],
)
def test_only_current_advice_is_ever_sent(label: Label) -> None:
    for opening in (OPENED, stored()):
        world = World()
        world.opening, world.labelled = opening, label
        outcome = go(world)
        assert isinstance(outcome, Answer) and outcome.answer.blocks == (NOTICE,)


def test_a_safety_check_that_never_returns_still_ends_the_request() -> None:
    world = World()
    world.opening, world.hangs = Busy(False, 1), {"lane"}

    async def scenario() -> Outcome:
        return await asyncio.wait_for(run(TURN, world.ports(), ReplyBudget(10), LIMITS), 5)

    assert asyncio.run(scenario()) == Refused(409, "in_progress", "other_message", 1)


def test_F02_AC25_an_answer_checked_after_the_deadline_is_not_saved() -> None:
    world = World()
    now = [0.0]
    budget = ReplyBudget(10, clock=lambda: now[0])

    async def late(turn: Turn, *rest: object) -> Checked:
        now[0] = 11.0
        return Checked(turn.message, DRAFT)

    world.answer = late  # type: ignore[method-assign, assignment]
    outcome = asyncio.run(run(TURN, world.ports(), budget, LIMITS))
    assert outcome == Failed("model_unavailable")
    assert "commit" not in world.calls


def test_history_that_cannot_be_read_hides_an_answer_without_marking_it() -> None:
    world = World()
    world.opening, world.since = stored(), True
    assert go(world) == Failed("model_unavailable")
    assert "mark_superseded" not in world.calls


@pytest.mark.parametrize(
    ("change", "outage"),
    [
        ({"broken": {"open"}}, True),
        ({"hangs": {"open"}}, True),
        ({"broken": {"admit"}}, True),
        ({"admits": False}, False),
        ({"opening": Busy(False, 1)}, False),
    ],
    ids=["open_fails", "open_hangs", "admit_fails", "admission_blocked", "busy"],
)
def test_the_safety_check_is_told_when_saving_is_known_to_be_out(
    change: dict[str, Any], outage: bool
) -> None:
    world = World()
    for name, value in change.items():
        setattr(world, name, value)
    go(world)
    assert world.given["outage"] is outage

    known = World()
    known.opening = Busy(False, 1)
    go(known, turn=Turn(TURN.family, TURN.message, CANARY, outage=True))
    assert known.given["outage"] is True


def test_the_assessment_gets_the_same_admission_and_budget() -> None:
    world = World()
    budget = ReplyBudget(10)
    outcome = asyncio.run(run(TURN, world.ports(), budget, LIMITS))
    assert isinstance(outcome, Answer)
    admitted, given = world.given["assess"]  # type: ignore[misc]
    assert given is budget and admitted.turn == TURN.message


def test_a_spent_budget_does_not_cut_off_the_safety_check() -> None:
    world = World()

    async def late(*_: object) -> Finding:
        await asyncio.sleep(0.1)
        return Finding(TURN.message, "hit")

    world.assess = late  # type: ignore[method-assign]
    assert isinstance(go(world, budget=0), Help)


@pytest.mark.parametrize("port", ["assess", "lane"])
def test_the_safety_check_goes_on_when_the_request_is_abandoned(port: str) -> None:
    world = World()
    if port == "lane":
        world.opening = Busy(False, 1)
    finished = []

    async def scenario() -> None:
        go_on = asyncio.Event()

        async def slow(*_: object, **__: object) -> None:
            world.calls.append(port)
            await go_on.wait()
            finished.append(port)

        setattr(world, port, slow)
        task = asyncio.create_task(run(TURN, world.ports(), ReplyBudget(10), LIMITS))
        while port not in world.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        go_on.set()
        for _ in range(10):
            await asyncio.sleep(0)

    asyncio.run(scenario())
    assert finished == [port]


def test_a_clearance_releases_one_answer_only() -> None:
    world = World()
    world.consumable = False
    assert go(world) == Failed("model_unavailable")
    assert world.used == 1


def test_the_same_words_are_not_checked_twice_while_they_are_being_answered() -> None:
    first, retry = World(), World()
    retry.opening, retry.lane_finds = Busy(True, 3), True

    async def scenario() -> None:
        first.wait = asyncio.Event()
        task = asyncio.create_task(run(TURN, first.ports(), ReplyBudget(10), LIMITS))
        while "assess" not in first.calls:
            await asyncio.sleep(0)
        seen = await run(TURN, retry.ports(), ReplyBudget(10), LIMITS)
        assert seen == Refused(409, "in_progress", "same_message", 3)
        assert "lane" not in retry.calls
        first.wait.set()
        await task
        # The holder is gone: its slot is still taken, so the retry checks.
        assert isinstance(await run(TURN, retry.ports(), ReplyBudget(10), LIMITS), Help)

    asyncio.run(scenario())


def test_another_familys_message_with_the_same_id_is_still_checked() -> None:
    first, other = World(), World()
    other.opening, other.lane_finds = Busy(True, 3), True
    theirs = Turn(FamilyScope(uuid4()), TURN.message, CANARY)

    async def scenario() -> None:
        first.wait = asyncio.Event()
        task = asyncio.create_task(run(TURN, first.ports(), ReplyBudget(10), LIMITS))
        while "assess" not in first.calls:
            await asyncio.sleep(0)
        assert isinstance(await run(theirs, other.ports(), ReplyBudget(10), LIMITS), Help)
        first.wait.set()
        await task

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["broken", "hanging", "unassessed", "another_message"])
def test_a_safety_check_that_came_to_nothing_is_tried_again_alone(failure: str) -> None:
    def build() -> World:
        world = World()
        if failure == "broken":
            world.broken = {"assess"}
        elif failure == "hanging":
            world.hangs = {"assess"}
        elif failure == "unassessed":
            world.assessment = Unassessed("timeout")
        else:
            world.assessment = Cleared(uuid4(), "none", lambda: True)
        return world

    world = build()
    assert go(world, budget=0.1) == Failed("model_unavailable")
    assert "lane" in world.calls and "answer" not in world.calls and "release" in world.calls

    urgent = build()
    urgent.lane_finds = True

    async def scenario() -> None:
        outcome = await run(TURN, urgent.ports(), ReplyBudget(0.1), LIMITS)
        assert isinstance(outcome, Help)
        # Help is written before the slot is freed: storage never holds it back.
        assert "release" not in urgent.calls
        await outcome.sent()
        assert urgent.calls[-2:] == ["help_delivered", "release"]

    asyncio.run(scenario())


def test_a_request_abandoned_while_saving_frees_the_slot_it_still_takes() -> None:
    world = World()
    taken = asyncio.Event()

    async def scenario() -> None:
        async def slow(turn: Turn, admitted: object) -> object:
            world.calls.append("open")
            await taken.wait()
            return OPENED

        world.open = slow  # type: ignore[method-assign, assignment]
        task = asyncio.create_task(run(TURN, world.ports(), ReplyBudget(10), LIMITS))
        while "open" not in world.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        taken.set()
        await asyncio.wait_for(drain(), 1)
        assert "release" in world.calls

    asyncio.run(scenario())


def test_shutdown_waits_for_a_safety_check_whose_request_is_gone() -> None:
    world = World()

    async def scenario() -> None:
        world.wait = asyncio.Event()
        task = asyncio.create_task(run(TURN, world.ports(), ReplyBudget(10), LIMITS))
        while "assess" not in world.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        draining = asyncio.create_task(drain())
        await asyncio.sleep(0.05)
        assert not draining.done()
        world.wait.set()
        await asyncio.wait_for(draining, 1)

    asyncio.run(scenario())


def test_a_blocked_finding_from_the_answers_check_sends_nothing() -> None:
    world = World()
    world.answering = Finding(TURN.message, "output")
    world.late_result = Unassessed("output_rejected")
    assert go(world) == Failed("model_unavailable")
    assert "help" not in world.calls and "release" in world.calls


def test_a_concern_in_the_answer_is_shown_even_if_it_cannot_be_checked_again() -> None:
    world = World()
    world.answering = Finding(TURN.message, "output")
    world.broken = {"late"}
    outcome = go(world)
    assert isinstance(outcome, Concern) and "commit" not in world.calls


@pytest.mark.parametrize("where", ["assessment", "draft"])
def test_help_names_the_conversation_the_message_was_saved_in(where: str) -> None:
    world = World()
    if where == "assessment":
        world.assessment = Finding(TURN.message, "hit")
    else:
        world.answering = Finding(TURN.message, "output")
    outcome = go(world)
    assert isinstance(outcome, Help) and outcome.conversation == OPENED.conversation_id
