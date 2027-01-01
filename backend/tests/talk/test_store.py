"""T9 records against the disposable test database. Invented values only; the
card is made and published by the T4 test fixture."""

from __future__ import annotations

import asyncio
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from app.records import (
    FamilyScope,
    FamilyTransaction,
    Role,
    account,
    children,
    family_transaction,
    messages,
    replies,
    slots,
)
from app.records import consent as consent_records
from app.talk.ports import (
    Admitted,
    Block,
    Busy,
    Changed,
    Checked,
    Committed,
    Draft,
    Gone,
    LeaseLost,
    Opened,
    Paused,
    Removed,
    Reused,
    SafetyMoved,
    Stored,
    Turn,
)
from app.talk.store import Checks, Store
from app.talk.wire import SOURCES, TYPES
from tests.t2_support import REVISION_EXPIRY, connect
from tests.test_t4_fixes import ready

pytestmark = pytest.mark.database

WORDS = "ZZ-SYNTHETIC-MESSAGE"
GENERAL = Block("notice", "bundle", (), "PLACEHOLDER_UNREVIEWED")


@contextmanager
def scoped(family: UUID) -> Any:
    with (
        connect() as db,
        family_transaction(db, Role.APP, FamilyScope(family), REVISION_EXPIRY) as tx,
    ):
        yield tx


def checks(**changes: Any) -> Checks:
    values: dict[str, Any] = {
        "refusal": lambda tx: None,
        "safety_version": lambda tx, conversation: 0,
        "safety_unmoved": lambda tx, conversation, version: True,
        "still_current": lambda tx, checked: True,
        "moments": lambda understood: [replies.Moment("observation", "parent_noticed", False)],
        "card_class": lambda tx, card: 1,
    }
    return Checks(**(values | changes))


def store(lease_s: float = 30, lock_ms: int = 20_000, **changes: Any) -> Store:
    return Store(connect, checks(**changes), lease_s, timedelta(days=30), 20_000, lock_ms)


class Home:
    """One synthetic family with saving on and one child."""

    def __init__(self, storage_on: bool = True) -> None:
        self.family = uuid4()
        self.child = uuid4()
        with scoped(self.family) as tx:
            account.create_family(tx, uuid4(), "UTC", (clock(9), clock(20)))
            consent_records.record_choice(tx, None, storage_on, "00" * 32)
            children.add_child(tx, children.Child(self.child, "A", 2018, 1, 1))

    def turn(self, message: UUID | None = None, text: str = WORDS, **more: Any) -> Turn:
        return Turn(FamilyScope(self.family), message or uuid4(), text, **more)

    def count(self, table: str) -> int:
        with scoped(self.family) as tx:
            row = tx.execute(f"SELECT count(*) FROM family.{table}").fetchone()  # noqa: S608
        return int(row[0])


@pytest.fixture(scope="module")
def card() -> tuple[str, str]:
    with connect() as db:
        version, *_ = ready(db)
    with scoped(uuid4()) as tx:
        row = tx.execute(
            "SELECT id FROM content.card_claim WHERE card_version = %s"
            " AND claim_type = 'action' AND variant = 'general'",
            (version,),
        ).fetchone()
    return str(version), str(row[0])


def checked(turn: Turn, home: Home, card: tuple[str, str]) -> Checked:
    version, claim = card
    action = Block("action", "card", (claim,), "PLACEHOLDER_UNREVIEWED")
    draft = Draft("guidance", (action,), ((version, 1),), str(home.child), None, (), False)
    return Checked(turn.message, draft)


def admitted(turn: Turn) -> Admitted:
    return Admitted(turn.message, (0, 0), object())


def open_(records: Store, turn: Turn) -> Any:
    return asyncio.run(records.open(turn, admitted(turn)))


def commit(records: Store, turn: Turn, opened: Opened, answer: Checked) -> Any:
    return asyncio.run(records.commit(turn, opened, answer, "understood", admitted(turn)))


def test_F02_AC13_one_message_is_saved_answered_and_its_slot_freed(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    assert isinstance(opened, Opened)
    assert home.count("processing_slot") == 1 and home.count("message") == 1

    saved = commit(records, turn, opened, checked(turn, home, card))
    assert isinstance(saved, Committed)
    for table, rows in (
        ("processing_slot", 0),
        ("reply", 1),
        ("reply_block", 1),
        ("block_claim", 1),
        ("moment", 1),
        ("moment_participant", 1),
    ):
        assert home.count(table) == rows, table
    with scoped(home.family) as tx:
        row = tx.execute(
            "SELECT source_label, prompted, reporter IS NOT NULL, reported_at IS NOT NULL"
            " FROM family.moment"
        ).fetchone()
    assert row == ("parent_noticed", False, True, True)


def test_a_message_sent_twice_creates_nothing_twice(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    assert open_(records, turn) == Busy(True, 1)
    commit(records, turn, opened, checked(turn, home, card))

    again = open_(records, turn)
    assert isinstance(again, Stored)
    assert again.blocks == checked(turn, home, card).draft.blocks
    assert again.cards == ((card[0], 1),) and again.child == str(home.child)
    assert again.gated == (0, 0) and not again.superseded
    for table in ("conversation", "message", "reply", "moment"):
        assert home.count(table) == 1, table


def test_F02_AC17_the_same_id_with_other_words_is_refused_and_stores_nothing() -> None:
    home, records = Home(), store()
    turn = home.turn()
    open_(records, turn)
    assert open_(records, replace(turn, text="other words")) == Reused()
    assert home.count("message") == 1


def test_another_message_waits_and_stores_nothing() -> None:
    home, records = Home(), store()
    open_(records, home.turn())
    assert open_(records, home.turn()) == Busy(False, 1)
    assert home.count("message") == 1 and home.count("conversation") == 1


def test_saving_off_writes_nothing() -> None:
    home = Home(storage_on=False)
    assert open_(store(), home.turn()) == Paused("storage_off")
    refused = store(refusal=lambda tx: "consent_required")
    assert open_(refused, Home().turn()) == Paused("consent_required")
    for table in ("conversation", "message", "processing_slot"):
        assert home.count(table) == 0, table


def test_another_familys_conversation_is_not_found() -> None:
    theirs, mine = Home(), Home()
    records = store()
    opened = open_(records, theirs.turn())
    assert open_(records, mine.turn(conversation=opened.conversation_id)) == Gone()
    assert mine.count("message") == 0 and mine.count("processing_slot") == 0


def test_F02_AC28_a_deleted_message_cannot_be_recreated() -> None:
    home = Home()
    turn = home.turn()
    with scoped(home.family) as tx:
        tx.execute(
            "INSERT INTO ops.tombstone (id, family_id, record_kind, record_id,"
            " client_message_id, deleted_at, retain_until)"
            " VALUES (%s, %s, 'message', %s, %s, now(), now() + interval '30 days')",
            (uuid4(), home.family, uuid4(), turn.message),
        )
    assert open_(store(), turn) == Gone()
    assert home.count("message") == 0


def test_F02_AC40_an_expired_lease_is_taken_over_and_one_reply_exists(
    card: tuple[str, str],
) -> None:
    home = Home()
    crashed, records = store(lease_s=0), store()
    turn = home.turn()
    first = open_(crashed, turn)
    second = open_(records, turn)
    assert isinstance(first, Opened) and isinstance(second, Opened)
    assert first.lease != second.lease and first.conversation_id == second.conversation_id

    # F02-AC46: the stale request writes nothing and leaves the newer slot alone.
    assert commit(crashed, turn, first, checked(turn, home, card)) == LeaseLost()
    assert home.count("reply") == 0 and home.count("processing_slot") == 1
    asyncio.run(crashed.release(turn, first))
    assert home.count("processing_slot") == 1

    assert isinstance(commit(records, turn, second, checked(turn, home, card)), Committed)
    assert home.count("message") == 1 and home.count("reply") == 1
    assert home.count("moment") == 1


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"safety_unmoved": lambda tx, c, v: False}, SafetyMoved()),
        ({"still_current": lambda tx, a: False}, Changed()),
    ],
    ids=["safety_moved", "content_changed"],
)
def test_a_failed_commit_check_saves_no_advice(
    card: tuple[str, str], change: dict[str, Any], expected: object
) -> None:
    home, records = Home(), store(**change)
    turn = home.turn()
    opened = open_(records, turn)
    assert commit(records, turn, opened, checked(turn, home, card)) == expected
    assert home.count("reply") == 0 and home.count("moment") == 0


def test_a_message_no_longer_there_saves_no_advice(card: tuple[str, str]) -> None:
    """Only the deletion path may remove a message, so the commit is asked
    for one this family does not hold."""
    home, records = Home(), store()
    opened = open_(records, home.turn())
    gone = home.turn()
    assert commit(records, gone, opened, checked(gone, home, card)) == Removed()
    assert home.count("reply") == 0 and home.count("moment") == 0


def test_a_part_that_may_not_be_in_a_reply_saves_nothing_at_all(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    # An example may be on a card, and never in a reply during the pilot.
    example = Block("example", "card", (), "PLACEHOLDER_UNREVIEWED")
    draft = Draft("fallback", (example,), (), str(home.child), None, (), True)
    with pytest.raises(replies.Unstorable):
        commit(records, turn, opened, Checked(turn.message, draft))
    assert home.count("reply") == 0 and home.count("moment") == 0


def test_an_overtaken_answer_stays_marked(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    saved = commit(records, turn, opened, checked(turn, home, card))
    asyncio.run(records.mark_superseded(turn, saved.reply_id))
    asyncio.run(records.mark_superseded(turn, saved.reply_id))
    assert open_(records, turn).superseded is True


def test_two_requests_at_once_give_one_message_and_one_slot() -> None:
    """The second waits on the first's uncommitted slot, then sees it."""
    home = Home()
    turn = home.turn()
    result: list[object] = []
    inside, finish = threading.Event(), threading.Event()

    def held_open(tx: FamilyTransaction, conversation: UUID) -> int:
        inside.set()
        assert finish.wait(30)
        return 0

    first = threading.Thread(
        target=lambda: result.append(open_(store(safety_version=held_open), turn))
    )
    first.start()
    assert inside.wait(30)
    second = threading.Thread(target=lambda: result.append(open_(store(), turn)))
    second.start()
    waiting = (
        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
        " AND query ILIKE 'INSERT INTO family.processing_slot%'"
    )
    with connect() as db:
        deadline = datetime.now(UTC) + timedelta(seconds=30)
        while db.execute(waiting).fetchone() == (0,) and datetime.now(UTC) < deadline:
            time.sleep(0.01)
    finish.set()
    first.join(30)
    second.join(30)
    assert sorted(type(r).__name__ for r in result) == ["Busy", "Opened"]
    assert Busy(True, 1) in result
    assert home.count("message") == 1 and home.count("processing_slot") == 1


def test_the_slot_only_frees_its_own_token() -> None:
    home = Home()
    with scoped(home.family) as tx:
        conversation = uuid4()
        taken = slots.take(tx, conversation, uuid4(), 30)
        messages.add_conversation(tx, conversation)
        slots.release(tx, uuid4())
        assert slots.fence(tx, taken.lease)
        slots.release(tx, taken.lease)
        assert not slots.fence(tx, taken.lease)


def saved(card: tuple[str, str], home: Home, records: Store, turn: Turn, **draft: Any) -> Any:
    opened = open_(records, turn)
    answer = checked(turn, home, card)
    return commit(records, turn, opened, Checked(turn.message, replace(answer.draft, **draft)))


def test_delivery_is_recorded_once(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    reply = saved(card, home, records, turn).reply_id
    asyncio.run(records.mark_delivered(turn, reply))
    with scoped(home.family) as tx:
        first = tx.execute("SELECT delivery_confirmed_at FROM family.reply").fetchone()
    asyncio.run(records.mark_delivered(turn, reply))
    with scoped(home.family) as tx:
        assert tx.execute("SELECT delivery_confirmed_at FROM family.reply").fetchone() == first
    assert first[0] is not None


def test_every_stored_part_reads_back_as_what_it_was(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    parts = tuple(
        Block(kind, "card", (), "PLACEHOLDER_UNREVIEWED")
        for kind in ("explanation", "wording", "action", "caution", "acknowledgement")
    )
    saved(card, home, records, turn, blocks=parts)
    assert open_(records, turn).blocks == parts


def test_advice_written_before_a_record_changed_is_not_saved(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    with scoped(home.family) as tx:
        children.correct_child(tx, children.Child(home.child, "A", 2017, 1, 1))
    draft = replace(checked(turn, home, card).draft, context=((str(home.child), 1),))
    assert commit(records, turn, opened, Checked(turn.message, draft)) == Changed()
    assert home.count("reply") == 0


def test_the_records_an_answer_rests_on_are_kept(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    saved(card, home, records, turn, context=((str(home.child), 1),))
    assert home.count("reply_context") == 1
    assert open_(records, turn).child == str(home.child)


def test_an_answer_for_a_child_the_parent_did_not_choose_is_not_saved(
    card: tuple[str, str],
) -> None:
    home, records = Home(), store()
    turn = home.turn(child=uuid4())
    opened = open_(records, turn)
    assert commit(records, turn, opened, checked(turn, home, card)) == Changed()
    assert home.count("reply") == 0


def test_a_family_being_deleted_gets_nothing_written(card: tuple[str, str]) -> None:
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    with scoped(home.family) as tx:
        tx.execute(
            "INSERT INTO ops.deletion_request (id, family_id, sign_in_subject, state,"
            " provider_step, requested_at, retain_until)"
            " VALUES (%s, %s, %s, 'pending', 'queued', now(), now() + interval '30 days')",
            (uuid4(), home.family, uuid4()),
        )
    assert commit(records, turn, opened, checked(turn, home, card)) == Removed()
    assert open_(records, home.turn()) == Gone()
    assert home.count("reply") == 0 and home.count("message") == 1


def test_a_message_answered_with_help_is_never_processed_again() -> None:
    home, records = Home(), store()
    turn = home.turn()
    open_(records, turn)
    with scoped(home.family) as tx:
        message = messages.find(tx, turn.message)
        replies.add(
            tx,
            message=message.id,
            kind="safety",
            parts=[replies.Part("safety", "bundle", (), "PLACEHOLDER_UNREVIEWED")],
            cards=[],
            child=None,
            context=[],
            gated=(0, 0),
            expires_at=REVISION_EXPIRY,
        )
    assert type(open_(records, turn)).__name__ == "StoredSafety"


@pytest.mark.parametrize(
    ("name", "expired"), [("find", {"text_hash": None}), ("read", {"parts": ()})]
)
def test_expired_words_cannot_be_compared_or_replayed(
    card: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    expired: dict[str, Any],
) -> None:
    """Expiry itself is a worker job; here the records read as expired."""
    home, records = Home(), store()
    turn = home.turn()
    saved(card, home, records, turn)
    module = messages if name == "find" else replies
    real = getattr(module, name)
    monkeypatch.setattr(module, name, lambda *a, **k: replace(real(*a, **k), **expired))
    assert open_(records, turn) == Gone()


def test_the_message_is_held_while_its_answer_is_committed(card: tuple[str, str]) -> None:
    home = Home()

    def rival(tx: FamilyTransaction, answer: object) -> bool:
        with pytest.raises(psycopg.errors.LockNotAvailable), scoped(home.family) as other:
            other.execute("SELECT id FROM family.message FOR UPDATE NOWAIT")
        return True

    records = store(still_current=rival)
    turn = home.turn()
    assert isinstance(saved(card, home, records, turn), Committed)


def test_a_busy_slot_is_learnt_without_waiting_for_its_holders_commit(
    card: tuple[str, str],
) -> None:
    """A message about danger must reach the safety check at once."""
    home = Home()
    other: list[object] = []

    def during_commit(tx: FamilyTransaction, answer: object) -> bool:
        other.append(open_(store(lock_ms=500), home.turn()))
        return True

    turn = home.turn()
    saved(card, home, store(still_current=during_commit), turn)
    assert other == [Busy(False, 1)]


def test_a_message_never_waits_for_an_expired_slot_that_is_being_committed(
    card: tuple[str, str],
) -> None:
    home = Home()
    other: list[object] = []

    def during_commit(tx: FamilyTransaction, answer: object) -> bool:
        other.append(open_(store(lock_ms=500), home.turn()))
        return True

    turn = home.turn()
    opened = open_(store(lease_s=0, still_current=during_commit), turn)
    records = store(lease_s=0, still_current=during_commit)
    assert isinstance(commit(records, turn, opened, checked(turn, home, card)), Committed)
    assert other == [Busy(False, 1)]


def test_a_request_that_finished_while_this_one_waited_is_replayed(
    card: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home, records = Home(), store()
    turn = home.turn()
    take = slots.take

    def after_the_other(*args: Any) -> Any:
        monkeypatch.setattr(slots, "take", take)
        saved(card, home, records, turn)
        return take(*args)

    monkeypatch.setattr(slots, "take", after_the_other)
    assert isinstance(open_(records, turn), Stored)
    for table, rows in (("message", 1), ("reply", 1), ("processing_slot", 0)):
        assert home.count(table) == rows, table


def shown(blocks: tuple[Block, ...]) -> list[tuple[str, str, str, tuple[str, ...]]]:
    return [(TYPES[b.kind], SOURCES[b.source], b.text, b.claim_ids) for b in blocks]


def test_F02_AC36_every_part_of_an_answer_reads_the_same_after_reopening(
    card: tuple[str, str],
) -> None:
    version, claim = card
    parts = tuple(
        Block(
            kind,
            "bundle" if kind == "notice" else "card",
            () if kind in ("notice", "disclosure") else (claim,),
            f"PLACEHOLDER_UNREVIEWED {kind}",
        )
        for kind in (
            "action",
            "caution",
            "explanation",
            "script",
            "rationale",
            "wording",
            "exclusion",
            "uncertainty",
            "disclosure",
            "notice",
        )
    )
    home, records = Home(), store()
    turn = home.turn()
    opened = open_(records, turn)
    draft = Draft("guidance", parts, ((version, 1),), str(home.child), None, (), False)
    assert isinstance(commit(records, turn, opened, Checked(turn.message, draft)), Committed)

    again = open_(records, home.turn(turn.message))
    assert isinstance(again, Stored)
    assert shown(again.blocks) == shown(parts)


def test_nothing_of_the_conversation_is_read_with_saving_off() -> None:
    home = Home(storage_on=False)
    history = asyncio.run(store().history(FamilyScope(home.family), 100))
    assert history.paused == "storage_off" and history.turns == ()


def test_history_is_the_latest_messages_in_order_and_another_family_sees_none() -> None:
    home, records = Home(), store()
    first = home.turn()
    opened = open_(records, first)
    asyncio.run(records.release(first, opened))
    second = home.turn(text="ZZ-SECOND", conversation=opened.conversation_id)
    open_(records, second)
    history = asyncio.run(records.history(FamilyScope(home.family), 100))
    assert [turn.message for turn in history.turns] == [first.message, second.message]
    assert [turn.answering for turn in history.turns] == [False, True]
    assert asyncio.run(records.history(FamilyScope(home.family), 1)).turns[0].message == (
        second.message
    )
    assert asyncio.run(records.history(FamilyScope(Home().family), 100)).turns == ()


def test_a_card_that_can_no_longer_be_read_leaves_the_message_in_the_history(
    card: tuple[str, str],
) -> None:
    home, records = Home(), store()
    turn = home.turn()
    assert isinstance(
        commit(records, turn, open_(records, turn), checked(turn, home, card)), Committed
    )

    def gone(tx: FamilyTransaction, version: UUID) -> int:
        raise LookupError("card")

    history = asyncio.run(store(card_class=gone).history(FamilyScope(home.family), 100))
    (past,) = history.turns
    assert past.text == WORDS and past.unreadable and past.reply_id is not None
    assert past.answer is not None and past.answer.cards == ()
