"""Saved replies, their blocks and what they rest on (schema.md `reply`,
`reply_block`, `block_claim`, `reply_context`), and the moment a message
records. Wording is written only here, inside the caller's family scope."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from app.records import FamilyTransaction

# Answer part -> stored block type, for every part a checked answer can hold. A
# card's words to say are stored as a script and its reason as an explanation,
# which is also how each is shown (`app.talk.wire`), so a parent reads the same
# after reopening. Anything else is refused, never stored as something else.
_STORED = {
    "acknowledgement": "acknowledgement",
    "explanation": "explanation",
    "wording": "script",
    "script": "script",
    "action": "action",
    "caution": "caution",
    "rationale": "explanation",
    "question": "question",
    "safety": "safety",
    "exclusion": "exclusion",
    "uncertainty": "uncertainty",
    "disclosure": "disclosure",
    "notice": "notice",
}
_READ = {"script": "wording"}


class Unstorable(Exception):
    """The reply holds a part this schema cannot store."""


class Stale(Exception):
    """A record the reply was written from has changed since (SR-09 G4)."""


@dataclass(frozen=True)
class Part:
    kind: str
    source: str
    claim_ids: tuple[str, ...]
    text: str = field(repr=False)


@dataclass(frozen=True)
class Moment:
    entry_type: str
    source_label: str
    prompted: bool


@dataclass(frozen=True)
class Reply:
    id: UUID
    kind: str
    parts: tuple[Part, ...]
    cards: tuple[UUID, ...]
    child: UUID | None
    gated: tuple[int, int] | None
    superseded: bool
    # When the answer is known to have reached a device.
    delivered: datetime | None = None


def add(
    tx: FamilyTransaction,
    *,
    message: UUID,
    kind: str,
    parts: Sequence[Part],
    cards: Sequence[UUID],
    child: UUID | None,
    context: Sequence[tuple[UUID, int]],
    gated: tuple[int, int],
    expires_at: datetime,
) -> UUID:
    if any(part.kind not in _STORED for part in parts):
        raise Unstorable
    family = tx.scope.family_id
    reply = uuid4()
    tx.execute(
        "INSERT INTO family.reply (family_id, id, message, kind, save_status, expires_at,"
        " superseded_by_safety, gated_boot, gated_epoch, version)"
        " VALUES (%s, %s, %s, %s, 'saved', %s, false, %s, %s, 1)",
        (family, reply, message, kind, expires_at, *gated),
    )
    _depends(tx, reply, message, _version(tx, message))
    rests_on = dict(context)
    for record, version in rests_on.items():
        if _version(tx, record) != version:
            raise Stale
    if child is not None and child not in rests_on:
        rests_on[child] = _version(tx, child)
    for record, version in rests_on.items():
        _depends(tx, reply, record, version)
        tx.execute(
            "INSERT INTO family.reply_context (family_id, reply, record, version)"
            " VALUES (%s, %s, %s, %s)",
            (family, reply, record, version),
        )
    for card in cards:
        tx.execute(
            "INSERT INTO family.reply_card (family_id, reply, card_version) VALUES (%s, %s, %s)",
            (family, reply, card),
        )
    for position, part in enumerate(parts):
        tx.execute(
            "INSERT INTO family.reply_block (family_id, reply, position, block_type, source,"
            " wording) VALUES (%s, %s, %s, %s, %s, %s)",
            (family, reply, position, _STORED[part.kind], part.source, part.text),
        )
        for claim in part.claim_ids:
            # Cards are never combined (D21): the one card owns every claim.
            if len(cards) != 1:
                raise Unstorable
            tx.execute(
                "INSERT INTO family.block_claim (family_id, reply, position, card_version,"
                " claim) VALUES (%s, %s, %s, %s, %s)",
                (family, reply, position, cards[0], UUID(claim)),
            )
    return reply


def add_moment(tx: FamilyTransaction, message: UUID, child: UUID, moment: Moment) -> None:
    family = tx.scope.family_id
    key = uuid4()
    added = tx.execute(
        "INSERT INTO family.moment (family_id, id, message, reporter, source_label,"
        " reported_at, prompted, entry_type, version)"
        " SELECT %s, %s, %s, id, %s, now(), %s, %s, 1 FROM family.caregiver",
        (family, key, message, moment.source_label, moment.prompted, moment.entry_type),
    )
    if added.rowcount != 1:
        raise LookupError("the family has no single caregiver")
    tx.execute(
        "INSERT INTO family.moment_participant (family_id, moment, child, role)"
        " VALUES (%s, %s, %s, 'subject')",
        (family, key, child),
    )
    _depends(tx, key, message, _version(tx, message))


def read(tx: FamilyTransaction, message: UUID) -> Reply | None:
    """The message's reply, or None. Expired words read back as no parts."""
    row = tx.execute(
        "SELECT id, kind, gated_boot, gated_epoch, superseded_by_safety, delivery_confirmed_at"
        " FROM family.reply WHERE message = %s",
        (message,),
    ).fetchone()
    if row is None:
        return None
    reply, kind, boot, epoch, superseded, delivered = row
    claims: dict[int, list[str]] = {}
    for position, claim in tx.execute(
        "SELECT position, claim FROM family.block_claim WHERE reply = %s ORDER BY position, claim",
        (reply,),
    ).fetchall():
        claims.setdefault(position, []).append(str(claim))
    rows = tx.execute(
        "SELECT position, block_type, source, wording FROM family.reply_block"
        " WHERE reply = %s ORDER BY position",
        (reply,),
    ).fetchall()
    parts = (
        ()
        if any(wording is None for *_, wording in rows)
        else tuple(
            Part(_READ.get(block, block), source, tuple(claims.get(position, ())), wording)
            for position, block, source, wording in rows
        )
    )
    cards = tx.execute(
        "SELECT card_version FROM family.reply_card WHERE reply = %s ORDER BY card_version",
        (reply,),
    ).fetchall()
    # The moment names whom the message was about. Without one, only a single
    # child among what the reply rests on says so.
    subject = tx.execute(
        "SELECT p.child FROM family.moment m JOIN family.moment_participant p"
        " ON p.family_id = m.family_id AND p.moment = m.id"
        " WHERE m.message = %s AND p.role = 'subject'",
        (message,),
    ).fetchall()
    if not subject:
        subject = tx.execute(
            "SELECT c.id FROM family.reply_context x JOIN family.child c ON c.id = x.record"
            " WHERE x.reply = %s",
            (reply,),
        ).fetchall()
    return Reply(
        reply,
        kind,
        parts,
        tuple(card for (card,) in cards),
        subject[0][0] if len(subject) == 1 else None,
        None if boot is None else (boot, epoch),
        superseded,
        delivered,
    )


def mark_superseded(tx: FamilyTransaction, reply: UUID) -> None:
    tx.execute(
        "UPDATE family.reply SET superseded_by_safety = true, version = version + 1"
        " WHERE id = %s AND NOT superseded_by_safety",
        (reply,),
    )


def mark_delivered(tx: FamilyTransaction, reply: UUID) -> None:
    """The answer was written to a device (DR-25). Only the first time counts."""
    tx.execute(
        "UPDATE family.reply SET delivery_confirmed_at = now(), version = version + 1"
        " WHERE id = %s AND delivery_confirmed_at IS NULL",
        (reply,),
    )


def _version(tx: FamilyTransaction, record: UUID) -> int:
    row = tx.execute(
        "SELECT current_version FROM family.record WHERE id = %s", (record,)
    ).fetchone()
    if row is None:
        raise LookupError("no such record in this family")
    return int(row[0])


def _depends(tx: FamilyTransaction, derived: UUID, source: UUID, version: int) -> None:
    tx.execute(
        "INSERT INTO family.dependency (family_id, derived, source, source_version)"
        " VALUES (%s, %s, %s, %s)",
        (tx.scope.family_id, derived, source, version),
    )
