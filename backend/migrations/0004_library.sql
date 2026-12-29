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


-- Preserve provenance from every immutable snapshot. An active stop still
-- covers detached text on another version or another card. Comparing both
-- directions also catches fragments split into new, shorter claims.
CREATE FUNCTION content.word_parts(wording text) RETURNS SETOF text
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT DISTINCT normalized FROM (
        SELECT regexp_replace(lower(normalize(part,NFKC)), '[[:space:][:punct:][:cntrl:]]+', '', 'g') normalized
        FROM (SELECT wording AS part UNION ALL
              SELECT regexp_split_to_table(wording, '[.!?。！？؛;]+')) fragments
    ) parts WHERE normalized <> ''
$$;
GRANT EXECUTE ON FUNCTION content.word_parts(text) TO content_writer;

CREATE FUNCTION content.source_impact(src uuid)
RETURNS TABLE(version_id uuid, original_id uuid, via text)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    WITH cited AS MATERIALIZED (
        SELECT DISTINCT d.card_version,d.revision,
            CASE WHEN e.situation IS NULL THEN 'claim' ELSE 'situation' END route
        FROM content.evidence e JOIN content.draft_revision d
          ON e.situation=(d.fields->>'situation_version_id')::uuid OR EXISTS (
            SELECT FROM content.card_claim c WHERE c.checked_evidence=e.id
              AND (c.card_version,c.revision)=(d.card_version,d.revision))
        WHERE e.source_id=src
    ), originals AS MATERIALIZED (
        SELECT DISTINCT d.card_version,p.part
        FROM cited d JOIN content.card_claim c USING(card_version,revision)
        CROSS JOIN LATERAL content.word_parts(c.wording) p(part)
    )
    SELECT v.id,d.card_version,d.route FROM cited d JOIN content.card_version v
        ON (v.id,v.snapshot_revision)=(d.card_version,d.revision)
    UNION
    SELECT v.id,o.card_version,'wording' FROM content.card_version v
        JOIN content.card_claim c ON (c.card_version,c.revision)=(v.id,v.snapshot_revision)
        CROSS JOIN LATERAL content.word_parts(c.wording) p(part)
        JOIN originals o ON strpos(p.part,o.part)>0 OR strpos(o.part,p.part)>0
$$;
GRANT EXECUTE ON FUNCTION content.source_impact(uuid) TO content_writer;

CREATE FUNCTION content.stop_source(src uuid, expected uuid, why text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE who uuid:=content.actor('author'); rid uuid:=gen_random_uuid(); latest uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(70408,0);
    PERFORM FROM content.source_revision WHERE id=src FOR UPDATE;
    IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
    SELECT id INTO latest FROM content.rights_revision WHERE source_id=src ORDER BY sequence DESC LIMIT 1;
    IF latest IS DISTINCT FROM expected THEN
        RAISE serialization_failure USING MESSAGE='stale_rights';
    END IF;
    PERFORM content.record_rights(rid,src,sha256(convert_to(jsonb_build_array(
        rid,src,expected,who,why)::text,'UTF8')),
        '{"flag":"author_stop","decision":"restricted"}',who,why,NULL,NULL);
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
    PERFORM pg_advisory_xact_lock(70408,0);
    IF NOT coalesce(why ~ '[^[:space:]]',false) OR length(why)>500 THEN RAISE check_violation; END IF;
    -- Restriction updates serialize with attachment. Prevent a concurrent
    -- save binding an old decision once the impact list has been read.
    PERFORM FROM content.source_revision WHERE id=src FOR UPDATE;
    IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
    SELECT array_agg(DISTINCT v.card ORDER BY v.card) INTO parents
        FROM content.source_impact(src) impact JOIN content.card_version v ON v.id=impact.version_id
        WHERE impact.via<>'wording' OR outcome->>'flag'='author_stop'
           OR EXISTS (SELECT FROM content.rights_revision r WHERE r.source_id=src
               AND r.decision->>'flag'='author_stop');
    PERFORM content.lock_cards(parents);
    FOREACH parent IN ARRAY coalesce(parents,'{}'::uuid[]) LOOP
        PERFORM content.audit_rights_change(parent,who,why);
    END LOOP;
    INSERT INTO content.rights_revision(id,source_id,fingerprint,decision,actor,reason,decision_date,proof_ref)
        VALUES (rid,src,digest,outcome,who,why,decided,proof);
END;
$$;

SET LOCAL ROLE content_writer;
CREATE OR REPLACE FUNCTION content.blocked(vid uuid) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce((SELECT c.serving_hold OR EXISTS (
        SELECT FROM content.serving_restriction h WHERE h.card=v.card
        AND NOT EXISTS (SELECT FROM content.resolution r WHERE r.restriction=h.id)
        AND (h.all_versions OR EXISTS (SELECT FROM content.restriction_version x
            WHERE x.restriction=h.id AND x.version=v.id)))
        OR EXISTS (
            SELECT FROM content.rights_revision stop
            WHERE stop.decision->>'flag'='author_stop'
              AND NOT EXISTS (SELECT FROM content.rights_revision clearance
                WHERE clearance.source_id=stop.source_id AND clearance.sequence>stop.sequence
                  AND clearance.decision->>'decision'='cleared')
              AND EXISTS (SELECT FROM content.source_impact(stop.source_id) impact
                          WHERE impact.version_id=v.id))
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
            IF class IS DISTINCT FROM approval.proposed_class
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
RETURNS TABLE(version_id uuid, original_id uuid, via text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM content.actor('author');
    RETURN QUERY SELECT i.version_id,i.original_id,i.via FROM content.source_impact(src) i;
END;
$$;
GRANT EXECUTE ON FUNCTION content.start_item(text,uuid,jsonb,bytea,bytea),
    content.current_signer_valid(uuid),content.author_impact(uuid) TO staff_runtime;
GRANT CREATE ON SCHEMA content TO content_writer;
ALTER FUNCTION content.start_item(text,uuid,jsonb,bytea,bytea) OWNER TO content_writer;
ALTER FUNCTION content.current_signer_valid(uuid) OWNER TO content_writer;
ALTER FUNCTION content.author_impact(uuid) OWNER TO content_writer;
REVOKE CREATE ON SCHEMA content FROM content_writer;
