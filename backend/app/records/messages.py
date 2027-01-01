"""A parent's messages and the conversation they belong to (schema.md
`conversation`, `message`). The database itself refuses a message without
current consent to saving, or in a closed conversation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from app.records import FamilyTransaction

_FIND = "SELECT id, conversation, text_hash FROM family.message WHERE client_message_id = %s"
_LOCKED = _FIND + " FOR UPDATE"


@dataclass(frozen=True)
class Message:
    id: UUID
    conversation: UUID
    text_hash: bytes | None  # None once the words expired


def text_hash(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def find(tx: FamilyTransaction, client_message_id: UUID, *, lock: bool = False) -> Message | None:
    row = tx.execute(_LOCKED if lock else _FIND, (client_message_id,)).fetchone()
    return (
        None if row is None else Message(row[0], row[1], None if row[2] is None else bytes(row[2]))
    )


@dataclass(frozen=True)
class Sent:
    """One message as the conversation shows it."""

    id: UUID
    client_message_id: UUID
    received_at: datetime
    text: str | None = field(repr=False)  # None once the words expired


def latest(tx: FamilyTransaction, limit: int) -> tuple[UUID | None, tuple[Sent, ...]]:
    """The family's latest conversation and its last `limit` messages, oldest
    first, or none."""
    row = tx.execute(
        "SELECT conversation FROM family.message ORDER BY received_at DESC, id LIMIT 1"
    ).fetchone()
    if row is None:
        return None, ()
    rows = tx.execute(
        "SELECT id, client_message_id, received_at, text FROM family.message"
        " WHERE conversation = %s ORDER BY received_at DESC, id LIMIT %s",
        (row[0], limit),
    ).fetchall()
    return row[0], tuple(Sent(*found) for found in reversed(rows))


def prior(
    tx: FamilyTransaction, conversation: UUID, excluding: UUID, limit: int
) -> tuple[str, ...]:
    """The parent's last `limit` messages in the conversation, oldest first,
    without this one or words no longer kept."""
    rows = tx.execute(
        "SELECT text FROM family.message WHERE conversation = %s AND client_message_id <> %s"
        " AND text IS NOT NULL ORDER BY received_at DESC, id LIMIT %s",
        (conversation, excluding, limit),
    ).fetchall()
    return tuple(text for (text,) in reversed(rows))


def deleted(tx: FamilyTransaction, client_message_id: UUID) -> bool:
    """A deleted message keeps its client id, so a retry cannot recreate it."""
    row = tx.execute(
        "SELECT 1 FROM ops.tombstone WHERE client_message_id = %s", (client_message_id,)
    ).fetchone()
    return row is not None


def deletion_requested(tx: FamilyTransaction) -> bool:
    """A family being deleted gets nothing written (SR-09 gate item 7)."""
    row = tx.execute("SELECT 1 FROM ops.deletion_request").fetchone()
    return row is not None


def current_consent(tx: FamilyTransaction) -> UUID | None:
    """The choice to save, held against a concurrent switch until commit."""
    row = tx.execute(
        "SELECT id FROM family.consent WHERE superseded_at IS NULL AND storage_on FOR SHARE"
    ).fetchone()
    return None if row is None else row[0]


def conversation_is_open(tx: FamilyTransaction, conversation: UUID) -> bool:
    row = tx.execute(
        "SELECT 1 FROM family.conversation WHERE id = %s AND closed_at IS NULL", (conversation,)
    ).fetchone()
    return row is not None


def add_conversation(tx: FamilyTransaction, conversation: UUID) -> None:
    tx.execute(
        "INSERT INTO family.conversation (family_id, id, opened_at, version)"
        " VALUES (%s, %s, now(), 1)",
        (tx.scope.family_id, conversation),
    )


def add(
    tx: FamilyTransaction,
    *,
    conversation: UUID,
    client_message_id: UUID,
    text: str,
    consent: UUID,
    safety_version: int,
    lease: UUID,
    expires_at: datetime,
) -> UUID:
    message = uuid4()
    tx.execute(
        "INSERT INTO family.message (family_id, id, conversation, client_message_id,"
        " text_hash, text, received_at, expires_at, storage_mode_at_admission, consent,"
        " safety_state_version_read, lease_token, version)"
        " VALUES (%s, %s, %s, %s, %s, %s, now(), %s, 'on', %s, %s, %s, 1)",
        (
            tx.scope.family_id,
            message,
            conversation,
            client_message_id,
            text_hash(text),
            text,
            expires_at,
            consent,
            safety_version,
            lease,
        ),
    )
    return message
