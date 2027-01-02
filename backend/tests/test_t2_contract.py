"""Runtime-role proofs of the T2 schema, including deferred failures at commit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from threading import Barrier
from time import monotonic
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from tests import t2_support
from tests.t2_support import (
    APP,
    DIGEST,
    END,
    FAMILY,
    MARKER,
    NOW,
    STAFF,
    WORKER,
    Sample,
    allow_preview,
    connect,
    heir,
    insert,
    refusal,
    rejected,
    scoped,
    transaction,
)

pytestmark = pytest.mark.database
DENIED = psycopg.errors.InsufficientPrivilege
INVALID = (psycopg.IntegrityError, psycopg.errors.RaiseException)
CHECK = psycopg.errors.CheckViolation
UNIQUE = psycopg.errors.UniqueViolation
FOREIGN = psycopg.errors.ForeignKeyViolation


def sample(*, content=False):
    s = Sample()
    if content:
        s.content()
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
        if content:
            s.add_reply(db)
    return s


def test_T2_03_membership_and_provenance():
    empty = uuid4()
    with pytest.raises(INVALID) as caught, scoped(APP, empty) as db:
        insert(db, "family.family", family_id=empty, created_at=NOW, time_zone="UTC")
        insert(db, "family.account", family_id=empty, id=uuid4(), created_at=NOW, subject=uuid4())
    assert refusal(caught.value) == "family_membership"
    a, b = sample(), sample()
    with scoped(APP, a.family) as db:
        with rejected(db, UNIQUE, reason="caregiver_family_id_account_key"):
            a.add(db, "caregiver", id=uuid4(), account=a.account, joined_at=NOW)
        with rejected(db, UNIQUE, reason="account_family_id_key"):
            a.add(db, "account", id=uuid4(), subject=uuid4(), created_at=NOW)
        with rejected(db, FOREIGN, reason="moment_participant_family_id_child_fkey"):
            a.add(db, "moment_participant", moment=a.moment, child=b.child, role="subject")
        assert db.execute("SELECT event_at,reported_at,prompted FROM family.moment").fetchone() == (
            None,
            NOW,
            False,
        )
        for field in ("reporter", "source_label", "reported_at", "prompted"):
            with rejected(db, psycopg.errors.NotNullViolation):
                fields = dict(
                    reporter=a.caregiver,
                    source_label="parent_noticed",
                    reported_at=NOW,
                    prompted=False,
                )
                fields[field] = None
                a.add(
                    db,
                    "moment",
                    id=uuid4(),
                    message=a.message,
                    version=1,
                    entry_type="observation",
                    **fields,
                )
    with scoped(WORKER, a.family) as db, rejected(db, DENIED):
        db.execute("SELECT alias FROM family.child")


def test_T2_04_spans_and_unknown():
    s = sample()
    with scoped(APP, s.family) as db:
        assert (
            db.execute("""SELECT substr(m.text,f.span_start+1,f.span_end-f.span_start)
            FROM family.extracted_field f JOIN family.message m
            ON (f.family_id,f.message)=(m.family_id,m.id) WHERE f.state='sourced'""").fetchone()
            == ("\U0001f7e6",)
        )
        assert db.execute("""SELECT value_code,span_start,span_end FROM family.extracted_field
                               WHERE state='unknown'""").fetchone() == (None, None, None)
        for start, end, reason in (
            (0, 4, "span_source"),
            (2, 1, "extracted_field_check"),
            (-1, 0, "extracted_field_check"),
            (1, 1, "extracted_field_check"),
            (1, None, "span_source"),
            (None, None, "span_source"),
        ):
            with rejected(db, INVALID, reason=reason):
                s.add(
                    db,
                    "extracted_field",
                    moment=s.moment,
                    message=s.message,
                    source="parent",
                    field_code="antecedent",
                    state="sourced",
                    span_start=start,
                    span_end=end,
                )
        for field in ("score", "personality", "trait", "cause", "quote"):
            with rejected(db, CHECK, reason="extracted_field_field_code_check"):
                s.add(
                    db,
                    "extracted_field",
                    moment=s.moment,
                    message=s.message,
                    source="parent",
                    field_code=field,
                    state="sourced",
                    span_start=0,
                    span_end=1,
                )
        with rejected(db, CHECK, reason="extracted_field_check1"):
            s.add(
                db,
                "extracted_field",
                moment=s.moment,
                message=s.message,
                source="parent",
                field_code="antecedent",
                state="unknown",
                value_code="yes",
            )


def test_T2_05_correction_history_and_context():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="context_version"):
            s.add(db, "reply_context", reply=s.reply, record=s.message)
        with rejected(db, CHECK, reason="context_version"):
            s.add(db, "reply_context", reply=s.reply, record=s.message, version=2)
        with rejected(db, CHECK, reason="version_step"):
            db.execute("UPDATE family.child SET version=3,birth_month=2")
        assert (
            db.execute("UPDATE family.child SET version=2,birth_month=2 WHERE version=1").rowcount
            == 1
        )
        assert (
            db.execute("UPDATE family.child SET version=2,birth_month=4 WHERE version=1").rowcount
            == 0
        )
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT version FROM family.reply_context").fetchall() == [(1,)]
        assert db.execute(
            """SELECT current_version FROM family.record WHERE id=%s""", (s.child,)
        ).fetchone() == (2,)
        assert db.execute(
            """SELECT prior_values->>'birth_month',expires_at>now()
                         FROM family.revision WHERE record=%s AND version=1""",
            (s.child,),
        ).fetchone() == ("1", True)
        assert db.execute(
            "SELECT rebuild_required FROM family.record WHERE id=%s", (s.reply,)
        ).fetchone() == (True,)
        with rejected(db, CHECK, reason="dependency_source"):
            s.link(db, s.child, s.child, 2)
        with rejected(db, CHECK, reason="dependency_source"):
            s.link(db, s.message, s.reply)


def test_T2_05_derived_sources_and_parent_owned_goal():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.add_goal(db, s.goal)
        assert db.execute(
            """SELECT count(*) FROM family.dependency
                           WHERE derived=%s""",
            (s.reply,),
        ).fetchone() == (2,)
        assert (
            db.execute(
                """DELETE FROM family.dependency
                  WHERE derived=%s AND source=%s""",
                (s.reply, s.child),
            ).rowcount
            == 1
        )
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT rebuild_required FROM family.record WHERE id=%s", (s.reply,)
        ).fetchone() == (True,)
        assert db.execute(
            "SELECT source FROM family.dependency WHERE derived=%s", (s.reply,)
        ).fetchall() == [(s.message,)]
        db.execute("DELETE FROM family.dependency WHERE derived=%s", (s.reply,))
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT id FROM family.reply").fetchall() == []
        assert db.execute("SELECT source_reply FROM family.goal").fetchone() == (None,)


def race(first, second):
    gate = Barrier(2, timeout=15)

    def compete(fn):
        gate.wait()
        try:
            fn()
        except psycopg.errors.UniqueViolation:
            return "duplicate"
        return "committed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, (first, second))) == ["committed", "duplicate"]


def test_T2_06_active_goal_unique_under_contention():
    s = sample(content=True)

    def attempt():
        with scoped(APP, s.family) as db:
            s.add_goal(db, uuid4())

    race(attempt, attempt)
    with scoped(APP, s.family) as db:
        s.add_goal(db, uuid4(), "closed")
        assert db.execute("SELECT count(*) FROM family.goal WHERE state='active'").fetchone() == (
            1,
        )


def test_T2_06_plan_without_goal_occurrences_and_slots():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.plan_step(db, s.plan)
        s.plan_step(db, uuid4())
        s.occurrence(db, s.checkin, 1, state="queued")
        with rejected(db, psycopg.errors.UniqueViolation):
            s.occurrence(db, uuid4(), 2, state="held")
        assert db.execute("""SELECT count(*) FROM family.plan WHERE goal IS NULL""").fetchone() == (
            2,
        )
    t = Sample().populate()
    with scoped(APP, t.family) as db:
        with rejected(db, psycopg.errors.UniqueViolation):
            t.observation(db, uuid4(), 1)
        t.observation(db, uuid4(), 2)


def queue(s, kind="rebuild", source=None):
    with scoped(APP, s.family) as db:
        s.queue(db, s.job, source or s.moment, kind)
    with scoped(WORKER, s.family) as db:
        s.claim_job(db)


def cancel(s):
    with scoped(APP, s.family) as db:
        assert (
            db.execute(
                """UPDATE family.job SET state='cancelled',cancelled_at=now(),
                         lease_token=NULL,lease_until=NULL WHERE id=%s""",
                (s.job,),
            ).rowcount
            == 1
        )


@pytest.mark.parametrize("leased", [True, False])
def test_T2_06_cancelled_job_is_terminal(leased):
    s = sample()
    with scoped(APP, s.family) as db:
        s.queue(db, s.job, s.moment)
    if leased:
        with scoped(WORKER, s.family) as db:
            s.claim_job(db)
    cancel(s)
    with scoped(WORKER, s.family) as db:
        s.bind_job(db)
        for state in ("done", "queued"):
            # The worker can no longer touch the cancellation mark at all.
            with rejected(db, DENIED):
                db.execute("UPDATE family.job SET state=%s,cancelled_at=NULL", (state,))
            with rejected(db, CHECK, reason="job_terminal"):
                db.execute("UPDATE family.job SET state=%s", (state,))
        with rejected(db, CHECK, reason="job_cancelled"):
            s.add(db, "job_effect", job=s.job, effect_key=uuid4(), applied_at=NOW)
        with rejected(db, CHECK, reason="job_cancelled"):
            s.label(db, s.derived_label)
    with scoped(APP, s.family) as db:
        with rejected(db, UNIQUE, reason="job_family_id_deduplication_key_key"):
            s.add(
                db,
                "job",
                id=uuid4(),
                kind="rebuild",
                state="queued",
                deduplication_key=s.job,
                run_at=NOW,
                attempts=0,
                retry_limit=2,
            )
        for table in ("job_effect", "derived_label"):
            assert not db.execute(
                sql.SQL("SELECT 1 FROM family.{}").format(sql.Identifier(table))
            ).fetchall()
        assert db.execute("SELECT state FROM family.job").fetchall() == [("cancelled",)]
        assert not db.execute(
            "SELECT 1 FROM family.dependency WHERE derived=%s", (s.derived_label,)
        ).fetchall()


@pytest.mark.parametrize("cancel_first", [True, False])
def test_T2_06_cancellation_serializes_with_completion(cancel_first):
    """Prove overlap on the job row. Release the winner only after observing the lock wait."""
    s = sample()
    queue(s)
    ready = Queue()

    def stop(db):
        return db.execute(
            """UPDATE family.job SET state='cancelled',cancelled_at=now(),
                   lease_token=NULL,lease_until=NULL WHERE id=%s AND state='running'""",
            (s.job,),
        ).rowcount

    def complete(db):
        with s.effect(db):
            s.label(db, s.derived_label)

    def contend():
        with scoped(WORKER if cancel_first else APP, s.family) as db:
            db.execute("SET LOCAL lock_timeout='20s'")
            ready.put(db.info.backend_pid)
            if cancel_first:
                complete(db)
                return None
            return stop(db)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with scoped(APP if cancel_first else WORKER, s.family) as holder:
            if cancel_first:
                assert stop(holder) == 1
            else:
                complete(holder)
            blocked = pool.submit(contend)
            pid = ready.get(timeout=10)
            deadline = monotonic() + 10
            while (
                holder.info.backend_pid
                not in holder.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]
            ):
                if blocked.done():
                    blocked.result()
                    pytest.fail("Contender finished without serializing on the job")
                if monotonic() >= deadline:
                    pytest.fail("Did not observe a lock wait on the winning transaction")

        if cancel_first:
            with pytest.raises(INVALID) as caught:
                blocked.result(timeout=10)
            assert refusal(caught.value) == "job_cancelled"
        else:
            assert blocked.result(timeout=10) == 0

    with scoped(APP, s.family) as db:
        assert db.execute("SELECT state FROM family.job").fetchall() == [
            ("cancelled" if cancel_first else "done",)
        ]
        effects = db.execute("SELECT job FROM family.job_effect").fetchall()
        labels = db.execute("SELECT id FROM family.derived_label").fetchall()
        assert effects == ([] if cancel_first else [(s.job,)])
        assert labels == ([] if cancel_first else [(s.derived_label,)])
        assert db.execute(
            "SELECT source FROM family.dependency WHERE derived=%s", (s.derived_label,)
        ).fetchall() == ([] if cancel_first else [(s.moment,)])


def test_T2_06_worker_needs_fresh_source_and_matching_lease():
    s = sample()
    queue(s)
    with scoped(WORKER, s.family) as db:
        with rejected(db, CHECK, reason="worker_lease"):
            s.label(db, s.derived_label)
        with rejected(db, CHECK, reason="worker_lease"):
            s.bind_job(db)
            db.execute("SELECT set_config('app.lease_token',%s,true)", (str(uuid4()),))
            s.add(db, "job_effect", job=s.job, effect_key=s.job_effect, applied_at=NOW)
            s.label(db, s.derived_label)
            db.execute("UPDATE family.job SET state='done',lease_until=NULL,lease_token=NULL")
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.moment SET version=2,event_at=%s", (NOW,))
    with scoped(WORKER, s.family) as db:
        with rejected(db, CHECK, reason="job_cancelled"):
            s.bind_job(db)
            s.label(db, s.derived_label)
    with scoped(APP, s.family) as db:
        assert not db.execute("SELECT 1 FROM family.derived_label").fetchall()
        assert db.execute("SELECT state FROM family.job").fetchone() == ("cancelled",)


def test_T2_07_retries_slots_and_safety_order():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.safety(db)
        with rejected(db, psycopg.errors.UniqueViolation):
            s.concern_event(db, uuid4(), 3)
        with rejected(db, psycopg.errors.UniqueViolation):
            s.concern_event(db, s.concern, 4)
        with rejected(db, psycopg.errors.UniqueViolation):
            s.concern_event(db, uuid4(), 2, "R3")
        with rejected(db, CHECK, reason="event_target_check"):
            s.add(db, "event_target", resolution_event=s.concern, concern_event=s.concern)
        assert db.execute("""SELECT count(*) FROM family.safety_event WHERE response_key='R1'
                          """).fetchone() == (1,)
        with rejected(db, psycopg.errors.UniqueViolation):
            s.add_message(db, uuid4(), s.key)
        assert db.execute("""SELECT storage_mode_at_admission,consent FROM family.message
                          """).fetchone() == ("on", s.consent)
        s.add(
            db,
            "processing_slot",
            lease_token=uuid4(),
            holder_conversation=s.conversation,
            holder_client_message_id=uuid4(),
            holder_request_id=uuid4(),
            lease_expires_at=END,
        )
        assert db.execute("DELETE FROM family.processing_slot").rowcount == 1
        assert db.execute("""SELECT delivery_confirmed_at,superseded_by_safety FROM family.reply
                            """).fetchone() == (None, False)
        assert not db.execute("""SELECT FROM information_schema.columns WHERE table_schema='family'
            AND table_name IN ('safety_event','safety_context','processing_slot')
            AND column_name IN ('text','alias','wording','body','payload','note')""").fetchall()


def test_T2_08_asset_metadata_and_contributors():
    s = Sample()
    s.content()
    with scoped(STAFF) as db:
        # The marker column is no longer updatable at all (review nit 1).
        with rejected(db, DENIED):
            db.execute("UPDATE content.card SET permanent_placeholder=false WHERE id=%s", (s.card,))
        with rejected(db, DENIED):
            db.execute("INSERT INTO content.asset DEFAULT VALUES")
    with scoped("content_writer") as db:
        # A not-null violation names its column, not a constraint.
        with rejected(db, psycopg.errors.NotNullViolation, column="hash"):
            insert(
                db,
                "content.asset",
                id=uuid4(),
                asset_id=uuid4(),
                kind="card",
                version=1,
                placeholder=True,
                synthetic=True,
                approval_state="unapproved",
            )
        insert(
            db,
            "content.contributor",
            card_version=s.card_version,
            staff_id=uuid4(),
            first_contributed_at=NOW,
        )
        assert db.execute(
            "SELECT count(*) FROM content.contributor WHERE card_version=%s", (s.card_version,)
        ).fetchone() == (2,)
    with scoped(STAFF) as db, rejected(db, DENIED):
        db.execute("DELETE FROM content.contributor")


def reject_adoption(s, report_id, card):
    with scoped(APP, s.family) as db:
        with rejected(db, DENIED):
            s.add(db, "exclusion", id=uuid4(), card=card, adverse_report_id=report_id)
            # Even within this transaction the guessed link cannot expose a report.
            assert not db.execute(
                "SELECT id FROM ops.adverse_report WHERE id=%s", (report_id,)
            ).fetchall()


def test_T2_08_reports_are_isolated_and_history_append_only():
    a, b = Sample().populate(), sample()
    reject_adoption(b, a.report_id, a.card)
    with scoped(APP, b.family) as db:
        assert not db.execute("SELECT id FROM ops.adverse_report").fetchall()
        assert not db.execute("SELECT report FROM ops.severity_history").fetchall()
        assert (
            db.execute(
                "UPDATE ops.adverse_report SET severity='S1' WHERE id=%s", (a.report_id,)
            ).rowcount
            == 0
        )
    with scoped(APP, a.family) as db:
        assert db.execute("SELECT id,severity FROM ops.adverse_report").fetchall() == [
            (a.report_id, "S2")
        ]
        with rejected(db, DENIED):
            db.execute("DELETE FROM ops.severity_history")
        with rejected(db, DENIED):
            db.execute("UPDATE ops.severity_history SET severity='S1'")
        with rejected(db, UNIQUE, reason="exclusion_family_id_card_key"):
            a.add(db, "exclusion", id=uuid4(), card=a.card)
    for role in (STAFF, WORKER):
        with scoped(role, a.family) as db:
            for table in ("adverse_report", "severity_history"):
                with rejected(db, DENIED):
                    db.execute(sql.SQL("SELECT * FROM ops.{}").format(sql.Identifier(table)))


def test_T2_08_amendment_keeps_one_link_and_immutable_history():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.report(db)
    with scoped(APP, s.family) as db:
        assert (
            db.execute(
                "UPDATE ops.adverse_report SET severity='S1' WHERE id=%s AND severity='S2'",
                (s.report_id,),
            ).rowcount
            == 1
        )
        insert(
            db,
            "ops.severity_history",
            report=s.report_id,
            sequence=2,
            actor_kind="parent",
            occurred_at=NOW + timedelta(minutes=1),
            severity="S1",
        )
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT card,adverse_report_id FROM family.exclusion").fetchall() == [
            (s.card, s.report_id)
        ]
        assert db.execute("SELECT id,severity FROM ops.adverse_report").fetchall() == [
            (s.report_id, "S1")
        ]
        assert db.execute("""SELECT report,sequence,severity FROM ops.severity_history
                           ORDER BY sequence""").fetchall() == [
            (s.report_id, 1, "S2"),
            (s.report_id, 2, "S1"),
        ]


@pytest.fixture
def purge_role():
    """A disposable role for testing cascade ordering only. No production ACL changes."""
    with connect() as admin:
        assert (admin.info.host, admin.info.port, admin.info.dbname, admin.info.user) == (
            "127.0.0.1",
            55432,
            "parvarish_test",
            "postgres",
        )
        assert (
            admin.execute("""SELECT rolcanlogin,rolsuper,rolbypassrls,
                 has_schema_privilege(oid,'family','USAGE')
                 FROM pg_roles WHERE rolname='t2_purge'""").fetchone()
            == (False,) * 4
        )
        with admin.transaction():
            admin.execute("GRANT USAGE ON SCHEMA family TO t2_purge")
            for table in ("family", "exclusion"):
                admin.execute(
                    sql.SQL("GRANT SELECT (family_id), DELETE ON family.{} TO t2_purge").format(
                        sql.Identifier(table)
                    )
                )
                admin.execute(
                    sql.SQL(
                        """CREATE POLICY t2_purge_scoped ON family.{} TO t2_purge
                       USING (family_id = nullif(current_setting('app.family_id',true),'')::uuid)"""
                    ).format(sql.Identifier(table))
                )
        try:
            yield "t2_purge"
        finally:
            with admin.transaction():
                for table in ("family", "exclusion"):
                    admin.execute(
                        sql.SQL("DROP POLICY t2_purge_scoped ON family.{}").format(
                            sql.Identifier(table)
                        )
                    )
                    admin.execute(
                        sql.SQL(
                            "REVOKE SELECT (family_id), DELETE ON family.{} FROM t2_purge"
                        ).format(sql.Identifier(table))
                    )
                admin.execute("REVOKE USAGE ON SCHEMA family FROM t2_purge")


def test_T2_09_purge_preserves_ledger_and_identifier_free_report(purge_role):
    a, b = Sample().populate(), Sample().populate()
    for role in (APP, WORKER):
        with scoped(role, a.family) as db, rejected(db, DENIED):
            db.execute("DELETE FROM family.family")
    with scoped(APP, a.family) as db:
        request = db.execute("SELECT * FROM ops.deletion_request").fetchall()
        tombstone = db.execute("SELECT * FROM ops.tombstone").fetchall()
        assert len(request) == len(tombstone) == 1
    with scoped(purge_role, a.family) as db:
        assert db.execute("DELETE FROM family.exclusion").rowcount == 1
        assert db.execute("DELETE FROM family.family").rowcount == 1
    with scoped(APP, a.family) as db:
        for name in FAMILY:
            assert not db.execute(
                sql.SQL("SELECT 1 FROM family.{}").format(sql.Identifier(name))
            ).fetchall(), name
        assert not db.execute("SELECT 1 FROM ops.adverse_report").fetchall()
        assert not db.execute("SELECT 1 FROM ops.severity_history").fetchall()
        assert db.execute("SELECT sign_in_subject FROM ops.deletion_request").fetchone() == (
            a.subject,
        )
        assert db.execute("SELECT client_message_id FROM ops.tombstone").fetchone()[0]
        assert db.execute("SELECT * FROM ops.deletion_request").fetchall() == request
        assert db.execute("SELECT * FROM ops.tombstone").fetchall() == tombstone
    with scoped(APP, b.family) as db:
        assert db.execute("SELECT adverse_report_id FROM family.exclusion").fetchall() == [
            (b.report_id,)
        ]
        assert db.execute("SELECT id FROM ops.adverse_report").fetchall() == [(b.report_id,)]
    reject_adoption(b, a.report_id, a.card)
    # Inspect only detached, family-free metadata as a fixture observer.
    with connect() as db:
        assert db.execute(
            """SELECT severity FROM ops.adverse_report WHERE id=%s""", (a.report_id,)
        ).fetchall() == [("S2",)]
        assert db.execute(
            """SELECT sequence,severity FROM ops.severity_history WHERE report=%s""", (a.report_id,)
        ).fetchall() == [(1, "S2")]
        for table, expected in [
            (
                "deletion_request",
                {
                    "id",
                    "family_id",
                    "sign_in_subject",
                    "state",
                    "provider_step",
                    "requested_at",
                    "completed_at",
                    "retain_until",
                },
            ),
            (
                "tombstone",
                {
                    "id",
                    "family_id",
                    "record_kind",
                    "record_id",
                    "client_message_id",
                    "deleted_at",
                    "retain_until",
                },
            ),
            ("adverse_report", {"id", "card", "severity", "created_at", "expires_at"}),
            ("severity_history", {"report", "sequence", "actor_kind", "occurred_at", "severity"}),
        ]:
            assert {
                r[0]
                for r in db.execute(
                    """SELECT column_name FROM information_schema.columns
                WHERE table_schema='ops' AND table_name=%s""",
                    (table,),
                )
            } == expected


def test_T2_09_id_only_retention_and_stale_snapshot():
    a, b = sample(), sample()
    snapshot = {a.family, b.family}
    with scoped(APP, a.family) as db:
        with rejected(db, CHECK, reason="tombstone_check"):
            insert(
                db,
                "ops.tombstone",
                id=uuid4(),
                family_id=a.family,
                record_kind="message",
                record_id=uuid4(),
                deleted_at=NOW,
                retain_until=END,
            )
        with rejected(db, CHECK, reason="tombstone_check1"):
            insert(
                db,
                "ops.tombstone",
                id=uuid4(),
                family_id=a.family,
                record_kind="message",
                record_id=uuid4(),
                client_message_id=uuid4(),
                deleted_at=END,
                retain_until=NOW,
            )
        a.ledger(db)
    with scoped(WORKER, a.family) as db:
        ledger = db.execute("SELECT family_id,retain_until FROM ops.deletion_request").fetchall()
        assert ledger == [(a.family, END)]

    # Model a restored family set. Its old ledger is not the independent checkpoint.
    def reconcile(current, checkpoint):
        if current is None or checkpoint is None or current != checkpoint:
            raise ValueError("unverified_checkpoint")
        return snapshot - {family for family, _ in current}

    for unavailable in (None, []):
        with pytest.raises(ValueError, match="unverified_checkpoint"):
            reconcile(unavailable, ledger)
    assert reconcile(ledger, [(a.family, END)]) == {b.family}


def test_T2_10_parent_replacement_is_atomic():
    s = sample(content=True)
    fresh, replacement = uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        s.clarification(db)
        s.add_message(db, fresh, uuid4())

    def supersede(db):
        return db.execute(
            """UPDATE family.answered_question SET invalidated_at=%s,
               reason_code='replaced',version=version+1
               WHERE id=%s AND version=1 AND invalidated_at IS NULL""",
            (NOW + timedelta(minutes=1), s.answered_question),
        ).rowcount

    with pytest.raises(FOREIGN) as caught, scoped(APP, s.family) as db:
        assert supersede(db) == 1
        s.add_answer(db, replacement, fresh, prompt=None, prompted=False, question_version=uuid4())
    assert refusal(caught.value) == "answered_question_question_version_fact_fkey"

    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT id,version,value_code,invalidated_at FROM family.answered_question"
        ).fetchall() == [(s.answered_question, 1, "declined", None)]
        assert supersede(db) == 1
        s.add_answer(
            db,
            replacement,
            fresh,
            prompt=None,
            prompted=False,
            value_code="yes",
            answered_at=NOW + timedelta(minutes=1),
        )

    with scoped(APP, s.family) as db:
        assert supersede(db) == 0
        assert db.execute("""SELECT id,version,reason_code FROM family.answered_question
                           WHERE invalidated_at IS NOT NULL""").fetchall() == [
            (s.answered_question, 2, "replaced")
        ]
        assert db.execute("""SELECT id,version,value_code,prompt,prompted,source_message
                FROM family.answered_question WHERE invalidated_at IS NULL""").fetchall() == [
            (replacement, 1, "yes", None, False, fresh)
        ]


def test_T2_10_question_scope_and_correction():
    s = sample(content=True)
    fresh = uuid4()
    with scoped(APP, s.family) as db:
        s.clarification(db)
        s.add_message(db, fresh, uuid4())
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT value_code,prompted FROM family.answered_question"
        ).fetchone() == ("declined", True)
        with rejected(db, UNIQUE, reason="current_answer"):
            s.add_answer(db, uuid4(), fresh, prompt=None, prompted=False)
        for wrong in (dict(fact=uuid4()), dict(question_version=uuid4())):
            with rejected(db, FOREIGN, reason="answered_question_question_version_fact_fkey"):
                s.add_answer(db, uuid4(), fresh, prompt=None, prompted=False, **wrong)

    # A replacement invalidates the current answer and inserts its successor in
    # one transaction (review m7). The loser waits on the row, invalidates
    # nothing, and its successor collides with the winner's current answer.
    def replace():
        with scoped(APP, s.family) as db:
            db.execute(
                """UPDATE family.answered_question SET invalidated_at=%s,
               reason_code='replaced',version=version+1
               WHERE id=%s AND invalidated_at IS NULL""",
                (NOW, s.answered_question),
            )
            s.add_answer(db, uuid4(), fresh, prompt=None, prompted=False, value_code="yes")

    race(replace, replace)
    with scoped(APP, s.family) as db:
        assert db.execute("""SELECT value_code,prompt,prompted FROM family.answered_question
                           WHERE invalidated_at IS NULL""").fetchall() == [("yes", None, False)]
        assert db.execute("SELECT count(*) FROM family.safety_event").fetchone() == (0,)
    with scoped(WORKER, s.family) as db, rejected(db, DENIED):
        db.execute("SELECT value_code FROM family.answered_question")


def test_T2_04_T2_10_expiry_scrubs_words_spans_answers_and_hashes(monkeypatch):
    # Simulate data already due for expiry without sleeps or a production test hook.
    deadline = NOW + timedelta(hours=1)
    monkeypatch.setattr(t2_support, "END", deadline)
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.clarification(db)
    queue(s, "expiry", s.message)
    with scoped(WORKER, s.family) as db, s.effect(db):
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (s.message,))
        db.execute("UPDATE family.reply_block SET wording=NULL WHERE reply=%s", (s.reply,))
        db.execute(
            """UPDATE family.extracted_field SET span_start=NULL,span_end=NULL,state='expired'
                   WHERE moment=%s AND field_code='behaviour'""",
            (s.moment,),
        )
        db.execute(
            """UPDATE family.answered_question SET value_code=NULL,span_start=NULL,
            span_end=NULL,invalidated_at=%s,reason_code='expired' WHERE id=%s""",
            (deadline, s.answered_question),
        )
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT text,text_hash FROM family.message").fetchone() == (None, None)
        assert db.execute("SELECT wording FROM family.reply_block").fetchone() == (None,)
        assert db.execute("SELECT claim FROM family.block_claim").fetchone() == (s.claim,)
        assert db.execute("SELECT card_version FROM family.reply_card").fetchone() == (
            s.card_version,
        )
        assert not db.execute("""SELECT 1 FROM family.extracted_field
            WHERE span_start IS NOT NULL OR span_end IS NOT NULL""").fetchall()
        assert db.execute("""SELECT value_code,span_start,span_end,reason_code,source_message
            FROM family.answered_question""").fetchone() == (None, None, None, "expired", s.message)
        assert db.execute("SELECT id FROM family.moment").fetchone() == (s.moment,)


def test_T2_08_uncited_drafts_are_private_to_editorial_staff():
    draft = Sample()
    draft.content(approved=False)
    cited = Sample()
    cited.content(approved=False)
    other = sample()
    with t2_support.editorial() as (db, _):
        assert db.execute(
            "SELECT lifecycle FROM content.card_version WHERE id IN (%s,%s)",
            (draft.card_version, cited.card_version),
        ).fetchall() == [("draft",), ("draft",)]
    # Founder decision D-B: a draft is cited only under a recorded exception.
    # Once the exception is withdrawn, only the family that cited it keeps it.
    allow_preview(card_version=cited.card_version)
    with scoped(APP, cited.family) as db:
        cited.start(db)
        cited.record_moment(db)
        cited.add_reply(db)
    allow_preview(card_version=cited.card_version, allowed=False)
    for family in (cited.family, other.family):
        with scoped(APP, family) as db:
            assert db.execute(
                "SELECT id FROM content.card_claim WHERE card_version IN (%s,%s)",
                (draft.card_version, cited.card_version),
            ).fetchall() == ([(cited.claim,)] if family == cited.family else [])
            assert not db.execute(
                "SELECT option_code FROM content.question_option WHERE question_version=%s",
                (draft.question,),
            ).fetchall()


def test_T2_10_unprompted_answer_requires_prior_replacement():
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "incident",
            id=s.incident,
            conversation=s.conversation,
            anchor_message=s.message,
            opened_at=NOW,
            version=1,
        )
        with rejected(db, CHECK, reason="answer_replacement"):
            s.add_answer(db, uuid4(), s.message, prompt=None, prompted=False)
        assert not db.execute("SELECT id FROM family.answered_question").fetchall()


def test_T2_09_provider_completion_stays_closed_after_purge(purge_role):
    s = Sample().populate()
    with scoped(purge_role, s.family) as db:
        assert db.execute("DELETE FROM family.exclusion").rowcount == 1
        assert db.execute("DELETE FROM family.family").rowcount == 1
    with scoped(WORKER, s.family) as db:
        s.bind_job(db)
        with rejected(db, CHECK, reason="worker_lease"):
            db.execute(
                """UPDATE ops.deletion_request SET provider_step='done',
                   state='completed', completed_at=%s""",
                (NOW + timedelta(minutes=1),),
            )
        assert db.execute("SELECT state,provider_step FROM ops.deletion_request").fetchall() == [
            ("pending", "queued")
        ]


# Database review of PR #23 at 792c7e4: guarantees that were missing or unproven.


def expire(s):
    """Run one expiry job on the sample's message. Its deadline must have passed."""
    queue(s, "expiry", s.message)
    with scoped(WORKER, s.family) as db, s.effect(db):
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (s.message,))


def open_prompt(s, db):
    """An open incident and clarification prompt, with no answer yet."""
    s.add(
        db,
        "incident",
        id=s.incident,
        conversation=s.conversation,
        anchor_message=s.message,
        opened_at=NOW,
        version=1,
    )
    s.add(
        db,
        "prompt",
        id=s.prompt,
        conversation=s.conversation,
        child=s.child,
        reply=s.reply,
        incident=s.incident,
        kind="clarification",
        question_version=s.question,
        opened_at=NOW,
        expires_at=END,
        outcome="open",
    )


def test_T2_02_inheriting_identity_is_refused_by_every_guard():
    """M1. A login role that inherits a runtime role without SET ROLE keeps the
    grants and policies but must not pass the integrity checks."""
    s = Sample().populate()
    with connect() as db, heir(db, APP, s.family):
        with rejected(db, DENIED, reason="runtime_identity"):
            s.add(
                db,
                "child",
                id=uuid4(),
                alias="C",
                birth_year=2019,
                birth_month=1,
                reporter=s.caregiver,
                version=1,
            )
        with rejected(db, DENIED, reason="runtime_identity"):
            db.execute("UPDATE family.job SET state=state")
        with rejected(db, DENIED, reason="runtime_identity"):
            db.execute("DELETE FROM family.dependency WHERE derived=%s", (s.reply,))
        assert db.execute(
            "SELECT count(*) FROM family.dependency WHERE derived=%s", (s.reply,)
        ).fetchone() == (2,)
    with connect() as db, heir(db, WORKER, s.family):
        with rejected(db, DENIED, reason="runtime_identity"):
            db.execute("UPDATE family.job SET run_at=now()")
        with rejected(db, DENIED, reason="runtime_identity"):
            db.execute("DELETE FROM family.revision")
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT count(*) FROM family.revision").fetchone()[0] >= 1
    # The checks added for D-A and D-B fail closed the same way. On family tables
    # the scope check fires first; ops and content tables have no such check.
    with connect() as db, heir(db, APP, s.family):
        with rejected(db, DENIED, reason="runtime_identity"):
            s.add(db, "reply_card", reply=s.reply, card_version=s.card_version)
        with rejected(db, DENIED, reason="runtime_identity"):
            insert(
                db,
                "ops.adverse_report",
                id=uuid4(),
                card=s.card,
                severity="S1",
                created_at=NOW,
            )
        with rejected(db, DENIED, reason="runtime_identity"):
            insert(
                db,
                "ops.severity_history",
                report=s.report_id,
                sequence=2,
                actor_kind="parent",
                occurred_at=NOW,
                severity="S2",
            )
    with connect() as db, heir(db, STAFF):
        with rejected(db, DENIED, reason="runtime_identity"):
            insert(
                db,
                "content.setting_change",
                id=uuid4(),
                setting="draft_citation",
                sequence=1,
                enabled=True,
                changed_by=uuid4(),
                changed_at=NOW,
                reason="synthetic",
            )
        with rejected(db, DENIED, reason="runtime_identity"):
            insert(
                db,
                "content.preview_exception",
                id=uuid4(),
                card_version=s.card_version,
                sequence=1,
                allowed=True,
                changed_by=uuid4(),
                changed_at=NOW,
                reason="synthetic",
            )


def test_T2_06_tombstoned_source_fails_running_job_at_commit():
    """M3. A tombstone cancels nothing. The job stays running, every write passes
    its own check, and verify_effect rejects the commit for its stale source."""
    s = sample()
    with scoped(APP, s.family) as db:
        s.queue(db, s.job, s.moment)
        s.add(db, "job_source", job=s.job, record=s.child, version=1)
        insert(
            db,
            "ops.tombstone",
            id=uuid4(),
            family_id=s.family,
            record_kind="child",
            record_id=s.child,
            deleted_at=NOW,
            retain_until=END,
        )
    with scoped(WORKER, s.family) as db:
        s.claim_job(db)
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT state FROM family.job").fetchone() == ("running",)
    # No savepoint: the deferred check must fire at the real commit.
    with pytest.raises(CHECK) as caught, scoped(WORKER, s.family) as db, s.effect(db):
        s.label(db, s.derived_label)
    assert refusal(caught.value) == "effect_source"
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT state FROM family.job").fetchone() == ("running",)
        assert not db.execute("SELECT 1 FROM family.derived_label").fetchall()
        assert not db.execute("SELECT 1 FROM family.job_effect").fetchall()


def test_T2_04_message_expiry_clears_later_reply_wording(monkeypatch):
    """m1. Reply wording shares the message's raw-text retention, so a reply
    with a later deadline of its own cannot block the message's expiry."""
    later = t2_support.END
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = Sample()
    s.content()
    with scoped(APP, s.family) as db:
        s.start(db)
        s.record_moment(db)
        s.add_reply(db, expires_at=later)
    expire(s)
    with scoped(APP, s.family) as db:
        assert db.execute("SELECT text FROM family.message").fetchone() == (None,)
        assert db.execute("SELECT wording FROM family.reply_block").fetchone() == (None,)
        assert db.execute("SELECT expires_at FROM family.reply").fetchone() == (later,)


def test_T2_04_expired_text_cannot_be_restored(monkeypatch):
    """m6. Expired words cannot be put back, even by the application."""
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = sample()
    expire(s)
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="message_text_expired"):
            db.execute(
                "UPDATE family.message SET text=%s,text_hash=%s,version=2 WHERE id=%s",
                (MARKER, DIGEST, s.message),
            )
        assert db.execute("SELECT text,text_hash,version FROM family.message").fetchone() == (
            None,
            None,
            1,
        )


def test_T2_10_expiry_keeps_replacement_provenance(monkeypatch):
    """m7. Expiry scrubs a replaced answer's value without rewriting why it ended."""
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = sample(content=True)
    fresh, replacement = uuid4(), uuid4()
    replaced_at = NOW + timedelta(minutes=1)
    with scoped(APP, s.family) as db:
        s.clarification(db)
        s.add_message(db, fresh, uuid4())
    with scoped(APP, s.family) as db:
        db.execute(
            """UPDATE family.answered_question SET invalidated_at=%s,
               reason_code='replaced',version=2 WHERE id=%s""",
            (replaced_at, s.answered_question),
        )
        s.add_answer(
            db,
            replacement,
            fresh,
            prompt=None,
            prompted=False,
            value_code="yes",
            answered_at=replaced_at,
        )
    expire(s)
    with scoped(APP, s.family) as db:
        assert db.execute(
            """SELECT id,value_code,span_start,reason_code,invalidated_at
               FROM family.answered_question ORDER BY answered_at"""
        ).fetchall() == [
            (s.answered_question, None, None, "replaced", replaced_at),
            (replacement, "yes", None, None, None),
        ]


def test_T2_10_replacement_is_bound_to_its_transaction():
    """m7. An unprompted answer needs the replaced row from its own transaction."""
    s = sample(content=True)
    fresh = uuid4()
    with scoped(APP, s.family) as db:
        s.clarification(db)
        s.add_message(db, fresh, uuid4())
    with scoped(APP, s.family) as db:
        db.execute(
            """UPDATE family.answered_question SET invalidated_at=%s,
               reason_code='replaced',version=2 WHERE id=%s""",
            (NOW, s.answered_question),
        )
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="answer_replacement"):
            s.add_answer(db, uuid4(), fresh, prompt=None, prompted=False, value_code="yes")
        assert not db.execute(
            "SELECT 1 FROM family.answered_question WHERE invalidated_at IS NULL"
        ).fetchall()


def test_T2_08_report_codes_are_bounded_and_parent_only():
    """m2. Codes that survive deletion are bounded, and the app acts as the parent only."""
    s = sample(content=True)
    with scoped(APP, s.family) as db:
        s.report(db)
    long_code = "S" + uuid4().hex
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="severity_actor"):
            insert(
                db,
                "ops.severity_history",
                report=s.report_id,
                sequence=2,
                actor_kind="reviewer",
                occurred_at=NOW,
                severity="S2",
            )
        with rejected(db, CHECK):
            db.execute(
                "UPDATE ops.adverse_report SET severity=%s WHERE id=%s", (long_code, s.report_id)
            )
            insert(
                db,
                "ops.severity_history",
                report=s.report_id,
                sequence=2,
                actor_kind="parent",
                occurred_at=NOW,
                severity=long_code,
            )
    with scoped(APP) as db, rejected(db, CHECK):
        db.execute("SELECT ops.log_gap(%s,'5_8','help_now')", ("e" + uuid4().hex,))


def test_T2_09_app_requests_start_pending():
    """m3. Only the deletion path may complete a request, never the app's insert."""
    s = sample()
    with scoped(APP, s.family) as db:
        for state, step, done in (
            ("completed", "done", NOW),
            ("pending", "done", None),
            ("running", "queued", None),
        ):
            with rejected(db, CHECK, reason="deletion_request_initial"):
                insert(
                    db,
                    "ops.deletion_request",
                    id=uuid4(),
                    family_id=s.family,
                    sign_in_subject=s.subject,
                    state=state,
                    provider_step=step,
                    requested_at=NOW,
                    completed_at=done,
                    retain_until=END,
                )
        s.ledger(db)
        assert db.execute("SELECT state,provider_step FROM ops.deletion_request").fetchall() == [
            ("pending", "queued")
        ]


def test_T2_07_admission_needs_live_storage_consent():
    """m9(a). Storage off or superseded consent stops admission until re-enabled."""
    s = sample()
    first, second = NOW + timedelta(minutes=1), NOW + timedelta(minutes=2)
    off, on = uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.consent SET superseded_at=%s WHERE id=%s", (first, s.consent))
        s.add(
            db,
            "consent",
            id=off,
            version=2,
            storage_on=False,
            retention_policy="pilot",
            chosen_at=first,
        )
        with rejected(db, CHECK, reason="consent_inactive"):
            s.add_message(db, uuid4(), uuid4())
        s.consent = off
        with rejected(db, CHECK, reason="consent_inactive"):
            s.add_message(db, uuid4(), uuid4())
        db.execute("UPDATE family.consent SET superseded_at=%s WHERE id=%s", (second, off))
        s.add(
            db,
            "consent",
            id=on,
            version=3,
            storage_on=True,
            retention_policy="pilot",
            chosen_at=second,
        )
        s.consent = on
        s.add_message(db, uuid4(), uuid4())
        assert db.execute("SELECT count(*) FROM family.message").fetchone() == (2,)


def test_T2_09_gap_log_is_one_typed_definer_function():
    """m9(b). ops.log_gap: app positive case, typed arguments, refusal for every other role."""
    code = "evt_" + uuid4().hex[:8]
    with scoped(APP) as db:
        for _ in range(2):
            db.execute("SELECT ops.log_gap(%s,'5_8','help_now')", (code,))
        with rejected(db, CHECK):
            db.execute("SELECT ops.log_gap(%s,'4_7','help_now')", (code,))
        with rejected(db, CHECK):
            db.execute("SELECT ops.log_gap(%s,'5_8','free text')", (code,))
        with rejected(db, DENIED):
            db.execute("SELECT * FROM ops.gap_log")
    for role in (WORKER, STAFF, "anon", "authenticated", "service_role"):
        with connect() as db, transaction(db, role), rejected(db, DENIED):
            db.execute("SELECT ops.log_gap(%s,'5_8','help_now')", (code,))
    with connect() as db:
        assert db.execute(
            "SELECT count(*) FROM ops.gap_log WHERE event_type=%s", (code,)
        ).fetchone() == (1,)
        assert db.execute("""SELECT prosecdef,proconfig,pg_get_function_identity_arguments(oid)
            FROM pg_proc WHERE oid='ops.log_gap(text,text,text)'::regprocedure""").fetchone() == (
            True,
            ["search_path=pg_catalog, pg_temp"],
            "event_type text, age_band text, intent text",
        )


def test_T2_10_one_current_answer_per_prompt():
    """m9(c). The partial unique index on a prompt's current answer."""
    s = sample(content=True)
    second = uuid4()
    with scoped(APP, s.family) as db:
        s.clarification(db)
        s.add(
            db,
            "incident",
            id=second,
            conversation=s.conversation,
            anchor_message=s.message,
            opened_at=NOW,
            version=1,
        )
        # 0006: a question asked about one happening takes no answer for another.
        with rejected(db, CHECK, reason="answer_scope"):
            s.add_answer(db, uuid4(), s.message, incident=second)
        with rejected(db, UNIQUE, reason="current_prompt_answer"):
            s.add_answer(db, uuid4(), s.message)
        # The index itself ignores the happening: a question tied to none (asked
        # from a plan) still takes one current answer, whichever incident it names.
        planned, third = uuid4(), uuid4()
        s.plan_step(db, s.plan)
        s.add(
            db,
            "prompt",
            id=planned,
            conversation=s.conversation,
            child=s.child,
            plan=s.plan,
            kind="clarification",
            question_version=s.question,
            opened_at=NOW,
            expires_at=END,
            outcome="open",
        )
        s.add(
            db,
            "incident",
            id=third,
            conversation=s.conversation,
            anchor_message=s.message,
            opened_at=NOW,
            version=1,
        )
        s.add_answer(db, uuid4(), s.message, incident=second, prompt=planned)
        with rejected(db, UNIQUE, reason="current_prompt_answer"):
            s.add_answer(db, uuid4(), s.message, incident=third, prompt=planned)


def test_T2_09_running_lease_cannot_advance_provider_step():
    """m9(d). Even a valid running lease with its effect cannot complete a request."""
    s = sample()
    with scoped(APP, s.family) as db:
        s.ledger(db)
    queue(s)
    with scoped(WORKER, s.family) as db:
        s.bind_job(db)
        with rejected(db, CHECK, reason="worker_kind"):
            s.add(db, "job_effect", job=s.job, effect_key=s.job_effect, applied_at=NOW)
            db.execute(
                """UPDATE ops.deletion_request SET provider_step='done',
                   state='completed', completed_at=%s""",
                (NOW + timedelta(minutes=1),),
            )
        assert db.execute("SELECT state,provider_step FROM ops.deletion_request").fetchall() == [
            ("pending", "queued")
        ]


def test_T2_08_reports_need_a_family_link():
    """m9(e). No report without the family's own link, and no history on another family's."""
    a, b = Sample().populate(), sample(content=True)
    with scoped(APP, b.family) as db:
        with rejected(db, DENIED):
            insert(
                db,
                "ops.adverse_report",
                id=uuid4(),
                card=b.card,
                severity="S1",
                created_at=NOW,
            )
        with rejected(db, CHECK, reason="severity_sequence"):
            insert(
                db,
                "ops.severity_history",
                report=a.report_id,
                sequence=2,
                actor_kind="parent",
                occurred_at=NOW,
                severity="S2",
            )
    with connect() as db:
        assert db.execute(
            "SELECT sequence FROM ops.severity_history WHERE report=%s", (a.report_id,)
        ).fetchall() == [(1,)]


@pytest.mark.parametrize("case", ["closed_incident", "closed_conversation", "expired", "foreign"])
def test_T2_10_answers_need_open_live_scope(case, monkeypatch):
    """m9(f). Closed incident or conversation, expired message, prompt elsewhere."""
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = sample(content=True)
    later = NOW + timedelta(minutes=1)
    prompt = s.prompt
    with scoped(APP, s.family) as db:
        open_prompt(s, db)
        if case == "foreign":
            other, prompt = uuid4(), uuid4()
            s.plan_step(db, s.plan)
            s.add(db, "conversation", id=other, opened_at=NOW, version=1)
            s.add(
                db,
                "prompt",
                id=prompt,
                conversation=other,
                child=s.child,
                plan=s.plan,
                kind="clarification",
                question_version=s.question,
                opened_at=NOW,
                expires_at=END,
                outcome="open",
            )
    if case == "expired":
        expire(s)
    with scoped(APP, s.family) as db:
        if case == "closed_incident":
            db.execute("UPDATE family.incident SET closed_at=%s,version=2", (later,))
        if case == "closed_conversation":
            db.execute(
                "UPDATE family.conversation SET closed_at=%s,version=2 WHERE id=%s",
                (later, s.conversation),
            )
        with rejected(db, CHECK, reason="answer_scope"):
            s.add_answer(db, uuid4(), s.message, prompt=prompt)
        assert not db.execute("SELECT 1 FROM family.answered_question").fetchall()
