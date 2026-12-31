"""Synthetic slice B. No database transaction spans a model call."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite

from app.llm.client import CallResult
from app.llm.schemas import CardRanking, ClosedLists, Composition
from app.llm.tasks import Call, Task
from app.safety.assessment import Stage

from .catalogue import Question, Scene
from .checks import check_blocks
from .gaps import count_gap
from .gate import prepare, valid_scope
from .retrieval import Candidate, shortlist
from .service import AnswerRequest, Draft, Outcome, Unavailable, verify
from .types import Block, Request


class SearchUnavailable(Exception):
    """Only a catalogue outage. Never downgrade a failed safety/context read."""


@dataclass(frozen=True, repr=False)
class Pool:
    scene: Scene
    candidates: list[Candidate]
    held: list[tuple[str, str]]


def _draft(
    req: AnswerRequest, winner: Candidate | None, offer: Question | None, reason: str
) -> Draft | Unavailable:
    if offer and not all(
        v.strip() for v in (offer.fact, offer.version, offer.text, offer.purpose, *offer.options)
    ):
        return Unavailable("registry")
    if winner is None:
        if req.general != "PLACEHOLDER_UNREVIEWED":
            return Unavailable("general_asset")
        blocks = (
            Block("", "", "notice", req.general),
            Block("", "", "notice", "[REVIEWER_COPY: GENERAL_LIMITATION]"),
        )
        return Draft(
            "fallback",
            blocks,
            (),
            req.scope.child,
            None,
            req.context,
            reason in ("held", "no_match"),
            reason,
            offer=offer,
        )
    selected = winner.selection
    card = selected.snapshot.card
    checked = check_blocks(selected, card.blocks)
    if checked is None:
        return Unavailable("assembly")
    return Draft(
        "guidance",
        checked,
        ((card.version, card.content_class),),
        req.scope.child,
        selected,
        req.context,
        False,
        "eligible",
        offer=offer,
    )


@dataclass(frozen=True, repr=False)
class Chooser:
    read: Callable[[Request], Scene]
    limit: int = 10
    event_codes: frozenset[str] = frozenset()

    def _pool(self, req: AnswerRequest) -> Pool | Unavailable:
        scene = self.read(req.scope)
        if (
            scene.scope != req.scope
            or not scene.span.strip()
            or scene.span not in req.message
            or not isinstance(scene.history, tuple)
            or self.limit < 1
        ):
            return Unavailable("context_changed")
        candidates = []
        held = []
        seen = set()
        with req.reader() as reader:
            for entry in scene.entries:
                if not scene.permits(entry, req.intent):
                    continue
                identity = (entry.version, entry.variant)
                if identity in seen:
                    return Unavailable("duplicate_entry")
                seen.add(identity)
                result = prepare(req.scope, entry.version, entry.digest, reader, entry.variant)
                if result.selected:
                    candidates.append(Candidate(entry, result.selected))
                elif result.reason == "held":
                    if scene.event and entry.event == scene.event and len(result.questions) == 1:
                        held.append(result.questions[0])
                elif result.reason not in (
                    "age",
                    "excluded",
                    "unservable",
                    "declined",
                    "variant_unavailable",
                ):
                    return Unavailable(result.reason)
        return Pool(scene, shortlist(scene, candidates, self.limit), held)

    async def _rank(
        self, req: AnswerRequest, pool: Pool, seconds: float
    ) -> Candidate | Unavailable | None:
        handles = {f"c{i}": c for i, c in enumerate(pool.candidates)}
        cards = [
            dict(
                id=k,
                title=c.entry.title,
                event=c.entry.event,
                variant=c.entry.variant,
                claims=[
                    dict(id=b.claim, text=b.text, kind=b.kind)
                    for b in c.selection.snapshot.card.blocks
                ],
            )
            for k, c in handles.items()
        ]
        lists = ClosedLists(
            card_ids=frozenset(handles),
            claim_ids=frozenset(
                claim
                for c in handles.values()
                for b in c.selection.snapshot.card.blocks
                for claim in b.claim_ids
            ),
        )
        result = await req.client.run(
            Call.C,
            data=dict(
                message=pool.scene.span, event=pool.scene.event, intent=req.intent, cards=cards
            ),
            lists=lists,
            budget=req.budget,
            time_limit_s=seconds,
            min_retry_s=req.limits.retry_s,
        )
        if not isinstance(result, CallResult) or result.call != Call.C:
            return Unavailable("ranking")
        ranking = result.outputs[Task.RANK_CARDS]
        if not isinstance(ranking, CardRanking) or not isinstance(
            result.outputs[Task.COMPOSE_REPLY], Composition
        ):
            return Unavailable("ranking")
        # No model wording or proposed question is used.
        return handles[ranking.order[0]] if ranking.order else None

    async def answer(self, request: AnswerRequest) -> Outcome:
        req = request
        if (
            not valid_scope(req.scope)
            or not req.scope.allow_placeholders
            or not req.intent.strip()
            or req.held_tier not in ("none", "concern")
        ):
            return Unavailable("scope")
        limits = req.limits
        reserve = limits.verify_s + limits.replacement_s + limits.commit_s
        try:
            left = req.budget.time_left() - reserve
            if not isfinite(left) or left <= 0:
                return Unavailable("ranking")
            try:
                async with asyncio.timeout(left):
                    pool = await asyncio.to_thread(self._pool, req)
            except SearchUnavailable:
                general = _draft(req, None, None, "search_unavailable")
                return general if isinstance(general, Unavailable) else await verify(req, general)
            if isinstance(pool, Unavailable):
                return pool
            winner = None
            if pool.candidates:
                seconds = req.budget.time_left() - reserve
                if seconds < limits.minimum_s:
                    return Unavailable("ranking")
                try:
                    async with asyncio.timeout(seconds):
                        ranked = await self._rank(req, pool, seconds)
                except Exception:  # noqa: BLE001 - no transport detail or local fallback
                    return Unavailable("ranking")
                if isinstance(ranked, Unavailable):
                    return ranked
                winner = ranked
            try:
                offer = pool.scene.clarification(pool.held) if pool.held or winner is None else None
            except ValueError:
                return Unavailable("registry")
            draft = _draft(req, winner, offer, "held" if pool.held else "no_match")
            if isinstance(draft, Unavailable):
                return draft
            outcome = await verify(req, draft)
            if outcome == Unavailable("content_changed") and winner is not None:
                replacement = _draft(req, None, None, "withdrawn")
                if isinstance(replacement, Unavailable):
                    return replacement
                return await verify(req, replacement, Stage.REPLACEMENT)
            if isinstance(outcome, Draft):
                async with asyncio.timeout(req.budget.time_left() - limits.commit_s):
                    fresh = await asyncio.to_thread(self._pool, req)
                if fresh != pool:
                    return Unavailable("context_changed")
                if req.budget.time_left() <= limits.commit_s:
                    return Unavailable("deadline")
                if outcome.gap:
                    count_gap(pool.scene.event, req.scope.age_months, req.intent, self.event_codes)
            return outcome
        except TimeoutError:
            return Unavailable("deadline")
        except Exception:  # noqa: BLE001 - private reader and registry errors
            return Unavailable("dependency")
