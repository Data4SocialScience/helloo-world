"""The family's one processing slot (SR-17 section 3; DR-13). A row exists
only while a message is being processed. The runtime role cannot rewrite a
token, so taking over an expired lease deletes it and inserts a new one."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

from app.records import FamilyTransaction


@dataclass(frozen=True)
class Taken:
    lease: UUID


@dataclass(frozen=True)
class Held:
    """A live lease: the message it is processing."""

    client_message_id: UUID | None


# Read without a row lock: a message about danger must never wait for another
# request's commit before it learns the slot is busy.
_HOLDER = (
    "SELECT lease_token, holder_client_message_id, lease_expires_at > clock_timestamp()"
    " FROM family.processing_slot"
)


def answering(tx: FamilyTransaction) -> UUID | None:
    """The message being worked on now, if any."""
    row = tx.execute(_HOLDER).fetchone()
    return row[1] if row is not None and row[2] else None


def take(
    tx: FamilyTransaction, conversation: UUID, client_message_id: UUID, lease_s: float
) -> Taken | Held:
    """The conversation row may be inserted later in the same transaction."""
    row = tx.execute(_HOLDER).fetchone()
    if row is not None:
        if row[2]:
            return Held(row[1])
        # An expired lease whose holder is committing right now stays held:
        # nothing here waits for another request's lock.
        free = tx.execute(
            "SELECT 1 FROM family.processing_slot WHERE lease_token = %s FOR UPDATE SKIP LOCKED",
            (row[0],),
        ).fetchone()
        if free is None:
            return Held(row[1])
        tx.execute(
            "DELETE FROM family.processing_slot WHERE lease_token = %s"
            " AND lease_expires_at <= clock_timestamp()",
            (row[0],),
        )
    lease = uuid4()
    added = tx.execute(
        "INSERT INTO family.processing_slot (family_id, lease_token, holder_conversation,"
        " holder_client_message_id, holder_request_id, lease_expires_at)"
        " VALUES (%s, %s, %s, %s, %s, clock_timestamp() + make_interval(secs => %s))"
        " ON CONFLICT (family_id) DO NOTHING",
        (tx.scope.family_id, lease, conversation, client_message_id, uuid4(), lease_s),
    )
    if added.rowcount == 1:
        return Taken(lease)
    # Another request inserted while this one waited for it.
    row = tx.execute(_HOLDER).fetchone()
    return Held(row[1] if row is not None else None)


def fence(tx: FamilyTransaction, lease: UUID) -> bool:
    """The commit's first statement. False means the slot was taken over."""
    kept = tx.execute(
        "UPDATE family.processing_slot SET lease_expires_at = lease_expires_at"
        " WHERE lease_token = %s",
        (lease,),
    )
    return kept.rowcount == 1


def release(tx: FamilyTransaction, lease: UUID) -> None:
    """Only the holder's own token: a stale request cannot free a newer slot."""
    tx.execute("DELETE FROM family.processing_slot WHERE lease_token = %s", (lease,))
