"""T5-09: logs carry codes and numbers only (SR-21), and tokens are logged per
task. F02-AC38 and F02-AC39 here cover the `llm` module only; they stay
`specified` until T9 runs them end to end (IR-12)."""

from __future__ import annotations

import asyncio
import logging
import re
from types import SimpleNamespace
from typing import Any

import pytest

from app.llm.budget import RETRY_CALLS
from app.llm.client import CallResult
from app.llm.failures import CallFailed, FailureReason
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.tasks import CALL_TASKS, Call, Task
from app.llm.transport import TransportError, TransportRequest, TransportResponse
from testhooks.fake_llm import Raise, RaiseEcho, Raw
from tests.support import assert_codes_only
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
    expected = (
        [(1, "unavailable"), (2, "unavailable")] if call in RETRY_CALLS else [(1, "unavailable")]
    )
    assert [(r["attempt"], r["outcome"]) for r in calls] == expected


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


BAD_SAFETY_OUTPUTS = {
    "not_json": Raw(f"{CANARY} {URDU_CANARY}"),
    "extra_key": {**ANSWERS[Task.SAFETY_ASSESS], CANARY: CANARY, URDU_CANARY: 1},
    "bad_value": {**ANSWERS[Task.SAFETY_ASSESS], "tier": CANARY},
    "bad_type": {**ANSWERS[Task.SAFETY_ASSESS], "rule_ids": {CANARY: URDU_CANARY}},
}

BAD_INTENT_OUTPUTS = {
    "not_json": Raw(f"{CANARY} {URDU_CANARY}"),
    "extra_key": {**ANSWERS[Task.CLASSIFY_INTENT], CANARY: CANARY, URDU_CANARY: 1},
    "bad_value": {**ANSWERS[Task.CLASSIFY_INTENT], "intents": [CANARY, URDU_CANARY]},
    "bad_type": {**ANSWERS[Task.CLASSIFY_INTENT], "intents": {CANARY: URDU_CANARY}},
}


@pytest.mark.parametrize("bad", list(BAD_SAFETY_OUTPUTS))
def test_T5_09_F02_AC39_discarded_output_and_retry_not_logged(
    bad: str, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    fake = fake_for(Call.A)
    fake.script(Task.SAFETY_ASSESS, BAD_SAFETY_OUTPUTS[bad], ANSWERS[Task.SAFETY_ASSESS])
    result = run(client_for(fake), Call.A, data=DATA)
    assert isinstance(result, CallResult) and result.attempts == 2
    calls = of(scan(capsys, caplog, result), "llm_call")
    assert [(r["attempt"], r["outcome"]) for r in calls] == [(1, "invalid_output"), (2, "ok")]


@pytest.mark.parametrize(
    ("step", "code"),
    [
        (Raw("not json"), "not_json"),
        ({}, "missing"),
        (BAD_INTENT_OUTPUTS["extra_key"], "extra_forbidden"),
        (BAD_INTENT_OUTPUTS["bad_value"], "out_of_list"),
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
        "incidents": [
            {
                "entry_type": "challenge",
                "source_label": "parent_noticed",
                "primary_child_ref": None,
                "participants": [],
                "unprofiled_child_mentioned": False,
                "stated_age": None,
                "event_time_span": None,
                "fields": [
                    {
                        "fact": "box_colour",
                        "value": CANARY,
                        "span": URDU_CANARY,
                        "polarity": "affirmed",
                        "attribution": "parent_observed",
                    }
                ],
            }
        ],
    }
    fake = fake_for(Call.B, extract_moment=answer)
    result = run(client_for(fake), Call.B, data=DATA)
    assert isinstance(result, CallResult)
    scan(capsys, caplog, result, fake.requests[0])


@pytest.mark.parametrize("call", list(Call))
def test_T5_09_call_event_has_codes_and_numbers(
    call: Call, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    registry = load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)
    result = run(client_for(fake_for(call)), call, data=DATA)
    [record] = of(scan(capsys, caplog, result), "llm_call")
    tasks = list(CALL_TASKS[call])
    assert record["call"] == call.value
    assert record["tasks"] == ",".join(t.value for t in tasks)
    assert record["prompt_versions"] == ",".join(
        f"{t.value}:{registry.get(t).version}" for t in tasks
    )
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


FREE_TEXT = f"{CANARY} {URDU_CANARY}"


@pytest.mark.parametrize("call", list(Call))
@pytest.mark.parametrize("text", ["valid", "invalid"])
def test_T5_09_free_text_in_response_metadata_is_not_logged(
    call: Call,
    text: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    response = TransportResponse(
        text=answer_text(call) if text == "valid" else FREE_TEXT,
        tokens_in=FREE_TEXT,  # type: ignore[arg-type]
        tokens_out=FREE_TEXT,  # type: ignore[arg-type]
        request_id=FREE_TEXT,
        model_id=FREE_TEXT,
        model_version=FREE_TEXT,
    )
    result = run(client_for(Provider(lambda _: response)), call, data=DATA)
    records = scan(capsys, caplog, result, result.provenance, response)
    for record in of(records, "llm_call"):
        for name in ("model_id", "model_version", "request_id", "tokens_in", "tokens_out"):
            assert record[name] == "invalid_value"
    for record in of(records, "llm_task_tokens"):
        for name in ("request_id", "call_tokens_in", "call_tokens_out"):
            assert record[name] == "invalid_value"
    for entry in result.provenance:
        assert (entry.model_id, entry.model_version) == ("invalid_value", "invalid_value")


ODD = [None, 7, True, -1, 1.5, b"x", ["x"], {"x": 1}]


@pytest.mark.parametrize("call", list(Call))
@pytest.mark.parametrize("odd", [*ODD, "absent"], ids=repr)
def test_T5_06_missing_or_mistyped_metadata_never_raises(call: Call, odd: Any) -> None:
    metadata = ("tokens_in", "tokens_out", "request_id", "model_id", "model_version")
    fields = {} if odd == "absent" else dict.fromkeys(metadata, odd)
    response = SimpleNamespace(text=answer_text(call), **fields)
    result = run(client_for(Provider(lambda _: response)), call)
    # The answer itself is valid, so it is used.
    assert isinstance(result, CallResult)
    assert {p.model_version for p in result.provenance} == {"invalid_value"}


@pytest.mark.parametrize("response", [None, "text", SimpleNamespace(), SimpleNamespace(text=None)])
def test_T5_06_response_without_text_is_a_typed_failure(response: Any) -> None:
    result = run(client_for(Provider(lambda _: response)), Call.A)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.INVALID_OUTPUT


def test_T5_06_provider_error_without_a_code_is_a_typed_failure() -> None:
    error = TransportError(None, request_id=7)  # type: ignore[arg-type]
    result = run(client_for(fake_for(Call.A, safety_assess=Raise(error))), Call.A)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.UNAVAILABLE


@pytest.mark.parametrize("group", [False, True], ids=["error", "base_group"])
def test_T5_09_abandoned_task_prints_no_text_when_the_loop_closes(
    group: bool, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """asyncio.run cancels leftover tasks itself and prints what they raise.
    Scripts do not route library logs, so the text must not be there at all."""
    raised = []

    class Stubborn:
        async def send(self, request: TransportRequest) -> TransportResponse:
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                pass  # swallows the client's cancellation
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                raised.append(True)
                if group:
                    raise BaseExceptionGroup(request.data, [asyncio.CancelledError()]) from None
                raise RuntimeError(request.data) from None
            raise AssertionError("not reached")

    async def go() -> object:
        result = await arun(client_for(Stubborn()), Call.A, data=DATA, time_limit_s=0.05)
        await asyncio.sleep(0.05)  # the first cancellation arrives
        return result

    result = asyncio.run(go())
    assert raised, "the loop's own cancellation reached the transport"
    scan(capsys, caplog, result)


@pytest.mark.parametrize("call", list(Call))
def test_T5_09_output_models_show_no_values_in_repr(call: Call) -> None:
    result = run(client_for(fake_for(call)), call)
    assert isinstance(result, CallResult)
    shown = f"{result!r} {dict(result.outputs)!r} " + " ".join(map(str, result.outputs.values()))
    for value in ("blue", "tier_none", "intent_1", "event_1", "card_1", "noted", "uncited_advice"):
        assert value not in shown
    for model in result.outputs.values():
        assert type(model).__name__ in repr(model)
