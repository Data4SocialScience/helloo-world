"""Founder decisions of 24 Dec 2026, kept as database settings.

D-A: surviving anonymous adverse reports are kept for a changeable period that
can be turned off. D-B: families cannot cite unapproved card or question
versions unless staff turn on a global switch or a per-item exception. Every
change is recorded with who, when and why. Synthetic data only.
"""

from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from tests import t2_support
from tests.t2_support import (
    APP,
    NOW,
    WORKER,
    Sample,
    allow_preview,
    change_setting,
    connect,
    drafts_allowed,
    editorial,
    insert,
    rejected,
    scoped,
)

pytestmark = pytest.mark.database
DENIED = psycopg.errors.InsufficientPrivilege
CHECK = psycopg.errors.CheckViolation
RETENTION = "adverse_report_retention"


def current(setting):
    with connect() as db:
        return db.execute(
            """SELECT enabled, retention_days FROM content.setting_change
               WHERE setting=%s ORDER BY sequence DESC LIMIT 1""",
            (setting,),
        ).fetchone()


def reported():
    s = Sample()
    s.content()
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
        s.add_reply(db)
        s.report(db)
        expiry = db.execute(
            """SELECT expires_at, expires_at - transaction_timestamp()
               FROM ops.adverse_report"""
        ).fetchone()
    return s, expiry


def test_T2_09_DA_report_retention_is_a_recorded_setting():
    with connect() as db:
        # The founder's default (D-A), a placeholder pending legal and clinical
        # confirmation. It is the first row of the setting's log, not a constant.
        assert db.execute(
            """SELECT sequence, enabled, retention_days, changed_by IS NULL, reason <> ''
               FROM content.setting_change WHERE setting=%s ORDER BY sequence LIMIT 1""",
            (RETENTION,),
        ).fetchone() == (1, True, 90, True, True)
    before = current(RETENTION)
    first, (kept_until, period) = reported()
    assert before[0] and period.days == before[1] and period.seconds == 0
    try:
        change_setting(RETENTION, enabled=True, retention_days=30)
        _, (_, shorter) = reported()
        assert (shorter.days, shorter.seconds) == (30, 0)
        change_setting(RETENTION, enabled=False)
        _, (unlimited, _) = reported()
        assert unlimited is None
    finally:
        change_setting(RETENTION, enabled=before[0], retention_days=before[1])
    assert current(RETENTION) == before
    with scoped(APP, first.family) as db:
        # A report keeps the expiry fixed when it was made. The app can neither
        # choose nor change it.
        assert db.execute("SELECT expires_at FROM ops.adverse_report").fetchone() == (kept_until,)
        with rejected(db, DENIED):
            db.execute("UPDATE ops.adverse_report SET expires_at=NULL")
        with rejected(db, DENIED):
            insert(
                db,
                "ops.adverse_report",
                id=uuid4(),
                card=first.card,
                severity="S1",
                created_at=NOW,
                expires_at=None,
            )
    with connect() as db:
        assert db.execute(
            """SELECT bool_and(changed_by IS NOT NULL AND changed_at IS NOT NULL AND reason <> '')
               FROM content.setting_change WHERE setting=%s AND sequence > 1""",
            (RETENTION,),
        ).fetchone() == (True,)


def test_T2_08_settings_change_only_through_staff_log():
    """No family or worker role can change either setting or an exception, and
    staff can only append recorded changes."""
    s = Sample()
    s.content(approved=False)
    rows = {
        "setting_change": dict(
            setting="draft_citation", sequence=1, enabled=True, retention_days=None
        ),
        "preview_exception": dict(card_version=s.card_version, sequence=1, allowed=True),
    }
    for role in (APP, WORKER):
        with scoped(role, uuid4()) as db:
            for table, fields in rows.items():
                with rejected(db, DENIED):
                    insert(
                        db,
                        "content." + table,
                        id=uuid4(),
                        changed_by=uuid4(),
                        changed_at=NOW,
                        reason="synthetic",
                        **fields,
                    )
    with editorial() as (db, _):
        for table in rows:
            relation = sql.Identifier("content", table)
            with rejected(db, DENIED):
                db.execute(sql.SQL("UPDATE {} SET changed_by=NULL").format(relation))
            with rejected(db, DENIED):
                db.execute(sql.SQL("DELETE FROM {}").format(relation))
        with rejected(db, CHECK, reason="setting_actor"):
            insert(
                db,
                "content.preview_exception",
                id=uuid4(),
                card_version=s.card_version,
                sequence=1,
                allowed=True,
                changed_by=None,
                changed_at=NOW,
                reason="synthetic",
            )
        with rejected(db, CHECK, reason="setting_sequence"):
            insert(
                db,
                "content.setting_change",
                id=uuid4(),
                setting=RETENTION,
                sequence=1,
                enabled=False,
                changed_by=uuid4(),
                changed_at=NOW,
                reason="synthetic",
            )
    allow_preview(card_version=s.card_version)
    with connect() as db:
        assert db.execute(
            """SELECT sequence, allowed, changed_by IS NOT NULL, changed_at > %s, reason
               FROM content.preview_exception WHERE card_version=%s""",
            (NOW, s.card_version),
        ).fetchall() == [(1, True, True, True, "synthetic test exception")]


def test_T2_08_DB_draft_citations_blocked_by_default():
    s = Sample()
    s.content(approved=False)
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
        assert not db.execute(
            "SELECT 1 FROM content.card_version WHERE id=%s", (s.card_version,)
        ).fetchall()
        with rejected(db, CHECK, reason="draft_citation"):
            s.add_reply(db)
    # An exception for the card leaves its draft question blocked.
    allow_preview(card_version=s.card_version)
    with scoped(APP, s.family) as db:
        s.add_reply(db)
        with rejected(db, CHECK, reason="draft_citation"):
            s.clarification(db)
    # Withdrawn exception: no new plan from that draft.
    allow_preview(card_version=s.card_version, allowed=False)
    with scoped(APP, s.family) as db, rejected(db, CHECK, reason="draft_citation"):
        s.plan_step(db, s.plan)
    approved = Sample()
    approved.content()
    with scoped(APP, approved.family) as db:
        approved.start(db)
        approved.record_moment(db)
        approved.add_reply(db)
        approved.plan_step(db, approved.plan)
        with rejected(db, CHECK, reason="draft_citation"):
            approved.add(db, "plan_card", plan=approved.plan, card_version=s.card_version)


def test_T2_08_DB_global_switch_allows_drafts_then_blocks_again():
    s, other = Sample(), Sample()
    s.content(approved=False)
    other.content(approved=False)
    with drafts_allowed():
        with scoped(APP, s.family) as db:
            s.start(db)
            s.record_moment(db)
            s.add_reply(db)
            s.clarification(db)
            s.plan_step(db, s.plan)
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="draft_citation"):
            s.add(db, "reply_card", reply=s.reply, card_version=other.card_version)
        # Already cited drafts stay readable as this family's history.
        assert db.execute(
            "SELECT id FROM content.card_claim WHERE card_version=%s", (s.card_version,)
        ).fetchall() == [(s.claim,)]
    assert current("draft_citation") == (False, None)
    with connect() as db:
        assert db.execute(
            """SELECT count(*) >= 2, bool_and(changed_by IS NOT NULL AND reason <> '')
               FROM content.setting_change WHERE setting='draft_citation'"""
        ).fetchone() == (True, True)


def test_T2_08_DB_item_exception_allows_only_that_version():
    a, b = Sample(), Sample()
    a.content(approved=False)
    b.content(approved=False)
    allow_preview(card_version=a.card_version)
    allow_preview(question_version=a.question)
    with scoped(APP, a.family) as db:
        a.start(db)
        a.record_moment(db)
        a.add_reply(db)
        a.clarification(db)
        with rejected(db, CHECK, reason="draft_citation"):
            a.add(db, "reply_card", reply=a.reply, card_version=b.card_version)
        assert not db.execute(
            "SELECT 1 FROM content.card_version WHERE id=%s", (b.card_version,)
        ).fetchall()


def withdrawn():
    """Approved synthetic content whose card and question versions are then withdrawn."""
    s = Sample()
    s.content()
    with scoped("content_writer") as db:
        db.execute(
            "UPDATE content.card_version SET lifecycle='withdrawn' WHERE id=%s", (s.card_version,)
        )
        db.execute(
            """UPDATE content.asset SET approval_state='withdrawn'
               WHERE id=(SELECT asset FROM content.question_version WHERE id=%s)""",
            (s.question,),
        )
    return s


def assert_withdrawn_blocked(s):
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
        for table in ("card_version", "question_version"):
            assert not db.execute(
                sql.SQL("SELECT 1 FROM {} WHERE id IN (%s,%s)").format(
                    sql.Identifier("content", table)
                ),
                (s.card_version, s.question),
            ).fetchall()
        with rejected(db, CHECK, reason="draft_citation"):
            s.add_reply(db)
    # The question alone, cited from a reply on approved content.
    other = Sample()
    other.content()
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "reply",
            id=s.reply,
            message=s.message,
            kind="routine",
            save_status="saved",
            expires_at=t2_support.END,
            superseded_by_safety=False,
            gated_boot=1,
            gated_epoch=1,
            version=1,
        )
        s.link(db, s.reply, s.message)
        s.add(db, "reply_card", reply=s.reply, card_version=other.card_version)
        with rejected(db, CHECK, reason="draft_citation"):
            s.clarification(db)


def test_T2_08_DB_withdrawn_versions_stay_blocked_under_exception():
    """Re-check m1. An exception allows a version not yet approved, never a withdrawn one."""
    s = withdrawn()
    allow_preview(card_version=s.card_version)
    allow_preview(question_version=s.question)
    assert_withdrawn_blocked(s)


def test_T2_08_DB_withdrawn_versions_stay_blocked_under_switch():
    """Re-check m1. The global switch allows drafts, never withdrawn content."""
    s = withdrawn()
    with drafts_allowed():
        assert_withdrawn_blocked(s)


def test_T2_09_DA_missing_retention_setting_refuses_report():
    """Re-check m3. With no retention setting the report is refused, and so the
    exclusion, which must point at its report, cannot commit either. Done in one
    rolled-back superuser transaction on the disposable test database."""
    s = Sample()
    s.content()
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
    with connect() as db:
        with db.transaction():
            assert (
                db.execute(
                    "DELETE FROM content.setting_change WHERE setting=%s", (RETENTION,)
                ).rowcount
                >= 1
            )
            db.execute("SET LOCAL ROLE app_runtime")
            db.execute("SELECT set_config('app.family_id', %s, true)", (str(s.family),))
            with rejected(db, CHECK, reason="retention_setting"):
                s.report(db)
            with rejected(
                db,
                psycopg.errors.ForeignKeyViolation,
                reason="exclusion_adverse_report_id_card_fkey",
            ):
                s.add(db, "exclusion", id=uuid4(), card=s.card)
            raise psycopg.Rollback()
    assert current(RETENTION)[0] is not None
    with scoped(APP, s.family) as db:
        assert not db.execute("SELECT 1 FROM family.exclusion").fetchall()
