"""T9 first path. One pinned candidate or a genuine gap, with mandatory call D."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.schemas import ClosedLists, SafetyAssessment, Verification
from app.llm.tasks import Call, Task
from app.safety.assessment import Limits, Stage, assess

from .checks import check_blocks
from .gate import prepare, recheck, valid_scope
from .ports import Reader
from .types import Block, Request, Selection


@dataclass(frozen=True, repr=False)
class AnswerRequest:
    scope: Request
    reader: Callable[[], AbstractContextManager[Reader]]
    candidate: tuple[str, bytes] | None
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


@dataclass(frozen=True, repr=False)
class Draft:
    kind: Literal["guidance", "fallback"]
    blocks: tuple[Block, ...]
    cards: tuple[tuple[str, int], ...]
    child: str
    selection: Selection | None
    context: tuple[tuple[str, int], ...]
    gap: bool


@dataclass(frozen=True, repr=False)
class SafetyHandoff:
    assessment: SafetyAssessment
    verification: Verification


@dataclass(frozen=True)
class Unavailable:
    code: str


type Outcome = Draft | SafetyHandoff | Unavailable


class FirstAnswer:
    """T9 may inject this implementation of Guidance during the synthetic path."""

    async def answer(self, request: AnswerRequest) -> Outcome:
        return await answer(request)


class Guidance(Protocol):
    async def answer(self, request: AnswerRequest) -> Outcome: ...


def _draft(req: AnswerRequest) -> Draft | Unavailable:
    scope = req.scope
    if not valid_scope(scope) or not scope.allow_placeholders:
        return Unavailable("scope")
    if req.candidate is not None:
        version, digest = req.candidate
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
            )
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
    return Draft("fallback", (general,), (), scope.child, None, req.context, req.candidate is None)


async def answer(request: AnswerRequest) -> Outcome:
    """Use short scoped reads around D. T9 repeats recheck under its final locks."""
    try:
        draft = _draft(request)
        if isinstance(draft, Unavailable):
            return draft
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
        result = await assess(
            Stage.VERIFY, request.client, request.budget, request.limits, data=data, lists=lists
        )
        if not isinstance(result, CallResult) or result.call != Call.D:
            return Unavailable("output_check")
        safety = result.outputs[Task.SAFETY_ASSESS]
        verdict = result.outputs[Task.VERIFY_REPLY]
        if not isinstance(safety, SafetyAssessment) or not isinstance(verdict, Verification):
            return Unavailable("invalid_output")
        route = request.route(safety, verdict, request.message)
        if route == "hit":
            return SafetyHandoff(safety, verdict)
        if route != "clear" or safety.needs_context or not verdict.passed or verdict.findings:
            return Unavailable("output_rejected")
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
    except Exception:  # noqa: BLE001 - private port errors stay inside this boundary
        return Unavailable("dependency")
