-- The runner wraps this file and its version entry in one transaction.
SET LOCAL search_path = pg_catalog, pg_temp;
REVOKE ALL ON SCHEMA family, content, ops, app FROM PUBLIC;
REVOKE ALL ON TABLE app.schema_migrations FROM PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE USAGE ON TYPES FROM PUBLIC;

-- SR-18. Editorial evidence has no links back to a family.
CREATE TABLE content.asset (
    id uuid NOT NULL,
    asset_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('card', 'claim', 'question', 'example', 'bundle', 'template', 'rule', 'contact', 'goal_template', 'bundle_entry', 'referral_contact')),
    version bigint NOT NULL CHECK (version > 0),
    hash bytea NOT NULL CHECK (hash IS NOT NULL AND octet_length(hash) > 0),
    placeholder boolean NOT NULL,
    synthetic boolean NOT NULL,
    approval_state text NOT NULL CHECK (approval_state IN ('unapproved', 'approved', 'withdrawn')),
    approver_role text CHECK (approver_role IN ('reviewer', 'clinical_reviewer', 'editor')),
    approver_staff_id uuid,
    approved_at timestamptz,
    review_date date,
    next_check_date date,
    source_environment text CHECK (source_environment IN ('local', 'staging', 'production')),
    exported_at timestamptz,
    PRIMARY KEY (id),
    UNIQUE (asset_id, version),
    UNIQUE (id, hash),
    CHECK ((source_environment IS NULL) = (exported_at IS NULL)),
    CHECK (approval_state <> 'approved' OR
        (approver_role IS NOT NULL AND approver_staff_id IS NOT NULL AND approved_at IS NOT NULL
         AND (kind NOT IN ('card','bundle','bundle_entry') OR review_date IS NOT NULL)
         AND (kind NOT IN ('contact','referral_contact') OR next_check_date IS NOT NULL)))
);

CREATE TABLE content.card (
    id uuid NOT NULL,
    permanent_placeholder boolean NOT NULL,
    serving_hold boolean NOT NULL,
    reason text CHECK (reason IN ('adverse_report', 'review', 'safety')),
    lifting_reviewer_id uuid,
    PRIMARY KEY (id),
    CHECK (NOT serving_hold OR reason IS NOT NULL)
);

CREATE TABLE content.card_version (
    id uuid NOT NULL,
    card uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    asset uuid NOT NULL,
    lifecycle text NOT NULL CHECK (lifecycle IN ('draft', 'in_review', 'approved', 'published', 'withdrawn')),
    reviewer_id uuid,
    review_date date,
    replacement_version uuid,
    general_variant text NOT NULL CHECK (general_variant IN ('general', 'shorter', 'script', 'example')),
    goal_template_asset uuid,
    permitted_adaptations text[] NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (card) REFERENCES content.card (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    FOREIGN KEY (goal_template_asset) REFERENCES content.asset (id),
    UNIQUE (card, version),
    UNIQUE (id, card),
    FOREIGN KEY (replacement_version,card) REFERENCES content.card_version (id,card),
    CHECK (replacement_version <> id),
    CHECK (lifecycle NOT IN ('approved','published') OR
           (reviewer_id IS NOT NULL AND review_date IS NOT NULL)),
    CHECK (coalesce(array_ndims(permitted_adaptations), 1) = 1
        AND array_position(permitted_adaptations,NULL) IS NULL
        AND permitted_adaptations <@ ARRAY['shorter','script','example','general'])
);

CREATE TABLE content.card_incompatibility (
    card_version uuid NOT NULL,
    other_card uuid NOT NULL,
    PRIMARY KEY (card_version, other_card),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (other_card) REFERENCES content.card (id)
);

CREATE TABLE content.card_claim (
    id uuid NOT NULL,
    card_version uuid NOT NULL,
    asset uuid NOT NULL,
    claim_type text NOT NULL CHECK (claim_type IN ('action', 'caution', 'explanation', 'example', 'script', 'rationale')),
    variant text NOT NULL CHECK (variant IN ('general', 'shorter', 'script', 'example')),
    wording text NOT NULL,
    locked boolean NOT NULL,
    evidence_ref uuid NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    UNIQUE (card_version, id)
);

CREATE TABLE content.question_version (
    id uuid NOT NULL,
    asset uuid NOT NULL,
    fact uuid NOT NULL,
    wording text NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    UNIQUE (id, fact)
);

CREATE TABLE content.question_option (
    question_version uuid NOT NULL,
    option_code text NOT NULL,
    wording text NOT NULL,
    PRIMARY KEY (question_version, option_code),
    FOREIGN KEY (question_version) REFERENCES content.question_version (id),
    CHECK (option_code ~ '^[a-zA-Z0-9_]+$' AND option_code <> 'declined')
);

CREATE TABLE content.card_condition (
    id uuid NOT NULL,
    card_version uuid NOT NULL,
    class text NOT NULL CHECK (class IN ('safety_critical', 'applicability', 'personalisation')),
    fact uuid NOT NULL,
    question_version uuid NOT NULL,
    exclusion boolean NOT NULL,
    caution_claim uuid,
    PRIMARY KEY (id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (question_version,fact) REFERENCES content.question_version (id,fact),
    FOREIGN KEY (card_version,caution_claim) REFERENCES content.card_claim (card_version,id),
    CHECK (NOT exclusion OR caution_claim IS NOT NULL)
);

CREATE TABLE content.card_example (
    id uuid NOT NULL,
    card_version uuid NOT NULL,
    asset uuid NOT NULL,
    wording text NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset)
);

CREATE TABLE content.card_embedding (
    id uuid NOT NULL,
    card_version uuid NOT NULL,
    model_version bigint NOT NULL CHECK (model_version > 0),
    PRIMARY KEY (id),
    embedding extensions.vector NOT NULL,
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    UNIQUE (card_version, model_version)
);

CREATE TABLE content.content_transition (
    id uuid NOT NULL,
    card_version uuid NOT NULL,
    from_state text NOT NULL CHECK (from_state IN ('draft', 'in_review', 'approved', 'published', 'withdrawn')),
    to_state text NOT NULL CHECK (to_state IN ('draft', 'in_review', 'approved', 'published', 'withdrawn')),
    staff_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL,
    reason text NOT NULL CHECK (reason IN ('submit', 'review', 'approve', 'publish', 'withdraw', 'reject', 'edit')),
    reviewed_hash bytea NOT NULL CHECK (reviewed_hash IS NOT NULL AND octet_length(reviewed_hash) > 0),
    PRIMARY KEY (id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    CHECK (from_state <> to_state)
);

CREATE TABLE content.contributor (
    card_version uuid NOT NULL,
    staff_id uuid NOT NULL,
    first_contributed_at timestamptz NOT NULL,
    PRIMARY KEY (card_version, staff_id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id)
);

CREATE TABLE content.bundle_entry (
    id uuid NOT NULL,
    asset uuid NOT NULL,
    entry_key text NOT NULL,
    wording text NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    CHECK (entry_key ~ '^[A-Za-z0-9_]+$')
);

CREATE TABLE content.manifest_entry (
    manifest_id uuid NOT NULL,
    asset uuid NOT NULL,
    hash bytea NOT NULL CHECK (hash IS NOT NULL AND octet_length(hash) > 0),
    PRIMARY KEY (manifest_id, asset),
    FOREIGN KEY (asset,hash) REFERENCES content.asset (id,hash)
);

CREATE TABLE content.referral_contact (
    id uuid NOT NULL,
    asset uuid NOT NULL,
    country text NOT NULL,
    service text NOT NULL,
    verified_date date NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    CHECK (country ~ '^[A-Z]{2}$')
);

CREATE TABLE content.rule (
    id uuid NOT NULL,
    asset uuid NOT NULL,
    rule_key text NOT NULL,
    definition jsonb NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (asset) REFERENCES content.asset (id),
    UNIQUE (asset),
    CHECK (rule_key ~ '^[A-Za-z0-9_]+$' AND jsonb_typeof(definition) = 'object'
        AND definition <> '{}'::jsonb)
);

-- Founder decisions D-A and D-B (24 Dec 2026). Database settings change only
-- by appending a recorded row: who, when (stamped by the database) and why.
-- The latest row per setting is current. Staff append; nobody edits or deletes.
CREATE TABLE content.setting_change (
    id uuid NOT NULL,
    setting text NOT NULL CHECK (setting IN ('adverse_report_retention', 'draft_citation')),
    sequence bigint NOT NULL CHECK (sequence > 0),
    enabled boolean NOT NULL,
    retention_days integer CHECK (retention_days > 0),
    changed_by uuid,
    changed_at timestamptz NOT NULL,
    reason text NOT NULL CHECK (reason ~ '[^[:space:]]' AND char_length(reason) <= 500),
    PRIMARY KEY (id),
    UNIQUE (setting, sequence),
    CHECK (CASE setting WHEN 'adverse_report_retention' THEN enabled = (retention_days IS NOT NULL)
                        ELSE retention_days IS NULL END)
);

-- D-A. The founder's default, written once as data. It is a placeholder for
-- legal and clinical confirmation before launch; staff change it by a new row.
INSERT INTO content.setting_change (id, setting, sequence, enabled, retention_days,
                                    changed_by, changed_at, reason)
VALUES (gen_random_uuid(), 'adverse_report_retention', 1, true, 90, NULL, statement_timestamp(),
        'Founder decision D-A, 24 Dec 2026: initial default, pending legal and clinical confirmation');

-- D-B. A per-item exception: this card or question version may be shown
-- before approval. Absent or latest row false means blocked. Never a
-- withdrawn version. item_asset is the version's own asset, set by the
-- database, so the asset's approval state can be checked without a cycle.
CREATE TABLE content.preview_exception (
    id uuid NOT NULL,
    card_version uuid,
    question_version uuid,
    item_asset uuid NOT NULL,
    sequence bigint NOT NULL CHECK (sequence > 0),
    allowed boolean NOT NULL,
    changed_by uuid,
    changed_at timestamptz NOT NULL,
    reason text NOT NULL CHECK (reason ~ '[^[:space:]]' AND char_length(reason) <= 500),
    PRIMARY KEY (id),
    FOREIGN KEY (card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (question_version) REFERENCES content.question_version (id),
    FOREIGN KEY (item_asset) REFERENCES content.asset (id),
    UNIQUE (card_version, sequence),
    UNIQUE (question_version, sequence),
    CHECK ((card_version IS NULL) <> (question_version IS NULL))
);

CREATE UNIQUE INDEX published_card ON content.card_version(card) WHERE lifecycle = 'published';

-- Only the ID ledger can retain a family identifier after account removal.
CREATE TABLE ops.gap_log (
    event_type text NOT NULL,
    age_band text NOT NULL CHECK (age_band IN ('5_8', '9_11', '12_15')),
    intent text NOT NULL CHECK (intent IN ('help_now', 'give_me_an_idea', 'share_a_win', 'own_hard_moment', 'overloaded', 'caregiver_disagreement', 'did_not_work', 'correction', 'reply', 'unclear')),
    PRIMARY KEY (event_type, age_band, intent),
    CHECK (event_type ~ '^[A-Za-z0-9_]+$' AND char_length(event_type) <= 24)
);

CREATE TABLE ops.adverse_report (
    id uuid NOT NULL,
    card uuid NOT NULL,
    severity text NOT NULL CHECK (severity ~ '^[A-Za-z][A-Za-z0-9_]*$' AND char_length(severity) <= 16),
    created_at timestamptz NOT NULL,
    -- D-A. Set by the database from the retention setting at creation;
    -- absent when the limit was off. T10/T13 own the job that deletes.
    expires_at timestamptz,
    PRIMARY KEY (id),
    FOREIGN KEY (card) REFERENCES content.card (id),
    UNIQUE (id, card)
);

CREATE TABLE ops.severity_history (
    report uuid NOT NULL,
    sequence bigint NOT NULL CHECK (sequence > 0),
    actor_kind text NOT NULL CHECK (actor_kind IN ('parent', 'reviewer', 'system')),
    occurred_at timestamptz NOT NULL,
    severity text NOT NULL CHECK (severity ~ '^[A-Za-z][A-Za-z0-9_]*$' AND char_length(severity) <= 16),
    PRIMARY KEY (report, sequence),
    FOREIGN KEY (report) REFERENCES ops.adverse_report (id)
);

CREATE TABLE ops.tombstone (
    id uuid NOT NULL,
    family_id uuid NOT NULL,
    record_kind text NOT NULL CHECK (record_kind IN ('child', 'household_fact', 'consent', 'conversation', 'incident', 'message', 'moment', 'derived_label', 'reply', 'plan', 'goal', 'checkin', 'goal_observation', 'answered_question', 'family', 'account', 'caregiver', 'job', 'prompt', 'safety_event')),
    record_id uuid NOT NULL,
    client_message_id uuid,
    deleted_at timestamptz NOT NULL,
    retain_until timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (family_id, record_kind, record_id),
    UNIQUE (family_id, client_message_id),
    CHECK ((record_kind = 'message') = (client_message_id IS NOT NULL)),
    CHECK (retain_until > deleted_at)
);

CREATE TABLE ops.deletion_request (
    id uuid NOT NULL,
    family_id uuid NOT NULL,
    sign_in_subject uuid NOT NULL,
    state text NOT NULL CHECK (state IN ('pending', 'running', 'failed', 'completed')),
    provider_step text NOT NULL CHECK (provider_step IN ('queued', 'running', 'failed', 'done')),
    requested_at timestamptz NOT NULL,
    completed_at timestamptz,
    retain_until timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (family_id),
    CHECK ((state = 'completed') = (completed_at IS NOT NULL)),
    CHECK (retain_until > requested_at AND completed_at >= requested_at AND retain_until >= completed_at)
);

CREATE INDEX pending_requests ON ops.deletion_request(state, requested_at) WHERE completed_at IS NULL;
CREATE INDEX request_retention ON ops.deletion_request(retain_until);
CREATE INDEX tombstone_retention ON ops.tombstone(retain_until);
CREATE INDEX report_retention ON ops.adverse_report(expires_at) WHERE expires_at IS NOT NULL;
CREATE INDEX preview_asset ON content.preview_exception(item_asset, sequence);

-- Every direct root reference cascades. All other ownership and history
-- checks use scoped keys, including links to previous versions.
CREATE TABLE family.family (
    family_id uuid NOT NULL,
    created_at timestamptz NOT NULL,
    time_zone text NOT NULL,
    PRIMARY KEY (family_id)
);

CREATE TABLE family.account (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    subject uuid NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, id),
    UNIQUE (subject),
    UNIQUE (family_id)
);

CREATE TABLE family.caregiver (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    account uuid NOT NULL,
    joined_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, account) REFERENCES family.account (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, account)
);

CREATE TABLE family.record (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('child', 'household_fact', 'consent', 'conversation', 'incident', 'message', 'moment', 'derived_label', 'reply', 'plan', 'goal', 'checkin', 'goal_observation', 'answered_question')),
    current_version bigint NOT NULL CHECK (current_version > 0),
    rebuild_required boolean NOT NULL,
    PRIMARY KEY (family_id, id),
    UNIQUE (family_id, id, kind)
);

CREATE TABLE family.record_version (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    record uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    changed_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, record, version),
    FOREIGN KEY (family_id, record) REFERENCES family.record (family_id, id) ON DELETE CASCADE
);

CREATE TABLE family.revision (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    record uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    prior_values jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, record, version),
    FOREIGN KEY (family_id, record,version) REFERENCES family.record_version (family_id, record,version) ON DELETE CASCADE,
    CHECK (jsonb_typeof(prior_values) = 'object')
);

CREATE TABLE family.dependency (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    derived uuid NOT NULL,
    source uuid NOT NULL,
    source_version bigint NOT NULL CHECK (source_version > 0),
    PRIMARY KEY (family_id, derived, source, source_version),
    FOREIGN KEY (family_id, derived) REFERENCES family.record (family_id, id) ON DELETE CASCADE,
    FOREIGN KEY (family_id, source,source_version) REFERENCES family.record_version (family_id, record,version) ON DELETE CASCADE,
    CHECK (derived <> source)
);

CREATE TABLE family.consent (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    storage_on boolean NOT NULL,
    retention_policy text NOT NULL CHECK (retention_policy IN ('pilot', 'custom')),
    chosen_at timestamptz NOT NULL,
    superseded_at timestamptz,
    PRIMARY KEY (family_id, id),
    UNIQUE (family_id, version),
    CHECK (superseded_at >= chosen_at)
);

CREATE TABLE family.child (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    alias text NOT NULL,
    birth_year integer NOT NULL,
    birth_month integer NOT NULL,
    reporter uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, reporter) REFERENCES family.caregiver (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    CHECK (birth_month BETWEEN 1 AND 12)
);

CREATE TABLE family.household_fact (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('other_caregivers', 'practical_constraints')),
    value_codes text[] NOT NULL,
    reporter uuid NOT NULL,
    confirmed_at timestamptz NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, reporter) REFERENCES family.caregiver (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, kind),
    CHECK (array_ndims(value_codes) = 1 AND cardinality(value_codes) > 0
        AND array_position(value_codes,NULL) IS NULL AND value_codes <@ ARRAY['yes','no'])
);

CREATE TABLE family.conversation (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    opened_at timestamptz NOT NULL,
    closed_at timestamptz,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    CHECK (closed_at >= opened_at)
);

CREATE TABLE family.processing_slot (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    lease_token uuid NOT NULL,
    holder_conversation uuid NOT NULL,
    holder_client_message_id uuid NOT NULL,
    holder_request_id uuid NOT NULL,
    lease_expires_at timestamptz NOT NULL,
    PRIMARY KEY (family_id),
    FOREIGN KEY (family_id, holder_conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE family.message (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    conversation uuid NOT NULL,
    client_message_id uuid NOT NULL,
    text_hash bytea CHECK (text_hash IS NULL OR text_hash IS NOT NULL AND octet_length(text_hash) > 0),
    text text,
    received_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    storage_mode_at_admission text NOT NULL,
    consent uuid NOT NULL,
    safety_state_version_read bigint NOT NULL CHECK (safety_state_version_read >= 0),
    lease_token uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, consent) REFERENCES family.consent (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, client_message_id),
    UNIQUE (family_id, id, conversation),
    CHECK (storage_mode_at_admission = 'on'),
    CHECK ((text IS NULL) = (text_hash IS NULL)),
    CHECK (expires_at >= received_at)
);

CREATE TABLE family.moment (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    message uuid NOT NULL,
    reporter uuid NOT NULL,
    source_label text NOT NULL CHECK (source_label IN ('child_said_as_reported_by_parent', 'child_chose', 'parent_noticed')),
    event_at timestamptz,
    reported_at timestamptz NOT NULL,
    prompted boolean NOT NULL,
    entry_type text NOT NULL CHECK (entry_type IN ('observation', 'incident', 'win')),
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, message) REFERENCES family.message (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, reporter) REFERENCES family.caregiver (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, id, message)
);

CREATE TABLE family.moment_participant (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    moment uuid NOT NULL,
    child uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('subject', 'participant', 'sibling')),
    PRIMARY KEY (family_id, moment, child),
    FOREIGN KEY (family_id, moment) REFERENCES family.moment (family_id, id) ON DELETE CASCADE,
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE family.extracted_field (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    moment uuid NOT NULL,
    field_code text NOT NULL CHECK (field_code IN ('behaviour', 'antecedent', 'consequence', 'setting', 'people', 'frequency', 'parent_response')),
    message uuid NOT NULL,
    value_code text CHECK (value_code IN ('yes', 'no')),
    span_start integer,
    span_end integer,
    state text NOT NULL CHECK (state IN ('unknown', 'sourced', 'expired')),
    PRIMARY KEY (family_id, moment, field_code),
    FOREIGN KEY (family_id, moment,message) REFERENCES family.moment (family_id, id,message) ON DELETE CASCADE,
    FOREIGN KEY (family_id, message) REFERENCES family.message (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((state = 'sourced' AND span_start IS NOT NULL AND span_end IS NOT NULL
        AND span_start >= 0 AND span_end > span_start)
        OR (state <> 'sourced' AND span_start IS NULL AND span_end IS NULL)),
    CHECK (state <> 'unknown' OR value_code IS NULL)
);

CREATE TABLE family.derived_label (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    moment uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('event_type', 'facet', 'area', 'intent')),
    value_code text,
    abstained boolean NOT NULL,
    model_version bigint NOT NULL CHECK (model_version > 0),
    prompt_version bigint NOT NULL CHECK (prompt_version > 0),
    codebook_version bigint NOT NULL CHECK (codebook_version > 0),
    version bigint NOT NULL CHECK (version > 0),
    parent_override boolean NOT NULL,
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, moment) REFERENCES family.moment (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, moment, kind, version),
    CHECK (abstained = (value_code IS NULL)),
    CHECK (value_code ~ '^[A-Za-z0-9_]+$')
);

CREATE TABLE family.reply (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    message uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('routine', 'guidance', 'clarify', 'acknowledge', 'fallback', 'safety', 'unavailable')),
    save_status text NOT NULL CHECK (save_status IN ('saved', 'unsaved', 'failed')),
    expires_at timestamptz NOT NULL,
    delivery_confirmed_at timestamptz,
    superseded_by_safety boolean NOT NULL,
    gated_boot bigint CHECK (gated_boot >= 0),
    gated_epoch bigint CHECK (gated_epoch >= 0),
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, message) REFERENCES family.message (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, message),
    CHECK ((gated_boot IS NULL) = (gated_epoch IS NULL)
        AND (kind IN ('safety','unavailable') OR gated_boot IS NOT NULL))
);

CREATE TABLE family.reply_context (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    reply uuid NOT NULL,
    record uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, reply, record, version),
    FOREIGN KEY (family_id, reply) REFERENCES family.reply (family_id, id) ON DELETE CASCADE,
    FOREIGN KEY (family_id, record,version) REFERENCES family.record_version (family_id, record,version) ON DELETE CASCADE
);

CREATE TABLE family.reply_card (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    reply uuid NOT NULL,
    card_version uuid NOT NULL,
    PRIMARY KEY (family_id, reply, card_version),
    FOREIGN KEY (family_id, reply) REFERENCES family.reply (family_id, id) ON DELETE CASCADE,
    FOREIGN KEY (card_version) REFERENCES content.card_version (id)
);

CREATE TABLE family.reply_block (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    reply uuid NOT NULL,
    position integer NOT NULL,
    block_type text NOT NULL CHECK (block_type IN ('action', 'caution', 'explanation', 'question', 'acknowledgement', 'example', 'script', 'safety')),
    source text NOT NULL CHECK (source IN ('locked', 'card', 'bundle', 'template', 'model')),
    wording text,
    PRIMARY KEY (family_id, reply, position),
    FOREIGN KEY (family_id, reply) REFERENCES family.reply (family_id, id) ON DELETE CASCADE,
    CHECK (position >= 0)
);

CREATE TABLE family.block_claim (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    reply uuid NOT NULL,
    position integer NOT NULL,
    card_version uuid NOT NULL,
    claim uuid NOT NULL,
    PRIMARY KEY (family_id, reply, position, card_version, claim),
    FOREIGN KEY (family_id, reply,position) REFERENCES family.reply_block (family_id, reply,position) ON DELETE CASCADE,
    FOREIGN KEY (family_id, reply,card_version) REFERENCES family.reply_card (family_id, reply,card_version) ON DELETE CASCADE,
    FOREIGN KEY (card_version,claim) REFERENCES content.card_claim (card_version,id)
);

CREATE TABLE family.incident (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    conversation uuid NOT NULL,
    anchor_message uuid NOT NULL,
    opened_at timestamptz NOT NULL,
    closed_at timestamptz,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, anchor_message,conversation) REFERENCES family.message (family_id, id,conversation) DEFERRABLE INITIALLY DEFERRED,
    CHECK (closed_at >= opened_at)
);

ALTER TABLE family.record ADD FOREIGN KEY (family_id,id,current_version)
    REFERENCES family.record_version(family_id,record,version) DEFERRABLE INITIALLY DEFERRED;
CREATE UNIQUE INDEX current_consent ON family.consent(family_id) WHERE superseded_at IS NULL;
CREATE INDEX current_words ON family.message(expires_at) WHERE text IS NOT NULL;
CREATE INDEX revision_expiry ON family.revision(expires_at);
CREATE INDEX reply_expiry ON family.reply(expires_at);
CREATE INDEX timeline ON family.moment(family_id, reported_at, id);

CREATE TABLE family.goal (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    child uuid NOT NULL,
    source_reply uuid,
    origin text NOT NULL CHECK (origin IN ('family_concern', 'reply', 'plan')),
    behaviour_text text NOT NULL,
    criteria_text text NOT NULL,
    counting_mode text NOT NULL CHECK (counting_mode IN ('opportunities', 'none')),
    opportunity_slots integer[] NOT NULL,
    help_relevant boolean NOT NULL,
    criteria_version bigint NOT NULL CHECK (criteria_version > 0),
    review_date date NOT NULL,
    state text NOT NULL CHECK (state IN ('active', 'closed')),
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_reply) REFERENCES family.reply (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, id, child),
    CHECK (array_ndims(opportunity_slots) = 1 AND cardinality(opportunity_slots) > 0
        AND array_position(opportunity_slots,NULL) IS NULL AND 0 <= ALL(opportunity_slots))
);

CREATE TABLE family.plan (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    child uuid NOT NULL,
    source_reply uuid,
    owning_card_version uuid NOT NULL,
    variant text NOT NULL CHECK (variant IN ('general', 'shorter', 'script', 'example')),
    accepted_wording text NOT NULL,
    adaptation text CHECK (adaptation IN ('shorter', 'script', 'example', 'general')),
    adaptation_note text,
    origin text NOT NULL CHECK (origin IN ('reply', 'goal')),
    state text NOT NULL CHECK (state IN ('active', 'paused', 'closed', 'cancelled')),
    pause text NOT NULL CHECK (pause IN ('none', 'paused', 'held')),
    goal uuid,
    checkin_at timestamptz,
    attention text NOT NULL CHECK (attention IN ('ok', 'needs_attention')),
    attention_reason text CHECK (attention_reason IN ('safety_hold', 'withdrawn', 'expired', 'excluded', 'hold', 'ineligible', 'band_closed')),
    attention_at timestamptz,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_reply) REFERENCES family.reply (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (owning_card_version) REFERENCES content.card_version (id),
    FOREIGN KEY (family_id, goal,child) REFERENCES family.goal (family_id, id,child) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((attention = 'needs_attention') = (attention_reason IS NOT NULL)
        AND (attention_reason IS NULL) = (attention_at IS NULL))
);

CREATE TABLE family.plan_card (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    plan uuid NOT NULL,
    card_version uuid NOT NULL,
    PRIMARY KEY (family_id, plan, card_version),
    FOREIGN KEY (family_id, plan) REFERENCES family.plan (family_id, id) ON DELETE CASCADE,
    FOREIGN KEY (card_version) REFERENCES content.card_version (id)
);

CREATE TABLE family.checkin (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    plan uuid NOT NULL,
    occurrence_no bigint NOT NULL CHECK (occurrence_no > 0),
    state text NOT NULL CHECK (state IN ('queued', 'held', 'pending', 'displayed', 'answered', 'dismissed', 'ignored', 'expired', 'cancelled')),
    due_at timestamptz NOT NULL,
    displayed_at timestamptz,
    expires_at timestamptz NOT NULL,
    tried text CHECK (tried IN ('yes', 'partly', 'no')),
    feasible text CHECK (feasible IN ('yes', 'partly', 'no')),
    helped text CHECK (helped IN ('yes', 'no', 'no_change')),
    made_worse text CHECK (made_worse IN ('yes', 'no')),
    barrier text CHECK (barrier IN ('capability', 'opportunity', 'motivation', 'overloaded', 'disagreement', 'other')),
    help_level text CHECK (help_level IN ('none', 'some', 'full')),
    decision text CHECK (decision IN ('continue', 'adapt', 'stop', 'pause')),
    missing_reason text CHECK (missing_reason IN ('dismissed', 'ignored', 'expired', 'cancelled')),
    what_happened text,
    note text,
    answer_version bigint CHECK (answer_version > 0),
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, plan) REFERENCES family.plan (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, plan, occurrence_no),
    CHECK (expires_at >= due_at),
    CHECK ((state = 'answered') = (answer_version IS NOT NULL)
        AND (state <> 'answered' OR tried IS NOT NULL))
);

CREATE TABLE family.goal_observation (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    goal uuid NOT NULL,
    criteria_version bigint NOT NULL CHECK (criteria_version > 0),
    opportunity_date date NOT NULL,
    slot integer NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('yes', 'no', 'no_chance')),
    help_level text CHECK (help_level IN ('none', 'some', 'full')),
    source_checkin uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, goal) REFERENCES family.goal (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_checkin) REFERENCES family.checkin (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, goal, criteria_version, opportunity_date, slot),
    CHECK (slot >= 0)
);

CREATE TABLE family.job (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('rebuild', 'expiry')),
    deduplication_key uuid NOT NULL,
    state text NOT NULL CHECK (state IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    run_at timestamptz NOT NULL,
    attempts bigint NOT NULL CHECK (attempts >= 0),
    retry_limit bigint NOT NULL CHECK (retry_limit >= 0),
    lease_token uuid,
    lease_until timestamptz,
    cancelled_at timestamptz,
    PRIMARY KEY (family_id, id),
    UNIQUE (family_id, deduplication_key),
    CHECK ((state = 'running') = (lease_token IS NOT NULL)
        AND (lease_token IS NULL) = (lease_until IS NULL)),
    CHECK ((state = 'cancelled') = (cancelled_at IS NOT NULL))
);

CREATE TABLE family.job_source (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    job uuid NOT NULL,
    record uuid NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, job, record, version),
    FOREIGN KEY (family_id, job) REFERENCES family.job (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, record,version) REFERENCES family.record_version (family_id, record,version) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE family.job_effect (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    job uuid NOT NULL,
    effect_key uuid NOT NULL,
    applied_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, job),
    FOREIGN KEY (family_id, job) REFERENCES family.job (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, effect_key)
);

CREATE TABLE family.prompt (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    conversation uuid NOT NULL,
    child uuid,
    reply uuid,
    plan uuid,
    kind text NOT NULL CHECK (kind IN ('clarification', 'safety', 'checkin', 'goal')),
    question_version uuid,
    opened_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('open', 'answered', 'declined', 'dismissed', 'expired', 'ignored')),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, reply) REFERENCES family.reply (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, plan) REFERENCES family.plan (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (question_version) REFERENCES content.question_version (id),
    UNIQUE (family_id, id, child, question_version),
    UNIQUE (family_id, id, conversation, question_version),
    CHECK (expires_at >= opened_at AND (reply IS NOT NULL OR plan IS NOT NULL)),
    CHECK (kind <> 'clarification' OR (child IS NOT NULL AND question_version IS NOT NULL))
);

CREATE TABLE family.answered_question (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    child uuid NOT NULL,
    incident uuid NOT NULL,
    fact uuid NOT NULL,
    question_version uuid NOT NULL,
    prompt uuid,
    source_message uuid NOT NULL,
    source_version bigint NOT NULL CHECK (source_version > 0),
    answered_at timestamptz NOT NULL,
    value_code text,
    span_start integer,
    span_end integer,
    prompted boolean NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    valid_until timestamptz NOT NULL,
    invalidated_at timestamptz,
    reason_code text CHECK (reason_code IN ('replaced', 'expired', 'corrected', 'withdrawn', 'closed', 'revoked', 'deleted')),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, incident) REFERENCES family.incident (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (question_version,fact) REFERENCES content.question_version (id,fact),
    FOREIGN KEY (family_id, prompt,child,question_version) REFERENCES family.prompt (family_id, id,child,question_version) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_message) REFERENCES family.message (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_message,source_version) REFERENCES family.record_version (family_id, record,version) DEFERRABLE INITIALLY DEFERRED,
    CHECK (prompted = (prompt IS NOT NULL)),
    CHECK ((invalidated_at IS NULL) = (reason_code IS NULL)
        AND (invalidated_at IS NOT NULL OR value_code IS NOT NULL)),
    CHECK ((span_start IS NULL) = (span_end IS NULL) AND span_start >= 0 AND span_end > span_start),
    CHECK (reason_code IS DISTINCT FROM 'expired' OR (value_code IS NULL AND span_start IS NULL))
);

CREATE TABLE family.safety_event (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    conversation uuid,
    kind text NOT NULL CHECK (kind IN ('concern', 'resolution', 'lowering')),
    detected_at timestamptz NOT NULL,
    boot_number bigint CHECK (boot_number >= 0),
    family_epoch bigint CHECK (family_epoch >= 0),
    rule_ids uuid[] NOT NULL,
    tier text NOT NULL CHECK (tier IN ('routine', 'concern', 'urgent', 'emergency')),
    action text NOT NULL CHECK (action IN ('respond', 'resolve', 'lower')),
    observed_version bigint CHECK (observed_version >= 0),
    client_message_hash bytea CHECK (client_message_hash IS NULL OR client_message_hash IS NOT NULL AND octet_length(client_message_hash) > 0),
    response_key text,
    consent_snapshot text CHECK (consent_snapshot IN ('on', 'off', 'unknown')),
    restoration text CHECK (restoration IN ('active', 'history_only')),
    reason text NOT NULL CHECK (reason IN ('detected', 'resolved', 'lowered', 'replay', 'restored', 'superseded', 'deleted')),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, boot_number, family_epoch),
    UNIQUE (family_id, id, conversation),
    CHECK (coalesce(array_ndims(rule_ids),1) = 1 AND array_position(rule_ids,NULL) IS NULL),
    CHECK (response_key ~ '^[A-Za-z][A-Za-z0-9_]*$'),
    CHECK ((kind = 'concern') = (boot_number IS NOT NULL)
        AND (kind = 'concern') = (family_epoch IS NOT NULL)
        AND (kind = 'concern') = (consent_snapshot IS NOT NULL)
        AND (kind = 'concern') = (restoration IS NOT NULL)
        AND (kind = 'concern') = (client_message_hash IS NOT NULL)
        AND (kind = 'concern') = (response_key IS NOT NULL)),
    CHECK ((kind, action) IN (('concern','respond'),('resolution','resolve'),('lowering','lower')))
);

CREATE TABLE family.safety_context (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    conversation uuid NOT NULL,
    tier text NOT NULL CHECK (tier IN ('routine', 'concern', 'urgent', 'emergency')),
    safety_state_version bigint NOT NULL CHECK (safety_state_version >= 0),
    restored boolean NOT NULL,
    question_version uuid,
    prompt uuid,
    PRIMARY KEY (family_id, conversation),
    FOREIGN KEY (family_id, conversation) REFERENCES family.conversation (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (question_version) REFERENCES content.question_version (id),
    FOREIGN KEY (family_id, prompt,conversation,question_version) REFERENCES family.prompt (family_id, id,conversation,question_version) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((prompt IS NULL) = (question_version IS NULL))
);

CREATE TABLE family.safety_trigger (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    conversation uuid NOT NULL,
    event uuid NOT NULL,
    trigger_code text NOT NULL,
    affected_person text NOT NULL CHECK (affected_person IN ('child', 'other_child', 'parent', 'other_adult', 'unknown')),
    currency text NOT NULL CHECK (currency IN ('current', 'past', 'hypothetical', 'quoted', 'unclear')),
    child uuid,
    unresolved boolean NOT NULL,
    PRIMARY KEY (family_id, conversation, event, trigger_code),
    FOREIGN KEY (family_id, conversation) REFERENCES family.safety_context (family_id, conversation) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, event,conversation) REFERENCES family.safety_event (family_id, id,conversation) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    UNIQUE (family_id, event, trigger_code),
    CHECK (trigger_code ~ '^[A-Za-z][A-Za-z0-9_]*$')
);

CREATE TABLE family.event_target (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    resolution_event uuid NOT NULL,
    concern_event uuid NOT NULL,
    PRIMARY KEY (family_id, resolution_event, concern_event),
    FOREIGN KEY (family_id, resolution_event) REFERENCES family.safety_event (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, concern_event) REFERENCES family.safety_event (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    CHECK (resolution_event <> concern_event)
);

CREATE TABLE family.question_target (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    prompt uuid NOT NULL,
    concern_event uuid NOT NULL,
    trigger_code text NOT NULL,
    PRIMARY KEY (family_id, prompt, concern_event, trigger_code),
    FOREIGN KEY (family_id, prompt) REFERENCES family.prompt (family_id, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, concern_event,trigger_code) REFERENCES family.safety_trigger (family_id, event,trigger_code) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE family.exclusion (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    card uuid NOT NULL,
    reinstating_decision_id uuid,
    reinstated_at timestamptz,
    adverse_report_id uuid NOT NULL DEFAULT gen_random_uuid(),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (card) REFERENCES content.card (id),
    UNIQUE (family_id, card),
    FOREIGN KEY (adverse_report_id,card) REFERENCES ops.adverse_report(id,card) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((reinstated_at IS NULL) = (reinstating_decision_id IS NULL))
);

CREATE UNIQUE INDEX active_goal ON family.goal(family_id,child) WHERE state = 'active';
CREATE UNIQUE INDEX open_occurrence ON family.checkin(family_id,plan)
    WHERE state IN ('queued','held','pending','displayed');
CREATE INDEX job_schedule ON family.job(family_id,state,run_at);
CREATE INDEX job_lease ON family.job(family_id,lease_until) WHERE state = 'running';
CREATE UNIQUE INDEX current_prompt_answer ON family.answered_question(family_id,prompt)
    WHERE prompt IS NOT NULL AND invalidated_at IS NULL;
CREATE UNIQUE INDEX current_answer ON family.answered_question(family_id,child,incident,fact,question_version)
    WHERE invalidated_at IS NULL;
CREATE INDEX answer_expiry ON family.answered_question(valid_until);
CREATE UNIQUE INDEX response_retry ON family.safety_event(family_id,client_message_hash,response_key)
    WHERE client_message_hash IS NOT NULL;

-- Reverse lookups for constraints without a covering key.
CREATE INDEX ON content.card_version (goal_template_asset);
CREATE INDEX ON content.card_version (replacement_version,card);
CREATE INDEX ON content.card_incompatibility (other_card);
CREATE INDEX ON content.card_condition (card_version);
CREATE INDEX ON content.card_condition (question_version,fact);
CREATE INDEX ON content.card_condition (card_version,caution_claim);
CREATE INDEX ON content.card_example (card_version);
CREATE INDEX ON content.content_transition (card_version);
CREATE INDEX ON content.manifest_entry (asset,hash);
CREATE INDEX ON ops.adverse_report (card);
CREATE INDEX ON family.dependency (family_id, source,source_version);
CREATE INDEX ON family.child (family_id, reporter);
CREATE INDEX ON family.household_fact (family_id, reporter);
CREATE INDEX ON family.processing_slot (family_id, holder_conversation);
CREATE INDEX ON family.message (family_id, conversation);
CREATE INDEX ON family.message (family_id, consent);
CREATE INDEX ON family.moment (family_id, message);
CREATE INDEX ON family.moment (family_id, reporter);
CREATE INDEX ON family.moment_participant (family_id, child);
CREATE INDEX ON family.extracted_field (family_id, moment,message);
CREATE INDEX ON family.extracted_field (family_id, message);
CREATE INDEX ON family.reply_context (family_id, record,version);
CREATE INDEX ON family.reply_card (card_version);
CREATE INDEX ON family.block_claim (family_id, reply,card_version);
CREATE INDEX ON family.block_claim (card_version,claim);
CREATE INDEX ON family.incident (family_id, conversation);
CREATE INDEX ON family.incident (family_id, anchor_message,conversation);
CREATE INDEX ON family.goal (family_id, child);
CREATE INDEX ON family.goal (family_id, source_reply);
CREATE INDEX ON family.plan (family_id, child);
CREATE INDEX ON family.plan (family_id, source_reply);
CREATE INDEX ON family.plan (owning_card_version);
CREATE INDEX ON family.plan (family_id, goal,child);
CREATE INDEX ON family.plan_card (card_version);
CREATE INDEX ON family.goal_observation (family_id, source_checkin);
CREATE INDEX ON family.job_source (family_id, record,version);
CREATE INDEX ON family.prompt (family_id, conversation);
CREATE INDEX ON family.prompt (family_id, child);
CREATE INDEX ON family.prompt (family_id, reply);
CREATE INDEX ON family.prompt (family_id, plan);
CREATE INDEX ON family.prompt (question_version);
CREATE INDEX ON family.answered_question (family_id, child);
CREATE INDEX ON family.answered_question (family_id, incident);
CREATE INDEX ON family.answered_question (question_version,fact);
CREATE INDEX ON family.answered_question (family_id, prompt,child,question_version);
CREATE INDEX ON family.answered_question (family_id, source_message);
CREATE INDEX ON family.answered_question (family_id, source_message,source_version);
CREATE INDEX ON family.safety_event (family_id, conversation);
CREATE INDEX ON family.safety_context (question_version);
CREATE INDEX ON family.safety_context (family_id, prompt,conversation,question_version);
CREATE INDEX ON family.safety_trigger (family_id, event,conversation);
CREATE INDEX ON family.safety_trigger (family_id, child);
CREATE INDEX ON family.event_target (family_id, concern_event);
CREATE INDEX ON family.question_target (family_id, concern_event,trigger_code);
CREATE INDEX ON family.exclusion (card);
CREATE INDEX ON family.exclusion (adverse_report_id,card);

-- Access is the intersection of object grants and the transaction scope.
GRANT USAGE ON SCHEMA family, ops TO app_runtime, worker_runtime;
GRANT USAGE ON SCHEMA content TO staff_runtime, app_runtime;

DO $$
DECLARE target regclass;
BEGIN
    FOR target IN
        SELECT oid::regclass FROM pg_class
        WHERE relkind = 'r' AND (relnamespace = 'family'::regnamespace OR
              oid IN ('ops.tombstone'::regclass,'ops.deletion_request'::regclass))
    LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', target);
        EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', target);
        EXECUTE format($policy$
            CREATE POLICY transaction_scope ON %s TO app_runtime, worker_runtime
            USING (family_id = nullif(current_setting('app.family_id',true),'')::uuid)
            WITH CHECK (family_id = nullif(current_setting('app.family_id',true),'')::uuid)
        $policy$, target);
    END LOOP;
END;
$$;

ALTER TABLE ops.adverse_report ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops.adverse_report FORCE ROW LEVEL SECURITY;
ALTER TABLE ops.severity_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops.severity_history FORCE ROW LEVEL SECURITY;
CREATE POLICY linked_report ON ops.adverse_report TO app_runtime
    USING (EXISTS (SELECT FROM family.exclusion x WHERE x.adverse_report_id = adverse_report.id
                  AND x.card = adverse_report.card));
CREATE POLICY linked_history ON ops.severity_history TO app_runtime
    USING (EXISTS (SELECT FROM family.exclusion x WHERE x.adverse_report_id = severity_history.report));

GRANT SELECT ON ALL TABLES IN SCHEMA family TO app_runtime;
GRANT INSERT ON family.family,
    family.account,
    family.caregiver,
    family.record,
    family.record_version,
    family.revision,
    family.dependency,
    family.consent,
    family.child,
    family.household_fact,
    family.conversation,
    family.processing_slot,
    family.message,
    family.moment,
    family.moment_participant,
    family.extracted_field,
    family.derived_label,
    family.reply,
    family.reply_context,
    family.reply_card,
    family.reply_block,
    family.block_claim,
    family.incident,
    family.goal,
    family.plan,
    family.plan_card,
    family.checkin,
    family.goal_observation,
    family.job,
    family.job_source,
    family.prompt,
    family.answered_question,
    family.safety_event,
    family.safety_context,
    family.safety_trigger,
    family.event_target,
    family.question_target TO app_runtime;
GRANT INSERT (family_id,id,card), UPDATE (reinstated_at,reinstating_decision_id)
    ON family.exclusion TO app_runtime;
GRANT UPDATE (time_zone) ON family.family TO app_runtime;
GRANT UPDATE (superseded_at) ON family.consent TO app_runtime;
GRANT UPDATE (alias,birth_year,birth_month,reporter,version) ON family.child TO app_runtime;
GRANT UPDATE (value_codes,reporter,confirmed_at,version) ON family.household_fact TO app_runtime;
GRANT UPDATE (closed_at,version) ON family.conversation, family.incident TO app_runtime;
GRANT UPDATE (lease_expires_at), DELETE ON family.processing_slot TO app_runtime;
GRANT UPDATE (text,text_hash,version) ON family.message TO app_runtime;
GRANT UPDATE (event_at,source_label,prompted,entry_type,version) ON family.moment TO app_runtime;
GRANT UPDATE (role), DELETE ON family.moment_participant TO app_runtime;
GRANT UPDATE (value_code,state,span_start,span_end), DELETE ON family.extracted_field TO app_runtime;
GRANT UPDATE (current_version,rebuild_required) ON family.record TO app_runtime;
GRANT DELETE ON family.dependency, family.job_source TO app_runtime;
GRANT UPDATE (delivery_confirmed_at,superseded_by_safety,version) ON family.reply TO app_runtime;
GRANT UPDATE (outcome) ON family.prompt TO app_runtime;
GRANT UPDATE (invalidated_at,reason_code,version) ON family.answered_question TO app_runtime;
GRANT UPDATE (source_reply,adaptation,adaptation_note,state,pause,goal,checkin_at,
              attention,attention_reason,attention_at,version) ON family.plan TO app_runtime;
GRANT UPDATE (source_reply,behaviour_text,criteria_text,counting_mode,opportunity_slots,
              help_relevant,criteria_version,review_date,state,version) ON family.goal TO app_runtime;
GRANT UPDATE (state,displayed_at,tried,feasible,helped,made_worse,barrier,help_level,decision,
              missing_reason,what_happened,note,answer_version,version) ON family.checkin TO app_runtime;
GRANT UPDATE (outcome,help_level,version) ON family.goal_observation TO app_runtime;
GRANT UPDATE (state,lease_token,lease_until,cancelled_at) ON family.job TO app_runtime;
GRANT UPDATE (tier,safety_state_version,restored,question_version,prompt) ON family.safety_context TO app_runtime;
GRANT UPDATE (unresolved) ON family.safety_trigger TO app_runtime;
GRANT SELECT, INSERT ON ops.tombstone, ops.deletion_request, ops.severity_history TO app_runtime;
GRANT SELECT, INSERT (id,card,severity,created_at), UPDATE (severity) ON ops.adverse_report TO app_runtime;

-- Cleanup only as a consequence of losing the last dependency. Direct DELETE
-- sees zero candidates, even for the application itself.
DO $$
DECLARE target regclass;
BEGIN
    FOREACH target IN ARRAY ARRAY['family.record'::regclass,'family.reply'::regclass,
        'family.derived_label'::regclass,'family.goal_observation'::regclass,
        'family.answered_question'::regclass,'family.moment'::regclass]
    LOOP
        EXECUTE format('GRANT DELETE ON %s TO app_runtime',target);
        EXECUTE format('CREATE POLICY cleanup ON %s AS RESTRICTIVE FOR DELETE TO app_runtime
                        USING (pg_trigger_depth() > 0)',target);
    END LOOP;
END;
$$;

GRANT SELECT ON family.record TO worker_runtime;
GRANT SELECT (family_id,record,version) ON family.record_version TO worker_runtime;
GRANT SELECT (family_id,record,version,expires_at), DELETE ON family.revision TO worker_runtime;
GRANT SELECT (family_id,id,message,reporter) ON family.moment TO worker_runtime;
GRANT SELECT (family_id,id,moment,version) ON family.derived_label TO worker_runtime;
GRANT SELECT (family_id,id,conversation,expires_at,version), UPDATE (text,text_hash)
    ON family.message TO worker_runtime;
GRANT SELECT (family_id,moment,message,field_code,span_start,span_end), UPDATE (span_start,span_end,state)
    ON family.extracted_field TO worker_runtime;
GRANT SELECT (family_id,id,message,expires_at) ON family.reply TO worker_runtime;
GRANT SELECT (family_id,reply,position), UPDATE (wording) ON family.reply_block TO worker_runtime;
GRANT SELECT (family_id,id,source_message,source_version,valid_until,invalidated_at),
    UPDATE (value_code,span_start,span_end,invalidated_at,reason_code)
    ON family.answered_question TO worker_runtime;
GRANT SELECT (family_id,id,closed_at) ON family.conversation TO worker_runtime;
GRANT SELECT (family_id,id,storage_on,superseded_at) ON family.consent TO worker_runtime;
GRANT SELECT (family_id,id,child,state,checkin_at) ON family.plan TO worker_runtime;
GRANT SELECT (family_id,id,plan,state,due_at,expires_at) ON family.checkin TO worker_runtime;
GRANT SELECT (family_id,id,child,criteria_version) ON family.goal TO worker_runtime;
GRANT SELECT (family_id,id,goal,criteria_version,opportunity_date,slot) ON family.goal_observation TO worker_runtime;
GRANT SELECT, UPDATE (state,attempts,run_at,lease_token,lease_until) ON family.job TO worker_runtime;
GRANT SELECT ON family.job_source, family.job_effect, family.dependency TO worker_runtime;
GRANT INSERT ON family.job_effect, family.derived_label, family.dependency,
    family.record, family.record_version TO worker_runtime;
GRANT SELECT (family_id,id,record_kind,record_id,client_message_id) ON ops.tombstone TO worker_runtime;
GRANT SELECT (family_id,id,state,provider_step,retain_until), UPDATE (provider_step,state,completed_at)
    ON ops.deletion_request TO worker_runtime;

GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA content TO staff_runtime;
GRANT UPDATE (serving_hold,reason,lifting_reviewer_id) ON content.card TO staff_runtime;
GRANT UPDATE (approval_state,approver_role,approver_staff_id,approved_at,review_date,next_check_date)
    ON content.asset TO staff_runtime;
GRANT UPDATE (lifecycle,reviewer_id,review_date,replacement_version,general_variant,
              goal_template_asset,permitted_adaptations) ON content.card_version TO staff_runtime;
GRANT SELECT ON content.card, content.card_version, content.card_condition, content.card_incompatibility,
    content.card_claim, content.card_example, content.card_embedding, content.question_version,
    content.question_option, content.rule, content.referral_contact, content.bundle_entry TO app_runtime;
GRANT SELECT (id,asset_id,kind,version,hash,placeholder,synthetic,approval_state,review_date,next_check_date)
    ON content.asset TO app_runtime;
GRANT SELECT (setting,sequence,enabled,retention_days) ON content.setting_change TO app_runtime;
GRANT SELECT (card_version,question_version,item_asset,sequence,allowed) ON content.preview_exception TO app_runtime;

-- The only owner-executed routine has no access path into family records.
CREATE FUNCTION ops.log_gap(event_type text, age_band text, intent text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    INSERT INTO ops.gap_log VALUES ($1,$2,$3) ON CONFLICT DO NOTHING;
$$;
GRANT EXECUTE ON FUNCTION ops.log_gap(text,text,text) TO app_runtime;

-- Scope checks before any row validation, including INSERT paths where
-- PostgreSQL runs BEFORE triggers ahead of the policy's WITH CHECK.
CREATE FUNCTION family.check_scope() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    -- Fail closed: only the two runtime identities write family rows, never a
    -- role that merely inherits one. Owner-run FK cascades only delete.
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF NEW.family_id IS DISTINCT FROM nullif(current_setting('app.family_id',true),'')::uuid THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'family_scope';
    END IF;
    RETURN NEW;
END;
$$;
DO $$
DECLARE target regclass;
BEGIN
    FOR target IN SELECT oid::regclass FROM pg_class WHERE relkind = 'r'
        AND (relnamespace = 'family'::regnamespace OR
            oid IN ('ops.deletion_request'::regclass,'ops.tombstone'::regclass))
    LOOP
        EXECUTE format('CREATE TRIGGER a_scope BEFORE INSERT OR UPDATE ON %s
                        FOR EACH ROW EXECUTE FUNCTION family.check_scope()',target);
    END LOOP;
END;
$$;
CREATE FUNCTION family.membership() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF EXISTS (SELECT FROM family.family WHERE family_id = NEW.family_id)
       AND NOT EXISTS (SELECT FROM family.caregiver g JOIN family.account a
            ON (g.family_id,g.account) = (a.family_id,a.id) WHERE g.family_id = NEW.family_id) THEN
        RAISE check_violation USING CONSTRAINT = 'family_membership';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER membership AFTER INSERT ON family.family
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.membership();
CREATE FUNCTION family.zone_name() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_timezone_names WHERE name = NEW.time_zone) THEN
        RAISE check_violation USING CONSTRAINT = 'family_time_zone';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER zone_name BEFORE INSERT OR UPDATE ON family.family
    FOR EACH ROW EXECUTE FUNCTION family.zone_name();
CREATE FUNCTION family.internal_write() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF pg_trigger_depth() < 2 THEN
        RAISE check_violation USING CONSTRAINT = 'registry_internal';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER internal_write BEFORE INSERT OR UPDATE ON family.record
    FOR EACH ROW EXECUTE FUNCTION family.internal_write();
CREATE TRIGGER internal_write BEFORE INSERT OR UPDATE ON family.record_version
    FOR EACH ROW EXECUTE FUNCTION family.internal_write();
CREATE TRIGGER internal_write BEFORE INSERT OR UPDATE ON family.revision
    FOR EACH ROW EXECUTE FUNCTION family.internal_write();
-- Serialize verification and invalidation in one family, including inserts
-- of tombstones (which have no existing row to lock). The lock grants no
-- access. The actual checks always use full UUID keys through forced RLS.
CREATE FUNCTION family.serialize_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(coalesce(NEW.family_id,OLD.family_id)::text,0));
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON ops.tombstone
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON ops.deletion_request
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON family.dependency
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON family.job_source
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON family.job_effect
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
CREATE TRIGGER b_lock BEFORE INSERT OR UPDATE OR DELETE ON family.record
    FOR EACH ROW EXECUTE FUNCTION family.serialize_evidence();
-- Invalidate the entire downstream graph in a single walk, preserving
-- versions cited by previous replies. Called only through application DML.
CREATE FUNCTION family.invalidate(f uuid, source_id uuid, include_self boolean) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE affected uuid[];
BEGIN
    IF pg_trigger_depth() = 0 THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'invalidate_internal';
    END IF;
    WITH RECURSIVE downstream(id) AS (
        SELECT source_id
        UNION
        SELECT d.derived FROM downstream w JOIN family.dependency d
            ON d.family_id = f AND d.source = w.id
    )
    SELECT array_agg(id) INTO affected FROM downstream;
    UPDATE family.record SET rebuild_required = true
        WHERE family_id = f AND id = ANY(affected) AND (include_self OR id <> source_id);
    UPDATE family.job j SET state = 'cancelled', cancelled_at = clock_timestamp(),
        lease_token = NULL, lease_until = NULL
        WHERE family_id = f AND state IN ('queued','running')
        AND EXISTS (SELECT FROM family.job_source s WHERE s.family_id = f
                    AND s.job = j.id AND s.record = ANY(affected));
END;
$$;
GRANT EXECUTE ON FUNCTION family.invalidate(uuid,uuid,boolean) TO app_runtime;

CREATE FUNCTION family.track_version() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    prior jsonb;
    deadline timestamptz;
BEGIN
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.version <> 1 AND TG_TABLE_NAME NOT IN ('consent','derived_label') THEN
            RAISE check_violation USING CONSTRAINT = 'initial_version';
        END IF;
        INSERT INTO family.record(family_id,id,kind,current_version,rebuild_required)
            VALUES (NEW.family_id,NEW.id,TG_TABLE_NAME,NEW.version,false);
    ELSE
        -- Retention erasure never creates another copy of expired data.
        IF current_user = 'worker_runtime' THEN RETURN NULL; END IF;
        IF TG_TABLE_NAME = 'consent' THEN
            IF OLD.superseded_at IS NOT NULL OR NEW.superseded_at IS NULL THEN
                RAISE check_violation USING CONSTRAINT = 'consent_supersede';
            END IF;
            PERFORM family.invalidate(NEW.family_id,NEW.id,false);
            RETURN NULL;
        END IF;
        IF NEW.version <> OLD.version + 1 THEN
            RAISE check_violation USING CONSTRAINT = 'version_step';
        END IF;
        UPDATE family.record SET current_version = NEW.version
            WHERE family_id = NEW.family_id AND id = NEW.id
              AND kind = TG_TABLE_NAME AND current_version = OLD.version;
        IF NOT FOUND THEN RAISE check_violation USING CONSTRAINT = 'stale_version'; END IF;
        prior := to_jsonb(OLD) - ARRAY['family_id','id','version','text','text_hash',
                                      'span_start','span_end','value_code'];
        deadline := nullif(current_setting('app.revision_expires_at',true),'')::timestamptz;
        IF TG_TABLE_NAME = 'answered_question' THEN
            IF deadline IS NULL THEN
                RAISE check_violation USING CONSTRAINT = 'revision_deadline';
            END IF;
            deadline := least(deadline,OLD.valid_until);
        END IF;
        INSERT INTO family.revision(family_id,record,version,prior_values,expires_at)
            VALUES (OLD.family_id,OLD.id,OLD.version,prior,deadline);
        PERFORM family.invalidate(OLD.family_id,OLD.id,false);
    END IF;
    INSERT INTO family.record_version(family_id,record,version,changed_at)
        VALUES (NEW.family_id,NEW.id,NEW.version,clock_timestamp());
    RETURN NULL;
END;
$$;
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.child
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.household_fact
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.consent
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.conversation
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.incident
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.moment
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.derived_label
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.reply
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.plan
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.goal
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.checkin
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.goal_observation
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.answered_question
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE FUNCTION family.verify_source() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM family.record r WHERE r.family_id = NEW.family_id
                  AND r.id = NEW.source AND r.current_version = NEW.source_version AND NOT r.rebuild_required)
       OR EXISTS (SELECT FROM ops.tombstone WHERE family_id = NEW.family_id AND record_id = NEW.source)
       OR NOT EXISTS (SELECT FROM family.record WHERE family_id = NEW.family_id
                      AND id = NEW.derived AND kind IN ('moment','derived_label','reply',
                                                        'goal_observation','answered_question')) THEN
        RAISE check_violation USING CONSTRAINT = 'dependency_source';
    END IF;
    IF EXISTS (
        WITH RECURSIVE ancestors(id) AS (
            SELECT NEW.source
            UNION
            SELECT d.source FROM ancestors a JOIN family.dependency d
                ON d.family_id = NEW.family_id AND d.derived = a.id
        )
        SELECT FROM ancestors WHERE id = NEW.derived
    ) THEN RAISE check_violation USING CONSTRAINT = 'dependency_cycle'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER verify_source BEFORE INSERT ON family.dependency
    FOR EACH ROW EXECUTE FUNCTION family.verify_source();
CREATE FUNCTION family.require_source() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    required_source uuid;
BEGIN
    IF NOT EXISTS (SELECT FROM family.record WHERE family_id = NEW.family_id AND id = NEW.id) THEN
        RETURN NULL;
    END IF;
    CASE TG_TABLE_NAME
        WHEN 'derived_label' THEN required_source := NEW.moment;
        WHEN 'answered_question' THEN required_source := NEW.source_message;
        WHEN 'goal_observation' THEN required_source := NEW.source_checkin;
        ELSE required_source := NEW.message;
    END CASE;
    IF NOT EXISTS (SELECT FROM family.dependency d
          WHERE d.family_id = NEW.family_id AND d.derived = NEW.id AND d.source = required_source) THEN
        RAISE check_violation USING CONSTRAINT = 'derived_source';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.moment
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.derived_label
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.answered_question
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.goal_observation
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.reply
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE FUNCTION family.unlink_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    f uuid := OLD.family_id;
    target uuid := OLD.derived;
    k text;
BEGIN
    -- The one named exception: a whole-family purge cascade, which is not an
    -- application correction. Its BEFORE checks run as the owner (migrator);
    -- this AFTER check runs as the purging identity once the root row is gone.
    IF current_user = 'migrator' THEN RETURN NULL; END IF;
    IF current_user <> 'app_runtime' THEN
        IF NOT EXISTS (SELECT FROM family.family WHERE family_id = f) THEN RETURN NULL; END IF;
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    SELECT kind INTO k FROM family.record WHERE family_id = f AND id = target FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    PERFORM family.invalidate(f,target,true);
    IF EXISTS (SELECT FROM family.dependency WHERE family_id = f AND derived = target) THEN
        RETURN NULL;
    END IF;
    IF k NOT IN ('derived_label','reply','goal_observation','answered_question','moment') THEN
        RAISE check_violation USING CONSTRAINT = 'unlink_kind';
    END IF;
    IF k = 'reply' THEN
        UPDATE family.goal SET source_reply = NULL, version = version + 1
            WHERE family_id = f AND source_reply = target;
        UPDATE family.plan SET source_reply = NULL, version = version + 1
            WHERE family_id = f AND source_reply = target;
    END IF;
    DELETE FROM family.job_source WHERE family_id = f AND record = target;
    DELETE FROM family.dependency WHERE family_id = f AND source = target;
    EXECUTE format('DELETE FROM family.%I WHERE family_id = $1 AND id = $2',k) USING f,target;
    DELETE FROM family.record WHERE family_id = f AND id = target;
    RETURN NULL;
END;
$$;
CREATE TRIGGER unlink_evidence AFTER DELETE ON family.dependency
    FOR EACH ROW EXECUTE FUNCTION family.unlink_evidence();
CREATE FUNCTION family.moment_detail() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    f uuid := coalesce(NEW.family_id,OLD.family_id);
    parent_id uuid := coalesce(NEW.moment,OLD.moment);
BEGIN
    -- Worker expiry and owner-run cascades change no detail the parent gave.
    IF current_user = 'worker_runtime' OR (current_user = 'migrator' AND TG_OP = 'DELETE') THEN
        RETURN NULL;
    END IF;
    IF current_user <> 'app_runtime' THEN
        -- Whole-family purge cascade, as in unlink_evidence.
        IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT FROM family.family WHERE family_id = f) THEN
            RETURN NULL;
        END IF;
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    -- Savepoints are unsupported here: xmin is the top-level transaction's.
    IF TG_OP = 'INSERT' AND EXISTS (
        SELECT FROM family.moment m WHERE m.family_id = f AND m.id = parent_id
          AND m.xmin = pg_current_xact_id()::xid AND m.version = 1
    ) THEN RETURN NULL; END IF;
    UPDATE family.moment SET version = version + 1 WHERE family_id = f AND id = parent_id;
    RETURN NULL;
END;
$$;
CREATE TRIGGER moment_detail AFTER INSERT OR UPDATE OR DELETE ON family.moment_participant
    FOR EACH ROW EXECUTE FUNCTION family.moment_detail();
CREATE TRIGGER moment_detail AFTER INSERT OR UPDATE OR DELETE ON family.extracted_field
    FOR EACH ROW EXECUTE FUNCTION family.moment_detail();
CREATE FUNCTION family.admission() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM family.conversation WHERE family_id = NEW.family_id
            AND id = NEW.conversation AND closed_at IS NULL FOR SHARE) THEN
        RAISE check_violation USING CONSTRAINT = 'conversation_closed';
    END IF;
    IF NOT EXISTS (SELECT FROM family.consent WHERE family_id = NEW.family_id
            AND id = NEW.consent AND storage_on AND superseded_at IS NULL FOR SHARE) THEN
        RAISE check_violation USING CONSTRAINT = 'consent_inactive';
    END IF;
    IF EXISTS (SELECT FROM ops.tombstone WHERE family_id = NEW.family_id
            AND (record_id = NEW.id OR client_message_id = NEW.client_message_id)) THEN
        RAISE check_violation USING CONSTRAINT = 'message_tombstoned';
    END IF;
    IF NEW.text IS NULL THEN
        RAISE check_violation USING CONSTRAINT = 'message_text_required';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER admission BEFORE INSERT ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.admission();
CREATE FUNCTION family.field_span() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF NEW.state = 'sourced' AND current_user = 'app_runtime' THEN
        IF NOT EXISTS (
            SELECT FROM family.message m WHERE m.family_id = NEW.family_id AND m.id = NEW.message
                AND char_length(m.text) >= NEW.span_end FOR SHARE
        ) THEN RAISE check_violation USING CONSTRAINT = 'span_source'; END IF;
    END IF;
    IF NEW.state = 'expired' AND current_user <> 'worker_runtime' THEN
        RAISE check_violation USING CONSTRAINT = 'field_expiry';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER field_span BEFORE INSERT OR UPDATE ON family.extracted_field
    FOR EACH ROW EXECUTE FUNCTION family.field_span();
CREATE FUNCTION family.answer_scope() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF current_user = 'app_runtime' AND (OLD.invalidated_at IS NOT NULL OR
            NEW.invalidated_at IS NULL OR NEW.reason_code = 'expired') THEN
            RAISE check_violation USING CONSTRAINT = 'answer_update';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.invalidated_at IS NOT NULL OR NEW.answered_at > NEW.valid_until OR NOT EXISTS (
        SELECT FROM family.message m JOIN family.incident i
            ON (i.family_id,i.conversation) = (m.family_id,m.conversation)
        JOIN family.conversation c ON (c.family_id,c.id) = (m.family_id,m.conversation)
        WHERE m.family_id = NEW.family_id AND m.id = NEW.source_message AND i.id = NEW.incident
          AND m.version = NEW.source_version AND m.expires_at = NEW.valid_until
          AND i.closed_at IS NULL AND c.closed_at IS NULL AND m.text IS NOT NULL
          AND (NEW.span_end IS NULL OR NEW.span_end <= char_length(m.text))
          AND (NOT NEW.prompted OR EXISTS (
              SELECT FROM family.prompt p WHERE p.family_id = m.family_id AND p.id = NEW.prompt
                  AND p.kind = 'clarification' AND p.conversation = m.conversation))
        FOR SHARE OF m,i,c
    ) THEN RAISE check_violation USING CONSTRAINT = 'answer_scope'; END IF;
    IF NEW.value_code <> 'declined' AND NOT EXISTS (
        SELECT FROM content.question_option WHERE question_version = NEW.question_version
            AND option_code = NEW.value_code
    ) THEN RAISE check_violation USING CONSTRAINT = 'answer_option'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER answer_scope BEFORE INSERT OR UPDATE ON family.answered_question
    FOR EACH ROW EXECUTE FUNCTION family.answer_scope();
CREATE FUNCTION family.context_version() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM family.record WHERE family_id = NEW.family_id
        AND id = NEW.record AND current_version = NEW.version AND NOT rebuild_required FOR SHARE)
    THEN RAISE check_violation USING CONSTRAINT = 'context_version'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER context_version BEFORE INSERT ON family.reply_context
    FOR EACH ROW EXECUTE FUNCTION family.context_version();
-- DR-11. The job row locks the lease. An effect must be inserted while
-- running and the job must finish in this transaction. Terminal rows cannot
-- return to running, so a previous transaction's effect can never authorize DML.
CREATE FUNCTION family.job_transition() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF current_user <> 'app_runtime' THEN
            RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
        END IF;
        IF NEW.state <> 'queued' OR NEW.attempts <> 0 THEN
            RAISE check_violation USING CONSTRAINT = 'job_insert';
        END IF;
        RETURN NEW;
    END IF;
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF OLD.state NOT IN ('queued','running') THEN
        RAISE check_violation USING CONSTRAINT = 'job_terminal';
    END IF;
    IF current_user = 'app_runtime' THEN
        IF NEW.state <> 'cancelled' THEN RAISE check_violation USING CONSTRAINT = 'job_app_cancel'; END IF;
    ELSIF NEW.state = 'running' THEN
        IF (OLD.state = 'running' AND OLD.lease_until > clock_timestamp())
           OR NEW.lease_until <= clock_timestamp() OR NEW.attempts <> OLD.attempts + 1
           OR OLD.attempts > OLD.retry_limit OR NEW.lease_token = OLD.lease_token
           OR EXISTS (SELECT FROM family.job_effect WHERE family_id = OLD.family_id AND job = OLD.id)
        THEN RAISE check_violation USING CONSTRAINT = 'job_claim'; END IF;
    ELSE
        IF OLD.state <> 'running' OR NEW.state NOT IN ('queued','failed','done')
           OR NEW.attempts <> OLD.attempts
           OR OLD.lease_token IS DISTINCT FROM nullif(current_setting('app.lease_token',true),'')::uuid
           OR OLD.id IS DISTINCT FROM nullif(current_setting('app.job_id',true),'')::uuid
           OR OLD.lease_until <= clock_timestamp()
           OR (NEW.state = 'queued' AND NEW.attempts > OLD.retry_limit)
           OR (NEW.state = 'done') <> EXISTS (
                SELECT FROM family.job_effect WHERE family_id = OLD.family_id AND job = OLD.id)
        THEN RAISE check_violation USING CONSTRAINT = 'job_finish'; END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER job_transition BEFORE INSERT OR UPDATE ON family.job
    FOR EACH ROW EXECUTE FUNCTION family.job_transition();
CREATE FUNCTION family.job_source_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    status text;
BEGIN
    -- Owner-run cascade on a purge: the named exception.
    IF current_user = 'migrator' AND TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    SELECT state INTO status FROM family.job WHERE family_id = coalesce(NEW.family_id,OLD.family_id)
        AND id = coalesce(NEW.job,OLD.job) FOR UPDATE;
    IF TG_OP = 'DELETE' THEN
        IF status IS NULL OR status NOT IN ('cancelled','done') THEN
            RAISE check_violation USING CONSTRAINT = 'job_source_delete';
        END IF;
        RETURN OLD;
    END IF;
    IF status IS DISTINCT FROM 'queued' OR NOT EXISTS (SELECT FROM family.record
        WHERE family_id = NEW.family_id AND id = NEW.record AND current_version = NEW.version
        AND NOT rebuild_required) THEN RAISE check_violation USING CONSTRAINT = 'job_source_insert'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER job_source_guard BEFORE INSERT OR DELETE ON family.job_source
    FOR EACH ROW EXECUTE FUNCTION family.job_source_guard();
CREATE FUNCTION family.verify_effect() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.state <> 'done' THEN RETURN NULL; END IF;
    IF OLD.lease_until <= clock_timestamp() THEN
        RAISE check_violation USING CONSTRAINT = 'effect_lease';
    END IF;
    IF NOT EXISTS (SELECT FROM family.job_effect WHERE family_id = NEW.family_id AND job = NEW.id)
        OR NOT EXISTS (SELECT FROM family.job_source WHERE family_id = NEW.family_id AND job = NEW.id)
    THEN RAISE check_violation USING CONSTRAINT = 'effect_missing'; END IF;
    -- A source may go stale without cancelling the job, for example a tombstone.
    IF EXISTS (
        SELECT FROM family.job_source s LEFT JOIN family.record r
            ON (r.family_id,r.id,r.current_version) = (s.family_id,s.record,s.version)
        WHERE s.family_id = NEW.family_id AND s.job = NEW.id AND
            (r.id IS NULL OR r.rebuild_required OR EXISTS (
                SELECT FROM ops.tombstone t WHERE t.family_id = s.family_id AND t.record_id = s.record))
    ) THEN RAISE check_violation USING CONSTRAINT = 'effect_source'; END IF;
    IF EXISTS (SELECT FROM ops.tombstone WHERE family_id = NEW.family_id
               AND record_id IN (NEW.family_id,NEW.id))
    THEN RAISE check_violation USING CONSTRAINT = 'effect_tombstone'; END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER verify_effect AFTER UPDATE ON family.job
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.verify_effect();
CREATE FUNCTION family.effect_done() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM family.job WHERE family_id = NEW.family_id AND id = NEW.job
                   AND state = 'done') THEN RAISE check_violation USING CONSTRAINT = 'effect_done'; END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER effect_done AFTER INSERT ON family.job_effect
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.effect_done();
CREATE FUNCTION family.worker_write() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    f uuid := coalesce(NEW.family_id,OLD.family_id);
    bound_job uuid;
    token uuid;
    work text;
    status text;
    held uuid;
    held_until timestamptz;
    target uuid;
    pinned bigint;
BEGIN
    -- The application's own writes and owner-run delete cascades carry no
    -- job binding. Every other identity is refused (fail closed).
    IF current_user = 'app_runtime' OR (current_user = 'migrator' AND TG_OP = 'DELETE') THEN
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF current_user <> 'worker_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    bound_job := nullif(current_setting('app.job_id',true),'')::uuid;
    token := nullif(current_setting('app.lease_token',true),'')::uuid;
    SELECT kind, state, lease_token, lease_until INTO work, status, held, held_until
        FROM family.job WHERE family_id = f AND id = bound_job FOR UPDATE;
    IF NOT FOUND THEN RAISE check_violation USING CONSTRAINT = 'worker_lease'; END IF;
    IF status = 'cancelled' THEN RAISE check_violation USING CONSTRAINT = 'job_cancelled'; END IF;
    IF status <> 'running' OR held IS DISTINCT FROM token OR held_until <= clock_timestamp() THEN
        RAISE check_violation USING CONSTRAINT = 'worker_lease';
    END IF;
    IF TG_TABLE_NAME = 'job_effect' THEN
        IF NEW.job IS DISTINCT FROM bound_job THEN
            RAISE check_violation USING CONSTRAINT = 'worker_effect';
        END IF;
        RETURN NEW;
    END IF;
    IF NOT EXISTS (SELECT FROM family.job_effect WHERE family_id = f AND job = bound_job)
    THEN RAISE check_violation USING CONSTRAINT = 'worker_effect'; END IF;

    IF work = 'rebuild' THEN
        CASE TG_TABLE_NAME
            WHEN 'derived_label' THEN
                IF NEW.parent_override THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                target := NEW.moment;
            WHEN 'dependency' THEN
                -- Savepoints are unsupported here: xmin is the top-level transaction's.
                IF NOT EXISTS (SELECT FROM family.record r
                    WHERE r.family_id = f AND r.id = NEW.derived AND r.kind = 'derived_label'
                      AND r.xmin = pg_current_xact_id()::xid)
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                target := NEW.source;
                pinned := NEW.source_version;
            WHEN 'record','record_version' THEN
                -- Only track_version can create these rows, from the checked label.
                IF pg_trigger_depth() < 2 THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                RETURN NEW;
            ELSE RAISE check_violation USING CONSTRAINT = 'worker_kind';
        END CASE;
    ELSIF work = 'expiry' THEN
        CASE TG_TABLE_NAME
            WHEN 'message' THEN
                IF NEW.text IS NOT NULL OR NEW.text_hash IS NOT NULL OR OLD.expires_at > now()
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                target := OLD.id;
            WHEN 'extracted_field' THEN
                IF NEW.state IS DISTINCT FROM 'expired' OR OLD.state NOT IN ('sourced','expired')
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                target := OLD.message;
            WHEN 'reply_block' THEN
                IF NEW.wording IS NOT NULL THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                -- Reply wording shares its message's raw-text retention, so the
                -- message's expiry clears it whatever the reply's own deadline.
                SELECT r.message INTO target FROM family.reply r JOIN family.message m
                    ON (m.family_id,m.id) = (r.family_id,r.message)
                    WHERE r.family_id = f AND r.id = OLD.reply
                      AND (r.expires_at <= now() OR m.expires_at <= now());
            WHEN 'answered_question' THEN
                IF NEW.value_code IS NOT NULL OR NEW.span_start IS NOT NULL OR NEW.span_end IS NOT NULL
                   OR OLD.valid_until > now()
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                IF OLD.invalidated_at IS NULL THEN
                    IF NEW.reason_code IS DISTINCT FROM 'expired' OR NEW.invalidated_at IS NULL
                       OR NEW.invalidated_at < OLD.valid_until
                    THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                -- An answer that already ended keeps why and when it ended.
                ELSIF (NEW.invalidated_at,NEW.reason_code) IS DISTINCT FROM (OLD.invalidated_at,OLD.reason_code)
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target';
                END IF;
                target := OLD.source_message;
            WHEN 'revision' THEN
                IF OLD.expires_at > now() THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                target := OLD.record;
            ELSE RAISE check_violation USING CONSTRAINT = 'worker_kind';
        END CASE;
        IF TG_TABLE_NAME NOT IN ('revision','reply_block') AND NOT EXISTS (
            SELECT FROM family.message WHERE family_id = f AND id = target AND expires_at <= now()
        ) THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
    ELSE RAISE check_violation USING CONSTRAINT = 'worker_kind';
    END IF;
    IF NOT EXISTS (SELECT FROM family.job_source WHERE family_id = f AND job = bound_job
                   AND record = target AND (pinned IS NULL OR version = pinned))
    THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER worker_write BEFORE INSERT ON family.job_effect
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE INSERT ON family.derived_label
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE INSERT ON family.record
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE INSERT ON family.record_version
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE INSERT ON family.dependency
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE UPDATE ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE UPDATE ON family.extracted_field
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE UPDATE ON family.reply_block
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE UPDATE ON family.answered_question
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
CREATE TRIGGER worker_write BEFORE DELETE ON family.revision
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();
-- T13 must approve a provider-operation binding. Neither a rebuild nor
-- expiry lease can advance the provider ledger.
CREATE TRIGGER worker_write BEFORE UPDATE ON ops.deletion_request
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();

-- D08 and DR-17.
CREATE FUNCTION family.plan_origin() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.source_reply IS NULL OR NOT EXISTS (
        SELECT FROM family.reply_card rc WHERE rc.family_id = NEW.family_id
        AND rc.reply = NEW.source_reply AND rc.card_version = NEW.owning_card_version
    ) OR EXISTS (
        SELECT card_version FROM family.reply_card WHERE family_id = NEW.family_id AND reply = NEW.source_reply
        EXCEPT
        SELECT card_version FROM family.plan_card WHERE family_id = NEW.family_id AND plan = NEW.id
    ) THEN RAISE check_violation USING CONSTRAINT = 'plan_origin'; END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER plan_origin AFTER INSERT ON family.plan
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.plan_origin();
CREATE FUNCTION family.goal_criteria() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.criteria_version <> 1 THEN RAISE check_violation USING CONSTRAINT = 'goal_criteria'; END IF;
    ELSIF (OLD.criteria_text,OLD.behaviour_text,OLD.counting_mode,OLD.opportunity_slots,OLD.help_relevant)
        IS DISTINCT FROM
        (NEW.criteria_text,NEW.behaviour_text,NEW.counting_mode,NEW.opportunity_slots,NEW.help_relevant) THEN
        IF NEW.criteria_version <> OLD.criteria_version + 1 THEN
            RAISE check_violation USING CONSTRAINT = 'goal_criteria';
        END IF;
    ELSIF NEW.criteria_version <> OLD.criteria_version THEN
        RAISE check_violation USING CONSTRAINT = 'goal_criteria';
    END IF;
    IF cardinality(NEW.opportunity_slots) <> (SELECT count(DISTINCT n) FROM unnest(NEW.opportunity_slots) n)
    THEN RAISE check_violation USING CONSTRAINT = 'goal_slots'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER goal_criteria BEFORE INSERT OR UPDATE ON family.goal
    FOR EACH ROW EXECUTE FUNCTION family.goal_criteria();
CREATE FUNCTION family.observation_slot() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM family.checkin c JOIN family.plan p ON (p.family_id,p.id) = (c.family_id,c.plan)
        JOIN family.goal g ON (g.family_id,g.id,g.child) = (p.family_id,p.goal,p.child)
        WHERE c.family_id = NEW.family_id AND c.id = NEW.source_checkin
          AND g.id = NEW.goal AND g.criteria_version = NEW.criteria_version
          AND NEW.slot = ANY(g.opportunity_slots) AND (NEW.help_level IS NULL OR g.help_relevant)
        FOR SHARE OF g,p,c
    ) THEN RAISE check_violation USING CONSTRAINT = 'observation_slot'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER observation_slot BEFORE INSERT ON family.goal_observation
    FOR EACH ROW EXECUTE FUNCTION family.observation_slot();
CREATE FUNCTION family.prompt_origin() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.reply IS NOT NULL AND NOT EXISTS (
        SELECT FROM family.reply r JOIN family.message m ON (r.family_id,r.message) = (m.family_id,m.id)
        WHERE r.family_id = NEW.family_id AND r.id = NEW.reply AND m.conversation = NEW.conversation
    ) THEN RAISE check_violation USING CONSTRAINT = 'prompt_origin'; END IF;
    IF NEW.plan IS NOT NULL AND NOT EXISTS (SELECT FROM family.plan WHERE family_id = NEW.family_id
        AND id = NEW.plan AND (NEW.child IS NULL OR child = NEW.child)) THEN
        RAISE check_violation USING CONSTRAINT = 'prompt_origin';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER prompt_origin BEFORE INSERT ON family.prompt
    FOR EACH ROW EXECUTE FUNCTION family.prompt_origin();
-- DR-14/22. Check target sets in the final state, not on arrival order.
CREATE FUNCTION family.safety_links() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    f uuid := NEW.family_id;
BEGIN
    IF EXISTS (
        SELECT FROM family.safety_event e WHERE e.family_id = f AND e.kind <> 'concern'
        AND NOT EXISTS (SELECT FROM family.event_target t
                        WHERE t.family_id = f AND t.resolution_event = e.id)
    ) OR EXISTS (
        SELECT FROM family.event_target t
        JOIN family.safety_event r ON (r.family_id,r.id) = (t.family_id,t.resolution_event)
        JOIN family.safety_event e ON (e.family_id,e.id) = (t.family_id,t.concern_event)
        WHERE t.family_id = f AND (r.kind = 'concern' OR e.kind <> 'concern'
                                  OR r.conversation IS DISTINCT FROM e.conversation)
    ) OR EXISTS (
        SELECT FROM family.safety_trigger t JOIN family.safety_event e
          ON (e.family_id,e.id) = (t.family_id,t.event)
        WHERE t.family_id = f AND e.kind <> 'concern'
    ) OR EXISTS (
        SELECT FROM family.safety_context c WHERE c.family_id = f AND c.prompt IS NOT NULL
            AND NOT EXISTS (SELECT FROM family.prompt p JOIN family.question_target q
                            ON (p.family_id,p.id) = (q.family_id,q.prompt)
                            WHERE p.family_id = f AND p.id = c.prompt
                              AND p.kind = 'safety' AND p.outcome = 'open')
    ) THEN RAISE check_violation USING CONSTRAINT = 'safety_links'; END IF;
    IF TG_TABLE_NAME = 'question_target' THEN
        IF NOT EXISTS (
            SELECT FROM family.safety_trigger t JOIN family.safety_context c
              ON (c.family_id,c.conversation) = (t.family_id,t.conversation)
            WHERE t.family_id = f AND t.event = NEW.concern_event AND t.trigger_code = NEW.trigger_code
              AND c.prompt = NEW.prompt AND t.unresolved
        ) THEN RAISE check_violation USING CONSTRAINT = 'safety_question_target'; END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.safety_event
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.safety_context
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.safety_trigger
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.question_target
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.event_target
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE CONSTRAINT TRIGGER safety_links AFTER INSERT OR UPDATE ON family.prompt
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.safety_links();
CREATE FUNCTION family.safety_version() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.safety_state_version <> OLD.safety_state_version + 1 THEN
        RAISE check_violation USING CONSTRAINT = 'safety_version';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER safety_version BEFORE UPDATE ON family.safety_context
    FOR EACH ROW EXECUTE FUNCTION family.safety_version();
-- DR-24. The application cannot specify an exclusion's opaque ID.
CREATE FUNCTION ops.report_history() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    k uuid;
BEGIN
    IF TG_TABLE_NAME = 'adverse_report' THEN k := NEW.id;
    ELSE k := NEW.report;
    END IF;
    IF NOT EXISTS (
        SELECT FROM ops.adverse_report a WHERE a.id = k
        AND a.severity = (SELECT h.severity FROM ops.severity_history h
                          WHERE h.report = k ORDER BY h.sequence DESC LIMIT 1)
    ) THEN RAISE check_violation USING CONSTRAINT = 'report_history'; END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER report_history AFTER INSERT OR UPDATE ON ops.adverse_report
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ops.report_history();
CREATE CONSTRAINT TRIGGER report_history AFTER INSERT OR UPDATE ON ops.severity_history
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ops.report_history();
CREATE FUNCTION ops.next_severity() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    -- D27 is not approved: the application records only the parent's own amendments.
    IF NEW.actor_kind <> 'parent' THEN
        RAISE check_violation USING CONSTRAINT = 'severity_actor';
    END IF;
    IF NOT EXISTS (SELECT FROM ops.adverse_report WHERE id = NEW.report
        AND severity = NEW.severity FOR UPDATE)
       OR NEW.sequence <> (SELECT coalesce(max(sequence),0)+1 FROM ops.severity_history
                            WHERE report = NEW.report)
    THEN RAISE check_violation USING CONSTRAINT = 'severity_sequence'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER next_severity BEFORE INSERT ON ops.severity_history
    FOR EACH ROW EXECUTE FUNCTION ops.next_severity();
-- Expiring a message erases all of its quotations in the same transaction.
-- The worker can address these rows by key without SELECT on their wording.
CREATE FUNCTION family.expire_words() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.text IS NOT NULL THEN RETURN NULL; END IF;
    IF current_user <> 'worker_runtime' THEN
        RAISE check_violation USING CONSTRAINT = 'expiry_worker_only';
    END IF;
    UPDATE family.extracted_field SET state = 'expired', span_start = NULL, span_end = NULL
        WHERE family_id = NEW.family_id AND message = NEW.id AND span_start IS NOT NULL;
    UPDATE family.reply_block SET wording = NULL WHERE family_id = NEW.family_id AND reply IN (
        SELECT id FROM family.reply WHERE family_id = NEW.family_id AND message = NEW.id
    );
    -- Answers that already ended keep why and when; only their values go.
    UPDATE family.answered_question SET value_code = NULL, span_start = NULL, span_end = NULL
        WHERE family_id = NEW.family_id AND source_message = NEW.id AND invalidated_at IS NOT NULL;
    UPDATE family.answered_question SET value_code = NULL, span_start = NULL, span_end = NULL,
        invalidated_at = valid_until, reason_code = 'expired'
        WHERE family_id = NEW.family_id AND source_message = NEW.id AND invalidated_at IS NULL;
    RETURN NULL;
END;
$$;
CREATE TRIGGER expire_words AFTER UPDATE OF text ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.expire_words();
-- Expired words cannot be put back, by any caller.
CREATE FUNCTION family.message_words() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF OLD.text IS NULL AND (NEW.text IS NOT NULL OR NEW.text_hash IS NOT NULL) THEN
        RAISE check_violation USING CONSTRAINT = 'message_text_expired';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER message_words BEFORE UPDATE ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.message_words();
-- Only the deletion path completes a request. The application starts one.
CREATE FUNCTION ops.deletion_start() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.state <> 'pending' OR NEW.provider_step <> 'queued' OR NEW.completed_at IS NOT NULL THEN
        RAISE check_violation USING CONSTRAINT = 'deletion_request_initial';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER deletion_start BEFORE INSERT ON ops.deletion_request
    FOR EACH ROW EXECUTE FUNCTION ops.deletion_start();
-- D-A. Each report's expiry comes from the retention setting in force when it
-- is created. The period is never a constant here. Missing setting: refused.
CREATE FUNCTION ops.report_expiry() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    limited boolean;
    period integer;
BEGIN
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    SELECT s.enabled, s.retention_days INTO limited, period FROM content.setting_change s
        WHERE s.setting = 'adverse_report_retention' ORDER BY s.sequence DESC LIMIT 1;
    IF limited IS NULL OR (limited AND period IS NULL) THEN
        RAISE check_violation USING CONSTRAINT = 'retention_setting';
    END IF;
    NEW.expires_at := CASE WHEN limited THEN transaction_timestamp() + make_interval(days => period) END;
    RETURN NEW;
END;
$$;
CREATE TRIGGER report_expiry BEFORE INSERT ON ops.adverse_report
    FOR EACH ROW EXECUTE FUNCTION ops.report_expiry();
-- D-B. A family cites only approved or published card versions and approved
-- question versions, unless staff allow drafts globally or for that item.
-- Fail closed: a missing switch or exception means blocked.
CREATE FUNCTION family.citation_gate() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    cited_card uuid;
    cited_question uuid;
    drafts_on boolean;
BEGIN
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    CASE TG_TABLE_NAME
        WHEN 'plan' THEN cited_card := NEW.owning_card_version;
        WHEN 'prompt' THEN cited_question := NEW.question_version;
        ELSE cited_card := NEW.card_version;
    END CASE;
    IF cited_card IS NULL AND cited_question IS NULL THEN RETURN NEW; END IF;
    -- The switch and an exception open only versions not yet approved (draft
    -- or in review; an unapproved question asset). Withdrawn stays blocked.
    drafts_on := coalesce((SELECT s.enabled FROM content.setting_change s WHERE s.setting = 'draft_citation'
                  ORDER BY s.sequence DESC LIMIT 1), false);
    IF cited_card IS NOT NULL THEN
        IF EXISTS (SELECT FROM content.card_version v WHERE v.id = cited_card
                   AND (v.lifecycle IN ('approved','published')
                        OR (v.lifecycle IN ('draft','in_review') AND (drafts_on
                            OR coalesce((SELECT e.allowed FROM content.preview_exception e
                                         WHERE e.card_version = cited_card
                                         ORDER BY e.sequence DESC LIMIT 1), false)))))
        THEN RETURN NEW; END IF;
    ELSIF EXISTS (SELECT FROM content.question_version q JOIN content.asset a ON a.id = q.asset
                  WHERE q.id = cited_question
                    AND (a.approval_state = 'approved'
                         OR (a.approval_state = 'unapproved' AND (drafts_on
                             OR coalesce((SELECT e.allowed FROM content.preview_exception e
                                          WHERE e.question_version = cited_question
                                          ORDER BY e.sequence DESC LIMIT 1), false)))))
    THEN RETURN NEW;
    END IF;
    RAISE check_violation USING CONSTRAINT = 'draft_citation';
END;
$$;
CREATE TRIGGER citation_gate BEFORE INSERT ON family.reply_card
    FOR EACH ROW EXECUTE FUNCTION family.citation_gate();
CREATE TRIGGER citation_gate BEFORE INSERT ON family.plan_card
    FOR EACH ROW EXECUTE FUNCTION family.citation_gate();
CREATE TRIGGER citation_gate BEFORE INSERT ON family.plan
    FOR EACH ROW EXECUTE FUNCTION family.citation_gate();
CREATE TRIGGER citation_gate BEFORE INSERT ON family.prompt
    FOR EACH ROW EXECUTE FUNCTION family.citation_gate();
-- D-A and D-B. Settings and exceptions are an append-only staff log: who is
-- required, when is stamped here, each change follows the latest in sequence.
CREATE FUNCTION content.setting_log() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    expected bigint;
BEGIN
    IF current_user <> 'staff_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF NEW.changed_by IS NULL THEN
        RAISE check_violation USING CONSTRAINT = 'setting_actor';
    END IF;
    NEW.changed_at := statement_timestamp();
    IF TG_TABLE_NAME = 'preview_exception' THEN
        NEW.item_asset := coalesce(
            (SELECT v.asset FROM content.card_version v WHERE v.id = NEW.card_version),
            (SELECT q.asset FROM content.question_version q WHERE q.id = NEW.question_version));
    END IF;
    IF TG_TABLE_NAME = 'setting_change' THEN
        SELECT coalesce(max(c.sequence),0)+1 INTO expected FROM content.setting_change c
            WHERE c.setting = NEW.setting;
    ELSE
        SELECT coalesce(max(e.sequence),0)+1 INTO expected FROM content.preview_exception e
            WHERE e.card_version IS NOT DISTINCT FROM NEW.card_version
              AND e.question_version IS NOT DISTINCT FROM NEW.question_version;
    END IF;
    IF NEW.sequence IS DISTINCT FROM expected THEN
        RAISE check_violation USING CONSTRAINT = 'setting_sequence';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER setting_log BEFORE INSERT ON content.setting_change
    FOR EACH ROW EXECUTE FUNCTION content.setting_log();
CREATE TRIGGER setting_log BEFORE INSERT ON content.preview_exception
    FOR EACH ROW EXECUTE FUNCTION content.setting_log();
-- SR-18. Preserve editorial evidence and the permanent placeholder marker.
CREATE FUNCTION content.card_marker() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.permanent_placeholder <> OLD.permanent_placeholder OR
        (OLD.serving_hold AND NOT NEW.serving_hold AND NEW.lifting_reviewer_id IS NULL)
    THEN RAISE check_violation USING CONSTRAINT = 'card_marker'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER card_marker BEFORE UPDATE ON content.card
    FOR EACH ROW EXECUTE FUNCTION content.card_marker();
CREATE FUNCTION content.approval_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF OLD.approval_state <> 'unapproved' AND
       (NEW.approval_state <> 'withdrawn' OR
        (to_jsonb(NEW) - 'approval_state') <> (to_jsonb(OLD) - 'approval_state'))
    THEN RAISE check_violation USING CONSTRAINT = 'approval_evidence'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER approval_evidence BEFORE UPDATE ON content.asset
    FOR EACH ROW EXECUTE FUNCTION content.approval_evidence();
CREATE FUNCTION content.card_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM content.card c JOIN content.asset a ON a.id = NEW.asset
        WHERE c.id = NEW.card AND a.version = NEW.version AND a.kind = 'card'
          AND a.placeholder = c.permanent_placeholder
          AND (NEW.lifecycle NOT IN ('approved','published') OR
              (a.approval_state = 'approved' AND a.approver_staff_id = NEW.reviewer_id
               AND a.review_date = NEW.review_date))
    ) THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
    IF TG_OP = 'UPDATE' AND OLD.lifecycle <> 'draft'
        AND (OLD.general_variant,OLD.permitted_adaptations,OLD.goal_template_asset)
            IS DISTINCT FROM (NEW.general_variant,NEW.permitted_adaptations,NEW.goal_template_asset)
    THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
    IF TG_OP = 'UPDATE' AND OLD.lifecycle IN ('approved','published','withdrawn')
        AND ((OLD.reviewer_id,OLD.review_date) IS DISTINCT FROM (NEW.reviewer_id,NEW.review_date)
            OR NEW.lifecycle IN ('draft','in_review'))
    THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER card_evidence BEFORE INSERT OR UPDATE ON content.card_version
    FOR EACH ROW EXECUTE FUNCTION content.card_evidence();
CREATE FUNCTION content.card_detail() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    parent uuid;
BEGIN
    SELECT card INTO parent FROM content.card_version
        WHERE id = NEW.card_version AND lifecycle = 'draft' FOR SHARE;
    IF NOT FOUND THEN RAISE check_violation USING CONSTRAINT = 'card_detail'; END IF;
    IF TG_TABLE_NAME = 'card_incompatibility' THEN
        IF parent = NEW.other_card THEN RAISE check_violation USING CONSTRAINT = 'card_detail'; END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER card_detail BEFORE INSERT ON content.card_incompatibility
    FOR EACH ROW EXECUTE FUNCTION content.card_detail();
CREATE TRIGGER card_detail BEFORE INSERT ON content.card_claim
    FOR EACH ROW EXECUTE FUNCTION content.card_detail();
CREATE TRIGGER card_detail BEFORE INSERT ON content.card_example
    FOR EACH ROW EXECUTE FUNCTION content.card_detail();
CREATE TRIGGER card_detail BEFORE INSERT ON content.card_condition
    FOR EACH ROW EXECUTE FUNCTION content.card_detail();
CREATE TRIGGER card_detail BEFORE INSERT ON content.card_embedding
    FOR EACH ROW EXECUTE FUNCTION content.card_detail();
CREATE FUNCTION content.transition_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM content.card_version v JOIN content.asset a ON a.id = v.asset
        WHERE v.id = NEW.card_version AND a.hash = NEW.reviewed_hash
    ) THEN RAISE check_violation USING CONSTRAINT = 'transition_evidence'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER transition_evidence BEFORE INSERT ON content.content_transition
    FOR EACH ROW EXECUTE FUNCTION content.transition_evidence();

CREATE FUNCTION family.replacement_origin() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    -- A parent correction replaces the answer it invalidated in this same
    -- transaction. Savepoints are unsupported: xmin is the top-level transaction's.
    IF NOT NEW.prompted AND NOT EXISTS (
        SELECT FROM family.answered_question previous
        WHERE previous.family_id = NEW.family_id AND previous.child = NEW.child
          AND previous.incident = NEW.incident AND previous.fact = NEW.fact
          AND previous.question_version = NEW.question_version
          AND previous.reason_code = 'replaced' AND previous.invalidated_at IS NOT NULL
          AND previous.source_message <> NEW.source_message
          AND previous.xmin = pg_current_xact_id()::xid
    ) THEN RAISE check_violation USING CONSTRAINT = 'answer_replacement'; END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER replacement_origin AFTER INSERT ON family.answered_question
    FOR EACH ROW EXECUTE FUNCTION family.replacement_origin();

-- Editorial drafts stay private. The service may resolve an approved
-- asset or a version already cited within its own scoped history. A recorded
-- prompt is also the provenance needed to validate a historical option.
DO $$
DECLARE target regclass;
BEGIN
    FOR target IN SELECT oid::regclass FROM pg_class
        WHERE relnamespace = 'content'::regnamespace AND relkind = 'r'
    LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY',target);
        EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY',target);
        EXECUTE format('CREATE POLICY editorial ON %s TO staff_runtime
                        USING (true) WITH CHECK (true)',target);
    END LOOP;
END;
$$;

-- D-B. Unapproved asset metadata (never wording) is readable only while
-- staff allow drafts, so the gate can tell a draft from a withdrawn item.
-- Every other content policy requires an approved asset explicitly.
CREATE POLICY approved_asset ON content.asset FOR SELECT TO app_runtime USING (
    approval_state = 'approved'
    OR (approval_state = 'unapproved' AND (coalesce((SELECT s.enabled FROM content.setting_change s WHERE s.setting = 'draft_citation'
                  ORDER BY s.sequence DESC LIMIT 1), false)
        OR coalesce((SELECT e.allowed FROM content.preview_exception e
                     WHERE e.item_asset = asset.id ORDER BY e.sequence DESC LIMIT 1), false)))
);
CREATE POLICY setting_read ON content.setting_change FOR SELECT TO app_runtime USING (true);
CREATE POLICY exception_read ON content.preview_exception FOR SELECT TO app_runtime USING (true);
-- D-B. A draft is visible before approval only while staff allow it.
CREATE POLICY readable_version ON content.card_version FOR SELECT TO app_runtime USING (
    (lifecycle IN ('approved','published') AND EXISTS (
        SELECT FROM content.asset a WHERE a.id = card_version.asset AND a.approval_state = 'approved'))
    OR EXISTS (SELECT FROM family.reply_card r WHERE r.card_version = card_version.id)
    OR EXISTS (SELECT FROM family.plan_card p WHERE p.card_version = card_version.id)
    OR (lifecycle IN ('draft','in_review') AND (coalesce((SELECT s.enabled FROM content.setting_change s WHERE s.setting = 'draft_citation'
                  ORDER BY s.sequence DESC LIMIT 1), false)
        OR coalesce((SELECT e.allowed FROM content.preview_exception e
                     WHERE e.card_version = card_version.id ORDER BY e.sequence DESC LIMIT 1), false)))
);
CREATE POLICY readable_card ON content.card FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.card = card.id)
);
CREATE POLICY readable_question ON content.question_version FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.asset a WHERE a.id = question_version.asset
            AND a.approval_state = 'approved')
    OR EXISTS (SELECT FROM family.prompt p WHERE p.question_version = question_version.id)
    -- Visible only while allowed: see approved_asset.
    OR EXISTS (SELECT FROM content.asset a WHERE a.id = question_version.asset
               AND a.approval_state = 'unapproved')
);
CREATE POLICY readable_option ON content.question_option FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.question_version q WHERE q.id = question_option.question_version)
);
CREATE POLICY readable_version ON content.card_condition FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id = card_condition.card_version)
);
CREATE POLICY readable_version ON content.card_incompatibility FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id = card_incompatibility.card_version)
);
CREATE POLICY readable_version ON content.card_embedding FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id = card_embedding.card_version)
);
CREATE POLICY readable_version ON content.card_claim FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id = card_claim.card_version)
);
CREATE POLICY readable_version ON content.card_example FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id = card_example.card_version)
);
CREATE POLICY approved_asset ON content.rule FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.asset a WHERE a.id = rule.asset AND a.approval_state = 'approved')
);
CREATE POLICY approved_asset ON content.bundle_entry FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.asset a WHERE a.id = bundle_entry.asset AND a.approval_state = 'approved')
);
CREATE POLICY approved_asset ON content.referral_contact FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.asset a WHERE a.id = referral_contact.asset AND a.approval_state = 'approved')
);
