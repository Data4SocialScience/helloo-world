"""What joins Talk to the database and to guidance, from real records. The
parts that don't exist yet are arguments: what the parent means and what is
known about the child (understanding), and the one card an answer may come from.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, cast
from uuid import UUID

import psycopg

import app.talk.ports as ports
from app.children import coverage
from app.consent import Wording, item_version, period_text, refusal, storage_version
from app.content.reads import read_card
from app.core.config import Settings
from app.guidance.content import ContentReader, Understanding
from app.guidance.gate import prepare
from app.guidance.service import AnswerRequest
from app.guidance.service import Guidance as Engine
from app.guidance.talk import ReleaseState, TalkGuidance, still_current
from app.guidance.types import Request
from app.llm.budget import ReplyBudget
from app.records import (
    FamilyScope,
    FamilyTransaction,
    Role,
    children,
    consent,
    conversation_safety,
    family_transaction,
    replies,
)
from app.safety import port as safety
from app.talk.store import Checks, Store

type Connect = Callable[[], AbstractContextManager[psycopg.Connection[Any]]]


class Understood(Protocol):
    """What understanding says of one message."""

    intent: str
    incident: str


@dataclass(frozen=True)
class Facts:
    """The parts understanding (T7) will supply."""

    # What is known about the child, as guidance reads it.
    known: Understanding
    # The moments a message records.
    moments: Callable[[object], Sequence[replies.Moment]]


def _age_months(born_year: int, born_month: int, today_year: int, today_month: int) -> int:
    return (today_year - born_year) * 12 + today_month - born_month


def _bands(settings: Settings) -> tuple[bool, bool, bool]:
    return settings.band_5_8_enabled, settings.band_9_11_enabled, settings.band_12_15_enabled


@dataclass(frozen=True)
class Composition:
    connect: Connect
    settings: Settings
    wording: Wording
    facts: Facts
    port: safety.Port
    # Reviewed words for an answer no card fits.
    general: str
    statement_timeout_ms: int
    lock_timeout_ms: int

    # --- Records -----------------------------------------------------------

    def store(self) -> Store:
        return Store(
            self.connect,
            Checks(
                refusal=self._refusal,
                safety_version=conversation_safety.version,
                safety_unmoved=conversation_safety.unmoved,
                still_current=self._still_holds,
                moments=self.facts.moments,
                card_class=_card_class,
            ),
            self.settings.processing_lease_s,
            self.settings.retention_raw_text,
            self.statement_timeout_ms,
            self.lock_timeout_ms,
        )

    def _refusal(self, tx: FamilyTransaction) -> str | None:
        """Agreements and the saving choice, as the account routes judge them."""
        record = consent.read_consent(tx)
        choice = record.choice
        period = period_text(self.settings.retention_raw_text)
        return refusal(
            items_accepted=all(
                record.accepted_at(key, item_version(text)) is not None
                for key, text in self.wording.items.items()
            ),
            storage_on=None if choice is None else choice.storage_on,
            storage_wording_current=choice is not None
            and choice.wording_version == storage_version(self.wording, period),
            needs_storage=True,
        )

    # --- Guidance ----------------------------------------------------------

    def guidance(self, engine: Engine) -> ports.Guidance:
        # Placeholder cards only (T8): refused anywhere else.
        adapter = TalkGuidance(
            ports,
            engine,
            self._build,
            self._resolve,
            self.settings.allow_placeholders,
        )
        return cast(ports.Guidance, adapter)

    @contextmanager
    def _transaction(self, family: FamilyScope) -> Iterator[FamilyTransaction]:
        expires = datetime.now(UTC) + self.settings.retention_raw_text
        with self.connect() as conn, family_transaction(conn, Role.APP, family, expires) as tx:
            yield tx

    def _reader(self, tx: FamilyTransaction) -> ContentReader:
        return ContentReader(tx, self.facts.known, _bands(self.settings), frozenset())

    def _scope(
        self,
        tx: FamilyTransaction,
        family: str,
        child: UUID | None,
        incident: str,
        message: str,
    ) -> Request:
        """The child the answer is for: the one chosen, or the only one."""
        if child is None:
            found = children.list_children(tx, None, 2)
            if len(found) != 1:
                raise LookupError("no child is chosen")  # which child: understanding's
            record: children.Child | None = found[0][0]
        else:
            record = children.read_child(tx, child)
        if record is None:
            raise LookupError("no such child")
        today = children.family_today(tx)
        months = _age_months(record.birth_year, record.birth_month, today.year, today.month)
        band_5_8, band_9_11, band_12_15 = _bands(self.settings)
        covered = (
            coverage(months, band_5_8=band_5_8, band_9_11=band_9_11, band_12_15=band_12_15)
            == "covered"
        )
        return Request(
            family,
            str(record.id),
            incident,
            message,
            months,
            covered,
            covered,
            self.settings.allow_placeholders,
            record.version,
        )

    def _build(
        self, turn: ports.Turn, understood: object, cleared: ports.Cleared, budget: ReplyBudget
    ) -> AnswerRequest:
        meant = cast(Understood, understood)

        def scope() -> Request:
            with self._transaction(turn.family) as tx:
                return self._scope(
                    tx,
                    str(turn.family.family_id),
                    turn.child,
                    meant.incident,
                    str(turn.message),
                )

        @contextmanager
        def reader() -> Iterator[ContentReader]:
            with self._transaction(turn.family) as tx:
                yield self._reader(tx)

        return AnswerRequest(
            scope(),
            reader,
            meant.intent,
            turn.text,
            turn.prior,  # the same words safety was given, in the same order
            budget,
            self.port.limits,
            self.port.client,
            self.port.lists,
            lambda found, verdict, message: self.port.route(
                found, verdict, message, prior_parent_turns=turn.prior
            ),
            self.general,
            False,
            scope,
            held_tier=cleared.held_tier,
        )

    def _resolve(self, turn: ports.Turn, cards: tuple[tuple[str, int], ...]) -> ReleaseState:
        """For a saved answer. The selection made at the time isn't kept, so a
        card that can no longer be selected cannot be labelled, and reading
        shows a notice instead (T8 is changing this)."""

        @contextmanager
        def reader() -> Iterator[ContentReader]:
            with self._transaction(turn.family) as tx:
                yield self._reader(tx)

        version = cards[0][0]
        with self._transaction(turn.family) as tx:
            request = self._scope(
                tx,
                str(turn.family.family_id),
                turn.child,
                str(turn.message),
                str(turn.message),
            )
            card = read_card(tx, UUID(version))
            if card is None:
                raise LookupError("the card can no longer be read")
            selected = prepare(request, version, card.reviewed_hash, self._reader(tx)).selected
        if selected is None:
            raise LookupError("the card no longer fits")
        return ReleaseState(request, selected, reader)

    def _still_holds(self, tx: FamilyTransaction, checked: ports.Checked) -> bool:
        """Inside the commit: the card and the child's record still hold."""
        selection: Any = checked.draft.selection
        if selection is None:
            return True
        was: Request = selection.snapshot.request
        now = self._scope(tx, was.family, UUID(was.child), was.incident, was.turn)
        return still_current(selection, now, self._reader(tx))


def _card_class(tx: FamilyTransaction, version: UUID) -> int:
    found = read_card(tx, version)
    if found is None:
        raise LookupError("the card can no longer be read")
    return found.content_class
