"""T5-09: logs carry codes and numbers only (SR-21), and tokens are logged per
task. F02-AC38 and F02-AC39 here cover the `llm` module only; they stay
`specified` until T9 runs them end to end (IR-12)."""

from __future__ import annotations

import logging
import re
from typing import Any

import pytest

from app.llm.client import CallResult
from app.llm.failures import CallFailed
from app.llm.tasks import CALL_TASKS, Call, Task
from app.llm.transport import TransportError
from testhooks.fake_llm import Raise, RaiseEcho, Raw
from tests.support import assert_codes_only
from tests.t5_support import (
    ANSWERS,
    client_for,
    fake_for,
    no_network,  # noqa: F401 - autouse fixture
    run,
)

CANARY = "CANARY-PARENT-TEXT-5b9f"
URDU_CANARY = "کینری بچہ 👨\u200d👩\u200d👧"
DATA = {"message": f"{CANARY} {URDU_CANARY}"}
# ASCII fragments of the canaries, plus the forms log_event would write.
FORBIDDEN = [CANARY, URDU_CANARY, "\\u06a9\\u06cc\\u0646", "CANARY"]


@pytest.fixture(autouse=True)
def _all_library_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


def scan(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture, *objects: object
) -> list[dict[str, Any]]:
    captured = capsys.readouterr()
    everything = "\n".join([captured.out, captured.err, caplog.text, *(repr(o) for o in objects)])
    for text in FORBIDDEN:
        assert text not in everything
    return assert_codes_only(captured.err)


def of(records: list[dict[str, Any]], code: str) -> list[dict[str, Any]]:
    return [r for r in records if r["code"] == code]


@pytest.mark.parametrize("call", list(Call))
@pytest.mark.parametrize("kind", [RuntimeError, ConnectionError, ValueError])
def test_T5_09_F02_AC38_provider_exception_echo_not_logged(
    call: Call,
    kind: type[Exception],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake = fake_for(call)
    fake.script(CALL_TASKS[call][0], RaiseEcho(kind))
    result = run(client_for(fake), call, data=DATA)
    assert isinstance(result, CallFailed)
    records = scan(capsys, caplog, result)
    calls = of(records, "llm_call")
    assert [(r["attempt"], r["outcome"]) for r in calls] == [(1, "unavailable"), (2, "unavailable")]


def test_T5_09_F02_AC38_only_provider_code_and_request_id_are_kept(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    error = TransportError("rate_limited", request_id="req-42", retryable=False, message=CANARY)
    result = run(client_for(fake_for(Call.A, safety_assess=Raise(error))), Call.A, data=DATA)
    [record] = of(scan(capsys, caplog, result), "llm_call")
    assert (record["provider_code"], record["request_id"]) == ("rate_limited", "req-42")


def test_T5_09_F02_AC38_free_text_as_provider_code_or_id_is_not_logged(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    error = TransportError(f"bad {CANARY}", request_id=URDU_CANARY, retryable=False)
    result = run(client_for(fake_for(Call.A, safety_assess=Raise(error))), Call.A, data=DATA)
    scan(capsys, caplog, result)


BAD_OUTPUTS = {
    "not_json": Raw(f"{CANARY} {URDU_CANARY}"),
    "extra_key": {**ANSWERS[Task.CLASSIFY_INTENT], CANARY: CANARY, URDU_CANARY: 1},
    "bad_value": {"intents": [CANARY, URDU_CANARY]},
    "bad_type": {"intents": {CANARY: URDU_CANARY}},
}


@pytest.mark.parametrize("bad", list(BAD_OUTPUTS))
def test_T5_09_F02_AC39_discarded_output_and_retry_not_logged(
    bad: str, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    fake = fake_for(Call.B)
    fake.script(Task.CLASSIFY_INTENT, BAD_OUTPUTS[bad], ANSWERS[Task.CLASSIFY_INTENT])
    result = run(client_for(fake), Call.B, data=DATA)
    assert isinstance(result, CallResult) and result.attempts == 2
    calls = of(scan(capsys, caplog, result), "llm_call")
    assert [(r["attempt"], r["outcome"]) for r in calls] == [(1, "invalid_output"), (2, "ok")]


@pytest.mark.parametrize(
    ("step", "code"),
    [
        (Raw("not json"), "not_json"),
        ({}, "missing"),
        (BAD_OUTPUTS["extra_key"], "extra_forbidden"),
        (BAD_OUTPUTS["bad_value"], "out_of_list"),
    ],
    ids=["not_json", "missing", "extra_forbidden", "out_of_list"],
)
def test_T5_09_validation_errors_are_logged_as_codes_without_field_paths(
    step: Any, code: str, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    result = run(client_for(fake_for(Call.B, classify_intent=step)), Call.B, data=DATA)
    calls = of(scan(capsys, caplog, result), "llm_call")
    assert calls
    for record in calls:
        codes = record["error_codes"]
        assert re.fullmatch(r"[a-z0-9_]+(,[a-z0-9_]+)*", codes)
        assert code in codes.split(",")
        assert "intents" not in codes and "classify_intent" not in codes


def test_T5_09_parent_text_quoted_in_a_valid_answer_is_not_logged(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    answer = {
        "fields": [{"fact": "box_colour", "value": CANARY, "span": URDU_CANARY}],
        "child_ref": None,
    }
    fake = fake_for(Call.B, extract_moment=answer)
    result = run(client_for(fake), Call.B, data=DATA)
    assert isinstance(result, CallResult)
    scan(capsys, caplog, result, fake.requests[0])


@pytest.mark.parametrize("call", list(Call))
def test_T5_09_call_event_has_codes_and_numbers(
    call: Call, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    result = run(client_for(fake_for(call)), call, data=DATA)
    [record] = of(scan(capsys, caplog, result), "llm_call")
    tasks = [t.value for t in CALL_TASKS[call]]
    assert record["call"] == call.value
    assert record["tasks"] == ",".join(tasks)
    assert record["prompt_versions"] == ",".join(f"{t}:v001" for t in tasks)
    assert (record["attempt"], record["outcome"]) == (1, "ok")
    assert (record["model_id"], record["model_version"]) == ("fake-model", "fake-1")
    assert record["request_id"] == "fake-req-1"
    assert (record["tokens_in"], record["tokens_out"]) == (11, 7)
    assert isinstance(record["latency_ms"], int) and record["latency_ms"] >= 0


@pytest.mark.parametrize("call", list(Call))
def test_T5_09_tokens_are_logged_per_task(
    call: Call, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    result = run(client_for(fake_for(call)), call)
    records = of(scan(capsys, caplog, result), "llm_task_tokens")
    assert [r["task"] for r in records] == [t.value for t in CALL_TASKS[call]]
    for record in records:
        # A provider counts a combined call once: the figures are the call's,
        # not divided between its tasks.
        assert (record["call_tokens_in"], record["call_tokens_out"]) == (11, 7)
        assert record["tasks_in_call"] == len(CALL_TASKS[call])
        assert (record["call"], record["attempt"]) == (call.value, 1)


def test_T5_09_tokens_of_a_discarded_answer_are_still_logged(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, Raw(CANARY), ANSWERS[Task.SAFETY_ASSESS])
    result = run(client_for(fake), Call.A, data=DATA)
    records = of(scan(capsys, caplog, result), "llm_task_tokens")
    assert [r["attempt"] for r in records] == [1, 2]
