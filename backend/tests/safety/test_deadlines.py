import asyncio

import pytest

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult
from app.llm.tasks import Call, Task
from app.safety.assessment import Failure, Limits, Stage, assess
from testhooks.fake_llm import Raw
from tests.t5_support import ANSWERS, LISTS, client_for, fake_for


class Transport:
    def __init__(self, send):
        self.send = send


LIMITS = Limits(
    input_s=4, lane_s=2, verify_s=3, replacement_s=2, commit_s=1, minimum_s=1, retry_s=1
)


def run(stage, transport, budget):
    return assess(stage, client_for(transport), budget, LIMITS, data={}, lists=LISTS)


@pytest.mark.parametrize(
    ("stage", "left", "failure"),
    [
        (Stage.INPUT, 6, Failure.INPUT),
        (Stage.VERIFY, 3, Failure.OUTPUT),
        (Stage.REPLACEMENT, 1, Failure.OUTPUT),
        (Stage.LANE, 0, Failure.BUSY),
    ],
)
def test_F03_AC13_AC14_X13_reserves(stage, left, failure):
    fake = fake_for(Call.A)
    assert asyncio.run(run(stage, fake, ReplyBudget(left))) == failure
    assert not fake.requests


def test_F02_AC01_AC02_AC03_AC49_T5_03_06():
    fake = fake_for(Call.A)
    bad = Raw("malformed")
    fake.script(Task.SAFETY_ASSESS, bad, ANSWERS[Task.SAFETY_ASSESS])
    budget = ReplyBudget(30)
    assert isinstance(asyncio.run(run(Stage.INPUT, fake, budget)), CallResult)
    d = fake_for(Call.D, verify_reply=bad)
    assert asyncio.run(run(Stage.VERIFY, d, budget)) == Failure.OUTPUT
    assert len(d.requests) == 1
    for stage, expected in [(Stage.INPUT, Failure.INPUT), (Stage.LANE, Failure.BUSY)]:
        fake.script(Task.SAFETY_ASSESS, bad, bad)
        assert asyncio.run(run(stage, fake, ReplyBudget(30))) == expected


def test_T5_04_late_and_cancellation():
    now = [0]
    fake = fake_for(Call.A)

    async def late(request):
        now[0] = 5
        return await fake.send(request)

    budget = ReplyBudget(30, clock=lambda: now[0])
    assert asyncio.run(run(Stage.INPUT, Transport(late), budget)) == Failure.INPUT

    async def scenario():
        started, stopped = asyncio.Event(), asyncio.Event()

        async def hang(request):
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        task = asyncio.create_task(run(Stage.INPUT, Transport(hang), ReplyBudget(30)))
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(stopped.wait(), 3)

    asyncio.run(scenario())


def test_F03_AC14_T5_04_timeout_in_loop():
    from dataclasses import replace

    async def scenario():
        stopped = asyncio.Event()

        async def hang(request):
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        limits = replace(LIMITS, verify_s=0.2, minimum_s=0.01)
        budget = ReplyBudget(30)
        result = await assess(
            Stage.VERIFY, client_for(Transport(hang)), budget, limits, data={}, lists=LISTS
        )
        assert result == Failure.OUTPUT
        await asyncio.wait_for(stopped.wait(), 3)
        assert not budget.retry_used

    asyncio.run(scenario())
