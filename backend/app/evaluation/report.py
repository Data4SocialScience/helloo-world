"""Metrics, thresholds and the report. The report holds ids, counts and numbers
only: never case text or model output."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# TD open item: no threshold has been decided.
THRESHOLD_PENDING = "THRESHOLD_PENDING"

NOT_EVIDENCE = "harness self-test, not evidence"
UNCONFIGURED = "no provider configured, not evidence"
MODEL_RUN = "model evaluation"

NO_THRESHOLD = "no threshold set"
MET = "pass"
NOT_MET = "fail"


@dataclass(frozen=True)
class Threshold:
    minimum: float
    tolerance: float


def metric_status(score: float, threshold: Threshold | None) -> str:
    raise NotImplementedError


@dataclass(frozen=True)
class MetricResult:
    metric: str
    passed: int
    runs: int
    score: float
    threshold: Threshold | None
    status: str


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    group: str
    task: str
    call: str
    runs: int
    passed: Mapping[str, int]
    failures: Mapping[str, int]
    attempts: int


@dataclass(frozen=True)
class Report:
    label: str
    runs_per_case: int
    cases: tuple[CaseResult, ...]
    metrics: tuple[MetricResult, ...]
    prompts: Mapping[str, Mapping[str, str]]
    models: tuple[str, ...]

    @property
    def status(self) -> str:
        raise NotImplementedError

    def metric(self, name: str) -> MetricResult:
        return next(item for item in self.metrics if item.metric == name)

    def to_dict(self) -> dict[str, object]:
        raise NotImplementedError
