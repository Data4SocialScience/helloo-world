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

## T4 · Approved content contract for 0003

**Approved by the founder on 28 December 2026 for building and testing.** Decisions §2 records approval of the contract, database design and staff permissions. This section describes the approved changes to T2 and T3. Leave 0001 and 0002 intact. Preserve their constraints and grants except where explicitly narrowed or extended below. Use F07, SR-09, SR-11, SR-18 and the approved 29 November importer.

### Who can act

One human has one stable staff ID. Permissions may overlap. The staff sign-in screen uses the existing verified Supabase methods in a separate client session namespace. All content requests go to FastAPI. The browser never receives database access. A session response supplies display capabilities only. Neither a token role, a request body nor an offline reviewer label grants a permission.

| Action | Required authority on the server |
|---|---|
| Read queue, version, evidence, history | Active staff with a content permission. No family fields, raw captures, roster export or protected reports. |
| Create, import, retrieve receipts, copy, edit Draft, submit | Author. Editors of protected material still need independent approval. |
| Request changes or approve | Reviewer matching the assigned class. Behaviour, mental health, all pilot pack cards and clinical assets require clinical reviewer. Product copy requires product owner. No match means denied. No contributor may approve, even with several roles. |
| Return Approved to Draft | Matching reviewer or publisher, with reason. |
| Publish, confirm ordinary replacement class, change draft access | Publisher. A contributor may publish after independent approval. |
| Withdraw | Reviewer or publisher immediately. Do not wait for classification confirmation. |
| Classify or reclassify, confirm safety or evidence | Reviewer proposes or reclassifies. Clinical reviewer confirms safety and evidence. Publisher confirms remaining replacement classes. Record identities separately. |
| Place or lift a manual hold, resolve an imported hold | Clinical reviewer only, with reason. Import can only add restrictions. |
| Expire | System only, through a bounded content operation. No staff impersonation. |

**Founder decisions, 29 December, for building and testing.** The founder alone clears rights on written proof, recorded by the operator with date, evidence pointer and reason. Publication after loss of the approving role requires a new independent approval. A contributor cannot lift a hold on that card. Any author can immediately stop any card for rights reasons, recording identity and reason.

**Implementation choices for those rules and existing safeguards.** These are subject to review. Source restrictions currently affect every use of that source revision. This scope and any further limits on later reclassification or retention settings await decisions.

- Author card stops are independent all-version rights restrictions, even for disclosure-only cards. A separate operator decision resolves exactly one stop, never another cause. The proof pointer stays private. Source clearance must name the exact latest decision seen by the founder and cannot predate it. The operator must not substitute a newer ID on a retry. Use the external origin for independent flags captured after migration, including a flag set during an existing hold. Reserve migration origin for actual upgrade rows.
- A linked goal template is pinned against edits like a linked question. Create a successor instead. Approval pins the exact published predecessor. Refuse publication if it changed or vanished, then require a fresh review. Version holds cover outstanding copies and existing descendants as well as future copies.

- Copy carries every contributor, verified external editor and unresolved version hold forward. Exclude creators and editors across the same question or template identity from approval. A contributor to any version cannot lift that card's holds. An unrelated clinician resolves each issue separately.
- At publication recheck the approving clinician's active class permission under lock. If lost, return to Draft for a new independent review. A publisher cannot downgrade a clinical finding or change a safety or evidence classification.
- The latest decision per source governs both situation and claim evidence, preserving the original links. Any author may restrict immediately with a recorded identity and reason. Only the founder clears rights on written proof. The database operator records that decision via migrator with date, proof reference and reason. No app clearance. Serialize, audit and reconcile both directions.
- The worker discovers and expires due publications in batches of 1–100. Preserve only scoped, exact cited detail for historical use when held, overdue or withdrawn. Pre-0003 versions have no review snapshot. Quarantine their cards under a separate migration restriction, retaining existing holds and history. Never infer approval or invent a staff actor.
- Bind all setting writes to the active actor. Transfer an external card key once, even across numeric versions. Exact receipt replay remains available. Subsequent versions are made in the app. C verifies canonical fingerprints and transaction-local staff identity.

**Identity and database boundary.** Approved private roster in content, keyed by staff UUID with unique verified subject UUID, active status, permission set and review class assignments. Only a separately authorised provisioning operation may create, revoke or change it. No HTTP enrolment, no direct roster grants to runtime roles. Keep revoked entries reserved. Never bind an external identity merely by email. Verify that one person is not provisioned twice. Require the external editor list even when empty. Reject unresolved or inconsistent human editor identities before transfer. Machine provenance stays separate.

- Serialize provisioning and family creation by the same transaction advisory key derived from the verified subject in a distinct identity namespace. Acquire before family work. Use Read Committed and separate fresh reads after the lock. Provisioning rejects an existing family via a restricted operator-only existence check. The account insert guard rejects reserved subjects even during a race. Exactly one side can commit. No staff role can invoke family lookup or provisioning.
- Before any family lookup, including session and onboarding, reject a reserved subject with generic 403 not_allowed. The app role can call only a boolean reservation check for the verified subject, never list staff. T3 sign_in_lookup remains unchanged. In a race, an account insert waiting on provisioning must repeat its reservation check under the lock before proceeding. A staff request uses the verifier only, then a dedicated connector with SET LOCAL ROLE staff_runtime, never the family connector or a family scope. Parent, revoked or unassigned requests get generic 403 before path, query or body validation. Invalid authentication gives 401, unavailable verification or roster gives 503. No fall-through.
- A narrow staff lookup returns only the current subject's staff ID and permissions. Bind the verified subject transaction-locally, never from input. Recheck membership, role and contributor exclusions under a shared roster lock through every mutation. Revocation conflicts with that lock. Revalidate every request, roll back and reset pooled connections on every exit. No decision based on cached permissions.
- Apply forced RLS to all new tables. No runtime owner or bypass. Restrict writes to content_admin through the staff connection. Replace broad editorial writes on protected lifecycle, approval, hold and access fields with checked operations, including actor and role checks at the database boundary. Keep the T2 role checks on setting logs, add restrictive insert policies for the bound publisher and enforce immutable audit. Do not change D-A semantics. Use invoker checks where possible. For private lookup and constrained system operations use dedicated non-login, non-bypass owners with only the named columns and policies, fixed pg_catalog, pg_temp search path, qualified names, no PUBLIC execute or dynamic SQL. No staff family or ops grants, no new browser grants. Review the full grant and policy inventory in B.
- app_runtime gets only eligible runtime fields, required gate metadata and existing scoped history. Exclude notes, evidence passages, decisions and staff identities from new runtime reads. Expose hold and rights status without reasons. Keep historical access and the T2 citation guard distinct from current serving permission. Worker access only to the reconciliation queue and bounded expiry operation described below, never general editorial writes.

### Version and evidence model

Logical relations below are in content. UUID primary keys unless a composite key is given. Use foreign keys for every internal reference, positive versions unique within identity, immutable snapshots, UTC timestamps and explicit calendar dates. Hashes cover field values and exact dependency versions, excluding mutable lifecycle, approval and audit fields. Hash means lowercase SHA-256 on the wire and 32 bytes in storage for new fingerprints. Hash canonical structured data with object keys sorted, compact UTF-8 JSON, no non-finite numbers or duplicate keys, preserving array order, typed values and exact wording. Use one server canonicaliser and test vectors. Hash original files as exact UTF-8 bytes separately.

| Relation or extension | Required invariant |
|---|---|
| card_version, draft_revision | Keep stable version UUID, lifecycle and one published version per card. Store monotonic revision, review cycle, current snapshot pointer and saved time. Unique (version, revision). Snapshot includes title, class, age months, situation revision, events, facets, contexts, exclusions, red flags, technique codes, programme, licence, adaptations, examples, disclosure, variant selectors, incompatibility and template links. No family wording. |
| source_revision, rights_revision, situation_revision | Stable external key plus immutable fingerprint, unique together. Preserve complete source record, capture digest, population, limitations and rights record. Preserve situation evidence roles and codebook revision. Link situation and claim evidence by exact source revision with passage and location. Keep full captures external. |
| evidence, card_claim | Bind evidence_ref to a checked evidence row. Exactly one of a cited passage or same-version class-3 disclosure. Keep existing claim IDs for history. Extend accepted codes to F07 explanation, wording, action, caution, exclusion, uncertainty and variants general, less_time, no_cost, multiple_caregivers. Legacy codes remain readable. General is unconditional. Non-general selectors explicitly reference same-revision conditions. |
| fact_revision, question_version, question_option | Unique fact key and revision, immutable definition and type. Stable fact UUID preserved for T2 composite FK. Pin exact fact revision and question asset version. Unique ordered option codes and distinct labels. Values preserve boolean, number or code, including explicit unknown. Declined remains a separate answer state. |
| card_condition | Require same fact and question version on every condition. Preserve kind, plain wording, operand type, operator and polarity. exists takes null, eq takes one typed scalar, gte/lte numbers, in a list of at least two codes. Explicit exclusion pairing to a locked caution or exclusion on the same revision. Never derive logic from notes. |
| review_snapshot, contributor | Unique (version, cycle). Freeze content and dependency hash, contributor set and submitted revision. Retain all authors, importers and editors, including verified external editors and dependent contributors. Approval binds exact snapshot, hash, cycle, role, actor, time and review date. No deletion on return. |
| content_transition, asset_decision | Extend transition to allow creation, same-state decisions, actor kind and reason codes with private reason, revision, time, cycle and reviewed hash. Creation records Draft to Draft with a creation event. Expiry and automatic propagation of an operator-recorded founder clearance use system events without staff IDs. The dated decision and private proof pointer stay in rights_revision. Parallel append-only evidence for non-card assets. |
| serving_restriction, resolution | Immutable issue UUID, card, origin, source fingerprint and issue key where imported, scope (all or explicit version set), reason, placing actor/time. One resolution per issue with clinician, time, reason and reviewed revision. Same-card version links enforced. Never delete or overwrite. |
| withdrawal_decision | Append proposal, confirmation and reclassification events with exact version, prior decision, class, actor, time, reason and optional replacement. Preserve same-card replacement_version. Use a separate FK to a different card's version for cross-card replacement. No self-reference. Record the reviewer's explicit changed-step finding separately. |
| import_receipt, import_item | Client receipt UUID, immutable file hash, actor and commit time. One external card ID transfers once. Store the transferred numeric version, internal version and original dependency fingerprint. Record every item including unchanged outcomes and hold state at commit. |
| reconciliation_request | Unique event ID, card and version, cause, time and processing state. A durable content-side job keyed to the transition. Contains no family data. |

### Three changes to foundation behaviour

1. **Draft edits and return.** Keep immutable revision snapshots for the entire graph. Add revision membership to draft details and constrain every live read to the current revision. Preserve historical claim IDs and never rewrite cited rows. New saves append a complete revision and atomically advance its pointer only in Draft. Snapshot original approval evidence before allowing the one exceptional Approved → Draft operation. Amend card_evidence and approval_evidence together so only this checked return can clear current reviewer, dates and approval projections, reset affected owned child approvals and advance the cycle. Keep immutable evidence for the old cycle. Independently reviewed dependencies are never reset by returning a card. No direct reset, no published return and no reuse of a prior approval even for identical text. A cited test revision stays pinned for history. An edit must never change what an existing citation meant.
2. **Search readiness.** card_detail currently allows embedding inserts only during Draft. Keep that rule for editorial children. Separate derived search and embedding attachment, allowed only for the locked approved version and matching frozen hash through publication. Prepare material before the transaction, without changing visibility. Bind model version and input hash, validate readiness, attach, swap lifecycle and search visibility together. If preparation, checks or attachment fail, discard the attempt and keep the previous version live. No provider or vector dimension selected here.
3. **Audit.** Replace the blanket unequal-state and mandatory staff constraints with an event-kind matrix. Only create/import/edit, hold, lift, rights and classification decisions may repeat a card state. Only bounded expiry and propagation of a founder clearance may use a system actor. Keep transition_evidence matching the snapshot at the event, including the outgoing approved hash on return. Require an event for each mutation in its transaction. A failed transition leaves neither a state change nor a success event.

### Staff requests and failure semantics

All /api/admin operations are planned for C. Version IDs are immutable UUIDs. Lists use bounded cursor pagination over stable IDs with filters applied before paging. Return no bearer token or family identifier. Never log body, note, free text, original filename, validation values or exception text. Receipts and audit are private content records, not application logs.

- Card creation starts version 1. A copy requires the exact published copy_from guard, preserves flags and content, creates the next version under card lock and never updates the original. Reject conflicting supplied fields. Draft PUT is full replacement of editable fields. Require expected version ID, state, monotonic revision and hash on saves and moves. Cross-check path, recheck inside the transaction and increment revision for each decision affecting the view, including holds. Conflict gives 409 stale_version. Reload both texts on an edit conflict, never auto-merge. Reauthenticate before recovering same-user unsaved text.
- Missing Draft fields can stay visibly incomplete. At submission enforce F07 §9 including valid age range, general variant, locked general action, all cautions/exclusions locked, evidence or disclosure, registry facts, examples and reviewed safety questions. Reject unresolved mappings. Return 422 with fixed issue codes and JSON pointers, including offending claim numbers. Freeze the entire graph. Request changes requires reason and reopens Draft. Approval requires the frozen cycle, matching independent reviewer, future review date, complete provenance and no open hold. Record approval metadata for the card and its exact owned claims and examples together. An independent question, template or contact has its own approval.
- Require action-specific fields only. Submit allows a note. Return, request changes, hold, lift, withdraw and classification require nonblank reason. Hold without covered_versions covers all, otherwise require a nonempty unique same-card list. Lift requires hold_id and current revision. Approve a replacement with a proposed reason class. Publish requires the current serving predecessor guard when one exists plus confirmed replacement class. A different predecessor gives 409. Withdrawal requires proposed class and allows a replacement ID. Classification and confirmation append decisions only. Withdrawn is terminal. Changes_step is a reviewer decision only. Reject irrelevant fields and caller-supplied actors, flags on edits, approval metadata, serving state or timestamps.
- Review assets use the same guards and cycle. Creation with predecessor creates a new immutable version identity without changing its predecessor. The server validates key, kind and category against the approved asset registry, refusing unknown or downgraded classifications. A question needs a typed fact definition and ordered fixed options including unknown. Goal templates need behaviour and criteria. A contact needs country, service, verification and a future next-check date. Rules require a validated, non-executable data definition. Other copy needs wording. Require review date except contact next check. No publication endpoint for these assets. Approval makes a version eligible for the next release, never hot-swaps a bundle. Refuse return of a version in active use, create a successor instead. A preview period ending before a question existed does not pin it. Preserve any question potentially exposed during its lifetime. No placeholder or synthetic approval.
- Invalid shape returns 400, invalid authentication 401, denial 403, missing authorised resource 404, stale or reused key 409, over 32 MiB 413, failed business checks 422, unavailable dependency 503. Use fixed codes such as missing_evidence, question_link, unresolved_hold, rights_blocked, incomplete_metadata and index_unavailable. Return conflicts without replacing the user's draft. On uncertain network outcome reload current version or receipt before retrying. Never display success from a request in flight.

### Draft import and transfer

1. **Check.** Author submits nonempty selection, workbook_rows (the exact UTF-8 JSON export as text) and DraftDependencies. No archive extraction, file paths, external fetch or executable inputs. Cap request at 32 MiB before parsing, split larger selections into explicit independent files. Each external document carries a logical key, raw text and SHA-256. Require original per-version card JSON, situation records and evidence roles where present, codebook/events/facets, source JSON, matching text captures and rights register CSV. Validate against agreed pack schemas. Reject duplicates, undeclared records, missing dependencies, sample IDs and non-Draft input.
2. **Reconcile.** Match Cards, Claims, Conditions, Sources and Event types by external keys, numeric version and row number. Regenerate exported fields from originals and compare including notes. Never reconstruct flattened typed options or situation IDs from display text. Require complete inventory matching selected source fingerprints and editor provenance. Earlier review is context only. Require explicit bindings per condition to exact source, fact, definition, immutable question key/version, wording, typed options and pairings. Bindings may supply missing personalisation links without modifying originals. Never supply clinical text automatically. Import safety questions unapproved. Reviewed safety questions are mandatory at subsequent submission.
3. **Validate all.** Check structural submission rules, age/band, allowed risk and drafting source, unique rows, variants, options and evidence including situation-only sources. Verify capture headers, minimum full-body length and contiguous normalised passage with location. Keep the original text exact. Pair each source with one register row by ID. Preserve licence, flag, decision, role/reference, date, attribution and notes. Preliminary flags never grant permission. Reject ambiguous or missing rows. Restrict unresolved items to permitted internal storage. Block unsupported use including embedding and model input. A changed source or right creates a new revision. Apply stricter restrictions to every affected version under exclusive locks, enqueue reconciliation, and require explicit review before rebinding.
4. **Hold inventory.** Every selected card must be explicitly clear or held. Compare original notes, workbook column Z, independent inventory, unresolved historical issues and current database restrictions. Check HOLD markers without relying on case, line position or spacing. No inference from condition count. Missing inventory, stripped marker, ambiguity or disagreement fails the file. Each imported issue creates an all-version restriction with the importer as actor and the original note retained privately. Persist the card and restriction together. An existing transferred card with a newly reported concern goes directly to clinical hold review, independent of failed import.
5. **Report.** Preflight writes nothing. Partition selection into ready, held (importable only as held), unchanged, blocked and omitted. Return all error pointers and dependent IDs. Any omitted, blocked or unresolved issue prevents committing this file. An author may deliberately prepare a separate clean selection including its dependencies and check again. No server-side silent subset or automatic retry.
6. **Commit.** Client chooses receipt UUID and resends file with checked fingerprint over the entire canonical file, including original document bytes. Recompute and revalidate. Serialize receipt and external keys in sorted order. Same receipt and fingerprint returns its immutable result after authorisation, including after edits or lost response. Reused receipt with a different fingerprint gives 409 id_reused. Same external key and original item graph is unchanged under another receipt. Changed content at the same key or later external edits after transfer give 409 and require reconciliation in the app. Never reset a resolved hold on replay. A fresh selection creates only Draft data, unapproved dependencies or explicit immutable references to existing identical dependencies, contributor, transition, active holds, mappings and receipt in one transaction. Any error rolls back all writes. Receipt transfers authority to the app. Never write back automatically.
7. **AC18 is separate.** No environment transfer through staff draft routes. An authorised transfer preserves every SR-18 field including permanent flags, identities, version, approval, dates, hashes, source environment and export time, dependencies, contributor and hold history. Reject missing or inconsistent metadata and any attempt to remove a local restriction. No environment operation authorised here.

### Serving and concurrency

- **Holds override everything.** Reuse card.serving_hold as the all-version projection, reason review for imported restrictions. Effective block is that flag OR any covering unresolved restriction. A missing or inconsistent projection denies service. A card-wide hold includes future versions. Clearing one cause leaves every other cause active. Only a clinician who did not contribute to the card can resolve an exact open issue. Require a current reviewed revision, actor, time and reason. Edits, new versions, note removal, import and switches cannot clear it. A ruling never grants approval. Reopen review for relevant changed evidence. Allow inspection and submission while held, refuse approval, publication, selection, model input, new citations, replay and plan actions. Preserve labelled history.
- **Locks.** Acquire the source attachment gate before any card locks for a save, copy or intake (shared) or ordinary rights change on a source (exclusive). The immediate author stop in 0004 is exempt from this batch protocol. Lock the source row and derive all affected cards under that gate. For expiry or rights batches lock all affected parents before any version keys. C must retry the entire transaction once for deadlock or lock timeout within the commit budget, then fail closed and escalate unconfirmed stops. Never retry a stale approval or clearance against a different guard. Writers serialize on affected card identities in sorted order before enumerating versions, including creation and holds. Follow SR-09 global order, taking transaction advisory keys on all affected versions last, sorted, exclusive for writers. Re-read scope and predecessor after locking. Shared dependency changes must also serialize membership so concurrent publication cannot escape a restriction. Swap old published to withdrawn and approved to published in one transaction with search visibility and evidence. No gap or double selection. Retry deadlock or timeout once within the configured commit budget, then fail closed.
- **Reconciliation.** Hold, withdrawal, replacement, expiry and other eligibility changes enqueue reconciliation_request atomically with the transition. No staff-side family enumeration. A later worker consumes the card-keyed request idempotently through the jobs and records boundaries. Queue access is limited to claim and acknowledgement. A separate worker operation discovers and expires due versions. Recheck eligibility independently before pending prompts. Bounded system expiry can only withdraw overdue published versions as expired_unclassified, under the same locks. A delayed job grants no grace.
- **Typed reads.** T7 receives versioned fact definitions and typed answer mappings. T8 receives exact question versions and eligible, held-for-missing-fact or excluded results with fixed codes, IDs, claim locks and permitted adaptations. No held action is returned. Use the caller's scoped facts and exclusions, never a staff family query. Age 60–191 months, within card range and open band, no true exclusion, no family exclusion across versions unless a reviewed later step changed. Unknown safety-critical holds for clarification, unknown applicability selects general, unknown personalisation is ignored. No false inferred from unknown. Contacts require matching country, verified service and current date.
- **Final use.** Reply and plan transactions take shared advisory keys last, fresh-read each contributing version and dependencies under lock, re-evaluate SR-11 and hold through commit. Extend the T2 citation guard to refuse effective holds even under draft exceptions. Pin the current revision with each new citation so historical test drafts cannot drift. Existing history never confers current authority. Recheck immediately before delivery including replay and first unconfirmed display. SR-09 G2 still has a final read-to-network window. Return history status separately for already delivered guidance, with actions disabled when non-current. Never alter a family record from staff.
- **Draft access.** Reuse latest draft_citation OR latest exact-version preview_exception, evaluated separately for card and question. Global target forbids version_id, item targets require it. One append with expected sequence, publisher identity, reason and database time. Zero means no prior entry. Missing permission defaults off, failed read denies. Global off does not erase exceptions. Return global and item decisions, including disabled rows, with stable paging. Only internal synthetic use with ALLOW_PLACEHOLDERS may use these permissions. No other check is waived. Real-family mode always requires current published independent approval, valid dependencies and both controls audited off.
- **P16.** Production builds reject missing, malformed, synthetic, placeholder, expired, unapproved, wrong-role or hash-mismatched assets in server and client bundles, contacts and deterministic rules by ID. Validate manifests against approved records. Keep T3 consent validation. Require explicit deployment classification independent of ALLOW_PLACEHOLDERS. Refuse real-family startup with that flag on or invalid local manifest. Preserve prior release. Count and alert on bad runtime rows, suppress them on every use. No database or model dependency before bundled safety delivery.

### Pending decisions and falsification

DECISION_PENDING: D15 forbids every contributor from approving. D17 treats every withdrawal as material for replay and history, with no notice for unclassified expiry. Reclassification to expired_material triggers notices then. D21 uses one eligible card. D26 stops at the review date (UTC date boundary, zero grace, no reaffirmation). D29 requires an approved template. D27 keeps protected projections closed. D43 permits manual clinical holds and reviewer withdrawal, queues reports without automatic holds and sets no unapproved deadlines. No report-reading endpoint or staff ops grant here. D27 and D43 block release. Preserve one identifier-free report and severity history through escalation for later authorised projections.

In B and C prove F07-AC01–25 as allocated in the brief. Include both lock orders, approval after identical-text return, stale guard and revocation races, copied data, unapproved dependencies, partial file failure, lost response replay, marker stripping, simultaneous causes, held future versions, role denial and no data in logs. Regress T2 and T3 grants and identity checks. Record blocked and downstream cases separately. No assertion that these operations exist yet.

### T4 staff screen supplement · approved by the founder 30 December, for building and testing

This supplement governs the planned staff operations (founder, 30 December: "Approve all"; five rules in `docs/spec/decisions.md` §2). Where a rule and this text differ, the rule wins. It supersedes conflicting wording above. It does not enable an endpoint or change 0003. All operations retain the verified, active roster, bearer, no-store, generic denial, request limits and transaction rules above. The five additions are author-only. No family data, proof pointers, raw captures, credentials or private reviewer identifiers beyond existing staff references. No staff clearance.

#### Card and source rights

- POST /api/admin/cards/{version_id}/rights-stops accepts just a nonblank reason from any active author. Resolve the immutable version to its stable card. Lock the card and its versions. Stop all existing and future versions immediately, even when the target is old, held, overdue, withdrawn, already restricted or cites no source. No expected revision, source, role beyond author, clinical approval or pending edit is required. Record the verified author and database time, advance guards, audit and reconcile atomically. Return the committed HoldRecord with origin rights, scope all, every covered version ID in versions and a new hold_id. Show this action separately from clinical hold and a source-wide restriction. Do not automatically retry after uncertain delivery. Read exact detail to check active causes. If attribution remains ambiguous, show the observed stop without crediting the click.
- Only the operator can record written founder clearance against the exact rights stop. Clinical lift must reject it. On resolution show lifted_at and resolution without lifted_by for an operator decision. Never return proof pointers. Distinguish external (independent flag), migration (upgrade only), import, clinician and rights. Unresolved rights always block even when the clinical flag is off. The separate source-wide operation below is approved. A source stop covers every card that uses the source, directly or through its situation. **0004 covers current citations only. No real card may be served until the stop follows retained wording after citation removal.** This requires a separately reviewed change.

- GET /api/admin/sources/{source_version_id}/uses reads one immutable source revision and its latest rights decision. Include each card version whose current snapshot cites that source directly or via its situation, once, sorted by version UUID, including drafts and withdrawn versions. List sorted distinct claim numbers and indicate the situation route independently. Never count families. Use Limit and Cursor. Bind cursor to source, current rights revision and impact set, return 409 stale_version on change. A page is never an exhaustive preview until next_cursor is null. Restriction does not require reading every page.
- **T8 and T9 final check.** An in-flight reply may have passed the citation check before a stop and commit after it. The stop does not wait for version locks. Recheck every exact version with the live family gate as the last step before committing and again immediately before sending if separate. Withhold on failure or uncertainty. Keep this window short. A fresh check cannot retract a response already sent.
- POST /api/admin/sources/{source_version_id}/restrictions takes only expected_rights_revision and nonblank reason. Null means observed absence. Under source lock compare with latest, 409 stale_version with no write on mismatch. Refresh and offer a fresh explicit stop immediately. Do not wait for classification, a complete impact list, a published card or a clinical decision. In a dedicated READ COMMITTED transaction append the restricted decision with bound author and database time under the short source decision lock. Commit immediately without waiting for attachment or cards. The rights row gates new reads at commit. Card guards, audits and queue entries follow asynchronously in the reconciliation worker, one version per poll. Later rights decisions supersede pending work. Never trust a client impact set. Return committed RightsStatus with empty permitted_uses, revision, restricted_by, recorded_at and reason. No automatic retry. After uncertainty reread uses, report observed status only and escalate if unconfirmed.
- SourceView groups evidence by source_version_id and cited rights_revision. evidence_pointers contains every matching RFC 6901 pointer from CardDetail to a claim evidence object or situation evidence item. Existing flag, decision, permitted_uses, decided_on and decision_reference describe the cited record. decision_reference is a decision ID, never the proof. current is authoritative now. In catalog rows pointers are empty and the displayed record is current. Missing decision means null revision, unresolved and no allowed uses. A recorded decision always includes time and revision. Only a written founder clearance recorded by the operator may produce cleared and decided_on. A later restriction wins on both paths. No release inferred.

#### Queue and decisions

- listCards applies all provided predicates to one version. State is exact, age band overlaps the inclusive month range (60–107, 108–143, 144–191), class and placeholder are exact, held tests unresolved clinical, import or migration holds, due_by requires a non-null UTC review date on an approved or published version on or before that date. Return the highest numeric match per card, latest if unfiltered. Order by card UUID ascending with exclusive cursor bound to filters. Limit 10 is valid. No totals or assignments.
- Every CardSummary describes its own version, including held and review_date. latest_version and latest_version_id identify the newest draft or other newest version independently. published and published_review_date identify the lifecycle predecessor even if overdue or held. Omit both if none. serving_version_id and serving_version appear together only for a currently usable publication before family checks. Missing eligibility data never means serving. Use the full published guard as replaces, never the serving alias. Fetch exact detail for reasons and contributor checks.
- actions is the complete list currently available to this actor, subject to valid inputs. No implied actions. Card actions are edit, copy, submit, request_changes, approve, return_to_draft, publish, withdraw, classify, confirm_class, hold, lift_hold, stop_card_rights and restrict_source. Asset actions are edit, successor, submit, request_changes, approve and return_to_draft. Copy and successor use creation operations. Edit uses PUT. A card rights stop and a source restriction each use their own operation. Other actions use the corresponding transition. A lift requires an open issue in this version's scope with no matching hold_id block. Include a block for every unavailable applicable action, including each denied open issue. An empty pointer denotes the detail root. Unknown code or action disables that action. Never infer authority from contributor lists.
- ActionBlock codes role and review_class mean missing permission or class. contributor and prior_contributor mean disqualified by this or inherited work, including card-wide lift conflicts. approver_invalid requires new review. wrong_state and in_use require another state or successor. incomplete_metadata, missing_evidence, question_link and dependency point to the affected fields. unresolved_hold, rights_blocked, overdue, placeholder and synthetic prevent use. predecessor and clinical_class require refreshed publication or classification input. index_unavailable and unavailable mean fail closed. StaffIssue gives validation detail using the same field codes plus invalid_input, invalid_binding, fingerprint_mismatch, inventory_mismatch, duplicate, omitted and held_import. Never echo raw input. Missing or unknown severity blocks. Only held_import and unchanged diagnostics may be informational (code unchanged for the latter). JSON pointers are zero-based, workbook row numbers one-based.
- Recheck actor, exact path and expected guard under locks. Serialize dependency changes and advance the affected version guard on any change to review material, contributor set, restrictions or binding eligibility. If a dependency invalidates a frozen submission, refuse approval/publication and require fresh review. Stale guards give 409 stale_version. Missing authority gives 403. Invalid business inputs give 422. A publication blocker never suppresses an authorised stop.

| Card move and authority | Additional payload and result beyond expected and action |
|---|---|
| Author submits Draft | Optional reason. Freeze cycle and contributor set. |
| Matching clinical reviewer requests changes or approves in review | Changes require reason. Approval requires independence and future UTC review_date. With a published predecessor require classification and optional boolean changes_step. Otherwise omit both. |
| Matching clinical reviewer or publisher returns Approved | Require reason. Void approval, resubmit and obtain fresh independent approval including after signer lost role or class. No reapprove shortcut. |
| Publisher publishes Approved | Recheck active signer and class. No predecessor means no classification or replaces. Otherwise require exact published guard in replaces and exact approved classification. A clinical proposal of safety or evidence is required before replacing for either cause. Do not downgrade or change it. A different judgment requires return and new review. |
| Matching reviewer or publisher withdraws Published | Require reason and proposed classification. Optional replacement_id names another exact currently usable published version, never a card ID or self. Omit it if uncertain. Stop immediately, even while classification awaits confirmation. |
| Matching reviewer classifies a withdrawn version | Require reason and classification, optional changes_step. For expiry only expired_no_change or expired_material. System alone starts expired_unclassified. |
| Matching clinician confirms safety or evidence, publisher confirms other ordinary decisions | Require reason and exact latest classification. No changes_step override. Confirmation is a separate event on the withdrawn version, never a prerequisite for stopping. Expiry classification follows S16 without a second publisher step. |
| Clinical reviewer holds or lifts | Require reason. Hold defaults to all versions, otherwise covered_versions includes target and unique same-card IDs. Lift needs exact hold_id and no contribution to any version. No clearance of rights. |

Ordinary classes are superseded_minor, superseded_material, safety, evidence and error. Reject irrelevant fields. For Approved and Published versions proposed_class and changes_step reflect the current approval if supplied. On withdrawal latest_decision_id points to the last withdrawal, replacement, expiry, classify or confirm_class event in history. Its classification, changes_step and replacement_id are authoritative. confirmed is true only for a matching confirmation event or completed expiry classification, false for a pending decision. Omit these two fields before withdrawal. Event changes_step absent means no finding, never permission to bypass an exclusion. D17 remains conservative.

#### Reading and authoring

- Compare exact numbered versions, never reconstruct prior submissions from hashes. Within a version show approval_cycle and event history, require full reread on resubmission. No historical snapshot endpoint. Require unique ascending claim numbers in submitted array order. Present claims in that order within their declared variant. Condition and claim numbers are references, not positions. General is unconditional. Show variants separately with their ordered references, no inferred assembly. Locked wording is verbatim. adaptations lists permitted operations for unlocked material only. Omission grants nothing. No simulated Talk response.
- GET /api/admin/catalog?kind=source|situation|fact|registry returns only the requested type, ordered by immutable revision UUID or registry key, with Limit and Cursor bound to kind. Offer registered key, kind and category without inventing entries. Use listReviewAssets and exact details for question and goal template choices. Select a question with exactly the pinned fact revision. Rebinding replaces the entire Draft with the existing guard and creates a new snapshot. Do not edit shared evidence in place or silently move a dependent card. Source, fact and situation ingestion stays in the checked import. Operator maintains registry. No free-text ID entry, source creation or rebinding operation.
- ReviewDetail.saved_at is the latest acknowledged create/edit event time. Asset history uses monotonically increasing revision, no independent cycle counter. FixedOption.value is a native boolean, finite number or string code for its fact, with exactly one explicit string unknown. A list option supplies one code. The declined answer is outside options. Keep unique codes and distinct trimmed labels in array order. Never coerce false to unknown. Keep unapproved questions unavailable.
- ReviewFields.definition already exists. For rule only, require RuleDefinition at submission. Flat scalar parameters only. Permit only names, types and bounds validated by the reviewed built-in schema for that registry key. No evaluator, expression strings, code, arbitrary nesting or dynamic dispatch. If no validator exists the rule is read-only and cannot be submitted. Registry listing is not permission to invent a rule. No clinical rule values specified here.

#### Recovery and intake

- CardStart and ReviewStart require a fresh client request_id, also for copies and successors. Atomically bind (verified author, request_id) to resource, canonical request digest, version ID and database time. Exact replay returns current detail of the same version without editing it. Changed resource or payload gives 409 id_reused. Check replay before predecessor freshness, after authentication and permission. GET /api/admin/creations/{request_id} returns only that author's immutable CreationReceipt or 404, including for another author's ID. Follow with exact version GET. After uncertainty retain the reference, recheck first, never infer from title or automatically repeat. A missing receipt need not mean a competing transaction has finished. Retry explicitly with identical body and ID only.
- CV1 prepares material. The content handoff must supply the complete DraftFile, not just workbook_rows. Show declared selection, inventory, editors and supplementary bindings before preflight, linked by exact SelectedCard and condition_number. Do not infer missing links. FileCheck partitions selection once. Any blocking issue, blocked or omitted item, incomplete partition, unknown severity or mismatch prevents commit. Import receipts remain separate.
- ExternalDocument fingerprint is lowercase SHA-256 of UTF-8 body as decoded, preserving line endings, whitespace and Unicode without normalization or BOM insertion. SelectedCard fingerprint is its exact original card document digest. For checked_fingerprint hash the entire DraftFile alone as compact UTF-8 JSON with object keys sorted by Unicode scalar value, no ASCII escaping of non-ASCII characters, JSON string escapes as in Python json.dumps(ensure_ascii=False), separators comma and colon, arrays in supplied order. Envelope numbers are positive integers or finite option values, parsed as integers or binary64 for fractional/exponent tokens, serialized as Python 3.13 json.dumps with allow_nan=False. Reject duplicate keys, lone surrogates and nonfinite numbers. Do not reserialize embedded strings. Server recomputes on commit. No browser hash implementation required.
- Proposed later migration, number by coordinator. Provide a guarded source-stop entry point over the same source lock, restricted caller-bound creation receipts and atomic creation wrappers, a narrow signer validity result without roster exposure, and guard invalidation for dependency changes not already covered. Reuse the exact predecessor pinned by 0003 and preserve changed-step history where missing. Store verified binding provenance if absent. Retain forced isolation and explicit grants. No retroactive changes to 0003.

Synthetic wire and digest fixture only. Intentionally reject at check because workbook_rows is empty and originals are incomplete. Never import as content. DraftFile digest d1ceed077f95f497d1da91d3206c22ff37afe19b8d72a9a22606423dd71a433b.

~~~json
{"dependencies":{"bindings":[{"condition_number":1,"definition":"fixture","fact_key":"f","options":[{"code":"a","label":"A","value":false},{"code":"b","label":"B","value":"unknown"}],"question_key":"q","source":{"card_id":"fixture","fingerprint":"04f02215cafe5faacccfb6ace328082faa75ee6a8c7dcf9fd095ecace3bdec89","version":1},"value_type":"boolean","version":1,"wording":"PLACEHOLDER_UNREVIEWED"}],"captures":[{"body":"fixture","fingerprint":"f16d05ec6b29248d2c61adb1e9263f78e4f7bace1b955014a2d17872cfe4064d","key":"a"}],"cards":[{"body":"{\"status\":\"Draft\"}","fingerprint":"04f02215cafe5faacccfb6ace328082faa75ee6a8c7dcf9fd095ecace3bdec89","key":"fixture"}],"codebook":[{"body":"{}","fingerprint":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","key":"c"}],"inventory":[{"editors":[],"issues":[],"source":{"card_id":"fixture","fingerprint":"04f02215cafe5faacccfb6ace328082faa75ee6a8c7dcf9fd095ecace3bdec89","version":1},"status":"clear"}],"rights_register":{"body":"key,flag\na,unknown\n","fingerprint":"d3d7fe0aa9d521616dc03ad9310533d0e1f54d17592be602278f02d4d79f5d35","key":"r"},"situations":[{"body":"{}","fingerprint":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","key":"s"}],"sources":[{"body":"{}","fingerprint":"44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a","key":"a"}]},"selection":[{"card_id":"fixture","fingerprint":"04f02215cafe5faacccfb6ace328082faa75ee6a8c7dcf9fd095ecace3bdec89","version":1}],"workbook_rows":"[]"}
~~~

## T9 additions · migration 0005

**Approved by the founder on 31 December 2026 for building and testing.** A reply block may also be an `exclusion`, an `uncertainty`, a `disclosure` or a `notice`, so that each part is stored as what it was and a reloaded answer reads as it was first shown. `family.reply_block`'s block-type check is widened by those four values. Nothing else changes: the same columns, grants, forced row security, retention of wording and deletion; existing rows stay valid. A `disclosure` or a `notice` rests on no claim, so it has no `block_claim` row. An unknown type is still refused.

## 0006 · What the record keeps (T7, with T9's three items)

Founder, 31 December 2026, approved for building and testing only, to be reviewed later. Additive: no stored value is rewritten and every rule can be undone by a later migration. All rules of the foundation apply to what is new: family-qualified keys, forced row security, transaction-local family scope, no owner rights for runtime identities, erasure with the family.

### Columns and values

| Table | Change |
|---|---|
| `family.message` | `child` (the child the parent chose); `answers_prompt` (set on a tapped answer, which has no words); `recorded_at` (database time, set by trigger; NULL on rows from before) |
| `family.prompt` | `incident`, required for a clarification asked in a reply; kind `which_child` (no child, no question version); `recorded_at` |
| `family.extracted_field` | `source` (`parent`, `child`, `someone_else`), required on new rows, never updatable (a field can be deleted and written again: the writer must keep its source); `value_code` is a closed token; state `corrected` (`setting` only, no span) |
| `family.moment` | `source_label` adds `someone_else_said`, which cannot be changed to another label, whose fields must all be `someone_else`, and which a moment takes only while every field it holds is `someone_else` |
| `family.derived_label` | `slot_no` in the unique key; `model_version` and `prompt_version` NULL only for code-made, abstained or parent-set rows |
| `family.household_fact` | `value_codes` are closed tokens |
| `family.job` | kind `deferred_tagging`, which writes what a rebuild writes |

### `family.stated_fact`

What the parent mentioned without being asked. It is not an answer and is kept apart from `answered_question`. `child` is NULL only for a concern whose child is not yet known. `concern` marks a possible harm; `source` says who said it; `value_code` may be NULL for a doubtful concern; a span quotes the parent's words. It depends on its source message (so deleting the message deletes it), needs saving to be on, an open conversation and incident and a source whose words have not expired, and lives until the message's `expires_at`. `stated_at` is the database's own time for those words, whatever the caller sends. When the words expire, the row keeps only that something was said, when, by whom and on which incident: topic, value, quote, child and concern are all cleared. The history of an ended row never holds topic, value, quote, child or concern. `app_runtime` may insert, read and end a row (`invalidated_at`, `reason_code`); it cannot change what it says. A card held for safety never opens on it.

### The two times, and wordless answers

- `family.latest_words_at(conversation, excluding)`: the newest words of the parent there. A tapped answer is not words. A concern event counts, so that a message the safety route took without a row still counts. Never below the conversation's `opened_at`.
- `family.asked_at(prompt)`: the earlier of `opened_at` and `recorded_at`.
- A message may have no text only when `answers_prompt` names a question of that conversation; it may then not have text, and must have `text_hash`, the caller's fingerprint of the question and the chosen option, so that a retry carrying a different tap can be refused (T9's column review). The application can neither replace it nor erase it; it goes when words would, by the worker's expiry at `expires_at` (which also clears what the tap answered) and with the row on deletion (`message_tap_fingerprint`). `answered_question` accepts such a message as the source for that question only, without a span, while unexpired, and for the question's own incident; a question asked from a plan names none, and takes any incident of its conversation. An answer, like a passing fact, is refused once saving is off (`consent_inactive`). The database does not check the question's own `expires_at`, and `answered_question` records no source: the writer checks the first and never records a relayed reply ("the teacher says nobody was hurt") as an answer.
- Anything that schedules expiry selects by `expires_at` or `valid_until`, never by the presence of text.

### One message for a background job

`family.job_message_text()` returns the text of the one message the caller's job pins, directly or through its moment. `SECURITY DEFINER`, owned by `job_reader` (NOLOGIN, no bypass), executable by `worker_runtime` only, with no column grant on message text to the worker. It refuses unless: the caller has set the role `worker_runtime`; the job named by the transaction settings is of kind `rebuild` or `deferred_tagging`, running, leased with this token and not past its lease; every source it pins is at its current version; they name exactly one message; the family has no deletion request and no tombstone on the family, the message, its conversation, its chosen child or a pinned record; storage is on; and the message is unexpired. It checks at the moment it is called, without locks: a change committed during the call can be missed once. The lease length is the worker's own choice. Each refusal carries a fixed code (`job_message_*`), never data.

### Left to code that is not written yet

- **The expiry job** (nothing queues one yet, so no words are erased on time until it exists): select by `expires_at` or `valid_until`, and pin the message.
- **Deletion (T13):** the application can neither clear `message.child` nor delete a message, so erasing a child removes its messages first. A message names only the child the parent chose: mark every message about a deleted child, or the job reader may still read it.
- **The writer of moments, fields, labels and facts (T7, slice 3):** take the current consent row `FOR SHARE` before its first write, which also avoids a deadlock with turning saving off; the database refuses facts and answers once saving is off, not moments, fields or labels. Repeat a transaction the database aborts for a deadlock.

### Bootstrap

`job_reader` is created by the administrator before this migration (`backend/db/init/05-jobs.sql`; `backend/db/SUPABASE.md`).
