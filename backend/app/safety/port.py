"""Unwired Talk boundary. Inject resident assets and event-scoped writers only."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from uuid import UUID

from app.core.log import log_event
from app.llm.budget import ReplyBudget
from app.llm.client import LLMClient
from app.llm.schemas import ClosedLists
from app.llm.tasks import Call
from app.safety.assessment import Limits, Stage, assess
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


class Gates:
    """Create once, before admission, from a complete durable high-water read."""

    def __init__(self, boot: int, committed: Mapping[UUID, Mark], queue: Queue):
        self._families = Families(boot)
        self._initial = dict(committed)
        for item in queue.ordered():
            self._initial[item.family] = max(
                self._initial.get(item.family, (0, 0)), (item.boot, item.epoch)
            )
        if boot <= 0 or any(
            mark != (0, 0) and not (0 < mark[0] < boot and mark[1] > 0)
            for mark in self._initial.values()
        ):
            raise ValueError("invalid detection order")
        queue.seed(self._families)

    def family(self, key: UUID) -> Family:
        return self._families.get(key)

    def _latest(self, token: Admission) -> Mark:
        return token.mark if token.mark[1] else self._initial.get(token.family, (0, 0))

    def admit(self, key: UUID, message: UUID, wait_s: float) -> Admitted | None:
        family = self.family(key)
        snapshot = family.snapshot()
        token = family.admit(wait_s)
        if token is None:
            return None
        return Admitted(
            message, self._latest(token), token, Binding(key, message, token.mark), snapshot
        )

    def current(self, admitted: Admitted) -> bool:
        token = admitted.token
        return (
            admitted._binding == Binding(token.family, admitted.turn, token.mark)
            and admitted.mark == self._latest(token)
            and self.family(token.family).current(token)
        )

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        # A pending record or a future mark also prevents replay.
        token = self.family(family).admit(0)
        return token is None or self._latest(token) != gated


@dataclass(frozen=True)
class Turn:
    family: UUID
    message: UUID
    text: str = field(repr=False)
    outage: bool = False


@dataclass(frozen=True)
class Cleared:
    turn: UUID
    _source: Turn = field(repr=False)
    _admission: Admitted = field(repr=False)
    _clear: Clear = field(repr=False)
    _gates: Gates = field(repr=False)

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
            not self.context_prompt.strip()
            or not self.quiet
            or set(self.tiers) | {self.quiet} != self.lists.tiers
            or self.quiet in self.tiers
        ):
            raise ValueError("incomplete tier mapping")

    async def admit(self, turn: Turn, wait_s: float) -> Admitted | None:
        admitted = await asyncio.to_thread(self.gates.admit, turn.family, turn.message, wait_s)
        return replace(admitted, _source=turn) if admitted else None

    def current(self, admitted: Admitted) -> bool:
        return self.gates.current(admitted)

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        return self.gates.detected_since(family, gated)

    async def lane(self, turn: Turn) -> Finding | None:
        # Independent of the ordinary budget, storage, pending work and slot.
        result = await self._check(turn, None, ReplyBudget(self.limits.lane_s))
        return result if isinstance(result, Finding) else None

    async def assess(
        self, turn: Turn, admitted: Admitted, budget: ReplyBudget
    ) -> Finding | Cleared | Unassessed:
        if (
            admitted._source != turn
            or admitted.turn != turn.message
            or admitted.token.family != turn.family
            or not self.current(admitted)
        ):
            return Unassessed("stale")
        return await self._check(turn, admitted, budget)

    async def _check(
        self, turn: Turn, admitted: Admitted | None, budget: ReplyBudget
    ) -> Finding | Cleared | Unassessed:
        stage = Stage.LANE if admitted is None else Stage.INPUT
        snapshot = admitted._snapshot if admitted else self.gates.family(turn.family).snapshot()
        try:
            result = await assess(
                stage,
                self.client,
                budget,
                self.limits,
                data={"message": turn.text, "context_status": "unavailable"},
                lists=self.lists,
            )
        except Exception:  # noqa: BLE001 — no provider details cross this boundary
            log_event("safety_assessment_failed", "error")
            return Unassessed("unavailable")
        decision = read(result, quiet=self.quiet, binding=admitted._binding if admitted else None)
        if isinstance(decision, Hit):
            return self._hit(turn, decision, snapshot)
        if isinstance(decision, NeedsContext):
            # A missing-context prompt is not a detection and cannot grant clearance.
            token = self.gates.family(turn.family).admit(0)
            if token is None:
                return Unassessed("pending")
            return Finding(
                turn.message,
                SafetyHelp(
                    Reply(200, self.context_prompt, "safety", self.gates._latest(token)),
                    lambda: None,
                ),
            )
        if isinstance(decision, Clear) and admitted and self.current(admitted):
            return Cleared(turn.message, turn, admitted, decision, self.gates)
        return Unassessed("unavailable")

    def _hit(self, turn: Turn, hit: Hit, snapshot: Snapshot) -> Finding:
        assessment = hit._assessment
        family = self.gates.family(turn.family)
        codes = tuple(assessment.rule_ids) + tuple(t.code for t in assessment.triggers)
        detection = family.detect(self.tiers[assessment.tier], codes, admitted=snapshot)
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
