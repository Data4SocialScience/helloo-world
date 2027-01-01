"""T9, migration 0005: the four answer parts are stored as themselves. Invented
values only."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import psycopg
import pytest

from tests.t2_support import APP, MARKER, rejected, scoped
from tests.test_t2_contract import sample

pytestmark = pytest.mark.database

NEW_PARTS = ("exclusion", "uncertainty", "disclosure", "notice")
EARLIER_PARTS = (
    "action",
    "caution",
    "explanation",
    "question",
    "acknowledgement",
    "example",
    "script",
    "safety",
)


def add(story: Any, db: Any, position: int, kind: str) -> None:
    story.add(
        db,
        "reply_block",
        reply=story.reply,
        position=position,
        block_type=kind,
        source="locked",
        wording=MARKER,
    )


def test_each_new_part_reads_back_as_itself_for_its_own_family_only() -> None:
    story = sample(content=True)
    with scoped(APP, story.family) as db:
        for position, kind in enumerate(NEW_PARTS, 1):
            add(story, db, position, kind)
    with scoped(APP, story.family) as db:
        rows = db.execute(
            "SELECT block_type FROM family.reply_block WHERE reply = %s AND position > 0"
            " ORDER BY position",
            (story.reply,),
        ).fetchall()
    assert rows == [(kind,) for kind in NEW_PARTS]
    with scoped(APP, uuid4()) as db:
        assert db.execute("SELECT count(*) FROM family.reply_block").fetchone() == (0,)


def test_the_earlier_parts_are_still_accepted() -> None:
    story = sample(content=True)
    with scoped(APP, story.family) as db:
        for position, kind in enumerate(EARLIER_PARTS, 1):
            add(story, db, position, kind)


@pytest.mark.parametrize("kind", ["wording", "rationale", "Notice", ""])
def test_any_other_part_is_still_refused(kind: str) -> None:
    story = sample(content=True)
    with (
        scoped(APP, story.family) as db,
        rejected(db, psycopg.errors.CheckViolation, reason="reply_block_block_type_check"),
    ):
        add(story, db, 1, kind)
