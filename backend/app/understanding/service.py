"""ReplyBudget-aware understanding service gated on T6 SafetyClearance."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.failures import CallFailed, FailureReason, SafeFailure
from app.llm.schemas import (
    ClosedLists,
    IntentClassification,
    MomentExtraction,
    TagProposal,
)
from app.llm.tasks import Call, Provenance, Task
from app.understanding.child import (
    BandSwitches,
    ChildProfile,
    ChildResolution,
    ParticipantEntry,
    StatedAgeCheck,
    resolve_child,
)
from app.understanding.codebook import (
    CodebookSnapshot,
    DerivedTagSet,
    apply_parent_area_override,
    derive_tags,
    recompute_tags_for_codebook,
)
from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    VerifiedMoment,
    verify_extractions,
)
from app.understanding.intent import IntentRoute, PilotIntent, route_intents
from app.understanding.prompts_reply import (
    FreeTextPromptProposal,
    OpenPrompt,
    PromptResolution,
    TapReply,
    resolve_prompt_reply,
)
from app.understanding.spans import locate_span
from app.understanding.types import (
    FactState,
    IncidentFactMemory,
    SafetyClearance,
    Unknown,
)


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

    def __init__(
        self,
        task: asyncio.Task[UnderstandingTurnResult] | None,
        deferred_coro: Callable[[], Coroutine[Any, Any, UnderstandingTurnResult]] | None = None,
    ) -> None:
        self._task = task
        self._deferred_coro = deferred_coro
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        self._deferred_coro = None
        if self._task is not None and not self._task.done():
            self._task.add_done_callback(_consume_task_result)
            self._task.cancel()

    async def finish(self, safety: SafetyClearance) -> UnderstandingTurnResult:
        if not isinstance(safety, SafetyClearance) or safety.cleared is not True:
            self.cancel()
            raise ValueError("routine understanding requires a valid SafetyClearance")
        if self._cancelled:
            raise asyncio.CancelledError
        if self._task is not None:
            return await self._task
        if self._deferred_coro is not None:
            coro_factory = self._deferred_coro
            self._deferred_coro = None
            return await coro_factory()
        raise RuntimeError("no understanding work was scheduled")


def _consume_task_result(done: asyncio.Task[UnderstandingTurnResult]) -> None:
    if not done.cancelled():
        done.exception()


def _merge_with_memory(
    turn: TurnUnderstandingInput,
    active_child_id: UUID | None,
    turn_facts: Mapping[str, FactState],
) -> tuple[Mapping[str, FactState], IncidentFactMemory | None]:
    if active_child_id is None:
        return MappingProxyType(dict(turn_facts)), turn.prior_incident_memory

    seed = turn.prior_incident_memory or IncidentFactMemory(
        conversation_id=turn.conversation_id,
        incident_id=turn.incident_id,
        child_id=active_child_id,
    )
    updated = seed.merge_turn(
        turn_facts,
        active_conversation_id=turn.conversation_id,
        active_incident_id=turn.incident_id,
        active_child_id=active_child_id,
    )
    effective: dict[str, FactState] = {key: updated.state_of(key) for key in turn.fact_registry}
    for key, val in updated.facts.items():
        if key not in effective:
            effective[key] = val
    return MappingProxyType(effective), updated


def _provenance_for(
    entries: tuple[Provenance, ...],
    task: Task,
) -> Provenance | None:
    for item in entries:
        if item.task is task:
            return item
    return None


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
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return PendingUnderstanding(
                None,
                deferred_coro=lambda: self._execute_turn(turn, budget),
            )
        return PendingUnderstanding(loop.create_task(self._execute_turn(turn, budget)))

    async def _execute_turn(
        self,
        turn: TurnUnderstandingInput,
        budget: ReplyBudget,
    ) -> UnderstandingTurnResult:
        if turn.tap is not None and not turn.message.strip():
            return self._resolve_direct_tap(turn)

        available_for_b = budget.time_left() - self.budgets.downstream_reserve_s
        if available_for_b >= self.budgets.full_b_min_budget_s:
            chosen_call = Call.B
            tagging_deferred = False
        else:
            chosen_call = Call.B_FAST
            tagging_deferred = True

        time_limit_s = min(self.budgets.input_budget_s, max(0.0, available_for_b))

        ref_to_id = {
            f"CHILD_{index}": profile.child_id
            for index, profile in enumerate(turn.children, start=1)
        }
        lists = ClosedLists(
            intents=frozenset(item.value for item in PilotIntent),
            prompt_options=(
                frozenset(opt.code for opt in turn.open_prompt.options)
                if turn.open_prompt is not None
                else frozenset()
            ),
            facts=frozenset(turn.fact_registry.keys()),
            child_refs=frozenset(ref_to_id.keys()),
            event_types=frozenset(turn.codebook.events.keys()),
        )
        payload: dict[str, object] = {
            "message": turn.message,
            "has_open_prompt": turn.open_prompt is not None,
            "children": [
                {"ref": f"CHILD_{idx}", "alias": child.alias}
                for idx, child in enumerate(turn.children, start=1)
            ],
        }
        if turn.preceding_turns:
            payload["preceding_turns"] = list(turn.preceding_turns)

        llm_result = await self.client.run(
            chosen_call,
            data=payload,
            lists=lists,
            budget=budget,
            time_limit_s=time_limit_s,
            min_retry_s=self.budgets.min_retry_s,
        )
        if isinstance(llm_result, CallFailed):
            return self._degrade_on_failure(turn, chosen_call, llm_result)
        return self._post_process_success(
            turn=turn,
            call_used=chosen_call,
            tagging_deferred=tagging_deferred,
            result=llm_result,
            ref_to_id=ref_to_id,
        )

    def _resolve_direct_tap(self, turn: TurnUnderstandingInput) -> UnderstandingTurnResult:
        child_res = resolve_child(
            children=turn.children,
            selected_child_id=turn.selected_child_id,
            message=turn.message,
            model_primary_child_id=None,
            model_participants=(),
            unprofiled_child_mentioned=False,
            stated_age=None,
            today=turn.today,
            bands=turn.bands,
            age_prompt_already_asked_for=turn.age_prompt_already_asked_for,
        )
        active_cid = (
            child_res.active_child.child_id
            if child_res.active_child is not None
            else turn.selected_child_id
        )
        prompt_res = resolve_prompt_reply(
            open_prompt=turn.open_prompt,
            active_conversation_id=turn.conversation_id,
            active_child_id=active_cid,
            now=turn.received_at,
            tap=turn.tap,
            free_text_proposal=None,
            message=turn.message,
        )
        turn_facts: dict[str, FactState] = {
            key: Unknown("not_stated") for key in turn.fact_registry
        }
        if (
            prompt_res.status in ("answered", "declined")
            and prompt_res.fact_key is not None
            and prompt_res.fact_state is not None
        ):
            turn_facts[prompt_res.fact_key] = prompt_res.fact_state

        effective, memory = _merge_with_memory(turn, active_cid, turn_facts)
        route = route_intents(
            proposed_intents=(PilotIntent.REPLY_TO_PROMPT.value,),
            language_status="english",
            message=turn.message,
        )
        return UnderstandingTurnResult(
            call_used=None,
            tagging_deferred=False,
            degraded_from_call_b_failure=False,
            failure_reason=None,
            safe_failure=None,
            child_resolution=child_res,
            prompt_resolution=prompt_res,
            intent_route=route,
            moments=(),
            incident_tags=(),
            effective_facts=effective,
            updated_incident_memory=memory,
        )

    def _degrade_on_failure(
        self,
        turn: TurnUnderstandingInput,
        call_used: Call,
        failed: CallFailed,
    ) -> UnderstandingTurnResult:
        child_res = resolve_child(
            children=turn.children,
            selected_child_id=turn.selected_child_id,
            message=turn.message,
            model_primary_child_id=None,
            model_participants=(),
            unprofiled_child_mentioned=False,
            stated_age=None,
            today=turn.today,
            bands=turn.bands,
            age_prompt_already_asked_for=turn.age_prompt_already_asked_for,
        )
        active_cid = (
            child_res.active_child.child_id
            if child_res.active_child is not None
            else turn.selected_child_id
        )
        prompt_res = resolve_prompt_reply(
            open_prompt=turn.open_prompt,
            active_conversation_id=turn.conversation_id,
            active_child_id=active_cid,
            now=turn.received_at,
            tap=turn.tap,
            free_text_proposal=None,
            message=turn.message,
        )
        unknown_facts: dict[str, FactState] = {
            key: Unknown("call_failed") for key in turn.fact_registry
        }
        if (
            prompt_res.status in ("answered", "declined")
            and prompt_res.fact_key is not None
            and prompt_res.fact_state is not None
        ):
            unknown_facts[prompt_res.fact_key] = prompt_res.fact_state

        route = route_intents(
            proposed_intents=(PilotIntent.UNCLEAR.value,),
            language_status="english",
            message=turn.message,
        )
        return UnderstandingTurnResult(
            call_used=call_used,
            tagging_deferred=False,
            degraded_from_call_b_failure=True,
            failure_reason=failed.reason,
            safe_failure=failed.safe_failure,
            child_resolution=child_res,
            prompt_resolution=prompt_res,
            intent_route=route,
            moments=(),
            incident_tags=(),
            effective_facts=MappingProxyType(unknown_facts),
            updated_incident_memory=turn.prior_incident_memory,
        )

    def _post_process_success(
        self,
        *,
        turn: TurnUnderstandingInput,
        call_used: Call,
        tagging_deferred: bool,
        result: CallResult,
        ref_to_id: Mapping[str, UUID],
    ) -> UnderstandingTurnResult:
        intent_out = result.outputs[Task.CLASSIFY_INTENT]
        moment_out = result.outputs[Task.EXTRACT_MOMENT]
        assert isinstance(intent_out, IntentClassification)  # noqa: S101
        assert isinstance(moment_out, MomentExtraction)  # noqa: S101

        first_inc = moment_out.incidents[0] if moment_out.incidents else None
        model_primary_id = (
            ref_to_id.get(first_inc.primary_child_ref)
            if first_inc is not None and first_inc.primary_child_ref is not None
            else None
        )
        model_participants = (
            tuple(
                ParticipantEntry(ref_to_id[p.child_ref], p.role)
                for p in first_inc.participants
                if p.child_ref in ref_to_id
            )
            if first_inc is not None
            else ()
        )
        stated_age = (
            StatedAgeCheck(
                unit=first_inc.stated_age.unit,
                count=first_inc.stated_age.count,
                span_verified=(
                    locate_span(first_inc.stated_age.span, turn.message).span is not None
                ),
            )
            if first_inc is not None and first_inc.stated_age is not None
            else None
        )
        unprofiled_flag = any(inc.unprofiled_child_mentioned for inc in moment_out.incidents)

        child_res = resolve_child(
            children=turn.children,
            selected_child_id=turn.selected_child_id,
            message=turn.message,
            model_primary_child_id=model_primary_id,
            model_participants=model_participants,
            unprofiled_child_mentioned=unprofiled_flag,
            stated_age=stated_age,
            today=turn.today,
            bands=turn.bands,
            age_prompt_already_asked_for=turn.age_prompt_already_asked_for,
        )
        active_cid = (
            child_res.active_child.child_id
            if child_res.active_child is not None
            else turn.selected_child_id
        )

        free_proposal = (
            FreeTextPromptProposal(
                attachment=intent_out.prompt_reply.attachment,
                option_code=intent_out.prompt_reply.option_code,
                span=intent_out.prompt_reply.span,
            )
            if intent_out.prompt_reply is not None
            else None
        )
        prompt_res = resolve_prompt_reply(
            open_prompt=turn.open_prompt,
            active_conversation_id=turn.conversation_id,
            active_child_id=active_cid,
            now=turn.received_at,
            tap=turn.tap,
            free_text_proposal=free_proposal,
            message=turn.message,
        )

        corr = intent_out.correction
        route = route_intents(
            proposed_intents=tuple(intent_out.intents),
            language_status=intent_out.language_status,
            message=turn.message,
            correction_target_kind=corr.target_kind if corr is not None else None,
            correction_new_value_span=corr.new_value_span if corr is not None else None,
        )

        raw_incidents = tuple(
            RawIncidentInput(
                entry_type=inc.entry_type,
                source_label=inc.source_label,
                fields=tuple(
                    RawExtractedField(
                        fact=f.fact,
                        value=f.value,
                        span=f.span,
                        polarity=f.polarity,
                        attribution=f.attribution,
                    )
                    for f in inc.fields
                ),
                participants=tuple(
                    ParticipantEntry(ref_to_id[p.child_ref], p.role)
                    for p in inc.participants
                    if p.child_ref in ref_to_id
                ),
                event_time_span=inc.event_time_span,
            )
            for inc in moment_out.incidents
        )
        extracted = verify_extractions(
            incidents=raw_incidents,
            message=turn.message,
            fact_registry=turn.fact_registry,
            reporter_id=turn.reporter_id,
            reported_at=turn.received_at,
            prompted=(prompt_res.status == "answered"),
        )

        turn_facts = dict(extracted.card_facts)
        if (
            prompt_res.status in ("answered", "declined", "needs_confirmation")
            and prompt_res.fact_key is not None
            and prompt_res.fact_state is not None
        ):
            turn_facts[prompt_res.fact_key] = prompt_res.fact_state

        effective, memory = _merge_with_memory(turn, active_cid, turn_facts)

        tag_by_index: dict[int, str | None] = {}
        tag_prov = _provenance_for(result.provenance, Task.PROPOSE_TAGS)
        if not tagging_deferred and Task.PROPOSE_TAGS in result.outputs:
            tag_out = result.outputs[Task.PROPOSE_TAGS]
            assert isinstance(tag_out, TagProposal)  # noqa: S101
            for item in tag_out.tags:
                tag_by_index[item.incident_index] = item.event_type

        derived_tags = tuple(
            derive_tags(
                codebook=turn.codebook,
                proposed_event_code=None if tagging_deferred else tag_by_index.get(idx),
                verified_facts=effective,
                spiritual_opt_in=turn.spiritual_opt_in,
                provenance=tag_prov,
            )
            for idx in range(len(extracted.moments))
        )

        return UnderstandingTurnResult(
            call_used=call_used,
            tagging_deferred=tagging_deferred,
            degraded_from_call_b_failure=False,
            failure_reason=None,
            safe_failure=None,
            child_resolution=child_res,
            prompt_resolution=prompt_res,
            intent_route=route,
            moments=extracted.moments,
            incident_tags=derived_tags,
            effective_facts=effective,
            updated_incident_memory=memory,
        )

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
        safety: SafetyClearance | None = None,
        explicit_spiritual_meaning: bool = False,
    ) -> DerivedTagSet:
        if source_text_expired or message is None:
            if existing_tags is not None:
                return recompute_tags_for_codebook(
                    existing_tags,
                    new_codebook=codebook,
                    stored_closed_list_facts=verified_facts,
                    spiritual_opt_in=spiritual_opt_in,
                    source_text_expired=True,
                )
            return derive_tags(
                codebook=codebook,
                proposed_event_code=None,
                verified_facts=verified_facts,
                spiritual_opt_in=spiritual_opt_in,
            )

        lists = ClosedLists(event_types=frozenset(codebook.events.keys()))
        llm_result = await self.client.run(
            Call.TAGS,
            data={"message": message},
            lists=lists,
            budget=budget,
            time_limit_s=time_limit_s,
            min_retry_s=self.budgets.min_retry_s,
        )
        if isinstance(llm_result, CallFailed):
            fallback = derive_tags(
                codebook=codebook,
                proposed_event_code=None,
                verified_facts=verified_facts,
                spiritual_opt_in=spiritual_opt_in,
                provenance=_provenance_for(llm_result.provenance, Task.PROPOSE_TAGS),
            )
            if existing_tags is not None and existing_tags.parent_override:
                return apply_parent_area_override(
                    fallback,
                    chosen_area=existing_tags.parent_override_area,
                    codebook=codebook,
                )
            return fallback

        tag_out = llm_result.outputs[Task.PROPOSE_TAGS]
        assert isinstance(tag_out, TagProposal)  # noqa: S101
        proposed: str | None = None
        for item in tag_out.tags:
            if item.incident_index == 0:
                proposed = item.event_type
                break
        if proposed is None and tag_out.tags:
            proposed = tag_out.tags[0].event_type

        derived = derive_tags(
            codebook=codebook,
            proposed_event_code=proposed,
            verified_facts=verified_facts,
            spiritual_opt_in=spiritual_opt_in,
            provenance=_provenance_for(llm_result.provenance, Task.PROPOSE_TAGS),
        )
        if existing_tags is not None and existing_tags.parent_override:
            return apply_parent_area_override(
                derived,
                chosen_area=existing_tags.parent_override_area,
                codebook=codebook,
            )
        return derived
