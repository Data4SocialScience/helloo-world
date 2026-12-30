"""T5-03, T5-04 and T5-06: one retry per reply, time limits and the reply
deadline."""

from __future__ import annotations

import asyncio
import logging
import time

import pytest

from app.llm import budget as budget_module
from app.llm.budget import ReplyBudget
from app.llm.client import CallResult
from app.llm.failures import CallFailed, FailureReason, SafeFailure
from app.llm.tasks import Call, Task
from app.llm.transport import TransportRequest, TransportResponse
from testhooks.fake_llm import Delay, Raise, RaiseEcho, Raw, Step
from tests.support import log_events
from tests.t5_support import (
    ANSWERS,
    Provider,
    answer_text,
    arun,
    client_for,
    fake_for,
    no_network,  # noqa: F401 - autouse fixture
    run,
)

BAD = Raw("not json")


def test_T5_03_D35_one_retry_then_success() -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, BAD, ANSWERS[Task.SAFETY_ASSESS])
    budget = ReplyBudget(30.0)
    result = run(client_for(fake), Call.A, budget=budget)
    assert isinstance(result, CallResult)
    assert result.attempts == 2
    assert budget.retry_used
    assert fake.requests[0] == fake.requests[1]


def test_T5_03_D35_second_failure_ends_the_call() -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, BAD, BAD, ANSWERS[Task.SAFETY_ASSESS])
    result = run(client_for(fake), Call.A)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.INVALID_OUTPUT
    assert len(fake.requests) == 2


def test_T5_03_D35_one_retry_per_reply_first_come() -> None:
    fake = fake_for(Call.D)
    fake.script(Task.SAFETY_ASSESS, BAD, ANSWERS[Task.SAFETY_ASSESS], BAD)
    fake.script(Task.VERIFY_REPLY, ANSWERS[Task.VERIFY_REPLY])
    client = client_for(fake)
    budget = ReplyBudget(30.0)
    first = run(client, Call.A, budget=budget)
    later = run(client, Call.D, budget=budget)
    assert isinstance(first, CallResult) and first.attempts == 2
    assert isinstance(later, CallFailed)
    assert later.reason is FailureReason.BUDGET_EXHAUSTED
    assert later.safe_failure is SafeFailure.X08
    assert len(fake.requests) == 3


def test_T5_03_D35_calls_in_parallel_share_the_one_retry() -> None:
    fake = fake_for(Call.D, verify_reply=BAD)
    fake.script(Task.SAFETY_ASSESS, BAD)
    client = client_for(fake)
    budget = ReplyBudget(30.0)

    async def both() -> list[object]:
        return list(
            await asyncio.gather(
                arun(client, Call.A, budget=budget), arun(client, Call.D, budget=budget)
            )
        )

    results = asyncio.run(both())
    assert all(isinstance(r, CallFailed) for r in results)
    assert len(fake.requests) == 3


def test_T5_03_D35_a_new_reply_has_a_new_retry() -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, BAD, BAD, BAD, ANSWERS[Task.SAFETY_ASSESS])
    client = client_for(fake)
    run(client, Call.A, budget=ReplyBudget(30.0))
    second = run(client, Call.A, budget=ReplyBudget(30.0))
    assert isinstance(second, CallResult) and second.attempts == 2


def test_T5_03_D35_policy_is_in_one_place(monkeypatch: pytest.MonkeyPatch) -> None:
    assert budget_module.RETRY_CALLS == frozenset({Call.A, Call.D})
    fake = fake_for(Call.B, classify_intent=BAD)
    fake.script(Task.SAFETY_ASSESS, BAD, ANSWERS[Task.SAFETY_ASSESS])
    client = client_for(fake)
    budget = ReplyBudget(30.0)
    b = run(client, Call.B, budget=budget)
    assert isinstance(b, CallFailed) and b.reason is FailureReason.INVALID_OUTPUT
    assert len(fake.requests) == 1 and not budget.retry_used
    a = run(client, Call.A, budget=budget)
    assert isinstance(a, CallResult) and a.attempts == 2

    # Proves switching D35 to "any call, first come" remains a one-line change:
    monkeypatch.setattr(budget_module, "RETRY_CALLS", frozenset(Call))
    fake_any = fake_for(Call.B)
    fake_any.script(Task.CLASSIFY_INTENT, BAD, ANSWERS[Task.CLASSIFY_INTENT])
    b_retried = run(client_for(fake_any), Call.B, budget=ReplyBudget(30.0))
    assert isinstance(b_retried, CallResult) and b_retried.attempts == 2


def test_T5_03_retryable_provider_error_is_retried_once() -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, Raise(ConnectionError()), ANSWERS[Task.SAFETY_ASSESS])
    result = run(client_for(fake), Call.A)
    assert isinstance(result, CallResult) and result.attempts == 2


def test_T5_03_no_retry_without_the_minimum_time() -> None:
    fake = fake_for(Call.A, safety_assess=BAD)
    budget = ReplyBudget(30.0)
    result = run(client_for(fake), Call.A, budget=budget, time_limit_s=1.0, min_retry_s=2.0)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.INVALID_OUTPUT
    assert len(fake.requests) == 1
    assert not budget.retry_used


def test_T5_03_retry_ends_at_the_call_time_limit() -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, Delay(0.2, BAD), Delay(5.0, ANSWERS[Task.SAFETY_ASSESS]))
    started = time.monotonic()
    result = run(client_for(fake), Call.A, time_limit_s=0.6, min_retry_s=0.05)
    assert time.monotonic() - started < 2.0
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.TIMEOUT
    assert result.safe_failure is SafeFailure.X03
    assert len(fake.requests) == 2


@pytest.mark.parametrize("call", list(Call))
def test_T5_04_timeout_cancels_the_request(call: Call) -> None:
    fake = fake_for(call)
    for task in Task:
        fake.script(task, Delay(5.0, ANSWERS[task]))
    client = client_for(fake)

    async def go() -> object:
        result = await arun(client, call, time_limit_s=0.1)
        await asyncio.sleep(0.05)
        # Checked before the loop closes: asyncio.run cancels what is left.
        assert fake.cancelled == 1
        return result

    result = asyncio.run(go())
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.TIMEOUT
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "late", [ANSWERS[Task.SAFETY_ASSESS], RaiseEcho()], ids=["answer", "error"]
)
def test_T5_04_late_answer_is_discarded_and_never_logged(
    late: Step,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    canary = "CANARY-LATE-7d1e"
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, Delay(0.6, late, ignore_cancel=True))
    client = client_for(fake)

    async def go() -> tuple[object, float]:
        started = time.monotonic()
        result = await arun(client, Call.A, data={"message": canary}, time_limit_s=0.1)
        took = time.monotonic() - started
        await asyncio.sleep(0.8)  # the late answer arrives now
        return result, took

    result, took = asyncio.run(go())
    assert took < 0.45, "the client must not wait for a transport that ignores cancellation"
    assert isinstance(result, CallFailed) and result.reason is FailureReason.TIMEOUT
    err = capsys.readouterr().err
    assert canary not in err and canary not in caplog.text and canary not in repr(result)
    calls = [e for e in log_events(err) if e["code"] == "llm_call"]
    assert [e["outcome"] for e in calls] == ["timeout"]


def test_T5_04_answer_finished_after_the_limit_is_a_timeout() -> None:
    def block(_request: TransportRequest) -> TransportResponse:
        time.sleep(0.3)  # holds the loop, so the answer is done when it is looked at
        return TransportResponse(answer_text(Call.A), 1, 1, "r", "m", "v")

    result = run(client_for(Provider(block)), Call.A, time_limit_s=0.1)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.TIMEOUT
    assert result.safe_failure is SafeFailure.X03


def test_T5_04_caller_cancellation_is_not_swallowed() -> None:
    fake = fake_for(Call.A, safety_assess=Delay(5.0, ANSWERS[Task.SAFETY_ASSESS]))
    client = client_for(fake)

    async def go() -> None:
        task = asyncio.create_task(arun(client, Call.A))
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.05)
        # Checked before the loop closes: asyncio.run cancels what is left.
        assert fake.cancelled == 1

    asyncio.run(go())


@pytest.mark.parametrize("call", list(Call))
def test_T5_06_reply_deadline_reached_in_a_call_is_X13(call: Call) -> None:
    fake = fake_for(call)
    for task in Task:
        fake.script(task, Delay(5.0, ANSWERS[task]))
    started = time.monotonic()
    result = run(client_for(fake), call, budget=ReplyBudget(0.1), time_limit_s=5.0)
    assert time.monotonic() - started < 2.0, "the call must end at the reply deadline"
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.TIMEOUT
    assert result.safe_failure is SafeFailure.X13


@pytest.mark.parametrize("call", list(Call))
def test_T5_06_valid_answer_after_the_reply_deadline_is_X13(
    call: Call, capsys: pytest.CaptureFixture[str]
) -> None:
    now = [100.0]

    def answer(_request: TransportRequest) -> TransportResponse:
        now[0] = 111.0  # the reply deadline passes before the answer is used
        return TransportResponse(answer_text(call), 1, 1, "r", "m", "v")

    budget = ReplyBudget(10.0, clock=lambda: now[0])
    result = run(client_for(Provider(answer)), call, budget=budget)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.TIMEOUT
    assert result.safe_failure is SafeFailure.X13
    calls = [e for e in log_events(capsys.readouterr().err) if e["code"] == "llm_call"]
    assert [(e["outcome"], e["tokens_in"]) for e in calls] == [("timeout", 1)]


@pytest.mark.parametrize("call", list(Call))
def test_T5_06_expired_reply_deadline_sends_nothing(call: Call) -> None:
    fake = fake_for(call)
    result = run(client_for(fake), call, budget=ReplyBudget(0.0))
    assert isinstance(result, CallFailed)
    assert result.safe_failure is SafeFailure.X13
    assert fake.requests == []


def test_T5_03_reply_budget_time_left_follows_the_clock() -> None:
    now = [100.0]
    budget = ReplyBudget(10.0, clock=lambda: now[0])
    now[0] = 104.0
    assert budget.time_left() == pytest.approx(6.0)
