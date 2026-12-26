"""Runs each case N times against any LLMClient and scores it."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from app.evaluation.cases import EvalCase
from app.evaluation.report import Report, Threshold
from app.llm.client import LLMClient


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
    """Thresholds are by metric name; a metric without one is pending."""
    raise NotImplementedError
