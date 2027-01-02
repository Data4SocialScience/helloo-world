"""Unwired Talk boundary. Inject resident assets and event-scoped writers only."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from math import isfinite
from typing import Literal
from uuid import UUID

from app.core.log import log_event
from app.llm.budget import ReplyBudget
from app.llm.client import LLMClient
from app.llm.schemas import ClosedLists, SafetyAssessment, Verification
from app.llm.tasks import Call
from app.safety.assessment import Failure, Limits, Stage, assess
from app.safety.evidence import Turn as EvidenceTurn
from app.safety.evidence import compare
from app.safety.front import Front, Reply, Scope, Writer, prepare
from app.safety.queue import Queue
from app.safety.reader import Binding, Clear, Hit, NeedsContext, read
from app.safety.state import Admission, Families, Family, Mark, Snapshot, Tier


@dataclass(frozen=True)
class Admitted:
    turn: UUID
    mark: Mark
    token: Admission = field(repr=False)
    _binding: Binding = field(repr=False)
    _snapshot: Snapshot = field(repr=False)
    _source: Turn | None = field(default=None, repr=False)
    _attempt: asyncio.Event = field(default_factory=asyncio.Event, repr=False, compare=False)
    _output_hit: asyncio.Event = field(default_factory=asyncio.Event, repr=False, compare=False)


class Gates:
    """Seed before serving. None means durable history is still unavailable."""

    def __init__(self, boot: int, committed: Mapping[UUID, Mark] | None, queue: Queue):
        if boot <= 0:
            raise ValueError("invalid boot")
        self._boot = boot
        self._families = Families(boot)
        self._initial: dict[UUID, Mark] | None = None
        self._scoped: dict[UUID, Mark] = {}
        self._queued: dict[UUID, Mark] = {}
        self._bad: set[UUID] = set()
        for item in queue.ordered():
            mark = (item.boot, item.epoch)
            if mark != (0, 0) and self._valid(mark):
                self._queued[item.family] = max(self._queued.get(item.family, (0, 0)), mark)
            else:
                self._quarantine(item.family)
        queue.seed(self._families)
        if committed is not None:
            self.load(committed)

    def _valid(self, mark: Mark) -> bool:
        return (
            isinstance(mark, tuple)
            and len(mark) == 2
            and all(type(value) is int for value in mark)
            and (mark == (0, 0) or (0 < mark[0] < self._boot and mark[1] > 0))
        )

    def _quarantine(self, key: UUID) -> None:
        self._bad.add(key)
        log_event("safety_mark_invalid", "error")

    def load(self, committed: Mapping[UUID, Mark]) -> None:
        """Publish a complete startup snapshot once, on the service loop."""
        if self._initial is not None or self._scoped:
            raise RuntimeError("history already loaded")
        initial = self._queued.copy()
        for key, mark in committed.items():
            # Recovery may read a detection committed by this process during the outage.
            if (
                isinstance(mark, tuple)
                and len(mark) == 2
                and mark[0] == self._boot
                and type(mark[1]) is int
                and 0 < mark[1] <= self.family(key).observation().mark[1]
            ):
                continue
            if self._valid(mark):
                initial[key] = max(initial.get(key, (0, 0)), mark)
            else:
                self._quarantine(key)
        self._initial = initial

    def load_family(self, key: UUID, mark: Mark) -> None:
        """Publish a verified scoped read without assuming other families are empty."""
        if self._initial is not None or key in self._scoped:
            raise RuntimeError("history already loaded")
        if (
            isinstance(mark, tuple)
            and len(mark) == 2
            and type(mark[0]) is int
            and type(mark[1]) is int
            and mark[0] == self._boot
            and 0 < mark[1] <= self.family(key).observation().mark[1]
        ):
            mark = (0, 0)
        if not self._valid(mark):
            self._quarantine(key)
            return
        self._scoped[key] = max(self._queued.get(key, (0, 0)), mark)

    def history_known(self, key: UUID) -> bool:
        return (self._initial is not None or key in self._scoped) and key not in self._bad

    def observed_mark(self, key: UUID) -> Mark | None:
        token = self.family(key).observation()
        if token.mark[1]:
            return token.mark
        if not self.history_known(key):
            return self._queued.get(key) if key not in self._bad else None
        return self._latest(token)

    def family(self, key: UUID) -> Family:
        return self._families.get(key)

    def _latest(self, token: Admission) -> Mark:
        if self._initial is None:
            return token.mark if token.mark[1] else self._scoped[token.family]
        return token.mark if token.mark[1] else self._initial.get(token.family, (0, 0))

    def admit(
        self, key: UUID, message: UUID, wait_s: float, *, source: Turn | None = None
    ) -> Admitted | None:
        if not self.history_known(key):
            return None
        family = self.family(key)
        snapshot = family.snapshot()
        token = family.admit(wait_s)
        if token is None:
            return None
        return Admitted(
            message, self._latest(token), token, Binding(key, message, token.mark), snapshot, source
        )

    def current(self, admitted: Admitted) -> bool:
        token = admitted.token
        return (
            self.history_known(token.family)
            and admitted._binding == Binding(token.family, admitted.turn, token.mark)
            and admitted.mark == self._latest(token)
            and self.family(token.family).current(token)
        )

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        # A pending record or a future mark also prevents replay.
        if not self.history_known(family):
            return True
        token = self.family(family).admit(0)
        return token is None or self._latest(token) != gated


@dataclass(frozen=True)
class Turn:
    family: UUID
    message: UUID
    text: str = field(repr=False)
    outage: bool = False
    held_tier: Literal["none", "concern", "urgent", "emergency"] | None = None
    prior_parent_turns: tuple[str, ...] = field(default=(), repr=False)
    conversation: UUID | None = None
    observed: int | None = None


@dataclass(frozen=True)
class Cleared:
    turn: UUID
    _source: Turn = field(repr=False)
    _admission: Admitted = field(repr=False)
    _clear: Clear = field(repr=False)
    _gates: Gates = field(repr=False)

    held_tier: Literal["none", "concern"]
    _used: asyncio.Event = field(default_factory=asyncio.Event, repr=False, compare=False)

    def consume(self, turn: Turn, admitted: Admitted) -> bool:
        """Single release on the admitting event loop."""
        if self._used.is_set() or not self.matches(turn, admitted):
            return False
        self._used.set()
        return True

    def matches(self, turn: Turn, admitted: Admitted) -> bool:
        return (
            self.turn == turn.message
            and self._source == turn
            and self._admission is admitted
            and self._clear.matches(admitted._binding, Call.A)
            and self._gates.current(admitted)
        )


@dataclass(frozen=True)
class Unassessed:
    reason: str


@dataclass(frozen=True)
class SafetyHelp:
    reply: Reply = field(repr=False)
    delivered: Callable[[], None] = field(repr=False)


@dataclass(frozen=True)
class Finding:
    turn: UUID
    _help: SafetyHelp = field(repr=False)


@dataclass(frozen=True)
class StoredHelp:
    """Already authorised by the scoped records reader. No cached contact data."""

    family: UUID
    message: UUID
    text: str = field(repr=False)


@dataclass(frozen=True)
class Port:
    gates: Gates
    front: Front
    client: LLMClient
    lists: ClosedLists
    limits: Limits
    quiet: str
    tiers: Mapping[str, Tier]
    append: Writer
    persist: Writer
    context_prompt: str

    def __post_init__(self) -> None:
        if (
            self.limits.lane_s <= self.limits.minimum_s
            or any(tier not in ("concern", "urgent", "emergency") for tier in self.tiers.values())
            or not self.context_prompt.strip()
            or not self.quiet
            or set(self.tiers) | {self.quiet} != self.lists.tiers
            or self.quiet in self.tiers
        ):
            raise ValueError("incomplete tier mapping")

    async def admit(self, turn: Turn, wait_s: float) -> Admitted | None:
        if not isfinite(wait_s) or wait_s < 0:
            raise ValueError("invalid admission wait")
        if not self.gates.history_known(turn.family):
            return None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_s
        while True:
            admitted = self.gates.admit(turn.family, turn.message, 0, source=turn)
            if admitted:
                return admitted
            left = deadline - loop.time()
            if left <= 0:
                return None
            # Never occupy a worker needed by a safety write.
            await asyncio.sleep(min(left, 0.01))

    def current(self, admitted: Admitted) -> bool:
        return self.gates.current(admitted)

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        return self.gates.detected_since(family, gated)

    async def lane(self, turn: Turn) -> Finding | None:
        # Independent of the ordinary budget, storage, pending work and slot.
        result = await self._check(turn, None, ReplyBudget(self.limits.lane_s))
        if isinstance(result, Unassessed):
            result = self._failed_check(turn, result.reason)
        return result if isinstance(result, Finding) else None

    async def assess(
        self, turn: Turn, admitted: Admitted, budget: ReplyBudget
    ) -> Finding | Cleared | Unassessed:
        if (
            admitted._source != turn
            or admitted.turn != turn.message
            or admitted.token.family != turn.family
            or admitted._attempt.is_set()
        ):
            return Unassessed("stale")
        admitted._attempt.set()
        cap, reserve, _ = self.limits.window(Stage.INPUT)
        available = min(cap, budget.time_left() - reserve)
        short = available < self.limits.lane_s
        if available < self.limits.minimum_s:
            # The ordinary deadline cannot cancel the independent safety lane.
            result: Finding | Cleared | Unassessed = Unassessed("incomplete")
        else:
            result = await self._check(turn, admitted, budget)
        if short and isinstance(result, Unassessed) and result.reason == "incomplete":
            result = await self._check(
                turn, admitted, ReplyBudget(self.limits.lane_s), lane_only=True
            )
        if isinstance(result, Unassessed):
            return self._failed_check(turn, result.reason)
        return result

    async def _check(
        self, turn: Turn, admitted: Admitted | None, budget: ReplyBudget, *, lane_only: bool = False
    ) -> Finding | Cleared | Unassessed:
        if turn.held_tier is None:
            log_event("safety_held_tier_unknown", "warning")
        stage = Stage.LANE if admitted is None or lane_only else Stage.INPUT
        snapshot = admitted._snapshot if admitted else self.gates.family(turn.family).snapshot()
        try:
            result = await assess(
                stage,
                self.client,
                budget,
                self.limits,
                data={
                    "message": turn.text,
                    "context_status": "unavailable",
                    "held_tier": turn.held_tier,
                },
                lists=self.lists,
            )
        except Exception:  # noqa: BLE001 — no provider details cross this boundary
            log_event("safety_assessment_failed", "error")
            return Unassessed("unavailable")
        if result is Failure.INPUT:
            return Unassessed("incomplete")
        decision = read(result, quiet=self.quiet, binding=admitted._binding if admitted else None)
        if isinstance(decision, Hit):
            return self._hit(turn, decision, snapshot)
        if isinstance(decision, NeedsContext):
            return self._support(turn, self.context_prompt)
        if lane_only:
            return Unassessed("budget")
        if isinstance(decision, Clear) and admitted and self.current(admitted):
            if turn.held_tier in ("urgent", "emergency"):
                return self._support(turn, self.front.help_text)
            if turn.held_tier not in ("none", "concern"):
                return self._support(turn, self.context_prompt)
            return Cleared(turn.message, turn, admitted, decision, self.gates, turn.held_tier)
        return Unassessed("unavailable")

    def _failed_check(self, turn: Turn, reason: str) -> Finding | Unassessed:
        if turn.held_tier in ("urgent", "emergency"):
            return self._support(turn, self.front.help_text)
        return Unassessed(reason)

    def _support(self, turn: Turn, text: str) -> Finding:
        mark = self.gates.observed_mark(turn.family)
        return Finding(turn.message, SafetyHelp(Reply(200, text, "safety", mark), lambda: None))

    def route(
        self,
        assessment: SafetyAssessment,
        verdict: Verification,
        message: str,
        *,
        prior_parent_turns: tuple[str, ...] = (),
    ) -> Literal["clear", "hit", "needs_context", "unavailable"]:
        """T8 callback. Check each parent finding independently against whole words."""
        if assessment.tier not in self.lists.tiers:
            return "unavailable"
        if assessment.tier != self.quiet and not verdict.passed:
            turns = [
                EvidenceTurn(i, "parent", text)
                for i, text in enumerate((message, *prior_parent_turns))
            ]
            for finding in verdict.findings:
                if finding.basis == "parent_information" and finding.span:
                    if any(
                        match.exact and match.aligned and match.whole
                        for match in compare(finding.span, turns)
                    ):
                        return "hit"
        if assessment.needs_context:
            return "needs_context"
        if (
            assessment.tier != self.quiet
            or assessment.rule_ids
            or assessment.triggers
            or assessment.resolution is not None
            or not verdict.passed
            or verdict.findings
        ):
            return "unavailable"
        return "clear"

    def handoff(
        self,
        turn: Turn,
        admitted: Admitted,
        route: str,
        assessment: SafetyAssessment,
        verdict: Verification,
    ) -> Finding | Unassessed:
        """Recheck T8's paired result against the original turn, including stale hits."""
        if (
            admitted._source != turn
            or admitted.turn != turn.message
            or admitted.token.family != turn.family
        ):
            return Unassessed("stale")
        decision = self.route(
            assessment, verdict, turn.text, prior_parent_turns=turn.prior_parent_turns
        )
        if decision == "hit" and route == "hit":
            if admitted._output_hit.is_set():
                return Unassessed("duplicate")
            admitted._output_hit.set()
            return self._hit(turn, Hit(assessment), admitted._snapshot)
        if decision == "needs_context" and route == "needs_context":
            return self._support(turn, self.context_prompt)
        return Unassessed("output_rejected")

    def replay(self, turn: Turn, stored: StoredHelp) -> SafetyHelp:
        """Replay the authorised saved block without interpreting it as a new hit."""
        mark = self.gates.observed_mark(turn.family)
        if (
            stored.family != turn.family
            or stored.message != turn.message
            or not stored.text.strip()
            or mark is None
            or not self.gates.history_known(turn.family)
        ):
            raise ValueError("invalid stored help")
        return SafetyHelp(
            Reply(200, stored.text, "safety", mark, save_status="saved"), lambda: None
        )

    def _hit(self, turn: Turn, hit: Hit, snapshot: Snapshot) -> Finding:
        assessment = hit._assessment
        family = self.gates.family(turn.family)
        codes = tuple(assessment.rule_ids)
        detection = family.detect(
            self.tiers[assessment.tier],
            codes,
            admitted=snapshot,
            message=turn.message,
            conversation=turn.conversation,
            observed=turn.observed,
            triggers=tuple((t.code, t.affected, t.currency) for t in assessment.triggers),
        )
        valid = (
            1 <= len(turn.text) <= 4000
            and "\x00" not in turn.text
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in turn.text)
        )
        reply, delivered, _ = prepare(
            self.front,
            Scope(family, outage=turn.outage),
            detection,
            valid,
            self.append,
            self.persist,
        )
        return Finding(turn.message, SafetyHelp(reply, delivered.set))

    def help(self, finding: Finding) -> SafetyHelp:
        """Already prepared and recording. Repeated access cannot duplicate writes."""
        return finding._help
