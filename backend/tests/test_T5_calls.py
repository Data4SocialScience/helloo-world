"""T5-01, T5-02 and T5-06: every task and call, strict output checks, and each
call's safe failure."""

from __future__ import annotations

import json
import socket
from typing import Any

import pytest

from app.llm.budget import RETRY_CALLS
from app.llm.client import CallResult
from app.llm.failures import CallFailed, FailureReason, SafeFailure
from app.llm.schemas import ClosedLists
from app.llm.tasks import CALL_TASKS, Call, Task
from testhooks.fake_llm import Raw
from tests.t5_support import (
    ANSWERS,
    NetworkUsed,
    client_for,
    fake_for,
    no_network,  # noqa: F401 - autouse fixture
    run,
)

SAFE_FAILURE = {
    Call.A: SafeFailure.X03,
    Call.B: SafeFailure.X04,
    Call.B_FAST: SafeFailure.X04,
    Call.TAGS: SafeFailure.X04,
    Call.C: SafeFailure.X06,
    Call.D: SafeFailure.X08,
}


def call_of(task: Task) -> Call:
    return next(call for call, tasks in CALL_TASKS.items() if task in tasks)


def test_T5_01_every_task_is_in_a_call() -> None:
    assert {task for tasks in CALL_TASKS.values() for task in tasks} == set(Task)
    assert list(CALL_TASKS) == list(Call)


def test_T5_01_guard_refuses_an_outgoing_connection(no_network: list[str]) -> None:  # noqa: F811
    with pytest.raises(NetworkUsed):
        socket.create_connection(("192.0.2.1", 443), timeout=0.1)
    assert no_network
    no_network.clear()


@pytest.mark.parametrize("call", list(Call))
def test_T5_01_every_call_runs_against_the_fake(call: Call) -> None:
    fake = fake_for(call)
    result = run(client_for(fake), call)
    assert isinstance(result, CallResult)
    assert result.call is call
    assert result.attempts == 1
    assert set(result.outputs) == set(CALL_TASKS[call])
    for task in CALL_TASKS[call]:
        assert result.outputs[task].model_dump(mode="json") == ANSWERS[task]
    assert len(fake.requests) == 1
    assert fake.requests[0].tasks == CALL_TASKS[call]


def _bad(task: Task, **changes: Any) -> dict[str, Any]:
    return {**ANSWERS[task], **changes}


def _without_first_key(task: Task) -> dict[str, Any]:
    answer = dict(ANSWERS[task])
    del answer[next(iter(answer))]
    return answer


def assert_invalid(call: Call, task: Task, step: Any) -> None:
    fake = fake_for(call, **{task.value: step})
    result = run(client_for(fake), call)
    assert isinstance(result, CallFailed), result
    assert result.reason is FailureReason.INVALID_OUTPUT
    assert result.safe_failure is SAFE_FAILURE[call]
    assert not hasattr(result, "outputs")
    expected_attempts = 2 if call in RETRY_CALLS else 1
    assert len(fake.requests) == expected_attempts


@pytest.mark.parametrize("task", list(Task))
def test_T5_02_missing_field_is_invalid_output(task: Task) -> None:
    assert_invalid(call_of(task), task, _without_first_key(task))


@pytest.mark.parametrize("task", list(Task))
def test_T5_02_extra_key_is_invalid_output(task: Task) -> None:
    assert_invalid(call_of(task), task, _bad(task, made_up_key="x"))


_BASE_INCIDENT: dict[str, Any] = ANSWERS[Task.EXTRACT_MOMENT]["incidents"][0]

OUT_OF_LIST: list[tuple[str, Task, dict[str, Any]]] = [
    ("tier", Task.SAFETY_ASSESS, {"tier": "tier_zzz"}),
    ("rule_id", Task.SAFETY_ASSESS, {"rule_ids": ["rule_zzz"]}),
    (
        "trigger_code",
        Task.SAFETY_ASSESS,
        {"triggers": [{"code": "zzz", "affected": "unknown", "currency": "unclear"}]},
    ),
    (
        "affected",
        Task.SAFETY_ASSESS,
        {"triggers": [{"code": "trigger_1", "affected": "zzz", "currency": "unclear"}]},
    ),
    (
        "currency",
        Task.SAFETY_ASSESS,
        {"triggers": [{"code": "trigger_1", "affected": "unknown", "currency": "zzz"}]},
    ),
    ("option", Task.SAFETY_ASSESS, {"resolution": {"option_code": "zzz", "span": "box"}}),
    ("intent", Task.CLASSIFY_INTENT, {"intents": ["intent_zzz"]}),
    ("no_intent", Task.CLASSIFY_INTENT, {"intents": []}),
    ("intent_twice", Task.CLASSIFY_INTENT, {"intents": ["intent_1", "intent_1"]}),
    (
        "prompt_option",
        Task.CLASSIFY_INTENT,
        {
            "prompt_reply": {
                "attachment": "answers_option",
                "option_code": "opt_zzz",
                "span": "blue box",
            }
        },
    ),
    (
        "fact",
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    **_BASE_INCIDENT,
                    "fields": [
                        {
                            "fact": "zzz",
                            "value": None,
                            "span": None,
                            "polarity": "uncertain",
                            "attribution": "parent_observed",
                        }
                    ],
                }
            ]
        },
    ),
    (
        "child",
        Task.EXTRACT_MOMENT,
        {"incidents": [{**_BASE_INCIDENT, "primary_child_ref": "child_zzz"}]},
    ),
    (
        "event_type",
        Task.PROPOSE_TAGS,
        {"tags": [{"incident_index": 0, "event_type": "event_zzz"}]},
    ),
    ("card_id", Task.RANK_CARDS, {"order": ["card_zzz"]}),
    ("card_twice", Task.RANK_CARDS, {"order": ["card_1", "card_1"]}),
    (
        "claim_id",
        Task.COMPOSE_REPLY,
        {"blocks": [{"kind": "adapted", "text": "t", "claim_ids": ["claim_zzz"]}]},
    ),
    (
        "locked_block",
        Task.COMPOSE_REPLY,
        {"blocks": [{"kind": "locked", "text": "t", "claim_ids": []}]},
    ),
    ("question_fact", Task.COMPOSE_REPLY, {"question": {"fact": "zzz", "text": "t"}}),
    (
        "finding_code",
        Task.VERIFY_REPLY,
        {"findings": [{"code": "zzz", "basis": "generated_text", "span": None}]},
    ),
    (
        "basis",
        Task.VERIFY_REPLY,
        {"findings": [{"code": "safety_flag", "basis": "zzz", "span": None}]},
    ),
    ("pass_with_findings", Task.VERIFY_REPLY, {"passed": True}),
    ("fail_without_findings", Task.VERIFY_REPLY, {"findings": []}),
]


@pytest.mark.parametrize(
    ("task", "changes"),
    [(task, changes) for _, task, changes in OUT_OF_LIST],
    ids=[name for name, _, _ in OUT_OF_LIST],
)
def test_T5_02_out_of_list_value_is_invalid_output(task: Task, changes: dict[str, Any]) -> None:
    assert_invalid(call_of(task), task, _bad(task, **changes))


def test_T5_02_empty_closed_list_allows_nothing() -> None:
    fake = fake_for(Call.C)
    result = run(client_for(fake), Call.C, lists=ClosedLists())
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.INVALID_OUTPUT


GOOD = json.dumps({"classify_intent": ANSWERS[Task.CLASSIFY_INTENT]})


# Valid in every way but the repeated key, which could override an answer.
DUPLICATE_KEY = json.dumps(
    {task.value: ANSWERS[task] for task in CALL_TASKS[Call.C]}, ensure_ascii=False
).replace('"order":', '"order": [], "order":', 1)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        "null",
        "{}",
        f"```json\n{GOOD}\n```",
        f"Here is the answer: {GOOD}",
        DUPLICATE_KEY,
        "[" * 100_000,
    ],
    ids=["empty", "words", "array", "null", "no_tasks", "fenced", "preamble", "dup", "deep"],
)
def test_T5_02_invalid_json_is_invalid_output(text: str) -> None:
    assert_invalid(Call.C, Task.RANK_CARDS, Raw(text))


def test_T5_02_wrong_type_is_not_coerced() -> None:
    assert_invalid(Call.A, Task.SAFETY_ASSESS, _bad(Task.SAFETY_ASSESS, needs_context="false"))


@pytest.mark.parametrize(
    ("call", "bad_task"),
    [(call, task) for call in (Call.B, Call.B_FAST, Call.C, Call.D) for task in CALL_TASKS[call]],
)
def test_T5_06_combined_call_with_one_bad_part_fails_whole(call: Call, bad_task: Task) -> None:
    fake = fake_for(call, **{bad_task.value: {}})
    result = run(client_for(fake), call)
    assert isinstance(result, CallFailed)
    assert result.safe_failure is SAFE_FAILURE[call]
    assert not hasattr(result, "outputs")


@pytest.mark.parametrize("call", list(Call))
def test_T5_06_each_call_failure_carries_its_spec_code(call: Call) -> None:
    fake = fake_for(call)
    fake.script(CALL_TASKS[call][0], Raw("not json"))
    result = run(client_for(fake), call)
    assert isinstance(result, CallFailed)
    assert (result.call, result.safe_failure) == (call, SAFE_FAILURE[call])
