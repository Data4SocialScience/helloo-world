"""Reading and recording consent (schema.md, "T3 additions"). Agreements are
append-only; a storage choice supersedes the one before it; nothing is
deleted. Text versions are the SHA-256 of the words shown, held as bytes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from app.records import FamilyTransaction


@dataclass(frozen=True)
class Agreement:
    item_key: str
    text_version: str
    accepted_at: datetime


@dataclass(frozen=True)
class Choice:
    """The current storage choice."""

    id: UUID
    version: int
    storage_on: bool
    chosen_at: datetime
    wording_version: str


@dataclass(frozen=True)
class ConsentRecord:
    agreements: tuple[Agreement, ...]
    choice: Choice | None

    def accepted_at(self, item_key: str, text_version: str) -> datetime | None:
        return next(
            (
                a.accepted_at
                for a in self.agreements
                if a.item_key == item_key and a.text_version == text_version
            ),
            None,
        )

    def first_accepted_at(self, item_key: str) -> datetime | None:
        return min((a.accepted_at for a in self.agreements if a.item_key == item_key), default=None)


class StaleChoice(Exception):
    """The current choice is no longer the one that was read."""


def read_consent(tx: FamilyTransaction) -> ConsentRecord:
    agreements = tx.execute(
        "SELECT item_key, encode(text_version, 'hex'), accepted_at FROM family.consent_item"
    ).fetchall()
    row = tx.execute(
        "SELECT id, version, storage_on, chosen_at, encode(wording_version, 'hex')"
        " FROM family.consent WHERE superseded_at IS NULL"
    ).fetchone()
    return ConsentRecord(
        agreements=tuple(Agreement(*a) for a in agreements),
        choice=Choice(*row) if row else None,
    )


def record_agreements(tx: FamilyTransaction, versions: Mapping[str, str]) -> None:
    """Agreeing to a version already agreed to changes nothing."""
    for item_key, text_version in versions.items():
        tx.execute(
            "INSERT INTO family.consent_item (family_id, id, item_key, text_version,"
            " accepted_at) VALUES (%s, %s, %s, %s, now()) ON CONFLICT DO NOTHING",
            (tx.scope.family_id, uuid4(), item_key, bytes.fromhex(text_version)),
        )


def record_choice(
    tx: FamilyTransaction, current: Choice | None, storage_on: bool, wording_version: str
) -> None:
    """A new consent version that supersedes `current`, the one just read."""
    if current is not None:
        superseded = tx.execute(
            "UPDATE family.consent SET superseded_at = greatest(now(), chosen_at)"
            " WHERE id = %s AND superseded_at IS NULL",
            (current.id,),
        )
        if superseded.rowcount != 1:
            raise StaleChoice()
    tx.execute(
        "INSERT INTO family.consent (family_id, id, version, storage_on, retention_policy,"
        " chosen_at, wording_version) VALUES (%s, %s, %s, %s, 'pilot', now(), %s)",
        (
            tx.scope.family_id,
            uuid4(),
            1 if current is None else current.version + 1,
            storage_on,
            bytes.fromhex(wording_version),
        ),
    )
