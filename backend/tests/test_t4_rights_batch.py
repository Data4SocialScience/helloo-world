"""Check the rights batch with a real second connection."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from uuid import uuid4

import pytest

from tests.t2_support import STAFF, connect, transaction
from tests.test_t4_database import bind, provision
from tests.test_t4_import import LABEL, dependency
from tests.test_t4_rights import clear, draft, restriction, transfer


@pytest.mark.database
def test_F07_AC19_AC21_source_batch_locks_both_parents_before_versions():
    with connect() as db, connect() as other, ThreadPoolExecutor(1) as pool:
        author, _ = provision(db, "author")
        src = str(uuid4())
        first = restriction(src)
        versions = []
        with transaction(db, STAFF):
            bind(db, author)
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
            dependency(db, "rights", first)
            for indirect in (True, False):
                card = draft(db)
                if indirect:
                    dependency(
                        db,
                        "situation_evidence",
                        dict(
                            id=str(uuid4()),
                            source_id=src,
                            rights_id=first["id"],
                            situation=card["external_key"],
                            passage=LABEL,
                            location=LABEL,
                        ),
                    )
                else:
                    card["fields"]["claims"][0].update(
                        uses_disclosure=False,
                        evidence=dict(source_version_id=src, passage=LABEL, location=LABEL),
                    )
                versions.append(transfer(db, card))
        with transaction(db, "migrator"):
            clear(db, src, first["id"])
        first_row, last_row = db.execute(
            "SELECT id,card,revision FROM content.card_version WHERE id=ANY(%s) ORDER BY card",
            (versions,),
        ).fetchall()

        def restrict():
            with transaction(other, STAFF):
                bind(other, author)
                other.execute("SET LOCAL lock_timeout='8s'")
                dependency(other, "rights", restriction(src))

        with db.transaction():
            db.execute("SELECT FROM content.card WHERE id=%s FOR UPDATE", (last_row[1],))
            pending = pool.submit(restrict)
            deadline = monotonic() + 5
            while not db.execute(
                "SELECT pg_backend_pid()=ANY(pg_blocking_pids(%s))", (other.info.backend_pid,)
            ).fetchone()[0]:
                assert monotonic() < deadline and not pending.done()
            assert db.execute(
                "SELECT pg_try_advisory_xact_lock_shared(hashtextextended(%s::text,0))",
                (first_row[0],),
            ).fetchone() == (True,)
        pending.result(timeout=5)
        with transaction(db, STAFF):
            bind(db, author)
            for version, _, old_revision in (first_row, last_row):
                assert db.execute(
                    "SELECT content.blocked(id),revision FROM content.card_version WHERE id=%s",
                    (version,),
                ).fetchone() == (True, old_revision + 1)
