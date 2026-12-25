"""Creating a family once, and reading what the session needs. Family tables
are written only under `records` (AGENTS.md section 3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from uuid import UUID, uuid4

from app.records import FamilyTransaction


@dataclass(frozen=True)
class Progress:
    """The family's account and how far sign-up has got."""

    account_ref: UUID
    today: date  # in the family's time zone
    steps: frozenset[str]
    has_child: bool


def create_family(
    tx: FamilyTransaction, subject: UUID, time_zone: str, prompt_hours: tuple[time, time]
) -> None:
    """The family, its one account and caregiver, and default settings. The
    database refuses a second account for the subject (unique)."""
    family_id = tx.scope.family_id
    account_id = uuid4()
    tx.execute(
        "INSERT INTO family.family (family_id, created_at, time_zone) VALUES (%s, now(), %s)",
        (family_id, time_zone),
    )
    tx.execute(
        "INSERT INTO family.account (family_id, id, subject, created_at)"
        " VALUES (%s, %s, %s, now())",
        (family_id, account_id, subject),
    )
    tx.execute(
        "INSERT INTO family.caregiver (family_id, id, account, joined_at)"
        " VALUES (%s, %s, %s, now())",
        (family_id, uuid4(), account_id),
    )
    tx.execute(
        "INSERT INTO family.settings (family_id, country, checkins_on, prompt_start,"
        " prompt_end, version, updated_at) VALUES (%s, NULL, true, %s, %s, 1, now())",
        (family_id, *prompt_hours),
    )


def read_progress(tx: FamilyTransaction) -> Progress:
    row = tx.execute(
        "SELECT a.id, (now() AT TIME ZONE f.time_zone)::date,"
        " EXISTS (SELECT 1 FROM family.child)"
        " FROM family.account a JOIN family.family f USING (family_id)"
    ).fetchone()
    if row is None:
        raise LookupError("the family has no account")
    steps = tx.execute("SELECT step FROM family.onboarding_step").fetchall()
    return Progress(
        account_ref=row[0],
        today=row[1],
        steps=frozenset(str(step) for (step,) in steps),
        has_child=bool(row[2]),
    )
