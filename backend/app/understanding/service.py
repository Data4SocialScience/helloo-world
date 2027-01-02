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
    verify_stated_age_span,
)
from app.understanding.codebook import (
    CodebookSnapshot,
    DerivedTagSet,
    apply_parent_area_override,
    derive_tags,
    recompute_tags_for_codebook,
)
from app.understanding.extraction import (
    ExtractionOutcome,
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
from app.understanding.spans import find_whole_word_alias, mentions_sibling
from app.understanding.types import (
    FactState,
    IncidentFactMemory,
    Known,
    SafetyClearance,
    StandingAnswers,
    Unclear,
    Unknown,
    merge_fact_states,
)

_CONFIRMED_CHILD_OUTCOMES = frozenset({"resolved", "age_conflict_cross_band"})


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
    # When the parent last wrote before this message, whatever happened to that
    # message (safety route, cancelled, failed); the conversation's opened_at if
    # never. Required: an old answer stands or falls on it.
    previous_words_at: datetime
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
    harm_possible: bool = False
    # A concern whose child is not certain: T9 asks which child.
    ask_which_child_for_concern: bool = False
    has_parent_words: bool = False
    # What this message itself stated, before it met what was remembered.
    stated: Mapping[str, FactState] = field(default_factory=dict, repr=False)
    unsure_concerns: Mapping[str, FactState] = field(default_factory=dict, repr=False)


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
            return _apply_safety_tier(await self._task, safety)
        if self._deferred_coro is not None:
            coro_factory = self._deferred_coro
            self._deferred_coro = None
            return _apply_safety_tier(await coro_factory(), safety)
        raise RuntimeError("no understanding work was scheduled")


def _apply_safety_tier(
    result: UnderstandingTurnResult,
    safety: SafetyClearance,
) -> UnderstandingTurnResult:
    """A held concern tier from T6 ends standing answers, as harm in words does."""
    if (
        safety.held_tier != "concern"
        or not result.has_parent_words
        or result.prompt_resolution.reply_only
    ):
        return result
    memory = result.updated_incident_memory
    if memory is not None:
        memory = memory.void_standing_answers()
    effective = {
        key: state.changed(requires_confirmation=True)
        if isinstance(state, Known) and state.is_answered_question
        else state
        for key, state in result.effective_facts.items()
    }
    return UnderstandingTurnResult(
        call_used=result.call_used,
        tagging_deferred=result.tagging_deferred,
        degraded_from_call_b_failure=result.degraded_from_call_b_failure,
        failure_reason=result.failure_reason,
        safe_failure=result.safe_failure,
        child_resolution=result.child_resolution,
        prompt_resolution=result.prompt_resolution,
        intent_route=result.intent_route,
        moments=result.moments,
        incident_tags=result.incident_tags,
        effective_facts=MappingProxyType(effective),
        updated_incident_memory=memory,
        harm_possible=True,
        ask_which_child_for_concern=result.ask_which_child_for_concern,
        has_parent_words=result.has_parent_words,
        stated=result.stated,
        unsure_concerns=result.unsure_concerns,
    )


def _consume_task_result(done: asyncio.Task[UnderstandingTurnResult]) -> None:
    if not done.cancelled():
        done.exception()


def _confirmed_child_id(child_res: ChildResolution) -> UUID | None:
    if child_res.outcome in _CONFIRMED_CHILD_OUTCOMES and child_res.active_child is not None:
        return child_res.active_child.child_id
    return None


def _merge_with_memory(
    turn: TurnUnderstandingInput,
    confirmed_child_id: UUID | None,
    turn_facts: Mapping[str, FactState],
    *,
    end_standing: bool = False,
    carry: bool = False,
    pending: Mapping[str, FactState] | None = None,
) -> tuple[Mapping[str, FactState], IncidentFactMemory | None]:
    prior = turn.prior_incident_memory
    if prior is not None and prior.conversation_id != turn.conversation_id:
        prior = None
    if prior is not None and end_standing:
        prior = prior.void_standing_answers()
    elif prior is not None and carry:
        prior = prior.carry_standing(turn.previous_words_at, turn.received_at)
    if pending is not None:
        prior = prior or IncidentFactMemory(
            conversation_id=turn.conversation_id,
            incident_id=turn.incident_id,
            child_id=confirmed_child_id,
        )
        prior = prior.with_pending_concern(pending, turn.incident_id)

    # M2(a): write NO facts to any child's memory while child identity is unconfirmed.
    if confirmed_child_id is None:
        held = (prior.pending_child_concern if prior is not None else None) or {}
        effective_unconfirmed = {
            key: held.get(key, turn_facts.get(key, Unknown("not_stated")))
            for key in turn.fact_registry
        }
        return MappingProxyType(effective_unconfirmed), prior

    seed = prior or IncidentFactMemory(
        conversation_id=turn.conversation_id,
        incident_id=turn.incident_id,
        child_id=confirmed_child_id,
    )
    updated = seed.merge_turn(
        turn_facts,
        active_conversation_id=turn.conversation_id,
        active_incident_id=turn.incident_id,
        active_child_id=confirmed_child_id,
        fact_registry=turn.fact_registry,
    )
    effective: dict[str, FactState] = {key: updated.state_of(key) for key in turn.fact_registry}
    return MappingProxyType(effective), updated


def _ask_again(reply: PromptResolution, fact_state: FactState | None) -> PromptResolution:
    """A reply that was not taken: the parent is asked to confirm by tap."""
    return PromptResolution(
        status="needs_confirmation",
        prompt_id=reply.prompt_id,
        fact_key=reply.fact_key,
        fact_state=fact_state,
    )


def _lowers_safety(spec: FactDefinitionSpec | None, state: FactState | None) -> bool:
    return (
        spec is not None
        and spec.is_safety_critical
        and isinstance(state, Known)
        and not spec.value_raises_concern(state.value)
    )


def _unsure_child_concern(
    turn: TurnUnderstandingInput,
    confirmed_child_id: UUID | None,
    extracted: ExtractionOutcome,
    model_children: frozenset[UUID],
    harm_possible: bool,
) -> Mapping[str, FactState] | None:
    """A concern whose child is not certain, or None. Looks at every incident."""
    if len(turn.children) < 2 or not (harm_possible or extracted.safety_concerns):
        return None
    elsewhere = bool(model_children - {confirmed_child_id}) or any(
        child.child_id != confirmed_child_id and find_whole_word_alias(child.alias, turn.message)
        for child in turn.children
    )
    if confirmed_child_id is not None and not (elsewhere or mentions_sibling(turn.message)):
        return None
    pending: dict[str, FactState] = {}
    for _, concerns in extracted.safety_concerns:
        pending.update(concerns)
    return pending


def _has_verified_spiritual_meaning(
    fact_registry: Mapping[str, FactDefinitionSpec],
    facts: Mapping[str, FactState],
) -> bool:
    for key, spec in fact_registry.items():
        if not spec.marks_spiritual_meaning:
            continue
        state = facts.get(key)
        if isinstance(state, Known) and state.value is True:
            return True
    return False


def _provenance_for(
    entries: tuple[Provenance, ...],
    task: Task,
) -> Provenance | None:
    for item in entries:
        if item.task is task:
            return item
    return None


class UnderstandingService:
    def __init__(
        self,
        client: LLMClient,
        budgets: UnderstandingBudgets,
        *,
        standing_answers: StandingAnswers = StandingAnswers.UNTIL_NEW_WORDS,
    ) -> None:
        self.client = client
        self.budgets = budgets
        # A wrong value must not quietly pick the looser rule.
        self.standing_answers = StandingAnswers(standing_answers)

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
        if available_for_b < self.budgets.fast_b_min_budget_s:
            safe_code = SafeFailure.X13 if budget.time_left() <= 0 else SafeFailure.X04
            return self._degrade_on_failure(
                turn,
                Call.B_FAST,
                CallFailed(Call.B_FAST, FailureReason.TIMEOUT, safe_code, ()),
            )
        if available_for_b >= self.budgets.full_b_min_budget_s:
            chosen_call = Call.B
            tagging_deferred = False
        else:
            chosen_call = Call.B_FAST
            tagging_deferred = True

        time_limit_s = min(self.budgets.input_budget_s, available_for_b)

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

    def _prompt_fact_spec(self, turn: TurnUnderstandingInput) -> FactDefinitionSpec | None:
        if turn.open_prompt is not None and turn.open_prompt.fact_key is not None:
            return turn.fact_registry.get(turn.open_prompt.fact_key)
        return None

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
        confirmed_cid = _confirmed_child_id(child_res)
        prompt_res = resolve_prompt_reply(
            open_prompt=turn.open_prompt,
            active_conversation_id=turn.conversation_id,
            active_child_id=confirmed_cid,
            active_incident_id=turn.incident_id,
            now=turn.received_at,
            latest_words_before=turn.previous_words_at,
            tap=turn.tap,
            free_text_proposal=None,
            message=turn.message,
            fact_spec=self._prompt_fact_spec(turn),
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

        effective, memory = _merge_with_memory(turn, confirmed_cid, turn_facts)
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
            ask_which_child_for_concern=(
                memory is not None and memory.pending_child_concern is not None
            ),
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
        confirmed_cid = _confirmed_child_id(child_res)
        prompt_res = resolve_prompt_reply(
            open_prompt=turn.open_prompt,
            active_conversation_id=turn.conversation_id,
            active_child_id=confirmed_cid,
            active_incident_id=turn.incident_id,
            now=turn.received_at,
            latest_words_before=turn.previous_words_at,
            tap=turn.tap,
            free_text_proposal=None,
            message=turn.message,
            fact_spec=self._prompt_fact_spec(turn),
        )
        # M1: merge deterministic taps into memory and preserve everything already known!
        # With words nobody has read, a tap may raise but never lower.
        has_words = bool(turn.message.strip())
        tap_turn_facts: dict[str, FactState] = {}
        fact_key, fact_state = prompt_res.fact_key, prompt_res.fact_state
        if (
            prompt_res.status in ("answered", "declined")
            and fact_key is not None
            and fact_state is not None
        ):
            if has_words and _lowers_safety(self._prompt_fact_spec(turn), fact_state):
                prompt_res = _ask_again(prompt_res, None)
            else:
                tap_turn_facts[fact_key] = fact_state

        merged_effective, updated_memory = _merge_with_memory(
            turn,
            confirmed_cid,
            tap_turn_facts,
            end_standing=has_words,
        )
        effective_on_fail: dict[str, FactState] = {}
        for key in turn.fact_registry:
            remembered = merged_effective.get(key, Unknown("not_stated"))
            if isinstance(remembered, Unknown) and remembered.reason == "not_stated":
                effective_on_fail[key] = Unknown("call_failed")
            else:
                effective_on_fail[key] = remembered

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
            effective_facts=MappingProxyType(effective_on_fail),
            updated_incident_memory=updated_memory,
            harm_possible=has_words,
            ask_which_child_for_concern=(
                updated_memory is not None and updated_memory.pending_child_concern is not None
            ),
            has_parent_words=has_words,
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
                span_verified=verify_stated_age_span(
                    first_inc.stated_age.count,
                    first_inc.stated_age.span,
                    turn.message,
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
        confirmed_cid = _confirmed_child_id(child_res)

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
            active_child_id=confirmed_cid,
            active_incident_id=turn.incident_id,
            now=turn.received_at,
            latest_words_before=turn.previous_words_at,
            tap=turn.tap,
            free_text_proposal=free_proposal,
            message=turn.message,
            fact_spec=self._prompt_fact_spec(turn),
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
                primary_child_id=(
                    ref_to_id.get(inc.primary_child_ref)
                    if inc.primary_child_ref is not None
                    else None
                ),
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
            active_child_id=confirmed_cid,
            active_age_band=child_res.active_age_band,
        )

        turn_facts = dict(extracted.card_facts)
        prompt_spec = self._prompt_fact_spec(turn)
        # A typed reply to a safety question that is not a clean answer puts an
        # earlier answer in doubt, whatever the reader noticed.
        reply_in_doubt = (
            prompt_res.status == "needs_confirmation"
            and prompt_spec is not None
            and prompt_spec.is_safety_critical
        )
        harm_possible = (
            intent_out.harm_mention == "possible" or extracted.safety_proposed or reply_in_doubt
        )
        has_words = bool(turn.message.strip())
        end_standing = (
            has_words
            and not prompt_res.reply_only
            and (self.standing_answers is StandingAnswers.UNTIL_NEW_WORDS or harm_possible)
        )
        # A safe answer arriving with words that end standing answers is not taken.
        if (
            end_standing
            and prompt_res.status == "answered"
            and _lowers_safety(prompt_spec, prompt_res.fact_state)
        ):
            prompt_res = _ask_again(prompt_res, Unclear("ambiguous_prompt_reply"))

        if (
            prompt_res.status in ("answered", "declined", "needs_confirmation")
            and prompt_res.fact_key is not None
            and prompt_res.fact_state is not None
        ):
            fkey = prompt_res.fact_key
            pstate = prompt_res.fact_state
            fspec = turn.fact_registry.get(fkey)
            extracted_state = turn_facts.get(fkey)
            if fspec is not None and fspec.is_safety_critical:
                # B2: combine same-turn extraction and prompt reply through the
                # unified transition function so a lowering reply never overwrites
                # a same-turn concern ("no. but he got hurt").
                combined_same_turn = merge_fact_states(
                    extracted_state,
                    pstate,
                    fspec,
                    same_turn=True,
                )
                turn_facts[fkey] = combined_same_turn
                if (
                    isinstance(combined_same_turn, Known)
                    and combined_same_turn.requires_confirmation
                ) or (
                    isinstance(combined_same_turn, Unclear) and combined_same_turn.concern_signal
                ):
                    prompt_res = PromptResolution(
                        status="needs_confirmation",
                        prompt_id=prompt_res.prompt_id,
                        fact_key=fkey,
                        fact_state=combined_same_turn,
                    )
            else:
                turn_facts[fkey] = pstate

        # Everyone the reader put in any incident: a hurt sibling is often a participant.
        model_children = frozenset(
            child_id
            for inc in raw_incidents
            for child_id in (inc.primary_child_id, *(p.child_id for p in inc.participants))
            if child_id is not None
        )
        unsure = _unsure_child_concern(
            turn, confirmed_cid, extracted, model_children, harm_possible
        )
        effective, memory = _merge_with_memory(
            turn,
            confirmed_cid,
            turn_facts,
            end_standing=end_standing,
            carry=has_words and not end_standing,
            pending=unsure,
        )

        tag_by_index: dict[int, str | None] = {}
        tag_prov = _provenance_for(result.provenance, Task.PROPOSE_TAGS)
        if not tagging_deferred and Task.PROPOSE_TAGS in result.outputs:
            tag_out = result.outputs[Task.PROPOSE_TAGS]
            assert isinstance(tag_out, TagProposal)  # noqa: S101
            for item in tag_out.tags:
                tag_by_index[item.incident_index] = item.event_type

        explicit_spiritual = _has_verified_spiritual_meaning(turn.fact_registry, effective)
        derived_tags = tuple(
            derive_tags(
                codebook=turn.codebook,
                proposed_event_code=None if tagging_deferred else tag_by_index.get(idx),
                verified_facts=effective,
                spiritual_opt_in=turn.spiritual_opt_in,
                explicit_spiritual_meaning=explicit_spiritual,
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
            harm_possible=harm_possible,
            ask_which_child_for_concern=(
                memory is not None and memory.pending_child_concern is not None
            ),
            has_parent_words=has_words,
            stated=extracted.card_facts,
            unsure_concerns=MappingProxyType(dict(unsure or {})),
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
        if not isinstance(safety, SafetyClearance) or safety.cleared is not True:
            raise ValueError("standalone tagging requires a valid SafetyClearance")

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
                explicit_spiritual_meaning=explicit_spiritual_meaning,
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
                explicit_spiritual_meaning=explicit_spiritual_meaning,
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
            explicit_spiritual_meaning=explicit_spiritual_meaning,
            provenance=_provenance_for(llm_result.provenance, Task.PROPOSE_TAGS),
        )
        if existing_tags is not None and existing_tags.parent_override:
            return apply_parent_area_override(
                derived,
                chosen_area=existing_tags.parent_override_area,
                codebook=codebook,
            )
        return derived
