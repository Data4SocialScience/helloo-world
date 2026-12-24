"""IR-12 register status: regression tests for pipeline audit finding 5.

1. A failure in one scenario must not be hidden by a pass in another scenario
   that shares the criterion (TS-06 and TS-07 share F03-AC31).
2. Results are bound to one tested build (commit and configuration); records
   from different builds are never combined into a pass.
3. "Committed" records are read from git's committed blobs, not working files.
4. Every criterion in build-order section 5 is shown, with missing or
   unmapped evidence explicit (F07-AC02 has no scenario in verification.md).

Synthetic data only.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

BUILD_A = "a" * 40
BUILD_B = "b" * 40
CONFIG = "c" * 16

# As docs/spec/verification.md section 3 maps them.
TABLE = {
    "TS-06": ["F03-AC30", "F03-AC31", "F03-AC32", "F03-AC33", "F03-AC38"],
    "TS-07": ["F03-AC31", "F03-AC39", "F03-AC40"],
}


def _record(
    scenario: str,
    result: str,
    date: str,
    *,
    build_id: str = BUILD_A,
    configuration_hash: str = CONFIG,
    complete: bool = True,
) -> dict[str, Any]:
    return {
        "scenario": scenario,
        "date": date,
        "build_id": build_id,
        "configuration_hash": configuration_hash,
        "hooks": [],
        "observed_result": {"summary": "synthetic"},
        "result": result,
        "complete": complete,
        "operator": "test",
    }


def _status(out: dict[str, dict[str, str]], criterion: str) -> str | None:
    row = out.get(criterion)
    return None if row is None else row["status"]


# --- 1. A failure can be hidden -------------------------------------------


def test_IR12_failure_in_one_scenario_is_not_hidden_by_a_pass_in_another() -> None:
    """Audit finding 5.1: TS-06 fails completely, TS-07 passes; F03-AC31 is
    covered by both, so it has failed."""
    from scripts.register_status import statuses

    out = statuses(
        [
            _record("TS-06", "fail", "2026-12-24T10:00:00Z"),
            _record("TS-07", "pass", "2026-12-24T10:00:00Z"),
        ],
        TABLE,
    )
    assert _status(out, "F03-AC31") == "executed-failed"
    assert _status(out, "F03-AC30") == "executed-failed"
    assert _status(out, "F03-AC39") == "executed-passed"


def test_IR12_criterion_passes_only_when_every_covering_scenario_passed() -> None:
    """TS-06 passes but TS-07 has no record: F03-AC31 is not passed."""
    from scripts.register_status import statuses

    out = statuses([_record("TS-06", "pass", "2026-12-24T10:00:00Z")], TABLE)
    assert _status(out, "F03-AC30") == "executed-passed"
    assert _status(out, "F03-AC31") != "executed-passed"


# --- 2. Records from different builds are mixed ----------------------------


def test_IR12_passes_from_different_builds_do_not_combine() -> None:
    """Audit finding 5.2: TS-06 passed on build A, TS-07 on build B. No one
    build passed both, so F03-AC31 is not passed."""
    from scripts.register_status import statuses

    out = statuses(
        [
            _record("TS-06", "pass", "2026-12-23T10:00:00Z", build_id=BUILD_A),
            _record("TS-07", "pass", "2026-12-24T10:00:00Z", build_id=BUILD_B),
        ],
        TABLE,
    )
    assert _status(out, "F03-AC31") != "executed-passed"


def test_IR12_passes_from_different_configurations_do_not_combine() -> None:
    """Same commit, different configuration hash: not one tested build."""
    from scripts.register_status import statuses

    out = statuses(
        [
            _record("TS-06", "pass", "2026-12-23T10:00:00Z", configuration_hash="x" * 16),
            _record("TS-07", "pass", "2026-12-24T10:00:00Z", configuration_hash="y" * 16),
        ],
        TABLE,
    )
    assert _status(out, "F03-AC31") != "executed-passed"


def _rows(text: str) -> dict[str, str]:
    """Register table rows of the generated file, by criterion."""
    return {
        m.group(1): m.group(0) for m in re.finditer(r"^\| (F0\d-AC\d+) \|.*$", text, re.MULTILINE)
    }


def _generate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, records: list[dict[str, Any]]
) -> str:
    from scripts import register_status

    output = tmp_path / "register-status.md"
    monkeypatch.setattr(register_status, "OUTPUT", output)
    monkeypatch.setattr(register_status, "committed_records", lambda *a, **k: list(records))
    assert register_status.main() == 0
    return output.read_text(encoding="utf-8")


def test_IR12_mixed_builds_are_shown_as_such(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    text = _generate(
        monkeypatch,
        tmp_path,
        [
            _record("TS-06", "pass", "2026-12-23T10:00:00Z", build_id=BUILD_A),
            _record("TS-07", "pass", "2026-12-24T10:00:00Z", build_id=BUILD_B),
        ],
    )
    row = _rows(text)["F03-AC31"]
    assert "| mixed-builds |" in row
    assert "executed-passed" not in row


# --- 3. Uncommitted text can leak in ---------------------------------------


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")


def test_IR12_committed_records_are_read_from_the_committed_blob(tmp_path: Path) -> None:
    """Audit finding 5.3: a committed failing record edited in the working
    tree to say "pass" is still read as the committed failure. A record
    staged but never committed is not committed evidence."""
    from scripts.register_status import committed_records

    folder = tmp_path / "run-records"
    committed = _record("TS-06", "fail", "2026-12-24T10:00:00Z")
    _write(folder / "TS-06_a.json", committed)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-f", "run-records")
    _git(tmp_path, "commit", "-q", "-m", "synthetic records")

    edited = dict(committed, result="pass")
    _write(folder / "TS-06_a.json", edited)
    _write(folder / "TS-07_b.json", _record("TS-07", "pass", "2026-12-24T11:00:00Z"))
    _git(tmp_path, "add", "-f", "run-records/TS-07_b.json")  # staged, not committed

    assert committed_records(tmp_path) == [committed]


# --- 4. Missing evidence is invisible --------------------------------------


def _register_criteria() -> list[str]:
    from tests.support import REPO

    text = (REPO / "docs" / "spec" / "build-order.md").read_text(encoding="utf-8")
    section = text.split("## 5. Acceptance-criteria register", 1)[1]
    return re.findall(r"^\| (F0\d-AC\d+) \|", section, re.MULTILINE)


def test_IR12_every_register_criterion_is_shown_with_its_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Audit finding 5.4: every criterion in build-order section 5 has a row.
    S0's F07-AC02 has no scenario, so it is shown as unmapped; F03-AC44 has a
    scenario (TS-10) but no record, so it is shown as missing."""
    criteria = _register_criteria()
    assert len(criteria) == len(set(criteria)) > 200
    assert "F07-AC02" in criteria

    rows = _rows(_generate(monkeypatch, tmp_path, []))
    assert sorted(set(criteria) - set(rows)) == []
    assert "| unmapped |" in rows["F07-AC02"]
    assert "| missing |" in rows["F03-AC44"]


# --- Edge cases of the fixed rules -----------------------------------------


def test_IR12_a_failure_in_the_bound_build_wins_over_a_later_rerun_pass() -> None:
    from scripts.register_status import statuses

    out = statuses(
        [
            _record("TS-06", "fail", "2026-12-24T10:00:00Z"),
            _record("TS-06", "pass", "2026-12-24T11:00:00Z"),
        ],
        TABLE,
    )
    assert _status(out, "F03-AC30") == "executed-failed"


def test_IR12_a_failing_partial_record_is_still_a_failure() -> None:
    from scripts.register_status import statuses

    out = statuses([_record("TS-06", "fail", "2026-12-24T10:00:00Z", complete=False)], TABLE)
    assert _status(out, "F03-AC30") == "executed-failed"


def test_IR12_evidence_labels_partial_other_build_and_missing() -> None:
    from scripts.register_status import evidence

    records = [
        _record("TS-06", "pass", "2026-12-24T10:00:00Z", complete=False),
        _record("TS-07", "pass", "2026-12-23T10:00:00Z", build_id=BUILD_B),
    ]
    out = evidence(records, TABLE, ["F03-AC30", "F03-AC31", "F03-AC39", "F07-AC02"])
    assert {c: e.evidence for c, e in out.items()} == {
        "F03-AC30": "partial",
        "F03-AC31": "mixed-builds",
        "F03-AC39": "other-build",
        "F07-AC02": "unmapped",
    }
    assert all(e.status is None for e in out.values())


def test_IR12_build_option_binds_an_older_build() -> None:
    from scripts.register_status import statuses

    records = [
        _record("TS-06", "pass", "2026-12-23T10:00:00Z", build_id=BUILD_A),
        _record("TS-06", "fail", "2026-12-24T10:00:00Z", build_id=BUILD_B),
    ]
    assert _status(statuses(records, TABLE), "F03-AC30") == "executed-failed"
    out = statuses(records, TABLE, build_id=BUILD_A)
    assert _status(out, "F03-AC30") == "executed-passed"
    assert out["F03-AC30"]["build_id"] == BUILD_A


def test_IR12_output_names_the_bound_build_and_lists_other_builds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    text = _generate(
        monkeypatch,
        tmp_path,
        [
            _record("TS-06", "pass", "2026-12-23T10:00:00Z", build_id=BUILD_A),
            _record("TS-07", "pass", "2026-12-24T10:00:00Z", build_id=BUILD_B),
        ],
    )
    assert f"Bound build: `{BUILD_B}`, configuration `{CONFIG}`; 1 records counted." in text
    assert f"- `{BUILD_A}`, configuration `{CONFIG}`: 1 records" in text


def test_IR12_committed_records_with_no_commit_yet_are_empty(tmp_path: Path) -> None:
    from scripts.register_status import committed_records

    _write(tmp_path / "run-records" / "TS-06_a.json", _record("TS-06", "pass", "2026-12-24"))
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-f", "run-records")
    assert committed_records(tmp_path) == []
