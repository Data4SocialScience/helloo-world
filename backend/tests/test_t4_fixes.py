"""F07 database recheck. Synthetic fixtures, disposable cluster only."""

from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.t2_support import (
    APP,
    STAFF,
    WORKER,
    Sample,
    connect,
    insert,
    next_sequence,
    rejected,
    transaction,
)
from tests.test_t4_database import DENIED, bind, provision
from tests.test_t4_lifecycle import guard, move

pytestmark = pytest.mark.database
CHECK = psycopg.errors.CheckViolation
START = dict(
    title="fixture",
    content_class=3,
    age_min_months=60,
    age_max_months=191,
    placeholder=False,
    synthetic=False,
)
DIGEST = b"b" * 32
SEARCH = dict(hash=DIGEST.hex(), model=1, input_hash="ab" * 32, embedding=[1, 2])
DUE = "2099-01-01"


def make_card(db, author_subject, **override):
    bind(db, author_subject)
    v = db.execute(
        "SELECT content.create_card(%s,%s)", (Jsonb(START | override), b"a" * 32)
    ).fetchone()[0]
    fields = db.execute(
        "SELECT fields FROM content.draft_revision WHERE card_version=%s", (v,)
    ).fetchone()[0]
    fields.update(
        licence="fixture",
        disclosure="fixture",
        claims=[
            dict(
                number=1,
                kind="action",
                variant="general",
                wording="fixture",
                locked=True,
                uses_disclosure=True,
            )
        ],
        variants=[dict(variant="general", conditions=[])],
        examples=["fixture"],
    )
    save(db, v, fields)
    return v


def save(db, v, fields):
    db.execute("SELECT content.save_card(%s,%s,%s)", (Jsonb(guard(db, v)), Jsonb(fields), DIGEST))


def copy_card(db, v):
    return db.execute(
        "SELECT content.create_card(%s,%s)", (Jsonb(dict(START, copy_from=guard(db, v))), DIGEST)
    ).fetchone()[0]


def hold(db, v, scope=None, lift=None):
    return db.execute(
        "SELECT content.hold_card(%s,'fixture',%s,%s,%s)",
        (Jsonb(guard(db, v)), scope, lift, "lift_hold" if lift else "hold"),
    ).fetchone()[0]


def ready(db, publish=True):
    author, _ = provision(db, "author", "publisher", "clinical_reviewer")
    reviewer, rid = provision(db, "clinical_reviewer")
    with transaction(db, STAFF):
        v = make_card(db, author)
        move(db, v, "submit")
        bind(db, reviewer)
        move(db, v, "approve", review_date=DUE)
        if publish:
            bind(db, author)
            move(db, v, "publish", SEARCH)
    return v, author, reviewer, rid


def test_F07_AC04_copy_cannot_launder_contributions():
    with connect() as db:
        v, author, _, _ = ready(db)
        copier, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, copier)
            copy = copy_card(db, v)
            move(db, copy, "submit")
            bind(db, author)
            with rejected(db, DENIED):
                move(db, copy, "approve", review_date=DUE, classification="superseded_minor")


@pytest.mark.parametrize("finding", ["safety", "evidence", "superseded_material"])
def test_F07_AC08_clinical_downgrade(finding):
    with connect() as db:
        v, a, r, _ = ready(db)
        with transaction(db, STAFF):
            bind(db, a)
            copy = copy_card(db, v)
            move(db, copy, "submit")
            bind(db, r)
            move(db, copy, "approve", review_date=DUE, classification=finding)
            bind(db, a)
            with rejected(db, DENIED):
                move(
                    db,
                    copy,
                    "publish",
                    SEARCH,
                    replaces=guard(db, v),
                    classification="superseded_minor",
                )
            move(db, copy, "publish", SEARCH, replaces=guard(db, v), classification=finding)


@pytest.mark.parametrize("loss", ["revoked", "class", "permission"])
def test_F07_AC05_lost_role_requires_new_review(loss):
    with connect() as db:
        v, a, _, rid = ready(db, False)
        other, _ = provision(db, "clinical_reviewer")
        with transaction(db, "migrator"):
            if loss == "revoked":
                db.execute("SELECT content.revoke_staff(%s)", (rid,))
            else:
                db.execute(
                    "SELECT content.set_staff_permissions(%s,%s,%s)",
                    (rid, ["clinical_reviewer" if loss == "class" else "author"], [4]),
                )
        with transaction(db, STAFF):
            bind(db, a)
            with rejected(db, DENIED):
                move(db, v, "publish", SEARCH)
            move(db, v, "return_to_draft", reason="fixture")
            move(db, v, "submit")
            bind(db, other)
            move(db, v, "approve", review_date=DUE)
            bind(db, a)
            move(db, v, "publish", SEARCH)


def test_F07_AC21_contributor_cannot_lift():
    with connect() as db:
        v, a, r, _ = ready(db)
        with transaction(db, STAFF):
            bind(db, r)
            issue = hold(db, v)
            bind(db, a)
            with rejected(db, DENIED):
                hold(db, v, lift=issue)


def test_F07_AC21_scoped_hold_follows_copy_and_edit():
    with connect() as db:
        v, a, r, _ = ready(db)
        with transaction(db, STAFF):
            bind(db, r)
            issue = hold(db, v, [v])
            bind(db, a)
            copy = copy_card(db, v)
            for vid in (v, copy):
                assert db.execute("SELECT content.blocked(%s)", (vid,)).fetchone() == (True,)
            fields = db.execute(
                "SELECT fields FROM content.draft_revision WHERE card_version=%s", (copy,)
            ).fetchone()[0]
            save(db, copy, fields | {"notes": "fixture"})
            move(db, copy, "submit")
            bind(db, r)
            with rejected(db, CHECK):
                move(db, copy, "approve", classification="evidence", review_date=DUE)
            hold(db, copy, lift=issue)
            move(db, copy, "approve", classification="evidence", review_date=DUE)


def test_F07_AC02_forged_retention_actor():
    with connect() as db:
        a, _ = provision(db, "author")
        with transaction(db, STAFF):
            bind(db, a)
            table = "content.setting_change"
            name = "adverse_report_retention"
            with rejected(db, DENIED):
                insert(
                    db,
                    table,
                    id=uuid4(),
                    setting=name,
                    sequence=next_sequence(db, table, "setting", name),
                    enabled=True,
                    retention_days=90,
                    changed_at="2026-01-01",
                    changed_by=uuid4(),
                    reason="fixture",
                )


def overdue(db, v):
    # Simulate midnight without changing the machine clock. Restore triggers before exercise.
    with db.transaction():
        db.execute("SET LOCAL session_replication_role=replica")
        db.execute(
            "UPDATE content.card_version SET review_date=DATE '2001-01-01' WHERE id=%s", (v,)
        )


def test_F07_AC11_worker_discovers_overdue():
    with connect() as db:
        v, _, _, _ = ready(db)
        other, _, _, _ = ready(db)
        overdue(db, v)
        overdue(db, other)
        with transaction(db, STAFF):
            with rejected(db, DENIED):
                db.execute("SELECT content.expire_overdue(1)")
        with transaction(db, WORKER):
            with rejected(db, CHECK):
                db.execute("SELECT content.expire_overdue(101)")
            assert db.execute("SELECT content.expire_overdue(1)").fetchone() == (1,)
            assert db.execute("SELECT content.expire_overdue(100)").fetchone() == (1,)
            assert db.execute("SELECT content.expire_overdue(100)").fetchone() == (0,)
            assert db.execute("SELECT content.expire_card(%s)", (v,)).fetchone() == (False,)
        assert db.execute(
            "SELECT classification FROM content.withdrawal_decision WHERE card_version=%s", (v,)
        ).fetchone() == ("expired_unclassified",)
        assert db.execute(
            "SELECT FROM content.reconciliation_request WHERE version=%s", (v,)
        ).fetchall()


@pytest.mark.parametrize("mode", ["held", "withdrawn"])
def test_F07_AC19_history_is_scoped(mode):
    with connect() as db:
        v, a, r, _ = ready(db)
        s = Sample()
        s.content()
        s.card_version = v
        s.claim = db.execute(
            "SELECT id FROM content.card_claim WHERE card_version=%s", (v,)
        ).fetchone()[0]
        with transaction(db, APP, s.family):
            s.start(db)
            s.record_moment(db)
            s.add_reply(db)
        with transaction(db, STAFF):
            if mode == "held":
                bind(db, r)
                hold(db, v)
            else:
                bind(db, a)
                move(db, v, "withdraw", classification="error", reason="fixture")
        for family, visible in ((s.family, True), (uuid4(), False)):
            with transaction(db, APP, family):
                for query in (
                    "SELECT card_version FROM content.card_example WHERE card_version=%s",
                    "SELECT runtime_fields FROM content.draft_revision WHERE card_version=%s",
                ):
                    assert bool(db.execute(query, (v,)).fetchall()) is visible


@pytest.mark.parametrize("case", ["synthetic", "placeholder", "past", "class", "held"])
def test_F07_AC04_AC05_refusals(case):
    with connect() as db:
        a, _ = provision(db, "author", "publisher")
        r, reviewer = provision(db, "clinical_reviewer")
        if case == "class":
            with transaction(db, "migrator"):
                db.execute(
                    "SELECT content.set_staff_permissions(%s,ARRAY['clinical_reviewer'],ARRAY[4])",
                    (reviewer,),
                )
        with transaction(db, STAFF):
            v = make_card(
                db,
                a,
                synthetic=case == "synthetic",
                placeholder=case == "placeholder",
            )
            move(db, v, "submit")
            bind(db, r)
            if case == "held":
                hold(db, v)
            with rejected(db, DENIED if case == "class" else CHECK):
                move(db, v, "approve", review_date="2001-01-01" if case == "past" else DUE)
            assert guard(db, v)["state"] == "in_review"


def test_F07_AC08_overdue_unavailable_before_worker():
    with connect() as db:
        v, _, _, _ = ready(db)
        overdue(db, v)
        with transaction(db, APP):
            assert not db.execute(
                "SELECT id FROM content.card_version WHERE id=%s", (v,)
            ).fetchall()
        with transaction(db, WORKER):
            assert db.execute("SELECT content.expire_card(%s)", (v,)).fetchone() == (True,)


def test_F07_AC21_preexisting_hold_survives():
    with connect() as db:
        v, _, r, _ = ready(db)
        db.execute(
            """UPDATE content.card SET serving_hold=true,reason='adverse_report'
            WHERE id=(SELECT card FROM content.card_version WHERE id=%s)""",
            (v,),
        )
        with transaction(db, STAFF):
            bind(db, r)
            issue = hold(db, v)
            hold(db, v, lift=issue)
            assert db.execute("SELECT content.blocked(%s)", (v,)).fetchone() == (True,)


def test_F07_AC04_AC08_decision_history():
    with connect() as db:
        a, _ = provision(db, "author", "publisher")
        r, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            v = make_card(db, a)
            move(db, v, "submit")
            bind(db, r)
            move(db, v, "request_changes", reason="fixture")
            bind(db, a)
            move(db, v, "submit")
            bind(db, r)
            move(db, v, "approve", review_date=DUE)
            bind(db, a)
            move(db, v, "publish", SEARCH)
            move(db, v, "withdraw", classification="error", reason="fixture")
            bind(db, r)
            move(db, v, "classify", classification="safety", changes_step=True, reason="fixture")
            bind(db, a)
            with rejected(db, DENIED):
                move(db, v, "confirm_class", classification="safety", reason="fixture")
            bind(db, r)
            move(db, v, "confirm_class", classification="safety", reason="fixture")
            assert db.execute(
                "SELECT count(*) FROM content.withdrawal_decision WHERE card_version=%s", (v,)
            ).fetchone() == (3,)
        from psycopg import sql

        for table in (
            "draft_revision",
            "review_snapshot",
            "review_approval",
            "withdrawal_decision",
            "content_transition",
            "contributor",
        ):
            with rejected(db, CHECK, reason="immutable_card_record"):
                db.execute(
                    sql.SQL("DELETE FROM content.{} WHERE card_version=%s").format(
                        sql.Identifier(table)
                    ),
                    (v,),
                )


def test_F07_operator_prerequisites():
    from pathlib import Path

    checklist = (Path(__file__).resolve().parents[1] / "db" / "SUPABASE.md").read_text(
        encoding="utf8"
    )
    for role in ("staff_lookup", "staff_provisioner", "content_writer"):
        assert role in checklist
    assert checklist.index("Sign-up hook:") < checklist.index("Google: on")


def test_F07_AC05_publication_rechecks_due_date():
    with connect() as db:
        v, a, _, _ = ready(db, False)
        overdue(db, v)
        with db.transaction():
            db.execute("SET LOCAL session_replication_role=replica")
            db.execute(
                "UPDATE content.review_approval SET review_date='2001-01-01' WHERE card_version=%s",
                (v,),
            )
            db.execute("UPDATE content.asset SET review_date=DATE '2001-01-01' WHERE id=%s", (v,))
        with transaction(db, STAFF):
            bind(db, a)
            with rejected(db, CHECK):
                move(db, v, "publish", SEARCH)
            assert guard(db, v)["state"] == "approved"
