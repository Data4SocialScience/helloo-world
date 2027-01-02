"""In-memory stand-ins for the ports of `app.talk`. Tests only; no production
code imports them, so a port that is not wired stays unavailable."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from app.llm.budget import ReplyBudget
from app.records import FamilyScope
from app.talk.ports import (
    Admitted,
    Assessment,
    Block,
    Checked,
    Cleared,
    Commitment,
    Committed,
    Draft,
    Finding,
    History,
    Label,
    Mark,
    NoAnswer,
    Opened,
    Opening,
    SafetyHelp,
    SavedHelp,
    Turn,
    Unassessed,
)
from app.talk.turn import Ports, TurnLimits

CANARY = "ZZ-CANARY-WORDS"
ADVICE = Block("action", "card", ("claim",), "PLACEHOLDER_UNREVIEWED")
NOTICE = Block("notice", "bundle", (), "PLACEHOLDER_UNREVIEWED")
DRAFT = Draft("guidance", (ADVICE,), (("version", 1),), "child", None, (), False)
HELP = object()
OPENED = Opened(uuid4(), uuid4(), 0)
LIMITS = TurnLimits(admit_s=0.2, open_s=0.2, lane_s=0.2, commit_s=0.2, margin_s=0.05)


class World:
    """Every port in one object. Set an attribute to change what a port does;
    name a method in `broken` to make it raise with the parent's words."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.broken: set[str] = set()
        self.admits = True
        self.opening: Opening = OPENED
        self.assessment: Assessment | None = None
        self.lane_finds = False
        self.answering: object = None
        self.commitment: Commitment | None = None
        self.is_current = True
        self.mark: Mark = (0, 0)
        self.labelled: Label = "current"
        self.cancelled = 0
        self.hangs: set[str] = set()
        self.wait: asyncio.Event | None = None
        self.given: dict[str, object] = {}
        self.delivered = 0
        self.since = False
        self.used = 0
        self.consumable = True
        self.late_result: Unassessed | None = None
        self.past = History(None, ())
        self.latest: Mark | None = (0, 0)
        self.confirmed: list[UUID] = []

    def ports(self) -> Ports:
        return Ports(safety=self, understanding=self, guidance=self, records=self)

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if name in self.broken:
            raise RuntimeError(CANARY)

    async def _step(self, name: str) -> None:
        self._call(name)
        if name in self.hangs:
            await asyncio.Event().wait()

    def cleared(self, turn: UUID) -> Cleared:
        return Cleared(turn, "none", self._consume)

    def _consume(self) -> bool:
        self.used += 1
        return self.consumable and self.used == 1

    # safety
    async def admit(self, turn: Turn, wait_s: float) -> Admitted | None:
        await self._step("admit")
        return Admitted(turn.message, self.mark, object()) if self.admits else None

    async def assess(self, turn: Turn, admitted: Admitted, budget: ReplyBudget) -> Assessment:
        await self._step("assess")
        self.given["assess"] = (admitted, budget)
        if self.wait is not None:
            await self.wait.wait()
        return self.assessment or self.cleared(turn.message)

    async def lane(self, turn: Turn, *, outage: bool) -> Finding | None:
        await self._step("lane")
        self.given["outage"] = outage
        return Finding(turn.message, "lane") if self.lane_finds else None

    def help(self, finding: Finding) -> SafetyHelp:
        self._call("help")
        return SafetyHelp(HELP, self._delivered)

    def replay(self, turn: Turn, stored: SavedHelp) -> SafetyHelp:
        self._call("replay")
        self.given["replay"] = stored
        return SafetyHelp(HELP, self._delivered)

    def late(self, turn: Turn, admitted: Admitted, finding: Finding) -> Finding | Unassessed:
        self._call("late")
        return self.late_result or finding

    def _delivered(self) -> None:
        self._call("help_delivered")
        self.delivered += 1

    def current(self, admitted: Admitted) -> bool:
        self._call("current")
        return self.is_current

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        self._call("detected_since")
        return self.since

    def latest_mark(self, family: UUID) -> Mark | None:
        return self.latest

    async def history(self, family: FamilyScope, limit: int) -> History:
        await self._step("history")
        return self.past

    # understanding
    def start(self, turn: Turn) -> World:
        self._call("start")
        return self

    async def finish(self, cleared: Cleared) -> object:
        await self._step("finish")
        return "understood"

    def cancel(self) -> None:
        self.cancelled += 1

    # guidance
    async def answer(
        self, turn: Turn, understood: object, cleared: Cleared, budget: ReplyBudget
    ) -> Checked | Finding | NoAnswer:
        await self._step("answer")
        if self.answering is None:
            return Checked(turn.message, DRAFT)
        return self.answering  # type: ignore[return-value]

    async def label(self, cards: tuple[tuple[str, int], ...], turn: Turn) -> Label:
        await self._step("label")
        self.given["label"] = cards
        return self.labelled

    def notice(self, label: Label) -> Block:
        return NOTICE

    # records
    async def open(self, turn: Turn, admitted: Admitted) -> Opening:
        await self._step("open")
        return self.opening

    async def commit(
        self,
        turn: Turn,
        opened: Opened,
        checked: Checked,
        understood: object,
        admitted: Admitted,
    ) -> Commitment:
        await self._step("commit")
        return self.commitment or Committed(turn.message, uuid4(), opened.conversation_id, checked)

    async def release(self, turn: Turn, opened: Opened) -> None:
        await self._step("release")

    async def mark_superseded(self, turn: Turn, reply_id: UUID) -> None:
        await self._step("mark_superseded")

    async def mark_delivered(self, turn: Turn, reply_id: UUID) -> None:
        await self._step("mark_delivered")
        self.given["delivered"] = reply_id
        self.confirmed.append(reply_id)
