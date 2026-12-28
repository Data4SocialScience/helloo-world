"""F07 lifecycle checks on the disposable test database."""

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import STAFF, WORKER, connect, rejected, transaction
from tests.test_t4_database import bind, provision

pytestmark = pytest.mark.database
DENIED = psycopg.errors.InsufficientPrivilege


def test_F07_AC04_AC05_draft_guard_and_contributor_history():
    start = {
        "title": "fixture",
        "content_class": 3,
        "age_min_months": 60,
        "age_max_months": 191,
        "placeholder": False,
        "synthetic": True,
    }
    digest = b"a" * 32
    with connect() as db:
        author, first = provision(db, "author")
        editor, second = provision(db, "author", "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, author)
            version = db.execute(
                "SELECT content.create_card(%s,%s)", (Jsonb(start), digest)
            ).fetchone()[0]
            guard = {
                "version_id": str(version),
                "revision": 1,
                "hash": digest.hex(),
                "state": "draft",
            }
            fields = db.execute(
                "SELECT fields FROM content.draft_revision WHERE card_version=%s", (version,)
            ).fetchone()[0]
            with rejected(db, DENIED):
                db.execute("SELECT content.expire_card(%s)", (version,))
            with rejected(db, DENIED):
                db.execute("DELETE FROM content.draft_revision WHERE card_version=%s", (version,))
        with transaction(db, STAFF):
            bind(db, editor)
            fields["title"] = "fixture two"
            save = "SELECT content.save_card(%s,%s,%s)"
            db.execute(save, (Jsonb(guard), Jsonb(fields), b"b" * 32))
            with rejected(db, psycopg.errors.SerializationFailure):
                db.execute(save, (Jsonb(guard), Jsonb(fields), b"c" * 32))
            rows = db.execute(
                """SELECT revision,fields->>'title' FROM content.draft_revision
                   WHERE card_version=%s ORDER BY revision""",
                (version,),
            ).fetchall()
            assert rows == [(1, "fixture"), (2, "fixture two")]
            assert {
                row[0]
                for row in db.execute(
                    "SELECT staff_id FROM content.contributor WHERE card_version=%s", (version,)
                )
            } == {first, second}
        with transaction(db, WORKER):
            assert db.execute("SELECT content.expire_card(%s)", (version,)).fetchone() == (False,)
            with rejected(db, DENIED):
                db.execute("SELECT content.create_card(%s,%s)", (Jsonb(start), digest))
