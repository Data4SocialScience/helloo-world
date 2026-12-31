"""Inject app.talk.ports at composition time to return its exact release types."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from app.llm.budget import ReplyBudget

from .gate import recheck
from .ports import Reader
from .service import AnswerRequest, Guidance, SafetyHandoff, Unavailable
from .types import Request, Selection

type Cards = tuple[tuple[str, int], ...]


@dataclass(frozen=True, repr=False)
class ReleaseState:
    scope: Request
    selection: Selection
    reader: Callable[[], AbstractContextManager[Reader]]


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
            step = p.Step(
                purpose="fact",
                text=result.offer.display,
                prompt_id=uuid4(),
                question_version=UUID(result.offer.version),
            )
        draft = p.Draft(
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

    async def label(self, cards: Cards, turn: Any) -> str:
        if self.allow_placeholders is not True:
            raise ValueError("synthetic_only")
        if not cards:
            return "current"
        return await asyncio.to_thread(self._label, cards, turn)

    def _label(self, cards: Cards, turn: Any) -> str:
        state = self.resolve(turn, cards)
        card = state.selection.snapshot.card
        if (
            cards != ((card.version, card.content_class),)
            or state.scope.family != str(turn.family.family_id)
            or (turn.child is not None and str(turn.child) != state.scope.child)
        ):
            return "no_longer_fits"
        with state.reader() as reader:
            status = recheck(state.selection, state.scope, reader)
        if status == "unavailable":
            raise RuntimeError("label_unavailable")
        if status == "content_changed":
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
