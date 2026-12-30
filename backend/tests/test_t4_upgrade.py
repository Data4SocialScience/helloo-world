"""Q9 and minor 4. Exercise the real migrations on a populated PG17 database."""

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from tests.t2_support import APP, DIGEST, NOW, STAFF, Sample, connect, insert, transaction

pytestmark = pytest.mark.database
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def migrate(db, filename):
    with transaction(db, "migrator"):
        db.execute((MIGRATIONS / filename).read_text(encoding="utf-8"))
        db.execute("INSERT INTO app.schema_migrations(version) VALUES (%s)", (filename,))


def seed_card(db, sample, held):
    asset = uuid4()
    insert(
        db,
        "content.asset",
        id=asset,
        asset_id=uuid4(),
        kind="card",
        version=1,
        hash=DIGEST,
        placeholder=False,
        synthetic=False,
        approval_state="approved",
        approver_role="reviewer",
        approver_staff_id=sample.staff,
        approved_at=NOW,
        review_date=NOW.date(),
    )
    insert(
        db,
        "content.card",
        id=sample.card,
        permanent_placeholder=False,
        serving_hold=held,
        reason="adverse_report" if held else None,
    )
    insert(
        db,
        "content.card_version",
        id=sample.card_version,
        card=sample.card,
        version=1,
        asset=asset,
        lifecycle="published",
        reviewer_id=sample.staff,
        review_date=NOW.date(),
        general_variant="general",
        permitted_adaptations=[],
    )


def family_rows(db, sample):
    with transaction(db, APP, sample.family):
        return {
            table: db.execute(
                sql.SQL("SELECT * FROM family.{}").format(sql.Identifier(table))
            ).fetchall()
            for table in (
                "family",
                "account",
                "caregiver",
                "consent",
                "child",
                "conversation",
                "message",
            )
        }


def test_F07_AC21_populated_upgrade_quarantines_legacy_cards_and_preserves_hold():
    name = "t4_upgrade_" + uuid4().hex
    identifier = sql.Identifier(name)
    with connect() as admin:
        assert admin.info.user == "postgres" and admin.info.server_version // 10000 == 17
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(identifier))
        try:
            with psycopg.connect(
                os.environ["NON_MIGRATOR_DATABASE_URL"], dbname=name, autocommit=True
            ) as db:
                # Recreate database-local bootstrap. Roles already exist.
                db.execute("""
                    ALTER DEFAULT PRIVILEGES FOR ROLE migrator
                        REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
                    ALTER DEFAULT PRIVILEGES FOR ROLE migrator REVOKE USAGE ON TYPES FROM PUBLIC;
                    CREATE SCHEMA extensions;
                    CREATE EXTENSION vector WITH SCHEMA extensions;
                    GRANT USAGE ON SCHEMA extensions TO
                        migrator, app_runtime, staff_runtime, content_writer;
                    GRANT USAGE ON TYPE extensions.vector TO
                        migrator, app_runtime, staff_runtime, content_writer;
                    CREATE SCHEMA app AUTHORIZATION migrator;
                    CREATE SCHEMA family AUTHORIZATION migrator;
                    CREATE SCHEMA content AUTHORIZATION migrator;
                    CREATE SCHEMA ops AUTHORIZATION migrator;
                    CREATE SCHEMA signup AUTHORIZATION migrator;
                """)
                with transaction(db, "migrator"):
                    db.execute(
                        "CREATE TABLE app.schema_migrations(version text PRIMARY KEY, "
                        "applied_at timestamptz NOT NULL DEFAULT now())"
                    )
                migrate(db, "0001_foundation.sql")
                migrate(db, "0002_onboarding.sql")
                plain, held = Sample(), Sample()
                with transaction(db, STAFF):
                    seed_card(db, plain, False)
                    seed_card(db, held, True)
                with transaction(db, APP, plain.family):
                    plain.start(db)
                    plain.add_message(db, plain.message, plain.key)
                    assert db.execute(
                        "SELECT id FROM content.card_version WHERE id=%s", (plain.card_version,)
                    ).fetchone()
                before = family_rows(db, plain)
                assert all(before.values())
                migrate(db, "0003_content.sql")
                assert family_rows(db, plain) == before
                with transaction(db, APP, plain.family):
                    assert db.execute(
                        "SELECT family.signed_in_family(%s)", (plain.subject,)
                    ).fetchone() == (plain.family,)
                    for sample in (plain, held):
                        assert db.execute(
                            "SELECT content.blocked(%s)", (sample.card_version,)
                        ).fetchone() == (True,)
                with transaction(db, "content_writer"):
                    for sample in (plain, held):
                        assert db.execute(
                            """
                            SELECT v.revision, v.lifecycle, EXISTS (
                                SELECT FROM content.serving_restriction h
                                WHERE h.card=v.card AND h.all_versions
                                  AND NOT EXISTS (SELECT FROM content.resolution r
                                                  WHERE r.restriction=h.id)
                            )
                            FROM content.card_version v WHERE v.id=%s
                        """,
                            (sample.card_version,),
                        ).fetchone() == (None, "published", True)
                    assert db.execute(
                        "SELECT serving_hold,reason FROM content.card WHERE id=%s", (held.card,)
                    ).fetchone() == (True, "adverse_report")
                check_0004_upgrade(db)
                assert family_rows(db, plain) == before
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


def check_0004_upgrade(db):
    from tests.test_t4_database import bind
    from tests.test_t4_fixes import hold
    from tests.test_t4_import import dependency
    from tests.test_t4_rights import restriction
    from tests.test_t4_split import published_set, visible

    author, clinician, src, _, cards = published_set(db)
    with transaction(db, STAFF):
        bind(db, clinician)
        issue = hold(db, cards[2])
        bind(db, author)
        decision = restriction(src)
        dependency(db, "rights", decision)
    active = ready_for_upgrade(db)
    versions = [*cards, active]
    query = """SELECT id,lifecycle,revision,reviewer_id FROM content.card_version
               WHERE id=ANY(%s) ORDER BY id"""
    before = db.execute(query, (versions,)).fetchall()
    assert len(before) == 4 and all(row[1] == "published" for row in before)
    assert visible(db, versions) == [False, False, False, True]
    migrate(db, "0004_library.sql")
    assert db.execute(query, (versions,)).fetchall() == before
    assert visible(db, versions) == [False, False, False, True]
    with transaction(db, STAFF):
        bind(db, author)
        assert db.execute(
            "SELECT id::text FROM content.rights_revision WHERE source_id=%s "
            "ORDER BY sequence DESC LIMIT 1",
            (src,),
        ).fetchone() == (decision["id"],)
        assert db.execute(
            "SELECT id FROM content.serving_restriction WHERE id=%s", (issue,)
        ).fetchone() == (issue,)


def ready_for_upgrade(db):
    from tests.test_t4_fixes import ready

    return ready(db)[0]
