-- T4 C. Founder decisions of 30 December. No changes to existing expiry dates.
-- Operator supplies a verified operator ID and reason 'founder:<proof-ref> <reason>'.
CREATE POLICY retention_read ON content.setting_change FOR SELECT TO migrator
    USING (setting='adverse_report_retention');
CREATE POLICY retention_operator ON content.setting_change FOR INSERT TO migrator WITH CHECK (setting='adverse_report_retention');

CREATE OR REPLACE FUNCTION content.setting_log() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    expected bigint;
BEGIN
    IF current_user <> 'staff_runtime' AND
        (current_user <> 'migrator' OR TG_TABLE_NAME <> 'setting_change') THEN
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
    IF TG_TABLE_NAME='setting_change' THEN
        IF NEW.setting='adverse_report_retention' THEN
            IF current_user <> 'migrator' THEN RAISE insufficient_privilege; END IF;
            IF NEW.reason !~ '^founder:[^[:space:]]+ [^[:space:]]' THEN RAISE check_violation; END IF;
        ELSIF current_user <> 'staff_runtime' THEN RAISE insufficient_privilege;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;


-- Current citations only. Family reads retain 0003's gate.
CREATE FUNCTION content.source_impact(src uuid)
RETURNS TABLE(version_id uuid, via text)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT v.id,'claim'::text FROM content.card_version v
        JOIN content.card_claim c ON (c.card_version,c.revision)=(v.id,v.snapshot_revision)
        JOIN content.evidence e ON e.id=c.checked_evidence WHERE e.source_id=src
    UNION
    SELECT v.id,'situation' FROM content.card_version v
        JOIN content.draft_revision d ON (d.card_version,d.revision)=(v.id,v.snapshot_revision)
        JOIN content.evidence e ON e.situation=(d.fields->>'situation_version_id')::uuid
        WHERE e.source_id=src
$$;
GRANT EXECUTE ON FUNCTION content.source_impact(uuid) TO content_writer;

CREATE FUNCTION content.stop_source(src uuid, expected uuid, why text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE who uuid:=content.actor('author'); rid uuid:=gen_random_uuid(); latest uuid;
BEGIN
    -- Commit this call on its own. No card, worker or library lock.
    IF NOT coalesce(why ~ '[^[:space:]]',false) OR length(why)>500 THEN RAISE check_violation; END IF;
    IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE serialization_failure; END IF;
    PERFORM pg_advisory_xact_lock(70410,hashtext(src::text));
    SELECT id INTO latest FROM content.rights_revision WHERE source_id=src ORDER BY sequence DESC LIMIT 1;
    IF latest IS DISTINCT FROM expected THEN
        RAISE serialization_failure USING MESSAGE='stale_rights';
    END IF;
    INSERT INTO content.rights_revision(id,source_id,fingerprint,decision,actor,reason)
    VALUES (rid,src,sha256(convert_to(jsonb_build_array(rid,src,expected,who,why)::text,'UTF8')),
        '{"flag":"author_stop","decision":"restricted"}',who,why);
    RETURN rid;
END;
$$;
GRANT EXECUTE ON FUNCTION content.stop_source(uuid,uuid,text) TO staff_runtime;
GRANT CREATE ON SCHEMA content TO content_writer;
ALTER FUNCTION content.stop_source(uuid,uuid,text) OWNER TO content_writer;


CREATE OR REPLACE FUNCTION content.record_rights(rid uuid, src uuid, digest bytea, outcome jsonb,
    who uuid, why text, decided date, proof text) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE parent uuid; parents uuid[];
BEGIN
    IF outcome->>'flag'='author_stop' THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(70408,0);
    IF NOT coalesce(why ~ '[^[:space:]]',false) OR length(why)>500 THEN RAISE check_violation; END IF;
    -- Restriction updates serialize with attachment. Prevent a concurrent
    -- save binding an old decision once the impact list has been read.
    PERFORM FROM content.source_revision WHERE id=src FOR NO KEY UPDATE;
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

SET LOCAL ROLE content_writer;
CREATE OR REPLACE FUNCTION content.clear_rights(src uuid, decided date, proof text, why text,
    expected_latest uuid DEFAULT NULL) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE rid uuid:=gen_random_uuid();
BEGIN
    IF decided IS NULL OR decided>(clock_timestamp() AT TIME ZONE 'UTC')::date
       OR NOT coalesce(proof ~ '[^[:space:]]',false) THEN RAISE check_violation; END IF;
    PERFORM pg_advisory_xact_lock(70408,0);
    PERFORM FROM content.source_revision WHERE id=src FOR NO KEY UPDATE;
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
    -- A stop may have committed during the card audits. Check again
    -- under the short source lock and roll back stale clearance in full.
    IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE serialization_failure; END IF;
    PERFORM pg_advisory_xact_lock(70410,hashtext(src::text));
    IF (SELECT id FROM content.rights_revision WHERE source_id=src AND id<>rid
        ORDER BY sequence DESC LIMIT 1) IS DISTINCT FROM expected_latest
    THEN RAISE serialization_failure USING MESSAGE='stale_rights'; END IF;
    RETURN rid;
END;
$$;

CREATE OR REPLACE FUNCTION content.claim_reconciliation()
RETURNS TABLE(event_id uuid,card uuid,version uuid,cause text,token uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE hit record;
BEGIN
    -- The committed rights row is the durable work item. Project at most
    -- one affected version per poll, skipping busy cards. Ordinary later
    -- rights changes (including clearance) already audit all linked cards.
    SELECT v.id,rr.actor,rr.reason,k.audit_id INTO hit
    FROM content.rights_revision rr
    CROSS JOIN LATERAL content.source_impact(rr.source_id) i
    JOIN content.card_version v ON v.id=i.version_id
    JOIN content.card c ON c.id=v.card
    CROSS JOIN LATERAL (SELECT substr(encode(sha256(convert_to(
        'source-stop:'||rr.id::text||':'||v.id::text,'UTF8')),'hex'),1,32)::uuid audit_id) k
    WHERE rr.decision->>'flag'='author_stop'
      AND NOT EXISTS (SELECT FROM content.rights_revision newer
          WHERE newer.source_id=rr.source_id AND newer.sequence>rr.sequence)
      AND NOT EXISTS (SELECT FROM content.content_transition t WHERE t.id=k.audit_id)
    LIMIT 1 FOR UPDATE OF c SKIP LOCKED;
    IF FOUND AND pg_try_advisory_xact_lock(hashtextextended(hit.id::text,0))
       AND NOT EXISTS (SELECT FROM content.content_transition t WHERE t.id=hit.audit_id) THEN
        UPDATE content.card_version SET revision=revision+1 WHERE id=hit.id;
        INSERT INTO content.content_transition(id,card_version,from_state,to_state,staff_id,
            occurred_at,reason,reviewed_hash,revision,cycle,actor_kind,private_reason)
        SELECT hit.audit_id,v.id,v.lifecycle,v.lifecycle,hit.actor,clock_timestamp(),'rights',
            a.hash,v.revision,v.cycle,'staff',hit.reason
        FROM content.card_version v JOIN content.asset a ON a.id=v.asset WHERE v.id=hit.id;
        PERFORM content.enqueue(hit.id,'rights');
        SET CONSTRAINTS content.require_card_audit IMMEDIATE;
        SET CONSTRAINTS content.require_card_audit DEFERRED;
    END IF;
    RETURN QUERY UPDATE content.reconciliation_request q SET token=gen_random_uuid(),claimed_at=clock_timestamp()
    WHERE q.event_id=(SELECT r.event_id FROM content.reconciliation_request r
        WHERE r.completed_at IS NULL AND (r.claimed_at IS NULL OR r.claimed_at<now()-interval '5 minutes')
        ORDER BY r.created_at,r.event_id FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING q.event_id,q.card,q.version,q.cause,q.token;
END;
$$;

CREATE OR REPLACE FUNCTION content.move_card(request jsonb, search jsonb DEFAULT NULL) RETURNS void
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
        WHEN action = 'classify' THEN reviewer AND (
            clinical OR class='safety' OR NOT EXISTS (
                SELECT FROM content.withdrawal_decision w
                WHERE w.card_version=v.id AND w.classification='safety'))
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
    IF action IN ('withdraw','classify') AND NOT clinical AND class<>'safety'
        AND EXISTS (SELECT FROM content.review_approval a
                    WHERE a.predecessor_id=v.id AND a.proposed_class='safety')
    THEN RAISE insufficient_privilege; END IF;
    IF action='confirm_class' AND class LIKE 'expired_%' THEN RAISE check_violation; END IF;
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
            -- A competing approval cannot lower a safety finding on this predecessor.
            IF class IS DISTINCT FROM approval.proposed_class
                OR (class<>'safety' AND EXISTS (SELECT FROM content.review_approval a
                    WHERE a.predecessor_id=predecessor.id AND a.proposed_class='safety'))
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
SET LOCAL ROLE migrator;
REVOKE CREATE ON SCHEMA content FROM content_writer;

-- A receipt identifies a creation, never a subsequent edit. Exact retry
-- precedes copy/successor validation, even if the original has moved on.
CREATE TABLE content.creation_receipt (
    author uuid NOT NULL REFERENCES content.staff(id),
    request_id uuid NOT NULL,
    resource text NOT NULL CHECK (resource IN ('card','asset')),
    request_hash bytea NOT NULL CHECK (length(request_hash)=32),
    payload_hash bytea NOT NULL CHECK (length(payload_hash)=32),
    version_id uuid NOT NULL UNIQUE REFERENCES content.asset(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(author,request_id)
);
ALTER TABLE content.creation_receipt ENABLE ROW LEVEL SECURITY;
ALTER TABLE content.creation_receipt FORCE ROW LEVEL SECURITY;
CREATE POLICY writer ON content.creation_receipt TO content_writer USING(true) WITH CHECK(true);
CREATE POLICY creator ON content.creation_receipt FOR SELECT TO staff_runtime
    USING (author=content.actor('author'));
GRANT SELECT,INSERT ON content.creation_receipt TO content_writer;
GRANT SELECT(request_id,resource,version_id,created_at) ON content.creation_receipt TO staff_runtime;

CREATE FUNCTION content.start_item(kind text, client_id uuid, payload jsonb,
                                   fingerprint bytea, digest bytea) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE who uuid:=content.actor('author'); prior content.creation_receipt; vid uuid;
    exact bytea:=sha256(convert_to(payload::text,'UTF8'));
BEGIN
    PERFORM pg_advisory_xact_lock(70409,hashtext(who::text||client_id::text));
    SELECT * INTO prior FROM content.creation_receipt
        WHERE author=who AND request_id=client_id;
    IF FOUND THEN
        IF (prior.resource,prior.request_hash,prior.payload_hash) IS DISTINCT FROM
           (kind,fingerprint,exact) THEN RAISE unique_violation USING MESSAGE='id_reused'; END IF;
        RETURN prior.version_id;
    END IF;
    IF kind='card' THEN
        vid:=content.create_card(payload,digest);
    ELSIF kind='asset' THEN
        vid:=gen_random_uuid();
        PERFORM content.review_asset(vid,'create',0,NULL,payload,digest);
    ELSE RAISE check_violation;
    END IF;
    INSERT INTO content.creation_receipt(author,request_id,resource,request_hash,payload_hash,version_id)
        VALUES(who,client_id,kind,fingerprint,exact,vid);
    RETURN vid;
END;
$$;

-- No arbitrary staff ID argument and no roster read privilege.
CREATE FUNCTION content.current_signer_valid(vid uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM content.actor();
    RETURN EXISTS (
        SELECT FROM content.card_version v
        JOIN content.review_approval a ON (a.card_version,a.cycle)=(v.id,v.cycle)
        JOIN content.draft_revision d ON (d.card_version,d.revision)=(v.id,v.snapshot_revision)
        WHERE v.id=vid AND v.lifecycle IN ('approved','published')
          AND a.reviewer=v.reviewer_id AND content.valid_signer(a.reviewer,(d.fields->>'content_class')::int));
END;
$$;

CREATE FUNCTION content.author_impact(src uuid)
RETURNS TABLE(version_id uuid, via text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM content.actor('author');
    RETURN QUERY SELECT i.version_id,i.via FROM content.source_impact(src) i;
END;
$$;
GRANT EXECUTE ON FUNCTION content.start_item(text,uuid,jsonb,bytea,bytea),
    content.current_signer_valid(uuid),content.author_impact(uuid) TO staff_runtime;
GRANT CREATE ON SCHEMA content TO content_writer;
ALTER FUNCTION content.start_item(text,uuid,jsonb,bytea,bytea) OWNER TO content_writer;
ALTER FUNCTION content.current_signer_valid(uuid) OWNER TO content_writer;
ALTER FUNCTION content.author_impact(uuid) OWNER TO content_writer;
REVOKE CREATE ON SCHEMA content FROM content_writer;
