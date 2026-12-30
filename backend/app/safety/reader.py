"""Interpret A and D without exposing model findings to routine callers."""

from dataclasses import dataclass, field

from app.llm.client import CallResult
from app.llm.failures import CallFailed
from app.llm.schemas import SafetyAssessment, Verification
from app.llm.tasks import Call, Task
from app.safety.assessment import Failure


class Decision:
    def __bool__(self) -> bool:
        raise TypeError("inspect the decision explicitly")


@dataclass(frozen=True)
class Clear(Decision):
    pass


@dataclass(frozen=True)
class Hit(Decision):
    assessment: SafetyAssessment = field(repr=False)


@dataclass(frozen=True)
class NeedsContext(Decision):
    pass


@dataclass(frozen=True)
class Unavailable(Decision):
    reason: str


def read(
    result: CallResult | CallFailed | Failure, *, quiet: str
) -> Clear | Hit | NeedsContext | Unavailable:
    if not isinstance(result, CallResult):
        return Unavailable("incomplete")
    assessment = result.outputs.get(Task.SAFETY_ASSESS)
    if not isinstance(assessment, SafetyAssessment) or not quiet:
        return Unavailable("invalid")
    evidence = bool(assessment.rule_ids or assessment.triggers)
    if evidence != (assessment.tier != quiet):
        return Unavailable("inconsistent")
    if result.call is Call.D:
        verification = result.outputs.get(Task.VERIFY_REPLY)
        if not isinstance(verification, Verification):
            return Unavailable("invalid")
        # The current D pair cannot link a particular finding to a tier.
        if evidence or any(f.basis == "parent_information" for f in verification.findings):
            return Unavailable("unlinked")
        if not verification.passed or verification.findings:
            return Unavailable("rejected")
    elif result.call is not Call.A:
        return Unavailable("invalid")
    if evidence:
        return Hit(assessment)
    if assessment.needs_context:
        return NeedsContext()
    if assessment.resolution is not None:
        return Unavailable("resolution_requires_context")
    return Clear()
