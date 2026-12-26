"""LLMClient: the one interface to the model for every later stage."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.llm.budget import ReplyBudget
from app.llm.failures import CallFailed
from app.llm.prompts import PromptRegistry
from app.llm.schemas import ClosedLists
from app.llm.tasks import Call, Provenance, Task
from app.llm.transport import Transport


@dataclass(frozen=True)
class CallResult:
    call: Call
    outputs: Mapping[Task, BaseModel] = field(repr=False)
    provenance: tuple[Provenance, ...]
    attempts: int


class LLMClient:
    def __init__(self, transport: Transport, prompts: PromptRegistry | None) -> None:
        self.transport = transport
        self.prompts = prompts

    async def run(
        self,
        call: Call,
        *,
        data: Mapping[str, object],
        lists: ClosedLists,
        budget: ReplyBudget,
        time_limit_s: float,
        min_retry_s: float,
    ) -> CallResult | CallFailed:
        """Run one named call. Never raises for a model problem.

        `time_limit_s` covers the whole call, a retry included. A retry starts
        only if at least `min_retry_s` of it is left.
        """
        raise NotImplementedError
