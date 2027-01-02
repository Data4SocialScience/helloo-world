"""Synthetic database fixtures for the T2 contract. No production credentials or text."""

import os
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

APP = "app_runtime"
WORKER = "worker_runtime"
STAFF = "staff_runtime"
# Fixed historical admission time. Regular fixtures stay live on every future run.
NOW = datetime(2024, 1, 1, tzinfo=UTC)
END = datetime.now(UTC) + timedelta(days=30)
REVISION_EXPIRY = END
DIGEST = bytes(range(32))
MARKER = "PLACEHOLDER_UNREVIEWED"

FAMILY = """
family account caregiver consent child household_fact conversation processing_slot
message moment moment_participant extracted_field derived_label record record_version revision
dependency reply reply_context reply_card reply_block block_claim incident prompt answered_question
plan plan_card goal checkin goal_observation job job_source job_effect safety_event safety_context
safety_trigger event_target question_target exclusion
stated_fact
consent_item settings onboarding_step
""".split()
CONTENT = """
asset card card_version card_incompatibility card_claim card_condition question_version
question_option card_example card_embedding content_transition contributor bundle_entry
manifest_entry referral_contact rule setting_change preview_exception
staff source_revision rights_revision situation_revision
evidence fact_revision asset_decision import_receipt
import_item receipt_line creation_receipt serving_restriction restriction_version
resolution reconciliation_request draft_revision review_snapshot
review_approval withdrawal_decision card_search asset_registry
""".split()
OPS = "gap_log adverse_report severity_history tombstone deletion_request".split()
CATALOG = {"family": FAMILY, "content": CONTENT, "ops": OPS}
SCOPED = [("family", table) for table in FAMILY] + [
    ("ops", "tombstone"),
    ("ops", "deletion_request"),
]


def connect():
    dsn = os.environ["NON_MIGRATOR_DATABASE_URL"]
    params = conninfo_to_dict(dsn)
    assert params["host"] == "127.0.0.1" and params["dbname"] == "parvarish_test"
    return psycopg.connect(dsn, autocommit=True)


@contextmanager
def transaction(db, role, family=None):
    with db.transaction():
        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        assert db.execute("SELECT current_user").fetchone() == (role,)
        if role == APP:
            db.execute(
                "SELECT set_config('app.revision_expires_at', %s, true)",
                (REVISION_EXPIRY.isoformat(),),
            )
        if family is not None:
            db.execute("SELECT set_config('app.family_id', %s, true)", (str(family),))
        yield db


@contextmanager
def scoped(role, family=None):
    with connect() as db, transaction(db, role, family):
        yield db


@contextmanager
def rejected(db, error=psycopg.IntegrityError, reason=None, column=None):
    """Force deferred checks before rolling back the failed savepoint.

    A reason names the fixed, data-free constraint or guard that must refuse it;
    a column names the field of a not-null violation, which has no constraint.
    """
    with pytest.raises(error) as caught, db.transaction():
        yield
        db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    if reason is not None:
        assert refusal(caught.value) == reason
    if column is not None:
        assert caught.value.diag.column_name == column


def refusal(error):
    """The fixed reason a guard or constraint gives. Never row data."""
    return error.diag.constraint_name


@contextmanager
def heir(db, base, family=None):
    """An identity that inherits a runtime role without SET ROLE, as a login
    role would by default. Created and dropped inside one rolled-back
    transaction on the disposable test database only."""
    with db.transaction():
        db.execute("CREATE ROLE t2_heir NOLOGIN INHERIT")
        db.execute(sql.SQL("GRANT {} TO t2_heir").format(sql.Identifier(base)))
        db.execute("SET LOCAL ROLE t2_heir")
        assert db.execute("SELECT current_user").fetchone() == ("t2_heir",)
        if family is not None:
            db.execute("SELECT set_config('app.family_id', %s, true)", (str(family),))
        yield db
        raise psycopg.Rollback()


def next_sequence(db, relation, column, key):
    return db.execute(
        sql.SQL("SELECT coalesce(max(sequence),0)+1 FROM {} WHERE {} = %s").format(
            sql.Identifier(*relation.split(".")), sql.Identifier(column)
        ),
        (key,),
    ).fetchone()[0]


@contextmanager
def editorial():
    """A real provisioned publisher for legacy D-B assertions."""
    subject, actor = uuid4(), uuid4()
    with scoped("migrator") as db:
        db.execute("SELECT content.provision_staff(%s,%s,ARRAY['publisher'])", (actor, subject))
    with scoped(STAFF) as db:
        db.execute("SELECT set_config('app.staff_subject',%s,true)", (str(subject),))
        yield db, actor


def change_setting(setting, *, enabled, retention_days=None, staff=None):
    """The operator records D-A. Only publishers can change D-B."""
    if setting == "adverse_report_retention":
        with connect() as db, transaction(db, "migrator"):
            insert(
                db,
                "content.setting_change",
                id=uuid4(),
                setting=setting,
                sequence=next_sequence(db, "content.setting_change", "setting", setting),
                enabled=enabled,
                retention_days=retention_days,
                changed_by=staff or uuid4(),
                changed_at=NOW,
                reason="founder:synthetic-proof synthetic test change",
            )
        return
    with editorial() as (db, actor):
        insert(
            db,
            "content.setting_change",
            id=uuid4(),
            setting=setting,
            sequence=next_sequence(db, "content.setting_change", "setting", setting),
            enabled=enabled,
            retention_days=retention_days,
            changed_by=staff or actor,
            changed_at=NOW,
            reason="synthetic test change",
        )


def allow_preview(*, allowed=True, card_version=None, question_version=None):
    """Append one recorded per-item exception change, as staff."""
    column, key = (
        ("card_version", card_version) if card_version else ("question_version", question_version)
    )
    with editorial() as (db, actor):
        insert(
            db,
            "content.preview_exception",
            id=uuid4(),
            sequence=next_sequence(db, "content.preview_exception", column, key),
            allowed=allowed,
            changed_by=actor,
            changed_at=NOW,
            reason="synthetic test exception",
            **{column: key},
        )


@contextmanager
def drafts_allowed():
    """Turn the global draft switch on for one block and always turn it off again."""
    change_setting("draft_citation", enabled=True)
    try:
        yield
    finally:
        change_setting("draft_citation", enabled=False)


def insert(db, relation, *, returning=None, **fields):
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(*relation.split(".")),
        sql.SQL(",").join(map(sql.Identifier, fields)),
        sql.SQL(",").join(sql.Placeholder() for _ in fields),
    )
    if returning:
        statement += sql.SQL(" RETURNING {}").format(sql.Identifier(returning))
    result = db.execute(statement, tuple(fields.values()))
    if returning:
        return result.fetchone()[0]
    return None


class Sample:
    """Each instance gets independent IDs. Identical client IDs can cross families."""

    def __init__(self):
        for name in [
            *FAMILY,
            "card",
            "card_version",
            "claim",
            "question",
            "fact",
            "fact_revision",
            "staff",
            "subject",
            "concern",
            "resolution",
            "safety_prompt",
            "lease",
            "key",
        ]:
            setattr(self, name, uuid4())

    def add(self, db, table, **fields):
        if table == "consent":
            # 0002: every storage choice names the 32-byte wording it was made under.
            fields.setdefault("wording_version", DIGEST)
        return insert(db, "family." + table, family_id=self.family, **fields)

    def content(self, approved=True):
        """Synthetic placeholder content. Approved by default, so families may cite it."""
        # Recreate pre-0003 state only in the disposable cluster. Runtime writes
        # are now checked functions, tested independently in test_t4_lifecycle.
        with scoped("content_writer") as db:

            def asset(kind, reviewed=False):
                key = uuid4()
                review = {}
                if reviewed and approved:
                    review = dict(
                        approval_state="approved",
                        approver_role="reviewer",
                        approver_staff_id=self.staff,
                        approved_at=NOW,
                        review_date=NOW.date(),
                    )
                insert(
                    db,
                    "content.asset",
                    id=key,
                    asset_id=uuid4(),
                    kind=kind,
                    version=1,
                    hash=DIGEST,
                    placeholder=True,
                    synthetic=True,
                    **({"approval_state": "unapproved"} | review),
                )
                return key

            insert(db, "content.card", id=self.card, permanent_placeholder=True, serving_hold=False)
            insert(
                db,
                "content.card_version",
                id=self.card_version,
                card=self.card,
                version=1,
                asset=asset("card", reviewed=True),
                lifecycle="draft",
                general_variant="general",
                permitted_adaptations=[],
            )
            insert(
                db,
                "content.card_claim",
                id=self.claim,
                card_version=self.card_version,
                asset=asset("claim"),
                claim_type="action",
                variant="general",
                wording=MARKER,
                locked=True,
                evidence_ref=uuid4(),
            )
            insert(
                db,
                "content.contributor",
                card_version=self.card_version,
                staff_id=self.staff,
                first_contributed_at=NOW,
            )
            insert(
                db,
                "content.question_version",
                id=self.question,
                asset=asset("question", reviewed=True),
                fact=self.fact,
                wording=MARKER,
            )
            insert(
                db,
                "content.question_option",
                question_version=self.question,
                option_code="yes",
                wording=MARKER,
            )
            if approved:
                db.execute(
                    """UPDATE content.card_version SET lifecycle='approved',reviewer_id=%s,
                       review_date=%s WHERE id=%s""",
                    (self.staff, NOW.date(), self.card_version),
                )

    def fact_definition(self):
        """A synthetic fact revision, for what a parent mentions in passing (0006)."""
        with connect() as db, db.transaction():
            insert(
                db,
                "content.fact_revision",
                id=self.fact_revision,
                fact=self.fact,
                key="synthetic_" + self.fact_revision.hex,
                version=1,
                definition=MARKER,
                value_type="boolean",
            )

    def start(self, db):
        self.add(db, "family", created_at=NOW, time_zone="UTC")
        self.add(db, "account", id=self.account, subject=self.subject, created_at=NOW)
        self.add(db, "caregiver", id=self.caregiver, account=self.account, joined_at=NOW)
        self.add(
            db,
            "consent",
            id=self.consent,
            version=1,
            storage_on=True,
            retention_policy="pilot",
            chosen_at=NOW,
            wording_version=DIGEST,
        )
        self.add(
            db,
            "child",
            id=self.child,
            alias="A",
            birth_year=2018,
            birth_month=1,
            reporter=self.caregiver,
            version=1,
        )
        self.add(db, "conversation", id=self.conversation, opened_at=NOW, version=1)

    def add_message(self, db, key, client):
        self.add(
            db,
            "message",
            id=key,
            conversation=self.conversation,
            client_message_id=client,
            text_hash=DIGEST,
            text="a\U0001f7e6b",
            received_at=NOW,
            expires_at=END,
            storage_mode_at_admission="on",
            consent=self.consent,
            safety_state_version_read=0,
            lease_token=uuid4(),
            version=1,
        )

    def link(self, db, derived, source, version=1):
        self.add(db, "dependency", derived=derived, source=source, source_version=version)

    def record_moment(self, db):
        self.add_message(db, self.message, self.key)
        self.add(
            db,
            "moment",
            id=self.moment,
            message=self.message,
            reporter=self.caregiver,
            source_label="parent_noticed",
            reported_at=NOW,
            prompted=False,
            entry_type="observation",
            version=1,
        )
        self.add(db, "moment_participant", moment=self.moment, child=self.child, role="subject")
        self.add(
            db,
            "extracted_field",
            moment=self.moment,
            field_code="behaviour",
            message=self.message,
            span_start=1,
            span_end=2,
            state="sourced",
            source="parent",
        )
        self.add(
            db,
            "extracted_field",
            moment=self.moment,
            field_code="setting",
            message=self.message,
            state="unknown",
            source="parent",
        )
        self.link(db, self.moment, self.message)

    def label(self, db, key):
        self.add(
            db,
            "derived_label",
            id=key,
            moment=self.moment,
            kind="event_type",
            abstained=True,
            model_version=1,
            prompt_version=1,
            codebook_version=1,
            version=1,
            parent_override=False,
        )
        self.link(db, key, self.moment)

    def add_reply(self, db, expires_at=None):
        self.add(
            db,
            "reply",
            id=self.reply,
            message=self.message,
            kind="routine",
            save_status="saved",
            expires_at=expires_at or END,
            superseded_by_safety=False,
            gated_boot=1,
            gated_epoch=1,
            version=1,
        )
        self.link(db, self.reply, self.message)
        self.link(db, self.reply, self.child)
        self.add(db, "reply_context", reply=self.reply, record=self.child, version=1)
        self.add(db, "reply_card", reply=self.reply, card_version=self.card_version)
        self.add(
            db,
            "reply_block",
            reply=self.reply,
            position=0,
            block_type="action",
            source="locked",
            wording=MARKER,
        )
        self.add(
            db,
            "block_claim",
            reply=self.reply,
            position=0,
            card_version=self.card_version,
            claim=self.claim,
        )

    def add_answer(self, db, key, source, **overrides):
        values = dict(
            child=self.child,
            incident=self.incident,
            fact=self.fact,
            question_version=self.question,
            prompt=self.prompt,
            source_message=source,
            source_version=1,
            answered_at=NOW,
            value_code="declined",
            prompted=True,
            version=1,
            valid_until=END,
        )
        self.add(db, "answered_question", id=key, **(values | overrides))
        self.link(db, key, source)

    def clarification(self, db):
        self.add(
            db,
            "incident",
            id=self.incident,
            conversation=self.conversation,
            anchor_message=self.message,
            opened_at=NOW,
            version=1,
        )
        self.add(
            db,
            "prompt",
            id=self.prompt,
            conversation=self.conversation,
            child=self.child,
            reply=self.reply,
            incident=self.incident,
            kind="clarification",
            question_version=self.question,
            opened_at=NOW,
            expires_at=END,
            outcome="declined",
        )
        self.add_answer(db, self.answered_question, self.message)

    def add_stated(self, db, key, source_message, **overrides):
        values = dict(
            child=self.child,
            incident=self.incident,
            fact=self.fact,
            fact_revision=self.fact_revision,
            value_code="yes",
            concern=False,
            source="parent",
            source_message=source_message,
            source_version=1,
            span_start=0,
            span_end=1,
            stated_at=NOW,
            valid_until=END,
            version=1,
        )
        self.add(db, "stated_fact", id=key, **(values | overrides))
        self.link(db, key, source_message)

    def add_goal(self, db, key, state="active"):
        self.add(
            db,
            "goal",
            id=key,
            child=self.child,
            source_reply=self.reply,
            origin="family_concern",
            behaviour_text=MARKER,
            criteria_text=MARKER,
            counting_mode="opportunities",
            opportunity_slots=[1, 2],
            help_relevant=False,
            criteria_version=1,
            review_date=END.date(),
            state=state,
            version=1,
        )

    def plan_step(self, db, key, goal=None):
        self.add(
            db,
            "plan",
            id=key,
            child=self.child,
            source_reply=self.reply,
            owning_card_version=self.card_version,
            variant="general",
            accepted_wording=MARKER,
            origin="reply",
            state="active",
            pause="none",
            goal=goal,
            attention="ok",
            version=1,
        )
        self.add(db, "plan_card", plan=key, card_version=self.card_version)

    def occurrence(self, db, key, number, **extra):
        self.add(
            db,
            "checkin",
            id=key,
            plan=self.plan,
            occurrence_no=number,
            due_at=NOW,
            expires_at=END,
            version=1,
            **extra,
        )

    def observation(self, db, key, slot):
        self.add(
            db,
            "goal_observation",
            id=key,
            goal=self.goal,
            criteria_version=1,
            opportunity_date=NOW.date(),
            slot=slot,
            outcome="yes",
            source_checkin=self.checkin,
            version=1,
        )
        self.link(db, key, self.checkin)

    def concern_event(self, db, key, epoch, response="R1"):
        self.add(
            db,
            "safety_event",
            id=key,
            conversation=self.conversation,
            kind="concern",
            detected_at=NOW,
            boot_number=1,
            family_epoch=epoch,
            rule_ids=[uuid4()],
            tier="urgent",
            action="respond",
            client_message_hash=DIGEST,
            response_key=response,
            consent_snapshot="on",
            restoration="active",
            reason="detected",
        )

    def safety(self, db):
        self.concern_event(db, self.concern, 1)
        self.concern_event(db, self.safety_event, 2, "R2")
        self.add(
            db,
            "safety_event",
            id=self.resolution,
            conversation=self.conversation,
            kind="resolution",
            detected_at=NOW,
            rule_ids=[],
            tier="routine",
            action="resolve",
            reason="resolved",
        )
        self.add(db, "event_target", resolution_event=self.resolution, concern_event=self.concern)
        self.add(
            db,
            "prompt",
            id=self.safety_prompt,
            conversation=self.conversation,
            child=self.child,
            reply=self.reply,
            kind="safety",
            question_version=self.question,
            opened_at=NOW,
            expires_at=END,
            outcome="open",
        )
        self.add(
            db,
            "safety_context",
            conversation=self.conversation,
            tier="urgent",
            safety_state_version=3,
            restored=False,
            question_version=self.question,
            prompt=self.safety_prompt,
        )
        self.add(
            db,
            "safety_trigger",
            conversation=self.conversation,
            event=self.safety_event,
            trigger_code="T1",
            affected_person="child",
            currency="current",
            child=self.child,
            unresolved=True,
        )
        self.add(
            db,
            "question_target",
            prompt=self.safety_prompt,
            concern_event=self.safety_event,
            trigger_code="T1",
        )

    def report(self, db):
        self.report_id = self.add(
            db, "exclusion", id=self.exclusion, card=self.card, returning="adverse_report_id"
        )
        insert(
            db,
            "ops.adverse_report",
            id=self.report_id,
            card=self.card,
            severity="S2",
            created_at=NOW,
        )
        insert(
            db,
            "ops.severity_history",
            report=self.report_id,
            sequence=1,
            actor_kind="parent",
            occurred_at=NOW,
            severity="S2",
        )

    def queue(self, db, key, source, kind="rebuild"):
        self.add(
            db,
            "job",
            id=key,
            kind=kind,
            deduplication_key=key,
            state="queued",
            run_at=NOW,
            attempts=0,
            retry_limit=2,
        )
        self.add(db, "job_source", job=key, record=source, version=1)

    def claim_job(self, db):
        assert (
            db.execute(
                """UPDATE family.job SET state='running', lease_token=%s,
            lease_until=now()+interval '5 minutes',attempts=attempts+1
            WHERE id=%s AND state='queued'""",
                (self.lease, self.job),
            ).rowcount
            == 1
        )

    def bind_job(self, db):
        db.execute(
            """SELECT set_config('app.job_id',%s,true),
                   set_config('app.lease_token',%s,true)""",
            (str(self.job), str(self.lease)),
        )

    @contextmanager
    def effect(self, db):
        self.bind_job(db)
        self.add(db, "job_effect", job=self.job, effect_key=self.job_effect, applied_at=NOW)
        yield
        assert (
            db.execute(
                """UPDATE family.job SET state='done',lease_token=NULL,lease_until=NULL
           WHERE id=%s AND state='running' AND lease_token=%s""",
                (self.job, self.lease),
            ).rowcount
            == 1
        )

    def ledger(self, db):
        insert(
            db,
            "ops.deletion_request",
            id=uuid4(),
            family_id=self.family,
            sign_in_subject=self.subject,
            state="pending",
            provider_step="queued",
            requested_at=NOW,
            retain_until=END,
        )
        insert(
            db,
            "ops.tombstone",
            id=uuid4(),
            family_id=self.family,
            record_kind="message",
            record_id=uuid4(),
            client_message_id=uuid4(),
            deleted_at=NOW,
            retain_until=END,
        )

    def populate(self):
        self.content()
        self.fact_definition()
        with scoped(APP, self.family) as db:
            self.start(db)
            self.add(
                db,
                "settings",
                country=None,
                checkins_on=True,
                prompt_start=time(9),
                prompt_end=time(20),
                version=1,
                updated_at=NOW,
            )
            self.add(
                db,
                "consent_item",
                id=self.consent_item,
                item_key="adult_caregiver",
                text_version=DIGEST,
                accepted_at=NOW,
            )
            self.add(db, "onboarding_step", step="child", outcome="skipped", at=NOW)
            self.add(
                db,
                "household_fact",
                id=self.household_fact,
                kind="other_caregivers",
                value_codes=["yes"],
                reporter=self.caregiver,
                confirmed_at=NOW,
                version=1,
            )
            self.add(
                db,
                "processing_slot",
                lease_token=uuid4(),
                holder_conversation=self.conversation,
                holder_client_message_id=uuid4(),
                holder_request_id=uuid4(),
                lease_expires_at=END,
            )
            self.record_moment(db)
            self.add_reply(db)
            self.clarification(db)
            self.add_stated(db, self.stated_fact, self.message)
            self.add_goal(db, self.goal)
            self.plan_step(db, self.plan, self.goal)
            self.occurrence(
                db,
                self.checkin,
                1,
                state="answered",
                displayed_at=NOW,
                tried="yes",
                answer_version=1,
            )
            self.observation(db, self.goal_observation, 1)
            self.safety(db)
            self.report(db)
            self.queue(db, self.job, self.moment)
        with scoped(WORKER, self.family) as db:
            self.claim_job(db)
        with scoped(WORKER, self.family) as db, self.effect(db):
            self.label(db, self.derived_label)
        with scoped(APP, self.family) as db:
            self.add(
                db,
                "child",
                id=uuid4(),
                alias="B",
                birth_year=2017,
                birth_month=2,
                reporter=self.caregiver,
                version=1,
                returning="id",
            )
            db.execute("""UPDATE family.child SET birth_month=3,version=2
                         WHERE birth_year=2017""")
            self.ledger(db)
        return self
