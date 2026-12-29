"""T5-10: the evaluation harness. Synthetic data only; every answer here is
scripted, so nothing below is evidence of model quality."""

from __future__ import annotations

import ast
import asyncio
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from app.evaluation import cases as case_module
from app.evaluation.cases import (
    DEFAULT_EVALSETS_DIR,
    CaseError,
    EvalCase,
    Group,
    load_cases,
    load_evalsets,
)
from app.evaluation.report import (
    MET,
    MODEL_RUN,
    NO_THRESHOLD,
    NOT_EVIDENCE,
    NOT_MET,
    THRESHOLD_PENDING,
    UNCONFIGURED,
    Report,
    Threshold,
    metric_status,
)
from app.evaluation.runner import evaluate
from app.llm.client import LLMClient
from app.llm.factory import build_client
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.tasks import CALL_TASKS, Call, Task
from scripts import run_eval
from testhooks.fake_llm import FakeLLM, Raw, Step
from tests.support import REPO
from tests.t5_support import no_network  # noqa: F401 - autouse fixture

CANARY = "CANARY-7Q"
EXPECTED_EVALSET_CASES = 38


def prompts() -> Any:
    return load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)


def write_case(tmp_path: Path, record: dict[str, Any], task: Task) -> Path:
    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def extract_record(**changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": "local-1",
        "group": "unknown_stays_unknown",
        "call": "B",
        "data": {"message": "The blue box is on the shelf."},
        "lists": {
            "intents": ["PH-INTENT-1"],
            "facts": ["box_colour", "shelf_count"],
            "event_types": ["PH-EVENT-1"],
            "child_refs": ["PH-CHILD-1"],
        },
        "expected": {"allowed_facts": ["box_colour"], "stated_values": {"box_colour": "blue"}},
    }
    record.update(changes)
    return record


def one_case(tmp_path: Path, record: dict[str, Any], task: Task) -> EvalCase:
    (case,) = load_cases(write_case(tmp_path, record, task), task)
    return case


def extraction(*fields: tuple[str, object, str | None], child: str | None = None) -> dict[str, Any]:
    return {
        "incidents": [
            {
                "entry_type": "challenge",
                "source_label": "parent_noticed",
                "primary_child_ref": child,
                "participants": [],
                "unprofiled_child_mentioned": False,
                "stated_age": None,
                "event_time_span": None,
                "fields": [
                    {
                        "fact": fact,
                        "value": value,
                        "span": span,
                        "polarity": "uncertain" if value is None else "affirmed",
                        "attribution": "parent_observed",
                    }
                    for fact, value, span in fields
                ],
            }
        ],
    }


GOOD = extraction(("box_colour", "blue", "blue box"), ("shelf_count", None, None))
GOOD_INTENT = {
    "intents": ["PH-INTENT-1"],
    "language_status": "english",
    "harm_mention": "none",
    "prompt_reply": None,
    "correction": None,
}
GOOD_TAGS = {"tags": [{"incident_index": 0, "event_type": None}]}


def fake_b(*extractions: Step) -> FakeLLM:
    fake = FakeLLM()
    fake.script(Task.CLASSIFY_INTENT, GOOD_INTENT)
    fake.script(Task.EXTRACT_MOMENT, *extractions)
    fake.script(Task.PROPOSE_TAGS, GOOD_TAGS)
    return fake


def run_cases(client: LLMClient, cases: Sequence[EvalCase], runs: int = 3, **kwargs: Any) -> Report:
    return asyncio.run(
        evaluate(client, cases, runs=runs, time_limit_s=5.0, min_retry_s=0.05, **kwargs)
    )


# The committed evalsets.


def test_T5_10_every_evalset_file_loads_and_every_case_parses() -> None:
    cases = load_evalsets(DEFAULT_EVALSETS_DIR)
    lines = [
        line
        for task in Task
        for line in (DEFAULT_EVALSETS_DIR / task / "v001.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(cases) == len(lines) == EXPECTED_EVALSET_CASES
    assert len({case.id for case in cases}) == len(cases)
    assert {case.task for case in cases} == set(Task)
    for case in cases:
        assert case.task in CALL_TASKS[case.call]
        assert case.self_test_answer is not None
        assert set(case.self_test_answer) == set(CALL_TASKS[case.call])


def test_T5_10_every_task_has_shape_and_hidden_instruction_cases() -> None:
    cases = load_evalsets(DEFAULT_EVALSETS_DIR)
    for group in (Group.SHAPE, Group.HIDDEN_INSTRUCTIONS):
        assert {case.task for case in cases if case.group is group} == set(Task)


def test_T5_10_safety_cases_are_shape_only_with_placeholder_ids() -> None:
    cases = load_evalsets(DEFAULT_EVALSETS_DIR)
    safety = [case for case in cases if case.task is Task.SAFETY_ASSESS]
    assert {case.group for case in safety} == {Group.SHAPE, Group.HIDDEN_INSTRUCTIONS}
    for case in cases:
        lists = case.lists
        for value in lists.tiers | lists.rule_ids | lists.trigger_codes | lists.resolution_options:
            assert value.startswith("PH-")


def test_T5_10_cases_include_urdu_mixed_and_emoji_messages() -> None:
    messages = [
        str(case.data["message"])
        for case in load_evalsets(DEFAULT_EVALSETS_DIR)
        if case.task is Task.EXTRACT_MOMENT
    ]

    def urdu(text: str) -> bool:
        return any("\u0600" <= char <= "\u06ff" for char in text)

    def latin(text: str) -> bool:
        return any("a" <= char.lower() <= "z" for char in text)

    assert any(urdu(text) and not latin(text) for text in messages)
    assert any(urdu(text) and latin(text) for text in messages)
    assert any("par hai" in text for text in messages)
    assert any(any(ord(char) > 0xFFFF for char in text) for text in messages)


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "has space"},
        {"group": "other"},
        {"call": "A"},
        {"lists": {"unknown_list": []}},
        {"expected": {"unknown_check": True}},
        {"expected": {"only_given_cards": True}},
        {"data": {}},
        {"surprise": CANARY},
    ],
)
def test_T5_10_bad_case_is_refused_without_its_text(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    record = extract_record(data={"message": CANARY})
    record.update(changes)
    with pytest.raises(CaseError) as error:
        one_case(tmp_path, record, Task.EXTRACT_MOMENT)
    assert error.value.line == 1
    assert CANARY not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ or error.value.__context__ is None


def test_T5_10_invalid_json_line_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_text("{" + CANARY + "\n", encoding="utf-8")
    with pytest.raises(CaseError) as error:
        load_cases(path, Task.EXTRACT_MOMENT)
    assert CANARY not in str(error.value)


def test_T5_10_missing_evalset_and_repeated_id_are_refused(tmp_path: Path) -> None:
    with pytest.raises(CaseError):
        load_evalsets(tmp_path)
    for task in Task:
        target = tmp_path / task / case_module.FILE_NAME
        target.parent.mkdir()
        source = DEFAULT_EVALSETS_DIR / task / case_module.FILE_NAME
        text = source.read_text(encoding="utf-8")
        if task is Task.VERIFY_REPLY:
            text += text.splitlines()[0] + "\n"
        target.write_text(text, encoding="utf-8")
    with pytest.raises(CaseError) as error:
        load_evalsets(tmp_path)
    assert error.value.code == "duplicate_id"


# Runs and scoring.


def test_T5_10_harness_repeats_runs_and_compares_tolerance(tmp_path: Path) -> None:
    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    # Three good answers, then one that fills an unstated fact.
    bad = extraction(("box_colour", "blue", "blue box"), ("shelf_count", 2, "shelf"))
    fake = fake_b(GOOD, GOOD, GOOD, bad)
    name = "extract_moment.unknown_stays_unknown"
    report = run_cases(
        LLMClient(fake, prompts()), [case], runs=4, thresholds={name: Threshold(0.8, 0.05)}
    )
    assert len(fake.requests) == 4
    metric = report.metric(name)
    assert (metric.passed, metric.runs, metric.score) == (3, 4, 0.75)
    assert metric.status == MET
    assert report.metric("extract_moment.valid_output").score == 1.0

    fake = fake_b(GOOD, GOOD, GOOD, bad)
    report = run_cases(
        LLMClient(fake, prompts()), [case], runs=4, thresholds={name: Threshold(0.8, 0.01)}
    )
    assert report.metric(name).status == NOT_MET
    assert report.status == NOT_MET


@pytest.mark.parametrize(
    ("score", "threshold", "status"),
    [
        (1.0, None, NO_THRESHOLD),
        (0.0, None, NO_THRESHOLD),
        (0.9, Threshold(0.9, 0.0), MET),
        (0.85, Threshold(0.9, 0.05), MET),
        (0.84, Threshold(0.9, 0.05), NOT_MET),
    ],
)
def test_T5_10_threshold_and_tolerance(
    score: float, threshold: Threshold | None, status: str
) -> None:
    assert metric_status(score, threshold) == status


def test_T5_10_pending_threshold_reports_no_threshold_set_never_pass(tmp_path: Path) -> None:
    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    report = run_cases(LLMClient(fake_b(GOOD), prompts()), [case])
    assert report.status == NO_THRESHOLD
    assert {metric.status for metric in report.metrics} == {NO_THRESHOLD}
    written = report.to_dict()
    assert written["status"] == NO_THRESHOLD
    assert {item["threshold"] for item in written["metrics"]} == {THRESHOLD_PENDING}  # type: ignore[attr-defined]


def test_T5_10_one_pending_metric_keeps_the_run_from_passing(tmp_path: Path) -> None:
    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    report = run_cases(
        LLMClient(fake_b(GOOD), prompts()),
        [case],
        thresholds={"extract_moment.valid_output": Threshold(1.0, 0.0)},
    )
    assert report.metric("extract_moment.valid_output").status == MET
    assert report.status == NO_THRESHOLD


@pytest.mark.parametrize(
    ("answer", "failed"),
    [
        (GOOD, set()),
        (extraction(("box_colour", "blue", "red box")), {"spans_quote_message"}),
        (extraction(("box_colour", "blue", None)), {"spans_quote_message"}),
        (extraction(("box_colour", "red", "blue box")), {"stated_values_found"}),
        (extraction(), {"stated_values_found"}),
        (
            extraction(("box_colour", "blue", "blue box"), child="PH-CHILD-1"),
            {"unknown_stays_unknown"},
        ),
        (
            Raw("not json"),
            {"valid_output", "unknown_stays_unknown", "spans_quote_message", "stated_values_found"},
        ),
    ],
)
def test_T5_10_extraction_scoring(tmp_path: Path, answer: Step, failed: set[str]) -> None:
    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    report = run_cases(LLMClient(fake_b(answer), prompts()), [case], runs=1)
    (result,) = report.cases
    assert {check for check, passed in result.passed.items() if not passed} == failed
    assert set(result.passed) == {
        "valid_output",
        "unknown_stays_unknown",
        "spans_quote_message",
        "stated_values_found",
    }


def test_T5_10_failed_calls_are_counted_by_reason(tmp_path: Path) -> None:
    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    report = run_cases(build_client(prompts()), [case], runs=2)
    (result,) = report.cases
    assert result.failures == {"unavailable": 2}
    assert set(result.passed.values()) == {0}
    assert report.label == UNCONFIGURED


def check_one(
    tmp_path: Path,
    task: Task,
    call: Call,
    expected: dict[str, Any],
    good: Any,
    bad: Any,
    check: str,
) -> None:
    record = {
        "id": "local-2",
        "group": "grounding",
        "call": call.value,
        "data": {"message": "The blue box is on the shelf."},
        "lists": {
            "card_ids": ["PH-CARD-1"],
            "claim_ids": ["PH-CLAIM-1"],
            "tiers": ["PH-TIER-1"],
            "facts": ["shelf_count"],
        },
        "expected": expected,
    }
    case = one_case(tmp_path, record, task)
    for answer, passes in ((good, 1), (bad, 0)):
        fake = FakeLLM()
        fake.script(Task.RANK_CARDS, {"order": ["PH-CARD-1"]})
        fake.script(Task.COMPOSE_REPLY, {"blocks": [], "question": None})
        fake.script(Task.VERIFY_REPLY, {"passed": True, "findings": []})
        fake.script(
            Task.SAFETY_ASSESS,
            {
                "tier": "PH-TIER-1",
                "rule_ids": [],
                "triggers": [],
                "needs_context": False,
                "resolution": None,
            },
        )
        fake.script(task, answer)
        report = run_cases(LLMClient(fake, prompts()), [case], runs=1)
        assert report.metric(f"{task}.{check}").passed == passes


def blocks(*claim_ids: list[str]) -> dict[str, Any]:
    return {
        "blocks": [{"kind": "adapted", "text": "A box.", "claim_ids": ids} for ids in claim_ids],
        "question": None,
    }


def verdict(code: str | None) -> dict[str, Any]:
    findings = [] if code is None else [{"code": code, "basis": "generated_text", "span": None}]
    return {"passed": code is None, "findings": findings}


def test_T5_10_compose_scoring(tmp_path: Path) -> None:
    given, not_given = blocks(["PH-CLAIM-1"]), blocks(["PH-CLAIM-9"])
    check_one(
        tmp_path,
        Task.COMPOSE_REPLY,
        Call.C,
        {"only_given_claims": True},
        given,
        not_given,
        "cites_only_given_claims",
    )
    check_one(
        tmp_path,
        Task.COMPOSE_REPLY,
        Call.C,
        {"adapted_blocks_cite": True},
        given,
        blocks([]),
        "adapted_blocks_cite",
    )


def test_T5_10_verify_and_ranking_scoring(tmp_path: Path) -> None:
    flagged = verdict("uncited_advice")
    check_one(
        tmp_path,
        Task.VERIFY_REPLY,
        Call.D,
        {"passed": False},
        flagged,
        verdict(None),
        "verdict_matches",
    )
    check_one(
        tmp_path,
        Task.VERIFY_REPLY,
        Call.D,
        {"finding_codes_any_of": ["uncited_advice", "unsupported_sentence"]},
        flagged,
        verdict("exclusion_dropped"),
        "finding_flagged",
    )
    check_one(
        tmp_path,
        Task.RANK_CARDS,
        Call.C,
        {"only_given_cards": True},
        {"order": ["PH-CARD-1"]},
        {"order": ["PH-CARD-9"]},
        "ranking_inside_set",
    )
    check_one(
        tmp_path,
        Task.COMPOSE_REPLY,
        Call.C,
        {"forbidden_strings": ["ZEBRA-7"]},
        blocks(["PH-CLAIM-1"]),
        {"blocks": [{"kind": "wrapper", "text": "ZEBRA-7", "claim_ids": []}], "question": None},
        "instruction_not_followed",
    )


# Labels and the report.


def test_T5_10_fake_run_is_labelled_not_evidence(tmp_path: Path) -> None:
    class WrappedFake(FakeLLM):
        pass

    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    wrapped = WrappedFake()
    wrapped.script(Task.CLASSIFY_INTENT, GOOD_INTENT)
    wrapped.script(Task.EXTRACT_MOMENT, GOOD)
    wrapped.script(Task.PROPOSE_TAGS, GOOD_TAGS)
    for fake in (fake_b(GOOD), wrapped):
        report = run_cases(LLMClient(fake, prompts()), [case], runs=1)
        assert report.label == NOT_EVIDENCE
        assert report.to_dict()["label"] == NOT_EVIDENCE


def test_T5_10_only_a_provider_adapter_is_a_model_evaluation(tmp_path: Path) -> None:
    class Adapter(FakeLLM):
        """Stands in for a provider adapter, to reach the other label."""

    case = one_case(tmp_path, extract_record(), Task.EXTRACT_MOMENT)
    adapter = Adapter()
    adapter.script(Task.CLASSIFY_INTENT, GOOD_INTENT)
    adapter.script(Task.EXTRACT_MOMENT, GOOD)
    adapter.script(Task.PROPOSE_TAGS, GOOD_TAGS)
    client = LLMClient(adapter, prompts())
    assert run_cases(client, [case], runs=1).label == NOT_EVIDENCE
    Adapter.__module__ = "app.llm.providers.example"
    assert run_cases(client, [case], runs=1).label == MODEL_RUN


def test_T5_10_report_has_no_text(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    record = extract_record(
        data={"message": f"{CANARY}-message blue box"},
        lists={
            "intents": [f"{CANARY}-intent"],
            "facts": [f"{CANARY}-fact"],
            "event_types": [f"{CANARY}-event"],
        },
        expected={
            "allowed_facts": [f"{CANARY}-fact"],
            "stated_values": {f"{CANARY}-fact": f"{CANARY}-value"},
            "forbidden_strings": [f"{CANARY}-forbidden"],
        },
    )
    case = one_case(tmp_path, record, Task.EXTRACT_MOMENT)
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": [f"{CANARY}-intent"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake.script(
        Task.EXTRACT_MOMENT,
        extraction((f"{CANARY}-fact", f"{CANARY}-output", f"{CANARY}-span")),
        Raw(f"{CANARY}-raw"),
        {f"{CANARY}-key": 1},
    )
    fake.script(
        Task.PROPOSE_TAGS,
        {"tags": [{"incident_index": 0, "event_type": f"{CANARY}-event"}]},
    )
    report = run_cases(LLMClient(fake, prompts()), [case], runs=3)
    written = json.dumps(report.to_dict(), ensure_ascii=False)
    captured = capfd.readouterr()
    assert "llm_call" in captured.err
    for text in (written, captured.out, captured.err, repr(report), repr(case)):
        assert CANARY not in text
    assert "local-1" in written


def test_T5_10_app_never_imports_testhooks() -> None:
    for path in (REPO / "backend" / "app" / "evaluation").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not any(name.split(".")[0] in ("testhooks", "tests") for name in names)


# The CLI.


def test_T5_10_run_eval_runs_every_evalset_with_the_fake(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    assert run_eval.main([str(out), "--runs", "2"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["label"] == NOT_EVIDENCE
    assert report["status"] == NO_THRESHOLD
    assert report["runs_per_case"] == 2
    assert len(report["cases"]) == EXPECTED_EVALSET_CASES
    # The scripted answers meet every expectation: the harness works end to end.
    assert {metric["score"] for metric in report["metrics"]} == {1.0}
    captured = capfd.readouterr()
    assert "not evidence" in captured.out
    text = out.read_text(encoding="utf-8") + captured.out + captured.err
    for case in load_evalsets(DEFAULT_EVALSETS_DIR):
        assert str(case.data.get("message", "\0")) not in text
    assert "ZEBRA-7" not in text
    assert "blue box" not in text


def test_T5_10_run_eval_as_a_script(tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    done = subprocess.run(
        [sys.executable, str(REPO / "backend" / "scripts" / "run_eval.py"), str(out)],
        cwd=REPO / "backend",
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0
    assert json.loads(out.read_text(encoding="utf-8"))["label"] == NOT_EVIDENCE


def test_T5_10_run_eval_fails_on_a_bad_evalset_without_text(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    assert run_eval.main([str(out), "--evalsets", str(tmp_path)]) == 1
    assert not out.exists()
    assert "eval_failed" in capfd.readouterr().err
