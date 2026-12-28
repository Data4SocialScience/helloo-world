"""Settings and sign-up progress (schema.md `settings`, `onboarding_step`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Literal

from app.records import FamilyTransaction

Step = Literal["preferences", "child"]


@dataclass(frozen=True)
class Preferences:
    country: str | None
    checkins_on: bool
    prompt_start: time
    prompt_end: time
    time_zone: str
    version: int


def read_settings(tx: FamilyTransaction) -> Preferences:
    row = tx.execute(
        "SELECT s.country, s.checkins_on, s.prompt_start, s.prompt_end, f.time_zone,"
        " s.version FROM family.settings s JOIN family.family f USING (family_id)"
    ).fetchone()
    if row is None:
        raise LookupError("the family has no settings")
    return Preferences(*row)


def save_settings(tx: FamilyTransaction, new: Preferences) -> bool:
    """Save `new` over version `new.version`; False if that is no longer
    current. The database refuses an unknown time zone."""
    saved = tx.execute(
        "UPDATE family.settings SET country = %s, checkins_on = %s, prompt_start = %s,"
        " prompt_end = %s, version = version + 1, updated_at = now() WHERE version = %s",
        (new.country, new.checkins_on, new.prompt_start, new.prompt_end, new.version),
    )
    if saved.rowcount != 1:
        return False
    tx.execute("UPDATE family.family SET time_zone = %s", (new.time_zone,))
    return True


def mark_done(tx: FamilyTransaction, step: Step) -> None:
    """A skipped step done later becomes done."""
    tx.execute(
        "INSERT INTO family.onboarding_step AS o (family_id, step, outcome, at)"
        " VALUES (%s, %s, 'done', now()) ON CONFLICT (family_id, step)"
        " DO UPDATE SET outcome = 'done', at = now() WHERE o.outcome = 'skipped'",
        (tx.scope.family_id, step),
    )


def mark_skipped(tx: FamilyTransaction, step: Step) -> None:
    """A step already recorded, done or skipped, is left as it is."""
    tx.execute(
        "INSERT INTO family.onboarding_step (family_id, step, outcome, at)"
        " VALUES (%s, %s, 'skipped', now()) ON CONFLICT DO NOTHING",
        (tx.scope.family_id, step),
    )
