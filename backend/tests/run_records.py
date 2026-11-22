"""Collects test outcomes per scenario and builds run records (IR-12).

Used by tests/conftest.py. Each record lists only the test hooks hit by the
tests of its own scenario.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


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

    def __bool__(self) -> bool:
        return bool(self.results)

    def records(
        self, *, date: str, build_id: str, configuration_hash: str, operator: str
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for scenario, tests in sorted(self.results.items()):
            failed = [t for t in tests if t["outcome"] != "passed"]
            out.append(
                {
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
            )
        return out
