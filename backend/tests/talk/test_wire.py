"""T9: what a parent reads is the same when a saved answer is read again."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.guidance.checks import complete
from app.guidance.types import Block, Card
from app.records.replies import _READ, _STORED
from app.talk.wire import TYPES

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
CARD_KINDS = (
    "action",
    "caution",
    "explanation",
    "script",
    "rationale",
    "wording",
    "exclusion",
    "uncertainty",
    "disclosure",
)


def allowed() -> set[str]:
    """The block types the newest migration that names them accepts."""
    found: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        match = re.search(
            r"block_type (?:text NOT NULL CHECK \(block_type )?IN\s*\(([^)]*)\)",
            path.read_text(encoding="utf-8"),
        )
        if match:
            found = set(re.findall(r"'([a-z_]+)'", match[1]))
    return found


def test_the_test_covers_every_kind_a_card_may_hold() -> None:
    def card(kind: str) -> Card:
        blocks = tuple(
            Block("v", claim, used, "x")
            for claim, used in (("1", "action"), ("2", kind))
            if not (claim == "2" and kind == "action")
        )
        return Card("v", b"", 60, 100, None, True, False, (), blocks, (), 1)  # type: ignore[arg-type]

    tried = (*CARD_KINDS, "example", "notice", "safety", "question", "acknowledgement")
    accepted = {kind for kind in tried if complete(card(kind))}
    # An example may be on a card but never in a reply during the pilot.
    assert accepted == {*CARD_KINDS, "example"}


@pytest.mark.parametrize("kind", [*CARD_KINDS, "notice", "acknowledgement", "question", "safety"])
def test_every_part_can_be_saved_and_reads_the_same_after_reopening(kind: str) -> None:
    stored = _STORED[kind]
    assert stored in allowed()
    assert TYPES[_READ.get(stored, stored)] == TYPES[kind]


def test_a_part_that_could_not_be_shown_is_not_saved_either() -> None:
    assert "example" not in TYPES and "example" not in _STORED


def test_every_saved_part_has_a_name_for_the_screen() -> None:
    assert set(_STORED) == set(TYPES)
