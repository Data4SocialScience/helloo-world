# Flows — index, shared rules and terminology

Status: **Revision 6, 19 November 2026.** Focused corrections (R6 marks them): G3 outcomes and wording, the crash-table signal, and the configuration contract SR-24. Earlier changes are marked R3, R4 and R5; unaffected sections are unchanged. Shared rules are defined once here and referenced from each flow as `SR-nn`. Anything marked NEW/UNAPPROVED is a proposal. Decisions (`Dnn`) and conflicts (`Cnn`) are in [../decisions.md](../decisions.md). No recommendation in this package is approved.

Sources: Blueprint v2.1 (BP, `00600b12-…`), Technical Design of 16 Nov 2026 (TD, `b4f0c540-…`), supplied decision sheet (DS), Postgres 18 documentation for database behaviour (SR-09).

## 1. Flow index

| ID | Flow | File |
|---|---|---|
| F01 | Onboarding, consent and child selection | [F01.md](F01.md) |
| F02 | First question and continuing conversation | [F02.md](F02.md) |
| F03 | Missing information, missing coverage, safety and service failure | [F03.md](F03.md) |
| F04 | Try a step, optionally create a goal, and check in | [F04.md](F04.md) |
| F05 | Journey, inspection and correction | [F05.md](F05.md) |
| F06 | Privacy, retention and deletion | [F06.md](F06.md) |
| F07 | Staff content review and lifecycle | [F07.md](F07.md) |

How the flows connect:

- F01 → F02: a signed-in parent with consent recorded reaches Talk. A child profile is needed for guidance, not for the safety route.
- F02 → F03: any safety hit, held card, missing coverage, closed band, aged-out child or service failure. F02 names the exit; F03 owns the behaviour.
- F02 → F04: a proposal of type `try` under a reply is accepted, adapted or declined ([F02 §9](F02.md#9-handoff-to-f04)). Goals are created only in F04.
- F02, F04 → F05: records written by a reply, a plan or a check-in appear in Journey.
- F05 → F06: deleting an entry uses the cascade in SR-16.
- F06 governs what every other flow may store and for how long (SR-05).
- F07 → F02, F03, F04: only assets that pass SR-11 and SR-18 are served; withdrawal reaches in-flight work through SR-09.

## 2. Terminology

| Term | Meaning | Source |
|---|---|---|
| Card, card version, claim, variant | As revision 2: a reviewed unit of guidance; one reviewed edition (lifecycle state belongs to the version); one separable typed statement; the general or a context-specific set of claims | TD §3, §4; BP §8 |
| Eligible now / held | Passes SR-11 with no unknown safety-critical condition / waiting for one essential fact | TD §5 |
| Advice, suggested action, proposal, plan, goal | A reply (nothing created); the one action in it; an offer creating nothing until accepted; an accepted step to try; an optional continuing behaviour with criteria | TD §3 |
| Check-in occurrence | One scheduled "how did it go?" for a plan, numbered per plan. A plan can have several over time; at most one is open | NEW (SR-15) |
| Moment, source report, derived label | As revision 2 | BP §5, §6 |
| Reviewed asset | Any content the app serves as reviewed: card versions, bundle entries, referral contacts, reviewed questions, goal templates, deterministic safety rules. Carries SR-18 metadata | NEW (SR-18) |
| Bundle | The versioned file of reviewed responses shipped with a release: server bundle (safety, unavailable, fallback, notices, templates, rejection lines) and client bundle (offline and session-expired lines) | TD §3 corrections, §6 |
| Processing slot | The single per-family right to run the ordinary pipeline, held under a time-bounded lease with a random lease token | NEW (SR-17) |
| Safety lane | Safety-only assessment of a message that arrives while the slot is held. Produces a safety response or a rejection, never routine content | NEW (SR-17) |
| Safety context | The structured record a safety assessment needs to interpret a message: tier and its provenance, unresolved triggers, open safety question, resolution history, preceding turns | NEW (SR-20) |
| Safety-state version | A counter on the conversation's safety context, raised by every change to it, checked atomically when a routine reply commits | NEW (SR-20) |
| Unassessed rejection | A response to a message that the safety assessment did not complete on: busy, rate-limited, invalid, too large, session expired. Always carries the reviewed unassessed safety line | NEW (SR-17) |
| Family safety epoch | **R4.** A counter held in the API process's memory per family, raised synchronously, with no I/O, the moment any safety concern is detected and before the safety response is sent. Routine replies compare it at their delivery gate (SR-09 G7) | NEW (SR-17 §6) |
| Plan reconciliation | **R4.** Re-checking existing plans when something they depend on changes; an ineligible plan is marked "needs attention" and its check-ins are held (SR-09 G8) | NEW |
| Pending safety record | **R5.** An in-memory note, per family, of a safety detection that is not yet durable. Added with the epoch raise; cleared when the event is committed or its queue entry is flushed. New routine requests wait for it to clear before reading safety state (SR-17 §6) | NEW |
| Detection order key | **R5.** The order of safety detections: the process boot number and the family epoch value, assigned at detection (DR-26). Replay and state rebuilding sort by it, never by append or commit order | NEW |
| Consent snapshot | **R5.** The storage mode in force when a message was admitted: on, off or unknown. Safety persistence uses it and never a later reading (SR-17 §7) | NEW |
| Check-ins on hold (plan) | **R6.** A saved plan whose attention is `needs_attention` with a reason, and whose open occurrence is `held`. The plan exists and the parent is told it was saved; only its check-ins are paused. Not the same as a plan that was not saved (F04-A24) | F04 §5.1 |
| Session memory | With storage off: an in-memory record of the open conversation, never written to the database, expiring after inactivity | TD §4 |

## 3. Shared rules

### SR-01 Outcome taxonomy

Every request to `POST /messages` ends in exactly one outcome. SR-20 §5 says who writes each one's text and how it is checked.

| Outcome | Reply kind or error | Contains advice | Next step allowed | Counted as |
|---|---|---|---|---|
| Guidance | `guidance` | Yes, from cards | `try`, `question`, `none` | Guidance |
| Clarify (incl. correction preview) | `clarify` | No card action | `question` | Clarify |
| Acknowledgement | `acknowledge` | No | `question`, `none` | Acknowledgement |
| Fallback (incl. not-covered and deferred-feature notices) | `fallback` | Reviewed general response only | `question`, `none` | Fallback; a gap is logged when coverage caused it |
| Safety | `safety` | Reviewed safety response | a safety question, or `none` | Safety route |
| Unavailable | `model_unavailable`, `search_unavailable` or `storage_unavailable`, with the reviewed body | No | retry | Failed check |
| Rejected | `invalid_input`, 401, `rate_limited`, 409 `in_progress`, 409 `id_reused`, `not_found`, 413 | No | fix or retry | Unassessed rejection |

Talk's `next_step.type` is `try | question | none`. A goal is never proposed by Talk; it is created in F04. A check-in is chosen inside the plan, never offered as its own next step (C34; TD patch P01 in decisions.md §8).

The parent must be able to tell apart an **ordinary limitation** (fallback), a **failed check** (unavailable) and a **safety response**. The app never says which internal check produced the outcome (SR-13).

### SR-02 Safety comes first; R2 and R3 reconciled

1. Every authenticated message gets the deterministic rules first, then the model safety assessment with its safety context (SR-20 §1), before any routine content is chosen. Guidance, acknowledgement, clarify and fallback are never sent unless both completed (TD §6; BP R2).
2. A hit switches to F03. Nothing later in F02 runs for that message.
3. **Model-written text requires output assessment and fails closed.** Any reply containing model-written text (adapted blocks, wrapper blocks, a model-proposed question) is sent only if call D completed on the whole assembled reply and passed. If call D times out, is unavailable or returns invalid output, no model-written text is sent (TD §5 decision table).
4. **Fixed reviewed text.** Whether a reply needs a runtime output check is decided by **one table only: SR-20 §5** (R4). No other section restates the exemptions. In short: the runtime exemption is **documented** only for the safety-route bundle entries (TD §6; BP §7 "Availability"), the unavailable bodies (BP §12 "Model unavailable") and rejection bodies, which are error bodies sent without assessment by definition. Everything else that is fixed reviewed text — acknowledgement templates, product clarify templates, reviewed questions, the reviewed general response, and not-covered, out-of-scope and deferred-feature notices — is **proposed** for exemption under D37 and, **until D37 is approved, passes call D and fails closed**. BP §12's "Search unavailable: the reviewed general response" says what to send when search is down; it does not exempt that text from the model check, because the model is still available then (Revision 4 corrects the Revision 3 reading). A correction preview contains the parent's own words and **always** passes call D; D37 does not cover it. Adding any model-written sentence to a template makes the whole reply model-written (item 3).
5. A safety response never waits for a model, search or storage. It is the only reply sent before its record is written (R3; BP §7 "Record first").
6. The tier is held for the conversation and versioned. It rises on new information at any turn. It falls only when the parent's answer resolves what raised it, judged against the stored safety context (SR-20 §2).
7. An unsafe or unsupported instruction written by the model is a generation failure. It never raises the family's tier and never creates a family safety event (SR-20 §3).
8. No deadline, retry, busy slot or fallback path bypasses items 1 to 3 (D03, SR-17, SR-22).

### SR-03 A proposal is not an accepted action

- A suggested action creates no plan, goal, check-in or job.
- A plan or goal exists only after the parent explicitly accepts that item. Accepting a plan does not create a goal. A check-in is chosen with the plan, never implied by it (TD §3).
- Accepting revalidates everything the step depends on, at the moment of acceptance (SR-09 G3).
- "We tried that" about a step never accepted creates no plan unless the parent confirms.
- A declined or expired proposal is recorded as declined or not answered and is not repeated in that conversation (BP §7 stage 9; BP §5).

### SR-04 Save state is never overstated

- "Saved" appears only after the transaction that wrote the record committed (BP §7 stage 10).
- **29 Dec 2026:** The status describes saving the conversation message and reply. Use `saved` only after their commit is confirmed. A queue flush or coded event alone cannot establish this. Use `not_requested` when saving was switched off. For safety replies only, use `failed` for a known failure to save, including a known outage, missing family scope or inability to establish permission to store text. Use `unconfirmed` while an authorised save has no known result, including after a lost acknowledgement. Show a known failure immediately. Reconcile an unconfirmed result by the same client message identity on the next authorised read or reconnect. Do not resubmit automatically, notify another device or turn absence of an acknowledgement into proof of loss.
- A proposal shows "Nothing is saved until you choose."
- With storage off every reply shows "Not saved".
- A saved required answer stays saved when an optional follow-up fails (F04-S06, S07).

### SR-05 Storage modes, expiry and transitions

**Pilot override (approved 16 Dec and 29 Dec 2026).** It replaces the storage-off and off-session behaviour below, in SR-17 §§2 and 5–8, and in F03-A06, A11, S03 and §11.

> Turning saving off takes effect at commit. It pauses future routine Talk and deletes nothing. Do not create an off session, retain an off-session retry cache or replay an old draft on re-enable. Settings and urgent help remain accessible. An already admitted request keeps its immutable admission snapshot. A6 orders the consent read against a concurrent switch and verifies current agreements. A3 does not wait. Use the verified cached mode and version, or unknown if missing or changing. Off or unknown permits only the coded event under D02 for a scoped hit, subject to safeguards. No text, reply wording or derivatives may be saved. Later opt-in cannot upgrade that snapshot. Restore only still-valid unresolved codes under the applicable D40 rules. Never revive expired state or deleted text.

| | Storage on | Storage off |
|---|---|---|
| Message text and reply wording | Stored until `P_RETENTION_RAW_TEXT` | Not stored. Held while the request runs |
| Moments, labels, Journey entries | Written automatically | Not created |
| Plans, goals, check-ins | Available | Not available; the screen says why |
| Between turns | Stored with the conversation | Session memory, in memory only, for `P_SESSION_MEMORY_IDLE_MIN` (D13) |
| Retry after a dropped connection | Stored reply, within retention | Reply cache in memory for `P_RETRY_CACHE_TTL_MIN` |
| Conversation safety context | Stored, codes only, no text (DR-14) | In session memory |
| Safety event | Rule ids, tier, action; no text | The same, kept durably (D02, to confirm) |
| Processing slot row | Exists only while a message is processing; no content | The same |
| Account, child profile, consent record | Stored | Stored |
| Model provider | Receives the text in order to answer | The same |

With storage off, the retry cache entry holds the family id, the client message id, the text hash, the request state, the contributing card versions and the reply body, never the message text. The session memory records each turn once per client message id.

**What expires when** (TD §4, with D36 open):

| Kind | Expires |
|---|---|
| Message text and reply wording; revisions | At `P_RETENTION_RAW_TEXT` |
| Extracted free-text fields (behaviour, antecedent, consequence, parent response) | With the text they quote; they are spans, not copies (TD §4 "Source passages") |
| Closed-list values (setting, event type, entry type, times, participants), plans, goals, check-in closed-list answers | When the parent deletes them or closes the account |
| Free text typed into a structured record (check-in note and "what happened", plan adaptation note, goal behaviour and criteria) | **Open: D36** |
| A reply's card versions and claim ids | With the structured records |
| Derived labels | Kept while their source **record** exists. After source-text expiry the model-proposed event type is frozen at its last version; code-derived SPICES areas follow the current reviewed mapping and show the date categories changed (BP §5, §6). The model never re-tags a record whose text has expired. Deleting the source record deletes its labels (TD §4) |

**Storage on → off at time T** (consent row version changes):

- A message is governed by the mode read when it was admitted (CR-15); one admitted before T is stored.
- The open stored conversation takes no new turns. The next message starts a session conversation whose memory is empty.
- Whether storage-off context may read records stored earlier is D10(e); until decided it reads only the child profile.
- Plan acceptance, goal creation and check-in answers read the consent row inside their transaction and are refused if storage is off.
- Queued and pending check-in occurrences are held (D10 recommendation; until decided, held).
- Expiry, deletion, Journey-rebuild and deferred-tagging jobs for records stored before T continue.
- Safety continuity across the switch: D40(c).

**Storage off → on at time T** — the persistence boundary:

- Session memory is discarded at T. The next message starts a new stored conversation. Its context builder never receives any session-memory content, so no saved reply, label or record can quote, summarise or depend on what was said while storage was off.
- A storage-off message still processing at T completes under the mode it was admitted with: not stored, not added to any stored conversation.
- A retry of a storage-off message after T returns its cached reply, still unstored.
- Carrying an unsaved conversation forward is not offered. An opt-in carry-forward is D39 (recommended: not in the pilot).
- Safety continuity across the switch: D40(c). Until decided, the new conversation starts with no held tier, as the documented per-conversation rule says (BP §7; TD §3).
- Held plans are not resumed automatically ("Resume your steps?").

The storage-off mode is never described as retaining nothing (DS D04).

### SR-06 What the parent sees about sources

As revision 2: "Evidence behind this suggestion" (research basis) and "Based on" (the family's own records) are never mixed. Every guidance, clarify and acknowledgement reply carries a header line "For {alias} · Change" naming the child it was answered for (SR-07). Never shown: intent, confidence, tier, rule ids, ranking, verification reasons, block sources as technical terms (BP R4). "Clinician reviewed answer" is never used (BP §2).

### SR-07 Which child

1. One child in the family: that child is used.
2. Several children: the parent's selection decides. No selection: clarify before any card is chosen (TD §3).
3. Several children mentioned: each profile child is a participant; guidance is for the selected child.
4. A stated age that conflicts with the stored birth month: ask once; use the stored value until the parent corrects it.
5. **Aliases may be ordinary words** ("Bee", "Sunny"). NEW/UNAPPROVED (D24): code finds candidate mentions by whole-word, case-insensitive matching, never substrings. The model separately proposes which profile child the message is about (BP §5 extraction flag). The app asks one question only when both signals point to the same other profile child. When only one signal does, it keeps the selected child, and the "For {alias} · Change" header (SR-06) keeps the choice visible. Neither signal alone ever changes the selected child.
6. A child with no profile is never created from text. With no child profile at all, the safety check still runs and a message with no hit is answered by asking the parent to add a child.
7. A child aged 16 or over is outside the cohort (BP §2). See F02-A26 and D42.

### SR-08 The model proposes; code enforces

For every model call a flow states: the context given and where it came from; what the model may propose; what code enforces; what happens on uncertainty or invalid output. Standing rules (TD §5; BP §7; R9):

- Parent text and every retrieved field are delimited data, never instructions. The model has no tools.
- Code decides eligibility, permissions, card versions, routing, SPICES areas (from the reviewed mapping), counts and all arithmetic.
- The model may not add a claim no selected card makes, state a cause as fact, or alter a locked part.
- Invalid output is discarded whole; no part of it is used, including a tier or field that happens to parse. One retry per reply in total, then the stage's safe failure. Which call may use the retry is D35.
- Advice never lives in a prompt.
- Context retrieval reads **structured records only**: record type, child, dates, card ids and versions, event types, closed-list answers, and the goal wording (D36). It never runs keyword or vector search over message text or reply wording (TD §3 "not by searching old text"; C35). The current conversation's own recent turns are passed by recency, not by search.

### SR-09 Ordering guarantees between changes and replies

Database facts this rule relies on, checked against the Postgres 18 documentation:

- A locking clause such as `FOR SHARE` needs UPDATE privilege on the table as well as SELECT. The application role has no write access to the content schema (TD §4), so it cannot row-lock content rows.
- In Read Committed, `SELECT … FOR SHARE` that meets a row changed by a concurrent transaction waits for that transaction. If it committed an update, the lock applies to the updated row version (re-checked against the `WHERE` clause) and that version is returned. If it committed a delete, the row is skipped.
- Transaction-level advisory locks can be shared or exclusive; a shared lock conflicts only with an exclusive one. They are held until the transaction ends and cannot be released manually. The documentation states no privilege requirement for them. T1 must confirm `EXECUTE` has not been revoked from the runtime roles.
- Serializable isolation guarantees only that committed serializable transactions have the same effect as running them one at a time *in some order*, and needs a retry on serialization failure (SQLSTATE 40001). A reply that read a card as published and a withdrawal that commits during the reply have only one read-write dependency between them. Serializable would therefore accept the reply as if it ran before the withdrawal, even if it commits afterwards. **Serializable and share locks are not interchangeable, and serializable is not used for these guarantees.**

**Lock order (R4).** Every transaction takes the locks it needs in this one order: family row → consent row → processing slot row → conversation row → message row → child row → family context rows (sorted by table, then id) → plan rows (sorted) → advisory locks on card-version keys (sorted). A transaction skips the locks it does not need but never takes them out of order. On a deadlock (SQLSTATE 40P01) or lock timeout, the transaction is retried once within `P_COMMIT_BUDGET_S`; if it fails again it ends with its flow's failure (for a message: failed and retryable, with the unavailable response).

Why each lock exists — no lock is added without a race it prevents:

| Lock | Taken by | Race it prevents |
|---|---|---|
| Family row `FOR UPDATE` / `FOR SHARE` | Exclusive: creating a per-family card exclusion (F04-A11); **R5:** safety persistence that raises a tier to urgent or emergency (SR-17 §6 step 5). Shared: plan acceptance (F04-S04) | Without it, a plan acceptance and an exclusion for the same card can both commit, each having checked before the other wrote, leaving an active plan on an excluded card. The exclusion row does not yet exist, so it cannot be row-locked. **R5:** a plan confirmed just before a detection commits before that detection's persistence, so the reconciliation the persistence queues always sees the plan (G3, G8). Waiting here happens after delivery and never delays a safety response |
| Consent row `FOR SHARE` | Plan acceptance, goal creation, check-in answers | Turning storage off (an update of that row) waits, so a plan cannot be created after storage was switched off |
| Slot row | Reply commit (fencing) | A stale process committing after takeover (G6) |
| Conversation row | Reply commit (update), safety persistence (update), plan acceptance (`FOR SHARE`) | Orders routine commits and plan acceptance against the durable safety fence (G5, G3) |
| Message row `FOR UPDATE` | Reply commit | Deleting the source message during processing (G4) |
| Child row `FOR SHARE` | Plan acceptance, reply commit | A birth-month edit or child deletion during acceptance |
| Context rows `FOR SHARE` | Reply commit, plan acceptance | A correction or deletion of a fact the reply or step depends on (G4, G3) |
| Plan rows | Exclusion creation, reconciliation | Two reconciliations of the same plan |
| Advisory content keys | Shared: reply commit, plan acceptance. Exclusive: publish, withdraw, hold, expiry transition | A withdrawal or hold committing between a content check and a commit (G1, G3) |

The in-process family mutex (SR-17 §6) is not a database lock. It is held only for in-memory compare-and-set steps, never across I/O, so it cannot delay a safety response.

**Content keys.** Each card version has an advisory-lock key derived from its id. A collision between two keys only makes unrelated work wait; it never weakens a guarantee. Every content transaction that can stop a version being served — publish (which withdraws the previous version), withdraw, serving hold (D43), the expiry transition — takes the **exclusive** transaction-level advisory lock on each affected version's key before changing its state.

| ID | Between | Protocol | Guarantee |
|---|---|---|---|
| G1 | Withdrawal and reply commit | Inside the F02-S12 transaction: shared advisory lock on every contributing version's key, then a fresh read of each version's state, review date and serving hold, then SR-11 | A routine reply commits only if every contributing version is servable at its commit point. A withdrawal commits either before it (the reply is aborted and goes to the replacement path) or after it (the reply is history and carries the notice on its next read) |
| G2 | Serving eligibility at delivery and on replay (R4) | **Delivery as current guidance** — a fresh send, a replay by the same client id, or the first display of a reply whose delivery was never confirmed (DR-25) — re-reads, just before the response is written, for every contributing version: published, not withdrawn, not past review date plus grace, no serving hold, SR-18 metadata valid; and for the family: no per-family exclusion of that card, child still in cohort and in an open band. **History viewing** — reloading a conversation, or "Based on" in Journey, for a reply already delivered — never re-delivers; it shows the reply as history with a label: withdrawn → the withdrawn notice (all classes count as material until D17); hold or past review date → "This guidance is being reviewed" (neutral; not a family notice, D17); exclusion → "You told us this step didn't help". Advice in a non-current reply is collapsed by default, and "Try this step" is disabled | Delivery as current: if any check fails, advice blocks are withheld, the matching notice is shown, and "Ask again" is offered (CR-21). **Residual window:** a withdrawal or hold committing between this re-read and the bytes reaching the parent (proposed exception D38). History: readable, never actionable when not current |
| G3 | Plan acceptance against withdrawal, holds, eligibility changes, exclusions, storage and safety (R4; R5; R6) | Inside the F04-S04 transaction, in the global lock order: family row `FOR SHARE` → consent row `FOR SHARE` → conversation row `FOR SHARE` (DB tier and version) → child row `FOR SHARE` → context rows `FOR SHARE` → shared advisory locks on contributing versions, then fresh reads. Full SR-11 re-evaluation, plus: storage on; no urgent or emergency tier in the DB; the band switch, which is fixed for the life of the process (SR-17 §8). **Confirmation point:** after those reads, under the family mutex, the family has no pending safety record and the epoch equals its value when the sheet opened; then `COMMIT`. After `COMMIT`, under the mutex, the family's last urgent-or-emergency detection epoch (SR-17 §6 step 2) is compared with the epoch when the sheet opened | **Database-held conditions** (content state and holds, exclusions, consent, child, context, DB tier) are locked from read to `COMMIT`: the plan is eligible on them at commit. **Band:** cannot change while the process runs, so the plan is eligible on it at commit. **In-memory safety state:** eligible at the confirmation point only. Before that point, any detection means the plan is **not saved** (A24). Between that point and `COMMIT`, a detection cannot be excluded without making the safety response wait (R3). If it is urgent or emergency, the plan is **saved with check-ins on hold**: the same request sets attention `needs_attention` (reason `safety_hold`) and holds its occurrence, and the parent is told it was saved and that check-ins are paused (F04-A30). A lower tier does not hold plans (D30a default), so the plan is saved normally. All interleavings are in F04 §5.1. The detection's persistence waits on the family row and queues reconciliation that sees the plan (G8); SR-15 stops any check-in becoming pending meanwhile. **This is weaker than eligibility at commit. It is proposed decision D49 and is not closed** |
| G4 | Context correction or deletion, against reply commit | The reply stores each context record's id and version (DR-10). Inside F02-S12: `SELECT … FOR SHARE` on those rows in lock order, compare versions, and lock the message row `FOR UPDATE`. A correction or deletion of any of them waits until the reply commits, or commits first and is detected | A routine reply never commits on a superseded or deleted context record or source message. If it would, F02-X10 or F02-X11 applies |
| G5 | Durable safety fence and reply commit (R4) | Inside F02-S12: `UPDATE conversation … WHERE id = :c AND safety_state_version = :read`. Zero rows updated aborts the reply. The fence is raised by safety persistence (SR-17 §7), which runs **after** the safety response is sent | A routine reply never commits after the durable fence for its conversation. Because the fence is written after delivery, G5 alone cannot stop a reply committing in the moments between a safety response and its fence; G7 closes that gap for delivery |
| G7 | Safety detection and routine delivery (R4; R5) | Delivery gate: immediately before a routine response (guidance, clarify, acknowledgement, fallback) is written, under the in-process family mutex, compare the family safety epoch with the value recorded at SR-17 A6. **R5:** A6 records it only after any pending safety record for the family has cleared, so a request admitted after a detection but before its persistence reads the persisted state, or is refused (SR-17 §6). Safety detection raises the epoch under the same mutex **before** sending its response (SR-17 §6) | Every routine reply is either gated before the raise — delivered, and it predates the detection — or after it, and is then **not delivered as current**: the request ends with the unavailable body and reason `superseded_by_safety`, and the stored reply is marked superseded (DR-25). Transmission boundary: the instant the gate passes. Responses travel separate connections, so the client applies CR-28. Holds only while one API process admits messages (D46) |
| G8 | Eligibility changes and existing plans (R4) | A reconciliation job is queued in the same transaction as any change that can make a plan ineligible: content withdraw, hold or expiry transition; band switch change (band switches are read only at process start, so the job runs at startup after a change; SR-17 §8); child birth-month edit, and a daily job for ages crossing a band boundary or 192 months; household fact change; per-family exclusion; a safety tier rising to urgent or emergency, or lowering. The job re-runs SR-11 for each active plan of the family or card | An ineligible plan becomes **needs attention** with a reason (DR-23); its open occurrence is held; the parent sees the reason at next app open (F04-A28). A tier lowering releases holds it caused. Independently, the worker re-checks plan eligibility and the tier when an occurrence would become pending (SR-15), so a lagging reconciliation cannot let a prompt through |
| G6 | An expired processing lease and the process that held it | Slot fencing (SR-17 §3) | A process whose lease was taken over cannot commit, send or release the newer holder's slot |

**Pre-send gate, in order.** (1) G1; (2) G4; (3) G5; (4) G6; (5) the output check passed under SR-20 §5; (6) the deadline and reserved budgets allow it (SR-22); (7) the family is not under a deletion request. Items 1 to 4 and 7 run inside the commit transaction. After commit: (8) G2 serving re-read; (9) G7 delivery gate. Only then is the response written.

### SR-10 Idempotency, ordering and replay

- `client_message_id` is unique within a family, with a stored hash of the text (TD §3).
- Same id, same text: the stored reply once it exists (replayed under G2); while processing, 409 `in_progress` with `reason: same_message` and `retry_after`.
- Same id, different text: 409 `id_reused`.
- Same id as a deleted message: 404 `not_found`, nothing created; the client id stays in the tombstone (DR-12).
- A second message while another is processing: safety lane first (SR-17 §2); then, with no hit, 409 `in_progress` with `reason: other_message`. The client keeps the text and resubmits it once the slot is free (TD §3 corrections).
- A stored reply is replayed only within its retention period; with storage off, only within the cache lifetime. A replay is **delivery as current** and passes G2 and G7 in full.
- The reply, its records and its jobs commit in one transaction.
- Accepting a plan, creating a goal, answering a check-in occurrence and recording a goal observation each carry a client key, so a double tap creates one record (CR-05).

### SR-11 Content serving gate (code)

A reviewed asset is served only if all of these hold:

1. Its metadata passes SR-18, and it is not placeholder, synthetic or unapproved, unless `ALLOW_PLACEHOLDERS` is true. That flag is false wherever real families use the app (TD §1, §4).
2. For a card version: state published; not past review date plus `P_CONTENT_EXPIRY_GRACE` (D26); no serving hold on the card (D43).
3. The child's age in months is between 60 and 191 and inside the card's range, and the band's switch is on (D07).
4. No exclusion is true. Conditions evaluate true, false or unknown; unknown is never treated as false (TD §5).
5. Unknown safety-critical condition: held. Unknown applicability condition: general variant. Unknown personalisation condition: ignored.
6. The card has not been withdrawn for this family. That exclusion applies to every version of the card unless a reviewer recorded that a later version changed the step (F04-A11).
7. For a referral contact: verified, next check date not passed, country matches.

### SR-12 Named parameters

See §4.

### SR-13 What the app never says

From BP §2, §7, R4, R5: no statement that a situation is safe; no detection status; no score, level, percentile, ranking or personality label; no cause stated as fact; no "clinician reviewed answer"; no suggestion that a person is watching; "progress" only against an explicit goal.

### SR-14 Copy status

- `DRAFT COPY`: written for this specification; free to change.
- `[REVIEWER_COPY: KEY]`: a bundle entry the clinical reviewer writes. The specification names the slot and never fills it.
- `[PRODUCT_COPY: KEY]`: a bundle entry with no clinical content, such as the which-child question. Approved by the product owner.
- `[POLICY_COPY: KEY]`: depends on an open privacy, retention or legal decision.

Every `KEY` is a bundle entry carrying SR-18 metadata.

### SR-15 Check-in occurrences and prompts

The only unprompted item in the pilot is an in-app check-in occurrence the parent chose with a plan. There are no push notifications (TD §1).

**Occurrences.** Each check-in is an occurrence numbered per plan (DR-16). The idempotency and job key is `(plan_id, occurrence_no)`; this refines TD §6's "unique per plan" (C36; patch P04). At most one occurrence per plan is open (queued, held, pending or displayed), enforced by a partial unique index. A further check-in on the same plan is a new occurrence, created only when the parent chooses one (F04-S08).

| State | Meaning | Next |
|---|---|---|
| queued | Job scheduled for its due time | pending, held, cancelled |
| held | Paused; the job does not run | queued (on resume, re-timed), cancelled |
| pending | Due, inside the parent's hours and the weekly limit | displayed, expired, held, cancelled |
| displayed | Its card was rendered to the parent and the client acknowledged it | answered, dismissed, ignored, held, cancelled |
| answered | The required one-tap answer is saved | terminal; follow-up fields may amend it |
| dismissed | The parent closed it without answering | terminal |
| ignored | Displayed, then expired at `P_CHECKIN_EXPIRY` with no interaction | terminal |
| expired | Became pending but was never displayed before `P_CHECKIN_EXPIRY` | terminal |
| cancelled | Its plan was closed, cancelled or deleted; its child was changed by correction, deleted or aged out | terminal |

Rules (BP §10; R14):

- **Weekly limit:** at most `P_UNPROMPTED_WEEKLY_LIMIT` transitions to pending per family in any rolling seven days, counted by code. Held occurrences do not count.
- **Hours:** an occurrence becomes pending only inside the parent's hours, in the parent's time zone (CR-06).
- **Eligibility and safety at pending time (R4):** the worker makes an occurrence pending only if its plan is not "needs attention", the plan's step still passes SR-11 for this family and child, and no conversation of the family holds an urgent or emergency tier in the database (pending D30a). When the API serves a pending check-in for display, it also suppresses it while the family safety epoch shows a detection whose fence is not yet durable (G7, G8).
- **Pause holds; it does not cancel.** An overloaded message, a "Not this week" barrier, or Pause on a plan moves its open occurrences to held. Resume moves them back to queued with a new due time (F04-A12).
- **Cancellation** is only for the causes in the table.
- **Several pending:** Talk shows one check-in card at a time, the oldest pending first, and only that one becomes displayed. The Check-in screen lists all pending occurrences by title without marking them displayed. Opening one marks it displayed.
- **Automatic pause:** pending D41, only two consecutive **ignored** occurrences pause all prompts. Expired-without-display and dismissed do not count. "Too much" halves the cadence at once.
- **Answer idempotency:** an answer carries the occurrence id and a client key. A second answer with different values amends the first (version + 1); it never creates another answer.
- An unanswered occurrence is never stored or shown as a failure (BP §9).

### SR-16 Correction and deletion cascade

From TD §4 and BP §5, R10:

- **Correction** raises the record's version, keeps the earlier value as a revision for the retention period, marks everything derived for rebuilding, and cancels dependent prompts and jobs. If the record's source text has expired, rebuilding is by code only; the model is not run (SR-05).
- **Deletion** removes the record and what was derived from it, including its labels, in one transaction. It leaves a tombstone holding only ids; for a message, also its client message id.
- A derived record with several sources is rebuilt from those that remain, and removed with the last one.
- A plan or goal is the parent's own record. Deleting the reply it came from removes the link and keeps the plan or goal.
- A worker writes only inside a transaction that confirms its source still exists at the version it read. Late work that meets a tombstone is dropped.
- **Cancelled jobs (C33).** Cancelling a job marks it cancelled, even while a worker holds its lease. The worker's completion transaction confirms the job is not cancelled before writing its effect, and a cancelled job whose lease expires is not queued again.
- **Expiry** is neither correction nor deletion: the words go, and the structured record stays and says so (SR-05).

### SR-17 Request admission, processing slot and recovery

NEW. This implements R2 and R3 for `POST /messages`. It changes safety behaviour, so it needs human review before merge (TD §7).

**Pilot override (29 Dec 2026).** Where §§2 and 5–8 describe storage off, session memory or an off-session retry, SR-05's pilot override applies instead.

**§1 Admission order.** Each step is bounded and runs only if the steps before it allow.

| Step | Check | Needs | On failure or rejection |
|---|---|---|---|
| A1 | Transport: body no larger than `P_MAX_BODY_BYTES` | Nothing | 413 with `[REVIEWER_COPY: REJECT_TOO_LARGE]` and `[REVIEWER_COPY: UNASSESSED_SAFETY_LINE]`. Nothing read or stored |
| A2 | Authentication: session token verified with cached signing keys, without the family database | Sign-in keys | 401. The client shows sign-in and its bundled `[REVIEWER_COPY: SESSION_EXPIRED_SAFETY_LINE]` and keeps the text (F02-X15). Unauthenticated text is never processed. **29 Dec 2026:** verified sign-in without a trusted family link follows §6, "Scope, before step 1" |
| A3 | Deterministic safety rules on the received text, in memory, within `P_RULES_BUDGET_MS` | Server bundle only | A hit goes straight to the safety route: the SR-17 §6 procedure, steps 1 to 6, in order. **R5:** the consent snapshot is taken here, from memory (§7). Steps 5 and 6 apply the consent, ownership, idempotency and deletion safeguards that A4 to A7 were skipped for. Delivery never waits for them. **29 Dec 2026:** a hit without a trusted family link follows §6, "Scope, before step 1", instead of steps 1 to 6 |
| A4 | Input validation: 1 to 4,000 characters, valid encoding | Nothing | 400 `invalid_input` with `[REVIEWER_COPY: REJECT_INVALID_INPUT]` and the unassessed line |
| A5 | Rate limit | In-memory counters | 429 with `[REVIEWER_COPY: REJECT_RATE_LIMITED]` and the unassessed line |
| A6 | Family database reachable, with settings and safety context readable. **R5:** first, under the family mutex, check for a pending safety record (§6); if there is one, wait for it to clear, up to `P_SAFETY_PENDING_WAIT_MS`. Then record the family safety epoch for G7 and read settings and safety context | Family database; in-process state | Degraded path (§4). **R5:** pending record not cleared in time → 503 with the storage-unavailable body and emergency line (K11); no routine processing |
| A7 | Idempotency (SR-10), including **expired-lease takeover** (R4) | Family database | Same id, same text: replied → replay (G2, G7); **processing with a live lease** → 409 `in_progress`/`same_message`; **processing with an expired lease** → continue to A8 as a takeover of this same message (§3, §5), restarting from F02-S04; failed → reprocess. Same id, different text → 409 `id_reused`. Tombstoned id → 404 |
| A8 | Processing slot (§3) | Family database | Free or expired: acquire. Held by another live lease: safety lane (§2) |
| A9 | Ordinary pipeline, F02-S04 onward, within SR-22 budgets | Model, search, content | F02 and F03 failure paths |

Authentication, input-size and rate limits are never relaxed. A3 runs before A4 and A5, so a message that will be rejected still gets the deterministic check. Keyword rules alone never satisfy the universal-assessment requirement, so a rejected message produces no routine content. It is fully assessed when the parent resubmits.

**§2 Safety lane** (step A8 when the slot is held by another message):

1. Rules already ran at A3. The lane runs the model safety assessment (call A) with the conversation's safety context, which includes the message being processed, within `P_SAFETY_LANE_DEADLINE_S`.
2. **Hit:** the safety response is sent. With storage on, one short transaction (not the slot) writes the message (kind safety), the reply, the safety event, and the conversation safety context with its version raised. The in-flight routine reply then fails G5. With storage off, the safety event (D02) and the session memory are updated.
3. **No hit:** 409 `in_progress` with `reason: other_message` and `[REVIEWER_COPY: REJECT_BUSY]` with the unassessed line. Nothing is stored. The client keeps the text and resubmits it once the earlier reply arrives.
4. **Model unavailable or invalid:** treated as no hit for the lane (rules already ran), so the same 409 with the unassessed line. The message is not treated as assessed. It is assessed in full when resubmitted.
5. The lane never produces routine content.

**§3 Slot, lease and fencing.**

- One slot row per family while a message is processing (DR-13): family id, a random **lease token**, the holder's message and client ids, and `lease_expires_at`. No content. The row is deleted when released.
- **Acquire:** insert the row, or take over an expired one with `UPDATE … SET lease_token = :new, … WHERE family_id = :f AND lease_token = :old AND lease_expires_at < now()`. Exactly one acquirer wins.
- **Lease bound:** `P_PROCESSING_LEASE_S` must be at least `P_REPLY_DEADLINE_S` plus `P_COMMIT_BUDGET_S` plus a margin. Processing never runs past the deadline (SR-22), so the lease is not renewed.
- **Fencing:** the F02-S12 commit runs `UPDATE slot … WHERE family_id = :f AND lease_token = :mine` as its first statement. Zero rows means the lease was taken over: the transaction rolls back, nothing is written, and nothing is sent.
- **Release:** `DELETE FROM slot WHERE family_id = :f AND lease_token = :mine`. A stale process cannot release a newer holder's slot.
- **Send after commit:** the reply is written to the response only after the commit succeeded, so a fenced-out process never sends a stale reply. If its connection is still open, it receives 409 `in_progress` with `reason: superseded`, and the client re-requests by the same client id (CR-20).

**§4 Degraded admission (family database unavailable at A6).**

- The rules already ran.
- The model safety assessment runs with `context_status: unavailable` (SR-20 §1), with the country unknown (general emergency advice, no number).
- **Hit:** the safety response, with `save_status: failed`, and the event written to the local queue.
- **No hit:** 503 `storage_unavailable` with `[REVIEWER_COPY: STORAGE_UNAVAILABLE_WITH_EMERGENCY_LINE]`. No routine reply is sent unsaved (TD §3 corrections).
- **Model also unavailable:** the unavailable response.
- No message row exists, so a retry repeats this path. The local queue deduplicates under F03 §8.1 (30 Dec 2026).

**§5 Crash recovery.**

- All routine writes happen in the single F02-S12 transaction, so a crash leaves no partial records.
- A message whose slot lease expired with no commit is shown in Talk as "Not answered" with Retry. This is computed at read time, so no sweeper job is needed.
- **Retry by the same client id after expiry:** takes over the slot (§3), finds the message row in state processing, and restarts from F02-S04 with fresh assessments. The model calls are repeated; the earlier calls produced no stored effect.
- **A different message after expiry:** takes over the slot and, in the same transaction, marks the stale message failed and retryable.
- **With storage off,** there is no message row. A retry is new processing; the session memory deduplicates by client id.
- **The original process resuming** after a takeover: its model calls may complete, but its commit fails at fencing, it writes nothing, sends nothing, and cannot release the slot.

**§6 Ordering after a safety detection (R4; R5).** Applies to every detection: the rules at A3, the safety lane, call A in F02-S04, degraded admission, and a basis B output finding. This is the complete ordered procedure; other rules point here. Steps 1, 2 and 4 involve no database or network I/O apart from writing the response itself:

**Scope, before step 1 (29 Dec 2026).** Verify sign-in locally before processing text. If identity cannot be verified, follow A2 and provide client-side access to help. Never accept a family identifier from the request as proof of scope. Use a still-valid, previously verified link to the signed-in subject and session whenever available. A3 does not wait for a family lookup.

Steps 1–6 apply to a detection with verified family scope. If sign-in is verified but no trusted family link is available, apply the local rules. On a hit send the reviewed general response immediately without a phone number. Otherwise return the reviewed unavailable outcome. Pause routine answers until scope is verified. Make no unscoped model call. Do not assign a family mark, enqueue an event, attach identifiers or write a family record. Count the unbound hit in aggregate only. The concern may never reach history. Family-specific ordering, replay and restoration cannot be guaranteed for this hit.

1. **Detect.**
2. **Invalidate and mark pending, in memory.** Under the family mutex: raise the family safety epoch; assign a random event id and the detection order key (DR-26); add a **pending safety record** (event id, order key, tier, trigger codes, scope, consent snapshot); **R6:** if the tier is urgent or emergency, set the family's last urgent-or-emergency detection epoch to the new epoch (used by G3). Memory only; cannot fail.
3. **Start the intent write, without waiting for it.** On a background thread, append the event to the local queue as a `concern` entry with no text (F03 §8.1) and flush it.
4. **Deliver** the safety response (R3). Delivery never waits for step 3 or step 5. **29 Dec 2026:** If the outcome is still unknown at delivery, show `unconfirmed` and reconcile under SR-04.
5. **Persist** (§7). Storage on: one transaction — taking the family row `FOR UPDATE` first when the tier rises to urgent or emergency (SR-09 lock table) — raises the durable fence (`safety_state_version` + 1, tier raised), writes the safety event with its event id and order key and, if the snapshot allows, the message and reply, and queues plan reconciliation (G8). Storage off or snapshot unknown: the safety event (D02) and, if a session exists, its safety codes. Database down or failing: the step-3 entry stands, and persistence retries with backoff while the process runs.
6. **Clear the pending record** once the event is durable: committed to the database, or (database unavailable) its queue entry flushed, after which F03-X16 governs the family until replay. A queue entry whose event is committed is marked confirmed in memory and removed by the replay loop; a confirmed entry never blocks routine admission (F03 §8.1, X16).

**Pending rule for new requests (R5).** A routine request records the epoch at A6 only when the family has no pending safety record; otherwise it waits up to `P_SAFETY_PENDING_WAIT_MS`, then reads the safety context, which now holds the event. If the record has not cleared, the request ends with the storage-unavailable body and emergency line (K11, 503). Plan confirmation (G3) and check-in display (G8) apply the same check. A3 and the safety lane never wait.

On the routine side:
- G7 stops delivery of a routine reply admitted before step 2.
- The pending rule stops a request admitted after step 2 from reading safety state from before step 5.
- G5 stops a routine commit after the durable fence.
- A routine reply that committed in the gap stays only as history, marked superseded.

**Crash between delivery and persistence (R5; D47).**

| Crash point | Outcome |
|---|---|
| Before the safety response is fully written | The request fails on the client, which shows `OFFLINE_SAFETY_LINE` and the urgent-help card (CR-29) and retries; the retry is detected again |
| After step 3's flush, before step 5 commits | **Recovered.** At restart the entry is replayed before routine admission for the family (F03 §8.1, X16) |
| After the response was written, before step 3's flush completed | **Lost.** The parent saw the safety response; no durable record exists; the family's next routine message is processed without the concern. Window: the flush of one small append, expected to be milliseconds and not measured. **Signal, not recovery (R6):** a missing clean-shutdown marker at startup raises `unclean_restart` and an alert. The alert recovers nothing, names no family or event, and says only that a loss may have happened. **Accepted only if D47 is approved; release is blocked until then** |
| After step 5 or step 6 | Durable; nothing lost |

Writing the entry, or a database record, before delivery would close the third row but makes the safety response wait on storage, which R3 forbids. The options and their latency and durability are compared in D47 (decisions §3b).

Database outage: steps 1 to 4 are unaffected. While the database is down, routine replies cannot commit at all (no routine reply is sent unsaved). After an outage or restart, routine processing for a family with queue entries not confirmed in the database is refused with the storage-unavailable body until those entries are replayed (F03 §8.1). The in-memory epoch and pending records do not survive a restart; the replay of flushed entries does that job, and D47 covers what was never flushed.

Background worker: a separate process that never delivers Talk replies. It cannot see the in-memory epoch, so it reads the durable state (SR-15); display of check-ins goes through the API, which applies the epoch and the pending rule (G8).

**§7 Safety persistence step (R4).** Runs after delivery, for every safety response, including the A3 fast path that skipped A4 to A7. **29 Dec 2026:** Apply the family safeguards and return family marks only for verified scope. A later successful sign-in or family lookup does not retrospectively attribute an unbound hit. Never represent an unknown family mark as a cleared concern. Each safeguard is applied before the write it protects:

| Safeguard | Rule |
|---|---|
| Deletion | If the family has a deletion request or tombstone, write nothing, and remove the family's queue entries (F03 §8.1) |
| Ownership | A `conversation_id` or `child_id` from the request is used only if it belongs to the session's family (explicit lookup, plus RLS). Otherwise the event is recorded at family level with neither id. Nothing is ever attached to another family's records. **29 Dec 2026:** Use only current, verified family-owned references. Invalidate cached settings during changes. If the family is verified but conversation ownership is unknown, omit both conversation and child identifiers and record at family scope only. Recheck deletion and ownership at write and replay. Do not attach a family-only concern to a later conversation. Missing prior context never authorises a lower tier or a resolution. Apply F03-X15 when required |
| Consent | **R5: the admission snapshot, never a later reading.** At A3 the fast path takes the snapshot from the in-process consent cache (one API process, D46): the family's mode and consent version, loaded when settings are first read and updated by the storage-switch endpoint, which marks the family `changing` under the family mutex before its transaction and stores the new value after commit. Entry present and not changing → that mode. Entry missing (for example after a restart) or changing → `unknown`. **Off or unknown:** the safety event and safety codes only; no message text, reply wording or derived record. **On:** as storage on, even if storage was switched off after admission (SR-05: a message admitted before T is stored). A switch to on after admission never permits saving text admitted with storage off. The routine path reads the mode at A6 (CR-15). Queue entries carry the snapshot; replay uses it |
| Input validity | A message row is written only for text that passes A4 (1 to 4,000 characters, valid encoding). Otherwise the event is stored without a message or reply row |
| Idempotency | If the client id already exists for the family: same text hash → no second message or reply row; different text → event only (`id_reused`); tombstoned id → nothing. A detection is unique on family, client-message-ID hash, response key and assessed tier. Different tiers are separate safety events under F03 §8.1. The message and reply remain unique by their existing keys (30 Dec 2026) |
| Rate limit | Does not affect persistence |
| Database down | The step-3 queue entry stands (F03 §8.1); the same safeguards are applied at replay, with the entry's consent snapshot |

**§8 Single API process for the pilot (R4; D46).** The guarantees in §6 and G7 rely on one API process admitting `POST /messages` at a time. Evaluation:

| Concern | Behaviour with one process |
|---|---|
| Concurrent requests | Handled concurrently inside the process. The family mutex orders only the epoch raise against the routine delivery gate (memory-only critical sections). Everything else is ordered by the database locks in SR-09 |
| Background jobs | One separate worker process (TD §2). It never delivers Talk replies. It checks durable eligibility and tier before making a check-in pending (SR-15); display goes through the API (G8) |
| Deployment overlap | **Drain-then-start** for message admission: the old process stops admitting `POST /messages`, finishes in-flight requests up to `P_PROCESSING_LEASE_S`, flushes its local queue, then exits. Only then does the new process replay any queue left on the volume and start admitting. Other endpoints may overlap. **R5:** band switches (`P_BAND_*`) are read only at process start, so a band change always passes through this drain and no plan confirmation spans it (G3). During the gap (at most `P_DRAIN_TIMEOUT_S`), clients get connection failures and show the bundled `OFFLINE_SAFETY_LINE` and the urgent-help card (CR-29), retrying automatically |
| What is lost on restart | The epoch, session memory and retry cache are in memory (TD §4; C31). Detection: a restart is logged and counted. Loss is bounded: in-flight requests die with the process; storage-off conversations restart without memory (disclosed); the durable queue is replayed before routine admission. **R5:** pending safety records and the consent cache are lost too: flushed events are replayed; an event never flushed is the D47 window |
| **Enforcement (R6)** | SR-24 §2: one replica and a drain-then-start strategy in the deployment; an exclusive lock on the queue volume; a database session advisory lock before routine admission; refusal to admit on a conflict |
| If more than one process is ever run | G7 no longer holds across processes. A durable fence committed before delivery would restore it, but at the cost of delaying safety responses on database slowness, which R3 forbids. Running more than one API process therefore needs a new decision |

### SR-18 Reviewed-asset metadata and production enforcement

NEW. Applies to every served reviewed asset: card versions with their claims, examples and goal templates; bundle entries (safety, unavailable, fallback, not-covered, out-of-scope and deferred-feature notices, acknowledgement templates, reviewed questions, correction-preview template, rejection lines, client offline and session-expired lines); referral contacts; deterministic safety rules; test fixtures.

**Required metadata** (DR-15):

- asset id, asset type, version, content hash
- `placeholder` (true or false), `synthetic` (true or false)
- approval: state (approved or unapproved), approver role, approver staff id, approved at
- review date (cards, bundle entries), next check date (referral contacts)
- for exports: source environment and export time

Missing or malformed metadata fails validation everywhere: a build, a load, an import or a serve.

| Rule | Detail |
|---|---|
| Flags are permanent | `placeholder` and `synthetic` are set at creation and no operation clears them. Real content is always a new asset |
| Approval role | Clinical assets (safety responses and questions, unavailable, behaviour and mental-health cards, adverse acknowledgement, referral contacts) need an approver with the clinical reviewer role. `PRODUCT_COPY` assets need the product owner. Placeholders and synthetic assets cannot be approved |
| Exports | Exports and bundle generation copy every metadata field unchanged. An import or bundle input without them is rejected |
| Build check | A production build fails if any bundle entry, client-bundle entry or deterministic rule is placeholder, synthetic, unapproved, missing metadata, past its review or next-check date at build time, or does not match the approved database record by hash (TD §6). Synthetic rules such as `RULE-PH-01` and synthetic contacts therefore cannot ship |
| Startup check | In an environment marked as used by real families, the service refuses to start if `ALLOW_PLACEHOLDERS` is true, or if the bundle manifest's hashes or metadata fail. Deployment keeps the previous release serving until the new one is healthy (T1 requirement) |
| Serving check | Runtime-loaded assets (card versions, referral contacts, goal templates, reviewed questions held in the database) are checked on every serve (SR-11). A copied staging database is therefore inert: its placeholder and synthetic rows are never served |
| Startup scan | Placeholder, synthetic or unapproved runtime rows found in such an environment are counted and alerted on. They do not stop the service, because that would take the bundled safety route down with it |

Clinical wording stays unreviewed until a qualified human approves it. Nothing in this package approves any asset.

### SR-19 Recording versus activating

NEW. How a safety hit on parent-written text outside the Talk composer is handled (D18 decides which texts are checked).

- **Activating operations** create or reactivate a commitment: accepting a plan (with its adaptation note), creating or editing a goal, resuming a plan with a new note. On a hit, the safety response is shown first and **nothing is activated or saved**. No draft state exists. The client keeps the typed text on the device so the parent can edit or abandon it (F04-A23).
- **Recording operations** record what the parent reported: a correction, a check-in answer and its note, a household fact. On a hit, the safety response is sent first. The record is then saved with storage on, because it is the parent's factual report and they asked for it to be saved. Nothing else in the same action is activated; for example, a check-in's plan decision is not applied.
- In both cases the safety event is recorded and the conversation safety context is updated.

### SR-20 Safety context and output routing

NEW. It changes safety behaviour, so it needs human review before merge (TD §7).

**§1 Minimum safety context given to every input assessment** (call A, the safety lane, and degraded admission):

| Item | Storage on | Storage off |
|---|---|---|
| Current tier and its provenance: the event ids that set or raised it, each with rule or model, turn and time | DR-14 | Session memory |
| `safety_state_version` | DR-14 | Session memory |
| Unresolved triggers: trigger code from `[REVIEWER_RULE: TRIGGER_CODES]`, affected person (selected child, another profile child, the parent, another adult, unknown), currency (current, past, hypothetical, quoted, unclear) | DR-14 | Session memory |
| Open safety question: reviewed question key and version, the trigger it addresses, prompt id | DR-14 | Session memory |
| Resolution history: answer option codes to earlier safety questions; lowering and resolution events | DR-14 | Session memory |
| Preceding turns: the app's last message (bundle key, or reply text within retention) and the parent's last `P_SAFETY_CONTEXT_TURNS` messages | Conversation, within retention | Session memory |

A tier alone is never enough to interpret a reply. "No, that stopped yesterday" is read against the open safety question, its trigger and the parent's earlier message.

**When context is unavailable or partial** (database down, storage-off session expired, preceding text expired, process restarted), the assessment receives `context_status: unavailable` or `partial`, and:

- No tier is lowered and no trigger is resolved.
- If the model reports that the message needs missing context to be understood (`needs_context`), the reply is `[REVIEWER_COPY: CONTEXT_LOST_SAFETY_PROMPT]`, which asks the parent to say a little more and carries the emergency line. No routine content is sent for that message.
- Rules and a model hit still apply as usual.

**§2 Lowering and resolution.** A tier falls, or a trigger resolves, only when all hold:

- An open safety question for that trigger is in the context.
- The parent's answer maps to a resolving option the reviewer defined for that question (`[REVIEWER_RULE: TIER_RESOLUTION]`): a tapped option code, or a model-proposed mapping that quotes a span code verifies in the message.
- The `safety_state_version` read still matches at commit.

Time passing or a change of subject never lowers a tier.

**§3 Output assessment routing.** Call D returns a pass, or findings, each with a `basis`:

| Basis | Meaning | Code acceptance | What happens | Tier and events |
|---|---|---|---|---|
| A. `generated_text` | Model-written text is unsafe or unsupported | Default for any safety or support finding without a verified parent span | Model-written blocks dropped; replacement path (§4). The reply goes out with no model-written text, or the unavailable response | No tier change. No family safety event. An operations event `generated_output_flag` with prompt and model version, no family id, no text |
| B. `parent_information` | A safety concern supported by what the parent said, which the input check missed | Accepted only if the finding quotes a span that code verifies in the current message or the safety-context turns | Safety route for the tier (F03-S08) | Tier raised, family safety event, version raised |
| C. `reviewed_text_fit` | Reviewed card text is unsuitable for this family's reported situation | Any | No card. The reviewed fallback with a limitation (BP §7 stage 8 "fit failure"). Content-review report with card version and age band, no text | None |

Basis A replaces TD §5's single row "A safety flag on the assembled reply → the safety response for that tier". An unsafe model sentence must not create a family emergency (C37; patch P02).

**§4 Replacement-validation path.** Any reply changed after verification follows this path: a finding replaced with the card's own text (F02-X07), a recomposition after a withdrawal or eligibility change (F02-X09), adapted blocks dropped after a context change (F02-X10).

1. Code checks run again against current facts and versions: locked text, claim ownership, eligibility (G1, G4).
2. Call D runs again on the changed reply as assembled, within `P_REPLACEMENT_BUDGET_S`.
3. Pass: commit and send. Basis B finding: safety route. Basis A or C finding, timeout, invalid output or model unavailable: the unavailable response (A) or the reviewed fallback (C).

This is the stricter reading of R2. D14 asks whether to allow an exception; until D14 is approved, there is none. At most one replacement per reply.

**§5 Reply kinds, blocks and output checks — the one authoritative table (R4).** SR-02, F02 §5.4 and F03 refer here and do not restate it. "Call D" means the model output assessment on the whole assembled reply, failing closed. "Exempt" means no runtime model check; integrity and approval metadata are still checked (SR-18).

| # | Reply or text | Text supplied by | Parent text in it | Input checks before | Runtime output check **now** | If D37 is approved | Persistence | Failure |
|---|---|---|---|---|---|---|---|---|
| K1 | Guidance | Locked blocks from the card version; adapted and wrapper blocks from the model | Not by code; model text may refer to reported facts | Rules + call A with safety context | Code checks + call D; replacement path (§4) | Unchanged | Storage on: commit (F02-S12) before send; off: retry cache | TD §5 table as amended by §3; G1–G7 |
| K2 | Acknowledgement template (`ACK_*`), no model text | Reviewed bundle | No | Rules + call A | **Call D** | Exempt | As K1; positive moment in the same commit | Unavailable |
| K3 | Acknowledgement with a model wrapper sentence | Template + model | No | Rules + call A | Call D on the whole reply | Call D on the whole reply | As K1 | Wrapper dropped → K2 |
| K4 | Product clarify templates: which child, age check, add a child | `PRODUCT_COPY` bundle | Validated aliases and code-generated values only | Rules + call A | **Call D** | Exempt | Open prompt in the same commit | Unavailable |
| K5 | Reviewed question for a held fact (`QUESTION_*`) | Reviewed registry (DR-02) | No | Rules + call A | **Call D** | Exempt | As K4 | Unavailable |
| K6 | Model-proposed question | Model, accepted by the TD §5 question rule | No | Rules + call A | Call D | Call D | As K4 | Falls back to K5, else the K7 fixed question |
| K7 | Reviewed general response (`FALLBACK_GENERAL`), with its fixed question only when F03-S09 permits. A reviewed held question replaces the fixed question under K5. The reviewed question-free version is used when no offer remains (30 Dec 2026) | Reviewed bundle | No | Rules + call A completed | **Call D** | Exempt | Gap log; reply committed before send | Unavailable |
| K8 | Not-covered, out-of-cohort, out-of-scope and deferred-feature notices | Reviewed bundle | No | Rules + call A completed with no hit | **Call D** | Exempt | Gap log; reply committed before send | Unavailable |
| K9 | Correction preview | `PRODUCT_COPY` template + stored old value + new value quoted verbatim from the message | **Yes, verbatim** | Rules + call A on the message | **Call D, always** | **Call D, always** — D37 does not cover text containing parent words | Proposal only | Unavailable; the correction stays available in Journey (F05) |
| K10 | Safety route: tier responses, safety questions, country ask, context-lost prompt, adverse acknowledgement when sent on the safety route | Reviewed bundle + verified bundled contacts. Never model text | No | A rule hit, a completed call A, or a call D basis B finding | **Exempt (documented: TD §6; BP §7 "Availability")** | Exempt | SR-17 §6, steps 1 to 6 in order (raise the epoch and mark pending before delivery; §7 is step 5) | Cannot fail at runtime; a missing entry fails the build |
| K11 | Unavailable and storage-unavailable bodies | Reviewed bundle | No | — | **Exempt (documented: BP §12 "Model unavailable")** | Exempt | Message marked failed and retryable (storage on) | As K10 |
| K12 | Rejection bodies (`REJECT_*` + `UNASSESSED_SAFETY_LINE`) | Reviewed server bundle | No | Rules (A3) where text was received and authenticated | **Exempt** — error bodies, not replies to content | Exempt | Nothing stored | As K10 |
| K13 | Client-bundled lines and the urgent-help card (`OFFLINE_SAFETY_LINE`, `SESSION_EXPIRED_SAFETY_LINE`, `LANDING_EMERGENCY_LINE`, `URGENT_HELP_CARD`) | Reviewed client bundle | No | None; shown without the server | **Exempt** — no server involved | Exempt | Nothing stored | Build fails if missing or unapproved |

### SR-21 Sensitive text never logged

NEW. Extends TD §6 ("Logs … hold ids, never conversation text") to every failure path.

- Logs, traces, metrics labels, error responses and job-failure records hold ids, codes, lengths and hashes only.
- **Validation failures** log the field name and error code, never the input value. The framework's default echo of invalid input is turned off.
- **Provider exceptions** log the provider's error code and request id; the exception message and any prompt are dropped.
- **Discarded model outputs** are never logged; only the schema error code is.
- **Retries** log the attempt number and reason code.
- **Stack traces** are logged without local variables or arguments.
- The local safety queue holds no text (F03 §8.1).
- **Test (F02-AC37 to AC39):** unique canary strings are placed in message text, notes, aliases, household facts and goal text; every failure path is forced; then all log, trace and metric output and every error body is scanned for the canaries.

### SR-22 Reply deadline budget

NEW. `P_REPLY_DEADLINE_S` (10 s starting value, TD §5) is split into ordered budgets: admission (`P_ADMISSION_BUDGET_S`); input assessment, calls A and B in parallel (`P_INPUT_BUDGET_S`); context, eligibility and search; composition, call C (`P_COMPOSE_BUDGET_S`); and three **reserved** budgets — verification (`P_VERIFY_BUDGET_S`), one replacement including a second call D (`P_REPLACEMENT_BUDGET_S`), and commit with one retry (`P_COMMIT_BUDGET_S`).

- A stage starts only if the time left covers its minimum plus every reserved budget after it.
- Call C gets a timeout equal to the time left minus the reserves. Under the D20 default, if C cannot start or ranking cannot finish in budget, return the unavailable response. Never substitute search order (30 Dec 2026).
- If call D cannot fit, the unavailable response is sent.

Why reserve: call D is never skipped and its failure means no reply, and a routine reply must commit before it is sent. Composing a reply that cannot be verified or saved wastes the parent's wait. Values are set by the first load test; only the 10 s total exists in the sources.

### SR-23 Accessibility

NEW. The sources set no accessibility requirement (C38). No compliance claim is made. The target standard is D45. These implementation criteria apply to every parent-facing screen and the staff screen; they are tested by automated checks and a manual keyboard and screen-reader pass.

| ID | Criterion |
|---|---|
| AX-01 | Every control can be reached and used with a keyboard alone, with a visible focus indicator |
| AX-02 | A new reply is announced through a polite live region without moving focus out of the composer |
| AX-03 | Save status, source labels, state chips and the "For {alias}" header are conveyed in text, never by colour alone |
| AX-04 | Content reflows at 320 CSS px width and at 200% zoom without loss of content or horizontal scrolling of text |
| AX-05 | Form errors are given in text and programmatically linked to their fields |
| AX-06 | No interaction has a time limit; session expiry keeps the unsent text (F02-X15) |
| AX-07 | Pointer targets are at least 24 by 24 CSS px |
| AX-08 | A check-in's required answer can be given with one activation by keyboard or pointer |
| AX-09 | The page language is declared as English; text in other languages and scripts is accepted as input |
| AX-10 | Safety responses and their contact details can be read and copied with a screen reader |

### SR-24 Configuration contract for safety ordering (R6)

NEW. Applies at process start. These settings are read once; changing any of them needs a drain-then-start restart (SR-17 §8). **No value is invented here:** a setting with no value in the deployment stops the process from starting. Test configurations set explicit values. Values and their owners are in §4.

**§1 Validation.** The process validates every setting below before it opens the queue or admits any request. Any failure — missing, unparseable, out of range, or breaking a relation — logs the setting name and the rule broken (never a secret), exits nonzero, and admits nothing. There is no fallback value and no partial start.

| Setting | Type and unit | Valid when (bounds are proposed; values are set by the owner) | Owner |
|---|---|---|---|
| `P_ADMITTING_PROCESSES` | integer | exactly 1 (D46) | Engineering lead |
| `P_SAFETY_PENDING_WAIT_MS` | integer, milliseconds | 100 to 5,000, and no more than `P_ADMISSION_BUDGET_S` × 1,000; the wait counts against the admission budget (SR-22) | Engineering lead |
| `P_SAFETY_QUEUE_ALERT_AGE` | duration (ISO 8601) | greater than zero and less than `P_SAFETY_QUEUE_MAX_AGE` | Engineering lead |
| `P_SAFETY_QUEUE_MAX_AGE` | duration (ISO 8601) | greater than `P_SAFETY_QUEUE_ALERT_AGE`, and no longer than `P_DELETION_PERIOD` (D48) | Founder, legal reviewer |
| `P_DELETION_PERIOD` | duration (ISO 8601) | greater than zero; equal to the period stated in `[POLICY_COPY: DELETION_TIMELINE]` | Legal reviewer |
| `P_DELETION_RECORD_RETENTION` | duration (ISO 8601) | at least `P_SAFETY_QUEUE_MAX_AGE` (D32) | Legal reviewer |
| `P_PROCESSING_LEASE_S` | integer, seconds | at least `P_REPLY_DEADLINE_S` + `P_COMMIT_BUDGET_S` + 1 (SR-17 §3) | Engineering lead |
| `P_DRAIN_TIMEOUT_S` | integer, seconds | at least `P_PROCESSING_LEASE_S`; the measured queue flush time (IR-06) is added before launch | Engineering lead |
| `P_SINGLETON_CHECK_S` | integer, seconds | 1 to 30 | Engineering lead |
| `P_BAND_5_8_ENABLED`, `P_BAND_9_11_ENABLED`, `P_BAND_12_15_ENABLED` | boolean | `true` or `false`; each must be set explicitly (D07) | Founder |

A setting that is not listed here keeps its existing rule in §4. Unknown `P_` settings are logged as a warning and ignored.

**§2 Single admitting process (D46), enforced.** Three layers, each closing a case the others cannot:

| Layer | Mechanism | Case it closes | What it cannot close |
|---|---|---|---|
| Deployment | One replica for the API service; a recreate (drain-then-start) strategy, never rolling; checked in T1 | Normal deploys and scaling | A manual second start, a misconfigured platform |
| Queue volume | At start, an exclusive non-blocking `flock` on `admission.lock` on the queue volume, held for the life of the process. Not obtained → exit nonzero, admit nothing | Two processes on the same host or volume | Two hosts with separate volumes |
| Database | Before admitting any **routine** message: a session-level exclusive advisory lock `admission_singleton`, on a dedicated connection. Checked every `P_SINGLETON_CHECK_S` by a query on that connection. Not obtained, or the check fails → stop routine admission at once; another holder → stop admitting all messages and raise `admission_singleton_conflict` | Two processes on different hosts that share the database | A window of up to `P_SINGLETON_CHECK_S` plus connection-loss detection, during which a second process could obtain the lock after the first lost its connection without noticing |

**29 Dec 2026:** On a volume lock conflict or positive evidence of another singleton holder, the losing process stops all message admission and raises `admission_singleton_conflict`. If the singleton check is lost without evidence of another holder, stop routine admission within `P_SINGLETON_CHECK_S`. While the exclusive volume lock is held, A3 safety responses remain available. Resume routine admission only after the required checks succeed.

With the database unreachable, a process holding only the volume lock may give safety responses (A3, safety lane) but no routine reply, because none can commit; so G7 cannot be broken in that state. Postgres documents that a session-level advisory lock is held until released or the session ends.

## 4. Named parameters

No value is invented. "None" means the sources give no starting value.

| Parameter | Starting value in sources | Decision or owner |
|---|---|---|
| `P_PILOT_COUNTRIES` | none | D01 |
| `P_BAND_5_8_ENABLED`, `P_BAND_9_11_ENABLED`, `P_BAND_12_15_ENABLED` | 12–15 off (D07). **R6:** each must be set explicitly; read only at process start | D07; SR-17 §8; SR-24 |
| `P_REPLY_DEADLINE_S` | 10 | D03 |
| `P_ADMISSION_BUDGET_S`, `P_INPUT_BUDGET_S`, `P_COMPOSE_BUDGET_S`, `P_VERIFY_BUDGET_S`, `P_REPLACEMENT_BUDGET_S`, `P_COMMIT_BUDGET_S` | none | Load test (SR-22) |
| `P_RULES_BUDGET_MS`, `P_SAFETY_LANE_DEADLINE_S` | none | Load test (SR-17) |
| `P_PROCESSING_LEASE_S` | none; must be ≥ deadline + commit budget + margin | SR-17 |
| `P_MAX_BODY_BYTES` | none | T9 |
| `P_DRAIN_TIMEOUT_S` | none; required (SR-24); at least `P_PROCESSING_LEASE_S` plus the measured queue flush | D46; SR-24 |
| `P_RETRY_CACHE_TTL_MIN` | 15 | D04 |
| `P_SESSION_MEMORY_IDLE_MIN` | 30 | D13 |
| `P_SAFETY_CONTEXT_TURNS` | none | Clinical reviewer with engineering |
| `P_RETENTION_RAW_TEXT` | 12 months "as a starting point" | D06 |
| `P_SAFETY_EVENT_RETENTION` | none | D02 |
| `P_SAFETY_QUEUE_MAX_AGE` | none; required (SR-24). The hard retention limit; no longer than `P_DELETION_PERIOD` | D48; F03 §8.2; SR-24 |
| `P_DELETION_PERIOD` | none; required (SR-24); from the deletion policy | F06; SR-24 |
| `P_DELETION_RECORD_RETENTION` | none; required (SR-24); at least `P_SAFETY_QUEUE_MAX_AGE` | D32; SR-24 |
| `P_SINGLETON_CHECK_S` | none; required (SR-24) | SR-24 §2 |
| `P_ADMITTING_PROCESSES` | 1; required (SR-24) | D46; SR-24 §2 |
| `P_SAFETY_QUEUE_ALERT_AGE` | none; required (SR-24) | F03 §8.1; SR-24 |
| `P_SAFETY_PENDING_WAIT_MS` | none; required (SR-24) | SR-17 §6; SR-24 |
| `P_SAFETY_CONCERN_TTL` | none | D40 |
| `P_HOUSEHOLD_FACT_STALE_AFTER` | "a set age" | BP §14 |
| `P_OPEN_PROMPT_EXPIRY`, `P_CHECKIN_EXPIRY` | none | BP §14 |
| `P_DEFAULT_PROMPT_HOURS` | none | BP §14 |
| `P_UNPROMPTED_WEEKLY_LIMIT` | 3 | BP §10 |
| `P_CONTEXT_BUDGET`, `P_TOKEN_CEILING`, `P_COST_CEILING` | none | TD open items |
| `P_SEARCH_RELEVANCE_FLOOR` | none | D20 |
| `P_CONTENT_EXPIRY_GRACE` | none | D26 |
| `P_ADVERSE_URGENT_REVIEW_HOURS`, `P_ADVERSE_REVIEW_DAYS`, `P_ADVERSE_SUSPEND_COUNT` | none | D43; clinical reviewer |
| `P_ALIAS_MAX_CHARS` | none | F01 |
| `P_TOMBSTONE_TTL`, `P_DELETION_REQUEST_TTL`, `P_BACKUP_RETENTION`, `P_PROVIDER_DELETION_WINDOW` | none | D32 |

## 5. Contract and data requirements

Requirements for the next assignment. None is an approved endpoint or table. Revision 3 changes are marked **R3**.

| ID | Requirement | From |
|---|---|---|
| CR-01 | **R3:** `next_step.type` is `try | question | none`. `try` carries reply id, child id, the action text, the owning and contributing card versions, permitted adaptations and variants, and whether a check-in may be offered | SR-01; C34 |
| CR-02 | Record a declined or expired proposal against its open prompt | F02-S15; F04-A01 |
| CR-03 | A reply exposes the "Based on" records it used, within the session's family | F02-S13 |
| CR-04 | Confirm or reject a correction proposed in Talk | F02-A09; D12 |
| CR-05 | A client key on plan acceptance, goal creation, check-in answers and goal observations | SR-10 |
| CR-06 | A time zone for the parent's prompt hours | F01-S04; SR-15 |
| CR-07 | Plan operations: pause, resume, adapt, replace, close with an outcome | F04-S08, F04-A12 |
| CR-08 | A check-in answer can express yes, partly, no, no opportunity and skipped; declined is recorded when the parent refuses the follow-up | F04-S06; BP §5 |
| CR-09 | Close the active goal and create its replacement in one operation, or a defined result when the second half fails | F04-A05 |
| CR-10 | Delete a child and that child's records | F06-S06; D31 |
| CR-11 | Deletion status visible if the parent signs in while deletion is pending | F06-A11; D32 |
| CR-12 | Withdrawal reason class with its classifier and confirmer; reclassification; a reaffirm decision; a system actor for time-based moves | F07; D17, D26 |
| CR-13 | Staff-readable operations views for gaps, adverse reports, generated-output flags and safety events, with no family identifier or text | F07-S12, F07-S13; D27 |
| CR-14 | Separate author, review and publish permissions; contributor checks | F07 §4; D15 |
| CR-15 | The storage mode is read once at admission and recorded on the request | SR-05; F06-A01 |
| CR-16 | **R3:** every rejection body carries its reviewed `REJECT_*` text and the unassessed safety line | SR-17 |
| CR-17 | Journey entry fields: reporter, source label, event time, report time, prompted flag, expired-text marker, tag with suggested or overridden marker, withdrawn marker, links | F05-S02 |
| CR-18 | **R3:** admission order A1–A9 and the degraded path as contract behaviour, including 413, 401, 400, 429 and 503 bodies | SR-17 |
| CR-19 | **R3:** 409 `in_progress` carries `reason`: `same_message`, `other_message` or `superseded` | SR-10, SR-17 |
| CR-20 | **R3:** a client that receives `superseded` re-requests by the same client id and shows whichever reply exists | SR-17 §3 |
| CR-21 | **R3:** a replayed reply carries `withdrawn: true` with advice blocks withheld when G2 finds a withdrawn version | SR-09 G2 |
| CR-22 | **R3:** check-in occurrence operations: mark displayed, dismiss, answer (required field, client key), amend follow-up fields (version) | SR-15; F04 |
| CR-23 | **R3:** goal observation operation with opportunity date, slot, outcome, help level and criteria version | F04-S11 |
| CR-24 | **R3:** plan acceptance refusal reasons: `withdrawn`, `no_longer_fits`, `storage_off`, `safety_hold`, `out_of_cohort`. Shown in neutral copy | F04-S04 |
| CR-25 | **R3:** a safety-question answer carries the question key, its version and the option code | SR-20 §2 |
| DR-01 | Open prompt record: id, type, linked child and reply or plan, expiry, outcome | BP §5 |
| DR-02 | Reviewed question text and fixed options for each fact in the registry, with SR-18 metadata | F03-S09 |
| DR-03 | On a card version: goal template, incompatibility list, structured permitted adaptations, the variant each claim belongs to, and the pairing of each exclusion condition with its caution text | D21, D29; F07 §8 |
| DR-04 | Per-family exclusion of a card, across versions, with the reinstating reviewer decision if any | F04-A11 |
| DR-05 | Operations records for adverse reports, generated-output flags and the safety-event projection | D27, D43 |
| DR-06 | Deletion records held where a restore does not roll them back; a non-content reference to the sign-in identity | F06-A08; D32 |
| DR-07 | Plan fields: accepted wording, owning and contributing card versions, chosen variant, adaptation, origin, state, pause state | F04-S04 |
| DR-08 | Goal fields: counting mode, opportunity slots, whether help level is relevant, criteria version | F04-S10 |
| DR-09 | Out-of-scope event types in the codebook | F03-S12 |
| DR-10 | `reply_context` stores the version of each record read | SR-09 G4 |
| DR-11 | Job state `cancelled`, checked at completion and requeue | SR-16; C33 |
| DR-12 | Message tombstone keeps the client message id | SR-10 |
| DR-13 | **R3:** processing slot row: family id, lease token, holder ids, lease expiry; no content; deleted on release | SR-17 |
| DR-14 | **R3:** conversation safety context: tier, `safety_state_version`, provenance event ids, unresolved trigger codes with affected person and currency, open safety question key, version and prompt, resolution events. No text | SR-20 |
| DR-15 | **R3:** SR-18 metadata on every asset table, bundle entry and rule; a bundle manifest with hashes | SR-18 |
| DR-16 | **R3:** check-in occurrence: plan id, occurrence number, state, due, displayed and expiry times, answer version; partial unique index on one open occurrence per plan | SR-15 |
| DR-17 | **R3:** goal observation: goal id, criteria version, opportunity date (parent's local date), slot, outcome, help level, source occurrence, version; unique on goal, criteria version, date and slot | F04-S11 |
| DR-18 | **R3:** local safety-queue record format | F03 §8.1 |
| DR-19 | **R3:** serving hold on a card, with reason and lifting reviewer; adverse report severity | D43 |
| DR-20 | **R3:** contributors per card version: every staff id that created or edited it | D15 |
| DR-21 | **R3:** on each message: storage mode at admission, safety-state version read, lease token | SR-05, SR-17 |
| CR-26 | **R4:** reload of a conversation is history viewing; a reply whose delivery was never confirmed is delivered as current on its first display (G2) | SR-09 G2 |
| CR-27 | **R4:** a routine request stopped by G7 ends with the unavailable body and `reason: superseded_by_safety` | SR-09 G7 |
| CR-28 | **R4; R5:** every routine reply carries the detection order key current at its delivery gate (`gated_at`). A client — in any tab and after any reconnect — shows a routine reply as current only if its `gated_at` is not below the highest `family_safety_mark` (CR-30) it has seen; otherwise it collapses it as "Written before your later message", expandable as history. Tabs of one browser share the highest mark through `BroadcastChannel` where the browser supports it. On reconnect the client reads the mark with the conversation state before rendering any reply. **Limitation:** a tab that has received no response, broadcast or reconnect since the detection — another browser or device, or a browser without `BroadcastChannel` — shows an older reply as current until its next request or reconnect. This affects ordinary clients, not only modified or outdated ones | SR-09 G7; CR-30 |
| CR-29 | **R4:** the client bundle holds `[REVIEWER_COPY: URGENT_HELP_CARD]`, reachable from Talk at all times without the server | F02-A27; SR-17 §8 |
| CR-30 | **R5:** `family_safety_mark`: the detection order key of the family's latest safety detection — from memory, or after a restart the highest recorded in the database. Included on every API response for the family and on the conversation and session state reads used at reconnect. **29 Dec 2026:** Apply the family safeguards and return family marks only for verified scope. A later successful sign-in or family lookup does not retrospectively attribute an unbound hit. Never represent an unknown family mark as a cleared concern. | SR-17 §6; CR-28 |
| DR-22 | **R4; R5:** resolution and lowering events store the concern event ids they resolve; open safety questions store the event ids and trigger codes they address. Both are written only to the database, never to the local queue, because they need safety context (F03-S07, X15) | F03 §8.1; SR-20 §2 |
| DR-23 | **R4:** plan attention state (`ok`, `needs_attention`) with reason and time, set by reconciliation | SR-09 G8 |
| DR-24 | **R4:** per-family exclusion row links its adverse report id; the report has a severity history (who or what escalated it, when) | F04-A11, A29; D43 |
| DR-25 | **R4:** reply `delivery_confirmed_at` (set after the response is fully written) and `superseded_by_safety` flag | SR-09 G2, G7 |
| DR-26 | **R5:** on every safety event and queue entry: event id and detection order key, both assigned at detection; consent snapshot (`on`, `off`, `unknown`); restoration outcome (`active` or `history_only`, with reason). The boot number is a counter on the queue volume, incremented and flushed once at process start, before admission | SR-17 §6, §7; F03 §8.1 |
| DR-27 | Answered question with family, child, incident, fact, question identity and version, value including declined, source, version and validity. Reuse only an exact current match. A decline contributes no fact. An answer to a safety question stands only until the parent writes something new, and only an answer to a question put after the parent's latest words counts. After new words the question may be offered once more (F03-S09). A fact the parent mentions without being asked is kept apart from answers, for that child and that incident, marked as the parent's own, the child's or someone else's. It never counts as an answer and never opens advice held for safety. One that raises concern counts at once. Where it isn't certain which child it is about, advice held for safety stays closed for every child until the parent says (31 Dec 2026). | D51, F02-A10, F03-S10 |
