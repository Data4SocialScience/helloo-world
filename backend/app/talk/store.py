"""The records port against the database: admission of a message (SR-17 A7
and A8), the one commit (F02-S12) and reads for a retry. Each call is one
family-scoped transaction. Checks another module owns arrive as functions and
run inside that transaction."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg

from app.auth import family as family_of
from app.records import (
    FamilyScope,
    FamilyTransaction,
    Role,
    conversation_safety,
    family_transaction,
    messages,
    replies,
    slots,
)
from app.records import consent as consent_records
from app.talk.ports import (
    Admitted,
    Block,
    Busy,
    Changed,
    Checked,
    Commitment,
    Committed,
    Context,
    Gone,
    History,
    Kind,
    LeaseLost,
    Opened,
    Opening,
    Past,
    Paused,
    Removed,
    Reused,
    SafetyMoved,
    SavedHelp,
    Stored,
    StoredSafety,
    Turn,
)
from app.talk.turn import BUSY_RETRY_S


@dataclass(frozen=True)
class Checks:
    """What other modules decide inside T9's transactions."""

    # Consent and saving (T3 wording and agreements): a refusal reason, or None.
    refusal: Callable[[FamilyTransaction], str | None]
    # Safety (T6): the conversation's state version now, and whether it is still
    # the one read, holding it until commit (SR-09 G5).
    safety_version: Callable[[FamilyTransaction, UUID], int]
    safety_unmoved: Callable[[FamilyTransaction, UUID, int], bool]
    # Guidance (T8): the cards and records the draft rests on still hold, under
    # the content locks (SR-09 G1, G4).
    still_current: Callable[[FamilyTransaction, Checked], bool]
    # Understanding (T7): the moments this message records.
    moments: Callable[[object], Sequence[replies.Moment]]
    # Content: each card version's class, for showing a saved answer again.
    card_class: Callable[[FamilyTransaction, UUID], int]


@dataclass(frozen=True)
class Store:
    """`lease_s` is P_PROCESSING_LEASE_S, which start-up checks against the
    reply deadline and the commit budget (SR-24). The two database limits end
    a statement or a lock wait that would outlast its request."""

    connect: Callable[[], AbstractContextManager[psycopg.Connection[Any]]]
    checks: Checks
    lease_s: float
    retention: timedelta
    statement_timeout_ms: int
    lock_timeout_ms: int

    def __post_init__(self) -> None:
        if self.statement_timeout_ms <= 0 or self.lock_timeout_ms <= 0:
            raise ValueError("invalid database limit")

    async def open(self, turn: Turn, admitted: Admitted) -> Opening:
        return await asyncio.to_thread(self._open, turn)

    async def commit(
        self,
        turn: Turn,
        opened: Opened,
        checked: Checked,
        understood: object,
        admitted: Admitted,
    ) -> Commitment:
        return await asyncio.to_thread(self._commit, turn, opened, checked, understood, admitted)

    async def family(self, subject: UUID) -> FamilyScope | None:
        return await asyncio.to_thread(self._family, subject)

    def _family(self, subject: UUID) -> FamilyScope | None:
        with self.connect() as conn:
            return family_of.scope_for(conn, subject)

    async def context(
        self, family: FamilyScope, conversation: UUID | None, message: UUID | None, limit: int
    ) -> Context:
        return await asyncio.to_thread(
            self._in, family, lambda tx: self._context(tx, conversation, message, limit)
        )

    def _context(
        self,
        tx: FamilyTransaction,
        conversation: UUID | None,
        message: UUID | None,
        limit: int,
    ) -> Context:
        choice = consent_records.read_consent(tx).choice
        saving = None if choice is None else (choice.storage_on, choice.version)
        if conversation is None:
            return Context(saving, None)
        prior = () if message is None else messages.prior(tx, conversation, message, limit)
        return Context(saving, conversation_safety.held(tx, conversation), prior)

    async def history(self, family: FamilyScope, limit: int) -> History:
        return await asyncio.to_thread(self._history, family, limit)

    def _history(self, family: FamilyScope, limit: int) -> History:
        def work(tx: FamilyTransaction) -> History:
            if messages.deletion_requested(tx):
                return History(None, ())
            reason = self.checks.refusal(tx)
            if reason is None and messages.current_consent(tx) is None:
                reason = "storage_off"
            if reason is not None:
                return History(None, (), cast(Any, reason))
            conversation, sent = messages.latest(tx, limit)
            busy = slots.answering(tx)
            turns = tuple(
                self._past(tx, cast(UUID, conversation), m, busy == m.client_message_id)
                for m in sent
            )
            return History(conversation, turns)

        return self._in(family, work)

    def _past(
        self, tx: FamilyTransaction, conversation: UUID, sent: messages.Sent, busy: bool
    ) -> Past:
        seen = (sent.client_message_id, sent.received_at, sent.text)
        reply = replies.read(tx, sent.id)
        if reply is None:
            return Past(*seen, answering=busy)
        answered = partial(
            Past, *seen, answering=False, reply_id=reply.id, delivered_at=reply.delivered
        )
        if reply.kind == "safety":
            return answered(helped=True, help=tuple(part.text for part in reply.parts))
        if reply.gated is None or not reply.parts:
            return answered()  # expired words: the message stays, its answer is gone
        try:
            answer = self._stored(tx, sent.client_message_id, conversation, reply)
        except LookupError:
            # Shown as a notice that the advice cannot be shown, never silently.
            without = replies.Reply(
                reply.id, reply.kind, reply.parts, (), reply.child, reply.gated, reply.superseded
            )
            shown = self._stored(tx, sent.client_message_id, conversation, without)
            return answered(answer=shown, unreadable=True)
        return answered(answer=answer)

    def _stored(
        self,
        tx: FamilyTransaction,
        message: UUID,
        conversation: UUID,
        reply: replies.Reply,
    ) -> Stored:
        return Stored(
            message,
            reply.id,
            conversation,
            cast(Kind, reply.kind),
            tuple(Block(p.kind, p.source, p.claim_ids, p.text) for p in reply.parts),
            tuple((str(card), self.checks.card_class(tx, card)) for card in reply.cards),
            None if reply.child is None else str(reply.child),
            cast("tuple[int, int]", reply.gated),
            reply.superseded,
        )  # a saved question's step is derived when questions are served

    async def record_help(
        self,
        family: FamilyScope,
        message: UUID,
        text: str,
        conversation: UUID,
        *,
        new: bool,
        words: str,
        mark: tuple[int, int],
    ) -> bool:
        """Saves the words of help beside the parent's message, once. The
        message is added if it was never saved (a word-rule hit). False when
        nothing may or can be written: saving is off, the message or its
        conversation is not this family's, or it was deleted."""
        return await asyncio.to_thread(
            self._in,
            family,
            lambda tx: self._help(tx, message, text, conversation, new, words, mark),
        )

    def _help(
        self,
        tx: FamilyTransaction,
        message: UUID,
        text: str,
        conversation: UUID,
        new: bool,
        words: str,
        mark: tuple[int, int],
    ) -> bool:
        if messages.deletion_requested(tx) or messages.deleted(tx, message):
            return False
        consent = messages.current_consent(tx)
        if consent is None:
            return False
        expires = datetime.now(UTC) + self.retention
        found = messages.find(tx, message, lock=True)
        if found is None:
            if new:
                messages.add_conversation(tx, conversation)
            elif not messages.conversation_is_open(tx, conversation):
                return False  # never the latest one instead
            saved = messages.add(
                tx,
                conversation=conversation,
                client_message_id=message,
                text=text,
                consent=consent,
                safety_version=conversation_safety.version(tx, conversation),
                lease=uuid4(),
                expires_at=expires,
            )
        else:
            if found.text_hash != messages.text_hash(text):
                return False  # the id was used for other words
            if replies.read(tx, found.id) is not None:
                return True  # one message, one reply
            saved = found.id
        replies.add(
            tx,
            message=saved,
            kind="safety",
            parts=[replies.Part("safety", "locked", (), words)],
            cards=(),
            child=None,
            context=(),
            gated=mark,
            expires_at=expires,
        )
        return True

    async def release(self, turn: Turn, opened: Opened) -> None:
        await asyncio.to_thread(self._in_family, turn, lambda tx: slots.release(tx, opened.lease))

    async def mark_superseded(self, turn: Turn, reply_id: UUID) -> None:
        await asyncio.to_thread(
            self._in_family, turn, lambda tx: replies.mark_superseded(tx, reply_id)
        )

    async def mark_delivered(self, turn: Turn, reply_id: UUID) -> None:
        await asyncio.to_thread(
            self._in_family, turn, lambda tx: replies.mark_delivered(tx, reply_id)
        )

    def _in_family[T](self, turn: Turn, work: Callable[[FamilyTransaction], T]) -> T:
        return self._in(turn.family, work)

    def _in[T](self, family: FamilyScope, work: Callable[[FamilyTransaction], T]) -> T:
        expires = datetime.now(UTC) + self.retention
        with self.connect() as conn:
            conn.execute(
                "SELECT set_config('statement_timeout', %s, false),"
                " set_config('lock_timeout', %s, false)",
                (str(self.statement_timeout_ms), str(self.lock_timeout_ms)),
            )
            with family_transaction(conn, Role.APP, family, expires) as tx:
                return work(tx)

    def _open(self, turn: Turn) -> Opening:
        return self._in_family(turn, lambda tx: self._admit(tx, turn))

    def _admit(self, tx: FamilyTransaction, turn: Turn) -> Opening:
        if messages.deletion_requested(tx):
            return Gone()
        reason = self.checks.refusal(tx)
        if reason is not None:
            return Paused(cast(Any, reason))
        consent = messages.current_consent(tx)
        if consent is None:
            return Paused("storage_off")
        found = messages.find(tx, turn.message)
        if found is not None:
            answered = self._answered(tx, turn, found)
            if answered is not None:
                return answered
        elif messages.deleted(tx, turn.message):
            return Gone()
        elif turn.conversation is not None and not messages.conversation_is_open(
            tx, turn.conversation
        ):
            return Gone()
        conversation = found.conversation if found else turn.conversation or uuid4()
        taken = slots.take(tx, conversation, turn.message, self.lease_s)
        if isinstance(taken, slots.Held):
            return Busy(taken.client_message_id == turn.message, BUSY_RETRY_S)
        # The first request may have finished while this one waited for the slot.
        latest = messages.find(tx, turn.message)
        if found is None and latest is not None:
            slots.release(tx, taken.lease)
            return self._answered(tx, turn, latest) or Busy(True, BUSY_RETRY_S)
        if found is not None:
            answered = self._answered(tx, turn, found)
            if answered is not None:
                slots.release(tx, taken.lease)
                return answered
        if found is None and turn.conversation is None:
            messages.add_conversation(tx, conversation)
        version = self.checks.safety_version(tx, conversation)
        if found is None:
            messages.add(
                tx,
                conversation=conversation,
                client_message_id=turn.message,
                text=turn.text,
                consent=consent,
                safety_version=version,
                lease=taken.lease,
                expires_at=datetime.now(UTC) + self.retention,
            )
        return Opened(conversation, taken.lease, version)

    def _answered(
        self, tx: FamilyTransaction, turn: Turn, found: messages.Message
    ) -> Opening | None:
        """What a message seen before gets without processing it again."""
        if found.text_hash is None:
            return Gone()  # its words expired, so it cannot be compared
        if found.text_hash != messages.text_hash(turn.text):
            return Reused()
        reply = replies.read(tx, found.id)
        if reply is None:
            return None  # never answered: process it (again)
        if reply.kind == "safety":
            if not reply.parts:
                return Gone()  # its words expired
            text = "\n".join(part.text for part in reply.parts)
            return StoredSafety(SavedHelp(reply.id, found.conversation, text))
        if reply.gated is None or not reply.parts:
            return Gone()
        return self._stored(tx, turn.message, found.conversation, reply)

    def _commit(
        self,
        turn: Turn,
        opened: Opened,
        checked: Checked,
        understood: object,
        admitted: Admitted,
    ) -> Commitment:
        def work(tx: FamilyTransaction) -> Commitment:
            # The lock order of SR-09: slot, conversation, message, records, content.
            if not slots.fence(tx, opened.lease):
                return LeaseLost()
            if not self.checks.safety_unmoved(tx, opened.conversation_id, opened.safety_version):
                return SafetyMoved()
            message = messages.find(tx, turn.message, lock=True)
            if message is None or messages.deletion_requested(tx):
                return Removed()
            if not self.checks.still_current(tx, checked):
                return Changed()
            draft = checked.draft
            if turn.child is not None and draft.child not in (None, str(turn.child)):
                return Changed()
            child = None if draft.child is None else UUID(draft.child)
            reply = replies.add(
                tx,
                message=message.id,
                kind=draft.kind,
                parts=[replies.Part(b.kind, b.source, b.claim_ids, b.text) for b in draft.blocks],
                cards=[UUID(version) for version, _ in draft.cards],
                child=child,
                context=[(UUID(record), version) for record, version in draft.context],
                gated=admitted.mark,
                expires_at=datetime.now(UTC) + self.retention,
            )
            if child is not None:
                for moment in self.checks.moments(understood):
                    replies.add_moment(tx, message.id, child, moment)
            slots.release(tx, opened.lease)
            return Committed(turn.message, reply, opened.conversation_id, checked)

        try:
            return self._in_family(turn, work)
        except replies.Stale:
            return Changed()  # the transaction rolled back
