"""Talk's safety port over T6's (`app.safety.port`). Nothing here decides
anything about safety: it passes Talk's values across and T6's back.

Guidance needs no adapter: `app.guidance.talk.TalkGuidance` is the port. What it
is built from (the child, the incident, the facts) waits for understanding.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from app.llm.budget import ReplyBudget
from app.safety import port as safety
from app.talk.ports import (
    Admitted,
    Assessment,
    Cleared,
    Finding,
    Mark,
    SafetyHelp,
    Turn,
    Unassessed,
)
from app.talk.turn import TurnLimits


class NoDoorIntoHelp(Exception):
    """Safety cannot yet make help from this. The caller shows the bundled urgent help."""


type Held = Callable[[UUID], Literal["none", "concern"]]


@dataclass(frozen=True)
class Safety:
    port: safety.Port
    # Whether a concern is still held for the family. No default: an answer must
    # never pass as if none were held because nobody supplied this.
    held: Held
    # Talk must wait at least as long as safety's own check may take.
    limits: TurnLimits

    def __post_init__(self) -> None:
        if self.limits.lane_s < self.port.limits.lane_s:
            raise ValueError("Talk would give up before the safety check does")

    async def admit(self, turn: Turn, wait_s: float) -> Admitted | None:
        theirs = _theirs(turn, turn.outage)
        admitted = await self.port.admit(theirs, wait_s)
        return (
            None if admitted is None else Admitted(turn.message, admitted.mark, (theirs, admitted))
        )

    async def assess(self, turn: Turn, admitted: Admitted, budget: ReplyBudget) -> Assessment:
        theirs, token = _token(admitted)
        found = await self.port.assess(theirs, token, budget)
        if isinstance(found, safety.Finding):
            return Finding(turn.message, found)
        if isinstance(found, safety.Cleared):
            held = self.held(turn.family.family_id)
            return Cleared(turn.message, held, lambda: found.consume(theirs, token))
        return Unassessed(found.reason)

    async def lane(self, turn: Turn, *, outage: bool) -> Finding | None:
        found = await self.port.lane(_theirs(turn, outage))
        return None if found is None else Finding(turn.message, found)

    def help(self, finding: Finding) -> SafetyHelp:
        # A concern found by the check of the finished answer has no door into
        # T6's help yet, so nothing is recorded for it.
        if not isinstance(finding.value, safety.Finding):
            raise NoDoorIntoHelp
        made = self.port.help(finding.value)
        return SafetyHelp(made.reply, made.delivered)

    def replay(self, stored: object) -> SafetyHelp:
        raise NoDoorIntoHelp  # T6 is adding the saved reply shown again

    def current(self, admitted: Admitted) -> bool:
        return self.port.current(_token(admitted)[1])

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        return self.port.detected_since(family, gated)

    def latest_mark(self, family: UUID) -> Mark | None:
        """The family's latest detection, or None while history is unreadable."""
        return self.port.gates.observed_mark(family)


def _theirs(turn: Turn, outage: bool) -> safety.Turn:
    return safety.Turn(turn.family.family_id, turn.message, turn.text, outage)


def _token(admitted: Admitted) -> tuple[safety.Turn, safety.Admitted]:
    return cast("tuple[safety.Turn, safety.Admitted]", admitted.token)
