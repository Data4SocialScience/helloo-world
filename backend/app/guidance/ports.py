"""Standing requires a prompted tap or reviewed whole reply for this question,
same family, child and incident, without confirmation pending, with stands_to
covering the latest database words. Volunteered and profile values can exclude
but never open a safety card. Unclear with a concern signal blocks all revisions.
"""

from collections.abc import Mapping
from typing import Protocol

from .types import Assessment, Condition, Definition, Fact, Request, Snapshot


class Reader(Protocol):
    """Transaction-scoped adapter. Use ReaderFailure for family or unknown failures.
    Only CardUnreadable means an isolated card fault.

    Read current T4 published material and scoped T7 state_for results together.
    servable requires all SR-11/18 metadata, rights, dependency and hold checks.
    The adapter must assemble every required claim, specifying required_cautions and content_class,
    from the pinned revision.
    """

    def read(self, scope: Request, version: str, variant: str) -> Snapshot | None: ...

    def require_safety_definitions(
        self, conditions: tuple[Condition, ...], definitions: Mapping[str, Definition]
    ) -> None:
        """Call T7 with the full published registry. Translate rejection to InvalidRegistry."""
        ...

    def assess(self, state: Snapshot, facts: Mapping[str, Fact]) -> Assessment:
        """Apply T4 predicates and T7 condition outcomes. Either veto wins."""
        ...


class InvalidRegistry(Exception):
    pass


class CardUnreadable(Exception):
    """Confirmed content-only failure. Never use for family data."""


class ReaderFailure(Exception):
    pass


class ContentChanged(Exception):
    pass


class ConflictingBinding(Exception):
    pass


class MissingDisclosure(Exception):
    pass


class MissingGeneralCaution(Exception):
    pass
