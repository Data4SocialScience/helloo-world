"""Code scoring of one call's result against a case. There is no model judge."""

from __future__ import annotations

from app.evaluation.cases import EvalCase
from app.llm.client import CallResult
from app.llm.failures import CallFailed


def checks_for(case: EvalCase) -> tuple[str, ...]:
    raise NotImplementedError


def score(case: EvalCase, result: CallResult | CallFailed) -> dict[str, bool]:
    """Pass or fail for every check of the case. A failed call fails them all."""
    raise NotImplementedError
