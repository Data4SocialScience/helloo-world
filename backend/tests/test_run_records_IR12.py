"""IR-12: register status changes only from run records (proposal P2, option 1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _record(scenario: str, result: str, date: str, complete: bool = True) -> dict[str, Any]:
    return {
        "scenario": scenario,
        "date": date,
        "build_id": "synthetic",
        "configuration_hash": "synthetic",
        "hooks": [],
        "observed_result": {"summary": "synthetic"},
        "result": result,
        "complete": complete,
        "operator": "test",
    }


SCENARIOS = {
    "TS-10": ["F03-AC44"],
    "TS-11": ["F03-AC45", "F03-AC46"],
    "TS-12": ["F03-AC47"],
}


def test_IR12_complete_passing_record_marks_criteria_executed_passed() -> None:
    from scripts.register_status import statuses

    out = statuses([_record("TS-10", "pass", "2026-11-22T10:00:00Z")], SCENARIOS)
    assert out["F03-AC44"]["status"] == "executed-passed"


def test_IR12_latest_record_wins() -> None:
    from scripts.register_status import statuses

    out = statuses(
        [
            _record("TS-12", "pass", "2026-11-22T10:00:00Z"),
            _record("TS-12", "fail", "2026-11-22T11:00:00Z"),
        ],
        SCENARIOS,
    )
    assert out["F03-AC47"]["status"] == "executed-failed"


def test_IR12_partial_record_changes_no_status() -> None:
    from scripts.register_status import statuses

    out = statuses([_record("TS-11", "pass", "2026-11-22T10:00:00Z", complete=False)], SCENARIOS)
    assert "F03-AC45" not in out
    assert "F03-AC46" not in out


def test_IR12_criteria_without_records_are_absent() -> None:
    from scripts.register_status import statuses

    assert statuses([], SCENARIOS) == {}


def _collector_records() -> dict[str, dict[str, Any]]:
    from tests.run_records import RunRecords

    collector = RunRecords()
    collector.add("TS-11", False, "t::a", "passed", {"after_epoch_raise"})
    collector.add("TS-11", True, "t::b", "passed", set())
    collector.add("TS-12", False, "t::c", "failed", {"queue_write_fail"})
    collector.add("TS-12", False, "t::d", "passed", {"before_intent_flush"})
    collector.add("TS-10", False, "t::e", "passed", set())
    out = collector.records(
        date="2026-11-22T10:00:00Z", build_id="synthetic", configuration_hash="x", operator="t"
    )
    return {r["scenario"]: r for r in out}


def test_IR12_run_record_lists_only_the_hooks_its_own_scenario_used() -> None:
    records = _collector_records()
    assert records["TS-11"]["hooks"] == ["after_epoch_raise"]
    assert records["TS-12"]["hooks"] == ["before_intent_flush", "queue_write_fail"]
    assert records["TS-10"]["hooks"] == []


def test_IR12_run_record_result_and_completeness() -> None:
    records = _collector_records()
    assert (records["TS-11"]["result"], records["TS-11"]["complete"]) == ("pass", False)
    assert (records["TS-12"]["result"], records["TS-12"]["complete"]) == ("fail", True)
    assert (records["TS-10"]["result"], records["TS-10"]["complete"]) == ("pass", True)
    assert records["TS-12"]["observed_result"]["summary"] == "1 passed, 1 not passed"


HEAD = "9bda1a2" + "0" * 33
MERGE = "34b73cc" + "0" * 33


def test_IR12_pull_request_run_records_head_commit_and_tested_merge() -> None:
    """CI sets BUILD_ID to the pull request's head commit, and TESTED_REF and
    TESTED_SHA to the merge ref and commit it actually checked out."""
    from tests.run_records import RunRecords, build_identity

    env = {
        "BUILD_ID": HEAD,
        "TESTED_REF": "refs/pull/1/merge",
        "TESTED_SHA": MERGE,
    }
    build_id, tested = build_identity(env, git_head=lambda: "unused")
    assert build_id == HEAD
    assert tested == {"ref": "refs/pull/1/merge", "commit": MERGE}

    collector = RunRecords()
    collector.add("TS-10", False, "t::e", "passed", set())
    [record] = collector.records(
        date="2026-11-23T10:00:00Z",
        build_id=build_id,
        configuration_hash="x",
        operator="t",
        tested=tested,
    )
    assert record["build_id"] == HEAD
    assert record["tested"] == {"ref": "refs/pull/1/merge", "commit": MERGE}


def test_IR12_local_run_records_git_head_and_no_tested_field() -> None:
    from tests.run_records import RunRecords, build_identity

    build_id, tested = build_identity({}, git_head=lambda: HEAD + "+uncommitted")
    assert (build_id, tested) == (HEAD + "+uncommitted", None)

    collector = RunRecords()
    collector.add("TS-10", False, "t::e", "passed", set())
    [record] = collector.records(
        date="2026-11-23T10:00:00Z", build_id=build_id, configuration_hash="x", operator="t"
    )
    assert "tested" not in record


def test_IR12_ci_workflow_records_the_head_commit_for_pull_requests() -> None:
    from tests.support import REPO

    workflow = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "github.event.pull_request.head.sha" in workflow
    assert "TESTED_REF: ${{ github.ref }}" in workflow
    assert "TESTED_SHA: ${{ github.sha }}" in workflow


def test_IR12_scenario_table_is_read_from_the_specification() -> None:
    from scripts.register_status import scenario_criteria

    table = scenario_criteria()
    assert table["TS-10"] == ["F03-AC44"]
    assert table["TS-11"] == ["F03-AC45", "F03-AC46"]
    assert table["TS-06"] == ["F03-AC30", "F03-AC31", "F03-AC32", "F03-AC33", "F03-AC38"]
    assert table["TS-20"] == []  # IR-06 evidence; no criterion


def test_IR12_TS10_is_partial_while_the_deletion_period_rule_is_a_placeholder() -> None:
    """SR-24 section 1: P_DELETION_PERIOD equals the period in
    [POLICY_COPY: DELETION_TIMELINE]. That rule cannot be built while the copy is a
    placeholder, and build-order.md assigns F03-AC44 to T1 + T6, so TS-10 records
    are partial and change no register status (review finding F2)."""
    from tests import test_config_F03_AC44 as ts10

    marks = ts10.pytestmark if isinstance(ts10.pytestmark, list) else [ts10.pytestmark]
    [scenario] = [m for m in marks if m.name == "scenario"]
    assert scenario.args == ("TS-10",)
    assert scenario.kwargs.get("partial") is True


def _write(path: Path, record: dict[str, Any]) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


def _git(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_IR12_register_status_reads_only_committed_records(tmp_path: Path) -> None:
    """Review findings F6 and m1: only records git tracks under run-records/
    count. Local output in run-records/out/, untracked files, and records from
    an uncommitted tree or an unknown build are not evidence."""
    from scripts.register_status import committed_records

    folder = tmp_path / "run-records"
    committed = _record("TS-10", "pass", "2026-11-22T10:00:00Z")
    _write(folder / "ci" / "TS-10_a.json", committed)
    _write(folder / "out" / "TS-12_b.json", _record("TS-12", "pass", "2026-11-23T10:00:00Z"))
    dirty = _record("TS-11", "pass", "2026-11-23T10:00:00Z")
    dirty["build_id"] = "abc123+uncommitted"
    _write(folder / "TS-11_c.json", dirty)
    unknown = _record("TS-12", "pass", "2026-11-23T11:00:00Z")
    unknown["build_id"] = "unknown"
    _write(folder / "TS-12_d.json", unknown)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-f", "run-records")
    _git(tmp_path, "commit", "-q", "-m", "synthetic records")
    # Written after the commit and never added: not tracked.
    _write(folder / "TS-11_e.json", _record("TS-11", "pass", "2026-11-24T10:00:00Z"))

    assert committed_records(tmp_path) == [committed]
