"""Run records (IR-12; proposal P2 option 1, approved 2026-11-22).

When RUN_RECORDS_DIR is set (`make test` sets it), one JSON record is written
per scenario marked `@pytest.mark.scenario("TS-nn")`, in the format of
docs/spec/verification.md section 3: scenario ID, date, build id,
configuration hash, hooks, observed result, pass or fail, operator. The hooks
listed are those hit by that scenario's own tests, and the build id is the
commit under review, with the checked-out merge alongside for pull-request
runs (tests/run_records.py).

Records are written only when all of these hold (tests/run_records.py,
`refusal`); otherwise none is written and the reason is printed. The run must
be the one full run, defined by what is allowed rather than what is forbidden
(review finding M1):
- pytest was given no command-line arguments, collected from testpaths, was
  started in the rootdir (backend/), and read its settings from
  backend/pyproject.toml;
- PYTEST_ADDOPTS is empty, and the ini addopts hold only the allowed options;
- no test was deselected, and no collection report failed or was skipped
  (finding M2);
- the session exit status is 0 or 1, so an interrupted or crashed run writes
  none;
- every collected scenario test produced a result (a call report, or a setup
  report that did not pass), so -x, --maxfail or a stop part-way writes none.
A teardown that does not pass makes its test "not passed" (finding M3). A
record therefore never claims a scenario whose tests did not all run and
pass. A scenario marked `partial=True` is recorded with "complete": false; a
passing partial record changes no register status, but a failing one still
marks its criteria failed (scripts/register_status.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import testhooks
from tests.run_records import RunRecords, build_identity, refusal
from tests.support import REPO, TEST_ENV

_records = RunRecords()
# Node ids of the scenario tests collected, and of those that produced a result.
_collected: set[str] = set()
_resulted: set[str] = set()
_deselected: list[int] = [0]
_collection_problems: list[str] = []

# The one full run: started in backend/ with no arguments, configured by
# backend/pyproject.toml. Derived from this file's place, so it holds for
# any checkout.
HOME = Path(__file__).resolve().parents[1]
HOME_INI = HOME / "pyproject.toml"
ALLOWED_INI_ADDOPTS = frozenset({"-ra", "--strict-markers"})


def _scenario(item: pytest.Item) -> tuple[str, bool] | None:
    marker = item.get_closest_marker("scenario")
    if marker is None:
        return None
    return str(marker.args[0]), bool(marker.kwargs.get("partial", False))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None]:
    # Hooks are attributed to the test that hit them.
    testhooks.USED.clear()
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Any:
    outcome = yield
    report = outcome.get_result()
    found = _scenario(item)
    if found is None:
        return
    scenario, partial = found
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        _records.add(scenario, partial, item.nodeid, report.outcome, set(testhooks.USED))
        _resulted.add(item.nodeid)
    elif report.when == "teardown" and report.outcome != "passed":
        _records.teardown_failed(scenario, partial, item.nodeid, set(testhooks.USED))


def pytest_deselected(items: list[pytest.Item]) -> None:
    _deselected[0] += len(items)


def pytest_collectreport(report: pytest.CollectReport) -> None:
    if report.failed or report.skipped:
        _collection_problems.append(report.nodeid or "<session>")


def pytest_collection_finish(session: pytest.Session) -> None:
    _collected.update(item.nodeid for item in session.items if _scenario(item) is not None)


def _git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True, check=True
        )
        return out.stdout.strip() + ("+uncommitted" if dirty.stdout.strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _same(path: Path | str | None, expected: Path) -> bool:
    return path is not None and Path(path).resolve() == expected


def _not_allowed(config: pytest.Config) -> list[str]:
    """Each way this run differs from the one full run. Empty for that run."""
    params = config.invocation_params
    extra_addopts = sorted(set(config.getini("addopts")) - ALLOWED_INI_ADDOPTS)
    checks = {
        "command-line arguments were given": bool(params.args),
        "tests were not chosen from testpaths": (
            config.args_source != pytest.Config.ArgsSource.TESTPATHS
        ),
        f"pytest was not started in {HOME}": not _same(params.dir, HOME),
        f"the rootdir is not {HOME}": not _same(config.rootpath, HOME),
        f"the settings were not read from {HOME_INI}": not _same(config.inipath, HOME_INI),
        "PYTEST_ADDOPTS is set": bool(os.environ.get("PYTEST_ADDOPTS", "").strip()),
        "ini addopts outside the allowlist: " + " ".join(extra_addopts): bool(extra_addopts),
        f"{_deselected[0]} test(s) deselected": _deselected[0] > 0,
        f"{len(_collection_problems)} collection report(s) failed or were skipped, first "
        + (_collection_problems[0] if _collection_problems else ""): bool(_collection_problems),
    }
    return [name for name, failed in checks.items() if failed]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    target = os.environ.get("RUN_RECORDS_DIR")
    if not target:
        return
    reason = refusal(
        exitstatus=int(exitstatus),
        not_allowed=_not_allowed(session.config),
        collected=_collected,
        resulted=_resulted,
    )
    if reason is None and not _records:
        reason = "no scenario test ran"
    if reason is not None:
        print(f"\nrun records: not written, because {reason}")
        return
    directory = Path(target)
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    config_hash = hashlib.sha256(TEST_ENV.read_bytes()).hexdigest()
    build_id, tested = build_identity(os.environ, _git_head)
    records = _records.records(
        date=now,
        build_id=build_id,
        configuration_hash=f"sha256:{config_hash}",
        operator=os.environ.get("RUN_OPERATOR", "unknown"),
        tested=tested,
    )
    for record in records:
        name = f"{record['scenario']}_{now.replace(':', '')}.json"
        (directory / name).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"\nrun records: {len(records)} written to {directory}")
