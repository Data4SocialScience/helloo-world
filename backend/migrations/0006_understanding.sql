-- T7, with T9's three items. What the record keeps.
-- Founder, 31 December 2026, the slice 2 page, for building and testing only:
-- "if you say to approve, I approve it. But record these decisions. I will need to
-- review them later." So everything here is additive and can be undone: no stored
-- value is rewritten, and each rule is one trigger, constraint or function.
-- Contract: schema.md, section 0006. Invented data only.

-- 1. The chosen child, a tapped answer without words, and the database's own time.
ALTER TABLE family.message
    ADD COLUMN child uuid,
    ADD COLUMN answers_prompt uuid,
    ADD COLUMN recorded_at timestamptz;
ALTER TABLE family.message
    ADD FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    ADD FOREIGN KEY (family_id, answers_prompt) REFERENCES family.prompt (family_id, id)
        DEFERRABLE INITIALLY DEFERRED;
-- T9's column review: a tap keeps a fingerprint of its question and option, so a
-- retry carrying a different tap can be refused. The foundation's "words and
-- fingerprint together" rule therefore speaks of ordinary messages only.
ALTER TABLE family.message DROP CONSTRAINT message_check;
ALTER TABLE family.message ADD CONSTRAINT message_check CHECK (
    (answers_prompt IS NULL AND (text IS NULL) = (text_hash IS NULL))
    OR (answers_prompt IS NOT NULL AND text IS NULL));
CREATE INDEX ON family.message (family_id, child);
CREATE INDEX ON family.message (family_id, answers_prompt);
-- A tap has no words, so whatever schedules expiry must not select by text.
CREATE INDEX tap_expiry ON family.message (expires_at) WHERE answers_prompt IS NOT NULL;

ALTER TABLE family.prompt
    ADD COLUMN incident uuid,
    ADD COLUMN recorded_at timestamptz;
ALTER TABLE family.prompt
    ADD FOREIGN KEY (family_id, incident) REFERENCES family.incident (family_id, id)
        DEFERRABLE INITIALLY DEFERRED;
CREATE INDEX ON family.prompt (family_id, incident);
ALTER TABLE family.prompt DROP CONSTRAINT prompt_kind_check;
ALTER TABLE family.prompt
    ADD CONSTRAINT prompt_kind_check
        CHECK (kind IN ('clarification', 'safety', 'checkin', 'goal', 'which_child')),
    ADD CONSTRAINT prompt_which_child_check
        CHECK (kind <> 'which_child' OR (child IS NULL AND question_version IS NULL));

CREATE FUNCTION family.stamp_recorded() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    NEW.recorded_at := clock_timestamp();
    RETURN NEW;
END;
$$;
CREATE TRIGGER stamp_recorded BEFORE INSERT ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.stamp_recorded();
CREATE TRIGGER stamp_recorded BEFORE INSERT ON family.prompt
    FOR EACH ROW EXECUTE FUNCTION family.stamp_recorded();

-- A clarification asked in a reply names its incident. Questions already stored are left as
-- they are: a table constraint would stop them being closed.
CREATE FUNCTION family.prompt_incident() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.kind = 'clarification' AND NEW.reply IS NOT NULL AND NEW.incident IS NULL THEN
        RAISE check_violation USING CONSTRAINT = 'prompt_incident_required';
    END IF;
    IF NEW.incident IS NOT NULL AND NOT EXISTS (SELECT FROM family.incident i
            WHERE i.family_id = NEW.family_id AND i.id = NEW.incident
              AND i.conversation = NEW.conversation) THEN
        RAISE check_violation USING CONSTRAINT = 'prompt_incident';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER prompt_incident BEFORE INSERT ON family.prompt
    FOR EACH ROW EXECUTE FUNCTION family.prompt_incident();

-- The two times an answer stands or falls on, defined once. Each takes the
-- cautious side of the application's clock and the database's.
-- Words: never a tap; the safety route's detection counts where it wrote no row.
CREATE FUNCTION family.latest_words_at(target uuid, excluding uuid DEFAULT NULL)
RETURNS timestamptz
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT greatest(
        c.opened_at,
        (SELECT max(greatest(m.received_at, m.recorded_at)) FROM family.message m
            WHERE m.family_id = c.family_id AND m.conversation = c.id
              AND m.answers_prompt IS NULL AND m.id IS DISTINCT FROM excluding),
        (SELECT max(e.detected_at) FROM family.safety_event e
            WHERE e.family_id = c.family_id AND e.conversation = c.id AND e.kind = 'concern'))
    FROM family.conversation c WHERE c.id = target;
$$;
CREATE FUNCTION family.asked_at(target uuid) RETURNS timestamptz
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT least(p.opened_at, p.recorded_at) FROM family.prompt p WHERE p.id = target;
$$;
GRANT EXECUTE ON FUNCTION family.latest_words_at(uuid,uuid), family.asked_at(uuid) TO app_runtime;

-- 2. What the parent mentioned without being asked. Never an answer: a different
-- table, so that a passing remark cannot be read as one.
ALTER TABLE family.record DROP CONSTRAINT record_kind_check;
ALTER TABLE family.record ADD CONSTRAINT record_kind_check
    CHECK (kind IN ('child', 'household_fact', 'consent', 'conversation', 'incident', 'message', 'moment', 'derived_label', 'reply', 'plan', 'goal', 'checkin', 'goal_observation', 'answered_question', 'stated_fact'));
ALTER TABLE ops.tombstone DROP CONSTRAINT tombstone_record_kind_check;
ALTER TABLE ops.tombstone ADD CONSTRAINT tombstone_record_kind_check
    CHECK (record_kind IN ('child', 'household_fact', 'consent', 'conversation', 'incident', 'message', 'moment', 'derived_label', 'reply', 'plan', 'goal', 'checkin', 'goal_observation', 'answered_question', 'family', 'account', 'caregiver', 'job', 'prompt', 'safety_event', 'stated_fact'));

CREATE TABLE family.stated_fact (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    child uuid,
    incident uuid NOT NULL,
    fact uuid,
    fact_revision uuid,
    value_code text,
    concern boolean NOT NULL,
    source text NOT NULL,
    source_message uuid NOT NULL,
    source_version bigint NOT NULL,
    span_start integer,
    span_end integer,
    stated_at timestamptz NOT NULL,
    valid_until timestamptz NOT NULL,
    invalidated_at timestamptz,
    reason_code text,
    version bigint NOT NULL CHECK (version > 0),
    PRIMARY KEY (family_id, id),
    FOREIGN KEY (family_id, child) REFERENCES family.child (family_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, incident) REFERENCES family.incident (family_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_message) REFERENCES family.message (family_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (family_id, source_message, source_version)
        REFERENCES family.record_version (family_id, record, version) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (fact_revision, fact) REFERENCES content.fact_revision (id, fact),
    CONSTRAINT stated_fact_value_check
        CHECK (value_code ~ '^[a-z][a-z0-9_]{0,31}$' AND value_code <> 'declined'),
    CONSTRAINT stated_fact_source_check CHECK (source IN ('parent', 'child', 'someone_else')),
    CONSTRAINT stated_fact_span_check CHECK ((span_start IS NULL) = (span_end IS NULL)
        AND span_start >= 0 AND span_end > span_start),
    CONSTRAINT stated_fact_reason_check CHECK (reason_code IN
        ('replaced', 'expired', 'corrected', 'withdrawn', 'closed', 'revoked', 'deleted')),
    CONSTRAINT stated_fact_ended_check CHECK ((invalidated_at IS NULL) = (reason_code IS NULL)),
    CONSTRAINT stated_fact_topic_check CHECK ((fact IS NULL) = (fact_revision IS NULL)
        AND (invalidated_at IS NOT NULL OR fact IS NOT NULL)),
    -- A live row says something: a concern, or a value quoted from the words.
    CONSTRAINT stated_fact_content_check CHECK (invalidated_at IS NOT NULL OR concern
        OR (value_code IS NOT NULL AND span_start IS NOT NULL)),
    -- Only a concern may wait to learn which child it is about.
    CONSTRAINT stated_fact_child_check
        CHECK (invalidated_at IS NOT NULL OR child IS NOT NULL OR concern),
    CONSTRAINT stated_fact_expired_check CHECK (reason_code IS DISTINCT FROM 'expired'
        OR (fact IS NULL AND value_code IS NULL AND span_start IS NULL
            AND child IS NULL AND NOT concern))
);
CREATE INDEX ON family.stated_fact (family_id, incident);
CREATE INDEX ON family.stated_fact (family_id, child);
CREATE INDEX ON family.stated_fact (family_id, source_message);
CREATE INDEX ON family.stated_fact (family_id, source_message, source_version);
CREATE INDEX ON family.stated_fact (fact_revision, fact);
CREATE INDEX stated_expiry ON family.stated_fact (valid_until);

CREATE FUNCTION family.stated_scope() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    said timestamptz;
BEGIN
    IF current_user NOT IN ('app_runtime','worker_runtime') THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF current_user = 'app_runtime' AND (OLD.invalidated_at IS NOT NULL OR
            NEW.invalidated_at IS NULL OR NEW.reason_code = 'expired') THEN
            RAISE check_violation USING CONSTRAINT = 'stated_update';
        END IF;
        RETURN NEW;
    END IF;
    -- Nothing new is kept once saving is off. The share lock holds the choice still.
    IF NOT EXISTS (SELECT FROM family.consent WHERE family_id = NEW.family_id
            AND superseded_at IS NULL AND storage_on FOR SHARE) THEN
        RAISE check_violation USING CONSTRAINT = 'consent_inactive';
    END IF;
    SELECT coalesce(m.recorded_at, m.received_at) INTO said
        FROM family.message m JOIN family.incident i
            ON (i.family_id,i.conversation) = (m.family_id,m.conversation)
        JOIN family.conversation c ON (c.family_id,c.id) = (m.family_id,m.conversation)
        WHERE m.family_id = NEW.family_id AND m.id = NEW.source_message AND i.id = NEW.incident
          AND m.version = NEW.source_version AND m.expires_at = NEW.valid_until
          AND m.expires_at > clock_timestamp()
          AND i.closed_at IS NULL AND c.closed_at IS NULL AND m.text IS NOT NULL
          AND (NEW.span_end IS NULL OR NEW.span_end <= char_length(m.text))
        FOR SHARE OF m,i,c;
    IF NOT FOUND OR NEW.invalidated_at IS NOT NULL THEN
        RAISE check_violation USING CONSTRAINT = 'stated_scope';
    END IF;
    -- When it was said is the database's own time for those words, not the caller's.
    NEW.stated_at := said;
    RETURN NEW;
END;
$$;

CREATE TRIGGER a_scope BEFORE INSERT OR UPDATE ON family.stated_fact
    FOR EACH ROW EXECUTE FUNCTION family.check_scope();
CREATE TRIGGER stated_scope BEFORE INSERT OR UPDATE ON family.stated_fact
    FOR EACH ROW EXECUTE FUNCTION family.stated_scope();
CREATE TRIGGER track_version AFTER INSERT OR UPDATE ON family.stated_fact
    FOR EACH ROW EXECUTE FUNCTION family.track_version();
CREATE CONSTRAINT TRIGGER require_source AFTER INSERT ON family.stated_fact
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION family.require_source();
CREATE TRIGGER worker_write BEFORE UPDATE ON family.stated_fact
    FOR EACH ROW EXECUTE FUNCTION family.worker_write();

ALTER TABLE family.stated_fact ENABLE ROW LEVEL SECURITY;
ALTER TABLE family.stated_fact FORCE ROW LEVEL SECURITY;
CREATE POLICY transaction_scope ON family.stated_fact TO app_runtime, worker_runtime
    USING (family_id = nullif(current_setting('app.family_id',true),'')::uuid)
    WITH CHECK (family_id = nullif(current_setting('app.family_id',true),'')::uuid);
-- Removed only as a consequence of losing its source message.
CREATE POLICY cleanup ON family.stated_fact AS RESTRICTIVE FOR DELETE TO app_runtime
    USING (pg_trigger_depth() > 0);
GRANT SELECT, INSERT, DELETE, UPDATE (invalidated_at, reason_code, version)
    ON family.stated_fact TO app_runtime;
GRANT SELECT (family_id, id, source_message, source_version, valid_until, invalidated_at),
    UPDATE (fact, fact_revision, value_code, span_start, span_end, child, concern,
            invalidated_at, reason_code)
    ON family.stated_fact TO worker_runtime;

-- 3. Who said it. Someone else's report never becomes something the parent saw.
-- Rows already stored were all recorded as the parent's; new rows must say.
ALTER TABLE family.extracted_field ADD COLUMN source text NOT NULL DEFAULT 'parent'
    CONSTRAINT extracted_field_source_check CHECK (source IN ('parent', 'child', 'someone_else'));
ALTER TABLE family.extracted_field ALTER COLUMN source DROP DEFAULT;

ALTER TABLE family.moment DROP CONSTRAINT moment_source_label_check;
ALTER TABLE family.moment ADD CONSTRAINT moment_source_label_check CHECK (source_label IN
    ('child_said_as_reported_by_parent', 'child_chose', 'parent_noticed', 'someone_else_said'));

CREATE FUNCTION family.reported_field() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.source <> 'someone_else' AND EXISTS (SELECT FROM family.moment m
            WHERE m.family_id = NEW.family_id AND m.id = NEW.moment
              AND m.source_label = 'someone_else_said') THEN
        RAISE check_violation USING CONSTRAINT = 'reported_field';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER reported_field BEFORE INSERT ON family.extracted_field
    FOR EACH ROW EXECUTE FUNCTION family.reported_field();
CREATE FUNCTION family.reported_moment() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.source_label <> OLD.source_label AND (OLD.source_label = 'someone_else_said'
            OR (NEW.source_label = 'someone_else_said' AND EXISTS (
                SELECT FROM family.extracted_field x WHERE x.family_id = NEW.family_id
                    AND x.moment = NEW.id AND x.source <> 'someone_else'))) THEN
        RAISE check_violation USING CONSTRAINT = 'reported_moment';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER reported_moment BEFORE UPDATE OF source_label ON family.moment
    FOR EACH ROW EXECUTE FUNCTION family.reported_moment();

-- 4. Closed-list values as codes, and a parent's correction of one.
ALTER TABLE family.extracted_field
    DROP CONSTRAINT extracted_field_value_code_check,
    DROP CONSTRAINT extracted_field_state_check;
ALTER TABLE family.extracted_field
    ADD CONSTRAINT extracted_field_value_code_check
        CHECK (value_code ~ '^[a-z][a-z0-9_]{0,31}$'),
    ADD CONSTRAINT extracted_field_state_check
        CHECK (state IN ('unknown', 'sourced', 'corrected', 'expired')),
    ADD CONSTRAINT extracted_field_corrected_check
        CHECK (state <> 'corrected' OR (value_code IS NOT NULL AND field_code = 'setting'));

-- 5. Several facets and areas for one moment; a label code made has no model.
ALTER TABLE family.derived_label
    ADD COLUMN slot_no integer NOT NULL DEFAULT 0
        CONSTRAINT derived_label_slot_no_check CHECK (slot_no >= 0),
    ALTER COLUMN model_version DROP NOT NULL,
    ALTER COLUMN prompt_version DROP NOT NULL,
    DROP CONSTRAINT derived_label_family_id_moment_kind_version_key;
ALTER TABLE family.derived_label
    ADD CONSTRAINT derived_label_slot_key UNIQUE (family_id, moment, kind, version, slot_no),
    ADD CONSTRAINT derived_label_abstained_slot_check CHECK (NOT abstained OR slot_no = 0),
    ADD CONSTRAINT derived_label_provenance_check CHECK (
        (model_version IS NULL) = (prompt_version IS NULL)
        AND (model_version IS NOT NULL OR parent_override OR abstained OR kind IN ('facet', 'area')));

-- 6. Home circumstances as codes. They never answer a safety question.
ALTER TABLE family.household_fact DROP CONSTRAINT household_fact_value_codes_check;
ALTER TABLE family.household_fact ADD CONSTRAINT household_fact_value_codes_check CHECK (
    array_ndims(value_codes) = 1 AND cardinality(value_codes) > 0
    AND array_position(value_codes, NULL) IS NULL
    AND cardinality(string_to_array(array_to_string(value_codes, chr(31)), chr(31)))
        = cardinality(value_codes)
    AND array_to_string(value_codes, chr(31))
        ~ ('^[a-z][a-z0-9_]{0,31}(' || chr(31) || '[a-z][a-z0-9_]{0,31})*$'));

-- 7. A background job may read one saved message to finish its work (founder,
-- 31 December). No column grant: one function, owned by a role that can see only
-- what it needs to decide, inside the caller's family.
ALTER TABLE family.job DROP CONSTRAINT job_kind_check;
ALTER TABLE family.job ADD CONSTRAINT job_kind_check
    CHECK (kind IN ('rebuild', 'expiry', 'deferred_tagging'));

GRANT USAGE ON SCHEMA family, ops TO job_reader;
GRANT SELECT (family_id, id, kind, state, lease_token, lease_until) ON family.job TO job_reader;
GRANT SELECT (family_id, job, record, version) ON family.job_source TO job_reader;
GRANT SELECT (family_id, id, kind, current_version, rebuild_required) ON family.record TO job_reader;
GRANT SELECT (family_id, id, message) ON family.moment TO job_reader;
GRANT SELECT (family_id, id, conversation, child, text, expires_at)
    ON family.message TO job_reader;
GRANT SELECT (family_id, storage_on, superseded_at) ON family.consent TO job_reader;
GRANT SELECT (family_id, record_id) ON ops.tombstone TO job_reader;
GRANT SELECT (family_id) ON ops.deletion_request TO job_reader;
DO $$
DECLARE target regclass;
BEGIN
    FOREACH target IN ARRAY ARRAY['family.job'::regclass, 'family.job_source'::regclass,
        'family.record'::regclass, 'family.moment'::regclass, 'family.message'::regclass,
        'family.consent'::regclass, 'ops.tombstone'::regclass, 'ops.deletion_request'::regclass]
    LOOP
        EXECUTE format('CREATE POLICY job_reader ON %s FOR SELECT TO job_reader USING
            (family_id = nullif(current_setting(''app.family_id'',true),'''')::uuid)', target);
    END LOOP;
END;
$$;

CREATE FUNCTION family.job_message_text() RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    f uuid := nullif(current_setting('app.family_id',true),'')::uuid;
    bound_job uuid := nullif(current_setting('app.job_id',true),'')::uuid;
    token uuid := nullif(current_setting('app.lease_token',true),'')::uuid;
    messages uuid[];
    words text;
BEGIN
    -- The worker itself, not a role that merely inherits it.
    IF current_setting('role') IS DISTINCT FROM 'worker_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF NOT EXISTS (SELECT FROM family.job j WHERE j.family_id = f AND j.id = bound_job
            AND j.kind IN ('rebuild','deferred_tagging') AND j.state = 'running'
            AND j.lease_token = token AND j.lease_until > clock_timestamp()) THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_lease';
    END IF;
    IF EXISTS (SELECT FROM family.job_source s WHERE s.family_id = f AND s.job = bound_job
            AND NOT EXISTS (SELECT FROM family.record r WHERE r.family_id = f AND r.id = s.record
                AND r.current_version = s.version AND NOT r.rebuild_required)) THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_stale';
    END IF;
    -- The one message the job pins, itself or through its moment.
    SELECT array_agg(DISTINCT pinned) INTO messages FROM (
        SELECT CASE r.kind
                 WHEN 'message' THEN r.id
                 WHEN 'moment' THEN (SELECT m.message FROM family.moment m
                                     WHERE m.family_id = f AND m.id = r.id)
               END AS pinned
        FROM family.job_source s JOIN family.record r ON r.family_id = f AND r.id = s.record
        WHERE s.family_id = f AND s.job = bound_job) sources
        WHERE pinned IS NOT NULL;
    IF cardinality(messages) IS DISTINCT FROM 1 THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_one';
    END IF;
    IF EXISTS (SELECT FROM ops.deletion_request d WHERE d.family_id = f)
       OR EXISTS (SELECT FROM ops.tombstone t WHERE t.family_id = f AND (
            t.record_id IN (f, messages[1]) OR EXISTS (SELECT FROM family.job_source s
                WHERE s.family_id = f AND s.job = bound_job AND s.record = t.record_id)
            OR EXISTS (SELECT FROM family.message m WHERE m.family_id = f
                AND m.id = messages[1] AND t.record_id IN (m.conversation, m.child)))) THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_deleted';
    END IF;
    IF NOT EXISTS (SELECT FROM family.consent c WHERE c.family_id = f
            AND c.superseded_at IS NULL AND c.storage_on) THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_consent';
    END IF;
    SELECT m.text INTO words FROM family.message m
        WHERE m.family_id = f AND m.id = messages[1] AND m.expires_at > clock_timestamp();
    IF words IS NULL THEN
        RAISE check_violation USING CONSTRAINT = 'job_message_gone';
    END IF;
    RETURN words;
END;
$$;
GRANT EXECUTE ON FUNCTION family.job_message_text() TO worker_runtime;
-- Postgres requires the new owner to hold CREATE on the schema during the change.
GRANT CREATE ON SCHEMA family TO job_reader;
ALTER FUNCTION family.job_message_text() OWNER TO job_reader;
REVOKE CREATE ON SCHEMA family FROM job_reader;

-- 8. The foundation's rules, extended to the new kinds. Each is the 0001 text
-- with only the marked lines changed.
CREATE OR REPLACE FUNCTION family.admission() RETURNS trigger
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
    -- 0006: only a tapped answer has no words. T6's 0007 starts from this function:
    -- keep this branch, and never let a tap use the earlier-consent exception.
    IF NEW.answers_prompt IS NULL THEN
        IF NEW.text IS NULL THEN
            RAISE check_violation USING CONSTRAINT = 'message_text_required';
        END IF;
    ELSE
        IF NEW.text IS NOT NULL THEN
            RAISE check_violation USING CONSTRAINT = 'message_tap_words';
        END IF;
        IF NEW.text_hash IS NULL THEN
            RAISE check_violation USING CONSTRAINT = 'message_tap_fingerprint';
        END IF;
        IF NOT EXISTS (SELECT FROM family.prompt p WHERE p.family_id = NEW.family_id
                AND p.id = NEW.answers_prompt AND p.conversation = NEW.conversation
                AND p.kind IN ('clarification','safety','which_child')
                AND (p.child IS NULL OR NEW.child IS NULL OR p.child = NEW.child)) THEN
            RAISE check_violation USING CONSTRAINT = 'message_tap_question';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE OR REPLACE FUNCTION family.message_words() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    -- 0006: a tap's fingerprint is set once, and only expiry erases it.
    IF OLD.answers_prompt IS NOT NULL AND NEW.text_hash IS DISTINCT FROM OLD.text_hash
       AND (NEW.text_hash IS NOT NULL OR current_user <> 'worker_runtime') THEN
        RAISE check_violation USING CONSTRAINT = 'message_tap_fingerprint';
    END IF;
    IF OLD.answers_prompt IS NULL AND OLD.text IS NULL
       AND (NEW.text IS NOT NULL OR NEW.text_hash IS NOT NULL) THEN
        RAISE check_violation USING CONSTRAINT = 'message_text_expired';
    END IF;
    RETURN NEW;
END;
$$;
CREATE OR REPLACE FUNCTION family.answer_scope() RETURNS trigger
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
    IF NOT EXISTS (SELECT FROM family.consent WHERE family_id = NEW.family_id
            AND superseded_at IS NULL AND storage_on FOR SHARE) THEN
        RAISE check_violation USING CONSTRAINT = 'consent_inactive';
    END IF;
    IF NEW.invalidated_at IS NOT NULL OR NEW.answered_at > NEW.valid_until OR NOT EXISTS (
        SELECT FROM family.message m JOIN family.incident i
            ON (i.family_id,i.conversation) = (m.family_id,m.conversation)
        JOIN family.conversation c ON (c.family_id,c.id) = (m.family_id,m.conversation)
        WHERE m.family_id = NEW.family_id AND m.id = NEW.source_message AND i.id = NEW.incident
          AND m.version = NEW.source_version AND m.expires_at = NEW.valid_until
          AND i.closed_at IS NULL AND c.closed_at IS NULL
          -- 0006: a tap is a source without words, for its own question only.
          AND (m.text IS NOT NULL OR (m.answers_prompt = NEW.prompt AND NEW.span_start IS NULL
               AND m.expires_at > clock_timestamp()))
          AND (NEW.span_end IS NULL OR NEW.span_end <= char_length(m.text))
          AND (NOT NEW.prompted OR EXISTS (
              SELECT FROM family.prompt p WHERE p.family_id = m.family_id AND p.id = NEW.prompt
                  AND p.kind = 'clarification' AND p.conversation = m.conversation
                  AND (p.incident IS NULL OR p.incident = NEW.incident)))
        FOR SHARE OF m,i,c
    ) THEN RAISE check_violation USING CONSTRAINT = 'answer_scope'; END IF;
    IF NEW.value_code <> 'declined' AND NOT EXISTS (
        SELECT FROM content.question_option WHERE question_version = NEW.question_version
            AND option_code = NEW.value_code
    ) THEN RAISE check_violation USING CONSTRAINT = 'answer_option'; END IF;
    RETURN NEW;
END;
$$;
CREATE OR REPLACE FUNCTION family.verify_source() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM family.record r WHERE r.family_id = NEW.family_id
                  AND r.id = NEW.source AND r.current_version = NEW.source_version AND NOT r.rebuild_required)
       OR EXISTS (SELECT FROM ops.tombstone WHERE family_id = NEW.family_id AND record_id = NEW.source)
       OR NOT EXISTS (SELECT FROM family.record WHERE family_id = NEW.family_id
                      AND id = NEW.derived AND kind IN ('moment','derived_label','reply',
                                                        'goal_observation','answered_question','stated_fact')) THEN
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
CREATE OR REPLACE FUNCTION family.require_source() RETURNS trigger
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
        WHEN 'stated_fact' THEN required_source := NEW.source_message;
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
CREATE OR REPLACE FUNCTION family.unlink_evidence() RETURNS trigger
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
    IF k NOT IN ('derived_label','reply','goal_observation','answered_question','moment','stated_fact') THEN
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
CREATE OR REPLACE FUNCTION family.track_version() RETURNS trigger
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
        -- 0006: history of a passing fact keeps that something was said, never
        -- what or about whom.
        IF TG_TABLE_NAME = 'stated_fact' THEN
            prior := prior - ARRAY['fact','fact_revision','child','concern'];
        END IF;
        deadline := nullif(current_setting('app.revision_expires_at',true),'')::timestamptz;
        IF TG_TABLE_NAME IN ('answered_question','stated_fact') THEN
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
CREATE OR REPLACE FUNCTION family.worker_write() RETURNS trigger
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

    IF work IN ('rebuild','deferred_tagging') THEN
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
            WHEN 'stated_fact' THEN
                IF NEW.fact IS NOT NULL OR NEW.fact_revision IS NOT NULL OR NEW.value_code IS NOT NULL
                   OR NEW.span_start IS NOT NULL OR NEW.span_end IS NOT NULL OR NEW.child IS NOT NULL
                   OR NEW.concern OR OLD.valid_until > now()
                THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
                IF OLD.invalidated_at IS NULL THEN
                    IF NEW.reason_code IS DISTINCT FROM 'expired' OR NEW.invalidated_at IS NULL
                       OR NEW.invalidated_at < OLD.valid_until
                    THEN RAISE check_violation USING CONSTRAINT = 'worker_target'; END IF;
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
CREATE OR REPLACE FUNCTION family.expire_words() RETURNS trigger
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
    -- 0006: what was mentioned in passing leaves nothing behind.
    UPDATE family.stated_fact SET fact = NULL, fact_revision = NULL, value_code = NULL,
        span_start = NULL, span_end = NULL, child = NULL, concern = false
        WHERE family_id = NEW.family_id AND source_message = NEW.id AND invalidated_at IS NOT NULL;
    UPDATE family.stated_fact SET fact = NULL, fact_revision = NULL, value_code = NULL,
        span_start = NULL, span_end = NULL, child = NULL, concern = false,
        invalidated_at = valid_until, reason_code = 'expired'
        WHERE family_id = NEW.family_id AND source_message = NEW.id AND invalidated_at IS NULL;
    RETURN NULL;
END;
$$;
-- A tap has no text, so the scrub must also run when only its fingerprint goes.
DROP TRIGGER expire_words ON family.message;
CREATE TRIGGER expire_words AFTER UPDATE OF text, text_hash ON family.message
    FOR EACH ROW EXECUTE FUNCTION family.expire_words();
