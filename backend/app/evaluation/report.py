"""Metrics, thresholds and the report. The report holds ids, counts and numbers
only: never case text or model output."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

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
    if threshold is None:
        return NO_THRESHOLD
    # The small allowance is for float rounding only.
    return MET if score >= threshold.minimum - threshold.tolerance - 1e-9 else NOT_MET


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
        """Any metric below its threshold fails; a pending one prevents a pass."""
        statuses = {item.status for item in self.metrics}
        if NOT_MET in statuses:
            return NOT_MET
        return MET if statuses == {MET} else NO_THRESHOLD

    def metric(self, name: str) -> MetricResult:
        return next(item for item in self.metrics if item.metric == name)

    def to_dict(self) -> dict[str, object]:
        metrics = [asdict(item) for item in self.metrics]
        for item in metrics:
            if item["threshold"] is None:
                item["threshold"] = THRESHOLD_PENDING
        return {
            "label": self.label,
            "status": self.status,
            "runs_per_case": self.runs_per_case,
            "metrics": metrics,
            "cases": [asdict(item) for item in self.cases],
            "prompts": dict(self.prompts),
            "models": list(self.models),
        }
