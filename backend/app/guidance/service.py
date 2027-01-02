"""T9 first path. One pinned candidate or a genuine gap, with mandatory call D."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.schemas import ClosedLists, SafetyAssessment, Verification
from app.llm.tasks import Call, Task
from app.safety.assessment import Limits, Stage, assess

from .catalogue import Question
from .checks import check_blocks
from .gate import prepare, recheck, valid_scope
from .ports import Reader
from .types import Block, Request, Selection


@dataclass(frozen=True, repr=False)
class AnswerRequest:
    scope: Request
    reader: Callable[[], AbstractContextManager[Reader]]
    intent: str
    message: str
    safety_turns: tuple[str, ...]
    budget: ReplyBudget
    limits: Limits
    client: LLMClient
    lists: ClosedLists
    route: Callable[
        [SafetyAssessment, Verification, str],
        Literal["clear", "hit", "needs_context", "unavailable"],
    ]
    general: str
    plans_available: bool
    current_scope: Callable[[], Request]
    context: tuple[tuple[str, int], ...] = ()
    held_tier: Literal["none", "concern"] = "none"
    open_safety_question: str | None = None


@dataclass(frozen=True, repr=False)
class Draft:
    kind: Literal["guidance", "fallback"]
    blocks: tuple[Block, ...]
    cards: tuple[tuple[str, int], ...]
    child: str
    selection: Selection | None
    context: tuple[tuple[str, int], ...]
    gap: bool
    reason: str
    questions: tuple[tuple[str, str], ...] = ()
    offer: Question | None = None


@dataclass(frozen=True, repr=False)
class SafetyHandoff:
    route: Literal["hit", "needs_context"]
    assessment: SafetyAssessment
    verification: Verification


@dataclass(frozen=True)
class Unavailable:
    code: str


type Outcome = Draft | SafetyHandoff | Unavailable


@dataclass(frozen=True, repr=False)
class FirstAnswer:
    """Configure the one reviewed synthetic match at startup. Talk supplies only intent."""

    authored_intent: str
    version: str
    digest: bytes

    async def answer(self, request: AnswerRequest) -> Outcome:
        match = (self.version, self.digest) if request.intent == self.authored_intent else None
        return await _answer(request, match)


class Guidance(Protocol):
    async def answer(self, request: AnswerRequest) -> Outcome: ...


def _draft(req: AnswerRequest, candidate: tuple[str, bytes] | None) -> Draft | Unavailable:
    scope = req.scope
    if not valid_scope(scope) or not scope.allow_placeholders:
        return Unavailable("scope")
    if not req.intent.strip() or req.held_tier not in ("none", "concern"):
        return Unavailable("scope")
    reason = "no_match"
    questions: tuple[tuple[str, str], ...] = ()
    if candidate is not None:
        version, digest = candidate
        with req.reader() as reader:
            result = prepare(scope, version, digest, reader)
        if result.selected is not None:
            card = result.selected.snapshot.card
            blocks = check_blocks(result.selected, card.blocks)
            if blocks is None:
                return Unavailable("assembly")
            return Draft(
                "guidance",
                blocks,
                ((version, card.content_class),),
                scope.child,
                result.selected,
                req.context,
                False,
                result.reason,
            )
        reason, questions = result.reason, result.questions
        if result.reason not in (
            "held",
            "declined",
            "excluded",
            "age",
            "variant_unavailable",
            "concern",
        ):
            return Unavailable(result.reason)
    if req.general != "PLACEHOLDER_UNREVIEWED":
        return Unavailable("general_asset")
    general = Block("", "", "notice", req.general)
    return Draft(
        "fallback",
        (general,),
        (),
        scope.child,
        None,
        req.context,
        reason != "concern",
        reason,
        questions,
    )


async def _answer(request: AnswerRequest, candidate: tuple[str, bytes] | None) -> Outcome:
    """Use short scoped reads around D. T9 repeats recheck under its final locks."""
    try:
        _, reserve, _ = request.limits.window(Stage.VERIFY)
        available = request.budget.time_left() - reserve - request.limits.minimum_s
        if available <= 0:
            return Unavailable("output_check")
        async with asyncio.timeout(available):
            draft = await asyncio.to_thread(_draft, request, candidate)
        if isinstance(draft, Unavailable):
            return draft
        return await verify(request, draft)
    except TimeoutError:
        return Unavailable("deadline")
    except Exception:  # noqa: BLE001 - private port errors stay inside this boundary
        return Unavailable("dependency")


async def verify(request: AnswerRequest, draft: Draft, stage: Stage = Stage.VERIFY) -> Outcome:
    """Check every visible word, including the exact single optional step."""
    try:
        ids = frozenset(claim for b in draft.blocks for claim in b.claim_ids)
        lists = ClosedLists(
            tiers=request.lists.tiers,
            rule_ids=request.lists.rule_ids,
            trigger_codes=request.lists.trigger_codes,
            resolution_options=request.lists.resolution_options,
            claim_ids=ids,
            card_ids=frozenset(v for v, _ in draft.cards),
        )
        data = {
            "message": request.message,
            "held_tier": request.held_tier,
            "open_safety_question": request.open_safety_question,
            "safety_turns": list(request.safety_turns),
            "blocks": [
                {
                    "kind": b.kind,
                    "text": b.text,
                    "version": b.version,
                    "claim_ids": list(b.claim_ids),
                }
                for b in draft.blocks
            ],
        }
        if draft.offer is not None:
            data["question"] = draft.offer.display
        result = await assess(
            stage, request.client, request.budget, request.limits, data=data, lists=lists
        )
        if not isinstance(result, CallResult) or result.call != Call.D:
            return Unavailable("output_check")
        safety = result.outputs[Task.SAFETY_ASSESS]
        verdict = result.outputs[Task.VERIFY_REPLY]
        if not isinstance(safety, SafetyAssessment) or not isinstance(verdict, Verification):
            return Unavailable("invalid_output")
        try:
            route = request.route(safety, verdict, request.message)
        except Exception:  # noqa: BLE001 - preserve D's explicit context signal on router failure
            route = "unavailable"
        if route == "hit":
            return SafetyHandoff("hit", safety, verdict)
        if safety.needs_context or route == "needs_context":
            return SafetyHandoff("needs_context", safety, verdict)
        if route != "clear":
            return Unavailable("route_unavailable")
        if not verdict.passed or verdict.findings:
            return Unavailable("output_rejected")
        async with asyncio.timeout(request.budget.time_left() - request.limits.commit_s):
            return await asyncio.to_thread(_finish, request, draft)
    except TimeoutError:
        return Unavailable("deadline")
    except Exception:  # noqa: BLE001 - private port errors stay inside this boundary
        return Unavailable("dependency")


def _finish(request: AnswerRequest, draft: Draft) -> Outcome:
    """Each worker opens and closes its own read scope. T9 owns commit."""
    current = request.current_scope()
    if current != request.scope or not valid_scope(current):
        return Unavailable("context_changed")
    if draft.selection:
        with request.reader() as reader:
            status = recheck(draft.selection, current, reader)
        if status != "current":
            return Unavailable(status)
    if request.budget.time_left() <= request.limits.commit_s:
        return Unavailable("deadline")
    return draft
