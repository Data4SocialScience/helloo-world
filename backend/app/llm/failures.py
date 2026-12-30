"""Typed failures. A model problem is a value, never an exception, and it
carries no text."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from app.llm.tasks import Call, Provenance


class FailureReason(StrEnum):
    TIMEOUT = "timeout"
    INVALID_OUTPUT = "invalid_output"
    UNAVAILABLE = "unavailable"
    BUDGET_EXHAUSTED = "budget_exhausted"


class SafeFailure(StrEnum):
    """F02 section 6 and its X rows: the safe failure the caller must apply."""

    X03 = "X03"
    X04 = "X04"
    X06 = "X06"
    X08 = "X08"
    X13 = "X13"  # the reply deadline is reached


CALL_SAFE_FAILURE: Mapping[Call, SafeFailure] = MappingProxyType(
    {
        Call.A: SafeFailure.X03,
        Call.B: SafeFailure.X04,
        Call.B_FAST: SafeFailure.X04,
        Call.TAGS: SafeFailure.X04,
        Call.C: SafeFailure.X06,
        Call.D: SafeFailure.X08,
    }
)


@dataclass(frozen=True)
class CallFailed:
    call: Call
    reason: FailureReason
    safe_failure: SafeFailure
    provenance: tuple[Provenance, ...]
