"""Synthetic imports, authority and reconciliation. No application content."""

from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import APP, STAFF, WORKER, Sample, connect, rejected, transaction
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_lifecycle import guard

pytestmark = pytest.mark.database
CHECK = psycopg.errors.CheckViolation
LABEL = "PLACEHOLDER_UNREVIEWED"


def dependency(db, kind, doc):
    db.execute("SELECT content.add_dependency(%s,%s)", (kind, Jsonb(doc)))


def item(db):
    key = str(uuid4())
    dependency(db, "situation", dict(id=key, external_key=key, fingerprint="01" * 32, fields={}))
    return dict(
        external_key=key,
        version=1,
        fingerprint="02" * 32,
        status="held",
        editors=[],
        issues=[{"reference": "test", "reason": LABEL}],
        fields=dict(
            situation_version_id=key,
            age_min_months=60,
            age_max_months=191,
            title=LABEL,
            content_class=3,
            licence=LABEL,
            disclosure=LABEL,
            variants=[{"variant": "general", "conditions": []}],
            examples=[LABEL],
            claims=[
                dict(
                    number=1,
                    kind="action",
                    variant="general",
                    wording=LABEL,
                    locked=True,
                    uses_disclosure=True,
                )
            ],
            conditions=[],
        ),
    )


def test_F07_AC03_AC16_AC21_import_replay_and_hold_precedence():
    receipt = uuid4()
    with connect() as db:
        author, _ = provision(db, "author", "publisher")
        clinician, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, author)
            a, b = item(db), item(db)
            b["fields"]["claims"][0]["locked"] = False

            def submit(items, digest=b"a" * 32):
                return db.execute(
                    "SELECT content.import_drafts(%s,%s,%s)", (receipt, digest, Jsonb(items))
                ).fetchone()[0]

            with rejected(db, CHECK):
                submit([a, b])
            assert not db.execute(
                "SELECT FROM content.import_receipt WHERE id=%s", (receipt,)
            ).fetchall()
            assert submit([a]) == submit([a]) == receipt
            with rejected(db, psycopg.errors.UniqueViolation):
                submit([{**a, "status": "clear", "issues": []}])
            with rejected(db, psycopg.errors.UniqueViolation):
                submit([a], b"b" * 32)
            version, issue = db.execute(
                """SELECT i.card_version,h.id FROM content.import_item i
                 JOIN content.card_version v ON v.id=i.card_version
                 JOIN content.serving_restriction h ON h.card=v.card
                 WHERE i.external_key=%s""",
                (a["external_key"],),
            ).fetchone()

            def blocked():
                return db.execute("SELECT content.blocked(%s)", (version,)).fetchone()[0]

            def hold(lift=None):
                return db.execute(
                    "SELECT content.hold_card(%s,%s,NULL,%s,%s)",
                    (Jsonb(guard(db, version)), LABEL, lift, "lift_hold" if lift else "hold"),
                ).fetchone()[0]

            assert blocked()
            with rejected(db, DENIED):
                hold(issue)
        with transaction(db, STAFF):
            bind(db, clinician)
            second = hold()
            hold(issue)
            assert blocked()
            hold(second)
            assert not blocked()
            assert guard(db, version)["state"] == "draft"
        with transaction(db, STAFF):
            bind(db, author)
            assert submit([a]) == receipt and not blocked()
        with transaction(db, WORKER):
            job = db.execute("SELECT * FROM content.claim_reconciliation()").fetchone()
            assert job and job[4]
            with rejected(db, CHECK):
                db.execute("SELECT content.finish_reconciliation(%s,%s)", (job[0], uuid4()))
            db.execute("SELECT content.finish_reconciliation(%s,%s)", (job[0], job[4]))
            with rejected(db, DENIED):
                db.execute("SELECT * FROM content.reconciliation_request")


def test_F07_AC04_AC14_AC16_question_version_and_approver():
    vid = uuid4()
    key = str(vid)
    with connect() as db:
        author, _ = provision(db, "author", "clinical_reviewer")
        reviewer, _ = provision(db, "clinical_reviewer")
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (key,)
            )
        with transaction(db, STAFF):
            bind(db, author)
            fact = dict(
                id=key,
                fact=str(uuid4()),
                key=key,
                version=1,
                definition=LABEL,
                value_type="boolean",
            )
            dependency(db, "fact", fact)
            body = dict(
                kind="question",
                placeholder=False,
                synthetic=False,
                fields=dict(
                    key=key,
                    category="clinical",
                    wording=LABEL,
                    fact=dict(fact_version_id=key, key=key, definition=LABEL, value_type="boolean"),
                    options=[
                        dict(code="a", label="A", value=True),
                        dict(code="b", label="B", value="unknown"),
                    ],
                ),
            )

            def decide(action, n, payload=None):
                db.execute(
                    """SELECT content.review_asset(%s,%s,%s,%s,%s,%s,'2099-01-01')""",
                    (
                        vid,
                        action,
                        n,
                        b"d" * 32 if n else None,
                        Jsonb(payload) if payload else None,
                        b"d" * 32,
                    ),
                )

            decide("create", 0, body)
            decide("submit", 1)
            with rejected(db, CHECK):
                decide("approve", 2)
        with transaction(db, STAFF):
            bind(db, reviewer)
            decide("approve", 2)
        with transaction(db, APP):
            assert db.execute(
                """SELECT typed_value FROM content.question_option WHERE question_version=%s
                                 ORDER BY position""",
                (vid,),
            ).fetchall() == [(True,), ("unknown",)]


def test_F07_AC01_AC02_family_creation_refuses_reserved_staff():
    with connect() as db:
        subject, _ = provision(db, "author")
        sample = Sample()
        sample.subject = subject
        with (
            transaction(db, APP, sample.family),
            rejected(db, CHECK, reason="reserved_staff_subject"),
        ):
            sample.start(db)


def test_F07_AC21_rights_restriction_survives_preview():
    with connect() as db:
        author, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, author)
            x = item(db)
            key = str(uuid4())
            dependency(
                db,
                "source",
                dict(
                    id=key,
                    external_key=key,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            decision = dict(
                source_id=key,
                id=str(uuid4()),
                fingerprint="33" * 32,
                decision={"flag": "fixture"},
                reason=LABEL,
            )
            dependency(db, "rights", decision)
            x.update(status="clear", issues=[])
            x["fields"]["claims"][0].update(
                uses_disclosure=False,
                evidence=dict(source_version_id=key, passage=LABEL, location=LABEL),
            )
            receipt = uuid4()
            db.execute("SELECT content.import_drafts(%s,%s,%s)", (receipt, b"b" * 32, Jsonb([x])))
            version = db.execute(
                "SELECT card_version FROM content.receipt_line WHERE receipt=%s", (receipt,)
            ).fetchone()[0]
            assert db.execute("SELECT content.blocked(%s)", (version,)).fetchone() == (True,)
            with rejected(db, DENIED):
                dependency(
                    db, "rights", dict(decision, decision={"decision": "cleared", "flag": "test"})
                )
            dependency(db, "rights", dict(decision, id=str(uuid4()), fingerprint="44" * 32))
            assert guard(db, version)["revision"] == 2
