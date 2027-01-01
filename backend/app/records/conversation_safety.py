"""The safety record of one conversation (schema.md `safety_context`). Only
read here: safety (T6) decides and writes what is held."""

from __future__ import annotations

from uuid import UUID

from app.records import FamilyTransaction

_ROW = "SELECT tier, safety_state_version FROM family.safety_context WHERE conversation = %s"


def held(tx: FamilyTransaction, conversation: UUID) -> str | None:
    """The tier held for the conversation, or None if nothing is recorded."""
    row = tx.execute(_ROW, (conversation,)).fetchone()
    return None if row is None else str(row[0])


def version(tx: FamilyTransaction, conversation: UUID) -> int:
    row = tx.execute(_ROW, (conversation,)).fetchone()
    return 0 if row is None else int(row[1])


def unmoved(tx: FamilyTransaction, conversation: UUID, read: int) -> bool:
    """Still the version read, and held until this transaction ends (SR-09 G5)."""
    row = tx.execute(_ROW + " FOR SHARE", (conversation,)).fetchone()
    return (0 if row is None else int(row[1])) == read
