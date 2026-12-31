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


def test_F07_AC02_every_owner_function_has_explicit_callers():
    # Each is exercised with its real caller here or in the lifecycle, import
    # and T3 tests. A new definer requires a new explicit permission decision.
    allowed = {
        "family.signed_in_family": {APP},
        # 0006, founder 31 Dec: a background job may read the one message it is for.
        "family.job_message_text": {WORKER},
        "ops.log_gap": {APP},
        "content.staff_reserved": {APP},
        "content.current_staff": {STAFF},
        "content.actor": {STAFF},
        "content.valid_signer": set(),
        "content.provision_staff": set(),
        "content.revoke_staff": set(),
        "content.set_staff_permissions": set(),
        "content.create_card": {STAFF},
        "content.save_card": {STAFF},
        "content.move_card": {STAFF},
        "content.hold_card": {STAFF},
        "content.blocked": {APP, STAFF},
        "content.add_dependency": {STAFF},
        "content.clear_rights": set(),
        "content.stop_source": {STAFF},
        "content.start_item": {STAFF},
        "content.current_signer_valid": {STAFF},
        "content.author_impact": {STAFF},
        "content.stop_card_rights": {STAFF},
        "content.clear_card_rights": set(),
        "content.import_drafts": {STAFF},
        "content.review_asset": {STAFF},
        "content.expire_card": {WORKER},
        "content.expire_overdue": {WORKER},
        "content.claim_reconciliation": {WORKER},
        "content.finish_reconciliation": {WORKER},
    }
    with connect() as db:
        actual = {}
        for oid, name, config, login, bypass, superuser in db.execute(
            """SELECT p.oid,n.nspname||'.'||p.proname,p.proconfig,r.rolcanlogin,
                   r.rolbypassrls,r.rolsuper FROM pg_proc p
               JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner
               WHERE p.prosecdef AND n.nspname IN ('family','content','ops','app','signup')"""
        ).fetchall():
            assert not bypass and not superuser
            assert name == "ops.log_gap" or not login
            assert config == ["search_path=pg_catalog, pg_temp"]
            assert name not in actual
            actual[name] = {
                role
                for role in (APP, STAFF, WORKER, "anon", "authenticated", "service_role")
                if db.execute(
                    "SELECT has_function_privilege(%s,%s,'EXECUTE')", (role, oid)
                ).fetchone()[0]
            }
        assert actual == allowed


def test_F07_AC01_nonpublisher_cannot_impersonate_switch_actor():
    from tests.t2_support import Sample

    with connect() as db:
        author, staff = provision(db, "author")
        publisher, other = provision(db, "publisher")
        sample = Sample()
        sample.content(approved=False)
        for subject, claimed in ((author, staff), (publisher, staff)):
            with transaction(db, STAFF):
                bind(db, subject)
                with rejected(db, DENIED):
                    db.execute(
                        """INSERT INTO content.preview_exception
                        (id,card_version,sequence,allowed,changed_by,changed_at,reason)
                        VALUES (%s,%s,1,true,%s,now(),'fixture')""",
                        (uuid4(), sample.card_version, claimed),
                    )
        assert staff != other
