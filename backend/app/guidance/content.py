"""Short-lived adapter for a single T4 general variant in a family transaction."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from app.content import eligibility, reads
from app.records import FamilyTransaction, Role
from app.understanding.extraction import UndefinedSafetyFact
from app.understanding.types import Declined, FactOrigin, FactState, Known, Unclear

from .ports import (
    CardUnreadable,
    ConflictingBinding,
    ContentChanged,
    InvalidRegistry,
    MissingDisclosure,
    MissingGeneralCaution,
    ReaderFailure,
)
from .types import Assessment, Block, Card, Condition, Definition, Evidence, Fact, Request, Snapshot


class Understanding(Protocol):
    @property
    def open_concerns(self) -> frozenset[str]:
        """Unresolved T7 fact keys for this child and incident across all revisions."""
        ...

    def latest_words_at(self, tx: FamilyTransaction, scope: Request) -> datetime:
        """Read max received_at for the current conversation in tx, across all statuses."""
        ...

    def state_for(
        self, scope: Request, definition: Definition, *, latest_words_at: datetime
    ) -> Evidence: ...
    def require_safety_definitions(
        self, conditions: tuple[Condition, ...], definitions: Mapping[str, Definition]
    ) -> None: ...


def assembly(candidate: reads.CardCandidate, conditions: tuple[Condition, ...]) -> Card:
    version = str(candidate.version_id)
    general = [claim for claim in candidate.claims if claim.variant == "general"]
    claims = {claim.number: str(claim.claim_id) for claim in general}
    blocks = tuple(Block(version, str(c.claim_id), c.kind, c.wording) for c in general)
    cautions = {
        claim.number for claim in general if claim.locked and claim.kind in ("caution", "exclusion")
    }
    if any(
        c.caution_claim is not None and c.caution_claim not in cautions
        for c in candidate.conditions
    ):
        raise MissingGeneralCaution
    required = tuple(
        claims[c.caution_claim] for c in candidate.conditions if c.caution_claim is not None
    )
    if candidate.content_class == 3:
        if not candidate.disclosure:
            raise MissingDisclosure
        blocks += (Block(version, "disclosure", "disclosure", candidate.disclosure),)
    return Card(
        version,
        candidate.reviewed_hash,
        candidate.age_min_months,
        candidate.age_max_months,
        candidate.review_date,
        True,
        False,
        conditions,
        blocks,
        required,
        candidate.content_class,
    )


@dataclass(repr=False)
class ContentReader:
    tx: FamilyTransaction
    understanding: Understanding
    bands: eligibility.Bands
    exclusions: frozenset[str]

    def read(self, scope: Request, version: str, variant: str) -> Snapshot | None:
        if self.tx.role is not Role.APP or str(self.tx.scope.family_id) != scope.family:
            raise ReaderFailure
        if variant != "general":
            raise CardUnreadable
        candidate = reads.read_card(self.tx, UUID(version))
        if candidate is None:
            raise ContentChanged
        bindings = []
        definitions: dict[str, Definition] = {}
        for c in candidate.conditions:
            question = reads.read_question(self.tx, c.question_version_id, c.fact_version_id)
            if question is None:
                raise InvalidRegistry
            key = question.fact.key
            revision = str(c.fact_version_id)
            q = str(c.question_version_id)
            previous = definitions.get(key)
            if previous and (previous.revision, previous.question_version_id) != (revision, q):
                raise ConflictingBinding
            definitions[key] = Definition(
                key, revision, q, c.kind == "safety_critical" or bool(previous and previous.safety)
            )
            bindings.append(
                Condition(key, revision, q, c.kind, c.operator, c.value, c.exclusion, c.value_type)
            )
        evidence = []
        concerns = self.understanding.open_concerns
        if not isinstance(concerns, frozenset):
            raise ReaderFailure
        if definitions:
            latest = self.understanding.latest_words_at(self.tx, scope)
            if not isinstance(latest, datetime) or latest.utcoffset() is None:
                raise ReaderFailure
        for definition in definitions.values():
            item = self.understanding.state_for(scope, definition, latest_words_at=latest)
            value = tuple(item.value) if isinstance(item.value, list) else item.value
            evidence.append(
                Evidence(
                    item.scope,
                    item.revision,
                    item.question,
                    value,
                    item.origin,
                    item.standing,
                    True if definition.key in concerns else item.concern,
                )
            )
        return Snapshot(
            scope,
            assembly(candidate, tuple(bindings)),
            tuple(definitions.values()),
            tuple(evidence),
            False,
            datetime.now(UTC).date(),
        )

    def require_safety_definitions(
        self, conditions: tuple[Condition, ...], definitions: Mapping[str, Definition]
    ) -> None:
        try:
            self.understanding.require_safety_definitions(conditions, definitions)
        except UndefinedSafetyFact as error:
            raise InvalidRegistry from error

    def assess(self, state: Snapshot, facts: Mapping[str, Fact]) -> Assessment:
        by_id = {UUID(d.revision): d.key for d in state.definitions}
        inputs = {
            revision: eligibility.FactInput(
                value=facts[key].value, answered=facts[key].answered, concern=facts[key].concern
            )
            for revision, key in by_id.items()
        }
        # T4 owns the shared lock, fresh read and family-wide exclusion query.
        verdict = eligibility.recheck(
            self.tx,
            UUID(state.card.version),
            state.card.digest,
            inputs,
            age_months=state.request.age_months,
            bands=self.bands,
            active_exclusions=self.exclusions,
        )
        if verdict.reason == "unavailable":
            raise ContentChanged
        return Assessment(
            verdict.status,
            verdict.variants,
            tuple((by_id[f], str(q)) for q, f in verdict.questions),
        )


def evidence_for(
    scope: Request, definition: Definition, state: FactState, *, latest_words_at: datetime
) -> Evidence:
    """Map a scoped T7 state_for result using the current database watermark."""
    question = UUID(definition.question_version_id)
    origin = "unknown"
    standing = False
    value = None
    concern = isinstance(state, Unclear) and state.concern_signal
    if isinstance(state, Known):
        value = state.value
        origin = {FactOrigin.PROMPTED_TEXT: "reviewed_phrase", FactOrigin.PROMPTED_TAP: "tap"}.get(
            state.origin, "volunteered"
        )
        standing = (
            state.is_answered_question
            and not state.requires_confirmation
            and not state.prompt_declined
            and state.question_version_id == question
            and state.stands_to is not None
            and latest_words_at.utcoffset() is not None
            and latest_words_at <= state.stands_to
        )
    elif isinstance(state, Declined) and state.question_version_id == question:
        origin = "declined"
    return Evidence(scope, definition.revision, str(question), value, origin, standing, concern)
