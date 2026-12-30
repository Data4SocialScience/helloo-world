"""In-memory stand-ins for the ports of `app.talk`. Tests only; no production
code imports them, so a port that is not wired stays unavailable."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from app.llm.budget import ReplyBudget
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
    Label,
    Mark,
    NoAnswer,
    Opened,
    Opening,
    Turn,
)
from app.talk.turn import Ports

CANARY = "ZZ-CANARY-WORDS"
ADVICE = Block("action", "card", ("claim",), "PLACEHOLDER_UNREVIEWED")
NOTICE = Block("notice", "bundle", (), "PLACEHOLDER_UNREVIEWED")
DRAFT = Draft("guidance", (ADVICE,), (("version", 1),), "child", None, (), False)
HELP = object()
OPENED = Opened(uuid4(), uuid4(), 0)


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
        self.since = False
        self.labelled: Label = "current"
        self.cancelled = 0
        self.wait: asyncio.Event | None = None

    def ports(self) -> Ports:
        return Ports(safety=self, understanding=self, guidance=self, records=self)

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if name in self.broken:
            raise RuntimeError(CANARY)

    # safety
    async def admit(self, turn: Turn) -> Admitted | None:
        self._call("admit")
        return Admitted(turn.message, (1, 0), object()) if self.admits else None

    async def assess(self, turn: Turn) -> Assessment:
        self._call("assess")
        if self.wait is not None:
            await self.wait.wait()
        return self.assessment or Cleared(turn.message, "none")

    async def lane(self, turn: Turn) -> Finding | None:
        self._call("lane")
        return Finding(turn.message, "lane") if self.lane_finds else None

    async def help(self, finding: Finding) -> object:
        self._call("help")
        return HELP

    def current(self, admitted: Admitted) -> bool:
        self._call("current")
        return self.is_current

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        self._call("detected_since")
        return self.since

    # understanding
    def start(self, turn: Turn) -> World:
        self._call("start")
        return self

    async def finish(self, cleared: Cleared) -> object:
        self._call("finish")
        return "understood"

    def cancel(self) -> None:
        self.cancelled += 1

    # guidance
    async def answer(
        self, turn: Turn, understood: object, cleared: Cleared, budget: ReplyBudget
    ) -> Checked | Finding | NoAnswer:
        self._call("answer")
        if self.answering is None:
            return Checked(turn.message, DRAFT)
        return self.answering  # type: ignore[return-value]

    async def label(self, cards: tuple[tuple[str, int], ...], turn: Turn) -> Label:
        self._call("label")
        return self.labelled

    def notice(self, label: Label) -> Block:
        return NOTICE

    # records
    async def open(self, turn: Turn, admitted: Admitted) -> Opening:
        self._call("open")
        return self.opening

    async def commit(
        self,
        turn: Turn,
        opened: Opened,
        checked: Checked,
        understood: object,
        admitted: Admitted,
    ) -> Commitment:
        self._call("commit")
        return self.commitment or Committed(turn.message, uuid4(), opened.conversation_id, checked)

    async def release(self, turn: Turn, opened: Opened) -> None:
        self._call("release")

    async def mark_superseded(self, turn: Turn, reply_id: UUID) -> None:
        self._call("mark_superseded")
