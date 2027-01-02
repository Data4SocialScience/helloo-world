"""Inject app.talk.ports at composition time to return its exact release types."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from app.content.reads import read_card
from app.llm.budget import ReplyBudget
from app.records import FamilyTransaction
from app.talk.ports import Draft as TalkDraft
from app.talk.ports import Label

from .gate import recheck, report_card, valid_scope
from .ports import ContentChanged, Reader
from .service import AnswerRequest, Guidance, SafetyHandoff, Unavailable
from .types import Request, Selection

type Cards = tuple[tuple[str, int], ...]


@dataclass(frozen=True, repr=False)
class History:
    """Only for a previously delivered reply, from its scoped saved links.

    T9 binds the exact saved turn and version. Unknown is never a negative.
    A later message alone changes neither the linked facts nor the concern flag.
    """

    scope: Request
    version: str
    relevant_concern: bool | None
    relied_fact_changed: bool | None


@dataclass(frozen=True, repr=False)
class ReleaseState:
    scope: Request
    selection: Selection | None
    reader: Callable[[], AbstractContextManager[Reader]]
    history: History | None = None


@dataclass(frozen=True, kw_only=True, repr=False)
class GuidanceDraft(TalkDraft):
    """T9 reads these alongside the original selection, never as visible words."""

    reason: str
    questions: tuple[tuple[str, str], ...]


def saved_card_class(tx: FamilyTransaction, version: UUID) -> int:
    """T9 Checks.card_class. Zero means unavailable, never a releasable class."""
    found = read_card(tx, version)
    return found.content_class if found is not None else 0


def still_current(selection: Selection, current: Request, reader: Reader) -> bool:
    """Inside T9's commit, after context locks. Reader wraps that transaction."""
    return recheck(selection, current, reader) == "current"


@dataclass(frozen=True, repr=False)
class TalkGuidance:
    ports: Any
    engine: Guidance
    build: Callable[[Any, object, Any, ReplyBudget], AnswerRequest]
    resolve: Callable[[Any, Cards], ReleaseState]
    allow_placeholders: bool

    async def answer(self, turn: Any, understood: object, cleared: Any, budget: ReplyBudget) -> Any:
        p = self.ports
        if self.allow_placeholders is not True or cleared.turn != turn.message:
            return p.NoAnswer(code="scope")
        req = await asyncio.to_thread(self.build, turn, understood, cleared, budget)
        if (
            req.scope.family != str(turn.family.family_id)
            or req.message != turn.text
            or req.budget is not budget
            or req.held_tier != cleared.held_tier
            or (turn.child is not None and str(turn.child) != req.scope.child)
        ):
            return p.NoAnswer(code="scope")
        result = await self.engine.answer(req)
        if isinstance(result, Unavailable):
            return p.NoAnswer(code=result.code)
        if isinstance(result, SafetyHandoff):
            return p.Finding(turn=turn.message, value=result)
        blocks = tuple(
            p.Block(kind=b.kind, source=b.source, claim_ids=b.claim_ids, text=b.text)
            for b in result.blocks
        )
        step = None
        if result.offer is not None:
            try:
                prompt_version = UUID(result.offer.version)
            except ValueError:
                report_card("invalid_question", result.offer.version)
            else:
                step = p.Step(
                    purpose="fact",
                    text=result.offer.display,
                    prompt_id=uuid4(),
                    question_version=prompt_version,
                )
        draft = GuidanceDraft(
            reason=result.reason,
            questions=result.questions,
            kind=result.kind,
            blocks=blocks,
            cards=result.cards,
            child=result.child,
            selection=result.selection,
            context=result.context,
            gap=result.gap,
            step=step,
        )
        return p.Checked(turn=turn.message, draft=draft)

    async def label(self, cards: Cards, turn: Any) -> Label:
        if self.allow_placeholders is not True:
            raise ValueError("synthetic_only")
        if not cards:
            return "current"
        return await asyncio.to_thread(self._label, cards, turn)

    def _label(self, cards: Cards, turn: Any) -> Label:
        state = self.resolve(turn, cards)
        scope = state.scope
        if (
            scope.family != str(turn.family.family_id)
            or (turn.child is not None and str(turn.child) != scope.child)
            or len(cards) != 1
        ):
            return "no_longer_fits"
        version, content_class = cards[0]
        if content_class == 0:
            return "withdrawn"
        old = state.selection
        if old is not None and version != old.snapshot.card.version:
            return "no_longer_fits"
        # A saved immutable version is the lookup key. No cached snapshot is
        # required. T4 withholds replaced/withdrawn revisions from read_card.
        with state.reader() as reader:
            try:
                snapshot = reader.read(
                    scope, version, old.snapshot.card.variant if old else "general"
                )
            except ContentChanged:
                return "withdrawn"
            if snapshot is None or snapshot.request != scope:
                raise RuntimeError("label_unavailable")
            card = snapshot.card
            if (
                card.version != version
                or card.content_class != content_class
                or not card.servable
                or snapshot.today >= card.review_date
                or (old and old.snapshot.card != card)
            ):
                return "withdrawn"
            if state.history is not None:
                history = state.history
                if (
                    old is not None
                    or history.scope != scope
                    or scope.turn != str(turn.message)
                    or history.version != version
                    or history.relevant_concern is not False
                    or history.relied_fact_changed is not False
                    or any(e.scope != scope or e.concern is not False for e in snapshot.evidence)
                ):
                    return "no_longer_fits"
                return "current"
            # Never infer unchanged facts from a card still being eligible.
            if old is None or not valid_scope(scope):
                return "no_longer_fits"
            status = recheck(old, scope, reader)
        if status in ("unavailable", "dependency"):
            raise RuntimeError("label_unavailable")
        if status in ("content_changed", "unservable", "invalid_assembly"):
            return "withdrawn"
        return "current" if status == "current" else "no_longer_fits"

    def notice(self, label: str) -> Any:
        if self.allow_placeholders is not True or label not in (
            "current",
            "withdrawn",
            "being_reviewed",
            "did_not_help",
            "no_longer_fits",
            "superseded",
        ):
            raise ValueError("notice_unavailable")
        return self.ports.Block(
            kind="notice", source="bundle", claim_ids=(), text=f"[REVIEWER_COPY: {label.upper()}]"
        )
