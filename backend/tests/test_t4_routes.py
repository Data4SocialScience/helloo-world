"""F07 alternate routes on disposable PostgreSQL. Synthetic fixtures only."""

from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import STAFF, connect, rejected, transaction
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_fixes import DUE, SEARCH, copy_card, guard, hold, move, ready
from tests.test_t4_import import CHECK, LABEL, dependency
from tests.test_t4_races import competing
from tests.test_t4_rights import draft, restriction, review, transfer

pytestmark = pytest.mark.database
STALE = psycopg.errors.SerializationFailure


def blocked(db, v):
    return db.execute("SELECT content.blocked(%s)", (v,)).fetchone()[0]


def test_F07_AC04_linked_template_blocks_late_contribution():
    with connect() as db:
        a, _ = provision(db, "author")
        x, _ = provision(db, "clinical_reviewer", "author")
        y, _ = provision(db, "clinical_reviewer")
        vid = uuid4()
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'goal_template','clinical')",
                (vid.hex,),
            )
        fields = dict(key=vid.hex, category="clinical", behaviour=LABEL, criteria=LABEL)
        with transaction(db, STAFF):
            bind(db, a)
            review(
                db,
                vid,
                "create",
                0,
                dict(kind="goal_template", placeholder=False, synthetic=False, fields=fields),
            )
            bind(db, x)
            review(db, vid, "edit", 1, dict(fields=fields | {"criteria": "fixture one"}))
            bind(db, a)
            card = draft(db)
            card["fields"]["goal_template_version_id"] = str(vid)
            linked = transfer(db, card)
            bind(db, x)
            with rejected(db, CHECK, reason="asset_in_use"):
                review(db, vid, "edit", 2, dict(fields=fields | {"criteria": "fixture two"}))
            bind(db, a)
            review(db, vid, "submit", 2)
            bind(db, y)
            review(db, vid, "approve", 3)
            bind(db, a)
            move(db, linked, "submit")
            bind(db, x)
            with rejected(db, DENIED):
                move(db, linked, "approve", review_date=DUE)
            issue = hold(db, linked)
            with rejected(db, DENIED):
                hold(db, linked, lift=issue)


def successor(db, v, a, r):
    bind(db, a)
    other = copy_card(db, v)
    move(db, other, "submit")
    bind(db, r)
    move(db, other, "approve", review_date=DUE, classification="safety")
    bind(db, a)
    return other


def test_F07_AC08_withdraw_first_cannot_skip_finding():
    with connect() as db:
        v, a, r, _ = ready(db)
        with transaction(db, STAFF):
            other = successor(db, v, a, r)
            move(db, v, "withdraw", classification="superseded_minor", reason=LABEL)
            with rejected(db, STALE):
                move(db, other, "publish", SEARCH)
            assert guard(db, other)["state"] == "approved"


@pytest.mark.parametrize("approved", [True, False])
def test_F07_AC21_hold_after_copy(approved):
    with connect() as db:
        v, a, r, _ = ready(db)
        with transaction(db, STAFF):
            bind(db, a)
            other = successor(db, v, a, r) if approved else copy_card(db, v)
            bind(db, r)
            hold(db, v, [v])
            assert blocked(db, other)
            bind(db, a)
            if approved:
                with rejected(db, CHECK):
                    move(
                        db, other, "publish", SEARCH, classification="safety", replaces=guard(db, v)
                    )
            else:
                move(db, other, "submit")
                bind(db, r)
                with rejected(db, CHECK):
                    move(db, other, "approve", classification="safety", review_date=DUE)


def test_F07_AC04_AC21_copy_of_copy():
    with connect() as db:
        v, a, r, _ = ready(db)
        copier, _ = provision(db, "author", "publisher")
        with transaction(db, STAFF):
            other = successor(db, v, copier, r)
            move(db, other, "publish", SEARCH, classification="safety", replaces=guard(db, v))
            third = copy_card(db, other)
            move(db, third, "submit")
            bind(db, a)
            with rejected(db, DENIED):
                move(db, third, "approve", classification="safety", review_date=DUE)
            bind(db, r)
            hold(db, v, [v])
            assert blocked(db, third) and blocked(db, other)


def stop(db, parent):
    return db.execute("SELECT content.stop_card_rights(%s,%s)", (parent, LABEL)).fetchone()[0]


def release(db, issue):
    db.execute(
        "SELECT content.clear_card_rights(%s,current_date,'fixture-proof','fixture')", (issue,)
    )


def test_F07_AC21_disclosure_only_stop():
    with connect() as db:
        v, a, r, _ = ready(db)
        independent, actor = provision(db, "author")
        parent = db.execute("SELECT card FROM content.card_version WHERE id=%s", (v,)).fetchone()[0]
        with transaction(db, STAFF):
            bind(db, independent)
            with rejected(db, CHECK):
                db.execute("SELECT content.stop_card_rights(%s,'  ')", (parent,))
            first = stop(db, parent)
            with rejected(db, DENIED):
                db.execute("SELECT proof_ref FROM content.resolution")
            assert blocked(db, v)
            assert db.execute(
                "SELECT actor,reason FROM content.serving_restriction WHERE id=%s", (first,)
            ).fetchone() == (actor, LABEL)
            bind(db, r)
            with rejected(db, DENIED):
                hold(db, v, lift=first)
            with rejected(db, DENIED):
                release(db, first)
            with rejected(db, DENIED):
                stop(db, parent)
            bind(db, a)
            other = copy_card(db, v)
            assert blocked(db, other)
            second = stop(db, parent)
        with transaction(db, "migrator"):
            with rejected(db, CHECK):
                db.execute(
                    "SELECT content.clear_card_rights(%s,current_date,'','fixture')", (first,)
                )
            release(db, first)
        assert blocked(db, v)
        with transaction(db, "migrator"):
            release(db, second)
        assert not blocked(db, v) and not blocked(db, other)


def test_F07_AC21_card_stop_races_publication():
    with connect() as db:
        v, a, _, _ = ready(db, False)
        with transaction(db, STAFF):
            bind(db, a)
            parent = db.execute(
                "SELECT card FROM content.card_version WHERE id=%s", (v,)
            ).fetchone()[0]
            expected = guard(db, v)

        def publish(conn):
            bind(conn, a)
            conn.execute(
                "SELECT content.move_card(%s,%s)",
                (Jsonb(dict(action="publish", expected=expected)), Jsonb(SEARCH)),
            )

        with competing(db, STAFF, publish, STALE):
            with transaction(db, STAFF):
                bind(db, a)
                stop(db, parent)
        assert blocked(db, v)


def test_F07_AC21_clearance_waits_for_new_stop():
    with connect() as db:
        a, _ = provision(db, "author")
        source = str(uuid4())
        with transaction(db, STAFF):
            bind(db, a)
            dependency(
                db,
                "source",
                dict(
                    id=source,
                    external_key=source,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            first = restriction(source)
            dependency(db, "rights", first)

        def clear(conn):
            conn.execute(
                "SELECT content.clear_rights(%s,current_date,'proof','reason',%s)",
                (source, first["id"]),
            )

        with competing(db, "migrator", clear, STALE):
            with transaction(db, STAFF):
                bind(db, a)
                dependency(db, "rights", restriction(source))
        with transaction(db, "migrator"), rejected(db, STALE):
            clear(db)


@pytest.mark.parametrize("before", [True, False])
def test_F07_AC21_independent_flag_retains_origin(before):
    with connect() as db:
        v, _, r, _ = ready(db)

        def flag():
            db.execute(
                """UPDATE content.card SET serving_hold=true,reason='adverse_report'
                WHERE id=(SELECT card FROM content.card_version WHERE id=%s)""",
                (v,),
            )

        if before:
            flag()
        with transaction(db, STAFF):
            bind(db, r)
            issue = hold(db, v)
        if not before:
            flag()
        with transaction(db, STAFF):
            bind(db, r)
            hold(db, v, lift=issue)
            assert blocked(db, v)
            assert db.execute(
                """SELECT origin FROM content.serving_restriction
                WHERE card=(SELECT card FROM content.card_version WHERE id=%s)
                AND reason='adverse_report'""",
                (v,),
            ).fetchall() == [("external",)]


def test_F07_AC19_batch_lock_order():
    with connect() as db:
        for name in ("expire_overdue", "record_rights"):
            body = db.execute(
                """SELECT prosrc FROM pg_proc WHERE pronamespace='content'::regnamespace
                AND proname=%s""",
                (name,),
            ).fetchone()[0]
            assert "content.lock_cards(" in body


def test_F07_AC16_separate_authority_and_design():
    root = Path(__file__).resolve().parents[2]
    for name in ("backend/migrations/schema.md", "api/openapi.yaml"):
        assert "Implementation choices" in (root / name).read_text(encoding="utf8")


def test_F07_AC21_no_unscoped_backdated_clearance():
    with connect() as db:
        a, _ = provision(db, "author")
        source = str(uuid4())
        with transaction(db, STAFF):
            bind(db, a)
            dependency(
                db,
                "source",
                dict(
                    id=source,
                    external_key=source,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            decision = restriction(source)
            dependency(db, "rights", decision)
        with transaction(db, "migrator"), rejected(db, STALE):
            db.execute(
                """SELECT content.clear_rights(%s,DATE '2001-01-01','proof','fixture',%s)""",
                (source, decision["id"]),
            )
        with transaction(db, "migrator"), rejected(db, STALE):
            db.execute(
                "SELECT content.clear_rights(%s,DATE '2001-01-01','proof','fixture')", (source,)
            )


def test_F07_AC19_expiry_locks_all_parents_before_any_version():
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from tests.t2_support import WORKER
    from tests.test_t4_fixes import overdue

    with connect() as db, connect() as worker, ThreadPoolExecutor(1) as pool:
        versions = [ready(db)[0], ready(db)[0]]
        for v in versions:
            overdue(db, v)
        first, last = db.execute(
            "SELECT id,card FROM content.card_version WHERE id=ANY(%s) ORDER BY card", (versions,)
        ).fetchall()

        def batch():
            with transaction(worker, WORKER):
                worker.execute("SET LOCAL lock_timeout='8s'")
                return worker.execute("SELECT content.expire_overdue(100)").fetchone()

        with db.transaction():
            db.execute("SELECT FROM content.card WHERE id=%s FOR UPDATE", (last[1],))
            task = pool.submit(batch)
            deadline = monotonic() + 5
            while not db.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (worker.info.backend_pid,)
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
            free = db.execute(
                "SELECT pg_try_advisory_xact_lock_shared(hashtextextended(%s::text,0))", (first[0],)
            ).fetchone()
        assert task.result(timeout=5) == (2,)
        assert free == (True,)


def test_F07_AC21_source_stop_races_publication():
    from tests.test_t4_rights import SEARCH as imported_search
    from tests.test_t4_rights import clear

    with connect() as db:
        a, _ = provision(db, "author", "publisher")
        r, _ = provision(db, "clinical_reviewer")
        src = str(uuid4())
        with transaction(db, STAFF):
            bind(db, a)
            dependency(
                db,
                "source",
                dict(
                    id=src,
                    external_key=src,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            first = restriction(src)
            dependency(db, "rights", first)
            card = draft(db)
            card["fields"]["claims"][0].update(
                uses_disclosure=False,
                evidence=dict(source_version_id=src, passage=LABEL, location=LABEL),
            )
            v = transfer(db, card)
            move(db, v, "submit")
        with transaction(db, "migrator"):
            clear(db, src, first["id"])
        with transaction(db, STAFF):
            bind(db, r)
            move(db, v, "approve", review_date=DUE)
            expected = guard(db, v)

        def publish(conn):
            bind(conn, a)
            conn.execute(
                "SELECT content.move_card(%s,%s)",
                (Jsonb(dict(action="publish", expected=expected)), Jsonb(imported_search)),
            )

        with competing(db, STAFF, publish, STALE):
            with transaction(db, STAFF):
                bind(db, a)
                dependency(db, "rights", restriction(src))
        assert blocked(db, v)
        with transaction(db, STAFF):
            bind(db, a)
            with rejected(db, CHECK):
                move(db, v, "publish", imported_search)
