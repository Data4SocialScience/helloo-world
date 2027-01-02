"""T8's `guidance.content.Understanding` over what the family's record holds.

One object answers for one child and one incident, and for no other.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.guidance.content import evidence_for
from app.guidance.types import Condition, Definition, Evidence, Request
from app.records import FamilyTransaction
from app.records.understanding import latest_words_at
from app.understanding.extraction import require_safety_definitions
from app.understanding.registry import Registry
from app.understanding.types import (
    CardConditionSpec,
    IncidentFactMemory,
    Known,
    Unclear,
)


class OtherScope(Exception):
    """Asked about another child or incident than the one this holds."""


@dataclass(frozen=True)
class RecordedFacts:
    memory: IncidentFactMemory = field(repr=False)
    child: UUID
    incident: UUID
    conversation: UUID
    registry: Registry = field(repr=False)

    @property
    def open_concerns(self) -> frozenset[str]:
        """Worries still open for this child and incident, whatever the wording asked."""
        found = set()
        for key, spec in self.registry.definitions.items():
            state = self.memory.state_for(
                child_id=self.child, incident_id=self.incident, fact_key=key
            )
            if (isinstance(state, Unclear) and state.concern_signal) or (
                isinstance(state, Known)
                and spec.safety_critical
                and spec.value_raises_concern(state.value)
            ):
                found.add(key)
        return frozenset(found)

    def latest_words_at(self, tx: FamilyTransaction, scope: Request) -> datetime:
        self._only(scope)
        return latest_words_at(tx, self.conversation)

    def state_for(
        self, scope: Request, definition: Definition, *, latest_words_at: datetime
    ) -> Evidence:
        self._only(scope)
        state = self.memory.state_for(
            child_id=self.child, incident_id=self.incident, fact_key=definition.key
        )
        return evidence_for(scope, definition, state, latest_words_at=latest_words_at)

    def require_safety_definitions(
        self, conditions: tuple[Condition, ...], definitions: Mapping[str, Definition]
    ) -> None:
        require_safety_definitions(
            tuple(
                CardConditionSpec(
                    c.kind,  # type: ignore[arg-type]
                    c.key,
                    c.operator,  # type: ignore[arg-type]
                    c.operand,
                    c.exclusion,
                    UUID(c.question),
                )
                for c in conditions
            ),
            self.registry.definitions,
        )

    def _only(self, scope: Request) -> None:
        if (scope.child, scope.incident) != (str(self.child), str(self.incident)):
            raise OtherScope
