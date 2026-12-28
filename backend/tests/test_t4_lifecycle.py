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


def guard(db, version):
    revision, digest, state = db.execute(
        """SELECT v.revision,encode(a.hash,'hex'),v.lifecycle
           FROM content.card_version v JOIN content.asset a ON a.id=v.asset WHERE v.id=%s""",
        (version,),
    ).fetchone()
    return {"version_id": str(version), "revision": revision, "hash": digest, "state": state}


def move(db, version, action, search=None, **params):
    request = {"action": action, "expected": guard(db, version), **params}
    db.execute(
        "SELECT content.move_card(%s,%s)", (Jsonb(request), Jsonb(search) if search else None)
    )


def test_F07_AC04_AC05_AC07_AC08_AC11_AC19_AC24_review_cycles_and_atomic_replacement():
    start = {
        "title": "fixture",
        "content_class": 3,
        "age_min_months": 60,
        "age_max_months": 191,
        "placeholder": False,
        "synthetic": False,
    }
    digest = b"b" * 32
    search = {"hash": digest.hex(), "model": 1, "input_hash": "ab" * 32, "embedding": [1, 2]}
    due = "2099-01-01"
    with connect() as db:
        author, _ = provision(db, "author", "clinical_reviewer", "publisher")
        reviewer, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, author)
            version = db.execute(
                "SELECT content.create_card(%s,%s)", (Jsonb(start), b"a" * 32)
            ).fetchone()[0]
            fields = db.execute(
                "SELECT fields FROM content.draft_revision WHERE card_version=%s", (version,)
            ).fetchone()[0]
            fields.update(
                licence="fixture",
                disclosure="fixture",
                claims=[
                    {
                        "number": 1,
                        "kind": "action",
                        "variant": "general",
                        "wording": "fixture",
                        "locked": True,
                        "uses_disclosure": True,
                    }
                ],
                variants=[{"variant": "general", "conditions": []}],
                examples=["fixture"],
            )
            db.execute(
                "SELECT content.save_card(%s,%s,%s)",
                (Jsonb(guard(db, version)), Jsonb(fields), digest),
            )
            move(db, version, "submit")
            old_guard = guard(db, version)
            with rejected(db, DENIED):
                move(db, version, "approve", review_date=due)
        with transaction(db, STAFF):
            bind(db, reviewer)
            move(db, version, "approve", review_date=due)
            move(db, version, "return_to_draft", reason="fixture")
        with transaction(db, STAFF):
            bind(db, author)
            move(db, version, "submit")
        with transaction(db, STAFF):
            bind(db, reviewer)
            with rejected(db, psycopg.errors.SerializationFailure):
                db.execute(
                    "SELECT content.move_card(%s)",
                    (Jsonb({"expected": old_guard, "action": "approve", "review_date": due}),),
                )
            move(db, version, "approve", review_date=due)
            assert db.execute(
                "SELECT cycle FROM content.review_approval WHERE card_version=%s ORDER BY cycle",
                (version,),
            ).fetchall() == [(1,), (2,)]
        with transaction(db, STAFF):
            bind(db, author)
            move(db, version, "publish", search)
            predecessor = guard(db, version)
            copy = db.execute(
                "SELECT content.create_card(%s,%s)",
                (Jsonb({**start, "copy_from": predecessor}), digest),
            ).fetchone()[0]
            assert guard(db, version) == predecessor
            move(db, copy, "submit")
        with transaction(db, STAFF):
            bind(db, reviewer)
            move(db, copy, "approve", review_date=due, classification="superseded_material")
        with transaction(db, STAFF):
            bind(db, author)
            replacement = {"replaces": predecessor, "classification": "superseded_material"}
            with rejected(db, psycopg.errors.CheckViolation):
                move(db, copy, "publish", {**search, "hash": "a" * 64}, **replacement)
            assert guard(db, version) == predecessor
            assert guard(db, copy)["state"] == "approved"
            move(db, copy, "publish", search, **replacement)
            assert guard(db, version)["state"] == "withdrawn"
            assert guard(db, copy)["state"] == "published"
            with rejected(db, psycopg.errors.CheckViolation):
                move(db, version, "withdraw", reason="fixture", classification="error")
        from tests.t2_support import APP

        with transaction(db, APP):
            result = db.execute(
                """SELECT runtime_fields FROM content.draft_revision
               WHERE card_version=%s""",
                (copy,),
            ).fetchone()[0]
            assert result["title"] == "fixture" and "notes" not in result
            with rejected(db, DENIED):
                db.execute("SELECT fields FROM content.draft_revision")
            assert db.execute(
                "SELECT card_version FROM content.card_search WHERE card_version IN (%s,%s)",
                (version, copy),
            ).fetchall() == [(copy,)]
        with transaction(db, STAFF):
            bind(db, reviewer)
            db.execute(
                "SELECT content.hold_card(%s,'fixture',NULL,NULL,'hold')", (Jsonb(guard(db, copy)),)
            )
        with transaction(db, APP):
            for query in [
                "SELECT id FROM content.card_claim WHERE card_version=%s",
                "SELECT card_version FROM content.card_search WHERE card_version=%s",
                "SELECT runtime_fields FROM content.draft_revision WHERE card_version=%s",
            ]:
                assert not db.execute(query, (copy,)).fetchall()
        # A hold is not a withdrawal. The publisher can still stop the version.
        assert_ordered_withdrawal(db, author, copy)


def assert_ordered_withdrawal(reader, publisher, version):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from tests.t2_support import APP

    key = (version,)
    lock = "SELECT pg_advisory_xact_lock_shared(hashtextextended(%s::text,0))"
    with connect() as writer, ThreadPoolExecutor(1) as pool:
        writer_pid = writer.info.backend_pid

        def withdraw():
            with transaction(writer, STAFF):
                bind(writer, publisher)
                writer.execute("SET LOCAL lock_timeout='8s'")
                move(writer, version, "withdraw", reason="fixture", classification="error")

        with transaction(reader, APP):
            reader.execute(lock, key)
            task = pool.submit(withdraw)
            deadline = monotonic() + 5
            while not reader.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (writer_pid,)
            ).fetchone()[0]:
                assert monotonic() < deadline and not task.done()
            assert reader.execute(
                "SELECT lifecycle FROM content.card_version WHERE id=%s", key
            ).fetchone() == ("published",)
        task.result(timeout=5)
        with transaction(reader, APP):
            reader.execute(lock, key)
            assert not reader.execute(
                "SELECT FROM content.card_version WHERE id=%s AND lifecycle<>'withdrawn'", key
            ).fetchall()
        with transaction(reader, STAFF):
            bind(reader, publisher)
            assert guard(reader, version)["state"] == "withdrawn"
