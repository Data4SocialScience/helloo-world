"""Synthetic T4 rights and contributor regressions."""

from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import STAFF, connect, rejected, transaction
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_import import CHECK, LABEL, dependency, item
from tests.test_t4_lifecycle import guard, move

pytestmark = pytest.mark.database
DUE = "2099-01-01"
DIGEST = b"\x02" * 32
SEARCH = dict(hash=DIGEST.hex(), model=1, input_hash="ab" * 32, embedding=[1, 2])


def transfer(db, card):
    receipt = uuid4()
    db.execute(
        "SELECT content.import_drafts(%s,%s,%s)", (receipt, uuid4().bytes * 2, Jsonb([card]))
    )
    return db.execute(
        "SELECT card_version FROM content.receipt_line WHERE receipt=%s", (receipt,)
    ).fetchone()[0]


def draft(db):
    card = item(db)
    card.update(status="clear", issues=[])
    return card


def restriction(source):
    return dict(
        source_id=source,
        id=str(uuid4()),
        fingerprint=uuid4().hex * 2,
        decision={"flag": "fixture"},
        reason="fixture",
    )


def clear(db, source, expected):
    return db.execute(
        "SELECT content.clear_rights(%s,(now() AT TIME ZONE 'UTC')::date,"
        "'fixture-proof','fixture',%s)",
        (source, expected),
    ).fetchone()[0]


@pytest.mark.parametrize("route", ["situation", "claim"])
def test_F07_AC21_M2_clear_publish_restrict(route):
    with connect() as db:
        author, staff = provision(db, "author", "publisher")
        reviewer, _ = provision(db, "clinical_reviewer")
        source = str(uuid4())
        with transaction(db, STAFF):
            bind(db, author)
            card = draft(db)
            dependency(
                db,
                "source",
                dict(
                    id=source,
                    external_key=source,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            first = restriction(source)
            dependency(db, "rights", first)
            if route == "situation":
                dependency(
                    db,
                    "situation_evidence",
                    dict(
                        id=str(uuid4()),
                        source_id=source,
                        rights_id=first["id"],
                        situation=card["external_key"],
                        passage=LABEL,
                        location=LABEL,
                    ),
                )
            else:
                card["fields"]["claims"][0].update(
                    uses_disclosure=False,
                    evidence=dict(source_version_id=source, passage=LABEL, location=LABEL),
                )
            version = transfer(db, card)
            move(db, version, "submit")
            bind(db, reviewer)
            with rejected(db, CHECK):
                move(db, version, "approve", review_date=DUE)
        with transaction(db, "migrator"):
            clearance = clear(db, source, first["id"])
        with transaction(db, STAFF):
            bind(db, reviewer)
            assert db.execute("SELECT content.blocked(%s)", (version,)).fetchone() == (False,)
            move(db, version, "approve", review_date=DUE)
            bind(db, author)
            # A later restriction invalidates even the already-approved version.
            newer = restriction(source)
            dependency(db, "rights", newer)
            with rejected(db, CHECK):
                move(db, version, "publish", SEARCH)
        with transaction(db, "migrator"):
            with rejected(db, CHECK):
                db.execute("SELECT content.clear_rights(%s,current_date,'','fixture')", (source,))
            clear(db, source, newer["id"])
        with transaction(db, STAFF):
            bind(db, author)
            move(db, version, "publish", SEARCH)
            assert guard(db, version)["state"] == "published"
            with rejected(db, DENIED):
                db.execute("SELECT proof_ref FROM content.rights_revision")
            with rejected(db, DENIED):
                clear(db, source, newer["id"])
            stop = restriction(source)
            dependency(db, "rights", stop)
            assert db.execute("SELECT content.blocked(%s)", (version,)).fetchone() == (True,)
            assert db.execute(
                "SELECT actor,reason FROM content.rights_revision WHERE id=%s", (stop["id"],)
            ).fetchone() == (staff, stop["reason"])
            assert db.execute(
                "SELECT source_id::text FROM content.rights_revision WHERE id=%s", (clearance,)
            ).fetchone() == (source,)

        assert db.execute(
            """SELECT actor_kind FROM content.content_transition
            WHERE card_version=%s AND reason='rights' ORDER BY revision""",
            (version,),
        ).fetchall() == [("system",), ("staff",), ("system",), ("staff",)]
        assert db.execute(
            """SELECT actor,decision_date::text,proof_ref,reason
                FROM content.rights_revision WHERE id=%s""",
            (clearance,),
        ).fetchone() == (
            None,
            db.execute("SELECT (now() AT TIME ZONE 'UTC')::date::text").fetchone()[0],
            "fixture-proof",
            "fixture",
        )
        assert db.execute(
            """SELECT count(*) FROM content.reconciliation_request
                WHERE version=%s AND cause='rights'""",
            (version,),
        ).fetchone() == (4,)


def test_F07_AC21_minor6_reason_required():
    with connect() as db:
        author, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, author)
            source = str(uuid4())
            dependency(
                db,
                "source",
                dict(
                    id=source,
                    external_key=source,
                    fingerprint="11" * 32,
                    capture_hash="22" * 32,
                    metadata=dict(
                        citation=LABEL, population=LABEL, limitations=LABEL, licence=LABEL
                    ),
                ),
            )
            doc = restriction(source)
            del doc["reason"]
            with rejected(db, CHECK):
                dependency(db, "rights", doc)


def test_F07_AC03_transfer_key_rejects_second_version():
    with connect() as db:
        author, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, author)
            card = draft(db)
            transfer(db, card)
            with rejected(db, psycopg.errors.UniqueViolation, reason="transferred_item"):
                transfer(db, dict(card, version=2))


@pytest.mark.parametrize("writer", ["importer", "editor"])
def test_F07_AC04_AC16_B1_imported_contributor_cannot_approve_copy(writer):
    with connect() as db:
        importer, _ = provision(db, "author", "clinical_reviewer")
        editor, staff = provision(db, "author", "clinical_reviewer")
        copier, _ = provision(db, "author", "publisher")
        reviewer, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            bind(db, importer)
            card = draft(db)
            card["editors"] = [str(staff)]
            version = transfer(db, card)
            move(db, version, "submit")
            bind(db, reviewer)
            move(db, version, "approve", review_date=DUE)
            bind(db, copier)
            move(db, version, "publish", SEARCH)
            fields = card["fields"]
            start = {
                k: fields[k] for k in ("title", "content_class", "age_min_months", "age_max_months")
            }
            start.update(placeholder=False, synthetic=False, copy_from=guard(db, version))
            copy = db.execute(
                "SELECT content.create_card(%s,%s)", (Jsonb(start), DIGEST)
            ).fetchone()[0]
            assert db.execute(
                """SELECT verified_editor FROM content.contributor
                WHERE card_version=%s AND staff_id=%s""",
                (copy, staff),
            ).fetchone() == (staff,)
            move(db, copy, "submit")
            bind(db, importer if writer == "importer" else editor)
            with rejected(db, DENIED):
                move(db, copy, "approve", review_date=DUE, classification="superseded_material")
            bind(db, reviewer)
            move(db, copy, "approve", review_date=DUE, classification="superseded_material")


def review(db, vid, action, n, body=None):
    db.execute(
        "SELECT content.review_asset(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            vid,
            action,
            n,
            DIGEST if n else None,
            Jsonb(body) if body else None,
            DIGEST,
            DUE,
            "fixture" if action == "return_to_draft" else None,
        ),
    )


@pytest.mark.parametrize("kind", ["question", "template", "goal_template"])
def test_F07_AC04_AC14_AC16_B1_asset_successor(kind):
    with connect() as db:
        writer, _ = provision(db, "author", "clinical_reviewer")
        copier, _ = provision(db, "author")
        reviewer, _ = provision(db, "clinical_reviewer")
        vid = uuid4()
        key = vid.hex
        with transaction(db, "migrator"):
            db.execute("INSERT INTO content.asset_registry VALUES (%s,%s,'clinical')", (key, kind))
        with transaction(db, STAFF):
            bind(db, writer)
            fields = dict(key=key, category="clinical", wording=LABEL)
            if kind == "question":
                fact = dict(key=key, definition=LABEL, value_type="boolean")
                dependency(db, "fact", dict(fact, id=key, fact=str(uuid4()), version=1))
                fields.update(
                    fact=dict(fact, fact_version_id=key),
                    options=[
                        dict(code="a", label="A", value=True),
                        dict(code="b", label="B", value="unknown"),
                    ],
                )
            if kind == "goal_template":
                fields.update(behaviour=LABEL, criteria=LABEL)
            body = dict(kind=kind, placeholder=False, synthetic=False, fields=fields)
            review(db, vid, "create", 0, body)
            review(db, vid, "submit", 1)
            bind(db, reviewer)
            review(db, vid, "approve", 2)
            bind(db, copier)
            successor = uuid4()
            predecessor = dict(version_id=str(vid), state="approved", revision=3, hash=DIGEST.hex())
            review(db, successor, "create", 0, dict(body, predecessor=predecessor))
            review(db, successor, "submit", 1)
            bind(db, writer)
            with rejected(db, CHECK, reason="asset_approval"):
                review(db, successor, "approve", 2)
            bind(db, reviewer)
            review(db, successor, "approve", 2)
            if kind == "goal_template":
                bind(db, copier)
                card = draft(db)
                card["fields"]["goal_template_version_id"] = str(successor)
                transfer(db, card)
                bind(db, reviewer)
                with rejected(db, CHECK, reason="asset_in_use"):
                    review(db, successor, "return_to_draft", 3)
            else:
                review(db, successor, "return_to_draft", 3)
                bind(db, copier)
                review(db, successor, "submit", 4)
