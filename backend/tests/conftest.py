"""Run records (IR-12; proposal P2 option 1, approved 2026-11-22).

When RUN_RECORDS_DIR is set (`make test` sets it), one JSON record is written
per scenario marked `@pytest.mark.scenario("TS-nn")`, in the format of
docs/spec/verification.md section 3: scenario ID, date, build id,
configuration hash, hooks, observed result, pass or fail, operator. The hooks
listed are those hit by that scenario's own tests, and the build id is the
commit under review, with the checked-out merge alongside for pull-request
runs (tests/run_records.py).

Records are written only when all of these hold (tests/run_records.py,
`refusal`); otherwise none is written and the reason is printed:
- the session exit status is 0 or 1, so an interrupted or crashed run writes
  none;
- no filter was in effect: no -k, -m, node ids or paths, --deselect, --ignore,
  --ignore-glob, --lf, --collect-only, no PYTEST_ADDOPTS, and no test was
  deselected by any plugin;
- every collected scenario test produced a result (a call report, or a setup
  report that did not pass), so -x, --maxfail or a stop part-way writes none.
A record therefore never claims a scenario whose tests did not all run. A
scenario marked `partial=True` is recorded with "complete": false and changes
no register status (scripts/register_status.py).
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


def pytest_deselected(items: list[pytest.Item]) -> None:
    _deselected[0] += len(items)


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


def _filters(config: pytest.Config) -> list[str]:
    """Every filter in effect, by name. Empty for a full run."""
    option = config.option
    checks = {
        "-k": option.keyword,
        "-m": option.markexpr,
        "node ids or paths": config.args_source == pytest.Config.ArgsSource.ARGS,
        "--deselect": getattr(option, "deselect", None),
        "--ignore": getattr(option, "ignore", None),
        "--ignore-glob": getattr(option, "ignore_glob", None),
        "--lf": getattr(option, "lf", False),
        "--collect-only": getattr(option, "collectonly", False),
        "PYTEST_ADDOPTS": os.environ.get("PYTEST_ADDOPTS", "").strip(),
        f"{_deselected[0]} test(s) deselected": _deselected[0] > 0,
    }
    return [name for name, active in checks.items() if active]


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    target = os.environ.get("RUN_RECORDS_DIR")
    if not target:
        return
    reason = refusal(
        exitstatus=int(exitstatus),
        filters=_filters(session.config),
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
