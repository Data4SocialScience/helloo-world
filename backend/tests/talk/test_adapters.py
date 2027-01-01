"""T9: Talk's order of a message over T6's real safety port. The model is
scripted and the records and guidance are stand-ins. Invented values only."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.llm.budget import ReplyBudget
from app.llm.tasks import Task
from app.records import FamilyScope
from app.safety.front import Front, Scope, Writes
from app.safety.port import Gates, Port
from app.safety.queue import Queue
from app.safety.state import Mark, Snapshot
from app.talk.adapters import Held, NoDoorIntoHelp, Safety
from app.talk.ports import Busy, Cleared, Finding, Turn
from app.talk.turn import Answer, Concern, Failed, Help, Outcome, Ports, TurnLimits, run
from testhooks.fake_llm import FakeLLM, Raise
from tests.safety.test_deadlines import LIMITS as CHECK_LIMITS
from tests.t5_support import LISTS, client_for
from tests.talk.standins import CANARY, World

LIMITS = TurnLimits(admit_s=0.2, open_s=0.2, lane_s=2.5, commit_s=0.2, margin_s=0.05)
CLEAR = dict(tier="tier_none", rule_ids=[], triggers=[], needs_context=False, resolution=None)
HIT = CLEAR | dict(tier="tier_x", rule_ids=["rule_1"])
CONTEXT = "PLACEHOLDER_UNREVIEWED_CONTEXT"


class Home:
    """One family's safety port, the model's answer, and what got recorded."""

    def __init__(
        self,
        folder: Path,
        answer: object = CLEAR,
        *,
        held: Held = lambda family: "none",
        history: Mapping[UUID, Mark] | None = None,
        known: bool = True,
    ) -> None:
        self.family = uuid4()
        self.model = FakeLLM()
        self.model.script(Task.SAFETY_ASSESS, answer)  # type: ignore[arg-type]
        self.gates = Gates(3, (history or {}) if known else None, Queue(folder))
        self.recorded: list[str] = []
        self.writes = Writes()

        async def append(detection: Any) -> None:
            self.recorded.append("intent")

        async def persist(detection: Any) -> None:
            self.recorded.append("persist")

        front = Front(
            65536,
            lambda: Scope(self.gates.family(self.family)),
            lambda text: None,
            lambda: False,
            "PLACEHOLDER_UNREVIEWED_HELP",
            "PLACEHOLDER_UNREVIEWED",
            self.writes,
            0.05,
        )
        self.port = Port(
            self.gates,
            front,
            client_for(self.model),
            LISTS,
            CHECK_LIMITS,
            "tier_none",
            {"tier_x": "urgent"},
            append,
            persist,
            CONTEXT,
        )
        self.safety = Safety(self.port, held, LIMITS)
        self.world = World()
        self.turn = Turn(FamilyScope(self.family), uuid4(), CANARY)

    def send(self) -> Outcome:
        async def scenario() -> Outcome:
            ports = Ports(self.safety, self.world, self.world, self.world)
            outcome = await run(self.turn, ports, ReplyBudget(20), LIMITS)
            await getattr(outcome, "sent", _nothing)()
            await self.writes.drain()
            return outcome

        return asyncio.run(scenario())


async def _nothing() -> None:
    return None


def test_a_clear_check_lets_one_answer_out_and_records_nothing(tmp_path: Path) -> None:
    home = Home(tmp_path)
    assert isinstance(home.send(), Answer)
    assert len(home.model.requests) == 1 and home.recorded == []


def test_a_concern_in_the_words_gets_safetys_help_and_is_recorded(tmp_path: Path) -> None:
    home = Home(tmp_path, HIT)
    outcome = home.send()
    assert isinstance(outcome, Help)
    assert outcome.reply.text == "PLACEHOLDER_UNREVIEWED_HELP"  # type: ignore[attr-defined]
    assert sorted(home.recorded) == ["intent", "persist"]
    assert "answer" not in home.world.calls and "commit" not in home.world.calls
    assert home.safety.latest_mark(home.family) == (3, 1)


def test_words_for_a_busy_slot_are_still_checked_by_safety(tmp_path: Path) -> None:
    home = Home(tmp_path, HIT)
    home.world.opening = Busy(False, 1)
    assert isinstance(home.send(), Help)


def test_safety_help_works_while_its_history_is_unreadable(tmp_path: Path) -> None:
    home = Home(tmp_path, HIT, known=False)
    assert isinstance(home.send(), Help)
    assert "open" not in home.world.calls


def test_a_model_that_cannot_be_reached_gives_no_answer(tmp_path: Path) -> None:
    home = Home(tmp_path, Raise(RuntimeError(CANARY)))
    assert home.send() == Failed("model_unavailable")
    assert "answer" not in home.world.calls


def test_a_held_concern_reaches_guidance(tmp_path: Path) -> None:
    home = Home(tmp_path, held=lambda family: "concern")
    assert isinstance(home.send(), Answer)
    assert home.world.calls.count("answer") == 1


def test_an_unreadable_held_concern_gives_no_answer_rather_than_none(tmp_path: Path) -> None:
    def broken(family: UUID) -> Any:
        raise LookupError(CANARY)

    home = Home(tmp_path, held=broken)
    assert home.send() == Failed("model_unavailable")
    assert "answer" not in home.world.calls


def test_talk_never_waits_less_than_safetys_own_check(tmp_path: Path) -> None:
    home = Home(tmp_path)
    with pytest.raises(ValueError):
        Safety(home.port, lambda family: "none", replace(LIMITS, lane_s=CHECK_LIMITS.lane_s - 0.1))


@pytest.mark.parametrize("value", [object(), "hit"])
def test_a_concern_safety_cannot_make_help_from_still_shows_help(
    tmp_path: Path, value: object
) -> None:
    home = Home(tmp_path)
    home.world.answering = Finding(home.turn.message, value)
    assert isinstance(home.send(), Concern)
    assert "commit" not in home.world.calls


def test_an_answer_after_a_later_concern_is_not_current(tmp_path: Path) -> None:
    home = Home(tmp_path)

    async def scenario() -> None:
        admitted = await home.safety.admit(home.turn, 0)
        assert admitted is not None and home.safety.current(admitted)
        assert not home.safety.detected_since(home.family, admitted.mark)
        home.gates.family(home.family).detect("urgent", ("rule_1",))
        assert not home.safety.current(admitted)
        assert home.safety.detected_since(home.family, admitted.mark)

    asyncio.run(scenario())


def test_a_clearance_is_safetys_own_and_is_spent_once(tmp_path: Path) -> None:
    home = Home(tmp_path)

    async def scenario() -> None:
        admitted = await home.safety.admit(home.turn, 0)
        assert admitted is not None
        cleared = await home.safety.assess(home.turn, admitted, ReplyBudget(20))
        assert isinstance(cleared, Cleared)
        assert cleared.consume() is True and cleared.consume() is False

    asyncio.run(scenario())


def test_help_is_made_only_from_safetys_own_finding(tmp_path: Path) -> None:
    home = Home(tmp_path)
    with pytest.raises(NoDoorIntoHelp):
        home.safety.help(Finding(home.turn.message, object()))


@pytest.mark.parametrize(("outage", "status"), [(False, "unconfirmed"), (True, "failed")])
def test_safety_is_told_when_saving_is_out(tmp_path: Path, outage: bool, status: str) -> None:
    home = Home(tmp_path, HIT)
    family = home.gates.family(home.family)
    assert family.fill(family.generation(), Snapshot("on", 1))

    async def scenario() -> None:
        found = await home.safety.lane(home.turn, outage=outage)
        assert found is not None
        made = home.safety.help(found)
        assert made.reply.save_status == status  # type: ignore[attr-defined]
        made.delivered()
        await home.writes.drain()

    asyncio.run(scenario())
