"""Talk's safety port over T6's (`app.safety.port`). Nothing here decides
anything about safety: it passes Talk's values across and T6's back.

Guidance needs no adapter: `app.guidance.talk.TalkGuidance` is the port. What it
is built from (the child, the incident, the facts) waits for understanding.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from app.guidance.service import SafetyHandoff
from app.llm.budget import ReplyBudget
from app.safety import port as safety
from app.talk.ports import (
    Admitted,
    Assessment,
    Cleared,
    Finding,
    Mark,
    SafetyHelp,
    SavedHelp,
    Turn,
    Unassessed,
)
from app.talk.turn import TurnLimits


class NotAFinding(Exception):
    """Help is made only from safety's own finding. The caller shows the bundled
    urgent help."""


@dataclass(frozen=True)
class Safety:
    port: safety.Port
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
            return Cleared(turn.message, found.held_tier, lambda: found.consume(theirs, token))
        return Unassessed(found.reason)

    async def lane(self, turn: Turn, *, outage: bool) -> Finding | None:
        found = await self.port.lane(_theirs(turn, outage))
        return None if found is None else Finding(turn.message, found)

    def help(self, finding: Finding) -> SafetyHelp:
        if not isinstance(finding.value, safety.Finding):
            raise NotAFinding
        made = self.port.help(finding.value)
        return SafetyHelp(made.reply, made.delivered)

    def late(self, turn: Turn, admitted: Admitted, finding: Finding) -> Finding | Unassessed:
        theirs, token = _token(admitted)
        found = cast(SafetyHandoff, finding.value)
        made = self.port.handoff(theirs, token, found.route, found.assessment, found.verification)
        if isinstance(made, safety.Finding):
            return Finding(turn.message, made)
        return Unassessed(made.reason)

    def replay(self, turn: Turn, stored: SavedHelp) -> SafetyHelp:
        kept = safety.StoredHelp(turn.family.family_id, turn.message, stored.text)
        made = self.port.replay(_theirs(turn, turn.outage), kept)
        return SafetyHelp(made.reply, made.delivered)

    def current(self, admitted: Admitted) -> bool:
        return self.port.current(_token(admitted)[1])

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        return self.port.detected_since(family, gated)

    def latest_mark(self, family: UUID) -> Mark | None:
        """The family's latest detection, or None while history is unreadable."""
        return self.port.gates.observed_mark(family)


def _theirs(turn: Turn, outage: bool) -> safety.Turn:
    return safety.Turn(
        turn.family.family_id, turn.message, turn.text, outage, turn.held, turn.prior
    )


def _token(admitted: Admitted) -> tuple[safety.Turn, safety.Admitted]:
    return cast("tuple[safety.Turn, safety.Admitted]", admitted.token)
