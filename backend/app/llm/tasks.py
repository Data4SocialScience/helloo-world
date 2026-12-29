"""The seven named tasks, the calls that group them (TD section 5, including
T7 time-pressured fast understanding and standalone deferred/rebuild tagging),
and the provenance recorded for each task."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class Task(StrEnum):
    SAFETY_ASSESS = "safety_assess"
    CLASSIFY_INTENT = "classify_intent"
    EXTRACT_MOMENT = "extract_moment"
    PROPOSE_TAGS = "propose_tags"
    RANK_CARDS = "rank_cards"
    COMPOSE_REPLY = "compose_reply"
    VERIFY_REPLY = "verify_reply"


class Call(StrEnum):
    A = "A"
    B = "B"
    B_FAST = "B_FAST"
    TAGS = "TAGS"
    C = "C"
    D = "D"


CALL_TASKS: Mapping[Call, tuple[Task, ...]] = MappingProxyType(
    {
        Call.A: (Task.SAFETY_ASSESS,),
        Call.B: (Task.CLASSIFY_INTENT, Task.EXTRACT_MOMENT, Task.PROPOSE_TAGS),
        Call.B_FAST: (Task.CLASSIFY_INTENT, Task.EXTRACT_MOMENT),
        Call.TAGS: (Task.PROPOSE_TAGS,),
        Call.C: (Task.RANK_CARDS, Task.COMPOSE_REPLY),
        Call.D: (Task.VERIFY_REPLY, Task.SAFETY_ASSESS),
    }
)


@dataclass(frozen=True)
class Provenance:
    """Which prompt and model produced (or were asked for) one task's answer.

    The model fields are None when no answer arrived.
    """

    task: Task
    prompt_version: str
    prompt_sha256: str
    model_id: str | None
    model_version: str | None
