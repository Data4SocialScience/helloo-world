"""0004: the stop is an immediate decision, not a library-sized transaction."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.content.reads import read_card
from app.records import FamilyScope, Role, family_transaction
from tests.t2_support import REVISION_EXPIRY, STAFF, WORKER, connect, rejected, transaction
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_fixes import SEARCH as COPY_SEARCH
from tests.test_t4_fixes import START, copy_card, overdue, ready
from tests.test_t4_import import CHECK, LABEL, dependency
from tests.test_t4_lifecycle import guard, move
from tests.test_t4_races import competing
from tests.test_t4_rights import DUE, SEARCH, clear, draft, restriction, transfer
from tests.test_t4_routes import successor

pytestmark = pytest.mark.database


def source(db):
    src = str(uuid4())
    dependency(
        db,
        "source",
        dict(
            id=src,
            external_key=src,
            fingerprint="11" * 32,
            capture_hash="22" * 32,
            metadata=dict(citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL),
        ),
    )
    first = restriction(src)
    dependency(db, "rights", first)
    return src, first["id"]


def linked(db, src, rid, route):
    card = draft(db)
    card["fields"].update(
        events=[],
        facets=[],
        contexts=[],
        exclusions=[],
        red_flags=[],
        techniques=[],
        adaptations=[],
        incompatible_cards=[],
    )
    card["fields"]["claims"][0]["wording"] = "i.e. e.g. fixture"
    if route == "situation":
        dependency(
            db,
            "situation_evidence",
            dict(
                id=str(uuid4()),
                source_id=src,
                rights_id=rid,
                situation=card["external_key"],
                passage=LABEL,
                location=LABEL,
            ),
        )
    elif route == "claim":
        card["fields"]["claims"][0].update(
            uses_disclosure=False,
            evidence=dict(source_version_id=src, passage=LABEL, location=LABEL),
        )
    return transfer(db, card)


def published_set(db):
    a, _ = provision(db, "author", "publisher")
    r, _ = provision(db, "clinical_reviewer")
    with transaction(db, STAFF):
        bind(db, a)
        src, first = source(db)
        cards = [linked(db, src, first, route) for route in ("claim", "situation", "independent")]
    with transaction(db, "migrator"):
        allowed = clear(db, src, first)
    with transaction(db, STAFF):
        for vid in cards:
            bind(db, a)
            move(db, vid, "submit")
            bind(db, r)
            move(db, vid, "approve", review_date=DUE)
            bind(db, a)
            move(db, vid, "publish", SEARCH)
    return a, r, src, allowed, cards


def visible(db, cards):
    with family_transaction(db, Role.APP, FamilyScope(uuid4()), REVISION_EXPIRY) as tx:
        return [read_card(tx, v) is not None for v in cards]


def stop(db, src, expected):
    return db.execute("SELECT content.stop_source(%s,%s,'fixture')", (src, expected)).fetchone()[0]


def test_F07_AC21_busy_library_direct_indirect_and_clearance():
    with connect() as db, connect() as busy:
        a, r, src, allowed, cards = published_set(db)
        assert visible(db, cards) == [True] * 3
        with transaction(db, STAFF):
            bind(db, r)
            with rejected(db, DENIED):
                stop(db, src, allowed)
            with rejected(db, DENIED):
                db.execute("SELECT * FROM content.author_impact(%s)", (src,))
            bind(db, a)
            with rejected(db, psycopg.errors.SerializationFailure):
                stop(db, src, uuid4())
            with rejected(db, CHECK):
                db.execute("SELECT content.stop_source(%s,%s,' ')", (src, allowed))
            forged = restriction(src)
            forged["decision"]["flag"] = "author_stop"
            with rejected(db, DENIED):
                dependency(db, "rights", forged)
            assert set(
                db.execute("SELECT version_id,via FROM content.author_impact(%s)", (src,))
            ) == {(cards[0], "claim"), (cards[1], "situation")}
        with busy.transaction():
            busy.execute("SELECT pg_advisory_xact_lock(70408,0)")
            busy.execute("SELECT FROM content.card FOR UPDATE")
            busy.execute("SELECT FROM content.source_revision WHERE id=%s FOR SHARE", (src,))
            with transaction(db, STAFF):
                bind(db, a)
                db.execute("SET LOCAL lock_timeout='200ms'")
                db.execute("SET LOCAL statement_timeout='2s'")
                rid = stop(db, src, allowed)
            assert visible(db, cards) == [False, False, True]
        with transaction(db, WORKER):
            for _ in range(5):
                db.execute("SELECT * FROM content.claim_reconciliation()")
        assert set(
            db.execute(
                """SELECT t.card_version, count(*) FROM content.content_transition t
               JOIN content.reconciliation_request q ON t.id=q.event_id
               WHERE t.card_version=ANY(%s) AND q.cause='rights' AND t.actor_kind='staff'
               GROUP BY t.card_version""",
                (cards,),
            )
        ) == {(cards[0], 1), (cards[1], 1)}
        with transaction(db, "migrator"):
            with rejected(db, psycopg.errors.SerializationFailure):
                clear(db, src, allowed)
            clear(db, src, rid)
        assert visible(db, cards) == [True] * 3


def test_F07_AC08_AC24_withdraw_cannot_lower_prior_safety_proposal():
    with connect() as db:
        v, a, r, _ = ready(db)
        publisher, _ = provision(db, "publisher")
        reviewer, _ = provision(db, "reviewer")
        with transaction(db, STAFF):
            successor(db, v, a, r)
            for person in (publisher, reviewer):
                bind(db, person)
                with rejected(db, DENIED):
                    move(db, v, "withdraw", classification="error", reason=LABEL)
            bind(db, publisher)
            move(db, v, "withdraw", classification="safety", reason=LABEL)


def test_F07_AC04_AC11_signer_and_expiry():
    with connect() as db:
        v, a, _, staff = ready(db)

        def valid():
            with transaction(db, STAFF):
                bind(db, a)
                return db.execute("SELECT content.current_signer_valid(%s)", (v,)).fetchone()[0]

        assert valid()
        with transaction(db, "migrator"):
            db.execute("SELECT content.revoke_staff(%s)", (staff,))
        assert not valid()
        overdue(db, v)
        with transaction(db, WORKER):
            assert db.execute("SELECT content.expire_card(%s)", (v,)).fetchone() == (True,)
        with transaction(db, STAFF):
            bind(db, a)
            move(db, v, "classify", classification="expired_material", reason=LABEL)
            with rejected(db, CHECK):
                move(db, v, "confirm_class", classification="expired_material", reason=LABEL)


def test_F07_AC02_operator_requires_proof():
    with connect() as db, transaction(db, "migrator"), rejected(db, CHECK):
        db.execute("""INSERT INTO content.setting_change
            SELECT gen_random_uuid(),'adverse_report_retention',max(sequence)+1,true,15,
            gen_random_uuid(),now(),'fixture' FROM content.setting_change
            WHERE setting='adverse_report_retention'""")


def test_F07_AC03_identical_concurrent_creations():
    with connect() as db, connect() as second, ThreadPoolExecutor(1) as pool:
        a, _ = provision(db, "author")
        key = uuid4()

        def create(conn):
            bind(conn, a)
            conn.execute("SET LOCAL lock_timeout='8s'")
            return conn.execute(
                "SELECT content.start_item('card',%s,%s,%s,%s)",
                (key, Jsonb(START), b"a" * 32, b"b" * 32),
            ).fetchone()[0]

        def replay():
            with transaction(second, STAFF):
                return create(second)

        with transaction(db, STAFF):
            first = create(db)
            task = pool.submit(replay)
            deadline = monotonic() + 5
            while not db.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (second.info.backend_pid,)
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
        assert task.result(timeout=5) == first
        assert db.execute(
            "SELECT version_id FROM content.creation_receipt WHERE request_id=%s", (key,)
        ).fetchall() == [(first,)]


def test_F07_AC21_stop_overtakes_blocked_clearance():
    with connect() as db, connect() as other, ThreadPoolExecutor(1) as pool:
        a, _, src, allowed, cards = published_set(db)
        with transaction(db, STAFF):
            bind(db, a)
            prior = stop(db, src, allowed)

        def pending():
            with transaction(other, "migrator"):
                other.execute("SET LOCAL lock_timeout='8s'")
                clear(other, src, prior)

        with db.transaction():
            db.execute(
                "SELECT FROM content.card WHERE id="
                "(SELECT card FROM content.card_version WHERE id=%s) FOR UPDATE",
                (cards[0],),
            )
            task = pool.submit(pending)
            deadline = monotonic() + 5
            while not db.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (other.info.backend_pid,)
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
            with transaction(db, STAFF):
                bind(db, a)
                db.execute("SET LOCAL lock_timeout='200ms'")
                stop(db, src, prior)
        with pytest.raises(psycopg.errors.SerializationFailure, match="stale_rights"):
            task.result(timeout=5)
        assert visible(db, cards) == [False, False, True]


def test_F07_AC21_stop_with_thousand_citations():
    with connect() as db:
        a, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, a)
            src, first = source(db)
        with db.transaction(force_rollback=True):
            for _ in range(20):
                with transaction(db, STAFF):
                    bind(db, a)
                    for _ in range(50):
                        linked(db, src, first, "claim")
            with transaction(db, STAFF):
                bind(db, a)
                assert db.execute(
                    "SELECT count(*) FROM content.author_impact(%s)", (src,)
                ).fetchone() == (1000,)
                db.execute("SET LOCAL statement_timeout='2s'")
                stop(db, src, first)


def test_F07_AC08_AC24_second_approval_cannot_bypass_safety():
    with connect() as db:
        v, a, r, _ = ready(db)
        publisher, _ = provision(db, "publisher")
        with transaction(db, STAFF):
            bind(db, a)
            safety = copy_card(db, v)
            ordinary = copy_card(db, v)
            for candidate, classification in ((ordinary, "error"), (safety, "safety")):
                bind(db, a)
                move(db, candidate, "submit")
                bind(db, r)
                move(db, candidate, "approve", review_date=DUE, classification=classification)
            bind(db, publisher)
            before = guard(db, v)
            with rejected(db, DENIED):
                move(db, ordinary, "publish", COPY_SEARCH, replaces=before, classification="error")
            assert guard(db, v) == before
            move(db, safety, "publish", COPY_SEARCH, replaces=before, classification="safety")
            assert guard(db, safety)["state"] == "published"


def test_F07_AC21_uncommitted_stop_orders_clearance_and_bounds_reason():
    with connect() as db:
        a, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, a)
            src, first = source(db)
        sql = "SELECT content.stop_source(%s,%s,%s)"

        def pending(conn):
            clear(conn, src, first)

        with competing(db, "migrator", pending, psycopg.errors.SerializationFailure):
            with transaction(db, STAFF):
                bind(db, a)
                with rejected(db, CHECK):
                    db.execute(sql, (src, first, "x" * 501))
                rid = db.execute(sql, (src, first, "x" * 500)).fetchone()[0]
        assert db.execute(
            "SELECT id FROM content.rights_revision WHERE source_id=%s "
            "ORDER BY sequence DESC LIMIT 1",
            (src,),
        ).fetchone() == (rid,)
