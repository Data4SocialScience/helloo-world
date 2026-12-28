"""T4 database acceptance. Run on the disposable PG17 cluster only."""

from uuid import uuid4

import psycopg
import pytest

from tests.t2_support import APP, STAFF, WORKER, connect, rejected, transaction

pytestmark = pytest.mark.database
DENIED = psycopg.errors.InsufficientPrivilege


def provision(db, *permissions):
    subject, staff = uuid4(), uuid4()
    with transaction(db, "migrator"):
        db.execute(
            "SELECT content.provision_staff(%s,%s,%s,ARRAY[3])", (staff, subject, list(permissions))
        )
    return subject, staff


def bind(db, subject):
    db.execute("SELECT set_config('app.staff_subject',%s,true)", (str(subject),))


def test_F07_AC01_AC02_staff_boundary_and_revocation():
    with connect() as db:
        subject, staff = provision(db, "author")
        with transaction(db, APP):
            assert db.execute("SELECT content.staff_reserved(%s)", (subject,)).fetchone() == (True,)
            with rejected(db, DENIED):
                db.execute("SELECT * FROM content.current_staff()")
        with transaction(db, STAFF):
            with rejected(db, DENIED):
                db.execute("SELECT content.actor()")
            bind(db, subject)
            assert db.execute("SELECT content.actor('author')").fetchone() == (staff,)
            with rejected(db, DENIED):
                db.execute("SELECT content.actor('publisher')")
            with rejected(db, DENIED):
                db.execute("SELECT * FROM content.staff")
        with transaction(db, "migrator"):
            db.execute("SELECT content.revoke_staff(%s)", (staff,))
        with transaction(db, STAFF):
            bind(db, subject)
            with rejected(db, DENIED):
                db.execute("SELECT content.actor()")
        with transaction(db, APP):
            assert db.execute("SELECT content.staff_reserved(%s)", (subject,)).fetchone() == (True,)


def test_F07_AC02_no_view_or_membership_escape():
    with connect() as db:
        for role in (APP, STAFF, WORKER):
            assert not db.execute(
                """SELECT rolname FROM pg_roles WHERE rolname<>%s
                   AND pg_has_role(%s,oid,'MEMBER')""",
                (role, role),
            ).fetchall()
            assert not db.execute(
                """SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE c.relkind IN ('v','m') AND n.nspname NOT IN
                       ('information_schema','pg_catalog')
                   AND has_schema_privilege(%s,n.oid,'USAGE')
                   AND has_any_column_privilege(%s,c.oid,'SELECT')""",
                (role, role),
            ).fetchall()


def test_F07_AC07_AC14_AC16_AC21_protected_writes():
    with connect() as db, transaction(db, STAFF):
        for statement in (
            "UPDATE content.card SET serving_hold=false",
            "UPDATE content.card_version SET lifecycle='published'",
            "INSERT INTO content.content_transition DEFAULT VALUES",
            "UPDATE content.asset SET approval_state='approved'",
        ):
            with rejected(db, DENIED):
                db.execute(statement)


def test_F07_AC21_worker_denied_hold_and_staff_denied_queue():
    with connect() as db:
        with transaction(db, WORKER), rejected(db, DENIED):
            db.execute("SELECT content.hold_card(NULL,NULL,NULL,NULL,NULL)")
        with transaction(db, STAFF), rejected(db, DENIED):
            db.execute("SELECT content.claim_reconciliation()")


def test_F07_AC19_two_sessions_share_then_exclude():
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from tests.t2_support import Sample

    sample = Sample()
    sample.content()
    with connect() as reader, connect() as writer, ThreadPoolExecutor(1) as pool:
        key = (sample.card_version,)
        writer_pid = writer.info.backend_pid
        with transaction(reader, APP, sample.family):
            reader.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended(%s::text,0))", key)

            def stop():
                with transaction(writer, "content_writer"):
                    writer.execute("SET LOCAL lock_timeout='8s'")
                    writer.execute("SELECT content.lock_card(%s)", (sample.card,))
                    writer.execute(
                        """UPDATE content.card_version SET lifecycle='withdrawn'
                                   WHERE id=%s""",
                        key,
                    )

            task = pool.submit(stop)
            deadline = monotonic() + 5
            while not reader.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))",
                (writer_pid,),
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
        task.result(timeout=5)
        writer_pid = writer.info.backend_pid
        with transaction(reader, APP, sample.family):
            reader.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended(%s::text,0))", key)
            assert not reader.execute(
                "SELECT FROM content.card_version WHERE id=%s AND lifecycle<>'withdrawn'", key
            ).fetchall()


def test_F07_AC01_AC02_owner_execution_boundaries():
    from tests.t2_support import Sample

    with connect() as db:
        sample = Sample()
        with transaction(db, APP, sample.family):
            sample.start(db)
        with transaction(db, "migrator"), rejected(db, psycopg.errors.CheckViolation):
            db.execute(
                "SELECT content.provision_staff(%s,%s,ARRAY['author'])", (uuid4(), sample.subject)
            )
        subject, staff = provision(db, "author")
        with transaction(db, "migrator"):
            db.execute("SELECT content.set_staff_permissions(%s,ARRAY['publisher'])", (staff,))
        with transaction(db, STAFF):
            bind(db, subject)
            assert db.execute("SELECT * FROM content.current_staff()").fetchone()[0] == staff
            assert db.execute("SELECT content.actor('publisher')").fetchone() == (staff,)
        with transaction(db, APP):
            db.execute("SELECT ops.log_gap('synthetic','5_8','unclear')")
        for role in (APP, WORKER, STAFF):
            with transaction(db, role):
                for query in (
                    "SELECT content.provision_staff(NULL,NULL,NULL)",
                    "SELECT content.revoke_staff(NULL)",
                    "SELECT content.set_staff_permissions(NULL,NULL)",
                ):
                    with rejected(db, DENIED):
                        db.execute(query)
