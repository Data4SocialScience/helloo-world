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
