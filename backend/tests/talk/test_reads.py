"""T9: the conversation read again, against stand-ins."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.records import FamilyScope
from app.talk.ports import Block, History, Label, Past, Stored
from app.talk.reads import Reading, conversation
from tests.talk.standins import ADVICE, CANARY, LIMITS, NOTICE, World
from tests.talk.test_wire import Reviewed, fits

FAMILY = FamilyScope(uuid4())
CONVERSATION = uuid4()
STAMP = datetime(2026, 12, 30, tzinfo=UTC)


def past(
    *, answered: bool = True, delivered: bool = False, gated: tuple[int, int] = (0, 0), **more: Any
) -> Past:
    message, reply = uuid4(), uuid4()
    stored = Stored(
        message,
        reply,
        CONVERSATION,
        "guidance",
        (Block(ADVICE.kind, ADVICE.source, (str(uuid4()),), ADVICE.text),),
        ((str(uuid4()), 1),),
        str(uuid4()),
        gated,
        False,
    )
    values: dict[str, Any] = {
        "message": message,
        "received_at": STAMP,
        "text": "PLACEHOLDER_WORDS",
        "answering": False,
        "answer": stored if answered else None,
        "reply_id": reply if answered else None,
        "delivered_at": STAMP if delivered else None,
    }
    return Past(**(values | more))


def read(world: World, *turns: Past) -> Reading:
    world.past = History(CONVERSATION if turns else None, turns)
    # The notice stands-in give advice that no longer holds.
    world.notice = lambda label: NOTICE  # type: ignore[method-assign]

    async def scenario() -> Reading:
        reading = await conversation(
            FAMILY,
            world,
            world,
            world,
            Reviewed(),
            LIMITS,
            limit=100,
        )
        await reading.sent()
        return reading

    reading = asyncio.run(scenario())
    if reading.status == 200:
        fits("Conversation", reading.body)
    return reading


def only(reading: Reading) -> dict[str, Any]:
    (turn,) = reading.body["turns"]
    return turn  # type: ignore[no-any-return]


def test_an_answer_never_confirmed_passes_the_gate_and_is_then_marked_delivered() -> None:
    world, turn = World(), past()
    shown = only(read(world, turn))
    assert shown["state"] == "answered" and shown["reply"]["label"] == "current"
    assert "current" in world.calls and "detected_since" in world.calls
    assert world.confirmed == [turn.reply_id]


def test_an_answer_already_delivered_is_history_and_not_delivered_again() -> None:
    world = World()
    shown = only(read(world, past(delivered=True)))
    assert shown["reply"]["label"] == "current" and shown["delivered_at"] is not None
    assert world.confirmed == [] and "current" not in world.calls


@pytest.mark.parametrize("delivered", [True, False])
def test_advice_from_before_a_concern_is_not_shown_as_current(delivered: bool) -> None:
    world = World()
    world.mark = world.latest = (2, 1)
    shown = only(read(world, past(delivered=delivered, gated=(1, 1))))
    assert shown["reply"]["label"] == "superseded"
    assert shown["reply"]["gated_at"] == {"boot": "1", "epoch": "1"}


@pytest.mark.parametrize("why", ["not_admitted", "unsettled"])
def test_an_answer_safety_cannot_yet_clear_is_not_shown(why: str) -> None:
    world, turn = World(), past()
    if why == "not_admitted":
        world.admits = False
    else:
        world.since = True
    shown = only(read(world, turn))
    assert shown["state"] == "answering" and shown["reply"] is None
    assert world.confirmed == []


def test_a_concern_at_the_gate_marks_the_answer_and_folds_it() -> None:
    world, turn = World(), past()
    world.is_current = False
    shown = only(read(world, turn))
    assert shown["reply"]["label"] == "superseded"
    assert "mark_superseded" in world.calls and world.confirmed == []


@pytest.mark.parametrize("delivered", [True, False])
@pytest.mark.parametrize("label", ["withdrawn", "no_longer_fits"])
def test_advice_that_no_longer_holds_is_read_back_as_its_notice(
    label: Label, delivered: bool
) -> None:
    world = World()
    world.labelled = label
    reply = only(read(world, past(delivered=delivered)))["reply"]
    assert reply["label"] == label and reply["cards"] == []
    assert [block["type"] for block in reply["blocks"]] == ["notice"]


def not_shown(reply: dict[str, Any]) -> bool:
    """The parent is told, and no advice or card goes with it."""
    return (
        [block["text"] for block in reply["blocks"]] == [Reviewed.advice_unavailable]
        and reply["cards"] == []
        and reply["label"] != "current"
    )


@pytest.mark.parametrize("delivered", [True, False])
def test_advice_whose_label_cannot_be_told_is_replaced_by_a_notice(delivered: bool) -> None:
    world = World()
    world.broken = {"label"}
    shown = only(read(world, past(delivered=delivered)))
    assert not_shown(shown["reply"]) and shown["text"] == "PLACEHOLDER_WORDS"
    assert world.confirmed == []


def test_advice_from_a_card_that_can_no_longer_be_read_is_replaced_by_a_notice() -> None:
    world = World()
    shown = only(read(world, past(delivered=True, unreadable=True)))
    assert not_shown(shown["reply"]) and "label" not in world.calls


@pytest.mark.parametrize(("slow", "status"), [("history", 503), ("label", 200)])
def test_reading_never_waits_for_a_part_beyond_its_time(slow: str, status: int) -> None:
    world = World()
    world.hangs = {slow}
    reading = read(world, past(delivered=True))
    assert reading.status == status
    if status == 200:
        assert not_shown(only(reading)["reply"])


@pytest.mark.parametrize("answering", [True, False])
def test_a_message_with_no_answer_says_whether_it_is_being_worked_on(answering: bool) -> None:
    shown = only(read(World(), past(answered=False, answering=answering)))
    assert shown["state"] == ("answering" if answering else "not_answered")
    assert shown["reply"] is None


def test_saved_help_is_read_back_with_its_words_and_no_contacts() -> None:
    turn = past(answered=False, reply_id=uuid4(), helped=True, help=("PLACEHOLDER_HELP",))
    reply = only(read(World(), turn))["reply"]
    assert reply["kind"] == "safety" and reply["blocks"][0]["text"] == "PLACEHOLDER_HELP"
    assert "contacts" not in reply and reply["save_status"] == "saved"


def test_an_empty_conversation_is_read() -> None:
    body = read(World()).body
    assert body["turns"] == [] and body["conversation_id"] is None


@pytest.mark.parametrize("reason", ["storage_off", "consent_required"])
def test_nothing_is_read_while_talk_is_stopped(reason: str) -> None:
    world = World()
    world.past = History(None, (), reason)  # type: ignore[arg-type]
    reading = asyncio.run(conversation(FAMILY, world, world, world, Reviewed(), LIMITS, limit=100))
    assert reading.status == 403 and reading.body["reason"] == reason
    assert "turns" not in reading.body


@pytest.mark.parametrize("fault", ["history", "unknown_mark"])
def test_a_conversation_that_cannot_be_read_safely_is_not_shown_at_all(fault: str) -> None:
    world = World()
    if fault == "history":
        world.broken = {"history"}
    else:
        world.latest = None
    reading = read(world, past(delivered=True))
    assert reading.status == 503 and "turns" not in reading.body
    assert CANARY not in str(reading.body)
