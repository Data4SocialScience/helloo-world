-- T3 additions (schema.md, "T3 additions · migration 0002"). The runner wraps
-- this file and its version entry in one transaction. The administrator
-- bootstrap has created the signup schema (owned by migrator), the
-- sign_in_lookup role and migrator's membership in it.
SET LOCAL search_path = pg_catalog, pg_temp;

-- Every storage choice records the wording it was made under.
ALTER TABLE family.consent
    ADD COLUMN wording_version bytea NOT NULL CHECK (octet_length(wording_version) = 32);

-- F01-A07. A stored nickname is normalised, and unique in its family ignoring case.
ALTER TABLE family.child
    ADD CONSTRAINT alias_normalised CHECK (alias IS NFC NORMALIZED),
    ADD CONSTRAINT alias_spacing CHECK (alias !~ '^ | $|  '),
    ADD CONSTRAINT alias_controls CHECK (alias !~ '[\u0001-\u001f\u007f-\u009f]');
CREATE UNIQUE INDEX alias_taken ON family.child (family_id, lower(alias));

CREATE TABLE family.consent_item (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    id uuid NOT NULL,
    item_key text NOT NULL CHECK (item_key IN ('adult_caregiver', 'provider_notice', 'not_medical')),
    text_version bytea NOT NULL CHECK (octet_length(text_version) = 32),
    accepted_at timestamptz NOT NULL,
    PRIMARY KEY (family_id, id),
    UNIQUE (family_id, item_key, text_version)
);

CREATE TABLE family.settings (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    country text CHECK (country ~ '^[A-Z]{2}$'),
    checkins_on boolean NOT NULL,
    prompt_start time NOT NULL,
    prompt_end time NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (family_id),
    CHECK (prompt_start < prompt_end)
);

CREATE TABLE family.onboarding_step (
    family_id uuid NOT NULL REFERENCES family.family ON DELETE CASCADE,
    step text NOT NULL CHECK (step IN ('preferences', 'child')),
    outcome text NOT NULL CHECK (outcome IN ('done', 'skipped')),
    at timestamptz NOT NULL,
    PRIMARY KEY (family_id, step)
);

-- The T2 boundary: forced row security, the same policy and scope guard.
DO $$
DECLARE target regclass;
BEGIN
    FOREACH target IN ARRAY ARRAY['family.consent_item'::regclass, 'family.settings'::regclass,
        'family.onboarding_step'::regclass]
    LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', target);
        EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', target);
        EXECUTE format($policy$
            CREATE POLICY transaction_scope ON %s TO app_runtime, worker_runtime
            USING (family_id = nullif(current_setting('app.family_id',true),'')::uuid)
            WITH CHECK (family_id = nullif(current_setting('app.family_id',true),'')::uuid)
        $policy$, target);
        EXECUTE format('CREATE TRIGGER a_scope BEFORE INSERT OR UPDATE ON %s
                        FOR EACH ROW EXECUTE FUNCTION family.check_scope()', target);
    END LOOP;
END;
$$;

-- A change sends the version read and advances it by exactly one.
CREATE FUNCTION family.settings_version() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.version <> 1 THEN
            RAISE check_violation USING CONSTRAINT = 'initial_version';
        END IF;
    ELSIF NEW.version <> OLD.version + 1 THEN
        RAISE check_violation USING CONSTRAINT = 'stale_version';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER settings_version BEFORE INSERT OR UPDATE ON family.settings
    FOR EACH ROW EXECUTE FUNCTION family.settings_version();

-- The only change to a recorded step is skipped to done.
CREATE FUNCTION family.onboarding_outcome() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_user <> 'app_runtime' THEN
        RAISE insufficient_privilege USING CONSTRAINT = 'runtime_identity';
    END IF;
    IF OLD.outcome <> 'skipped' OR NEW.outcome <> 'done' THEN
        RAISE check_violation USING CONSTRAINT = 'onboarding_outcome';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER onboarding_outcome BEFORE UPDATE ON family.onboarding_step
    FOR EACH ROW EXECUTE FUNCTION family.onboarding_outcome();

GRANT SELECT, INSERT ON family.consent_item, family.settings, family.onboarding_step
    TO app_runtime;
GRANT UPDATE (country, checkins_on, prompt_start, prompt_end, version, updated_at)
    ON family.settings TO app_runtime;
GRANT UPDATE (outcome, at) ON family.onboarding_step TO app_runtime;

-- Sign-in. The one read across families: which family a verified subject
-- belongs to. The function's owner sees two columns of account and nothing else.
GRANT USAGE ON SCHEMA family TO sign_in_lookup;
GRANT SELECT (subject, family_id) ON family.account TO sign_in_lookup;
CREATE POLICY sign_in_lookup ON family.account FOR SELECT TO sign_in_lookup USING (true);

CREATE FUNCTION family.signed_in_family(subject uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.family_id FROM family.account a WHERE a.subject = $1;
$$;
-- Grant first: after the owner changes, migrator (no inherit) no longer can.
GRANT EXECUTE ON FUNCTION family.signed_in_family(uuid) TO app_runtime;
-- Postgres requires the new owner to hold CREATE on the schema during the change.
GRANT CREATE ON SCHEMA family TO sign_in_lookup;
ALTER FUNCTION family.signed_in_family(uuid) OWNER TO sign_in_lookup;
REVOKE CREATE ON SCHEMA family FROM sign_in_lookup;

-- Decision C. Supabase's "before user created" hook: a Google sign-up without a
-- Gmail address leaves no Supabase record. It reads only its input.
REVOKE ALL ON SCHEMA signup FROM PUBLIC;
CREATE FUNCTION signup.before_user_created(event jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
    SELECT CASE
        WHEN event -> 'user' -> 'app_metadata' ->> 'provider' = 'google'
             AND coalesce(event -> 'user' ->> 'email', '') !~* '^[^@]+@(gmail|googlemail)\.com$'
        THEN '{"error": {"http_code": 400, "message": "use_email_code"}}'::jsonb
        ELSE '{}'::jsonb
    END;
$$;
-- Supabase's auth service is the only caller, where its role exists.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'supabase_auth_admin') THEN
        GRANT USAGE ON SCHEMA signup TO supabase_auth_admin;
        GRANT EXECUTE ON FUNCTION signup.before_user_created(jsonb) TO supabase_auth_admin;
    END IF;
END;
$$;
