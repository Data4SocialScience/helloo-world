# T2 schema contract · version 1

**Design approved in PR A. Migration sign-off pending.** The [brief](../../docs/briefs/T2.md) defines acceptance. This proposal covers the first migration and the transaction boundary. It contains no executable SQL. Approval grants no authority to create infrastructure or release the app.

## What a parent can rely on

Each account has one caregiver and one family. Every family link includes the owning family, even when a parent has only one child. The database checks reads and proposed writes. Expiring a quotation leaves the structured observation and its provenance. A correction changes the version seen by future work. A parent can accept a plan without creating a goal. A declined clarification never becomes evidence about a child.

## Relationship diagram

The diagram groups the major ownership and evidence paths. The field catalog below is the exhaustive T2-01 table inventory. The diagram is selective. Every family edge carries family_id. Dotted edges to ops denote identifiers that survive deletion, without reverse access to family data.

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
  PROMPT o|--o{ ANSWERED_QUESTION : originates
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
  ADVERSE_REPORT ||..o| EXCLUSION : links
  FAMILY ||..o{ TOMBSTONE : survives
  FAMILY ||..o| DELETION_REQUEST : survives
```

T2-01/02 cover the entire catalog. T2-03–05 cover identity through dependency, T2-06 plans and jobs, T2-07 messaging and safety, T2-08 content, T2-09 ops and T2-10 answered questions.

## Reading the catalog

- Every family table has a required UUID family_id referencing family.family, including joins and the record registry. The root's primary key is family_id. Other tables have an additional UUID id and primary key (family_id, id) unless a key K is specified in its place. K and unique U in family implicitly start with family_id. Other schemas use UUID id as primary key unless K replaces it. Index every referencing tuple in order unless a key already covers its prefix. Unique keys use B-tree indexes. No implicit global uniqueness on family data except the external sign-in subject.
- All fields required unless suffixed ? or described as conditional. IDs, tokens, staff and references are UUID. A table name used as a field denotes a foreign key to that table. Family references always include family_id. Matching parent and child, conversation, card, source kind and version are enforced with composite candidate keys and references or deferred integrity checks. Never accept unverified IDs in arrays or generic payloads.
- Times and expiries are timestamptz, dates are date, versions and counters bigint, month/year/positions/slots and offsets integer, flags boolean, hashes bytea, wording text. Codes are constrained text from the named source's finite set or a versioned reviewed lookup, never arbitrary prose. A list denotes a typed array of the named scalar with validated elements. Versions start at one, counts and offsets at zero or above. No defaults for policy values or unknown facts.
- Keys are immutable. Every direct family root FK cascades on root deletion. Owned detail joins may cascade with their parent. For all remaining intra-family links use deferrable NO ACTION checked at commit, including cyclic registry and current-version links. Explicitly unlink optional relationships before deleting a single record. Check final surviving rows, never intermediate cascade order. A missing parent for any surviving detail fails. Content and ops never cascade from family removal. Retain referenced content versions.
- Whole-family purge order (T2-09, T13 execution). Fence new work and durably record the D32 request and required tombstones first. Lock the family, cancel active jobs, remove family exclusions and their family-side report links, then delete the root in one scoped transaction. Validate zero surviving family rows at commit. Mandatory membership checks apply only to surviving roots. Verify the independent deletion evidence before provider completion. No ops report has a foreign key to the family root. Leave the identifier-free report and all severity history intact.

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
| message | conversation, client_message_id U, text_hash?, text?, received_at, expires_at, storage_mode_at_admission (on), consent reference, safety_state_version_read, lease_token, version. Index expiry while text present. |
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

Use Unicode character offsets into the original message, zero-based half-open, with start strictly below end and end within length. Known extractions require both offsets and a live source in the same family. Unstated fields have neither value nor span. No inferred causes, personality, scores or ranks. Require message.text_hash while text is live. At expiry clear the hash atomically with message text, reply block wording and quoted ranges. Never copy it to revisions. Retain the client ID for SR-10 expired-retry handling without comparing expired words. Mark previously sourced fields expired, preserving allowed closed-list values. Expired words cannot be reconstructed from revisions, and no caller can write text or a hash back onto a message whose text has expired. Reply wording shares the message's raw-text retention: the message's expiry clears its reply blocks whatever each reply's own deadline. Structured plans, closed-list check-in answers, goals, claim links and observations survive until deletion subject to the separate rules for typed free text (D36). Clarification answers are governed separately by D51 below.

Lock the expected current version on change. Reject stale writers, advance exactly once, retain only permitted old fields until their explicit deadline. Invalidate downstream records transitively and cancel dependent jobs. When deleting a source remove its edges, drop derived records left without sources and mark others for rebuild from surviving sources only. Remove stale context links on record deletion. Deleting a reply unlinks a parent-owned goal. Remove obsolete revisions and labels with the source. Recheck source existence and version at worker commit. T11 orchestrates the cascade. T2 requires integrity checks rejecting a transaction that leaves dangling or stale usable data.

## Family · answers and prompts

| Table | Contract |
| --- | --- |
| incident | conversation, anchor_message from that conversation, opened_at, closed_at?, version. A stable episode identified explicitly, never inferred by matching words. |
| prompt | conversation, child?, reply?, plan?, kind code, question_version?, opened_at, expires_at, outcome code. Require the appropriate origin and child for a clarification. |
| answered_question | child, incident, fact UUID, question_version, prompt?, source_message, source_version, answered_at, value_code? (required while current, reviewed option or declined), span_start?, span_end?, prompted flag, version, valid_until, invalidated_at?, reason_code?. Match child, conversation, incident, question, fact and any prompt. Require a matching prompt for a prompted reply. Only a parent-initiated correction may have no prompt, with prompted false. Partial U(prompt) for non-null prompts on non-invalidated rows. Source FK to record_version of that message. Partial U(child,incident,fact,question_version) where invalidated_at absent. Index valid_until. |

**D51 / DR-27, approved in principle on 21 Dec.** Reuse is bounded by the exact family, child, incident, fact and question version while current. Declined is an explicit response supplying no fact. Silence creates no answer. For free-text replies use only a reviewed option supported by a span, otherwise keep the fact unknown. A fixed choice references the reviewed option or the decline marker. A textual answer requires the validated message span for a known value. No answer prose is copied. Ambiguity needs confirmation under F02-A10.

**Answer lifecycle in the approved design.**

1. Reuse only in the originating open conversation and incident with the same reviewed question identity and version. Set valid_until to the source text expiry. Stop earlier at incident or conversation close, source correction/deletion, loss of consent, question withdrawal or replacement. Check live conditions on every read, even before cleanup. Missing or uncertain identity means no reuse. At expiry set invalidated_at and reason_code, erase value_code (including declined), span_start and span_end and scrub those fields from revisions. Retain only family_id, id, child, incident, fact, question_version, optional prompt reference, source_message and source_version references, answered_at, prompted, version, valid_until, invalidated_at and reason_code. These fields support provenance and duplicate suppression only. The separate prompt outcome cannot supply a fact. Delete linked evidence with the source or family.
2. An explicit new or corrected response from the parent replaces the prior response atomically under version check. Lock the current scope and verify its expected version. Invalidate the prior row first, advancing its version, then insert a new row with a fresh record ID, initial version and its own source. Reuse the original prompt reference only when applicable. A parent correction needs no new prompt. Roll back both changes on conflict. Invalidate derivatives of the old record. Prior values expire at their original deadline even if already invalidated. At expiry an answer that already ended (replaced, corrected) loses its value and span but keeps its reason and time. A parent correction is accepted only against the row it invalidated in the same transaction. Never reactivate a stale row or promote a decline to a fact.
3. Suppress routine repeats in that conversation after answer or refusal, including after expiry or a wording revision (F02-AC21, F03-AC11). Stale evidence yields unknown and holds any card needing it. Invite correction only at the parent's initiative. A new incident in a later conversation may ask afresh if needed. Never carry the value forward automatically.
4. T8 owns the live check through records. Before cleanup runs, test a matching current answer against a closed incident, withdrawn version, changed source, revoked consent and exact expiry boundary. Only the live positive control may supply a fact. T2-10 verifies the supporting data and constraints.
5. Safety questions follow F03 and SR-20 exclusively. This record cannot suppress checks, lower a tier or resolve an event. A refusal keeps the tier and cannot prompt a next-turn repeat (F03-A05). Later repetition needs the reviewed rule. A restored concern requires the reviewed question again before lowering (F03-AC40). No new clinical exception or I/O on the safety path.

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

D08 allows no goal and no initial check-in, or one initial occurrence. Link only same-child goals. Unlink deleted source replies from plans and goals.

**Cancellation.** P05/DR-11 admits queued, running, done, failed and **cancelled**. Only app_runtime via records may move a queued or running job to cancelled in a scoped correction or deletion, even with a live lease. Retain every job row and immutable deduplication key until whole-family deletion, including cancelled jobs after their sources disappear. Serialize cancellation and completion on the job row. Verify running state, matching live lease, all source versions and absence of tombstones before committing the unique effect and done together. Reject any transition out of cancelled, any effect for it and any attempt to recycle its key. Only expired running work can be reclaimed. Preserve cancellation through retries.

**Worker writes.** For every worker data change, including inserts of labels, registry entries and dependencies, updates, scrubs and deletes, require a deferred caller check bound to the exact family, executing job and effect. Capture this binding at write time, including the old key for deletes. Require a matching job_effect created in this transaction, its job done and uncancelled under the original lease, the approved job kind and target, and all locked job_source versions equal to live record.current_version with no tombstone. A missing binding, unrelated effect, stale but retained version or earlier committed effect fails the entire transaction. Require a complete source set for each derived write. Keep source links through validation. Lease acquisition, retry and failure bookkeeping alone produce no data effects and cannot authorize them.

Scheduling, provider effects and choice of job key under C36/P04 or new types under P06 remain separate decisions.

## Family · safety and reports

| Table | Contract |
| --- | --- |
| safety_event | conversation? (unlink to family history when absent), kind code, detected_at, boot_number?, family_epoch?, U(boot_number,family_epoch) for detections, rule IDs, tier code, action code, observed_version?, client_message_hash? (hash of the client message ID), response_key? (bundle response code), consent_snapshot? (on, off, unknown), restoration? (active or history_only), reason code. Detection id is the event id. |
| safety_context | K(conversation), tier code, safety_state_version, restored flag, question_version? and prompt? together. |
| safety_trigger | K(conversation,event,trigger_code), links context to provenance safety_event, affected_person and currency codes, child?, unresolved flag. |
| event_target | K(resolution_event,concern_event), both safety_event references, distinct and appropriate kinds. Only named concerns resolved. |
| question_target | K(prompt,concern_event,trigger_code), require the open question and corresponding safety_trigger. |
| exclusion | card U across versions, reinstating_decision_id? and reinstated_at? paired. Required immutable adverse_report_id. Deferred composite reference (adverse_report_id, card) to ops.adverse_report. One family/card contribution even after amendment or reinstatement. |

SR-17 §7 and F03 §8.1 require both client_message_hash and response_key for retryable client-message safety responses, including replay. Both are absent for non-response events such as resolutions. Enforce the pair by kind and a partial unique key (family_id, client_message_hash, response_key) wherever the pair is present. This hash never derives from message text. A repeated detection with a fresh event ID and order key still records only one response. Replay of the original event ID remains a no-op.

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
| setting_change | setting code (adverse_report_retention, draft_citation), sequence U per setting, enabled flag, retention_days? (positive; required exactly when the retention limit is on, absent for draft_citation), changed_by? staff UUID, changed_at, reason text (non-blank, at most 500 characters). Append-only; the latest sequence per setting is current. |
| preview_exception | exactly one of card_version? or question_version?, item_asset (that version's own asset, set by the database), sequence U per item, allowed flag, changed_by? staff UUID, changed_at, reason text as above. Append-only; the latest sequence per item is current. |

### Founder decisions, 24 Dec 2026: D-A report retention and D-B draft gate

Both settings live in the database as append-only staff logs (decisions.md §2, 24 Dec). A change is a new row: staff identity required, time stamped by the database, sequence one after the latest, and a reason. No role can update or delete a row. No family or worker role can append one. Changes reach the database only through content_admin as staff.

- **D-A.** Surviving anonymous adverse reports and their severity history are kept for the retention setting: **90 days by default**, written once by the first migration as the setting's first row. The period can be changed, or the limit turned off, by a new row. The database sets each report's expires_at from the setting in force at creation (absent when the limit is off); the application cannot supply or change it, and history follows its report. A missing setting refuses the report. **90 days is a placeholder for legal and clinical confirmation before launch.** The job that deletes expired, detached reports belongs to T10/T13; T2 builds none. Whether a later change should re-date existing reports, and whether the clock should start at erasure rather than creation, is for T13 with that confirmation.
- **D-B.** A family may cite (reply_card, plan_card, plan owning version, prompt question) only an approved or published card version or an approved question version. Staff may allow drafts with the global draft_citation switch, or one version with a preview exception. Both open only versions not yet approved: card versions in draft or in review, question versions whose asset is unapproved. A withdrawn version stays blocked in every case. Both default off; a missing or unreadable setting means blocked (draft_citation). While allowed, the version, and its asset's metadata but no wording, is also readable to app_runtime so it can be served; every other content read requires an approved asset. A version already cited stays readable to that family as history after the switch or exception is withdrawn. The pre-launch audit checks that the switch is off before any family use.

**For the pre-launch audit.** Safety question versions are gated too: every safety question version must be approved before families use the app, or the safety prompt is refused. The database cannot verify the staff ID on a settings or exception change: the staff admin service (content_admin) must fill it from the signed-in staff member.

Asset metadata follows SR-18 for every reviewed item, including templates and rules. No seed text. No lifecycle change may clear the card marker. Published versions require review evidence. Restrict mutation of approved evidence and referenced versions. T4 owns the editor, draft importer, source catalog and serving gate. Clinical facts and questions remain reviewed data. No invented taxonomy, hold threshold, reviewer decision or P16 expansion.

## Ops · no family content

| Table | Contract |
| --- | --- |
| gap_log | K(event_type,age_band,intent), codes only (event_type at most 24 characters). One distinct combination, no identifiers or text. |
| adverse_report | Opaque random id, card referencing content.card, severity code (at most 16 characters), created_at, expires_at? set by the database (D-A). U(id,card). Index expiry. No family, account, child or message identifier and no text. |
| severity_history | K(report,sequence), report references adverse_report, actor_kind code (the application records parent only while D27 is open), occurred_at and severity code (at most 16 characters). Append only. No family identifier or text. |
| tombstone | family_id, record_kind, record_id, client_message_id? required only for messages, deleted_at, retain_until. U(family_id,record_kind,record_id), unique message client ID within family. |
| deletion_request | family_id U, sign_in_subject UUID, state and provider_step codes, requested_at, completed_at?, retain_until. Index pending state and retention deadlines. A new request is pending and queued, with no completion time. |

Operational rows carry only identifiers and required status, timing or classification metadata. No aliases, narrative, hashes of text or family payloads. Protect every ops table containing family_id with the same forced policies as family. Only the two deletion records may retain family identifiers after deletion. No staff projection pending D27. DR-05 output projections require a later approved contract.

### Adverse reports after account deletion · option 1 approved 23 Dec

The only family link lives in family.exclusion under forced RLS. In one transaction create the link with a fresh opaque ID, insert its matching ops report and append severity history. Reject adoption of an existing report, including a previously detached one. Amend through the same link and count one contribution per family and card while linked. Never put a family identifier or narrative into either ops table. On account deletion remove the link with the family and preserve both operational tables unchanged. After erasure a new account cannot be matched to the old one. This authorizes neither D27 staff access nor D43 thresholds.

**D32 / DR-06 placement in the approved design.** Keep the current ops ledger on the original database outside the restore target. Always restore family data to a separate isolated target, never roll back the live ledger. Freeze writes, establish a complete current ledger checkpoint and reconcile all IDs including message client IDs and outstanding provider steps. Copy the ledger forward under restricted operator control, reapply deletions and verify absence before cutover. If the original is lost, require an independently durable current copy with verified completeness. Without that evidence keep traffic closed. An old snapshot cannot certify itself. No second service is authorized here. Establish independent recovery arrangements and operator evidence before claiming hosted protection.

Retain deletion IDs at least through the oldest recoverable backup horizon and maximum safety queue age, and through outstanding provider work. Never purge with unknown bounds. Set explicit legal and engineering deadlines before enabling cleanup. No arbitrary durations for D06, D36 or backup deletion. T2 tests two independent synthetic states, including unavailable and stale evidence. T13 owns the full restore drill.

## Access matrix and bootstrap

A separately authorized administrator provisions the four roles, private namespaces owned by migrator, T1 bookkeeping namespace and vector extension. Verify vector type access and SR-09 advisory-lock function privileges. No service runs as administrator or migrator. Remove public and future default object privileges including function execution on owned objects. Limit direct CREATE and TEMP revocations to the runtime roles. Do not change database-wide PUBLIC TEMP or provider defaults. Check effective grants including PUBLIC. If inherited rights defeat the restriction, report the gap for operator resolution before claiming isolation. Verify effective memberships and grants, including inherited privileges. Do not change Supabase-managed identities.

| Identity | Family | Content | Ops and bookkeeping |
| --- | --- | --- | --- |
| migrator | Owns schema and tables. FORCE applies, no row policy for ordinary owner queries. | Owns schema and tables. | Owns ops and app. Only migration runner uses ledger of applied files. |
| app_runtime | Scoped read and insert via records except job_effect (read only). Scoped updates of mutable fields only. Delete only released slots and owned detail links during correction. No direct mutation of job effects, identity bindings, immutable history or terminal jobs. | Read approved serving metadata, versions, conditions, claims, examples, embeddings, question/options, templates, rules, contacts and bundles. Historical cited versions readable for history. Drafts readable only while the D-B switch or that item's exception allows them. Read the value columns of the two setting logs, never who or why. No writes. | Insert gap codes via one restricted function. Scoped read/insert of deletion requests (pending only) and tombstones. Forced RLS via the current family exclusion only. Read and insert matching reports (id, card, severity, created_at; never expires_at) and parent history, update report severity only. No report deletion, history mutation or relinking. No bookkeeping access. |
| worker_runtime | Scoped reads limited to the verification columns below plus scheduling times, attempt counters, plan and check-in states, goal criteria versions and observation slots. Update job leases and worker transitions (never cancel, no grant on the cancellation time), expiry fields including answer scrubbing, insert job effects and rebuilt labels with their registry, version and dependency rows, remove expired revisions. | None. | Scoped read of tombstones and requests, update provider step, state and completion time only. No bookkeeping access. |
| staff_runtime | No usage or grants, even with family scope. | Via content_admin only, read and create versioned content and append audit evidence. Append D-A and D-B setting and exception rows. Update draft fields and approved lifecycle/hold fields only; never the permanent placeholder marker. No deletion or audit mutation. | None. |
| sign_in_lookup (T3) | Owns one read-only function; reads `account.subject` and `account.family_id` only. See T3 additions | None | None |
| PUBLIC, anon, authenticated, service_role | No application grants | No application grants | No application grants |
| postgres, supabase_admin, supabase_read_only_user and all other privileged managed or administrative identities | Operator only, never runtime | Operator only | Operator only |

Everything else denied. Grant schema usage only for listed operations. Enforce immutable keys, scope, audit rows, job transitions and version rules even when a table permits update. Restrict gap insertion to the three typed arguments with a fixed trusted search path and no arbitrary query facility. For T2-09 exercise root deletion separately in a disposable database as a scoped, non-owner purge fixture with only root deletion and integrity-check reads. Do not grant purge to either runtime. The fixture tests FK ordering only and cannot stand in for either runtime or the future T13 operation. No runtime ownership, superuser, bypass, role administration, role elevation, replication, DDL, TRUNCATE or grant options. No public views, owner-executed family functions or privileged shortcuts. Never add test privileges to runtime roles.

**Credential custody.** The designated database operator holds customer-controlled administrative credentials and controls migration-only access for migrator. Supabase retains provider-managed credentials. Service-role credentials stay under operator control if issued. None belongs to a running service. Before hosted sign-off, the operator inventories every role with superuser, BYPASSRLS, replication, pg_read_all_data, ownership or inherited and switchable access to such roles, including service_role. Record effective capabilities separately, including who can actually bypass RLS. Verify every runtime identity lacks each route. Do not assume attributes from role names. Use role names and flags only in evidence.

### Integrity checks under forced policies

Every application trigger and constraint function, including deferred checks, runs as the caller (SECURITY INVOKER), with a fixed trusted search path of pg_catalog followed by pg_temp and fully qualified application references. No owner execution or runtime role switches. Missing expected rows or scope fail closed.

- **Identity fails closed.** Each check accepts only the exact identities it names (app_runtime, worker_runtime, or staff_runtime for the setting logs) and refuses any other with runtime_identity, including a login role that inherits a runtime role without SET ROLE. PR C must connect with SET LOCAL ROLE to the runtime role. The one named exception is FK delete cascades. Their BEFORE checks run as the table owner (migrator); their AFTER checks run once the statement ends, as the deleting identity. Delete-path checks let the owner pass, and let any other identity pass only when the family's root row is already gone (a whole-family purge). T13's purge identity therefore needs the same root-row read as the T2-09 fixture. T13 must also name its purge role explicitly in these checks, because today they test whether the root row is visible to the caller, not whether it is gone.
- **Fixed reasons.** Every refusal raises a fixed, data-free constraint name (for example job_cancelled, effect_source, draft_citation), so tests prove the intended reason, including at commit. No row data appears in an error.
- **No savepoints.** Three checks recognise rows written by the current transaction through xmin, which inside a savepoint is the subtransaction's: the worker's dependency on its new label, a moment's details in the transaction that created it, and a parent correction's replaced answer. PR C must not use savepoints around these writes; a write inside one is refused (or, for moment details, versioned) rather than accepted. Use native composite keys for referential integrity. Restrict extra reads to the columns below, under the same policies.

| Caller | Verification reads |
| --- | --- |
| app_runtime | Family and row IDs, account and caregiver bindings, child, reporter and participant links, conversation, incident and prompt links, message text length and expiry, consent state, answer and safety references, record kind/current version, version and dependency endpoints, job state, lease, sources, effect keys, linked report IDs, cards, severity and history sequence, and tombstone IDs. For content links read asset version, approval and withdrawal state, card, claim, fact and option keys. |
| worker_runtime | Family and row IDs, child ID, moment message and reporter IDs, conversation ID and close time, message conversation, version and expiry, field offsets, reply and block keys, answer ID, source version, expiry and invalidation times, consent state, record kind/current version and rebuild flag, record_version keys, revision deadlines, dependency endpoints, label and moment links, job and effect keys, kind, lease, state, source versions, deletion request state and tombstone IDs. For new labels verify the moment link and registered version against the scoped source set. No reads of aliases, answer values or message wording for checks. |
| staff_runtime | Content keys, versions, contributor and reviewer IDs, lifecycle, approval, hash, placeholder, claim, question and option fields only for content checks. No family checks or grants. |

### Open access paths

PR B must leave these patterns possible without granting cross-family scans or bypass. Each requires its own approved permissions contract.

| Owner | Candidate for review |
| --- | --- |
| T3 sign-in | **Specified in [T3 additions](#t3-additions--migration-0002).** `sign_in_lookup` resolves a verified subject to one family ID. Membership is rechecked inside that family's transaction. |
| T10 dispatch | Restricted due-work index returns a leased job and family ID only. Recheck lease, sources and cancellation under that scope. |
| T13 account purge | Restricted pending-request queue supplies one authorized family ID and request ID. Recheck the request under scope before a dedicated purge operation. |
| T13 restore reconciliation | Isolated operator reads current deletion IDs outside the restore target and reconciles one family per transaction before admitting traffic. |

**Transaction invariant.** Enable and force RLS on every family table and family-scoped ops table in the same transaction as creation. For each allowed command compare family_id to the transaction-local trusted UUID in app.family_id. Check both visibility of old rows and proposed new rows. Missing, blank or invalid scope fails closed. Use parameter-bound SET LOCAL semantics on a fresh transaction, reject nested rebinds, and clear on commit, rollback and exception. No session-level scope. Authentication must bind the authorized family before access. A mutable database setting cannot authenticate a client. Never give browsers SQL or accept a request-supplied family as authority. Observe SR-09 lock order. No worker-wide bypass.

**S2.** Disable the Data API for this project and exclude family, content, ops and app from exposure. No browser access to tables, functions or privileged roles. Verify provider defaults and effective grants separately on an authorized synthetic project. Until then record hosted behavior as unverified. Keep T6's dedicated session lock separate from transaction pooling.

## Falsification checks before acceptance

Run the [brief's proof matrix](../../docs/briefs/T2.md) on each change. Compare catalog and expected table sets both ways, including new joins and ops. For every permitted action prove a positive own-family case. Use two populated synthetic families in both directions as the actual app and worker roles. Test broad scan, direct lookup, insert, update including moving rows, delete and foreign links, including guessed IDs and duplicate keys. Reject unauthorized grants, check zero visible or changed rows where filtered, and verify victim data unchanged in a separate transaction. Deny staff at the privilege boundary on every family table. Test owner FORCE, provider stand-ins, default grants, function paths and connection reuse after errors. Include deterministic concurrent goal and cancellation races. Review logs for synthetic canaries. No hosted, runtime or migration proof is implied by review of this document.

## T3 additions · migration 0002

**Approved by the founder on 25 Dec 2026 ("Approve all five") with the T3 contract (`api/openapi.yaml`); built in T3 PR 2 (`backend/migrations/0002_onboarding.sql`).** Decisions A to J (25 Dec 2026, "Approve as recommended", `coordination/plans/T3-review-and-decisions.md`) apply. This section adds to the T2 contract; everything above still holds. The only changes to T2 objects are the nickname rule on `child` and the wording version on each `consent` row.

### What a parent can rely on (T3)

Agreement is recorded against the exact words shown, item by item, with the time; every storage choice records the wording it was made under. The storage choice is dated and versioned and never deletes anything. Turning saving off needs only that every required item was accepted once, in any version, so it never waits for agreement to changed wording; turning it on needs the current versions (founder, 26 Dec 2026). Both record the storage wording shown. This changes no table, column or grant. Settings and sign-up progress are saved as soon as each step is done, so a parent who stops part-way resumes where they left off. Two children in one family never share a nickname. Our tables hold **no email, name, photo or sign-in token**: only Supabase's opaque user ID, as in T2.

### Sign-in identity (founder record 17, decisions A, C, D)

Supabase handles sign-in in the browser. Every API request carries Supabase's access token, and the API verifies it before touching the database (contract, `bearerAuth`). Then:

1. **Finding the family.** Outside any family scope, the app calls `family.signed_in_family(subject)`, which returns the family ID for that verified subject or nothing. Nothing else runs before a family is bound. Only the `auth` module turns the result into a `FamilyScope` (T2 note n2), and every later statement runs inside the T2 boundary.
2. **Creating the family once** (`POST /api/account`). A new family ID is bound as the scope, then `family`, `account` (with the subject), `caregiver` and `settings` are inserted in one transaction. T2's rules apply unchanged: membership is checked at commit, and `account.subject` is unique. If two first requests race, one commits and the other fails on the unique subject, looks up again, and returns the existing family.

There is no session table. Sessions are Supabase's: 15-minute access tokens (decision A), sign-out on this device or on all devices (decision G), and a 30-day inactivity limit set on the paid plan before real families (`backend/db/SUPABASE.md`).

### Tables

| Table | Required contract, in addition to shared columns | Kept until |
| --- | --- | --- |
| consent_item | item_key code (`adult_caregiver`, `provider_notice`, `not_medical`), text_version (32-byte SHA-256 of the exact text shown), accepted_at. U(item_key, text_version): the first agreement to a version is the one recorded, and agreeing to the same version again changes nothing. Each wording change adds a row, so every earlier agreement stays with its date. Append-only: the app may insert and read, never update or delete. Not a correctable record, so no registry row or revision. The storage wording is not an item here; see the next paragraph. | The account is deleted (cascade from the family root). Consent evidence, kept for the life of the account. |
| settings | K() one per family. country? (ISO 3166-1 alpha-2, two upper-case letters; absent means not declared, never inferred), checkins_on flag, prompt_start and prompt_end (local `time` in the family's time zone, start before end), version, updated_at. Created with the family, using the configured defaults (`P_DEFAULT_PROMPT_HOURS`, decision H; check-ins on). The time zone stays on `family.family` (CR-06). A change must send the version read and advance it by exactly one (stale_version). Not a registry record. | The account is deleted |
| onboarding_step | K(step) code `preferences` or `child`, outcome `done` or `skipped`, at. The app inserts the row, and may update the outcome once from `skipped` to `done` (a parent who skipped adding a child later adds one). The next step is worked out from these rows, the consent items, the latest consent and the children (F01-A01). | The account is deleted |

**Storage wording on T2's `consent`:** each `consent` row (one per storage choice, T2) gains a required `wording_version`: the 32-byte SHA-256 of the storage wording shown (both choices' lines and the keeping period together, as in the contract's `StorageWording`). It is written in the same insert as the choice, so a parent who turns saving off and on again under the same wording gets two `consent` rows, each with its own time and the same wording version. Each choice is traced to the words shown, and no uniqueness rule can refuse a second choice. This replaces the earlier draft's `storage_explanation` row in `consent_item`, which would have broken U(item_key, text_version) the second time. It stores the same fact in a different place: what is kept, for how long and who reads it does not change.

**Nickname rule on T2's `child`:** the stored alias is NFC-normalised, trimmed, has single spaces and no control characters (check constraints). A unique index on (family_id, lower(alias)) makes two children with the same nickname impossible, even from two tabs at once (F01-A07, reason `alias_taken`). The allowed characters and the maximum length (`P_ALIAS_MAX_CHARS`, 40 for building) are checked by the API; the database refuses the unsafe ones. Existing T2 rules on `child` are unchanged.

### The `sign_in_lookup` role

- **What it is.** A no-login role with no inheritance and no other grant, created by the administrator bootstrap like the runtime roles.
- **What it owns.** One function, `family.signed_in_family(subject uuid) RETURNS uuid`. It is SECURITY DEFINER, STABLE, with a search path of `pg_catalog, pg_temp`. It returns `account.family_id` for that subject, or null. It returns nothing else: no row, no column, no count.
- **What it may read.** USAGE on the family schema, and SELECT on `account (subject, family_id)` only, through a policy `sign_in_lookup` FOR SELECT TO sign_in_lookup USING (true). It has no access to any other table, and no write.
- **Who may call it.** EXECUTE goes to app_runtime only; PUBLIC, anon, authenticated, service_role, worker_runtime and staff_runtime get none. Migrator may set the function's owner and nothing else.
- **Why the boundary is not widened.** The only cross-family read is "which family does this verified subject belong to". It returns an ID for a subject the API has just verified, and the subject is never taken from request data.
- **Tests.** Two families in both directions, nothing returned for an unknown subject, the role reading nothing beyond those two columns, staff and worker refused, and the function running with its fixed search path.

### Access for T3 (adds to the matrix above)

| Identity | T3 tables |
| --- | --- |
| app_runtime | Scoped by the transaction's family, under forced RLS. consent_item: insert and read. settings: insert, read, and update country, checkins_on, prompt_start, prompt_end, version, updated_at. onboarding_step: insert, read, update outcome and at. child: unchanged, plus the nickname rule. EXECUTE on `family.signed_in_family`. |
| worker_runtime | None in T3. T10 adds the columns it needs to read for check-ins in its own contract. |
| staff_runtime | None. |
| sign_in_lookup | As above. |

### What is stored, for how long, and who can read it (plain words)

| What | Where | How long | Who can read it |
| --- | --- | --- | --- |
| Email address; with Google, a name and photo link (decision D, an exception to blueprint §5 for Supabase's records only, which the legal reviewer confirms) | Supabase's own sign-in records, not our tables | Until the account is deleted. T13 must delete the Supabase sign-in record too, by a route that keeps the secret key out of the running service. **A Supabase record with no family** (someone who signs in but stops before the family is created, or a non-Gmail Google sign-in if one gets past the sign-up hook in SUPABASE.md step 10) has no account to delete: T13 also removes such records after a set period, proposed 7 days, for the founder to confirm. Until T13, they stay in Supabase | Supabase, and the operator through Supabase. Our API never reads or copies them, except the email claim checked once per request for decision C |
| Supabase's anonymous user ID | `family.account.subject` | Until the account is deleted | The parent's own requests; `sign_in_lookup`, to find the family |
| Consent items (which words, which version, when) | `family.consent_item` | Until the account is deleted | The parent's own requests |
| Storage choice (on or off, when, version, and the version of the wording shown) | `family.consent` (T2, with the new wording column) | Until the account is deleted | The parent's own requests |
| Country, check-ins, prompt hours | `family.settings`; time zone on `family.family` | Until the account is deleted | The parent's own requests |
| Sign-up progress | `family.onboarding_step` | Until the account is deleted | The parent's own requests |
| Child nickname, birth month and year | `family.child` (T2) | Until the parent corrects it, or the account is deleted (D31: no deletion of a single child yet) | The parent's own requests |

Staff can read none of it. One family can never read another's. Every row cascades from the family root when T13 deletes the account.

### Sign-in tests T3 PR 2 must write

Tokens are made by the test signing key (no Supabase). Each case is a test:
- **accepted:** `amr` [otp] for a first sign-in with a new address, and for a returning one; [email/signup]; [oauth] with a Gmail address; each of these with a `token_refresh` entry added, newer or older, as after a renewal; and the same token after the 15-minute renewal in the browser fake;
- **refused, `sign_in_method_not_allowed`:** no `amr`; an empty list; only [token_refresh]; [password]; [password, otp] and [otp, password] (an unapproved method anywhere); magiclink, recovery, invite, email_change, sso/saml, totp, mfa methods, passkey, anonymous, web3 and an unknown method; an entry with no method;
- **refused, `use_email_code`:** [oauth] for a non-Gmail address, also with an `otp` entry beside it;
- **the email claim** is never logged (canary).

### Falsification checks (T3)

Apply the T2 checks above to every new table, plus:
- the lookup returns only an ID, and only for the subject passed;
- the race between two first requests for one subject creates one family;
- a text version that has changed is refused, and nothing is written;
- a stale settings version is refused;
- two concurrent children with the same nickname leave one row;
- each storage choice carries its wording version, including off and on again under the same wording (two rows, both traced);
- a changed wording asks for agreement again, deletes nothing, and keeps the earlier rows;
- the migration reruns unchanged, and the pinned inventory lists every new grant, policy and function after review.
