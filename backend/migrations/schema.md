# T2 schema contract · version 1

**Draft for founder approval.** The [brief](../../docs/briefs/T2.md) defines acceptance. This proposal covers the first migration and the transaction boundary. It contains no executable SQL. Approving it would settle the proposed structure, grants, restore boundary and answer lifecycle below. It would grant no authority to create infrastructure or release the app.

## What a parent can rely on

Each account has one caregiver and one family. Every family link includes the owning family, even when a parent has only one child. The database checks reads and proposed writes. Expiring a quotation leaves the structured observation and its provenance. A correction changes the version seen by future work. A parent can accept a plan without creating a goal. A declined clarification never becomes evidence about a child.

## Relationship diagram

The diagram groups the major ownership and evidence paths. The tables below define all joins. Every family edge carries family_id. Dotted edges to ops denote identifiers that survive deletion, without reverse access to family data.

```mermaid
erDiagram
  FAMILY ||--|| ACCOUNT : owns
  ACCOUNT ||--|| CAREGIVER : identifies
  FAMILY ||--o{ CONSENT : dates
  FAMILY ||--o{ CHILD : owns
  FAMILY ||--o{ HOUSEHOLD_FACT : confirms
  FAMILY ||--o| PROCESSING_SLOT : leases
  FAMILY ||--o{ CONVERSATION : owns
  CONVERSATION ||--o{ MESSAGE : receives
  MESSAGE ||--o| REPLY : produces
  REPLY ||--o{ REPLY_CONTEXT : cites
  RECORD_VERSION ||--o{ REPLY_CONTEXT : pins
  RECORD ||--|{ RECORD_VERSION : versions
  RECORD_VERSION ||--o| REVISION : retains
  RECORD_VERSION ||--o{ DEPENDENCY : supplies
  RECORD ||--o{ DEPENDENCY : derives
  CAREGIVER ||--o{ MOMENT : reports
  MOMENT ||--o{ MOMENT_PARTICIPANT : includes
  CHILD ||--o{ MOMENT_PARTICIPANT : joins
  MOMENT ||--o{ EXTRACTED_FIELD : describes
  MESSAGE ||--o{ EXTRACTED_FIELD : locates
  MOMENT ||--o{ DERIVED_LABEL : separates
  CONVERSATION ||--o{ INCIDENT : groups
  INCIDENT ||--o{ ANSWERED_QUESTION : scopes
  CHILD ||--o{ ANSWERED_QUESTION : scopes
  PROMPT ||--o| ANSWERED_QUESTION : receives
  QUESTION_VERSION ||--o{ ANSWERED_QUESTION : defines
  CHILD ||--o{ GOAL : owns
  CHILD ||--o{ PLAN : tries
  GOAL o|--o{ PLAN : optional
  REPLY o|--o{ PLAN : originates
  PLAN ||--o{ CHECKIN : numbers
  CHECKIN ||--o{ GOAL_OBSERVATION : sources
  GOAL ||--o{ GOAL_OBSERVATION : counts
  RECORD_VERSION ||--o{ JOB_SOURCE : guards
  JOB ||--o{ JOB_SOURCE : depends
  CONVERSATION ||--o| SAFETY_CONTEXT : holds
  FAMILY ||--o{ SAFETY_EVENT : records
  SAFETY_EVENT ||--o{ EVENT_TARGET : resolves
  SAFETY_CONTEXT ||--o{ SAFETY_TRIGGER : tracks
  CARD ||--o{ CARD_VERSION : versions
  ASSET ||--o| CARD_VERSION : authenticates
  CARD_VERSION ||--o{ CARD_CONDITION : requires
  CARD_VERSION ||--o{ CARD_CLAIM : contains
  CARD_VERSION ||--o{ CONTRIBUTOR : credits
  CARD_VERSION ||--o{ CONTENT_TRANSITION : audits
  CARD_VERSION ||--o{ REPLY_CARD : contributes
  REPLY ||--o{ REPLY_CARD : traces
  CARD_CLAIM ||--o{ BLOCK_CLAIM : grounds
  REPLY_BLOCK ||--o{ BLOCK_CLAIM : cites
  REPLY ||--o{ REPLY_BLOCK : contains
  CARD ||--o{ EXCLUSION : restricts
  ADVERSE_REPORT ||--o{ SEVERITY_HISTORY : records
  ADVERSE_REPORT ||..o| EXCLUSION : references
  FAMILY ||..o{ TOMBSTONE : survives
  FAMILY ||..o| DELETION_REQUEST : survives
```

T2-01/02 cover the entire catalog. T2-03–05 cover identity through dependency, T2-06 plans and jobs, T2-07 messaging and safety, T2-08 content, T2-09 ops and T2-10 answered questions.

## Reading the catalog

- Every family table has a required UUID family_id referencing family.family, including joins and the record registry. The root's primary key is family_id. Other tables have an additional UUID id and primary key (family_id, id) unless a key K is specified in its place. K and unique U in family implicitly start with family_id. Other schemas use UUID id as primary key unless K replaces it. Index every referencing tuple in order unless a key already covers its prefix. Unique keys use B-tree indexes. No implicit global uniqueness on family data except the external sign-in subject.
- All fields required unless suffixed ? or described as conditional. IDs, tokens, staff and references are UUID. A table name used as a field denotes a foreign key to that table. Family references always include family_id. Matching parent and child, conversation, card, source kind and version are enforced with composite candidate keys and references or deferred integrity checks. Never accept unverified IDs in arrays or generic payloads.
- Times and expiries are timestamptz, dates are date, versions and counters bigint, month/year/positions/slots and offsets integer, flags boolean, hashes bytea, wording text. Codes are constrained text from the named source's finite set or a versioned reviewed lookup, never arbitrary prose. A list denotes a typed array of the named scalar with validated elements. Versions start at one, counts and offsets at zero or above. No defaults for policy values or unknown facts.
- All key changes restricted. Deleting the family cascades through every family row in one transaction. Within a family, delete owned details with their parent, including joins, after dependency handling below. Otherwise restrict deletion unless an unlink or expiry is explicit. Defer same-family checks to commit where multiple rows must change together. Content and ops never cascade from family removal. Retain referenced content versions. No cascading deletes across schemas.

## Family · identity and evidence

| Table | Required contract, in addition to shared columns |
| --- | --- |
| family | created_at, time_zone (validated zone name) |
| account | subject (opaque sign-in UUID, globally unique), created_at, U per family. Only trusted identity binding may supply subject. |
| caregiver | account U, joined_at. Deferred invariant requires exactly one account and matching caregiver per family at commit. |
| consent | version U, storage_on flag, retention_policy code, chosen_at, superseded_at?, U per family where unsuperseded. Preserve dated decisions. |
| child | alias text, birth_year, birth_month 1–12, reporter caregiver, version. No exact birth date. |
| household_fact | kind (other caregivers or practical constraints), approved value codes, reporter caregiver, confirmed_at, version, U(kind). Missing is unknown. |
| conversation | opened_at, closed_at?, version. Closing prevents new turns. |
| processing_slot | K() one per family, lease_token, holder_conversation, holder_client_message_id, holder_request_id, lease_expires_at. No message FK required before commit. Delete on release. |
| message | conversation, client_message_id U, text_hash, text?, received_at, expires_at, storage_mode_at_admission (on), consent reference, safety_state_version_read, lease_token, version. Index expiry while text present. |
| moment | message, reporter caregiver, source_label (child said as reported by parent, child chose, parent noticed), event_at?, reported_at, prompted flag, entry_type code, version. Index (reported_at,id). |
| moment_participant | K(moment,child), role code. Both references composite. |
| extracted_field | K(moment,field_code), message of that moment, value_code?, span_start?, span_end?, state (unknown, sourced, expired). |
| derived_label | moment, kind, value_code?, abstained flag, model_version, prompt_version, codebook_version, version, parent_override flag, U(moment,kind,version). Versions are immutable. |
| record | kind, current_version, rebuild_required flag. Same id as exactly one registered typed record. U(id,kind). |
| record_version | K(record,version), changed_at. Metadata only. Current version must exist. |
| revision | K(record,version) referencing record_version, prior_values (typed JSON object restricted by kind to fields of that record), expires_at indexed. No copied source text or spans. |
| dependency | K(derived record,source record,source_version), source points to record_version. Reverse index by source. No self-reference or cycles. |
| reply | message U, kind and save_status codes, expires_at indexed, delivery_confirmed_at?, superseded_by_safety flag, gated_boot? and gated_epoch? together for routine delivery, version. |
| reply_context | K(reply,record,version), FK to record_version. Keep the exact version shown, even after correction. |
| reply_card | K(reply,card_version), reference content.card_version. |
| reply_block | K(reply,position), block_type and source codes, wording?. |
| block_claim | K(reply,position,card_version,claim), require existing reply_block, reply_card and corresponding content.card_claim. |

**Provenance and correction.** Register child, household fact, consent, conversation, incident, message, moment, label, reply, plan, goal, check-in, observation and answer as typed records. Assign IDs unique across these kinds inside the family. Versioned consent and label history is append-only, with one registry identity per immutable row. Child details such as participants and fields advance the parent's version on correction. Require a source on each derived record, including selected input versions through dependency. Parent-owned records are independent.

Use Unicode character offsets into the original message, zero-based half-open, with start strictly below end and end within length. Known extractions require both offsets and a live source in the same family. Unstated fields have neither value nor span. No inferred causes, personality, scores or ranks. When wording expires clear message text, reply block wording and quoted ranges atomically. Mark previously sourced fields expired, preserving allowed closed-list values. Expired words cannot be reconstructed from revisions. Structured plans, answers, goals, claim links and observations survive until deletion subject to the separate rules for typed free text (D36).

Lock the expected current version on change. Reject stale writers, advance exactly once, retain only permitted old fields until their explicit deadline. Invalidate downstream records transitively and cancel dependent jobs. When deleting a source remove its edges, drop derived records left without sources and mark others for rebuild from surviving sources only. Remove stale context links on record deletion. Deleting a reply unlinks a parent-owned goal. Remove obsolete revisions and labels with the source. Recheck source existence and version at worker commit. T11 orchestrates the cascade. T2 requires integrity checks rejecting a transaction that leaves dangling or stale usable data.

## Family · answers and prompts

| Table | Contract |
| --- | --- |
| incident | conversation, anchor_message from that conversation, opened_at, closed_at?, version. A stable episode identified explicitly, never inferred by matching words. |
| prompt | conversation, child?, reply?, plan?, kind code, question_version?, opened_at, expires_at, outcome code. Require the appropriate origin and child for a clarification. |
| answered_question | child, incident, fact UUID, question_version, prompt U, source_message, source_version, answered_at, value_code? (reviewed option or declined while current), span_start?, span_end?, prompted flag true, version, valid_until, invalidated_at?, reason_code?. Match child, prompt, conversation, incident, question and fact. Source FK to record_version of that message. Partial U(child,incident,fact,question_version) where invalidated_at absent. Index valid_until. |

**D51 / DR-27, approved in principle on 21 Dec.** Reuse is bounded by the exact family, child, incident, fact and question version while current. Declined is an explicit response supplying no fact. Silence creates no answer. For free-text replies use only a reviewed option supported by a span, otherwise keep the fact unknown. A fixed choice references the reviewed option or the decline marker. A textual answer requires the validated message span for a known value. No answer prose is copied. Ambiguity needs confirmation under F02-A10.

**Proposed for approval, no default.**

1. Reuse only in the originating open conversation and incident with the same reviewed question identity and version. Set valid_until to the source text expiry. Stop earlier at incident or conversation close, source correction/deletion, loss of consent, question withdrawal or replacement. Check live conditions on every read, even before cleanup. Missing or uncertain identity means no reuse. Expiry removes reusable value and spans, leaving only the permitted prompt outcome for duplicate suppression. Delete linked evidence with the parent record.
2. An explicit new or corrected response from the parent replaces the prior response atomically under version check. Invalidate the old row first, preserve only retention-bounded history and invalidate derivatives. No silent promotion of a decline. An expired row must be invalidated before replacement.
3. Suppress routine repeats in that conversation after answer or refusal, including after expiry or a wording revision (F02-AC21, F03-AC11). Stale evidence yields unknown and holds any card needing it. Invite correction only at the parent's initiative. A new incident in a later conversation may ask afresh if needed. Never carry the value forward automatically.
4. Safety questions follow F03 and SR-20 exclusively. This record cannot suppress checks, lower a tier or resolve an event. A refusal keeps the tier and cannot prompt a next-turn repeat (F03-A05). Later repetition needs the reviewed rule. A restored concern requires the reviewed question again before lowering (F03-AC40). No new clinical exception or I/O on the safety path.

## Family · plans, goals and scheduled work

| Table | Contract |
| --- | --- |
| plan | child, source_reply?, owning_card_version, variant code, accepted_wording text, adaptation code?, adaptation_note text?, origin code, state and pause codes, goal?, checkin_at?, attention (ok or needs_attention), attention_reason? and attention_at? required together for needs_attention, version. Require original reply on acceptance. |
| plan_card | K(plan,card_version), include owner and all contributors from the reply. Keep after unlink. |
| goal | child, source_reply?, origin code, behaviour_text, criteria_text, counting_mode code, opportunity_slots integer list, help_relevant flag, criteria_version, review_date, state (active or closed), version. Partial U(child) when active. |
| checkin | plan, occurrence_no positive, state, due_at, displayed_at?, expires_at, tried?, feasible?, helped?, made_worse?, barrier?, help_level?, decision?, missing_reason? (F04 codes), what_happened? and note? text, answer_version?, version. U(plan,occurrence_no). Partial U(plan) in queued, held, pending or displayed. Other states answered, dismissed, ignored, expired and cancelled. |
| goal_observation | goal, criteria_version, opportunity_date in parent's local calendar, slot, outcome code, help_level code?, source_checkin, version. U(goal,criteria_version,opportunity_date,slot). Require the same child and applicable criteria at capture. |
| job | kind code, deduplication_key UUID U, state, run_at, attempts, retry_limit, lease_token? and lease_until? paired for running, cancelled_at? required only for cancelled. Index (state,run_at) and running lease expiry within family. |
| job_source | K(job,record,version), FK record_version. Remove obsolete links only after cancellation or completion. |
| job_effect | K(job), effect_key UUID U, applied_at. Require matching completed job at commit. |

D08 allows no goal and no initial check-in, or one initial occurrence. Link only same-child goals. Unlink deleted source replies from plans and goals. P05/DR-11 admits queued, running, done, failed and **cancelled**. Queued or running may be cancelled even with a live lease. Serialize cancellation and completion on the job row. Verify running state, matching live lease, all source versions and absence of tombstones before committing the unique effect and done together. Reject any transition out of cancelled, any effect for it and any attempt to recycle its key. Only expired running work can be reclaimed. Preserve cancellation through retries. Scheduling, provider effects and choice of job key under C36/P04 or new types under P06 remain separate decisions.

## Family · safety and reports

| Table | Contract |
| --- | --- |
| safety_event | conversation? (unlink to family history when absent), kind code, detected_at, boot_number?, family_epoch?, U(boot_number,family_epoch) for detections, rule IDs, tier code, action code, observed_version?, consent_snapshot? (on, off, unknown), restoration? (active or history_only), reason code. Detection id is the event id. |
| safety_context | K(conversation), tier code, safety_state_version, restored flag, question_version? and prompt? together. |
| safety_trigger | K(conversation,event,trigger_code), links context to provenance safety_event, affected_person and currency codes, child?, unresolved flag. |
| event_target | K(resolution_event,concern_event), both safety_event references, distinct and appropriate kinds. Only named concerns resolved. |
| question_target | K(prompt,concern_event,trigger_code), require the open question and corresponding safety_trigger. |
| exclusion | card U across versions, adverse_report_id, reinstating_decision_id?, reinstated_at? paired. |

DR-14/22/26 store codes and references only. Order detections by boot number then family epoch. Generate neither ordering nor content from arrival time. Resolution and lowering events are database-only. Require ordering fields and snapshot for detections. For non-detection events omit detection-only fields and reference their targets. Store no message, reply, alias or question wording here. No storage-off workflow or decision on D40/D46–49. DR-18 is a local queue format outside the database.

## Content · immutable references and reviewed data

| Table | Contract |
| --- | --- |
| asset | asset_id, kind, version, hash, placeholder and synthetic flags, approval_state, approver_role?, approver_staff_id?, approved_at?, review_date?, next_check_date?, source_environment? and exported_at? paired. U(asset_id,version). Require complete approvals when approved, review date for approved cards/bundles and next check for verified contacts. |
| card | permanent_placeholder flag immutable, serving_hold flag, reason code? and lifting_reviewer_id? as applicable. |
| card_version | card, version, asset U, lifecycle (draft, in review, approved, published, withdrawn), reviewer_id?, review_date?, replacement_version?, general_variant code, goal_template_asset?, permitted_adaptations code list. U(card,version), one published per card. Match asset version, placeholder and review evidence. |
| card_incompatibility | K(card_version,other_card), disallow self. |
| card_claim | card_version, asset U, claim_type and variant codes, wording text, locked flag, evidence_ref UUID, U(card_version,id). |
| card_condition | card_version, class (safety critical, applicability, personalisation), fact UUID, question_version, exclusion flag, caution_claim? required for exclusion and belonging to same version. |
| question_version | asset U, fact UUID, wording text, U(id,fact). Version and stable question identity come from asset. |
| question_option | K(question_version,option_code), wording text. Declined reserved separately. |
| card_example | card_version, asset U, wording text. |
| card_embedding | card_version, model_version, embedding vector, U(card_version,model_version). No dimension or model selection until approved. |
| content_transition | card_version, from_state, to_state, staff_id, occurred_at, reason code, reviewed_hash. Append-only. |
| contributor | K(card_version,staff_id), first_contributed_at. Preserve every creator and editor. |
| bundle_entry | asset U, entry_key code, wording text. |
| manifest_entry | K(manifest_id,asset), hash matching the asset. |
| referral_contact | asset U, country code, service text, verified_date. |
| rule | asset U, rule_key code, versioned definition (validated JSON object). |

Asset metadata follows SR-18 for every reviewed item, including templates and rules. No seed text. No lifecycle change may clear the card marker. Published versions require review evidence. Restrict mutation of approved evidence and referenced versions. T4 owns the editor, draft importer, source catalog and serving gate. Clinical facts and questions remain reviewed data. No invented taxonomy, hold threshold, reviewer decision or P16 expansion.

## Ops · no family content

| Table | Contract |
| --- | --- |
| gap_log | K(event_type,age_band,intent), codes only. One distinct combination, no identifiers or text. |
| adverse_report | family_id, card, severity code, created_at, U(family_id,id,card). Composite reference from exclusion with same family and card. |
| severity_history | family_id, report, sequence, actor_kind code, actor_id?, severity code, occurred_at. K(family_id,report,sequence). Same-family report reference. |
| tombstone | family_id, record_kind, record_id, client_message_id? required only for messages, deleted_at, retain_until. U(family_id,record_kind,record_id), unique message client ID within family. |
| deletion_request | family_id U, sign_in_subject UUID, state and provider_step codes, requested_at, completed_at?, retain_until. Index pending state and retention deadlines. |

Operational rows carry only identifiers and required status, timing or classification metadata. No aliases, narrative, hashes of text or family payloads. Protect every ops table containing family_id with the same forced policies as family. Purge linked adverse history and reports with family deletion. Only the two deletion records outlive it. No staff projection pending D27. DR-05 output projections require a later approved contract.

**D32 / DR-06 placement proposed for approval.** Keep the current ops ledger on the original database outside the restore target. Always restore family data to a separate isolated target, never roll back the live ledger. Freeze writes, establish a complete current ledger checkpoint and reconcile all IDs including message client IDs and outstanding provider steps. Copy the ledger forward under restricted operator control, reapply deletions and verify absence before cutover. If the original is lost, require an independently durable current copy with verified completeness. Without that evidence keep traffic closed. An old snapshot cannot certify itself. No second service is authorized here. Establish independent recovery arrangements and operator evidence before claiming hosted protection.

Retain deletion IDs at least through the oldest recoverable backup horizon and maximum safety queue age, and through outstanding provider work. Never purge with unknown bounds. Set explicit legal and engineering deadlines before enabling cleanup. No arbitrary durations for D06, D36 or backup deletion. T2 tests two independent synthetic states, including unavailable and stale evidence. T13 owns the full restore drill.

## Access matrix and bootstrap

A separately authorized administrator provisions the four roles, private namespaces owned by migrator, T1 bookkeeping namespace and vector extension. Verify vector type access and SR-09 advisory-lock function privileges. No service runs as administrator or migrator. Remove public and future default object privileges including function execution on owned objects. Deny public schema creation and temporary object creation to runtime identities. Verify effective memberships and grants, including inherited privileges. Do not change Supabase-managed identities.

| Identity | Family | Content | Ops and bookkeeping |
| --- | --- | --- | --- |
| migrator | Owns schema and tables. FORCE applies, no row policy for ordinary owner queries. | Owns schema and tables. | Owns ops and app. Only migration runner uses ledger of applied files. |
| app_runtime | Scoped read and insert via records except job_effect (read only). Scoped updates of mutable fields only. Delete only released slots and owned detail links during correction. No direct mutation of job effects, identity bindings, immutable history or terminal jobs. | Read approved serving metadata, versions, conditions, claims, examples, embeddings, question/options, templates, rules, contacts and bundles. Historical cited versions readable for history. No writes. | Insert gap codes via one restricted function. Scoped read/insert of adverse reports, severity history, deletion requests and tombstones. No bookkeeping access. |
| worker_runtime | Scoped read of job, sources, effects, registry, consent, plans, check-ins, goals, observations, messages, replies, blocks, fields, labels, revisions and dependencies. Update job leases/state and expiry fields, insert job effects and rebuilt labels and dependencies, remove expired revisions. | None. | Scoped read of tombstones and requests, update provider step, state and completion time only. No bookkeeping access. |
| staff_runtime | No usage or grants, even with family scope. | Via content_admin only, read and create versioned content and append audit evidence. Update draft fields and approved lifecycle/hold fields only. No deletion or audit mutation. | None. |
| PUBLIC, anon, authenticated, service_role | None | None | None |

Everything else denied. Grant schema usage only for listed operations. Enforce immutable keys, scope, audit rows, job transitions and version rules even when a table permits update. Restrict gap insertion to the three typed arguments with a fixed trusted search path and no arbitrary query facility. No runtime ownership, superuser, bypass, role administration, role elevation, replication, DDL, TRUNCATE or grant options. No public views, owner-executed family functions or privileged shortcuts. Additional worker dispatch, account purge and identity lookup permissions require their own reviewed contracts. In T2 prove lifecycle constraints with scoped test-only transactions in the disposable database. Never add test privileges to runtime roles.

**Transaction invariant.** Enable and force RLS on every family table and family-scoped ops table in the same transaction as creation. For each allowed command compare family_id to the transaction-local trusted UUID in app.family_id. Check both visibility of old rows and proposed new rows. Missing, blank or invalid scope fails closed. Use parameter-bound SET LOCAL semantics on a fresh transaction, reject nested rebinds, and clear on commit, rollback and exception. No session-level scope. Authentication must bind the authorized family before access. A mutable database setting cannot authenticate a client. Never give browsers SQL or accept a request-supplied family as authority. Observe SR-09 lock order. No worker-wide bypass.

**S2.** Disable the Data API for this project and exclude family, content, ops and app from exposure. No browser access to tables, functions or privileged roles. Verify provider defaults and effective grants separately on an authorized synthetic project. Until then record hosted behavior as unverified. Keep T6's dedicated session lock separate from transaction pooling.

## Falsification checks before acceptance

Run the [brief's proof matrix](../../docs/briefs/T2.md) on each change. Compare catalog and expected table sets both ways, including new joins and ops. For every permitted action prove a positive own-family case. Use two populated synthetic families in both directions as the actual app and worker roles. Test broad scan, direct lookup, insert, update including moving rows, delete and foreign links, including guessed IDs and duplicate keys. Reject unauthorized grants, check zero visible or changed rows where filtered, and verify victim data unchanged in a separate transaction. Deny staff at the privilege boundary on every family table. Test owner FORCE, provider stand-ins, default grants, function paths and connection reuse after errors. Include deterministic concurrent goal and cancellation races. Review logs for synthetic canaries. No hosted, runtime or migration proof is implied by review of this document.
