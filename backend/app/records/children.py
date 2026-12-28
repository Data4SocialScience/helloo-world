"""Reading and writing child profiles (schema.md `child`). A correction goes
through T2's version checks, which keep the prior values until the expiry the
transaction was opened with."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.records import FamilyTransaction


@dataclass(frozen=True)
class Child:
    id: UUID
    alias: str
    birth_year: int
    birth_month: int
    version: int


def family_today(tx: FamilyTransaction) -> date:
    """Today in the family's time zone."""
    row = tx.execute("SELECT (now() AT TIME ZONE time_zone)::date FROM family.family").fetchone()
    if row is None:
        raise LookupError("the family has no root")
    return row[0]  # type: ignore[no-any-return]


def read_child(tx: FamilyTransaction, child_id: UUID) -> Child | None:
    row = tx.execute(
        "SELECT id, alias, birth_year, birth_month, version FROM family.child WHERE id = %s",
        (child_id,),
    ).fetchone()
    return Child(*row) if row else None


def list_children(
    tx: FamilyTransaction, after: tuple[datetime, UUID] | None, limit: int
) -> list[tuple[Child, datetime]]:
    """Oldest profile first, with when each was added (its first version)."""
    moment, child_id = after if after else (None, None)
    rows = tx.execute(
        "SELECT c.id, c.alias, c.birth_year, c.birth_month, c.version, v.changed_at"
        " FROM family.child c JOIN family.record_version v"
        " ON v.family_id = c.family_id AND v.record = c.id AND v.version = 1"
        " WHERE %s::timestamptz IS NULL"
        " OR (v.changed_at, c.id) > (%s::timestamptz, %s::uuid)"
        " ORDER BY v.changed_at, c.id LIMIT %s",
        (moment, moment, child_id, limit),
    ).fetchall()
    return [(Child(*row[:5]), row[5]) for row in rows]


def add_child(tx: FamilyTransaction, child: Child) -> None:
    """The database refuses a second use of the id or the nickname (unique)."""
    added = tx.execute(
        "INSERT INTO family.child (family_id, id, alias, birth_year, birth_month,"
        " reporter, version) SELECT %s, %s, %s, %s, %s, id, %s FROM family.caregiver",
        (
            tx.scope.family_id,
            child.id,
            child.alias,
            child.birth_year,
            child.birth_month,
            child.version,
        ),
    )
    if added.rowcount != 1:
        raise LookupError("the family has no single caregiver")


def correct_child(tx: FamilyTransaction, child: Child) -> bool:
    """Save `child` as the next version of the one read; False if that is no
    longer current."""
    changed = tx.execute(
        "UPDATE family.child SET alias = %s, birth_year = %s, birth_month = %s,"
        " version = version + 1 WHERE id = %s AND version = %s",
        (child.alias, child.birth_year, child.birth_month, child.id, child.version),
    )
    return changed.rowcount == 1
