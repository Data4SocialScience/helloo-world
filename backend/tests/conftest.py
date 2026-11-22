"""Run records (IR-12; proposal P2 option 1, approved 2026-11-22).

When RUN_RECORDS_DIR is set (`make test` sets it), one JSON record is written
per scenario marked `@pytest.mark.scenario("TS-nn")`, in the format of
docs/spec/verification.md section 3: scenario ID, date, build id,
configuration hash, hooks, observed result, pass or fail, operator. The hooks
listed are those hit by that scenario's own tests, and the build id is the
commit under review, with the checked-out merge alongside for pull-request
runs (tests/run_records.py).

Records are written only for a full, unfiltered run (no -k, -m or node ids),
so a record never claims a scenario whose tests were deselected. A scenario
marked `partial=True` is recorded with "complete": false and changes no
register status (scripts/register_status.py).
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
from tests.run_records import RunRecords, build_identity
from tests.support import REPO, TEST_ENV

_records = RunRecords()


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


def _unfiltered(config: pytest.Config) -> bool:
    explicit_args = config.args_source == pytest.Config.ArgsSource.ARGS
    return not config.option.keyword and not config.option.markexpr and not explicit_args


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    target = os.environ.get("RUN_RECORDS_DIR")
    if not target or not _records:
        return
    if not _unfiltered(session.config):
        print("\nrun records: not written, because the run was filtered")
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
