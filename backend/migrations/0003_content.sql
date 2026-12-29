-- F07-AC01/02. The operator verifies the human and subject before provisioning.
-- Revocation keeps the binding, so the subject can never become a family account.
CREATE TABLE content.staff (
    id uuid PRIMARY KEY,
    subject uuid NOT NULL UNIQUE,
    active boolean NOT NULL DEFAULT true,
    permissions text[] NOT NULL CHECK (
        array_ndims(permissions) = 1 AND cardinality(permissions) > 0
        AND permissions <@ ARRAY['author','reviewer','clinical_reviewer','publisher','product_owner']
    ),
    review_classes integer[] NOT NULL DEFAULT '{}' CHECK (
        coalesce(array_ndims(review_classes), 1) = 1
        AND review_classes <@ ARRAY[1,2,3,4,5]
    )
);
ALTER TABLE content.staff ENABLE ROW LEVEL SECURITY;
ALTER TABLE content.staff FORCE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA content TO staff_lookup, staff_provisioner, content_writer;
GRANT SELECT ON content.staff TO staff_lookup;
CREATE POLICY lookup_staff ON content.staff FOR SELECT TO staff_lookup USING (true);
-- FOR SHARE requires UPDATE on a column. The policy allows locking but rejects writes.
GRANT UPDATE (active) ON content.staff TO staff_lookup;
CREATE POLICY lock_staff ON content.staff FOR UPDATE TO staff_lookup
    USING (true) WITH CHECK (false);

GRANT SELECT (id,active), INSERT (id,subject,permissions,review_classes),
    UPDATE (active,permissions,review_classes) ON content.staff TO staff_provisioner;
CREATE POLICY provision_staff ON content.staff TO staff_provisioner
    USING (true) WITH CHECK (true);
GRANT USAGE ON SCHEMA family TO staff_provisioner;
GRANT SELECT (subject) ON family.account TO staff_provisioner;
CREATE POLICY provision_subject ON family.account FOR SELECT TO staff_provisioner USING (true);

-- The two-int advisory key space is separate from the family and content locks.
-- Call staff_reserved before family work. The insert trigger also checks under
-- this lock. A VOLATILE function takes a fresh snapshot after a wait at RC.
CREATE FUNCTION content.staff_reserved(subject uuid) RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF subject IS NULL OR current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE insufficient_privilege USING MESSAGE = 'not_allowed';
    END IF;
    PERFORM pg_advisory_xact_lock(70403, hashtext(subject::text));
    RETURN EXISTS (SELECT FROM content.staff s WHERE s.subject = $1);
END;
$$;
GRANT EXECUTE ON FUNCTION content.staff_reserved(uuid) TO app_runtime;

CREATE FUNCTION family.reject_staff_account() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF content.staff_reserved(NEW.subject) THEN
        RAISE check_violation USING CONSTRAINT = 'reserved_staff_subject', MESSAGE = 'not_allowed';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER reject_staff_account BEFORE INSERT OR UPDATE OF subject ON family.account
    FOR EACH ROW EXECUTE FUNCTION family.reject_staff_account();

CREATE FUNCTION content.provision_staff(
    staff_id uuid, subject uuid, permissions text[], review_classes integer[] DEFAULT '{}'
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF subject IS NULL OR current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE insufficient_privilege USING MESSAGE = 'not_allowed';
    END IF;
    PERFORM pg_advisory_xact_lock(70403, hashtext(subject::text));
    IF EXISTS (SELECT FROM family.account a WHERE a.subject = $2) THEN
        RAISE check_violation USING CONSTRAINT = 'existing_family_subject', MESSAGE = 'not_allowed';
    END IF;
    INSERT INTO content.staff (id,subject,permissions,review_classes) VALUES ($1,$2,$3,$4);
END;
$$;

CREATE FUNCTION content.revoke_staff(staff_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE content.staff SET active = false WHERE id = staff_id;
    IF NOT FOUND THEN RAISE insufficient_privilege USING MESSAGE = 'not_allowed'; END IF;
END;
$$;

CREATE FUNCTION content.set_staff_permissions(
    staff_id uuid, permissions text[], review_classes integer[] DEFAULT '{}'
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE content.staff SET permissions = $2, review_classes = $3
    WHERE id = staff_id AND active;
    IF NOT FOUND THEN RAISE insufficient_privilege USING MESSAGE = 'not_allowed'; END IF;
END;
$$;

-- No subject argument. The staff connector sets this value locally only
-- after verifying the token. Missing, malformed or revoked bindings fail closed.
CREATE FUNCTION content.current_staff()
RETURNS TABLE(staff_id uuid, permissions text[], review_classes integer[])
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    bound_subject uuid;
BEGIN
    bound_subject := nullif(current_setting('app.staff_subject',true),'')::uuid;
    RETURN QUERY SELECT s.id, s.permissions, s.review_classes
        FROM content.staff s WHERE s.subject = bound_subject AND s.active;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE insufficient_privilege USING MESSAGE = 'not_allowed';
END;
$$;

CREATE FUNCTION content.actor(permission text DEFAULT NULL, review_class integer DEFAULT NULL)
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    bound_subject uuid;
    actor_id uuid;
BEGIN
    bound_subject := nullif(current_setting('app.staff_subject',true),'')::uuid;
    SELECT s.id INTO actor_id FROM content.staff s
    WHERE s.subject = bound_subject AND s.active
      AND (permission IS NULL OR permission = ANY(s.permissions))
      AND (review_class IS NULL OR review_class = ANY(s.review_classes))
    FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege USING MESSAGE = 'not_allowed'; END IF;
    RETURN actor_id;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE insufficient_privilege USING MESSAGE = 'not_allowed';
END;
$$;
GRANT EXECUTE ON FUNCTION content.current_staff(), content.actor(text,integer)
    TO staff_runtime, content_writer;

-- Recheck the original signer without exposing the roster to content_writer.
CREATE FUNCTION content.valid_signer(signer uuid, required_class integer) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT EXISTS(SELECT FROM content.staff WHERE id=signer AND active
        AND 'clinical_reviewer'=ANY(permissions) AND required_class=ANY(review_classes) FOR SHARE)
$$;
GRANT EXECUTE ON FUNCTION content.valid_signer(uuid,integer) TO content_writer;
GRANT CREATE ON SCHEMA content TO staff_lookup, staff_provisioner;
ALTER FUNCTION content.valid_signer(uuid,integer) OWNER TO staff_lookup;
ALTER FUNCTION content.staff_reserved(uuid) OWNER TO staff_lookup;
ALTER FUNCTION content.current_staff() OWNER TO staff_lookup;
ALTER FUNCTION content.actor(text,integer) OWNER TO staff_lookup;
ALTER FUNCTION content.provision_staff(uuid,uuid,text[],integer[]) OWNER TO staff_provisioner;
ALTER FUNCTION content.revoke_staff(uuid) OWNER TO staff_provisioner;
ALTER FUNCTION content.set_staff_permissions(uuid,text[],integer[]) OWNER TO staff_provisioner;
REVOKE CREATE ON SCHEMA content FROM staff_lookup, staff_provisioner;

-- Ownership transfer replaces the old owner's ACL entries. Grant the operator
-- entry points as their new owner, without granting any runtime role access.
SET LOCAL ROLE staff_provisioner;
GRANT EXECUTE ON FUNCTION content.provision_staff(uuid,uuid,text[],integer[]),
    content.revoke_staff(uuid), content.set_staff_permissions(uuid,text[],integer[])
    TO migrator;
SET LOCAL ROLE migrator;

GRANT CREATE ON SCHEMA content TO content_writer;
GRANT USAGE ON SCHEMA content TO worker_runtime;

-- Each new detail belongs to an immutable revision. Legacy rows predate the
-- revision FK and remain readable only under their original policies.
ALTER TABLE content.card_claim
    DROP CONSTRAINT card_claim_claim_type_check, DROP CONSTRAINT card_claim_variant_check,
    ADD CHECK (claim_type IN ('action','caution','explanation','example','script','rationale',
                              'wording','exclusion','uncertainty')),
    ADD CHECK (variant IN ('general','shorter','script','example','less_time','no_cost','multiple_caregivers')),
    ADD COLUMN revision bigint, ADD COLUMN number integer CHECK (number > 0),
    ADD UNIQUE (card_version,revision,number);
ALTER TABLE content.card_example ADD COLUMN revision bigint;
ALTER TABLE content.card_condition ADD COLUMN revision bigint, ADD COLUMN number integer,
    ADD COLUMN operator text CHECK (operator IN ('eq','gte','lte','exists','in')),
    ADD COLUMN operand jsonb, ADD COLUMN plain_words text,
    ADD UNIQUE (card_version,revision,number);

CREATE TABLE content.source_revision (
    id uuid PRIMARY KEY, external_key text NOT NULL, fingerprint bytea NOT NULL CHECK (length(fingerprint)=32),
    capture_hash bytea NOT NULL CHECK (length(capture_hash)=32),
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata)='object' AND
        metadata ?& ARRAY['citation','population','limitations','licence']),
    UNIQUE(external_key,fingerprint)
);
CREATE TABLE content.rights_revision (
    id uuid PRIMARY KEY, source_id uuid NOT NULL REFERENCES content.source_revision,
    fingerprint bytea NOT NULL CHECK (length(fingerprint)=32), recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decision jsonb NOT NULL CHECK (jsonb_typeof(decision)='object' AND decision ? 'flag'),
    sequence bigint GENERATED ALWAYS AS IDENTITY,
    actor uuid REFERENCES content.staff, reason text NOT NULL CHECK (reason ~ '[^[:space:]]'),
    decision_date date, proof_ref text,
    CHECK (CASE WHEN decision->>'decision'='cleared'
        THEN actor IS NULL AND decision_date IS NOT NULL AND proof_ref IS NOT NULL AND proof_ref ~ '[^[:space:]]'
        ELSE actor IS NOT NULL AND decision_date IS NULL AND proof_ref IS NULL END),
    UNIQUE (source_id,sequence), UNIQUE (source_id,fingerprint), UNIQUE (id,source_id)
);
CREATE TABLE content.situation_revision (
    id uuid PRIMARY KEY, external_key text NOT NULL, fingerprint bytea NOT NULL CHECK (length(fingerprint)=32),
    fields jsonb NOT NULL CHECK (jsonb_typeof(fields)='object'), UNIQUE (external_key,fingerprint)
);
CREATE TABLE content.evidence (
    id uuid PRIMARY KEY, source_id uuid, rights_id uuid, passage text, location text,
    disclosure text, situation uuid REFERENCES content.situation_revision,
    FOREIGN KEY (rights_id,source_id) REFERENCES content.rights_revision(id,source_id) MATCH FULL,
    CHECK ((source_id IS NOT NULL AND coalesce(btrim(passage),'')<>'' AND coalesce(btrim(location),'')<>''
        AND disclosure IS NULL) OR (source_id IS NULL AND situation IS NULL AND passage IS NULL
        AND location IS NULL AND coalesce(btrim(disclosure),'')<>''))
);
-- Do not fabricate missing legacy evidence. New references have a checked FK.
ALTER TABLE content.card_claim ADD COLUMN checked_evidence uuid GENERATED ALWAYS AS
    (CASE WHEN revision IS NOT NULL THEN evidence_ref END) STORED REFERENCES content.evidence;
CREATE TABLE content.fact_revision (
    id uuid PRIMARY KEY, fact uuid NOT NULL, key text NOT NULL, version bigint NOT NULL CHECK(version>0),
    definition text NOT NULL CHECK (btrim(definition)<>''), value_type text NOT NULL
      CHECK (value_type IN ('boolean','number','code','list')),
    UNIQUE (key,version), UNIQUE (fact,version), UNIQUE(id,fact)
);
ALTER TABLE content.question_version ADD COLUMN fact_revision uuid,
    ADD FOREIGN KEY (fact_revision,fact) REFERENCES content.fact_revision(id,fact);
ALTER TABLE content.question_option ADD COLUMN position integer CHECK(position>0),
    ADD COLUMN typed_value jsonb, ADD UNIQUE(question_version,position);
CREATE TABLE content.asset_decision (
    asset uuid REFERENCES content.asset, revision bigint CHECK (revision>0),
    state text NOT NULL CHECK (state IN ('draft','in_review','approved')),
    action text NOT NULL, actor uuid NOT NULL REFERENCES content.staff,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    fields jsonb NOT NULL, hash bytea NOT NULL CHECK (length(hash)=32),
    reason text, PRIMARY KEY(asset,revision)
);
CREATE TABLE content.import_receipt (
    id uuid PRIMARY KEY, fingerprint bytea NOT NULL CHECK (length(fingerprint)=32),
    actor uuid NOT NULL REFERENCES content.staff, committed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE content.import_item (
    external_key text NOT NULL, version integer NOT NULL CHECK(version>0),
    fingerprint bytea NOT NULL CHECK(length(fingerprint)=32),
    card_version uuid NOT NULL UNIQUE REFERENCES content.card_version,
    PRIMARY KEY(external_key,version)
);
ALTER TABLE content.import_item ADD COLUMN input_hash bytea NOT NULL CHECK(length(input_hash)=32);
ALTER TABLE content.import_receipt ADD COLUMN selection_hash bytea NOT NULL CHECK(length(selection_hash)=32);
CREATE TABLE content.receipt_line (
    receipt uuid REFERENCES content.import_receipt, card_version uuid REFERENCES content.import_item(card_version),
    created boolean NOT NULL, held boolean NOT NULL, PRIMARY KEY(receipt,card_version)
);
CREATE TABLE content.serving_restriction (
    id uuid PRIMARY KEY, card uuid NOT NULL REFERENCES content.card, origin text NOT NULL
        CHECK (origin IN ('import','clinician','migration','external','rights')), issue text, source_hash bytea,
    reason text NOT NULL CHECK (btrim(reason)<>''), actor uuid REFERENCES content.staff,
    CHECK ((origin IN ('migration','external'))=(actor IS NULL) AND (origin='clinician' OR all_versions)),
    placed_at timestamptz NOT NULL DEFAULT clock_timestamp(), all_versions boolean NOT NULL,
    UNIQUE (card,issue,source_hash), UNIQUE(id,card),
    CHECK (origin<>'import' OR (all_versions AND issue IS NOT NULL AND source_hash IS NOT NULL AND length(source_hash)=32))
);
CREATE TABLE content.restriction_version (
    restriction uuid, card uuid NOT NULL, version uuid, PRIMARY KEY(restriction,version),
    FOREIGN KEY (restriction,card) REFERENCES content.serving_restriction(id,card),
    FOREIGN KEY (version,card) REFERENCES content.card_version(id,card)
);
CREATE TABLE content.resolution (
    restriction uuid PRIMARY KEY REFERENCES content.serving_restriction, actor uuid REFERENCES content.staff,
    reason text NOT NULL CHECK(btrim(reason)<>''), reviewed_version uuid NOT NULL REFERENCES content.card_version,
    revision bigint NOT NULL, resolved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decision_date date, proof_ref text,
    CHECK ((actor IS NOT NULL AND decision_date IS NULL AND proof_ref IS NULL)
        OR (actor IS NULL AND decision_date IS NOT NULL AND proof_ref IS NOT NULL AND proof_ref ~ '[^[:space:]]'))
);
CREATE TABLE content.reconciliation_request (
    event_id uuid PRIMARY KEY REFERENCES content.content_transition, card uuid NOT NULL,
    version uuid NOT NULL, cause text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    claimed_at timestamptz, token uuid, completed_at timestamptz,
    FOREIGN KEY (version,card) REFERENCES content.card_version(id,card)
);
CREATE FUNCTION content.lock_cards(parents uuid[]) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE k bigint;
BEGIN
    PERFORM FROM content.card WHERE id=ANY(parents) ORDER BY id FOR UPDATE;
    FOR k IN SELECT DISTINCT hashtextextended(id::text,0) FROM content.card_version
        WHERE card=ANY(parents) ORDER BY 1
    LOOP PERFORM pg_advisory_xact_lock(k); END LOOP;
END;
$$;
GRANT EXECUTE ON FUNCTION content.lock_cards(uuid[]) TO content_writer;

CREATE FUNCTION content.lock_card(parent uuid) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE k bigint;
BEGIN
    PERFORM FROM content.card WHERE id=parent FOR UPDATE;
    IF NOT FOUND THEN RAISE check_violation; END IF;
    FOR k IN SELECT hashtextextended(id::text,0) FROM content.card_version WHERE card=parent ORDER BY 1
    LOOP PERFORM pg_advisory_xact_lock(k); END LOOP;
END;
$$;

-- F07. The guard advances on every decision. Only full saves advance the
-- pointer to immutable editorial rows. Review cycles never reuse approval.
ALTER TABLE content.card_version
    ADD COLUMN revision bigint,
    ADD COLUMN snapshot_revision bigint,
    ADD COLUMN cycle bigint,
    ADD CONSTRAINT card_revision CHECK (
        (revision IS NULL AND snapshot_revision IS NULL AND cycle IS NULL)
        OR (revision IS NOT NULL AND snapshot_revision IS NOT NULL AND cycle IS NOT NULL
            AND revision >= snapshot_revision AND snapshot_revision > 0 AND cycle > 0));

CREATE TABLE content.draft_revision (
    card_version uuid REFERENCES content.card_version(id),
    revision bigint CHECK (revision > 0),
    fields jsonb NOT NULL CHECK (jsonb_typeof(fields) = 'object'),
    hash bytea NOT NULL CHECK (octet_length(hash) = 32),
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (card_version,revision),
    UNIQUE (card_version,revision,hash)
);
ALTER TABLE content.card_version ADD FOREIGN KEY (id,snapshot_revision)
    REFERENCES content.draft_revision(card_version,revision) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE content.review_snapshot (
    card_version uuid REFERENCES content.card_version(id),
    cycle bigint CHECK (cycle > 0),
    revision bigint NOT NULL,
    hash bytea NOT NULL,
    contributors uuid[] NOT NULL CHECK (cardinality(contributors) > 0),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (card_version,cycle),
    FOREIGN KEY (card_version,revision,hash)
        REFERENCES content.draft_revision(card_version,revision,hash)
);
CREATE TABLE content.review_approval (
    card_version uuid,
    cycle bigint,
    reviewer uuid NOT NULL,
    role text NOT NULL CHECK (role = 'clinical_reviewer'),
    review_date date NOT NULL,
    approved_at timestamptz NOT NULL,
    predecessor_id uuid REFERENCES content.card_version,
    proposed_class text,
    changes_step boolean,
    PRIMARY KEY (card_version,cycle),
    FOREIGN KEY (card_version,cycle) REFERENCES content.review_snapshot(card_version,cycle)
);

ALTER TABLE content.content_transition
    DROP CONSTRAINT content_transition_check,
    DROP CONSTRAINT content_transition_reason_check,
    ALTER COLUMN staff_id DROP NOT NULL,
    ADD COLUMN revision bigint,
    ADD COLUMN cycle bigint,
    ADD COLUMN actor_kind text NOT NULL DEFAULT 'staff',
    ADD COLUMN private_reason text CHECK (length(private_reason) <= 500),
    ADD UNIQUE (card_version,revision),
    ADD CONSTRAINT transition_matrix CHECK (
        (revision IS NULL AND cycle IS NULL AND actor_kind = 'staff' AND staff_id IS NOT NULL
         AND from_state <> to_state AND reason IN ('submit','review','approve','publish','withdraw','reject','edit'))
        OR (revision IS NOT NULL AND cycle IS NOT NULL AND cycle > 0 AND revision > 0
            AND ((actor_kind = 'system' AND staff_id IS NULL AND reason IN ('expire','rights'))
                OR (actor_kind = 'staff' AND staff_id IS NOT NULL AND reason <> 'expire'))
            AND CASE reason
                WHEN 'create' THEN from_state = 'draft' AND to_state = 'draft' AND revision = 1
                WHEN 'import' THEN from_state = 'draft' AND to_state = 'draft' AND revision = 1
                WHEN 'edit' THEN from_state = 'draft' AND to_state = 'draft'
                WHEN 'submit' THEN from_state = 'draft' AND to_state = 'in_review'
                WHEN 'request_changes' THEN from_state = 'in_review' AND to_state = 'draft'
                WHEN 'approve' THEN from_state = 'in_review' AND to_state = 'approved'
                WHEN 'return_to_draft' THEN from_state = 'approved' AND to_state = 'draft'
                WHEN 'publish' THEN from_state = 'approved' AND to_state = 'published'
                WHEN 'withdraw' THEN from_state = 'published' AND to_state = 'withdrawn'
                WHEN 'replace' THEN from_state = 'published' AND to_state = 'withdrawn'
                WHEN 'expire' THEN from_state = 'published' AND to_state = 'withdrawn'
                WHEN 'classify' THEN from_state = 'withdrawn' AND to_state = 'withdrawn'
                WHEN 'confirm_class' THEN from_state = 'withdrawn' AND to_state = 'withdrawn'
                WHEN 'rights' THEN from_state = to_state
                WHEN 'hold' THEN from_state = to_state
                WHEN 'lift_hold' THEN from_state = to_state
                ELSE false END
            AND (reason NOT IN ('request_changes','return_to_draft','withdraw','classify','confirm_class','hold','lift_hold')
                OR coalesce(private_reason ~ '[^[:space:]]',false))));

CREATE TABLE content.withdrawal_decision (
    id uuid PRIMARY KEY REFERENCES content.content_transition(id),
    card_version uuid NOT NULL REFERENCES content.card_version(id),
    prior uuid REFERENCES content.withdrawal_decision(id),
    classification text NOT NULL CHECK (classification IN (
        'superseded_minor','superseded_material','safety','evidence','error',
        'expired_unclassified','expired_no_change','expired_material')),
    cross_card_replacement uuid REFERENCES content.card_version(id),
    changes_step boolean,
    CHECK (cross_card_replacement <> card_version)
);

ALTER TABLE content.card_embedding
    ADD COLUMN reviewed_hash bytea,
    ADD COLUMN input_hash bytea;
CREATE TABLE content.card_search (
    card_version uuid PRIMARY KEY REFERENCES content.card_version(id),
    reviewed_hash bytea NOT NULL,
    document tsvector NOT NULL
);
CREATE INDEX card_search_document ON content.card_search USING gin(document);

CREATE FUNCTION content.immutable_card_record() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    RAISE check_violation USING CONSTRAINT = 'immutable_card_record';
END;
$$;
CREATE TRIGGER immutable_revision BEFORE UPDATE OR DELETE ON content.draft_revision
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();
CREATE TRIGGER immutable_review BEFORE UPDATE OR DELETE ON content.review_snapshot
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();
CREATE TRIGGER immutable_approval BEFORE UPDATE OR DELETE ON content.review_approval
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();
CREATE TRIGGER immutable_decision BEFORE UPDATE OR DELETE ON content.withdrawal_decision
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();
CREATE TRIGGER immutable_transition BEFORE UPDATE OR DELETE ON content.content_transition
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();
CREATE TRIGGER immutable_contributor BEFORE UPDATE OR DELETE ON content.contributor
    FOR EACH ROW EXECUTE FUNCTION content.immutable_card_record();

CREATE OR REPLACE FUNCTION content.approval_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF (NEW.placeholder,NEW.synthetic) IS DISTINCT FROM (OLD.placeholder,OLD.synthetic) THEN
        RAISE check_violation USING CONSTRAINT = 'approval_evidence';
    END IF;
    IF OLD.approval_state <> 'unapproved' AND
       (NEW.approval_state <> 'withdrawn' OR
        (to_jsonb(NEW) - 'approval_state') <> (to_jsonb(OLD) - 'approval_state'))
    THEN
        IF current_user = 'content_writer' AND OLD.approval_state = 'approved'
           AND NEW.approval_state = 'unapproved'
           AND NEW.approver_staff_id IS NULL AND NEW.approver_role IS NULL
           AND NEW.approved_at IS NULL AND NEW.review_date IS NULL AND NEW.next_check_date IS NULL
           AND (to_jsonb(NEW) - ARRAY['approval_state','approver_staff_id','approver_role',
                'approved_at','review_date','next_check_date']) =
               (to_jsonb(OLD) - ARRAY['approval_state','approver_staff_id','approver_role',
                'approved_at','review_date','next_check_date'])
           AND (EXISTS (SELECT FROM content.asset_decision ad WHERE ad.asset=OLD.id AND ad.action='return_to_draft'
                AND ad.revision=(SELECT max(revision) FROM content.asset_decision WHERE asset=OLD.id)) OR EXISTS (
               SELECT FROM content.card_version v
               JOIN content.review_approval p ON (p.card_version,p.cycle) = (v.id,v.cycle)
               WHERE v.lifecycle = 'approved' AND v.revision IS NOT NULL
                 AND p.reviewer = OLD.approver_staff_id AND p.approved_at = OLD.approved_at
                 AND (v.asset = OLD.id OR EXISTS (
                    SELECT FROM content.card_claim c WHERE c.asset = OLD.id
                    AND (c.card_version,c.revision) = (v.id,v.snapshot_revision))
                 OR EXISTS (SELECT FROM content.card_example e WHERE e.asset = OLD.id
                    AND (e.card_version,e.revision) = (v.id,v.snapshot_revision)))
           )) THEN RETURN NEW; END IF;
        RAISE check_violation USING CONSTRAINT = 'approval_evidence';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION content.card_evidence() RETURNS trigger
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
        AND (OLD.general_variant,OLD.permitted_adaptations,OLD.goal_template_asset,OLD.snapshot_revision)
            IS DISTINCT FROM (NEW.general_variant,NEW.permitted_adaptations,NEW.goal_template_asset,NEW.snapshot_revision)
    THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
    IF NEW.revision IS NOT NULL THEN
        IF current_user <> 'content_writer' OR
           (TG_OP = 'INSERT' AND (NEW.lifecycle <> 'draft' OR NEW.revision <> 1 OR NEW.cycle <> 1))
           OR (TG_OP = 'UPDATE' AND (OLD.revision IS NULL OR NEW.revision <> OLD.revision + 1
              OR (NEW.id,NEW.card,NEW.asset,NEW.version) <> (OLD.id,OLD.card,OLD.asset,OLD.version)
              OR NEW.cycle <> OLD.cycle + CASE WHEN NEW.lifecycle = 'draft' AND OLD.lifecycle <> 'draft'
                                               THEN 1 ELSE 0 END))
        THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
        IF TG_OP = 'UPDATE' AND OLD.lifecycle = 'approved' AND NEW.lifecycle = 'draft'
           AND NEW.reviewer_id IS NULL AND NEW.review_date IS NULL
           AND EXISTS (SELECT FROM content.review_approval p JOIN content.asset a ON a.id = NEW.asset
                       WHERE (p.card_version,p.cycle) = (OLD.id,OLD.cycle)
                       AND a.approval_state = 'unapproved') THEN RETURN NEW; END IF;
    ELSIF TG_OP = 'UPDATE' AND OLD.revision IS NOT NULL THEN
        RAISE check_violation USING CONSTRAINT = 'card_evidence';
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.lifecycle IN ('approved','published','withdrawn')
        AND ((OLD.reviewer_id,OLD.review_date) IS DISTINCT FROM (NEW.reviewer_id,NEW.review_date)
            OR NEW.lifecycle IN ('draft','in_review'))
    THEN RAISE check_violation USING CONSTRAINT = 'card_evidence'; END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION content.transition_evidence() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM content.card_version v JOIN content.asset a ON a.id = v.asset
        WHERE v.id = NEW.card_version AND a.hash = NEW.reviewed_hash
          AND v.revision IS NOT DISTINCT FROM NEW.revision
          AND (v.revision IS NULL OR (NEW.to_state = v.lifecycle
               AND NEW.cycle = v.cycle - CASE WHEN NEW.reason IN ('request_changes','return_to_draft')
                                              THEN 1 ELSE 0 END))
    ) THEN RAISE check_violation USING CONSTRAINT = 'transition_evidence'; END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION content.require_card_audit() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.revision IS NOT NULL AND NOT EXISTS (
        SELECT FROM content.content_transition t
        WHERE (t.card_version,t.revision,t.to_state) = (NEW.id,NEW.revision,NEW.lifecycle)
          AND t.from_state = CASE WHEN TG_OP = 'INSERT' THEN 'draft' ELSE OLD.lifecycle END
    ) THEN RAISE check_violation USING CONSTRAINT = 'require_card_audit'; END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER require_card_audit AFTER INSERT OR UPDATE ON content.card_version
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION content.require_card_audit();

CREATE FUNCTION content.audit_card(uuid,text,text,uuid,text) RETURNS void
LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
    INSERT INTO content.content_transition(id,card_version,from_state,to_state,staff_id,
        occurred_at,reason,reviewed_hash,revision,cycle,actor_kind,private_reason)
    SELECT gen_random_uuid(),v.id,$3,v.lifecycle,$4,clock_timestamp(),$2,a.hash,v.revision,
        v.cycle - CASE WHEN $2 IN ('request_changes','return_to_draft') THEN 1 ELSE 0 END,
        CASE WHEN $4 IS NULL THEN 'system' ELSE 'staff' END,$5
    FROM content.card_version v JOIN content.asset a ON a.id = v.asset WHERE v.id = $1
$$;
REVOKE ALL ON FUNCTION content.audit_card(uuid,text,text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content.audit_card(uuid,text,text,uuid,text) TO content_writer;

CREATE FUNCTION content.guarded_card(expected jsonb) RETURNS content.card_version
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v content.card_version;
    digest bytea;
BEGIN
    SELECT * INTO STRICT v FROM content.card_version WHERE id = (expected->>'version_id')::uuid;
    PERFORM content.lock_card(v.card);
    SELECT * INTO STRICT v FROM content.card_version WHERE id = v.id;
    SELECT hash INTO STRICT digest FROM content.asset WHERE id = v.asset;
    IF v.revision IS NULL OR expected IS DISTINCT FROM jsonb_build_object(
        'version_id',v.id,'state',v.lifecycle,'revision',v.revision,'hash',encode(digest,'hex'))
    THEN RAISE serialization_failure USING MESSAGE = 'stale_version'; END IF;
    RETURN v;
END;
$$;

CREATE FUNCTION content.new_draft(parent uuid, number integer, fields jsonb, digest bytea,
    placeholder boolean, synthetic boolean, author uuid, action text) RETURNS uuid
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    vid uuid := gen_random_uuid();
BEGIN
    INSERT INTO content.asset(id,asset_id,kind,version,hash,placeholder,synthetic,approval_state)
        VALUES (vid,parent,'card',number,digest,placeholder,synthetic,'unapproved');
    INSERT INTO content.card_version(id,card,version,asset,lifecycle,general_variant,
        permitted_adaptations,revision,snapshot_revision,cycle)
        VALUES (vid,parent,number,vid,'draft','general','{}',1,1,1);
    -- A copy starts from the sole published version under the parent lock.
    -- Insert inherited rows first so even the copier retains verified attribution.
    IF action='create' AND number>1 THEN
        INSERT INTO content.contributor(card_version,staff_id,first_contributed_at,verified_editor)
        SELECT vid,c.staff_id,c.first_contributed_at,c.verified_editor
        FROM content.contributor c JOIN content.card_version v ON v.id=c.card_version
        WHERE v.card=parent AND v.lifecycle='published';
        INSERT INTO content.restriction_version(restriction,card,version)
        SELECT x.restriction,parent,vid FROM content.restriction_version x
        JOIN content.card_version v ON v.id=x.version
        WHERE v.card=parent AND v.lifecycle='published'
          AND NOT EXISTS (SELECT FROM content.resolution r WHERE r.restriction=x.restriction);
    END IF;
    INSERT INTO content.contributor VALUES (vid,author,clock_timestamp()) ON CONFLICT DO NOTHING;
    INSERT INTO content.draft_revision(card_version,revision,fields,hash) VALUES (vid,1,fields,digest);
    PERFORM content.audit_card(vid,action,'draft',author,NULL);
    RETURN vid;
END;
$$;

CREATE FUNCTION content.create_card(start jsonb, digest bytea) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    author uuid := content.actor('author');
    parent uuid := gen_random_uuid();
    number integer := 1;
    fields jsonb;
    v content.card_version;
    flags jsonb := jsonb_build_object('placeholder',start->'placeholder','synthetic',start->'synthetic');
BEGIN
    PERFORM pg_advisory_xact_lock_shared(70408,0);
    IF start - ARRAY['title','content_class','age_min_months','age_max_months',
                     'placeholder','synthetic','copy_from'] <> '{}' OR
       NOT start ?& ARRAY['title','content_class','age_min_months','age_max_months','placeholder','synthetic']
       OR (start->>'content_class')::int NOT BETWEEN 1 AND 5 OR
       (start->>'age_min_months')::int NOT BETWEEN 60 AND (start->>'age_max_months')::int
       OR (start->>'age_max_months')::int > 191 OR NOT coalesce(start->>'title' ~ '[^[:space:]]',false)
    THEN RAISE check_violation; END IF;
    IF start ? 'copy_from' THEN
        v := content.guarded_card(start->'copy_from');
        parent := v.card;
        SELECT max(version)+1 INTO number FROM content.card_version WHERE card = parent;
        SELECT d.fields INTO STRICT fields FROM content.draft_revision d JOIN content.asset a ON a.id = v.asset
        WHERE (d.card_version,d.revision,d.hash) = (v.id,v.snapshot_revision,digest)
          AND v.lifecycle = 'published' AND start - 'copy_from' = flags || jsonb_build_object(
              'title',d.fields->'title','content_class',d.fields->'content_class',
              'age_min_months',d.fields->'age_min_months','age_max_months',d.fields->'age_max_months')
          AND flags = jsonb_build_object('placeholder',a.placeholder,'synthetic',a.synthetic);
    ELSE
        INSERT INTO content.card(id,permanent_placeholder,serving_hold)
        VALUES (parent,(start->>'placeholder')::boolean,false);
        PERFORM content.lock_card(parent);
        fields := start - ARRAY['placeholder','synthetic'] || jsonb_build_object(
            'events','[]'::jsonb,'facets','[]'::jsonb,'contexts','[]'::jsonb,'exclusions','[]'::jsonb,
            'red_flags','[]'::jsonb,'techniques','[]'::jsonb,'claims','[]'::jsonb,'conditions','[]'::jsonb,
            'variants','[]'::jsonb,'adaptations','[]'::jsonb,'examples','[]'::jsonb,'incompatible_cards','[]'::jsonb);
    END IF;
    RETURN content.new_draft(parent,number,fields,digest,(start->>'placeholder')::boolean,
                            (start->>'synthetic')::boolean,author,'create');
END;
$$;

CREATE FUNCTION content.save_card(expected jsonb, fields jsonb, digest bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    author uuid := content.actor('author');
    v content.card_version;
BEGIN
    PERFORM pg_advisory_xact_lock_shared(70408,0);
    v := content.guarded_card(expected);
    IF v.lifecycle <> 'draft' OR fields - ARRAY['title','content_class','age_min_months','age_max_months',
        'situation_version_id','events','facets','contexts','exclusions','red_flags','techniques','programme',
        'licence','disclosure','claims','conditions','variants','adaptations','examples','incompatible_cards',
        'goal_template_version_id','notes'] <> '{}' OR NOT fields ?& ARRAY['title','content_class',
        'age_min_months','age_max_months','events','facets','contexts','exclusions','red_flags','techniques',
        'claims','conditions','variants','adaptations','examples','incompatible_cards']
    THEN RAISE check_violation; END IF;
    INSERT INTO content.contributor VALUES (v.id,author,clock_timestamp()) ON CONFLICT DO NOTHING;
    UPDATE content.asset SET hash = digest WHERE id = v.asset;
    UPDATE content.card_version SET revision = v.revision+1,snapshot_revision = v.revision+1 WHERE id = v.id;
    INSERT INTO content.draft_revision(card_version,revision,fields,hash)
        VALUES (v.id,v.revision+1,fields,digest);
    PERFORM content.audit_card(v.id,'edit','draft',author,NULL);
END;
$$;

DROP TRIGGER card_detail ON content.card_embedding;
CREATE FUNCTION content.search_evidence() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM content.card_version v JOIN content.asset a ON a.id = v.asset
        WHERE v.id = NEW.card_version AND ((v.revision IS NULL AND v.lifecycle = 'draft')
            OR (current_user = 'content_writer' AND v.revision IS NOT NULL AND v.lifecycle = 'approved'
                AND a.approval_state = 'approved' AND a.hash = NEW.reviewed_hash))
    ) THEN RAISE check_violation USING CONSTRAINT = 'search_evidence'; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER search_evidence BEFORE INSERT ON content.card_embedding
    FOR EACH ROW EXECUTE FUNCTION content.search_evidence();
CREATE TRIGGER search_evidence BEFORE INSERT ON content.card_search
    FOR EACH ROW EXECUTE FUNCTION content.search_evidence();

CREATE FUNCTION content.attach_search(v content.card_version, fields jsonb, search jsonb) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    digest bytea := decode(search->>'hash','hex');
    input_digest bytea := decode(search->>'input_hash','hex');
BEGIN
    IF search IS NULL OR search - ARRAY['hash','model','input_hash','embedding'] <> '{}'
       OR NOT search ?& ARRAY['hash','model','input_hash','embedding']
       OR octet_length(input_digest) IS DISTINCT FROM 32
       OR jsonb_typeof(search->'embedding') IS DISTINCT FROM 'array'
    THEN RAISE check_violation; END IF;
    INSERT INTO content.card_search(card_version,reviewed_hash,document)
    SELECT v.id,digest,to_tsvector('pg_catalog.simple',fields->>'title' || ' ' ||
        coalesce((SELECT string_agg(c->>'wording',' ') FROM jsonb_array_elements(fields->'claims') c),''));
    INSERT INTO content.card_embedding(id,card_version,model_version,embedding,reviewed_hash,input_hash)
        VALUES (gen_random_uuid(),v.id,(search->>'model')::bigint,
                (search->>'embedding')::extensions.vector,digest,input_digest);
END;
$$;

-- DECISION_PENDING: D17 every withdrawal is material. An unclassified
-- expiry has no notice until a reviewer makes a classification.
CREATE FUNCTION content.withdraw_card(v content.card_version, action text, actor_id uuid,
    why text, class text, replacement uuid, finding boolean) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    previous content.withdrawal_decision;
    other_card uuid;
    event_id uuid;
BEGIN
    IF action IN ('classify','confirm_class') THEN
        SELECT w.* INTO STRICT previous FROM content.withdrawal_decision w
            JOIN content.content_transition t ON t.id = w.id
            WHERE w.card_version = v.id ORDER BY t.revision DESC LIMIT 1;
        IF action = 'confirm_class' AND (previous.classification <> class OR
            EXISTS (SELECT FROM content.content_transition WHERE id = previous.id AND reason = 'confirm_class'))
        THEN RAISE check_violation; END IF;
        IF (previous.classification LIKE 'expired_%') <> (class LIKE 'expired_%')
        THEN RAISE check_violation; END IF;
        replacement := previous.cross_card_replacement;
        IF action = 'confirm_class' THEN finding := previous.changes_step; END IF;
    ELSIF replacement IS NOT NULL THEN
        SELECT card INTO STRICT other_card FROM content.card_version WHERE id = replacement;
        IF v.id = replacement THEN RAISE check_violation; END IF;
    END IF;
    IF (action = 'expire') <> (class = 'expired_unclassified')
        OR (action IN ('withdraw','replace') AND class LIKE 'expired_%')
    THEN RAISE check_violation; END IF;
    IF v.lifecycle = 'published' THEN
        DELETE FROM content.card_search WHERE card_version = v.id;
    END IF;
    UPDATE content.card_version SET lifecycle = 'withdrawn',revision = v.revision+1,
        replacement_version = CASE WHEN other_card = v.card THEN replacement ELSE v.replacement_version END
    WHERE id = v.id;
    PERFORM content.audit_card(v.id,action,v.lifecycle,actor_id,why);
    SELECT id INTO STRICT event_id FROM content.content_transition
        WHERE card_version = v.id AND revision = v.revision+1;
    INSERT INTO content.withdrawal_decision(id,card_version,prior,classification,cross_card_replacement,changes_step)
    VALUES (event_id,v.id,previous.id,class,CASE WHEN other_card = v.card THEN NULL ELSE replacement END,finding);
    PERFORM content.enqueue(v.id,action);
END;
$$;

CREATE FUNCTION content.move_card(request jsonb, search jsonb DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    actor_id uuid := content.actor();
    action text := request->>'action';
    class text := request->>'classification';
    why text := request->>'reason';
    finding boolean := (request->>'changes_step')::boolean;
    due date := (request->>'review_date')::date;
    v content.card_version := content.guarded_card(request->'expected');
    predecessor content.card_version;
    draft content.draft_revision;
    frozen content.review_snapshot;
    approval content.review_approval;
    clinical boolean;
    reviewer boolean;
    publisher boolean;
    target_state text;
    allowed text[] := ARRAY['action','expected'];
    decision_time timestamptz := clock_timestamp();
BEGIN
    SELECT * INTO STRICT draft FROM content.draft_revision
        WHERE (card_version,revision) = (v.id,v.snapshot_revision);
    SELECT 'clinical_reviewer' = ANY(permissions) AND (draft.fields->>'content_class')::int = ANY(review_classes),
        ('reviewer' = ANY(permissions) OR 'clinical_reviewer' = ANY(permissions))
            AND (draft.fields->>'content_class')::int = ANY(review_classes),
        'publisher' = ANY(permissions)
    INTO STRICT clinical,reviewer,publisher FROM content.current_staff();
    IF NOT coalesce(CASE
        WHEN action = 'submit' THEN content.actor('author') = actor_id
        WHEN action IN ('request_changes','approve') THEN clinical
        WHEN action = 'classify' THEN reviewer
        WHEN action = 'return_to_draft' THEN clinical OR publisher
        WHEN action = 'withdraw' THEN reviewer OR publisher
        WHEN action = 'publish' THEN publisher
        WHEN action = 'confirm_class' THEN CASE WHEN class IN ('safety','evidence') THEN clinical ELSE publisher END
        ELSE false END,false)
    THEN RAISE insufficient_privilege; END IF;
    IF action IN ('submit','request_changes','return_to_draft','withdraw','classify','confirm_class')
    THEN allowed := allowed || ARRAY['reason']; END IF;
    IF action IN ('withdraw','classify','confirm_class','approve','publish')
    THEN allowed := allowed || ARRAY['classification']; END IF;
    IF action IN ('approve','classify') THEN allowed := allowed || ARRAY['changes_step']; END IF;
    IF action = 'approve' THEN allowed := allowed || ARRAY['review_date']; END IF;
    IF action = 'withdraw' THEN allowed := allowed || ARRAY['replacement_id']; END IF;
    IF action = 'publish' THEN allowed := allowed || ARRAY['replaces']; END IF;
    IF request - allowed <> '{}' OR (action <> 'publish' AND search IS NOT NULL)
        OR (request ? 'reason' AND NOT coalesce(why ~ '[^[:space:]]',false))
        OR (request ? 'classification' AND class IS NULL)
        OR (action IN ('withdraw','classify','confirm_class') AND class IS NULL)
        OR (action IN ('approve','publish') AND class LIKE 'expired_%')
    THEN RAISE check_violation; END IF;
    IF NOT (CASE action
        WHEN 'submit' THEN v.lifecycle='draft'
        WHEN 'approve' THEN v.lifecycle='in_review'
        WHEN 'request_changes' THEN v.lifecycle='in_review'
        WHEN 'publish' THEN v.lifecycle='approved'
        WHEN 'return_to_draft' THEN v.lifecycle='approved'
        WHEN 'withdraw' THEN v.lifecycle='published'
        ELSE v.lifecycle='withdrawn' END)
    THEN RAISE check_violation; END IF;
    IF action IN ('withdraw','classify','confirm_class') THEN
        PERFORM content.withdraw_card(v,action,actor_id,why,class,(request->>'replacement_id')::uuid,finding);
        RETURN;
    END IF;
    IF action IN ('submit','approve','publish') THEN
        PERFORM content.validate_snapshot(v.id,v.snapshot_revision,draft.fields);
    END IF;
    IF action IN ('approve','publish') THEN
        SELECT * INTO STRICT frozen FROM content.review_snapshot WHERE (card_version,cycle) = (v.id,v.cycle);
        IF (frozen.revision,frozen.hash) <> (v.snapshot_revision,draft.hash)
           OR content.blocked(v.id) IS DISTINCT FROM false
           OR NOT EXISTS (SELECT FROM content.asset a WHERE a.id = v.asset AND a.hash = draft.hash
                          AND NOT a.synthetic AND NOT a.placeholder)
        THEN RAISE check_violation; END IF;
        SELECT * INTO predecessor FROM content.card_version WHERE card = v.card AND lifecycle = 'published';
        IF (predecessor.id IS NULL) <> (class IS NULL) OR
            (predecessor.id IS NOT NULL AND v.version <= predecessor.version)
        THEN RAISE check_violation; END IF;
        IF class IS NOT NULL AND class NOT IN ('superseded_minor','superseded_material','safety','evidence','error')
        THEN RAISE check_violation; END IF;
    END IF;
    IF action = 'submit' THEN
        INSERT INTO content.review_snapshot(card_version,cycle,revision,hash,contributors)
        SELECT v.id,v.cycle,v.snapshot_revision,draft.hash,array_agg(staff_id ORDER BY staff_id)
        FROM content.contributor WHERE card_version = v.id;
        target_state := 'in_review';
    ELSIF action = 'approve' THEN
        -- DECISION_PENDING: D15 excludes every contributor. D26 has zero grace.
        IF actor_id = ANY(frozen.contributors) OR EXISTS (
            SELECT FROM content.contributor WHERE card_version = v.id AND staff_id = actor_id)
        THEN RAISE insufficient_privilege; END IF;
        IF due IS NULL OR due <= (clock_timestamp() AT TIME ZONE 'UTC')::date THEN RAISE check_violation; END IF;
        INSERT INTO content.review_approval(card_version,cycle,reviewer,role,review_date,approved_at,
                                             predecessor_id,proposed_class,changes_step)
        VALUES (v.id,v.cycle,actor_id,'clinical_reviewer',due,decision_time,predecessor.id,class,finding);
        target_state := 'approved';
    ELSIF action = 'publish' THEN
        SELECT * INTO STRICT approval FROM content.review_approval WHERE (card_version,cycle) = (v.id,v.cycle);
        IF approval.predecessor_id IS DISTINCT FROM predecessor.id THEN
            RAISE serialization_failure USING MESSAGE='stale_version';
        END IF;
        IF NOT content.valid_signer(approval.reviewer,(draft.fields->>'content_class')::integer)
        THEN RAISE insufficient_privilege; END IF;
        IF approval.review_date <= (clock_timestamp() AT TIME ZONE 'UTC')::date
           OR (approval.reviewer,approval.review_date) <> (v.reviewer_id,v.review_date)
        THEN RAISE check_violation; END IF;
        IF predecessor.id IS NOT NULL THEN
            IF NOT request ? 'replaces' OR (request->'replaces'->>'version_id')::uuid IS DISTINCT FROM predecessor.id
                THEN RAISE serialization_failure USING MESSAGE = 'stale_version'; END IF;
            PERFORM content.guarded_card(request->'replaces');
            -- Safety and evidence remain proposals pending clinical confirmation.
            IF class IS DISTINCT FROM approval.proposed_class AND
               (class IN ('safety','evidence') OR approval.proposed_class IN ('safety','evidence')
                OR class='superseded_minor')
                THEN RAISE insufficient_privilege; END IF;
            PERFORM content.withdraw_card(predecessor,'replace',actor_id,NULL,class,v.id,approval.changes_step);
        ELSIF request ? 'replaces' THEN RAISE serialization_failure USING MESSAGE = 'stale_version';
        END IF;
        PERFORM content.attach_search(v,draft.fields,search);
        target_state := 'published';
    ELSE
        target_state := 'draft';
    END IF;
    IF action IN ('approve','return_to_draft') THEN
        UPDATE content.asset SET
            approval_state = CASE WHEN action = 'approve' THEN 'approved' ELSE 'unapproved' END,
            approver_role = CASE WHEN action = 'approve' THEN 'clinical_reviewer' END,
            approver_staff_id = CASE WHEN action = 'approve' THEN actor_id END,
            approved_at = CASE WHEN action = 'approve' THEN decision_time END,
            review_date = CASE WHEN action = 'approve' THEN due END
        WHERE id = v.asset OR id IN (
            SELECT asset FROM content.card_claim WHERE (card_version,revision) = (v.id,v.snapshot_revision)
            UNION ALL SELECT asset FROM content.card_example WHERE (card_version,revision) = (v.id,v.snapshot_revision));
    END IF;
    UPDATE content.card_version SET lifecycle = target_state, revision = v.revision+1,
        cycle = v.cycle + CASE WHEN target_state = 'draft' THEN 1 ELSE 0 END,
        reviewer_id = CASE WHEN action = 'approve' THEN actor_id WHEN target_state <> 'draft' THEN v.reviewer_id END,
        review_date = CASE WHEN action = 'approve' THEN due WHEN target_state <> 'draft' THEN v.review_date END
    WHERE id = v.id;
    PERFORM content.audit_card(v.id,action,v.lifecycle,actor_id,why);
END;
$$;

CREATE FUNCTION content.expire_card(version_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v content.card_version;
BEGIN
    SELECT * INTO v FROM content.card_version WHERE id = version_id;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM content.lock_card(v.card);
    SELECT * INTO STRICT v FROM content.card_version WHERE id = version_id;
    IF v.revision IS NULL OR v.lifecycle <> 'published' OR v.review_date > (clock_timestamp() AT TIME ZONE 'UTC')::date
    THEN RETURN false; END IF;
    PERFORM content.withdraw_card(v,'expire',NULL,NULL,'expired_unclassified',NULL,NULL);
    -- Check while the narrow owner is still active, before switching back to worker.
    SET CONSTRAINTS content.require_card_audit IMMEDIATE;
    SET CONSTRAINTS content.require_card_audit DEFERRED;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION content.guarded_card(jsonb),
    content.new_draft(uuid,integer,jsonb,bytea,boolean,boolean,uuid,text),
    content.attach_search(content.card_version,jsonb,jsonb),
    content.withdraw_card(content.card_version,text,uuid,text,text,uuid,boolean)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content.guarded_card(jsonb),
    content.new_draft(uuid,integer,jsonb,bytea,boolean,boolean,uuid,text),
    content.attach_search(content.card_version,jsonb,jsonb),
    content.withdraw_card(content.card_version,text,uuid,text,text,uuid,boolean)
TO content_writer;

REVOKE ALL ON FUNCTION content.create_card(jsonb,bytea),content.save_card(jsonb,jsonb,bytea),
    content.move_card(jsonb,jsonb),content.expire_card(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content.create_card(jsonb,bytea),content.save_card(jsonb,jsonb,bytea),
    content.move_card(jsonb,jsonb) TO staff_runtime;
GRANT EXECUTE ON FUNCTION content.expire_card(uuid) TO worker_runtime;
ALTER FUNCTION content.create_card(jsonb,bytea) OWNER TO content_writer;
ALTER FUNCTION content.save_card(jsonb,jsonb,bytea) OWNER TO content_writer;
ALTER FUNCTION content.move_card(jsonb,jsonb) OWNER TO content_writer;
ALTER FUNCTION content.expire_card(uuid) OWNER TO content_writer;

CREATE INDEX expiry_candidates ON content.card_version(review_date,card)
    WHERE lifecycle='published' AND revision IS NOT NULL;
CREATE FUNCTION content.expire_overdue(batch_size integer) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE vid uuid; expired integer:=0; parents uuid[]; due_versions uuid[];
BEGIN
    IF batch_size IS NULL OR batch_size NOT BETWEEN 1 AND 100 THEN RAISE check_violation; END IF;
    -- Pick the oldest first, then acquire parent locks in canonical order.
    SELECT array_agg(card),array_agg(id) INTO parents,due_versions FROM (
        SELECT id,card FROM content.card_version WHERE lifecycle='published' AND revision IS NOT NULL
          AND review_date<=(clock_timestamp() AT TIME ZONE 'UTC')::date
        ORDER BY review_date,card LIMIT batch_size
    ) due;
    IF parents IS NULL THEN RETURN 0; END IF;
    PERFORM content.lock_cards(parents);
    FOREACH vid IN ARRAY due_versions LOOP
        IF content.expire_card(vid) THEN expired:=expired+1; END IF;
    END LOOP;
    RETURN expired;
END;
$$;
GRANT EXECUTE ON FUNCTION content.expire_overdue(integer) TO worker_runtime;
ALTER FUNCTION content.expire_overdue(integer) OWNER TO content_writer;

ALTER TABLE content.card_claim ADD FOREIGN KEY(card_version,revision) REFERENCES content.draft_revision;
ALTER TABLE content.card_condition ADD FOREIGN KEY(card_version,revision) REFERENCES content.draft_revision;
ALTER TABLE content.card_example ADD FOREIGN KEY(card_version,revision) REFERENCES content.draft_revision;
CREATE FUNCTION content.snapshot_details() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE f jsonb:=NEW.fields; x jsonb; a content.asset; ev uuid; aid uuid;
        sid uuid; rid uuid; paired uuid; qid uuid; fid uuid;
BEGIN
    SELECT * INTO STRICT a FROM content.asset WHERE id=NEW.card_version;
    IF f ? 'situation_version_id' AND NOT EXISTS(SELECT FROM content.situation_revision
        WHERE id=(f->>'situation_version_id')::uuid) THEN RAISE foreign_key_violation; END IF;
    IF f ? 'goal_template_version_id' THEN
        PERFORM FROM content.asset WHERE id=(f->>'goal_template_version_id')::uuid
            AND kind='goal_template' FOR SHARE;
        IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
        INSERT INTO content.contributor SELECT NEW.card_version,actor,clock_timestamp()
            FROM content.asset_decision WHERE asset IN (
                SELECT prior.id FROM content.asset prior JOIN content.asset chosen USING(asset_id)
                WHERE chosen.id=(f->>'goal_template_version_id')::uuid AND prior.version<=chosen.version)
            AND action IN ('create','edit') ON CONFLICT DO NOTHING;
    END IF;
    FOR x IN SELECT value FROM jsonb_array_elements(f->'claims') LOOP
        ev:=gen_random_uuid(); aid:=gen_random_uuid();
        IF x ? 'evidence' THEN
            sid:=(x#>>'{evidence,source_version_id}')::uuid;
            PERFORM FROM content.source_revision WHERE id=sid FOR SHARE;
            SELECT id INTO STRICT rid FROM content.rights_revision WHERE source_id=sid
                ORDER BY sequence DESC LIMIT 1;
            INSERT INTO content.evidence(id,source_id,rights_id,passage,location)
            VALUES(ev,sid,rid,x#>>'{evidence,passage}',x#>>'{evidence,location}');
        ELSIF (x->>'uses_disclosure')::boolean AND f->>'content_class'='3'
            AND coalesce(btrim(f->>'disclosure'),'')<>'' THEN
            INSERT INTO content.evidence(id,disclosure) VALUES(ev,f->>'disclosure');
        ELSE CONTINUE; -- incomplete fields stay in the Draft, never pass submission
        END IF;
        INSERT INTO content.asset(id,asset_id,kind,version,hash,placeholder,synthetic,approval_state)
            VALUES(aid,aid,'claim',1,sha256(convert_to(x::text,'UTF8')),a.placeholder,a.synthetic,'unapproved');
        INSERT INTO content.card_claim(id,card_version,asset,claim_type,variant,wording,locked,evidence_ref,revision,number)
            VALUES(gen_random_uuid(),NEW.card_version,aid,x->>'kind',x->>'variant',x->>'wording',
                (x->>'locked')::boolean,ev,NEW.revision,(x->>'number')::integer);
    END LOOP;
    FOR x IN SELECT value FROM jsonb_array_elements(f->'examples') LOOP
        aid:=gen_random_uuid();
        INSERT INTO content.asset(id,asset_id,kind,version,hash,placeholder,synthetic,approval_state)
            VALUES(aid,aid,'example',1,sha256(convert_to(x::text,'UTF8')),a.placeholder,a.synthetic,'unapproved');
        INSERT INTO content.card_example(id,card_version,asset,wording,revision)
            VALUES(gen_random_uuid(),NEW.card_version,aid,x#>>'{}',NEW.revision);
    END LOOP;
    FOR x IN SELECT value FROM jsonb_array_elements(f->'conditions') LOOP
        qid:=(x->>'question_version_id')::uuid;
        PERFORM pg_advisory_xact_lock_shared(hashtextextended(qid::text,0));
        SELECT fact INTO STRICT fid FROM content.question_version WHERE id=qid
            AND fact_revision=(x->>'fact_version_id')::uuid;
        SELECT id INTO paired FROM content.card_claim WHERE card_version=NEW.card_version AND revision=NEW.revision
            AND number=(x->>'caution_claim')::int AND claim_type IN ('caution','exclusion') AND locked;
        INSERT INTO content.card_condition(id,card_version,class,fact,question_version,exclusion,caution_claim,
              revision,number,operator,operand,plain_words)
        VALUES(gen_random_uuid(),NEW.card_version,x->>'kind',fid,qid,(x->>'exclusion')::boolean,paired,
              NEW.revision,(x->>'number')::int,x->>'operator',x->'value',x->>'plain_words');
        INSERT INTO content.contributor
            SELECT NEW.card_version,actor,clock_timestamp() FROM content.asset_decision
            WHERE asset IN (SELECT prior.id FROM content.asset prior JOIN content.asset chosen USING(asset_id)
                WHERE chosen.id=qid AND prior.version<=chosen.version) AND action IN ('create','edit') ON CONFLICT DO NOTHING;
    END LOOP;
    RETURN NEW;
END;
$$;
CREATE TRIGGER snapshot_details AFTER INSERT ON content.draft_revision
    FOR EACH ROW EXECUTE FUNCTION content.snapshot_details();

CREATE FUNCTION content.validate_snapshot(vid uuid, rev bigint, f jsonb, importing boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF EXISTS (SELECT FROM content.card_condition c
        JOIN content.question_version q ON q.id=c.question_version
        JOIN content.fact_revision r ON r.id=q.fact_revision
        WHERE (c.card_version,c.revision)=(vid,rev) AND NOT coalesce(
          CASE WHEN c.operator='exists' THEN c.operand='null'
               WHEN r.value_type='number' THEN c.operator IN ('gte','lte','eq') AND jsonb_typeof(c.operand)='number'
               WHEN r.value_type='boolean' THEN c.operator='eq' AND jsonb_typeof(c.operand)='boolean'
               WHEN r.value_type='code' THEN c.operator='eq' AND jsonb_typeof(c.operand)='string'
               WHEN r.value_type='list' THEN c.operator='in' AND jsonb_typeof(c.operand)='array'
                  AND jsonb_array_length(c.operand)>=2 AND NOT EXISTS (
                    SELECT FROM jsonb_array_elements(c.operand) o WHERE jsonb_typeof(o)<>'string')
          END,false)) THEN RAISE check_violation USING CONSTRAINT='condition_type'; END IF;
    IF f ? 'goal_template_version_id' AND NOT importing AND NOT EXISTS (
        SELECT FROM content.asset WHERE id=(f->>'goal_template_version_id')::uuid AND kind='goal_template'
          AND approval_state='approved' AND NOT placeholder AND NOT synthetic
          AND review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date)
    THEN RAISE check_violation USING CONSTRAINT='template_approval'; END IF;
    IF NOT coalesce((f->>'age_min_months')::int BETWEEN 60 AND (f->>'age_max_months')::int
        AND (f->>'age_max_months')::int<=191 AND (f->>'content_class')::int BETWEEN 1 AND 5
        AND btrim(f->>'title')<>'' AND btrim(f->>'licence')<>''
        AND (f->>'content_class'<>'3' OR btrim(f->>'disclosure')<>'')
        AND jsonb_array_length(f->'examples')>0
        AND NOT EXISTS(SELECT FROM jsonb_array_elements_text(f->'examples') e WHERE coalesce(btrim(e),'')='')
        AND NOT EXISTS(SELECT FROM jsonb_array_elements(f->'claims') c
            WHERE (c ? 'evidence') IS NOT DISTINCT FROM (c->>'uses_disclosure')::boolean
                OR NOT EXISTS(SELECT FROM jsonb_array_elements(f->'variants') r
                    WHERE r->>'variant'=c->>'variant'))
        AND NOT EXISTS(SELECT FROM jsonb_array_elements(f->'variants') r,
            LATERAL jsonb_array_elements_text(r->'conditions') n WHERE NOT EXISTS(
            SELECT FROM content.card_condition WHERE card_version=vid AND revision=rev AND number=n::integer))
        AND EXISTS(SELECT FROM jsonb_array_elements(f->'variants') x WHERE x->>'variant'='general'
                    AND x->'conditions'='[]')
        AND (SELECT count(*) FROM content.card_claim WHERE (card_version,revision)=(vid,rev))
            =jsonb_array_length(f->'claims')
        AND EXISTS(SELECT FROM content.card_claim WHERE (card_version,revision)=(vid,rev)
            AND claim_type='action' AND locked AND variant='general')
        AND NOT EXISTS(SELECT FROM content.card_claim WHERE (card_version,revision)=(vid,rev)
            AND ((claim_type IN ('action','caution','exclusion') AND NOT locked) OR btrim(wording)=''))
        AND NOT EXISTS(SELECT FROM content.card_condition c JOIN content.question_version q ON q.id=c.question_version
            JOIN content.asset a ON a.id=q.asset WHERE (c.card_version,c.revision)=(vid,rev)
            AND NOT importing AND (c.class='safety_critical' OR EXISTS(SELECT FROM content.card_version
                WHERE id=vid AND lifecycle<>'draft'))
            AND (a.approval_state<>'approved' OR a.review_date IS NULL
                OR a.review_date<=(clock_timestamp() AT TIME ZONE 'UTC')::date OR a.placeholder OR a.synthetic)),false)
    THEN RAISE check_violation USING CONSTRAINT='invalid_snapshot'; END IF;
END;
$$;


-- SR-09 G8. Jobs are card scoped. Only the bounded worker functions below
-- can claim or acknowledge them. A lost worker's lease can be reclaimed.
CREATE FUNCTION content.enqueue(vid uuid, why text) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    INSERT INTO content.reconciliation_request(event_id,card,version,cause)
    SELECT t.id,v.card,v.id,why FROM content.card_version v JOIN content.content_transition t
      ON (v.id,v.revision)=(t.card_version,t.revision) WHERE v.id=vid;
    IF NOT FOUND THEN RAISE check_violation; END IF;
END;
$$;
CREATE FUNCTION content.claim_reconciliation()
RETURNS TABLE(event_id uuid,card uuid,version uuid,cause text,token uuid)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    UPDATE content.reconciliation_request q SET token=gen_random_uuid(),claimed_at=clock_timestamp()
    WHERE q.event_id=(SELECT r.event_id FROM content.reconciliation_request r
        WHERE r.completed_at IS NULL AND (r.claimed_at IS NULL OR r.claimed_at<now()-interval '5 minutes')
        ORDER BY r.created_at,r.event_id FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING q.event_id,q.card,q.version,q.cause,q.token
$$;
CREATE FUNCTION content.finish_reconciliation(uuid,uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    UPDATE content.reconciliation_request SET completed_at=clock_timestamp()
    WHERE event_id=$1 AND token=$2 AND completed_at IS NULL;
    IF NOT FOUND THEN RAISE check_violation; END IF;
END;
$$;
GRANT EXECUTE ON FUNCTION content.claim_reconciliation(),content.finish_reconciliation(uuid,uuid) TO worker_runtime;
ALTER FUNCTION content.claim_reconciliation() OWNER TO content_writer;
ALTER FUNCTION content.finish_reconciliation(uuid,uuid) OWNER TO content_writer;

-- An all-version issue also covers cards created after the issue was recorded.
-- The public-facing result is one boolean, never the text of a decision.
CREATE FUNCTION content.blocked(vid uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce((SELECT c.serving_hold OR EXISTS (
        SELECT FROM content.serving_restriction h WHERE h.card=v.card
        AND NOT EXISTS (SELECT FROM content.resolution r WHERE r.restriction=h.id)
        AND (h.all_versions OR EXISTS (SELECT FROM content.restriction_version x
            WHERE x.restriction=h.id AND x.version=v.id)))
        OR EXISTS (
            SELECT FROM content.evidence e WHERE e.source_id IS NOT NULL
            AND (EXISTS (SELECT FROM content.draft_revision d
                 WHERE (d.card_version,d.revision)=(v.id,v.snapshot_revision)
                   AND e.situation=(d.fields->>'situation_version_id')::uuid)
              OR EXISTS (SELECT FROM content.card_claim cl
                 WHERE (cl.card_version,cl.revision)=(v.id,v.snapshot_revision)
                   AND cl.checked_evidence=e.id))
            AND (SELECT rr.decision->>'decision' FROM content.rights_revision rr
                 WHERE rr.source_id=e.source_id ORDER BY rr.sequence DESC LIMIT 1)
                 IS DISTINCT FROM 'cleared')
        FROM content.card_version v JOIN content.card c ON c.id=v.card WHERE v.id=vid),true)
$$;
GRANT EXECUTE ON FUNCTION content.blocked(uuid) TO app_runtime,staff_runtime;
ALTER FUNCTION content.blocked(uuid) OWNER TO content_writer;

CREATE FUNCTION content.restrict_card(parent uuid,who uuid,why text,covered uuid[],
    issue_key text DEFAULT NULL, fingerprint bytea DEFAULT NULL) RETURNS uuid
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE hid uuid:=gen_random_uuid();
BEGIN
    IF cardinality(covered)=0 THEN RAISE check_violation; END IF;
    INSERT INTO content.serving_restriction(id,card,origin,issue,source_hash,reason,actor,all_versions)
    VALUES(hid,parent,CASE WHEN issue_key IS NULL THEN 'clinician' ELSE 'import' END,
           issue_key,fingerprint,why,who,covered IS NULL);
    IF covered IS NULL THEN
        -- Preserve an independent, flag-only stop before projecting our own.
        INSERT INTO content.serving_restriction(id,card,origin,reason,all_versions)
        SELECT gen_random_uuid(),parent,'external',c.reason,true FROM content.card c
        WHERE c.id=parent AND c.serving_hold AND NOT EXISTS (
            SELECT FROM content.serving_restriction h WHERE h.card=parent AND h.id<>hid AND h.all_versions AND h.origin<>'rights'
              AND NOT EXISTS (SELECT FROM content.resolution r WHERE r.restriction=h.id));
        UPDATE content.card SET serving_hold=true,reason=coalesce(reason,'review'),lifting_reviewer_id=NULL
            WHERE id=parent AND NOT serving_hold;
    ELSE
        IF (SELECT count(*) FROM content.card_version WHERE card=parent AND id=ANY(covered))
            <> cardinality(covered) THEN RAISE check_violation; END IF;
        -- Later versions only arise by copying within this identity. Keep
        -- earlier siblings covered too when they share reviewed wording.
        INSERT INTO content.restriction_version
        SELECT hid,parent,dest.id FROM content.card_version dest
        WHERE dest.card=parent AND EXISTS (
            SELECT FROM content.card_version src WHERE src.id=ANY(covered)
              AND (dest.version>=src.version OR EXISTS (
                  SELECT FROM content.card_claim a JOIN content.card_claim b ON a.wording=b.wording
                  WHERE (a.card_version,a.revision)=(src.id,src.snapshot_revision)
                    AND (b.card_version,b.revision)=(dest.id,dest.snapshot_revision))));
    END IF;
    RETURN hid;
END;
$$;

-- The normal projection only raises a false flag. A second positive
-- write while it is raised is an independent cause, even for the same reason.
CREATE FUNCTION content.preserve_external_hold() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    INSERT INTO content.serving_restriction(id,card,origin,reason,all_versions)
        VALUES(gen_random_uuid(),NEW.id,'external',NEW.reason,true);
    RETURN NULL;
END;
$$;
CREATE TRIGGER preserve_external_hold AFTER UPDATE OF serving_hold,reason ON content.card
    FOR EACH ROW WHEN (OLD.serving_hold AND NEW.serving_hold)
    EXECUTE FUNCTION content.preserve_external_hold();

CREATE FUNCTION content.hold_card(expected jsonb, why text, covered uuid[], lift uuid, action text)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    who uuid:=content.actor('clinical_reviewer');
    v content.card_version:=content.guarded_card(expected);
    item content.card_version;
    hid uuid;
BEGIN
    IF action='hold' AND lift IS NULL AND (covered IS NULL OR v.id=ANY(covered)) THEN
        hid:=content.restrict_card(v.card,who,why,covered);
    ELSIF action='lift_hold' AND covered IS NULL AND EXISTS (
        SELECT FROM content.serving_restriction h WHERE h.id=lift AND h.card=v.card AND
        (h.all_versions OR EXISTS(SELECT FROM content.restriction_version WHERE restriction=lift AND version=v.id))
    ) THEN
        IF EXISTS (SELECT FROM content.serving_restriction WHERE id=lift AND origin='rights')
        THEN RAISE insufficient_privilege; END IF;
        IF EXISTS(SELECT FROM content.contributor c JOIN content.card_version cv ON cv.id=c.card_version
            WHERE cv.card=v.card AND c.staff_id=who) THEN RAISE insufficient_privilege; END IF;
        hid:=lift;
        INSERT INTO content.resolution(restriction,actor,reason,reviewed_version,revision)
            VALUES(lift,who,why,v.id,v.revision);
        IF EXISTS (SELECT FROM content.serving_restriction WHERE id=lift AND all_versions)
            AND NOT EXISTS(SELECT FROM content.serving_restriction h WHERE h.card=v.card AND h.all_versions AND h.origin<>'rights'
              AND NOT EXISTS (SELECT FROM content.resolution r WHERE r.restriction=h.id)) THEN
            UPDATE content.card SET serving_hold=false,reason=NULL,lifting_reviewer_id=who WHERE id=v.card;
        END IF;
    ELSE RAISE check_violation; END IF;
    FOR item IN SELECT * FROM content.card_version WHERE card=v.card AND revision IS NOT NULL ORDER BY id
    LOOP
        UPDATE content.card_version SET revision=revision+1 WHERE id=item.id;
        PERFORM content.audit_card(item.id,action,item.lifecycle,who,why);
        PERFORM content.enqueue(item.id,action);
    END LOOP;
    RETURN hid;
END;
$$;
GRANT EXECUTE ON FUNCTION content.hold_card(jsonb,text,uuid[],uuid,text) TO staff_runtime;
ALTER FUNCTION content.hold_card(jsonb,text,uuid[],uuid,text) OWNER TO content_writer;

-- Card-level rights stops are separate from clinical resolution. The ledger
-- itself gates all versions, including future copies. Never invent a clinician
-- or clear a clinical projection while recording the founder's decision.
CREATE FUNCTION content.audit_rights_change(parent uuid, who uuid, why text) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE item content.card_version;
BEGIN
    FOR item IN SELECT * FROM content.card_version WHERE card=parent AND revision IS NOT NULL ORDER BY id LOOP
        UPDATE content.card_version SET revision=revision+1 WHERE id=item.id;
        PERFORM content.audit_card(item.id,'rights',item.lifecycle,who,why);
        PERFORM content.enqueue(item.id,'rights');
    END LOOP;
END;
$$;
GRANT EXECUTE ON FUNCTION content.audit_rights_change(uuid,uuid,text) TO content_writer;

CREATE FUNCTION content.stop_card_rights(parent uuid, why text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE who uuid:=content.actor('author'); stop_id uuid:=gen_random_uuid();
BEGIN
    IF NOT coalesce(why ~ '[^[:space:]]',false) OR length(why)>500 THEN RAISE check_violation; END IF;
    PERFORM content.lock_card(parent);
    INSERT INTO content.serving_restriction(id,card,origin,actor,reason,all_versions)
        VALUES(stop_id,parent,'rights',who,why,true);
    PERFORM content.audit_rights_change(parent,who,why);
    RETURN stop_id;
END;
$$;
GRANT EXECUTE ON FUNCTION content.stop_card_rights(uuid,text) TO staff_runtime;
ALTER FUNCTION content.stop_card_rights(uuid,text) OWNER TO content_writer;

CREATE FUNCTION content.clear_card_rights(stop_id uuid, decided date, proof text, why text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE parent uuid;
BEGIN
    IF decided IS NULL OR decided>(clock_timestamp() AT TIME ZONE 'UTC')::date
       OR NOT coalesce(proof ~ '[^[:space:]]' AND why ~ '[^[:space:]]',false)
       OR length(why)>500 THEN RAISE check_violation; END IF;
    SELECT card INTO parent FROM content.serving_restriction
        WHERE id=stop_id AND origin='rights' AND (placed_at AT TIME ZONE 'UTC')::date<=decided;
    IF NOT FOUND THEN RAISE check_violation; END IF;
    PERFORM content.lock_card(parent);
    INSERT INTO content.resolution(restriction,reason,decision_date,proof_ref,reviewed_version,revision)
        SELECT stop_id,why,decided,proof,id,revision FROM content.card_version
        WHERE card=parent AND revision IS NOT NULL ORDER BY version DESC LIMIT 1;
    IF NOT FOUND THEN RAISE check_violation; END IF;
    PERFORM content.audit_rights_change(parent,NULL,why);
    SET CONSTRAINTS content.require_card_audit IMMEDIATE;
    SET CONSTRAINTS content.require_card_audit DEFERRED;
END;
$$;
ALTER FUNCTION content.clear_card_rights(uuid,date,text,text) OWNER TO content_writer;
SET LOCAL ROLE content_writer;
GRANT EXECUTE ON FUNCTION content.clear_card_rights(uuid,date,text,text) TO migrator;
SET LOCAL ROLE migrator;

-- The prior gate still governs approval, draft exceptions and history. This
-- additional gate runs after it, under the same locks used by publication.
ALTER TABLE family.reply_card ADD COLUMN cited_revision bigint;
ALTER TABLE family.plan_card ADD COLUMN cited_revision bigint;
ALTER TABLE family.plan ADD COLUMN cited_revision bigint;
ALTER TABLE family.prompt ADD COLUMN cited_revision bigint;
CREATE FUNCTION family.pin_citation() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE vid uuid; v content.card_version;
BEGIN
    NEW.cited_revision:=NULL;
    IF TG_TABLE_NAME='prompt' THEN
        IF NEW.question_version IS NOT NULL THEN
            SELECT q.revision INTO NEW.cited_revision FROM content.question_version q WHERE q.id=NEW.question_version;
        END IF;
        RETURN NEW;
    END IF;
    IF TG_TABLE_NAME='plan' THEN vid:=NEW.owning_card_version; ELSE vid:=NEW.card_version; END IF;
    IF vid IS NULL THEN RETURN NEW; END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended(vid::text,0));
    SELECT * INTO v FROM content.card_version WHERE id=vid;
    IF NOT FOUND OR content.blocked(vid) OR (v.revision IS NOT NULL AND
        (v.lifecycle IN ('approved','withdrawn') OR (v.lifecycle='published' AND
        v.review_date <= (clock_timestamp() AT TIME ZONE 'UTC')::date))) THEN
        RAISE check_violation USING CONSTRAINT='citation_blocked';
    END IF;
    NEW.cited_revision:=v.snapshot_revision;
    RETURN NEW;
END;
$$;
ALTER TABLE content.question_version ADD COLUMN revision bigint;
CREATE TRIGGER pin_citation BEFORE INSERT ON family.reply_card FOR EACH ROW EXECUTE FUNCTION family.pin_citation();
CREATE TRIGGER pin_citation BEFORE INSERT ON family.plan_card FOR EACH ROW EXECUTE FUNCTION family.pin_citation();
CREATE TRIGGER pin_citation BEFORE INSERT ON family.plan FOR EACH ROW EXECUTE FUNCTION family.pin_citation();
CREATE TRIGGER pin_citation BEFORE INSERT ON family.prompt FOR EACH ROW EXECUTE FUNCTION family.pin_citation();


-- SR-18. Classification is operator data, never a checkbox chosen by the
-- author. Unregistered keys fail closed. All questions are clinical.
ALTER TABLE content.asset DROP CONSTRAINT asset_approver_role_check,
    ADD CHECK(approver_role IN ('reviewer','clinical_reviewer','editor','product_owner'));
CREATE TABLE content.asset_registry (
    key text PRIMARY KEY, kind text NOT NULL CHECK(kind IN
        ('question','template','goal_template','bundle_entry','rule','referral_contact')),
    category text NOT NULL CHECK(category IN ('clinical','product_copy')),
    CHECK(category='clinical' OR kind IN ('template','bundle_entry'))
);
CREATE POLICY registry_operator ON content.asset_registry TO migrator USING(true) WITH CHECK(true);

CREATE FUNCTION content.review_asset(vid uuid, action_name text, expected_revision bigint,
    expected_hash bytea, body jsonb, digest bytea, due date DEFAULT NULL, why text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE old_record content.asset_decision; who uuid:=content.actor(); required_role text;
    reg content.asset_registry; current_asset content.asset; target text; opt jsonb; pos integer:=0;
    previewed boolean; fr content.fact_revision; stable uuid; next_version bigint; key_name text; f jsonb;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(vid::text,0));
    SELECT * INTO old_record FROM content.asset_decision WHERE asset=vid ORDER BY revision DESC LIMIT 1;
    IF expected_revision IS DISTINCT FROM coalesce(old_record.revision,0)
        OR expected_hash IS DISTINCT FROM old_record.hash THEN RAISE serialization_failure; END IF;
    f:=CASE WHEN action_name IN ('create','edit') THEN body->'fields' ELSE old_record.fields END;
    key_name:=f->>'key';
    SELECT * INTO STRICT reg FROM content.asset_registry WHERE key=key_name;
    required_role:=CASE WHEN reg.category='clinical' THEN 'clinical_reviewer' ELSE 'product_owner' END;
    IF (f->>'category') IS DISTINCT FROM reg.category OR
       (old_record.asset IS NOT NULL AND old_record.fields->>'key' IS DISTINCT FROM key_name)
       OR (action_name NOT IN ('create','edit') AND (body IS NOT NULL OR digest IS DISTINCT FROM old_record.hash))
       OR (action_name IN ('request_changes','return_to_draft') AND coalesce(btrim(why),'')='')
    THEN RAISE check_violation; END IF;
    IF action_name IN ('create','edit','submit') THEN PERFORM content.actor('author');
    ELSIF action_name='return_to_draft' AND EXISTS (
        SELECT FROM content.current_staff() WHERE 'publisher'=ANY(permissions)) THEN NULL;
    ELSE PERFORM content.actor(required_role); END IF;

    IF reg.kind='question' AND action_name IN ('edit','return_to_draft') THEN
        -- A global preview period that ended before creation could never
        -- have exposed this question. Preserve every potentially cited one.
        SELECT EXISTS (SELECT FROM content.preview_exception WHERE question_version=vid)
            OR EXISTS (SELECT FROM content.setting_change s
                WHERE s.setting='draft_citation' AND s.enabled AND NOT EXISTS (
                    SELECT FROM content.setting_change off_switch JOIN content.asset_decision first_edit
                        ON first_edit.asset=vid AND first_edit.revision=1
                    WHERE off_switch.setting=s.setting AND off_switch.sequence>s.sequence
                      AND NOT off_switch.enabled AND off_switch.changed_at<first_edit.occurred_at))
        INTO previewed;
    END IF;
    IF action_name='create' AND old_record.asset IS NULL THEN
        IF body->>'kind' IS DISTINCT FROM reg.kind OR body - ARRAY['kind','placeholder','synthetic','fields','predecessor']<>'{}'
        THEN RAISE check_violation; END IF;
        PERFORM pg_advisory_xact_lock(70404,hashtext(key_name));
        SELECT a.asset_id,a.version+1 INTO stable,next_version FROM content.asset a JOIN content.asset_decision d
            ON d.asset=a.id WHERE d.fields->>'key'=key_name ORDER BY a.version DESC,d.revision DESC LIMIT 1;
        IF stable IS NULL AND body ? 'predecessor' THEN RAISE serialization_failure; END IF;
        IF stable IS NOT NULL AND NOT EXISTS (
            SELECT FROM content.asset a JOIN content.asset_decision d ON d.asset=a.id
            WHERE a.asset_id=stable AND a.version=next_version-1 AND
                d.revision=(SELECT max(revision) FROM content.asset_decision WHERE asset=a.id)
                AND body->'predecessor'=jsonb_build_object('version_id',a.id,'state',d.state,
                    'revision',d.revision,'hash',encode(d.hash,'hex'))
                AND a.placeholder=(body->>'placeholder')::boolean AND a.synthetic=(body->>'synthetic')::boolean
        ) THEN RAISE serialization_failure; END IF;
        INSERT INTO content.asset(id,asset_id,kind,version,hash,placeholder,synthetic,approval_state)
        VALUES(vid,coalesce(stable,vid),reg.kind,coalesce(next_version,1),digest,
            (body->>'placeholder')::boolean,(body->>'synthetic')::boolean,'unapproved');
        target:='draft';
    ELSIF action_name='edit' AND old_record.state='draft' THEN
        IF body - 'fields'<>'{}' THEN RAISE check_violation; END IF;
        -- Snapshot attachment takes FOR SHARE on this row. Wait before
        -- reading references so a just-committed binding cannot be missed.
        IF reg.kind='goal_template' THEN
            PERFORM FROM content.asset WHERE id=vid FOR UPDATE;
            IF EXISTS(SELECT FROM content.draft_revision
                      WHERE (fields->>'goal_template_version_id')::uuid=vid)
            THEN RAISE check_violation USING CONSTRAINT='asset_in_use'; END IF;
        END IF;
        UPDATE content.asset SET hash=digest WHERE id=vid;
        target:='draft';
    ELSIF action_name='submit' AND old_record.state='draft' THEN
        target:='in_review';
    ELSIF action_name='request_changes' AND old_record.state='in_review' THEN target:='draft';
    ELSIF action_name='return_to_draft' AND old_record.state='approved' THEN
        IF EXISTS(SELECT FROM content.manifest_entry WHERE asset=vid)
            OR EXISTS(SELECT FROM content.card_condition WHERE question_version=vid)
            OR EXISTS(SELECT FROM content.draft_revision WHERE fields->>'goal_template_version_id'=vid::text)
            OR (reg.kind='question' AND previewed) THEN RAISE check_violation USING CONSTRAINT='asset_in_use'; END IF;
        target:='draft';
    ELSIF action_name='approve' AND old_record.state='in_review' THEN
        SELECT * INTO STRICT current_asset FROM content.asset WHERE id=vid;
        IF current_asset.placeholder OR current_asset.synthetic OR current_asset.hash<>digest
            OR due IS NULL OR due<=(clock_timestamp() AT TIME ZONE 'UTC')::date
            OR EXISTS(SELECT FROM content.asset_decision d JOIN content.asset a ON a.id=d.asset
                WHERE a.asset_id=current_asset.asset_id AND d.actor=who AND d.action IN ('create','edit'))
        THEN RAISE check_violation USING CONSTRAINT='asset_approval'; END IF;
        target:='approved';
    ELSE RAISE check_violation; END IF;

    IF action_name='submit' THEN
        IF NOT coalesce(CASE reg.kind
            WHEN 'rule' THEN jsonb_typeof(f->'definition')='object' AND f->'definition'<>'{}'
            WHEN 'referral_contact' THEN f->>'country' ~ '^[A-Z]{2}$' AND btrim(f->>'service')<>''
                AND (f->>'verified_date')::date<=(clock_timestamp() AT TIME ZONE 'UTC')::date
            WHEN 'goal_template' THEN btrim(f->>'behaviour')<>'' AND btrim(f->>'criteria')<>''
            ELSE btrim(f->>'wording')<>'' END,false)
        THEN RAISE check_violation; END IF;
    END IF;
    IF reg.kind='question' AND action_name IN ('create','edit') THEN
        SELECT * INTO STRICT fr FROM content.fact_revision WHERE id=(f#>>'{fact,fact_version_id}')::uuid
            AND key=f#>>'{fact,key}' AND definition=f#>>'{fact,definition}' AND value_type=f#>>'{fact,value_type}';
        IF NOT coalesce(jsonb_array_length(f->'options')>=2 AND f->'options' @> '[{"value":"unknown"}]'
             AND btrim(f->>'wording')<>'' AND (SELECT count(DISTINCT lower(btrim(o->>'label')))
                FROM jsonb_array_elements(f->'options') o)=jsonb_array_length(f->'options'),false)
        THEN RAISE check_violation; END IF;
        IF action_name='edit' THEN
            IF EXISTS(SELECT FROM content.card_condition WHERE question_version=vid)
               OR previewed
            THEN RAISE check_violation USING CONSTRAINT='question_pinned'; END IF;
            DELETE FROM content.question_option WHERE question_version=vid;
            DELETE FROM content.question_version WHERE id=vid;
        END IF;
        INSERT INTO content.question_version(id,asset,fact,wording,fact_revision,revision)
        VALUES(vid,vid,fr.fact,f->>'wording',fr.id,expected_revision+1);
        FOR opt IN SELECT value FROM jsonb_array_elements(f->'options') LOOP
            pos:=pos+1;
            IF opt->>'value' IS NULL OR opt->>'value'<>'unknown' AND (opt->>'value' IS NULL OR jsonb_typeof(opt->'value')<>
                (CASE WHEN fr.value_type IN ('code','list') THEN 'string' ELSE fr.value_type END))
            THEN RAISE check_violation; END IF;
            INSERT INTO content.question_option(question_version,option_code,wording,position,typed_value)
            VALUES(vid,opt->>'code',opt->>'label',pos,opt->'value');
        END LOOP;
    END IF;
    INSERT INTO content.asset_decision(asset,revision,state,action,actor,fields,hash,reason)
    VALUES(vid,expected_revision+1,target,action_name,who,f,digest,why);
    IF action_name='approve' THEN
        UPDATE content.asset SET approval_state='approved',approver_role=required_role,approver_staff_id=who,
            approved_at=clock_timestamp(),review_date=CASE WHEN reg.kind<>'referral_contact' THEN due END,
            next_check_date=CASE WHEN reg.kind='referral_contact' THEN due END WHERE id=vid;
        IF reg.kind='rule' THEN
            INSERT INTO content.rule VALUES(vid,vid,key_name,f->'definition');
        ELSIF reg.kind='referral_contact' THEN
            INSERT INTO content.referral_contact VALUES(vid,vid,f->>'country',f->>'service',(f->>'verified_date')::date);
        ELSIF reg.kind IN ('bundle_entry','template') THEN
            INSERT INTO content.bundle_entry VALUES(vid,vid,key_name,f->>'wording');
        END IF;
    ELSIF action_name='return_to_draft' THEN
        DELETE FROM content.rule WHERE asset=vid;
        DELETE FROM content.referral_contact WHERE asset=vid;
        DELETE FROM content.bundle_entry WHERE asset=vid;
        UPDATE content.asset SET approval_state='unapproved',approver_role=NULL,approver_staff_id=NULL,
            approved_at=NULL,review_date=NULL,next_check_date=NULL WHERE id=vid;
    END IF;
END;
$$;
GRANT EXECUTE ON FUNCTION content.review_asset(uuid,text,bigint,bytea,jsonb,bytea,date,text) TO staff_runtime;
ALTER FUNCTION content.review_asset(uuid,text,bigint,bytea,jsonb,bytea,date,text) OWNER TO content_writer;
GRANT DELETE ON content.question_option,content.question_version,content.rule,
    content.referral_contact,content.bundle_entry TO content_writer;


-- File parsing and fingerprint canonicalisation belong to content_admin.
-- This is the one write boundary for a fully checked selection. A changed
-- input never updates a transferred card. Every dependency shares the same
-- outer transaction. No approval or reviewer data crosses this boundary.
CREATE FUNCTION content.import_drafts(receipt uuid, digest bytea, items jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    who uuid:=content.actor('author');
    previous content.import_receipt;
    x jsonb; issue_row jsonb; previous_item content.import_item; item_hash bytea;
    parent uuid; vid uuid; held boolean; was_created boolean; ext text; num integer;
BEGIN
    PERFORM pg_advisory_xact_lock_shared(70408,0);
    IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items)=0
       OR (SELECT count(DISTINCT i->>'external_key') FROM jsonb_array_elements(items) i)<>jsonb_array_length(items)
    THEN RAISE check_violation; END IF;
    PERFORM pg_advisory_xact_lock(70405,hashtext(receipt::text));
    SELECT * INTO previous FROM content.import_receipt WHERE id=receipt;
    IF FOUND THEN
        IF previous.actor<>who OR previous.fingerprint IS DISTINCT FROM digest
            OR previous.selection_hash IS DISTINCT FROM sha256(convert_to(items::text,'UTF8')) THEN
            RAISE unique_violation USING CONSTRAINT='receipt_reused'; END IF;
        RETURN receipt;
    END IF;
    INSERT INTO content.import_receipt(id,fingerprint,actor,selection_hash)
        VALUES(receipt,digest,who,sha256(convert_to(items::text,'UTF8')));
    FOR x IN SELECT value FROM jsonb_array_elements(items) ORDER BY value->>'external_key' LOOP
        ext:=x->>'external_key'; num:=(x->>'version')::int;
        item_hash:=decode(x->>'fingerprint','hex');
        IF NOT x ?& ARRAY['external_key','version','fingerprint','status','issues','editors','fields']
           OR x - ARRAY['external_key','version','fingerprint','status','issues','editors','fields']<>'{}'
           OR NOT coalesce(btrim(ext)<>'' AND num>0 AND length(item_hash)=32
              AND x->>'status' IN ('held','clear') AND jsonb_typeof(x->'editors')='array'
              AND jsonb_typeof(x->'issues')='array'
              AND (x->>'status'='held')=(jsonb_array_length(x->'issues')>0)
              AND (x->>'status'='held' OR coalesce(x#>>'{fields,notes}','') !~* '\mhold\s*:')
              AND (x->'fields') ?& ARRAY['claims','examples','conditions','variants','situation_version_id']
              AND NOT (x->'fields') ?| ARRAY['review_date','approved_by','reviewer','approved_at','state','approval']
              AND EXISTS (SELECT FROM content.situation_revision WHERE id=(x#>>'{fields,situation_version_id}')::uuid),
              false)
        THEN RAISE check_violation USING CONSTRAINT='invalid_import'; END IF;
        PERFORM pg_advisory_xact_lock(70406,hashtext(ext));
        SELECT * INTO previous_item FROM content.import_item WHERE external_key=ext;
        was_created:=NOT FOUND;
        IF was_created THEN
            parent:=gen_random_uuid();
            INSERT INTO content.card(id,permanent_placeholder,serving_hold) VALUES(parent,false,false);
            PERFORM content.lock_card(parent);
            FOR issue_row IN SELECT value FROM jsonb_array_elements(x->'issues') LOOP
                IF coalesce(btrim(issue_row->>'reference'),'')='' THEN RAISE check_violation; END IF;
                PERFORM content.restrict_card(parent,who,issue_row->>'reason',NULL,issue_row->>'reference',item_hash);
            END LOOP;
            vid:=content.new_draft(parent,num,x->'fields',item_hash,false,false,who,'import');
            PERFORM content.validate_snapshot(vid,1,x->'fields',true);
            INSERT INTO content.contributor SELECT vid,id::uuid,clock_timestamp(),id::uuid
                FROM jsonb_array_elements_text(x->'editors') id ON CONFLICT DO NOTHING;
            INSERT INTO content.import_item VALUES(ext,num,item_hash,vid,sha256(convert_to(x::text,'UTF8')));
        ELSE
            IF (previous_item.version,previous_item.fingerprint) IS DISTINCT FROM (num,item_hash)
               OR previous_item.input_hash<>sha256(convert_to(x::text,'UTF8'))
            THEN RAISE unique_violation USING CONSTRAINT='transferred_item'; END IF;
            vid:=previous_item.card_version;
        END IF;
        SELECT c.serving_hold INTO STRICT held FROM content.card c JOIN content.card_version v
            ON v.card=c.id WHERE v.id=vid;
        INSERT INTO content.receipt_line VALUES(receipt,vid,was_created,held);
    END LOOP;
    RETURN receipt;
END;
$$;
GRANT EXECUTE ON FUNCTION content.import_drafts(uuid,bytea,jsonb) TO staff_runtime;
ALTER FUNCTION content.import_drafts(uuid,bytea,jsonb) OWNER TO content_writer;

-- One serialized decision stream per immutable source. Only the two wrappers
-- below can reach this invoker helper as content_writer.
CREATE FUNCTION content.record_rights(rid uuid, src uuid, digest bytea, outcome jsonb,
    who uuid, why text, decided date, proof text) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE parent uuid; parents uuid[];
BEGIN
    PERFORM pg_advisory_xact_lock(70408,0);
    IF NOT coalesce(why ~ '[^[:space:]]',false) OR length(why)>500 THEN RAISE check_violation; END IF;
    -- Restriction updates serialize with attachment. Prevent a concurrent
    -- save binding an old decision once the impact list has been read.
    PERFORM FROM content.source_revision WHERE id=src FOR UPDATE;
    IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
    SELECT array_agg(DISTINCT cv.card) INTO parents FROM content.card_version cv
        JOIN content.draft_revision d ON (cv.id,cv.snapshot_revision)=(d.card_version,d.revision)
        WHERE EXISTS (SELECT FROM content.evidence e WHERE e.source_id=src AND (
            e.situation=(d.fields->>'situation_version_id')::uuid OR EXISTS (
                SELECT FROM content.card_claim cl WHERE cl.checked_evidence=e.id
                AND (cl.card_version,cl.revision)=(cv.id,cv.snapshot_revision))))
        ;
    PERFORM content.lock_cards(parents);
    FOREACH parent IN ARRAY coalesce(parents,'{}'::uuid[]) LOOP
        PERFORM content.audit_rights_change(parent,who,why);
    END LOOP;
    INSERT INTO content.rights_revision(id,source_id,fingerprint,decision,actor,reason,decision_date,proof_ref)
        VALUES (rid,src,digest,outcome,who,why,decided,proof);
END;
$$;
GRANT EXECUTE ON FUNCTION content.record_rights(uuid,uuid,bytea,jsonb,uuid,text,date,text) TO content_writer;

CREATE FUNCTION content.clear_rights(src uuid, decided date, proof text, why text,
    expected_latest uuid DEFAULT NULL) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE rid uuid:=gen_random_uuid();
BEGIN
    IF decided IS NULL OR decided>(clock_timestamp() AT TIME ZONE 'UTC')::date
       OR NOT coalesce(proof ~ '[^[:space:]]',false) THEN RAISE check_violation; END IF;
    PERFORM pg_advisory_xact_lock(70408,0);
    PERFORM FROM content.source_revision WHERE id=src FOR UPDATE;
    IF expected_latest IS NULL OR NOT EXISTS (
        SELECT FROM (SELECT id,recorded_at FROM content.rights_revision
            WHERE source_id=src ORDER BY sequence DESC LIMIT 1) latest
        WHERE latest.id=expected_latest AND (latest.recorded_at AT TIME ZONE 'UTC')::date<=decided)
    THEN RAISE serialization_failure USING MESSAGE='stale_rights'; END IF;
    PERFORM content.record_rights(rid,src,sha256(convert_to(jsonb_build_array(
        rid,src,decided,proof,why)::text,'UTF8')),
        '{"flag":"founder","decision":"cleared"}',NULL,why,decided,proof);
    SET CONSTRAINTS content.require_card_audit IMMEDIATE;
    SET CONSTRAINTS content.require_card_audit DEFERRED;
    RETURN rid;
END;
$$;
ALTER FUNCTION content.clear_rights(uuid,date,text,text,uuid) OWNER TO content_writer;
SET LOCAL ROLE content_writer;
GRANT EXECUTE ON FUNCTION content.clear_rights(uuid,date,text,text,uuid) TO migrator;
SET LOCAL ROLE migrator;

-- Immutable dependency insertion via the author path. Unresolved rights
-- stay restricted. Only the operator can append a rights clearance.
CREATE FUNCTION content.add_dependency(kind text, doc jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE who uuid:=content.actor('author');
BEGIN
    CASE kind
    WHEN 'source' THEN
        INSERT INTO content.source_revision VALUES ((doc->>'id')::uuid,doc->>'external_key',
            decode(doc->>'fingerprint','hex'),decode(doc->>'capture_hash','hex'),doc->'metadata');
    WHEN 'situation' THEN
        INSERT INTO content.situation_revision VALUES ((doc->>'id')::uuid,doc->>'external_key',
            decode(doc->>'fingerprint','hex'),doc->'fields');
    WHEN 'fact' THEN
        PERFORM pg_advisory_xact_lock(70407,1);
        IF EXISTS(SELECT FROM content.fact_revision
            WHERE (key=doc->>'key')<>(fact=(doc->>'fact')::uuid)) THEN RAISE check_violation; END IF;
        INSERT INTO content.fact_revision VALUES((doc->>'id')::uuid,(doc->>'fact')::uuid,
            doc->>'key',(doc->>'version')::bigint,doc->>'definition',doc->>'value_type');
    WHEN 'rights' THEN
        IF doc#>>'{decision,decision}'='cleared' THEN RAISE insufficient_privilege; END IF;
        PERFORM content.record_rights((doc->>'id')::uuid,(doc->>'source_id')::uuid,
            decode(doc->>'fingerprint','hex'),doc->'decision',who,doc->>'reason',NULL,NULL);
    WHEN 'situation_evidence' THEN
        PERFORM pg_advisory_xact_lock(70408,0);
        IF EXISTS(SELECT FROM content.draft_revision WHERE fields->>'situation_version_id'=doc->>'situation')
        THEN RAISE check_violation; END IF;
        INSERT INTO content.evidence(id,source_id,rights_id,passage,location,situation)
            VALUES((doc->>'id')::uuid,(doc->>'source_id')::uuid,(doc->>'rights_id')::uuid,
                    doc->>'passage',doc->>'location',(doc->>'situation')::uuid);
    ELSE RAISE check_violation;
    END CASE;
END;
$$;
GRANT EXECUTE ON FUNCTION content.add_dependency(text,jsonb) TO staff_runtime;
ALTER FUNCTION content.add_dependency(text,jsonb) OWNER TO content_writer;


-- No general staff writes. Keep the append-only T2 setting path, including
-- its exact runtime identity check. D-A keeps its original semantics.
REVOKE INSERT,UPDATE ON ALL TABLES IN SCHEMA content FROM staff_runtime;
GRANT INSERT ON content.setting_change, content.preview_exception TO staff_runtime;
CREATE POLICY publisher_only ON content.preview_exception AS RESTRICTIVE FOR INSERT TO staff_runtime
    WITH CHECK (changed_by=content.actor('publisher'));
CREATE POLICY publisher_only ON content.setting_change AS RESTRICTIVE FOR INSERT TO staff_runtime
    WITH CHECK (changed_by=CASE WHEN setting='draft_citation' THEN content.actor('publisher')
                                ELSE content.actor() END);

DO $roles$
DECLARE t regclass;
BEGIN
    FOR t IN SELECT oid::regclass FROM pg_class WHERE relnamespace='content'::regnamespace
            AND relkind='r' AND oid<>'content.staff'::regclass
    LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY',t);
        EXECUTE format('CREATE POLICY writer ON %s TO content_writer USING (true) WITH CHECK (true)',t);
        IF t <> 'content.reconciliation_request'::regclass THEN
            EXECUTE format('GRANT SELECT ON %s TO staff_runtime',t);
            EXECUTE format('CREATE POLICY active_staff ON %s FOR SELECT TO staff_runtime USING
                (EXISTS (SELECT FROM content.current_staff()))',t);
            EXECUTE format('CREATE POLICY staff_read_guard ON %s AS RESTRICTIVE FOR SELECT TO staff_runtime
                USING (EXISTS (SELECT FROM content.current_staff()))',t);
        END IF;
        IF t NOT IN ('content.asset_registry'::regclass,'content.setting_change'::regclass,'content.preview_exception'::regclass) THEN
            EXECUTE format('GRANT SELECT,INSERT ON %s TO content_writer',t);
        END IF;
    END LOOP;
END;
$roles$;
-- Proof pointers stay with the operator.
REVOKE SELECT ON content.resolution FROM staff_runtime;
GRANT SELECT(restriction,actor,reason,reviewed_version,revision,resolved_at,decision_date)
    ON content.resolution TO staff_runtime;
REVOKE SELECT ON content.rights_revision FROM staff_runtime;
GRANT SELECT(id,source_id,fingerprint,recorded_at,decision,sequence,actor,reason,decision_date)
    ON content.rights_revision TO staff_runtime;
ALTER TABLE content.contributor ADD COLUMN verified_editor uuid;
ALTER TABLE content.contributor ADD FOREIGN KEY (verified_editor) REFERENCES content.staff(id);
GRANT SELECT ON content.asset_registry TO content_writer;
GRANT UPDATE ON content.card_version,content.asset,content.card,content.reconciliation_request TO content_writer;
GRANT UPDATE (id) ON content.source_revision TO content_writer;
GRANT DELETE ON content.card_search TO content_writer;
GRANT EXECUTE ON FUNCTION content.lock_card(uuid),content.audit_card(uuid,text,text,uuid,text),
    content.enqueue(uuid,text),content.restrict_card(uuid,uuid,text,uuid[],text,bytea),
    content.validate_snapshot(uuid,bigint,jsonb,boolean) TO content_writer;
REVOKE CREATE ON SCHEMA content FROM content_writer;

-- The legacy records have no trustworthy contributor set or review snapshot.
-- Keep their evidence and any earlier stop intact. Never invent an approval.
SET LOCAL ROLE content_writer;
INSERT INTO content.serving_restriction(id,card,origin,reason,all_versions)
SELECT gen_random_uuid(),c.id,'migration',coalesce(c.reason,'legacy_unreviewed'),true
FROM content.card c WHERE c.serving_hold OR EXISTS (
    SELECT FROM content.card_version v WHERE v.card=c.id AND v.revision IS NULL);
UPDATE content.card c SET serving_hold=true,reason='review',lifting_reviewer_id=NULL
WHERE NOT c.serving_hold AND EXISTS (SELECT FROM content.serving_restriction h WHERE h.card=c.id);
SET LOCAL ROLE migrator;

-- The reader sees only current detail or the exact revision previously cited
-- by this scope. Family RLS applies independently to all historical subqueries.
DO $policies$
DECLARE t regclass;
BEGIN
    FOREACH t IN ARRAY ARRAY['content.card_claim'::regclass,'content.card_example'::regclass,
            'content.card_condition'::regclass] LOOP
        EXECUTE format('CREATE POLICY pinned_detail ON %s AS RESTRICTIVE FOR SELECT TO app_runtime
            USING (revision IS NULL OR EXISTS (SELECT FROM content.card_version v
              WHERE (v.id,v.snapshot_revision)=(%s.card_version,%s.revision)
                AND (v.lifecycle IN (''approved'',''published'') OR EXISTS
                  (SELECT FROM content.asset a WHERE a.id=v.asset)))
              OR EXISTS (SELECT FROM family.reply_card r WHERE
                 (r.card_version,r.cited_revision)=(%s.card_version,%s.revision))
              OR EXISTS (SELECT FROM family.plan_card p WHERE
                 (p.card_version,p.cited_revision)=(%s.card_version,%s.revision)))',
                 t,t,t,t,t,t,t);
    END LOOP;
END;
$policies$;


-- Only a projection is available to the family connector. Keep author
-- comments, source passages, staff and administrative data out of all grants.
ALTER TABLE content.draft_revision ADD COLUMN runtime_fields jsonb GENERATED ALWAYS AS (
    fields - ARRAY['notes','claims','conditions','licence','situation_version_id']
) STORED;
GRANT SELECT(card_version,revision,hash,runtime_fields) ON content.draft_revision TO app_runtime;
CREATE POLICY timely_version ON content.card_version AS RESTRICTIVE FOR SELECT TO app_runtime USING (
    (revision IS NULL AND NOT content.blocked(id))
    OR (revision IS NOT NULL AND (lifecycle NOT IN ('approved','published')
        OR review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date))
    OR EXISTS (SELECT FROM family.reply_card r WHERE r.card_version=card_version.id)
    OR EXISTS (SELECT FROM family.plan_card p WHERE p.card_version=card_version.id)
);
CREATE POLICY current_snapshot ON content.draft_revision FOR SELECT TO app_runtime USING (
    EXISTS(SELECT FROM content.card_version v JOIN content.asset a ON a.id=v.asset
        WHERE (v.id,v.snapshot_revision)=(draft_revision.card_version,draft_revision.revision)
        AND v.lifecycle<>'withdrawn' AND a.hash=draft_revision.hash AND NOT content.blocked(v.id))
    OR EXISTS (SELECT FROM family.reply_card r WHERE
        (r.card_version,r.cited_revision)=(draft_revision.card_version,draft_revision.revision))
    OR EXISTS (SELECT FROM family.plan_card p WHERE
        (p.card_version,p.cited_revision)=(draft_revision.card_version,draft_revision.revision))
);
GRANT SELECT ON content.fact_revision TO app_runtime;
CREATE POLICY visible_fact ON content.fact_revision FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.question_version q WHERE q.fact_revision=fact_revision.id)
);
GRANT SELECT ON content.card_search TO app_runtime;
CREATE POLICY current_search ON content.card_search FOR SELECT TO app_runtime USING (
    EXISTS(SELECT FROM content.card_version v JOIN content.asset a ON a.id=v.asset
        WHERE v.id=card_search.card_version AND a.hash=card_search.reviewed_hash
        AND v.lifecycle='published' AND v.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date
        AND NOT content.blocked(v.id))
);
GRANT SELECT(card_version,classification,cross_card_replacement,changes_step,id,prior)
    ON content.withdrawal_decision TO app_runtime;
CREATE POLICY historical_withdrawal ON content.withdrawal_decision FOR SELECT TO app_runtime USING (
    EXISTS (SELECT FROM content.card_version v WHERE v.id=withdrawal_decision.card_version)
);
ALTER TABLE content.asset_decision ADD COLUMN template_fields jsonb GENERATED ALWAYS AS
    (CASE WHEN state='approved' THEN fields - ARRAY['notes'] END) STORED;
GRANT SELECT(asset,revision,hash,template_fields) ON content.asset_decision TO app_runtime;
CREATE POLICY approved_template ON content.asset_decision FOR SELECT TO app_runtime USING (
    state='approved' AND EXISTS (SELECT FROM content.asset a WHERE a.id=asset_decision.asset
        AND a.kind IN ('template','goal_template') AND a.approval_state='approved' AND a.hash=asset_decision.hash)
);
-- Restrict receipt and exception reads to their contractual audience.
CREATE POLICY receipt_author ON content.import_receipt AS RESTRICTIVE FOR SELECT TO staff_runtime
    USING (actor=content.actor('author'));
CREATE POLICY line_author ON content.receipt_line AS RESTRICTIVE FOR SELECT TO staff_runtime
    USING (EXISTS(SELECT FROM content.import_receipt r WHERE r.id=receipt_line.receipt));
CREATE POLICY preview_reader ON content.preview_exception AS RESTRICTIVE FOR SELECT TO staff_runtime
    USING (EXISTS (SELECT FROM content.current_staff() WHERE 'publisher'=ANY(permissions)));
CREATE POLICY draft_reader ON content.setting_change AS RESTRICTIVE FOR SELECT TO staff_runtime
    USING (setting<>'draft_citation' OR EXISTS (SELECT FROM content.current_staff() WHERE 'publisher'=ANY(permissions)));
GRANT SELECT ON content.preview_exception,content.setting_change TO content_writer;

-- A form cannot smuggle fields into runtime projections by skipping save_card.
ALTER TABLE content.draft_revision ADD CHECK (fields - ARRAY['title','content_class','age_min_months',
    'age_max_months','situation_version_id','events','facets','contexts','exclusions','red_flags',
    'techniques','programme','licence','disclosure','claims','conditions','variants','adaptations',
    'examples','incompatible_cards','goal_template_version_id','notes']='{}');
-- A global draft grant cannot override a hold. Only scoped history retains
-- detail access to a non-current revision.
CREATE POLICY available_detail ON content.card_claim AS RESTRICTIVE FOR SELECT TO app_runtime USING (
    NOT content.blocked(card_version)
    OR EXISTS (SELECT FROM family.reply_card r WHERE r.card_version=card_claim.card_version
        AND r.cited_revision IS NOT DISTINCT FROM card_claim.revision)
    OR EXISTS (SELECT FROM family.plan_card p WHERE p.card_version=card_claim.card_version
        AND p.cited_revision IS NOT DISTINCT FROM card_claim.revision)
);
CREATE POLICY available_examples ON content.card_example AS RESTRICTIVE FOR SELECT TO app_runtime
    USING (NOT content.blocked(card_version)
        OR EXISTS (SELECT FROM family.reply_card r WHERE r.card_version=card_example.card_version
            AND r.cited_revision IS NOT DISTINCT FROM card_example.revision)
        OR EXISTS (SELECT FROM family.plan_card p WHERE p.card_version=card_example.card_version
            AND p.cited_revision IS NOT DISTINCT FROM card_example.revision));
CREATE POLICY available_embeddings ON content.card_embedding AS RESTRICTIVE FOR SELECT TO app_runtime
    USING (NOT content.blocked(card_version));
CREATE POLICY receipt_mapping ON content.import_item AS RESTRICTIVE FOR SELECT TO staff_runtime
    USING (EXISTS (SELECT FROM content.receipt_line l WHERE l.card_version=import_item.card_version));
