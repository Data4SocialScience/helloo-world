"""IR-12: register status changes only from run records (proposal P2, option 1)."""

from __future__ import annotations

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


def test_IR12_scenario_table_is_read_from_the_specification() -> None:
    from scripts.register_status import scenario_criteria

    table = scenario_criteria()
    assert table["TS-10"] == ["F03-AC44"]
    assert table["TS-11"] == ["F03-AC45", "F03-AC46"]
    assert table["TS-06"] == ["F03-AC30", "F03-AC31", "F03-AC32", "F03-AC33", "F03-AC38"]
    assert table["TS-20"] == []  # IR-06 evidence; no criterion
