"""ReplyBudget-aware understanding service gated on T6 SafetyClearance."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from app.llm.budget import ReplyBudget
from app.llm.client import LLMClient
from app.llm.failures import FailureReason, SafeFailure
from app.llm.tasks import Call
from app.understanding.child import BandSwitches, ChildProfile, ChildResolution
from app.understanding.codebook import CodebookSnapshot, DerivedTagSet
from app.understanding.extraction import FactDefinitionSpec, VerifiedMoment
from app.understanding.intent import IntentRoute
from app.understanding.prompts_reply import OpenPrompt, PromptResolution, TapReply
from app.understanding.types import FactState, IncidentFactMemory, SafetyClearance


@dataclass(frozen=True)
class UnderstandingBudgets:
    input_budget_s: float
    full_b_min_budget_s: float
    fast_b_min_budget_s: float
    min_retry_s: float
    downstream_reserve_s: float


@dataclass(frozen=True)
class TurnUnderstandingInput:
    conversation_id: UUID
    incident_id: UUID
    reporter_id: UUID
    received_at: datetime
    today: date
    message: str = field(repr=False)
    children: tuple[ChildProfile, ...]
    selected_child_id: UUID | None
    bands: BandSwitches
    fact_registry: Mapping[str, FactDefinitionSpec] = field(repr=False)
    codebook: CodebookSnapshot = field(repr=False)
    spiritual_opt_in: bool = False
    open_prompt: OpenPrompt | None = field(default=None, repr=False)
    tap: TapReply | None = None
    prior_incident_memory: IncidentFactMemory | None = field(default=None, repr=False)
    age_prompt_already_asked_for: frozenset[UUID] = frozenset()
    preceding_turns: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class UnderstandingTurnResult:
    call_used: Call | None
    tagging_deferred: bool
    degraded_from_call_b_failure: bool
    failure_reason: FailureReason | None
    safe_failure: SafeFailure | None
    child_resolution: ChildResolution
    prompt_resolution: PromptResolution
    intent_route: IntentRoute
    moments: tuple[VerifiedMoment, ...]
    incident_tags: tuple[DerivedTagSet, ...]
    effective_facts: Mapping[str, FactState] = field(repr=False)
    updated_incident_memory: IncidentFactMemory | None = field(default=None, repr=False)


class PendingUnderstanding:
    """In-flight understanding work started alongside Call A (F02-S04)."""

    def __init__(self, task: asyncio.Task[object] | None) -> None:
        self._task = task

    def cancel(self) -> None:
        raise NotImplementedError

    async def finish(self, safety: SafetyClearance) -> UnderstandingTurnResult:
        raise NotImplementedError


class UnderstandingService:
    def __init__(self, client: LLMClient, budgets: UnderstandingBudgets) -> None:
        self.client = client
        self.budgets = budgets

    def start_turn(
        self,
        turn: TurnUnderstandingInput,
        *,
        budget: ReplyBudget,
    ) -> PendingUnderstanding:
        raise NotImplementedError

    async def run_standalone_tags(
        self,
        *,
        message: str | None,
        source_text_expired: bool,
        codebook: CodebookSnapshot,
        verified_facts: Mapping[str, FactState],
        spiritual_opt_in: bool,
        existing_tags: DerivedTagSet | None,
        budget: ReplyBudget,
        time_limit_s: float,
    ) -> DerivedTagSet:
        raise NotImplementedError
