"""0006: what the record keeps. Synthetic data only, on the disposable database.

Each refusal is proved twice: the guard refuses with its own code, and with that
one guard removed inside a rolled-back transaction the same act succeeds.
"""

import os
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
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
    connect,
    heir,
    insert,
    rejected,
    scoped,
    transaction,
)

pytestmark = pytest.mark.database
CHECK = psycopg.errors.CheckViolation
DENIED = psycopg.errors.InsufficientPrivilege
NOT_NULL = psycopg.errors.NotNullViolation
UNIQUE = psycopg.errors.UniqueViolation
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


# --- Fixtures ----------------------------------------------------------------------


def asked(second_child=True):
    """A family with two children, one reply, one open incident and one open question."""
    s = Sample()
    s.content()
    s.fact_definition()
    s.sibling = uuid4()
    with scoped(APP, s.family) as db:
        s.start(db)
        if second_child:
            s.add(
                db,
                "child",
                id=s.sibling,
                alias="B",
                birth_year=2016,
                birth_month=2,
                reporter=s.caregiver,
                version=1,
            )
        s.add_message(db, s.message, s.key)
        s.add_reply(db)
        s.add(
            db,
            "incident",
            id=s.incident,
            conversation=s.conversation,
            anchor_message=s.message,
            opened_at=NOW,
            version=1,
        )
        ask(s, db, s.prompt)
    return s


def ask(s, db, key, **overrides):
    values = dict(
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
    s.add(db, "prompt", id=key, **(values | overrides))


def tap(s, db, key, **overrides):
    values = dict(
        conversation=s.conversation,
        client_message_id=uuid4(),
        received_at=datetime.now(UTC),
        expires_at=t2_support.END,
        storage_mode_at_admission="on",
        consent=s.consent,
        safety_state_version_read=0,
        lease_token=uuid4(),
        version=1,
        answers_prompt=s.prompt,
        child=s.child,
        text_hash=DIGEST,  # the caller's fingerprint of question and option
    )
    s.add(db, "message", id=key, **(values | overrides))


def second_incident(s, db, conversation=None, anchor=None):
    key = uuid4()
    s.add(
        db,
        "incident",
        id=key,
        conversation=conversation or s.conversation,
        anchor_message=anchor or s.message,
        opened_at=NOW,
        version=1,
    )
    return key


def queue(s, kind, *records):
    job = uuid4()
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "job",
            id=job,
            kind=kind,
            deduplication_key=job,
            state="queued",
            run_at=NOW,
            attempts=0,
            retry_limit=2,
        )
        for record in records:
            s.add(db, "job_source", job=job, record=record, version=1)
    return job


def claim(db, job, *, seconds=300):
    token = uuid4()
    assert (
        db.execute(
            """UPDATE family.job SET state='running', lease_token=%s,
               lease_until=clock_timestamp()+make_interval(secs => %s), attempts=attempts+1
               WHERE id=%s AND state='queued'""",
            (token, seconds, job),
        ).rowcount
        == 1
    )
    bind(db, job, token)
    return token


def bind(db, job, token):
    db.execute(
        "SELECT set_config('app.job_id',%s,true), set_config('app.lease_token',%s,true)",
        (str(job), str(token)),
    )


def read(db):
    return db.execute("SELECT family.job_message_text()").fetchone()[0]


def expire(s, message):
    """The worker's own expiry path, for a message whose time has passed."""
    job = queue(s, "expiry", message)
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (message,))
        db.execute("UPDATE family.reply_block SET wording=NULL WHERE reply=%s", (s.reply,))
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )


def make_due(s, message):
    """Move one message's deadline into the past, as if its time had gone by.

    Nothing new may be recorded from expired words and no runtime role can move a
    deadline, so the owner does it with triggers off.
    """
    past = NOW + timedelta(hours=1)
    with connect() as db, db.transaction():
        db.execute("SET LOCAL session_replication_role = replica")
        for statement in (
            "UPDATE family.message SET received_at=least(received_at,'2024-01-01Z'),expires_at=%s"
            " WHERE family_id=%s AND id=%s",
            "UPDATE family.stated_fact SET valid_until=%s WHERE family_id=%s AND source_message=%s",
            "UPDATE family.answered_question SET valid_until=%s"
            " WHERE family_id=%s AND source_message=%s",
        ):
            db.execute(statement, (past, s.family, message))


def latest(db, s, excluding=None):
    return db.execute(
        "SELECT family.latest_words_at(%s,%s)", (s.conversation, excluding)
    ).fetchone()[0]


# --- A tapped answer has no words ---------------------------------------------------


def test_T7_a_tap_is_kept_without_words_and_answers_its_own_question():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        tap(s, db, key)
        s.add_answer(db, uuid4(), key, value_code="yes")
        assert db.execute(
            "SELECT text,answers_prompt,child FROM family.message WHERE id=%s", (key,)
        ).fetchone() == (None, s.prompt, s.child)
        # The fingerprint is set once: no other tap written over it, no early erasing.
        for other in (b"x" * 32, None):
            with rejected(db, CHECK, reason="message_tap_fingerprint"):
                db.execute(
                    "UPDATE family.message SET text_hash=%s,version=2 WHERE id=%s", (other, key)
                )


def test_T7_a_taps_fingerprint_goes_when_words_would(monkeypatch):
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        tap(s, db, key, received_at=NOW)
    job = queue(s, "expiry", key)
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (key,))
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT text_hash FROM family.message WHERE id=%s", (key,)
        ).fetchone() == (None,)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"answers_prompt": None}, "message_text_required"),
        ({"text": "words", "text_hash": DIGEST}, "message_tap_words"),
        ({"child": "sibling"}, "message_tap_question"),
        ({"answers_prompt": "elsewhere"}, "message_tap_question"),
        ({"text_hash": None}, "message_tap_fingerprint"),
    ],
    ids=[
        "wordless_without_question",
        "tap_with_words",
        "other_child",
        "other_conversation",
        "no_fingerprint",
    ],
)
def test_T7_a_wordless_message_is_only_a_tap_on_its_own_question(change, reason):
    s, elsewhere = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add(db, "conversation", id=elsewhere, opened_at=NOW, version=1)
        if change.get("child") == "sibling":
            change = {"child": s.sibling}
        if change.get("answers_prompt") == "elsewhere":
            # The question belongs to another conversation than this tap.
            change = {"conversation": elsewhere}
        with rejected(db, CHECK, reason=reason):
            tap(s, db, uuid4(), **change)


def test_T7_a_tap_answers_no_other_question_incident_or_quote():
    s, key, other_question = asked(), uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        other_incident = second_incident(s, db)
        ask(s, db, other_question)
        tap(s, db, key)
        for overrides in (
            {"prompt": other_question},
            {"incident": other_incident},
            {"span_start": 0, "span_end": 1},
        ):
            with rejected(db, CHECK, reason="answer_scope"):
                s.add_answer(db, uuid4(), key, value_code="yes", **overrides)


# --- The two times ------------------------------------------------------------------


def test_T7_latest_words_count_words_and_safety_detections_never_a_tap():
    s, other = asked(), asked()
    words = uuid4()
    with scoped(APP, s.family) as db:
        first = latest(db, s)
        assert first > NOW, "the database's own time, not the old application time"
        tap(s, db, uuid4())
        assert latest(db, s) == first
        s.add_message(db, words, uuid4())
        second = latest(db, s)
        assert second > first and latest(db, s, excluding=words) == first
        later = second + timedelta(hours=1)
        s.add(
            db,
            "safety_event",
            id=uuid4(),
            conversation=s.conversation,
            kind="concern",
            detected_at=later,
            boot_number=1,
            family_epoch=1,
            rule_ids=[uuid4()],
            tier="urgent",
            action="respond",
            client_message_hash=DIGEST,
            response_key="R1",
            consent_snapshot="on",
            restoration="active",
            reason="detected",
        )
        assert latest(db, s) == later
    with scoped(APP, other.family) as db:
        assert latest(db, s) is None


def test_T7_the_caller_cannot_set_the_database_time_and_a_question_takes_the_earlier():
    s, key, question = asked(), uuid4(), uuid4()
    ahead = datetime.now(UTC) + timedelta(days=1)
    with scoped(APP, s.family) as db:
        tap(s, db, key, recorded_at=NOW)
        assert (
            db.execute("SELECT recorded_at FROM family.message WHERE id=%s", (key,)).fetchone()[0]
            > NOW
        )
        ask(s, db, question, opened_at=ahead, expires_at=ahead, recorded_at=ahead)
        opened, recorded, asked_at = db.execute(
            "SELECT opened_at,recorded_at,family.asked_at(id) FROM family.prompt WHERE id=%s",
            (question,),
        ).fetchone()
        assert asked_at == recorded < opened


# --- Questions ----------------------------------------------------------------------


def test_T7_a_question_in_a_reply_names_an_incident_of_its_conversation():
    s, elsewhere = asked(), uuid4()
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="prompt_incident_required"):
            ask(s, db, uuid4(), incident=None)
        s.add(db, "conversation", id=elsewhere, opened_at=NOW, version=1)
        message = uuid4()
        s.add(
            db,
            "message",
            id=message,
            conversation=elsewhere,
            client_message_id=uuid4(),
            text_hash=DIGEST,
            text="elsewhere",
            received_at=NOW,
            expires_at=END,
            storage_mode_at_admission="on",
            consent=s.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
        )
        foreign = second_incident(s, db, elsewhere, message)
        with rejected(db, CHECK, reason="prompt_incident"):
            ask(s, db, uuid4(), incident=foreign)


def test_T7_which_child_is_a_question_about_no_child():
    s = asked()
    with scoped(APP, s.family) as db:
        ask(s, db, uuid4(), kind="which_child", child=None, question_version=None, incident=None)
        with rejected(db, CHECK, reason="prompt_which_child_check"):
            ask(s, db, uuid4(), kind="which_child", question_version=None)


# --- What was mentioned in passing -------------------------------------------------


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"child": None}, "stated_fact_child_check"),
        ({"value_code": None}, "stated_fact_content_check"),
        ({"span_start": None, "span_end": None}, "stated_fact_content_check"),
        ({"value_code": "declined"}, "stated_fact_value_check"),
        ({"source": "neighbour"}, "stated_fact_source_check"),
        ({"fact": None, "fact_revision": None}, "stated_fact_topic_check"),
        ({"span_end": 99}, "stated_scope"),
        ({"valid_until": END + timedelta(days=1)}, "stated_scope"),
    ],
)
def test_T7_a_stated_fact_says_something_real(change, reason):
    s = asked()
    with scoped(APP, s.family) as db, rejected(db, CHECK, reason=reason):
        s.add_stated(db, uuid4(), s.message, **change)


def test_T7_a_worry_with_no_child_and_no_value_is_kept_and_stays_in_its_family():
    s, other, key = asked(), asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(
            db,
            key,
            s.message,
            child=None,
            concern=True,
            value_code=None,
            span_start=None,
            span_end=None,
            source="someone_else",
        )
    with scoped(APP, other.family) as db:
        assert not db.execute("SELECT 1 FROM family.stated_fact").fetchall()
        assert (
            db.execute(
                "UPDATE family.stated_fact SET version=version+1,invalidated_at=%s,"
                "reason_code='closed' WHERE id=%s",
                (NOW, key),
            ).rowcount
            == 0
        )
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT child,concern,source FROM family.stated_fact WHERE id=%s", (key,)
        ).fetchone() == (None, True, "someone_else")


def test_T7_a_stated_fact_needs_an_open_incident_and_words():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        tap(s, db, key)
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), key, span_start=None, span_end=None, concern=True)
        db.execute(
            "UPDATE family.incident SET closed_at=%s,version=2 WHERE id=%s", (NOW, s.incident)
        )
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), s.message)


def test_T7_a_stated_fact_can_be_ended_once_and_never_rewritten_or_removed():
    s, key = asked(), uuid4()
    end = "UPDATE family.stated_fact SET invalidated_at=%s,reason_code=%s,version=%s WHERE id=%s"
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message, source="someone_else")
        for column, value in (("source", "parent"), ("concern", True), ("child", s.sibling)):
            with rejected(db, DENIED):
                db.execute(
                    sql.SQL("UPDATE family.stated_fact SET {}=%s WHERE id=%s").format(
                        sql.Identifier(column)
                    ),
                    (value, key),
                )
        assert db.execute("DELETE FROM family.stated_fact WHERE id=%s", (key,)).rowcount == 0
        with rejected(db, CHECK, reason="stated_update"):
            db.execute(end, (NOW, "expired", 2, key))
        db.execute(end, (NOW, "replaced", 2, key))
        with rejected(db, CHECK, reason="stated_update"):
            db.execute(end, (NOW, "closed", 3, key))


def test_T7_a_stated_fact_goes_when_its_message_goes():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
        db.execute("DELETE FROM family.dependency WHERE derived=%s", (key,))
        assert not db.execute("SELECT 1 FROM family.stated_fact").fetchall()
        assert not db.execute("SELECT 1 FROM family.record WHERE id=%s", (key,)).fetchall()


def test_T7_expiry_leaves_nothing_of_what_was_mentioned():
    s, current, replaced = asked(), uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, current, s.message, concern=True)
        s.add_stated(db, replaced, s.message)
        db.execute(
            "UPDATE family.stated_fact SET invalidated_at=%s,reason_code='replaced',version=2 "
            "WHERE id=%s",
            (NOW, replaced),
        )
    make_due(s, s.message)
    expire(s, s.message)
    with scoped(APP, s.family) as db:
        rows = db.execute(
            "SELECT id,fact,value_code,span_start,child,concern,reason_code FROM family.stated_fact"
        ).fetchall()
        assert sorted(rows) == sorted(
            [
                (current, None, None, None, None, False, "expired"),
                (replaced, None, None, None, None, False, "replaced"),
            ]
        )


def test_T7_the_worker_cannot_scrub_early_or_rewrite_a_stated_fact():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
    job = queue(s, "expiry", s.message)
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        with rejected(db, CHECK, reason="worker_target"):
            db.execute(
                "UPDATE family.stated_fact SET fact=NULL,fact_revision=NULL,value_code=NULL,"
                "span_start=NULL,span_end=NULL,child=NULL,concern=false,invalidated_at=%s,"
                "reason_code='expired' WHERE id=%s",
                (END, key),
            )
        with rejected(db, DENIED):
            db.execute("UPDATE family.stated_fact SET source='parent' WHERE id=%s", (key,))
        raise psycopg.Rollback()


# --- Who said it --------------------------------------------------------------------


def reported(s, db, source="someone_else", label="someone_else_said"):
    moment, message = uuid4(), uuid4()
    s.add_message(db, message, uuid4())
    s.add(
        db,
        "moment",
        id=moment,
        message=message,
        reporter=s.caregiver,
        source_label=label,
        reported_at=NOW,
        prompted=False,
        entry_type="observation",
        version=1,
    )
    s.link(db, moment, message)
    field(s, db, moment, message, source=source)
    return moment, message


def field(s, db, moment, message, **overrides):
    values = dict(field_code="behaviour", span_start=0, span_end=1, state="sourced")
    s.add(db, "extracted_field", moment=moment, message=message, **(values | overrides))


def test_T7_every_new_field_says_who_said_it_and_that_cannot_be_changed():
    s = asked()
    with scoped(APP, s.family) as db:
        moment, message = reported(s, db)
        with rejected(db, NOT_NULL, column="source"):
            field(s, db, moment, message, field_code="antecedent")
        with rejected(db, DENIED):
            db.execute("UPDATE family.extracted_field SET source='parent'")


def test_T7_someone_elses_report_never_becomes_what_the_parent_saw():
    s = asked()
    with scoped(APP, s.family) as db:
        moment, message = reported(s, db)
        with rejected(db, CHECK, reason="reported_field"):
            field(s, db, moment, message, field_code="antecedent", source="parent")
        with rejected(db, CHECK, reason="reported_moment"):
            db.execute(
                "UPDATE family.moment SET source_label='parent_noticed',version=version+1 "
                "WHERE id=%s",
                (moment,),
            )


def test_T7_the_mark_survives_expiry(monkeypatch):
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = asked()
    with scoped(APP, s.family) as db:
        moment, message = reported(s, db)
    job = queue(s, "expiry", message)
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (message,))
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT source,state,span_start FROM family.extracted_field WHERE moment=%s", (moment,)
        ).fetchone() == ("someone_else", "expired", None)


@pytest.mark.parametrize(
    "change",
    [
        {"field_code": "antecedent", "value_code": "home"},
        {"field_code": "setting"},
        {"field_code": "setting", "value_code": "home", "span_start": 0, "span_end": 1},
    ],
    ids=["free_text_field", "no_value", "with_a_quote"],
)
def test_T7_only_a_closed_list_value_is_corrected(change):
    s = asked()
    with scoped(APP, s.family) as db:
        moment, message = reported(s, db, source="parent", label="parent_noticed")
        values = dict(span_start=None, span_end=None, state="corrected", source="parent") | change
        with rejected(db, CHECK):
            field(s, db, moment, message, **values)
        field(
            s,
            db,
            moment,
            message,
            field_code="people",
            state="unknown",
            span_start=None,
            span_end=None,
            source="parent",
        )


# --- Labels and household codes -----------------------------------------------------


def test_T7_several_areas_for_one_moment_and_code_made_labels():
    s = asked()
    with scoped(APP, s.family) as db:
        moment, _ = reported(s, db, source="parent", label="parent_noticed")

    def label(db, **overrides):
        key = uuid4()
        values = dict(
            moment=moment,
            kind="area",
            value_code="Social",
            abstained=False,
            model_version=None,
            prompt_version=None,
            codebook_version=1,
            version=1,
            parent_override=False,
            slot_no=0,
        )
        s.add(db, "derived_label", id=key, **(values | overrides))
        s.link(db, key, moment)

    with scoped(APP, s.family) as db:
        label(db)
        label(db, slot_no=1, value_code="Physical")
        with rejected(db, UNIQUE, reason="derived_label_slot_key"):
            label(db, value_code="Character")
        with rejected(db, CHECK, reason="derived_label_provenance_check"):
            label(db, kind="event_type", value_code="EVT_001", slot_no=2)
        with rejected(db, CHECK, reason="derived_label_abstained_slot_check"):
            label(db, kind="intent", value_code=None, abstained=True, slot_no=1)


def test_T7_household_values_are_codes():
    s = asked()
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "household_fact",
            id=uuid4(),
            kind="practical_constraints",
            value_codes=["less_time", "no_cost"],
            reporter=s.caregiver,
            confirmed_at=NOW,
            version=1,
        )
        for bad in (["less_time,no_cost"], ["Has Space"], []):
            with rejected(db, CHECK, reason="household_fact_value_codes_check"):
                s.add(
                    db,
                    "household_fact",
                    id=uuid4(),
                    kind="other_caregivers",
                    value_codes=bad,
                    reporter=s.caregiver,
                    confirmed_at=NOW,
                    version=1,
                )


# --- The one message a background job may read --------------------------------------


def readable():
    """A family with two messages, a moment on the first and a queued tagging job."""
    s = asked()
    s.second = uuid4()
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "message",
            id=s.second,
            conversation=s.conversation,
            client_message_id=uuid4(),
            text_hash=DIGEST,
            text="the other message",
            received_at=NOW,
            expires_at=END,
            storage_mode_at_admission="on",
            consent=s.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
        )
        s.add(
            db,
            "moment",
            id=s.moment,
            message=s.message,
            reporter=s.caregiver,
            source_label="parent_noticed",
            reported_at=NOW,
            prompted=False,
            entry_type="observation",
            version=1,
        )
        s.link(db, s.moment, s.message)
    return s


@pytest.mark.parametrize("kind", ["deferred_tagging", "rebuild"])
@pytest.mark.parametrize("pinned", ["message", "moment"])
def test_T7_a_leased_job_reads_exactly_its_message(kind, pinned):
    s = readable()
    job = queue(s, kind, getattr(s, pinned))
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        assert read(db) == "a\U0001f7e6b"
        with rejected(db, DENIED):
            db.execute("SELECT text FROM family.message")


def test_T7_a_tagging_job_can_save_what_it_found():
    s = readable()
    s.job = queue(s, "deferred_tagging", s.moment)
    with scoped(WORKER, s.family) as db:
        s.lease = claim(db, s.job)
        with s.effect(db):
            s.label(db, uuid4())


def refused(s, reason, *, job=None, error=CHECK, setup=None, seconds=300):
    with scoped(WORKER, s.family) as db:
        token = claim(db, job, seconds=seconds)
        if setup:
            setup(db, token)
        with rejected(db, error, reason=reason):
            read(db)
        raise psycopg.Rollback()


def test_T7_without_a_live_lease_on_this_job_there_is_nothing():
    s, other = readable(), readable()
    job = queue(s, "deferred_tagging", s.message)
    foreign = queue(other, "deferred_tagging", other.message)
    with scoped(WORKER, s.family) as db, rejected(db, CHECK, reason="job_message_lease"):
        bind(db, job, uuid4())
        read(db)
    refused(s, "job_message_lease", job=job, setup=lambda db, _: bind(db, job, uuid4()))
    refused(s, "job_message_lease", job=job, setup=lambda db, token: bind(db, foreign, token))
    refused(
        s,
        "job_message_lease",
        job=job,
        seconds=1,
        setup=lambda db, _: db.execute("SELECT pg_sleep(1.2)"),
    )
    expiry = queue(s, "expiry", s.message)
    refused(s, "job_message_lease", job=expiry)
    with scoped(APP, s.family) as db:
        db.execute(
            "UPDATE family.job SET state='cancelled',cancelled_at=%s WHERE id=%s", (NOW, job)
        )
    with scoped(WORKER, s.family) as db, rejected(db, CHECK, reason="job_message_lease"):
        bind(db, job, uuid4())
        read(db)


def test_T7_another_family_cannot_be_reached_by_naming_it():
    s, victim = readable(), readable()
    job = queue(s, "deferred_tagging", s.message)
    with scoped(APP, s.family) as db, rejected(db, CHECK, reason="job_source_insert"):
        s.add(db, "job_source", job=job, record=victim.message, version=1)
    refused(
        s,
        "job_message_lease",
        job=job,
        setup=lambda db, _: db.execute(
            "SELECT set_config('app.family_id',%s,true)", (str(victim.family),)
        ),
    )


def test_T7_a_job_that_names_two_messages_or_none_reads_nothing():
    s = readable()
    refused(s, "job_message_one", job=queue(s, "rebuild", s.message, s.second))
    refused(s, "job_message_one", job=queue(s, "rebuild", s.moment, s.second))
    refused(s, "job_message_one", job=queue(s, "rebuild", s.child))


def deletion_request(s):
    with scoped(APP, s.family) as db:
        insert(
            db,
            "ops.deletion_request",
            id=uuid4(),
            family_id=s.family,
            sign_in_subject=s.subject,
            state="pending",
            provider_step="queued",
            requested_at=NOW,
            retain_until=END,
        )


def tombstone(s, record, kind):
    with scoped(APP, s.family) as db:
        insert(
            db,
            "ops.tombstone",
            id=uuid4(),
            family_id=s.family,
            record_kind=kind,
            record_id=record,
            client_message_id=uuid4() if kind == "message" else None,
            deleted_at=NOW,
            retain_until=END,
        )


def storage_off(s):
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.consent SET superseded_at=%s WHERE id=%s", (NOW, s.consent))
        s.add(
            db,
            "consent",
            id=uuid4(),
            version=2,
            storage_on=False,
            retention_policy="pilot",
            chosen_at=NOW,
        )


@pytest.mark.parametrize(
    ("act", "reason"),
    [
        (deletion_request, "job_message_deleted"),
        (lambda s: tombstone(s, s.message, "message"), "job_message_deleted"),
        (lambda s: tombstone(s, s.moment, "moment"), "job_message_deleted"),
        (storage_off, "job_message_consent"),
    ],
    ids=["deletion_requested", "message_deleted", "moment_deleted", "saving_off"],
)
def test_T7_after_deletion_or_saving_off_nothing_is_read(act, reason):
    s = readable()
    job = queue(s, "rebuild", s.moment)
    act(s)
    refused(s, reason, job=job)


def test_T7_an_expired_message_is_not_read(monkeypatch):
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = asked()
    refused(s, "job_message_gone", job=queue(s, "deferred_tagging", s.message))


def mark_stale(db, record):
    """A source overtaken without its job being cancelled (no runtime path does this)."""
    # The owner's own connection: the runtime write checks would refuse it.
    db.execute("ALTER TABLE family.record DISABLE TRIGGER USER")
    db.execute("UPDATE family.record SET rebuild_required=true WHERE id=%s", (record,))


def test_T7_a_corrected_source_cancels_the_job_and_a_stale_one_is_not_read():
    s = readable()
    job = queue(s, "rebuild", s.message)
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.message SET text='changed',version=2 WHERE id=%s", (s.message,))
        assert db.execute("SELECT state FROM family.job WHERE id=%s", (job,)).fetchone() == (
            "cancelled",
        )
    fresh = readable()
    job = queue(fresh, "rebuild", fresh.message)
    with without_the_guard() as db:
        mark_stale(db, fresh.message)
        acting(db, WORKER, fresh.family)
        claim(db, job)
        with rejected(db, CHECK, reason="job_message_stale"):
            read(db)
    with without_the_guard() as db:
        mark_stale(db, fresh.message)
        replace_in(db, READ, "AND NOT r.rebuild_required", "")
        acting(db, WORKER, fresh.family)
        claim(db, job)
        assert read(db)


@pytest.mark.parametrize("role", [APP, STAFF])
def test_T7_only_the_worker_may_call_it(role):
    s = readable()
    with scoped(role, s.family) as db, rejected(db, DENIED):
        read(db)


def test_T7_a_login_that_merely_inherits_the_worker_is_refused():
    s = readable()
    job = queue(s, "deferred_tagging", s.message)
    with connect() as db, heir(db, WORKER, s.family):
        bind(db, job, uuid4())
        with rejected(db, DENIED, reason="runtime_identity"):
            read(db)


def test_T7_the_reading_role_has_no_way_in_of_its_own():
    with connect() as db:
        flags = db.execute(
            "SELECT rolcanlogin,rolsuper,rolbypassrls,rolinherit,rolcreaterole FROM pg_roles "
            "WHERE rolname='job_reader'"
        ).fetchone()
        assert flags == (False,) * 5
        assert db.execute(
            "SELECT pg_get_userbyid(proowner),prosecdef FROM pg_proc "
            "WHERE oid='family.job_message_text()'::regprocedure"
        ).fetchone() == ("job_reader", True)


# --- With each guard removed, the same act goes through -----------------------------


def replace_in(db, function, old, new):
    definition = db.execute("SELECT pg_get_functiondef(%s::regprocedure)", (function,)).fetchone()[
        0
    ]
    assert definition.count(old) == 1, (function, old)
    db.execute(definition.replace(old, new))


def acting(db, role, family):
    db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
    db.execute("SELECT set_config('app.family_id',%s,true)", (str(family),))
    db.execute(
        "SELECT set_config('app.revision_expires_at',%s,true)",
        (t2_support.REVISION_EXPIRY.isoformat(),),
    )


@contextmanager
def without_the_guard():
    with connect() as db, db.transaction():
        yield db
        db.execute("SET CONSTRAINTS ALL IMMEDIATE")
        raise psycopg.Rollback()


def drop_trigger(table, name):
    return lambda db: db.execute(f"DROP TRIGGER {name} ON family.{table}")


def rewrite(function, old, new="false"):
    return lambda db: replace_in(db, function, old, new)


ADMISSION = "family.admission()"


def tap_with_words(s, db):
    tap(s, db, uuid4(), text="words", text_hash=DIGEST)


def tap_without_a_fingerprint(s, db):
    tap(s, db, uuid4(), text_hash=None)


def without_either_rule_against_words(db):
    """Words on a tap are refused twice: on admission and by the table."""
    replace_in(db, ADMISSION, "NEW.text IS NOT NULL", "false")
    db.execute("ALTER TABLE family.message DROP CONSTRAINT message_check")


def erase_a_taps_fingerprint(s, db):
    key = uuid4()
    tap(s, db, key)
    db.execute("UPDATE family.message SET text_hash=NULL,version=2 WHERE id=%s", (key,))


def without_either_rule_against_erasing(db):
    """Erasing is refused twice: by the update rule and by the expiry scrub."""
    replace_in(db, "family.message_words()", "OLD.answers_prompt IS NOT NULL", "false")
    db.execute("DROP TRIGGER expire_words ON family.message")


def tap_for_the_other_child(s, db):
    tap(s, db, uuid4(), child=s.sibling)


def tap_answers_another_question(s, db):
    question, key = uuid4(), uuid4()
    ask(s, db, question)
    tap(s, db, key)
    s.add_answer(db, uuid4(), key, value_code="yes", prompt=question)


def answer_for_another_incident(s, db):
    other = second_incident(s, db)
    key = uuid4()
    tap(s, db, key)
    s.add_answer(db, uuid4(), key, value_code="yes", incident=other)


def question_without_incident(s, db):
    ask(s, db, uuid4(), incident=None)


def stated_from_a_closed_incident(s, db):
    db.execute("UPDATE family.incident SET closed_at=%s,version=2", (NOW,))
    s.add_stated(db, uuid4(), s.message)


def parent_field_on_a_report(s, db):
    moment, message = reported(s, db)
    field(s, db, moment, message, field_code="antecedent", source="parent")


def relabel_a_report(s, db):
    moment, _ = reported(s, db)
    db.execute(
        "UPDATE family.moment SET source_label='parent_noticed',version=version+1 WHERE id=%s",
        (moment,),
    )


@pytest.mark.parametrize(
    ("remove", "act"),
    [
        (without_either_rule_against_words, tap_with_words),
        (rewrite(ADMISSION, "NEW.text_hash IS NULL"), tap_without_a_fingerprint),
        (without_either_rule_against_erasing, erase_a_taps_fingerprint),
        (rewrite(ADMISSION, "p.child = NEW.child", "true"), tap_for_the_other_child),
        (
            rewrite("family.answer_scope()", "m.answers_prompt = NEW.prompt", "true"),
            tap_answers_another_question,
        ),
        (
            rewrite("family.answer_scope()", "p.incident = NEW.incident", "true"),
            answer_for_another_incident,
        ),
        (drop_trigger("prompt", "prompt_incident"), question_without_incident),
        (drop_trigger("stated_fact", "stated_scope"), stated_from_a_closed_incident),
        (drop_trigger("extracted_field", "reported_field"), parent_field_on_a_report),
        (drop_trigger("moment", "reported_moment"), relabel_a_report),
    ],
    ids=[
        "tap_with_words",
        "tap_without_fingerprint",
        "erased_fingerprint",
        "tap_other_child",
        "tap_other_question",
        "answer_other_incident",
        "question_without_incident",
        "closed_incident",
        "parent_field_on_report",
        "relabel_report",
    ],
)
def test_T7_each_write_guard_is_what_stops_it(remove, act):
    s = asked()
    with without_the_guard() as db:
        remove(db)
        acting(db, APP, s.family)
        act(s, db)


READ = "family.job_message_text()"


@pytest.mark.parametrize(
    ("remove", "act", "kind"),
    [
        (rewrite(READ, "j.lease_token = token", "true"), "wrong_token", "deferred_tagging"),
        (rewrite(READ, "j.lease_until > clock_timestamp()", "true"), "lapsed", "deferred_tagging"),
        (rewrite(READ, "j.kind IN ('rebuild','deferred_tagging')", "true"), None, "expiry"),
        (rewrite(READ, "cardinality(messages) IS DISTINCT FROM 1"), "two", "rebuild"),
        (
            rewrite(
                READ,
                "FROM ops.deletion_request d WHERE d.family_id = f",
                "FROM ops.deletion_request d WHERE false",
            ),
            deletion_request,
            "rebuild",
        ),
        (
            rewrite(READ, "t.record_id IN (f, messages[1]) OR EXISTS", "false AND EXISTS"),
            "deleted",
            "rebuild",
        ),
        (rewrite(READ, "c.superseded_at IS NULL AND c.storage_on", "true"), storage_off, "rebuild"),
    ],
    ids=[
        "token",
        "lease_time",
        "job_kind",
        "one_message",
        "deletion_request",
        "tombstone",
        "saving_off",
    ],
)
def test_T7_each_reading_check_is_what_stops_it(remove, act, kind):
    s = readable()
    records = (s.message, s.second) if act == "two" else (s.message,)
    job = queue(s, kind, *records)
    if callable(act):
        act(s)
    if act == "deleted":
        tombstone(s, s.message, "message")
    with without_the_guard() as db:
        remove(db)
        acting(db, WORKER, s.family)
        token = claim(db, job, seconds=1 if act == "lapsed" else 300)
        if act == "wrong_token":
            bind(db, job, uuid4())
        if act == "lapsed":
            db.execute("SELECT pg_sleep(1.2)")
        assert read(db) is not None, token


def test_T7_the_expiry_check_is_what_stops_an_expired_read(monkeypatch):
    monkeypatch.setattr(t2_support, "END", NOW + timedelta(hours=1))
    s = asked()
    job = queue(s, "deferred_tagging", s.message)
    with without_the_guard() as db:
        replace_in(db, READ, "m.expires_at > clock_timestamp()", "true")
        acting(db, WORKER, s.family)
        claim(db, job)
        assert read(db) == "a\U0001f7e6b"


def test_T7_the_role_check_is_what_stops_an_inheriting_login():
    s = readable()
    job = queue(s, "deferred_tagging", s.message)
    with without_the_guard() as db:
        replace_in(db, READ, "current_setting('role') IS DISTINCT FROM 'worker_runtime'", "false")
        acting(db, WORKER, s.family)
        token = claim(db, job)
        db.execute("RESET ROLE")
        db.execute("CREATE ROLE t7_heir NOLOGIN INHERIT")
        db.execute("GRANT worker_runtime TO t7_heir")
        acting(db, "t7_heir", s.family)
        bind(db, job, token)
        assert read(db) == "a\U0001f7e6b"


def test_T7_stamping_and_tap_counting_are_what_protect_the_times():
    s, key = asked(), uuid4()
    with without_the_guard() as db:
        db.execute("DROP TRIGGER stamp_recorded ON family.message")
        replace_in(db, "family.latest_words_at(uuid,uuid)", "m.answers_prompt IS NULL", "true")
        acting(db, APP, s.family)
        before = latest(db, s)
        tap(s, db, key, recorded_at=before + timedelta(hours=1))
        assert latest(db, s) == before + timedelta(hours=1)


def test_T7_row_security_is_what_keeps_the_new_table_private():
    s, other = asked(), asked()
    with scoped(APP, s.family) as db:
        s.add_stated(db, uuid4(), s.message)
    with without_the_guard() as db:
        db.execute("ALTER TABLE family.stated_fact DISABLE ROW LEVEL SECURITY")
        acting(db, APP, other.family)
        assert db.execute("SELECT count(*) FROM family.stated_fact").fetchone()[0] >= 1


def test_T7_the_scrub_is_what_clears_what_was_mentioned():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
    make_due(s, s.message)
    job = queue(s, "expiry", s.message)
    with without_the_guard() as db:
        replace_in(
            db,
            "family.expire_words()",
            "AND source_message = NEW.id AND invalidated_at IS NULL;\n    RETURN NULL;",
            "AND false;\n    RETURN NULL;",
        )
        acting(db, WORKER, s.family)
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        db.execute("UPDATE family.message SET text=NULL,text_hash=NULL WHERE id=%s", (s.message,))
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )
        db.execute("RESET ROLE")
        assert db.execute(
            "SELECT value_code FROM family.stated_fact WHERE id=%s", (key,)
        ).fetchone() == ("yes",)


# --- Table rules, privileges and the worker's limits: refused, then let through -----

END_FACT = "UPDATE family.stated_fact SET invalidated_at=%s,reason_code=%s,version=%s WHERE id=%s"


def refused_then_let_through(db, role, s, act, removal, *, error=CHECK, reason=None):
    """The act is refused; with the one rule removed, the same act succeeds."""
    acting(db, role, s.family)
    with rejected(db, error, reason=reason):
        act(db)
    db.execute("RESET ROLE")
    db.execute(removal)
    acting(db, role, s.family)
    act(db)


def stated(**change):
    return lambda s, db: s.add_stated(db, uuid4(), s.message, **change)


def label(**change):
    def act(s, db):
        key = uuid4()
        values = dict(
            moment=s.reported,
            kind="area",
            value_code="Social",
            abstained=False,
            model_version=None,
            prompt_version=None,
            codebook_version=1,
            version=1,
            parent_override=False,
            slot_no=0,
        )
        s.add(db, "derived_label", id=key, **(values | change))
        s.link(db, key, s.reported)

    return act


def corrected_free_text(s, db):
    field(
        s,
        db,
        s.reported,
        s.reported_from,
        field_code="antecedent",
        state="corrected",
        value_code="home",
        span_start=None,
        span_end=None,
        source="parent",
    )


def household_value_that_is_not_a_code(s, db):
    s.add(
        db,
        "household_fact",
        id=uuid4(),
        kind="other_caregivers",
        value_codes=["Has Space"],
        reporter=s.caregiver,
        confirmed_at=NOW,
        version=1,
    )


def which_child_that_names_one(s, db):
    ask(s, db, uuid4(), kind="which_child", question_version=None)


@pytest.mark.parametrize(
    ("table", "rule", "act"),
    [
        ("stated_fact", "stated_fact_child_check", stated(child=None)),
        ("stated_fact", "stated_fact_content_check", stated(value_code=None)),
        ("stated_fact", "stated_fact_value_check", stated(value_code="declined")),
        ("stated_fact", "stated_fact_source_check", stated(source="neighbour")),
        ("stated_fact", "stated_fact_topic_check", stated(fact=None, fact_revision=None)),
        ("stated_fact", "stated_fact_span_check", stated(span_start=1, span_end=1)),
        ("derived_label", "derived_label_provenance_check", label(kind="event_type")),
        (
            "derived_label",
            "derived_label_abstained_slot_check",
            label(kind="intent", value_code=None, abstained=True, slot_no=1),
        ),
        ("derived_label", "derived_label_slot_no_check", label(slot_no=-1)),
        ("extracted_field", "extracted_field_corrected_check", corrected_free_text),
        (
            "household_fact",
            "household_fact_value_codes_check",
            household_value_that_is_not_a_code,
        ),
        ("prompt", "prompt_which_child_check", which_child_that_names_one),
    ],
)
def test_T7_each_table_rule_is_what_stops_it(table, rule, act):
    s = asked()
    with scoped(APP, s.family) as db:
        s.reported, s.reported_from = reported(s, db, source="parent", label="parent_noticed")
    removal = sql.SQL("ALTER TABLE family.{} DROP CONSTRAINT {}").format(
        sql.Identifier(table), sql.Identifier(rule)
    )
    with without_the_guard() as db:
        refused_then_let_through(db, APP, s, lambda db: act(s, db), removal, reason=rule)


@pytest.mark.parametrize(
    ("reason_code", "rule"),
    [(None, "stated_fact_ended_check"), ("because", "stated_fact_reason_check")],
)
def test_T7_an_ended_fact_says_why_from_the_closed_list(reason_code, rule):
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
    with without_the_guard() as db:
        refused_then_let_through(
            db,
            APP,
            s,
            lambda db: db.execute(END_FACT, (NOW, reason_code, 2, key)),
            sql.SQL("ALTER TABLE family.stated_fact DROP CONSTRAINT {}").format(
                sql.Identifier(rule)
            ),
            reason=rule,
        )


def test_T7_the_column_grant_is_what_keeps_a_stated_facts_source():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message, source="someone_else")
    with without_the_guard() as db:
        refused_then_let_through(
            db,
            APP,
            s,
            lambda db: db.execute(
                "UPDATE family.stated_fact SET source='parent',invalidated_at=%s,"
                "reason_code='replaced',version=2 WHERE id=%s",
                (NOW, key),
            ),
            "GRANT UPDATE (source) ON family.stated_fact TO app_runtime",
            error=DENIED,
        )


def test_T7_the_column_grant_is_what_keeps_who_reported_a_field():
    s = asked()
    with scoped(APP, s.family) as db:
        reported(s, db)
    with without_the_guard() as db:
        refused_then_let_through(
            db,
            APP,
            s,
            lambda db: db.execute("UPDATE family.extracted_field SET source='parent'"),
            "GRANT UPDATE (source) ON family.extracted_field TO app_runtime",
            error=DENIED,
        )


def test_T7_ending_once_is_what_stops_a_second_ending():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
        db.execute(END_FACT, (NOW, "replaced", 2, key))
    with without_the_guard() as db:
        acting(db, APP, s.family)
        with rejected(db, CHECK, reason="stated_update"):
            db.execute(END_FACT, (NOW, "closed", 3, key))
        db.execute("RESET ROLE")
        replace_in(db, "family.stated_scope()", "OLD.invalidated_at IS NOT NULL OR", "")
        acting(db, APP, s.family)
        db.execute(END_FACT, (NOW, "closed", 3, key))


SCRUB_ONLY = """NEW.fact IS NOT NULL OR NEW.fact_revision IS NOT NULL OR NEW.value_code IS NOT NULL
                   OR NEW.span_start IS NOT NULL OR NEW.span_end IS NOT NULL OR NEW.child IS NOT NULL
                   OR NEW.concern OR OLD.valid_until > now()"""  # noqa: E501


def test_T7_the_workers_limit_is_what_stops_it_rewriting_an_ended_fact():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message)
        db.execute(END_FACT, (NOW, "replaced", 2, key))
    make_due(s, s.message)
    job = queue(s, "expiry", s.message)
    change = "UPDATE family.stated_fact SET value_code='no' WHERE id=%s"
    with without_the_guard() as db:
        acting(db, WORKER, s.family)
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        with rejected(db, CHECK, reason="worker_target"):
            db.execute(change, (key,))
        db.execute("RESET ROLE")
        replace_in(db, "family.worker_write()", SCRUB_ONLY, "false")
        acting(db, WORKER, s.family)
        assert db.execute(change, (key,)).rowcount == 1
        # An effect is only accepted together with its job finishing.
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )


# --- Two sessions at once -----------------------------------------------------------


def corrected_message(s):
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.message SET text='changed',version=2 WHERE id=%s", (s.message,))


@pytest.mark.parametrize(
    ("act", "reason"),
    [
        (deletion_request, "job_message_deleted"),
        (lambda s: tombstone(s, s.message, "message"), "job_message_deleted"),
        (storage_off, "job_message_consent"),
        (corrected_message, "job_message_lease"),
    ],
    ids=["deletion_requested", "message_deleted", "saving_off", "message_corrected"],
)
def test_T7_what_another_session_commits_stops_the_very_next_read(act, reason):
    s = readable()
    job = queue(s, "rebuild", s.message)
    with scoped(WORKER, s.family) as db:
        token = claim(db, job)
    with scoped(WORKER, s.family) as db:
        bind(db, job, token)
        assert read(db)
        act(s)
        with rejected(db, CHECK, reason=reason):
            read(db)


def test_T7_an_incident_is_not_closed_while_a_fact_is_being_recorded_on_it():
    s = asked()
    with scoped(APP, s.family) as db:
        s.add_stated(db, uuid4(), s.message)
        with scoped(APP, s.family) as other:
            other.execute("SET LOCAL lock_timeout='500ms'")
            with rejected(other, psycopg.errors.LockNotAvailable):
                other.execute(
                    "UPDATE family.incident SET closed_at=%s,version=2 WHERE id=%s",
                    (NOW, s.incident),
                )


# --- The database evaluation's findings ---------------------------------------------


def test_T7_erasing_only_a_taps_fingerprint_also_erases_what_it_answered():
    s, key, answer = asked(), uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        tap(s, db, key)
        s.add_answer(db, answer, key, value_code="yes")
    make_due(s, key)
    job = queue(s, "expiry", key)
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        s.add(db, "job_effect", job=job, effect_key=uuid4(), applied_at=NOW)
        db.execute("UPDATE family.message SET text_hash=NULL WHERE id=%s", (key,))
        db.execute(
            "UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL WHERE id=%s",
            (job,),
        )
    with scoped(APP, s.family) as db:
        assert db.execute(
            "SELECT value_code,reason_code FROM family.answered_question WHERE id=%s", (answer,)
        ).fetchone() == (None, "expired")


def test_T7_history_of_a_passing_fact_keeps_no_words_and_no_longer_than_them():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message, concern=True)
        db.execute(
            "SELECT set_config('app.revision_expires_at',%s,true)",
            ((END + timedelta(days=5)).isoformat(),),
        )
        db.execute(END_FACT, (NOW, "replaced", 2, key))
    with connect() as db:
        prior, deadline = db.execute(
            "SELECT prior_values,expires_at FROM family.revision WHERE record=%s", (key,)
        ).fetchone()
    assert not set(prior) & {"fact", "fact_revision", "child", "concern", "value_code"}
    assert prior["source"] == "parent"
    assert deadline == END, "history never outlives the words"


@pytest.mark.parametrize(
    "record",
    [
        lambda s, db: s.add_stated(db, uuid4(), s.message),
        lambda s, db: s.add_answer(db, uuid4(), s.message, value_code="yes"),
    ],
    ids=["passing_fact", "answer"],
)
def test_T7_nothing_new_is_kept_once_saving_is_off(record):
    s = asked()
    storage_off(s)
    with scoped(APP, s.family) as db, rejected(db, CHECK, reason="consent_inactive"):
        record(s, db)


def test_T7_saving_cannot_be_turned_off_in_the_middle_of_recording_a_fact():
    s = asked()
    with scoped(APP, s.family) as db:
        s.add_stated(db, uuid4(), s.message)
        with scoped(APP, s.family) as other:
            other.execute("SET LOCAL lock_timeout='500ms'")
            with rejected(other, psycopg.errors.LockNotAvailable):
                other.execute(
                    "UPDATE family.consent SET superseded_at=%s WHERE id=%s", (NOW, s.consent)
                )


def test_T7_no_fact_is_kept_from_words_past_their_time():
    s = asked()
    make_due(s, s.message)
    with scoped(APP, s.family) as db, rejected(db, CHECK, reason="stated_scope"):
        s.add_stated(db, uuid4(), s.message, valid_until=NOW + timedelta(hours=1))


@pytest.mark.parametrize("claimed", [NOW, END], ids=["long_ago", "in_the_future"])
def test_T7_when_a_fact_was_said_is_the_databases_time_for_the_words(claimed):
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        s.add_stated(db, key, s.message, stated_at=claimed)
        assert db.execute(
            "SELECT f.stated_at = m.recorded_at FROM family.stated_fact f JOIN family.message m"
            " ON (m.family_id,m.id) = (f.family_id,f.source_message) WHERE f.id=%s",
            (key,),
        ).fetchone() == (True,)


@pytest.mark.parametrize("kind", ["conversation", "child", "family"])
def test_T7_a_deletion_mark_on_anything_the_message_belongs_to_stops_the_read(kind):
    s, chosen = readable(), uuid4()
    with scoped(APP, s.family) as db:
        s.add(
            db,
            "message",
            id=chosen,
            conversation=s.conversation,
            client_message_id=uuid4(),
            text_hash=DIGEST,
            text="about the chosen child",
            received_at=NOW,
            expires_at=END,
            storage_mode_at_admission="on",
            consent=s.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
            child=s.child,
        )
    job = queue(s, "deferred_tagging", chosen)
    # Another child's deletion is not this message's.
    tombstone(s, s.sibling, "child")
    with scoped(WORKER, s.family) as db:
        claim(db, job)
        assert read(db) == "about the chosen child"
        raise psycopg.Rollback()
    target = {"conversation": s.conversation, "child": s.child, "family": s.family}[kind]
    tombstone(s, target, kind)
    refused(s, "job_message_deleted", job=job)


def test_T7_a_source_at_another_version_than_pinned_is_not_read():
    s = readable()
    job = queue(s, "rebuild", s.message)
    with without_the_guard() as db:
        db.execute("SET LOCAL session_replication_role = replica")
        db.execute("UPDATE family.record SET current_version=2 WHERE id=%s", (s.message,))
        db.execute("SET LOCAL session_replication_role = origin")
        acting(db, WORKER, s.family)
        claim(db, job)
        with rejected(db, CHECK, reason="job_message_stale"):
            read(db)


def test_T7_a_moment_is_not_handed_to_someone_else_while_it_holds_parent_fields():
    s = asked()
    relabel = (
        "UPDATE family.moment SET source_label='someone_else_said',version=version+1 WHERE id=%s"
    )
    with scoped(APP, s.family) as db:
        parents, _ = reported(s, db, source="parent", label="parent_noticed")
        with rejected(db, CHECK, reason="reported_moment"):
            db.execute(relabel, (parents,))
        theirs, _ = reported(s, db, source="someone_else", label="parent_noticed")
        assert db.execute(relabel, (theirs,)).rowcount == 1


def test_T7_a_childs_words_cannot_sit_in_someone_elses_report_either():
    s = asked()
    with scoped(APP, s.family) as db:
        moment, message = reported(s, db)
        with rejected(db, CHECK, reason="reported_field"):
            field(s, db, moment, message, field_code="antecedent", source="child")


# --- Cases the evaluation found without a test ---------------------------------------


def test_T7_no_fact_from_an_outdated_version_of_the_message():
    s = asked()
    with scoped(APP, s.family) as db:
        db.execute("UPDATE family.message SET text='changed',version=2 WHERE id=%s", (s.message,))
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), s.message)


def test_T7_no_fact_in_a_closed_conversation():
    s = asked()
    with scoped(APP, s.family) as db:
        db.execute(
            "UPDATE family.conversation SET closed_at=%s,version=2 WHERE id=%s",
            (NOW, s.conversation),
        )
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), s.message)


def test_T7_no_fact_on_an_incident_of_another_conversation():
    s, elsewhere, message = asked(), uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        s.add(db, "conversation", id=elsewhere, opened_at=NOW, version=1)
        s.add(
            db,
            "message",
            id=message,
            conversation=elsewhere,
            client_message_id=uuid4(),
            text_hash=DIGEST,
            text="elsewhere",
            received_at=NOW,
            expires_at=END,
            storage_mode_at_admission="on",
            consent=s.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
        )
        foreign = second_incident(s, db, elsewhere, message)
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), s.message, incident=foreign)


def test_T7_a_fact_is_not_born_ended_and_an_update_must_end_it():
    s, key = asked(), uuid4()
    with scoped(APP, s.family) as db:
        with rejected(db, CHECK, reason="stated_scope"):
            s.add_stated(db, uuid4(), s.message, invalidated_at=NOW, reason_code="replaced")
        s.add_stated(db, key, s.message)
        with rejected(db, CHECK, reason="stated_update"):
            db.execute("UPDATE family.stated_fact SET version=2 WHERE id=%s", (key,))


@pytest.mark.parametrize("kind", ["checkin", "goal"])
def test_T7_a_tap_answers_only_a_question_that_asks_for_one(kind):
    s, prompt = asked(), uuid4()
    with scoped(APP, s.family) as db:
        ask(s, db, prompt, kind=kind, question_version=None, incident=None)
        with rejected(db, CHECK, reason="message_tap_question"):
            tap(s, db, uuid4(), answers_prompt=prompt)


def test_T7_an_expired_tap_answers_nothing():
    s, key, past = asked(), uuid4(), NOW + timedelta(hours=1)
    with scoped(APP, s.family) as db:
        tap(s, db, key, received_at=NOW, expires_at=past)
        with rejected(db, CHECK, reason="answer_scope"):
            s.add_answer(db, uuid4(), key, value_code="yes", valid_until=past)


def test_T7_latest_words_never_fall_below_the_conversations_opening_or_the_receipt():
    s, later, message = asked(), uuid4(), uuid4()
    with scoped(APP, s.family) as db:
        s.add(db, "conversation", id=later, opened_at=END, version=1)
        s.conversation = later
        assert latest(db, s) == END, "no words yet: the opening"
        s.add_message(db, message, uuid4())
        assert latest(db, s) == END, "never below the opening"
        ahead = END + timedelta(hours=1)
        s.add(
            db,
            "message",
            id=uuid4(),
            conversation=later,
            client_message_id=uuid4(),
            text_hash=DIGEST,
            text="received later",
            received_at=ahead,
            expires_at=ahead,
            storage_mode_at_admission="on",
            consent=s.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
        )
        assert latest(db, s) == ahead


# --- Upgrading a database that already holds families -------------------------------


def migrate(db, filename):
    with transaction(db, "migrator"):
        db.execute((MIGRATIONS / filename).read_text(encoding="utf-8"))
        db.execute("INSERT INTO app.schema_migrations(version) VALUES (%s)", (filename,))


def rows(db, family):
    with transaction(db, APP, family):
        found = {}
        for table in FAMILY:
            if table == "stated_fact":
                continue
            found[table] = [
                row[0]
                for row in db.execute(
                    sql.SQL("SELECT to_jsonb(t) FROM family.{} t ORDER BY t::text").format(
                        sql.Identifier(table)
                    )
                ).fetchall()
            ]
        return found


def seed_before_0006(db, s):
    """A family as 0001 to 0004 hold it, written without any new column."""
    asset = uuid4()
    with db.transaction():
        insert(
            db,
            "content.asset",
            id=asset,
            asset_id=uuid4(),
            kind="question",
            version=1,
            hash=DIGEST,
            placeholder=True,
            synthetic=True,
            approval_state="approved",
            approver_role="reviewer",
            approver_staff_id=s.staff,
            approved_at=NOW,
            review_date=NOW.date(),
        )
        insert(
            db, "content.question_version", id=s.question, asset=asset, fact=s.fact, wording=MARKER
        )
        insert(
            db,
            "content.question_option",
            question_version=s.question,
            option_code="yes",
            wording=MARKER,
        )
    with transaction(db, APP, s.family):
        s.start(db)
        s.add_message(db, s.message, s.key)
        s.add(
            db,
            "moment",
            id=s.moment,
            message=s.message,
            reporter=s.caregiver,
            source_label="parent_noticed",
            reported_at=NOW,
            prompted=False,
            entry_type="observation",
            version=1,
        )
        field(s, db, s.moment, s.message)
        s.link(db, s.moment, s.message)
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
            kind="clarification",
            question_version=s.question,
            opened_at=NOW,
            expires_at=t2_support.END,
            outcome="open",
        )
        s.add_answer(
            db, s.answered_question, s.message, value_code="yes", valid_until=t2_support.END
        )
        s.add(
            db,
            "household_fact",
            id=s.household_fact,
            kind="other_caregivers",
            value_codes=["yes"],
            reporter=s.caregiver,
            confirmed_at=NOW,
            version=1,
        )


def test_T7_upgrading_a_database_with_families_changes_nothing_they_had():
    name = "t7_upgrade_" + uuid4().hex
    identifier = sql.Identifier(name)
    s = Sample()
    with connect() as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(identifier))
        try:
            with psycopg.connect(
                os.environ["NON_MIGRATOR_DATABASE_URL"], dbname=name, autocommit=True
            ) as db:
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
                applied = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
                for filename in applied:
                    if filename < "0006":
                        migrate(db, filename)
                seed_before_0006(db, s)
                # The fixtures' tables that did not exist yet are skipped by name above.
                before = rows(db, s.family)
                assert before["extracted_field"] and before["answered_question"]
                migrate(db, "0006_understanding.sql")
                after = rows(db, s.family)
                for table, old_rows in before.items():
                    assert len(after[table]) == len(old_rows), table
                    for old, new in zip(old_rows, after[table], strict=True):
                        assert {key: new[key] for key in old} == old, table
                assert after["extracted_field"][0]["source"] == "parent"
                assert after["message"][0]["recorded_at"] is None
                with transaction(db, APP, s.family):
                    assert latest(db, s) == NOW
                    # A question stored before, with no incident, can still be closed.
                    db.execute(
                        "UPDATE family.prompt SET outcome='answered' WHERE id=%s", (s.prompt,)
                    )
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))
