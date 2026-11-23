"""Collects test outcomes per scenario and builds run records (IR-12).

Used by tests/conftest.py. Each record lists only the test hooks hit by the
tests of its own scenario.

Build identity. `build_id` is the commit under review: in CI, BUILD_ID, which
the workflow sets to the pull request's head commit for pull-request runs
and to the pushed commit otherwise; locally, git HEAD (with "+uncommitted"
if the tree is dirty). A pull-request run checks out GitHub's merge of the
head into the base, so CI also sets TESTED_REF and TESTED_SHA (the ref and
commit actually checked out); the record carries them as an extra `tested`
field. The IR-12 fields are unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any


def build_identity(
    env: Mapping[str, str], git_head: Callable[[], str]
) -> tuple[str, dict[str, str] | None]:
    """(build_id, tested), where tested is None unless CI says what it checked out."""
    build_id = env.get("BUILD_ID") or git_head()
    ref, commit = env.get("TESTED_REF"), env.get("TESTED_SHA")
    tested = {"ref": ref, "commit": commit} if ref and commit else None
    return build_id, tested


@dataclass
class RunRecords:
    results: dict[str, list[dict[str, str]]] = field(default_factory=lambda: defaultdict(list))
    partial: dict[str, bool] = field(default_factory=dict)
    hooks: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    def add(
        self, scenario: str, partial: bool, test: str, outcome: str, hooks: Iterable[str]
    ) -> None:
        self.results[scenario].append({"test": test, "outcome": outcome})
        self.partial[scenario] = self.partial.get(scenario, False) or partial
        self.hooks[scenario].update(hooks)

    def teardown_failed(
        self, scenario: str, partial: bool, test: str, hooks: Iterable[str]
    ) -> None:
        """A test whose teardown did not pass is not passed (review finding M3)."""
        outcome = "failed in teardown"
        for entry in self.results[scenario]:
            if entry["test"] == test:
                if entry["outcome"] == "passed":
                    entry["outcome"] = outcome
                break
        else:
            self.results[scenario].append({"test": test, "outcome": outcome})
        self.partial[scenario] = self.partial.get(scenario, False) or partial
        self.hooks[scenario].update(hooks)

    def __bool__(self) -> bool:
        return bool(self.results)

    def records(
        self,
        *,
        date: str,
        build_id: str,
        configuration_hash: str,
        operator: str,
        tested: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for scenario, tests in sorted(self.results.items()):
            failed = [t for t in tests if t["outcome"] != "passed"]
            record: dict[str, Any] = {
                "scenario": scenario,
                "date": date,
                "build_id": build_id,
                "configuration_hash": configuration_hash,
                "hooks": sorted(self.hooks.get(scenario, set())),
                "observed_result": {
                    "summary": f"{len(tests) - len(failed)} passed, {len(failed)} not passed",
                    "tests": tests,
                },
                "result": "fail" if failed else "pass",
                "complete": not self.partial.get(scenario, False),
                "operator": operator,
            }
            if tested is not None:
                record["tested"] = dict(tested)
            out.append(record)
        return out


WRITABLE_EXIT_STATUSES = (0, 1)  # pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED


def refusal(
    *,
    exitstatus: int,
    not_allowed: Iterable[str],
    collected: Iterable[str],
    resulted: Iterable[str],
) -> str | None:
    """Why no record may be written for this run, or None if records may be written.

    A record says every test of its scenario ran (IR-12). So records are written
    only when the session ended normally (exit status 0 or 1), the run was the
    one allowed full run (nothing in not_allowed), and every collected scenario
    test produced a result.
    """
    if exitstatus not in WRITABLE_EXIT_STATUSES:
        return f"the session exit status was {exitstatus}, not 0 or 1"
    problems = list(not_allowed)
    if problems:
        return "the run was not the full run (" + "; ".join(problems) + ")"
    missing = sorted(set(collected) - set(resulted))
    if missing:
        return f"{len(missing)} collected scenario test(s) produced no result, first {missing[0]}"
    return None
