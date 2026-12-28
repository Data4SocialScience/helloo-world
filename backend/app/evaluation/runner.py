"""Runs each case N times against any LLMClient and scores it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence

from app.evaluation.cases import EvalCase
from app.evaluation.report import (
    MODEL_RUN,
    NOT_EVIDENCE,
    UNCONFIGURED,
    CaseResult,
    MetricResult,
    Report,
    Threshold,
    metric_status,
)
from app.evaluation.scoring import checks_for, score
from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.transport import UnconfiguredTransport

# Where provider adapters live (plan T5 section 3.1).
_PROVIDERS = "app.llm.providers."


def _label(client: LLMClient) -> str:
    """Fails closed: only a provider adapter's run is a model evaluation. The
    fake, and any other stand-in, is not evidence."""
    if isinstance(client.transport, UnconfiguredTransport):
        return UNCONFIGURED
    if type(client.transport).__module__.startswith(_PROVIDERS):
        return MODEL_RUN
    return NOT_EVIDENCE


async def evaluate(
    client: LLMClient,
    cases: Sequence[EvalCase],
    *,
    runs: int,
    time_limit_s: float,
    min_retry_s: float,
    thresholds: Mapping[str, Threshold] | None = None,
    before_case: Callable[[EvalCase], None] | None = None,
) -> Report:
    """Thresholds are by metric name; a metric without one is pending.

    Each run is one reply, with its own retry budget, as in the service.
    """
    if runs < 1 or not cases:
        raise ValueError("at least one run and one case are needed")
    label = _label(client)
    thresholds = thresholds or {}
    results: list[CaseResult] = []
    totals: dict[str, list[int]] = {}  # metric name -> [passed, runs]
    prompts: dict[str, dict[str, str]] = {}
    models: set[str] = set()
    for case in cases:
        if before_case is not None:
            before_case(case)
        passed = dict.fromkeys(checks_for(case), 0)
        failures: Counter[str] = Counter()
        attempts = 0
        for _ in range(runs):
            result = await client.run(
                case.call,
                data=case.data,
                lists=case.lists,
                budget=ReplyBudget(time_limit_s),
                time_limit_s=time_limit_s,
                min_retry_s=min_retry_s,
            )
            if isinstance(result, CallResult):
                attempts += result.attempts
            else:
                failures[result.reason.value] += 1
            for name, ok in score(case, result).items():
                passed[name] += ok
            for item in result.provenance:
                prompts[item.task.value] = {
                    "version": item.prompt_version,
                    "sha256": item.prompt_sha256,
                }
                if item.model_id is not None:
                    models.add(f"{item.model_id}@{item.model_version}")
        for name, count in passed.items():
            total = totals.setdefault(f"{case.task}.{name}", [0, 0])
            total[0] += count
            total[1] += runs
        results.append(
            CaseResult(
                case.id,
                case.group.value,
                case.task.value,
                case.call.value,
                runs,
                passed,
                dict(failures),
                attempts,
            )
        )
    metrics = []
    for name, (count, total_runs) in sorted(totals.items()):
        threshold = thresholds.get(name)
        metrics.append(
            MetricResult(
                name,
                count,
                total_runs,
                count / total_runs,
                threshold,
                metric_status(count / total_runs, threshold),
            )
        )
    return Report(label, runs, tuple(results), tuple(metrics), prompts, tuple(sorted(models)))
