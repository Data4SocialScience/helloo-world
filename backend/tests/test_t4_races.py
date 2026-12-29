"""Q8.6. Hold the first transaction open until PostgreSQL confirms the wait."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from time import monotonic
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import APP, STAFF, Sample, connect, rejected, transaction
from tests.test_t4_database import bind, provision
from tests.test_t4_fixes import DUE, SEARCH, make_card
from tests.test_t4_lifecycle import guard, move

pytestmark = pytest.mark.database


@contextmanager
def competing(first, role, operation, error, *, family=None, reason=None):
    with connect() as second, ThreadPoolExecutor(1) as pool:

        def lose():
            with transaction(second, role, family):
                second.execute("SET LOCAL lock_timeout='8s'")
                with rejected(second, error, reason):
                    operation(second)

        with first.transaction():
            yield
            task = pool.submit(lose)
            deadline = monotonic() + 5
            while not first.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))",
                (second.info.backend_pid,),
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
        task.result(timeout=5)


def test_F07_AC01_AC02_provisioning_races_family_creation():
    with connect() as db:
        for staff_first in (True, False):
            sample = Sample()

            def reserve(conn, sample=sample):
                conn.execute(
                    "SELECT content.provision_staff(%s,%s,ARRAY['author'])",
                    (sample.staff, sample.subject),
                )

            if staff_first:
                with competing(
                    db,
                    APP,
                    sample.start,
                    psycopg.errors.CheckViolation,
                    family=sample.family,
                    reason="reserved_staff_subject",
                ):
                    with transaction(db, "migrator"):
                        reserve(db)
            else:
                with competing(
                    db,
                    "migrator",
                    reserve,
                    psycopg.errors.CheckViolation,
                    reason="existing_family_subject",
                ):
                    with transaction(db, APP, sample.family):
                        sample.start(db)
            with transaction(db, APP, sample.family):
                assert db.execute(
                    "SELECT content.staff_reserved(%s)", (sample.subject,)
                ).fetchone() == (staff_first,)
                assert db.execute(
                    "SELECT subject FROM family.account WHERE subject=%s", (sample.subject,)
                ).fetchall() == ([] if staff_first else [(sample.subject,)])


def test_F07_AC02_AC07_revocation_races_approval():
    with connect() as db:
        author, _ = provision(db, "author")
        reviewer, staff = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, author)
            version = make_card(db, author)
            move(db, version, "submit")

        def approve(conn):
            bind(conn, reviewer)
            move(conn, version, "approve", review_date=DUE)

        with competing(db, STAFF, approve, psycopg.errors.InsufficientPrivilege):
            with transaction(db, "migrator"):
                db.execute("SELECT content.revoke_staff(%s)", (staff,))
        with transaction(db, STAFF):
            bind(db, author)
            assert guard(db, version)["state"] == "in_review"
            assert not db.execute(
                "SELECT FROM content.review_approval WHERE card_version=%s", (version,)
            ).fetchall()


def test_F07_AC08_AC21_hold_races_publication():
    with connect() as db:
        author, _ = provision(db, "author", "publisher")
        reviewer, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, author)
            version = make_card(db, author)
            move(db, version, "submit")
        with transaction(db, STAFF):
            bind(db, reviewer)
            move(db, version, "approve", review_date=DUE)
            expected = guard(db, version)

        def publish(conn):
            bind(conn, author)
            conn.execute(
                "SELECT content.move_card(%s,%s)",
                (Jsonb({"action": "publish", "expected": expected}), Jsonb(SEARCH)),
            )

        with competing(db, STAFF, publish, psycopg.errors.SerializationFailure):
            with transaction(db, STAFF):
                bind(db, reviewer)
                db.execute(
                    "SELECT content.hold_card(%s,'fixture',NULL,NULL,'hold')", (Jsonb(expected),)
                )
        with transaction(db, STAFF):
            bind(db, author)
            assert guard(db, version)["state"] == "approved"
            assert db.execute("SELECT content.blocked(%s)", (version,)).fetchone() == (True,)
            with rejected(db, psycopg.errors.CheckViolation):
                move(db, version, "publish", SEARCH)
        with transaction(db, APP, uuid4()):
            assert not db.execute(
                "SELECT FROM content.card_search WHERE card_version=%s", (version,)
            ).fetchall()
