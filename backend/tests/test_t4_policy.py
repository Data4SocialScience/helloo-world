"""30 December founder decisions, disposable Postgres only."""

from uuid import uuid4

import psycopg
import pytest

from tests.t2_support import STAFF, connect, next_sequence, rejected, transaction
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_fixes import DUE, SEARCH, copy_card, guard, move, ready
from tests.test_t4_import import LABEL, dependency
from tests.test_t4_rights import draft, restriction, transfer

pytestmark = pytest.mark.database


def test_F07_AC02_real_staff_actor_cannot_set_retention():
    with connect() as db:
        subject, actor = provision(db, "publisher")
        with transaction(db, STAFF):
            bind(db, subject)
            name = "adverse_report_retention"
            seq = next_sequence(db, "content.setting_change", "setting", name)
            with rejected(db, DENIED):
                db.execute(
                    """INSERT INTO content.setting_change
                  VALUES(gen_random_uuid(),%s,%s,true,1,%s,now(),'fixture')""",
                    (name, seq, actor),
                )


def test_F07_AC08_AC24_exact_finding_and_clinical_downgrade():
    with connect() as db:
        v, a, r, _ = ready(db)
        reviewer, _ = provision(db, "reviewer")
        with transaction(db, STAFF):
            bind(db, a)
            other = copy_card(db, v)
            move(db, other, "submit")
            bind(db, r)
            move(db, other, "approve", review_date=DUE, classification="error")
            bind(db, a)
            with rejected(db, DENIED):
                move(
                    db,
                    other,
                    "publish",
                    SEARCH,
                    replaces=guard(db, v),
                    classification="superseded_material",
                )
            move(db, v, "withdraw", classification="error", reason=LABEL)
            bind(db, r)
            move(db, v, "classify", classification="safety", reason=LABEL)
            bind(db, reviewer)
            with rejected(db, DENIED):
                move(db, v, "classify", classification="error", reason=LABEL)
            bind(db, r)
            move(db, v, "classify", classification="error", reason=LABEL)


def test_F07_AC21_source_stop_does_not_spread_to_independent_cards():
    with connect() as db:
        a, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, a)
            src = str(uuid4())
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
            first = restriction(src)
            dependency(db, "rights", first)
            key = uuid4().hex
            one, two = key + " alpha", key + " beta"
            card = draft(db)
            card["fields"]["claims"][0].update(
                wording=one + ". " + two,
                uses_disclosure=False,
                evidence=dict(source_version_id=src, passage=LABEL, location=LABEL),
            )
            cited = transfer(db, card)
            sql = "SELECT content.stop_source(%s,%s,'fixture')"
            with rejected(db, psycopg.errors.SerializationFailure):
                db.execute(sql, (src, uuid4()))
            db.execute(sql, (src, first["id"]))
            assert db.execute("SELECT content.blocked(%s)", (cited,)).fetchone() == (True,)
            for words, expected in [
                (two + ", " + one, False),
                (one.upper(), False),
                (two, False),
                (uuid4().hex, False),
            ]:
                fresh = draft(db)
                fresh["fields"]["claims"][0]["wording"] = words
                target = transfer(db, fresh)
                assert db.execute("SELECT content.blocked(%s)", (target,)).fetchone() == (expected,)


def test_F07_AC01_AC03_creation_replay_belongs_to_one_author():
    from psycopg.types.json import Jsonb

    from tests.test_t4_fixes import START

    with connect() as db:
        first, _ = provision(db, "author")
        second, _ = provision(db, "author")
        key = uuid4()
        with transaction(db, STAFF):
            bind(db, first)

            def create(title):
                return db.execute(
                    "SELECT content.start_item('card',%s,%s,%s,%s)",
                    (key, Jsonb(START | {"title": title}), b"a" * 32, b"b" * 32),
                ).fetchone()[0]

            vid = create("fixture")
            assert create("fixture") == vid
            with rejected(db, psycopg.errors.UniqueViolation):
                create("changed")
            lookup = "SELECT version_id FROM content.creation_receipt WHERE request_id=%s"
            assert db.execute(lookup, (key,)).fetchone() == (vid,)
            bind(db, second)
            assert db.execute(lookup, (key,)).fetchone() is None
            assert create("fixture") != vid
