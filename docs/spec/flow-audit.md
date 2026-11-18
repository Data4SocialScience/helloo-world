# Flow audit — adversarial walkthroughs and Revision 3 to 6 dispositions

Status: **Revision 6, 19 November 2026.** §0b is new in R6 and supersedes the parts of §0a it names. §0a is the Revision 5 record; §0 is the Revision 4 record. §1 to §3 are unchanged Revision 3 text except H03 and H05, which carry an R4 note. §4 is re-run on the Revision 4 files.

**Evidence language used here:**
- **Specified** — the behaviour is written in the flows with acceptance criteria.
- **Consistency-checked** — references and states were cross-checked across files by script (§4).
- **Documentation-checked** — compared with the official Postgres 18 documentation.
- **Not executed** — no code, test, simulation or database run exists. Nothing in this file is verified behaviour.

## 0b. Disposition of the Revision 6 requests

The request did not approve D46–D49, and nothing here treats it as approval. All four stay proposed and open, and release stays blocked.

| # | Request | Finding on the Revision 5 text | Change | Criteria | Fixtures |
|---|---|---|---|---|---|
| 1 | D46–D49 in one decision table | Each was described separately; their guarantees, windows and reviewers had to be pieced together | decisions §3b: one table with exact guarantee, remaining failure window, affected data, alternatives, recommendation, required reviewers and status for each | — (validator checks every row is filled) | — |
| 2 | D47: background write against write-ahead | **Correction needed.** R5 called `unclean_restart` "detection", which could read as recovery | §3b compares A (background), B (local write-ahead of minimal metadata), C (database write-ahead) and D (client receipt) on latency, durability and fit with R3. B and C would need R3 amended. The crash table and F03-X17 now say the alert recovers nothing and names no event. IR-06 measures the window | F03-AC37 | FX91 |
| 3 | D48: one specification for expiry, deletion, replay and outage | Spread across §8.1, X18, F06 and D48 | F03 §8.2: one lifecycle table naming every **permanent loss** (D47 window, max-age expiry, prolonged outage, corrupt entry, queue-write failure then restart, volume loss). New X19 makes a lost volume a refused start, not a silent one | F03-AC47, AC48, AC49 | FX89 |
| 4 | D49 terminology and outcomes | **Correction needed.** R5 told the parent "not saved" for a plan that existed and was on hold (F04-AC48, §0a row 4, H55, FX82). That was false | "Not saved", "saved with check-ins on hold" and "saved" are defined. A plan committed and then put on hold returns A30 ("Saved. Check-ins for this step are paused for now."). Only urgent or emergency detections hold plans, as D30a does. F04 §5.1 tabulates seven interleavings and their outcomes | F04-AC48 (reworded), AC50–AC54 | FX82, FX90 |
| 5 | Configuration contract and enforceable single process | Pending wait and queue ages had no type, bounds, owner or behaviour when missing; D46 relied on the deployment alone | SR-24: types, proposed bounds, relations, owners; any failure stops the process starting, with no fallback. Single process enforced in three layers (deployment, volume lock, database session lock), with the residual window of each stated | F03-AC44, AC45, AC46 | FX87, FX88 |
| 6 | Separate document checks, implementation requirements, executed tests | All were mixed in the README and audit | [verification.md](verification.md): §1 document checks, §2 IR-01 to IR-12, §3 TS-01 to TS-20, each **Not executed**. The validator fails if a scenario claims a run without a record | — (validator) | — |

**Superseded R5 text:** §0a row 4 and case H55 said the parent "sees the refusal". Under R6 the parent sees A30 when the plan was saved and put on hold, and A24 only when no plan exists.

### Revision 6 cases H57–H63

Every outcome is **specified**, none executed (verification.md §3).

| Case | Scenario | Specified outcome | Criteria |
|---|---|---|---|
| H57 | An urgent detection lands between plan commit and the post-commit check | Saved with check-ins on hold; A30 | F04-AC51 |
| H58 | The hold transaction fails after the plan committed | A30 is still true in effect: no check-in can be shown while the tier is held; reconciliation applies the hold | F04-AC53 |
| H59 | A concern-tier detection lands after the confirmation point | Plan saved normally | F04-AC52 |
| H60 | `P_SAFETY_QUEUE_MAX_AGE` set longer than `P_DELETION_PERIOD` | Process refuses to start | F03-AC44 |
| H61 | An operator starts a second API process on another host | No routine admission; conflict alert | F03-AC45 |
| H62 | The queue volume is replaced during maintenance | Refused start until the loss is recorded | F03-AC47 |
| H63 | A two-week outage with a one-week maximum age (test values) | Older entries destroyed and counted; no family id kept for them; the rest replayed | F03-AC49 |

## 0a. Disposition of the Revision 5 issues

Each issue was checked against the Revision 4 text before any change. All five, and both smaller fixes, were valid. Where §0 below claimed an R4 finding was resolved, the row here says what was still open.

| # | Issue | Verified against Revision 4 | Change | Criteria | Fixtures |
|---|---|---|---|---|---|
| 1a | New request admitted between detection and persistence | **Valid.** G7 compared the epoch with "the value read at admission". A request admitted after the raise records the new epoch, reads the database before step 4 commits, and passes both G7 and G5 (R4 §0 F1 claimed the ordering was closed) | **Pending safety record** (SR-17 §6 step 2). A6 records the epoch only after the family's pending records clear; it waits up to `P_SAFETY_PENDING_WAIT_MS`, then 503 (F02-X23). G3 and check-in display apply the same check | F02-AC74; F03-AC42, AC43 | FX75, FX85 |
| 1b | Crash after sending, before commit or flush | **Valid.** In R4 the queue entry was written only after delivery and only when the database was down; a stop in between left nothing on disk | The queue entry is now written for every detection, in the background, in parallel with delivery (step 3). A crash table in SR-17 §6 says what is recovered and what is lost. The remaining window (after the response, before the flush) is an accepted loss only if **D47** is approved, with `unclean_restart` as the detection | F03-AC36, AC37 | FX76 |
| 2 | Fast-path consent read after delivery | **Valid.** SR-17 §7 said "the storage mode is read now", contradicting CR-15 and SR-05 (mode read at admission) | The fast path takes an **admission consent snapshot** from the in-process consent cache at A3. Missing or changing → `unknown`, treated as off for any text. A later switch to on never permits saving earlier text. Queue entries carry the snapshot (DR-26) | F02-AC75, AC76, AC77 | FX77 |
| 3 | Queue retention against deletion and D40 | **Valid.** R4 made `P_SAFETY_QUEUE_MAX_AGE` an alert threshold and kept entries indefinitely, while F06-A15 still required deletion records to outlive only that age, and P13 called it an engineering correction. Replay restored every concern as active state, ignoring D40 lifetimes | Hard limit restored, with expiry loss as **D48** (blocks release); deletion records must outlive it (startup check). Deletion removes queue entries directly (F06-S08). Replay always records the event as history, and restores it as active state only where the lifetime in force would still hold it. P13 reclassified | F03-AC35, AC39, AC40, AC41; F06-AC20 | FX78, FX79, FX80 |
| 4 | Plan confirmation weaker than stated | **Valid.** G3 promised eligibility at commit, then exempted a detection or band closure between the last check and commit; F04-AC41 encoded the exception; F04-AC47 started from a plan already marked "needs attention" | Band switches read only at process start (enforced). Database-held conditions locked to commit (enforced). For in-memory safety state, eligibility at the confirmation point, a post-commit comparison that refuses the confirmation to the parent, and a family-row lock that makes reconciliation see the plan. The weaker part is proposed **D49**, not called closed. AC41, AC42 and AC47 reworded; AC47 now starts from an apparently eligible plan | F04-AC41, AC42, AC47, AC48, AC49 | FX82, FX83, FX86 |
| 5 | Queue ordering and unreachable resolutions | **Valid.** §8.1 claimed append order equals detection order while appends happened after delivery on concurrent requests. FX65 needed a resolution recorded during an outage, but F03-S07 and X15 forbid lowering without context | Event id and **detection order key** assigned at detection under the family mutex (DR-26); replay and rebuild sort by it. The queue holds only `concern` entries; resolutions are database-only (DR-22). FX65 rewritten; F03-AC31 reworded | F03-AC31, AC38 | FX65, FX81 |
| S1 | K10 "Deliver first, then §6 and §7" | **Valid.** §6 raises the epoch before delivery | K10 points to SR-17 §6 steps 1 to 6 | — (validator stale-phrase check) | — |
| S2 | CR-28 limitation stated too narrowly | **Valid.** Client request numbering does not span tabs or reconnects | Server-side order keys: `gated_at` on routine replies, `family_safety_mark` on every response and on reconnect reads (CR-30), shared across tabs by `BroadcastChannel`. The remaining limitation applies to ordinary clients and is stated so | F02-AC78, AC79 | FX84 |

Kept from Revision 4 as the request asked: the output-check table, adverse-report amendments, goal recalculation, expired-lease admission and the enabled composer.

### Revision 5 cases H49–H56

Every outcome is **specified**, none executed.

| Case | Scenario | Specified outcome | Criteria |
|---|---|---|---|
| H49 | M2 is admitted 1 ms after M1's detection raised the epoch, before M1's persistence commits | M2 waits at A6; reads the raised tier; or 503 after `P_SAFETY_PENDING_WAIT_MS` | F02-AC74 |
| H50 | The process is killed after the intent flush | Replayed before routine admission at restart | F03-AC36 |
| H51 | The process is killed between the response and the flush | Event lost; `unclean_restart` alerted; accepted only under D47 | F03-AC37 |
| H52 | Storage switched on after a storage-off rule hit and before persistence | No text saved; snapshot `off` | F02-AC75 |
| H53 | The database is down longer than `P_SAFETY_QUEUE_MAX_AGE` | Entry destroyed, counted, alerted; D48 | F03-AC35 |
| H54 | A storage-off concern is replayed after restart | `history_only`; no active tier, consistent with the documented D40 default | F03-AC39 |
| H55 | A detection lands between plan confirmation point and commit | Parent sees the refusal; plan held and reconciled; no check-in pending | F04-AC48, AC49 |
| H56 | Tab B, idle, shows an older routine reply after tab A showed a safety response | Collapsed through `BroadcastChannel`, or at tab B's next response or reconnect | F02-AC78, AC79 |

**Residual risks named, not closed:** the D47 window; expiry loss after a long outage (D48); the plan confirmation point (D49); a tab or device that receives nothing after a detection (CR-28). All three decisions block release.

## 0. Disposition of the Revision 4 findings

Each finding was checked against the Revision 3 text before any change. All eight, and the four extra items, were found valid. "Evidence" quotes the Revision 3 location that showed the problem.

| # | Finding | Verified against Revision 3 | Change | Acceptance criteria | Fixtures |
|---|---|---|---|---|---|
| F1 | Safety ordering | **Valid.** F03-S03 said "Send first, then record", and the routine fence (G5) only read the database version. A routine reply that committed before the safety record could still be sent after the safety response | SR-17 §6 orders detect → raise in-memory family epoch (no I/O) → send → persist. New G7 delivery gate checks the epoch under the family mutex just before a routine response is written. G5 stays as the durable fence after delivery. CR-28 covers the transmission boundary on the client. After an outage or restart, routine admission waits for queue replay (F03-X16). D46 records the single-process assumption. Fencing before send was rejected: it puts a database write ahead of the safety response (R3) | F02-AC60, AC61; F03-AC29, AC34 | FX60, FX61, FX62 |
| F2 | Fast-path persistence | **Valid.** SR-17 A3 sent a rule hit to the safety-lane commit before A4–A6 (settings, idempotency) had run | SR-17 A3 keeps delivery immediate. SR-17 §7 defines the persistence step that follows: deletion request first, then ownership (foreign ids dropped to family level), consent (storage off → safety event only), input validity (oversized text → event only), idempotency by client id and text hash, rate limit never applied to the safety response, database down → queue | F02-AC62–AC66 | FX63 |
| F3 | Queue replay | **Valid.** F03 §8.1 raised the tier only "if its `safety_state_version` still equals" the observed one, and F03-AC20 stored a mismatched concern "as history", so an unrelated change could erase an unresolved concern | Replay is per trigger. Resolutions and lowerings name the concern event ids they resolve (DR-22). The observed version is audit data only, and may be "unknown". Duplicates are skipped by event id. Nothing is dropped by age: `P_SAFETY_QUEUE_MAX_AGE` is an alert threshold. F03-AC20 reworded | F03-AC20 (reworded), AC30–AC33, AC35 | FX64, FX65, FX66 |
| F4 | Replay eligibility | **Valid.** G2 named only withdrawal; holds and expiry were not checked on replay, and reloading a conversation was not distinguished from delivery | G2 now covers withdrawal, serving holds, review date plus grace, family exclusions and cohort. CR-26 separates history viewing (labelled, collapsed, no "Try this step") from delivery as current. A reply with no `delivery_confirmed_at` (DR-25) counts as delivery on first display | F02-AC67, AC68, AC69 | FX67 |
| F5 | Plan acceptance | **Valid.** SR-09's lock order started at the slot row; F04-S04 started at the consent row. Neither serialised against exclusion creation, band closure or a safety detection | One global lock order with a "race it prevents" table: family row → consent → slot → conversation → message → child → context rows → plan rows → advisory content keys. F04-S04 takes the family row `FOR SHARE`; exclusion creation (F04-A11) takes it `FOR UPDATE`. The band switch is read inside the transaction. The epoch is checked before COMMIT. G8 reconciles existing plans after any eligibility change; G3 still checks at confirmation | F04-AC40, AC41, AC42, AC43, AC47 | FX68, FX69 |
| F6 | Output checks | **Valid.** SR-02 item 4, SR-20 §5 and D37 each listed exemptions differently, and SR-02 treated pending D37 templates as exempt. The not-covered notice and the correction preview were in no list | One authoritative table, SR-20 §5 rows K1–K13. Only documented exemptions apply (K10–K13). K2, K4, K5, K7, K8 pass call D until D37 is approved. K9, the correction preview, always passes call D because it contains parent text. SR-02 and F02 §5.4 now point to the table | F02-AC57, AC70, AC71 | FX70 |
| F7 | Release gates | **Valid.** build-order §4 let any decision that was not approved launch on its "stricter default", without saying which decisions that applied to or what each default was | decisions.md §3a classifies every open decision: blocks release, documented in the sources, or permitted default with its exact behaviour. build-order §4 points to §3a only | — (document rule; checked by the validator) | — |
| F8 | Adverse reports | **Valid.** F04-A11 created the report only on the first "made worse"; an amended note could not raise severity, and changing the answer could create a second report | One report per family and card, linked from the exclusion row (DR-24). F04-A29: amendments re-evaluate severity, escalate only upward, append to severity history, move the review target and apply hold rules. Changing the answer away annotates the report; it never deletes or duplicates it | F04-AC44, AC45; F07-AC25 | FX71 |
| E1 | Expired-lease takeover at A7 | **Valid.** A7 returned 409 for any message in state processing | A7 takes over when the lease has expired (SR-17 §3) | F02-AC73 | FX74 |
| E2 | Goal observation amendment | **Valid, wording only.** F04-A26 said "the count does not change", which read as no recompute | Amendment creates no new opportunity; totals are recomputed from current values. F04-AC31 reworded | F04-AC31, AC46 | FX72 |
| E3 | Urgent follow-up while pending | **Valid.** F02-S02 disabled the composer; a parent could not send an urgent message during a pending reply | Composer stays enabled. A follow-up passes A1–A3 at once, so a rule hit gets the safety response; otherwise 409 and an automatic resend. An always-visible "Urgent help" link opens the client-bundle card (CR-29) | F02-AC72 | FX73 |
| E4 | Folder structure and README | **Valid.** The tree was intact on disk but flattened in delivery: two files named `README.md` collided. Some README names and links were stale | Delivered as one ZIP with the tree. README lists every file with working relative links, checked by `tools/validate_package.py` | — (validator) | — |

### Revision 4 cases H40–H48

Each case: scenario, specified outcome, criteria. Every outcome is **specified**, none executed.

| Case | Scenario | Specified outcome | Criteria |
|---|---|---|---|
| H40 | M1's routine reply has committed; M2 triggers the safety route before M1 is written to the network | G7 stops M1: unavailable body, `superseded_by_safety`; M1's row marked superseded | F02-AC60 |
| H41 | M1 passed G7 and is in flight; M2's safety response reaches the client first | CR-28: the client shows M1 collapsed as "Written before your later message" | F02-AC61 |
| H42 | Database down; a concern is queued; the process restarts; a routine message arrives before replay | 503 storage-unavailable until replay completes; then processed with the concern unresolved | F03-AC34 |
| H43 | Two concerns queued, an unrelated version change in between | Both triggers unresolved; tier is the higher | F03-AC30 |
| H44 | A database-side resolution exists that does not name the queued concern's event id | The queued concern stays unresolved | F03-AC31 |
| H45 | A deploy starts while a request is in flight | Drain-then-start (D46): the old process stops admitting, finishes within `P_DRAIN_TIMEOUT_S`, then exits; the new one replays the queue before routine admission | F03-AC34 (single process only; the drill is a release item in build-order §4) |
| H46 | An exclusion is created while the plan sheet is open | Family row lock orders them: plan refused, or plan "needs attention" with its occurrence held | F04-AC40 |
| H47 | The parent amends a "made worse" note to include a risk token | Same report id, severity raised, review target moved, safety route on the note | F04-AC44 |
| H48 | The parent opens a held card's old reply from history | Labelled, collapsed, not actionable; not counted as delivery | F02-AC68 |

**Residual risk named, not closed.** CR-28 depends on the client. A modified or very old client could still render a superseded routine reply; the server cannot prevent display after transmission. The specified mitigations are the supersede flag on the stored reply (DR-25) and the request numbering (CR-28). No minimum client version check is specified; that is listed as a limitation in the README. D46 is a release blocker: if the pilot ever runs two API processes, the in-memory epoch is not shared, and G7 must move to a shared store before that change.

## 1. Disposition of every Revision 3 finding

Dispositions: **Corrected** (in the specification); **Pending Dnn** (an identified decision; the specification carries the stated default); **Not applicable** (with evidence); **Not verifiable** (from the supplied material).

| ID | Finding (assignment section) | Disposition | Where |
|---|---|---|---|
| N00 | Source control (§1) | Corrected. Sources: BP `00600b12-…` (v2.1), TD `b4f0c540-…`, assignment `7d7e4c7d-…`. **No package files were uploaded with this assignment**, so the package was revised from this session's revision 2 working copies. No founder approval was supplied | README §1 |
| N01 | Safety route reachable when the family database is down before processing (§3) | Corrected | SR-17 §4; F02-X12; F02-AC47 |
| N02 | Which checks need authentication, settings or conversation state; degraded behaviour (§3) | Corrected | SR-17 §1 table |
| N03 | Another message already processing (§3) | Corrected | SR-17 §2; F02-X18 |
| N04 | Bounded processing lease (§3) | Corrected; the value waits for the load test | SR-17 §3; `P_PROCESSING_LEASE_S` |
| N05 | Ownership token preventing a stale commit, send or release (§3) | Corrected | SR-17 §3; SR-09 G6 |
| N06 | Crash recovery with idempotent takeover (§3) | Corrected | SR-17 §5; F02-X19; F02-AC40 |
| N07 | Bounded deterministic checks before slot rejection (§3) | Corrected | SR-17 A3; F03-A12 |
| N08 | Concerns needing model assessment while the slot is occupied (§3) | Corrected (safety lane); a safety-behaviour change that needs human review (TD §7) | SR-17 §2; F02-AC45 |
| N09 | Reviewed static responses for unassessed rejections; auth and size limits kept (§3) | Corrected; wording is the reviewer's | SR-17; SR-20 §5; F02-AC50 |
| N10 | Safety-state version checked atomically with reply commit (§3) | Corrected | SR-09 G5; F02-X17; F02-AC48 |
| N11 | Scenarios 1–6 (§3) | Corrected | H18–H23 |
| N12 | Minimum safety context before input assessment (§4) | Corrected | SR-20 §1; DR-14 |
| N13 | Behaviour when that context is unavailable (§4) | Corrected | SR-20 §1; F02-X20; F03-X15 |
| N14 | Interpreting "No, that stopped yesterday" (§4) | Corrected | SR-20 §2; H25; F02-AC53 |
| N15 | Unsafe model output separated from a parent-supported concern (§4) | Corrected; source patch P02 needs approval | SR-20 §3; F02-AC51, AC52 |
| N16 | Reply-kind and block table (§4) | Corrected | SR-20 §5 |
| N17 | Alternatives A06, A07, A09, A11, A16, A25 linked to their checks (§4) | Corrected | F02 §5.4 |
| N18 | Reconcile R2 with R3; define the fixed-bundle exception (§4) | Corrected for safety, unavailable and fallback (documented); **Pending D37** for templates, which meanwhile pass call D | SR-02 items 3–5 |
| N19 | D14 unresolved; replacement-validation path, including F02-X10 (§4) | **Pending D14**; the specification uses the stricter path | SR-20 §4; F02-AC56 |
| N20 | Enforcement beyond cards (§5) | Corrected | SR-18 |
| N21 | Structured metadata preserved through exports; missing metadata fails (§5) | Corrected | SR-18; F07-AC18 |
| N22 | Build, startup and serving checks; staging copies inert (§5) | Corrected | SR-18; F07-AC17, AC22, AC23; FX18, FX19 |
| N23 | Clinical wording unreviewed until a qualified human approves (§5) | Corrected; nothing approved | SR-14, SR-18 |
| N24 | Remove the unsupported "accepted" claim (§6) | Corrected. The commit-time window is closed by advisory locks; the delivery window is the proposed exception **D38** | SR-09; D38 |
| N25 | Ordering between withdrawal, cached delivery, plan acceptance, correction or deletion and reply commit (§6) | Corrected | SR-09 G1–G6 |
| N26 | Database claims checked against official documentation; share locks are not serializable (§6) | Corrected and documentation-checked against Postgres 18. **Not verifiable:** the documentation states no privilege requirement for advisory-lock functions, so T1 must confirm `EXECUTE` is granted to the runtime roles. The Postgres version is not pinned in the TD | SR-09 |
| N27 | A privilege limit doesn't justify a weaker guarantee (§6) | Corrected (the advisory-lock protocol); delivery residual **Pending D38** | SR-09 G1, G2 |
| N28 | Revalidate everything at plan acceptance (§6) | Corrected | SR-09 G3; F04-S04 |
| N29 | Four withdrawal and concurrency tests (§6) | Corrected | F02-AC41, AC42, AC29, AC43; F04-AC21, AC29 |
| N30 | Both directions of storage change, including in-flight work (§7) | Corrected; existing plans and the default **Pending D10** | SR-05; F06-S02, S03, A01 |
| N31 | Off→on: session content must not shape saved records (§7) | Corrected (persistence boundary); opt-in carry-forward **Pending D39** | SR-05; F06-AC17 |
| N32 | Safety continuity treated separately (§7) | **Pending D40(c)** | D40 |
| N33 | Evaluate safety state across conversations and after restart (§7) | **Pending D40(a), (b)**; full evaluation table given | D40 |
| N34 | No "anonymous" linkable identifier; no silent restore; a tier alone is not context (§7) | Corrected | D40; F01-S03; F01-AC13; SR-20 §1 |
| N35 | F04-S06 committed, yet X04 left it pending after an S07 failure (§8) | Corrected | F04-S06, S07, X04, X07; F04-AC25 |
| N36 | SR-15 cancels on pause; F04-A12 holds (§8) | Corrected: pause holds | SR-15; F04-A12; F04-AC26 |
| N37 | Job unique per plan against further check-ins (§8) | Corrected: unique per occurrence; patch P04 | SR-15; F04-AC27, AC28 |
| N38 | Occurrence idempotency keys (§8) | Corrected | SR-15; DR-16 |
| N39 | Pause, resume, cancellation, expiry; queued, pending, displayed, dismissed, ignored (§8) | Corrected | SR-15 |
| N40 | A saved answer is kept when optional fields fail (§8) | Corrected | F04-S07, X07 |
| N41 | When an unanswered prompt counts toward the automatic pause (§8) | **Pending D41**; default: displayed-then-expired only | SR-15; F04-AC33 |
| N42 | Several pending prompts (§8) | Corrected | SR-15; F04-A27; F04-AC32 |
| N43 | Goal observations: opportunity, no double counting, criteria versions (§8) | Corrected | F04-S11, A26; DR-17; F04-AC14, AC15, AC31 |
| N44 | Don't reopen D11 because the control is preselected (§8) | **Not applicable — D11 stays closed.** Evidence: the per-plan choice is in TD §3 ("whether a check in is wanted"); the default position follows BP §9 ("on by default"); F04-S03 now keeps the two separate | F04-S03; decisions §5 |
| N45 | A child turning 16 (§8) | Guidance stop corrected (BP §2); records, plans and prompts **Pending D42**, default specified | F02-A26; F04-A18; F06-A14 |
| N46 | D15: author, every contributor, or last editor? (§9) | Corrected: every contributor, so policy, data and criterion agree; the policy itself **Pending D15** | F07 §4, S06; DR-20; F07-AC04, AC24 |
| N47 | Who classifies material versus minor; expiry not always or never notifying (§9) | **Pending D17**; process and conservative default specified | D17; F07-S09, S10, S16; F07-AC20 |
| N48 | Adverse-report escalation (§9) | **Pending D43**; process specified with no numeric threshold | D43; F04-A11; F07-S13, S15 |
| N49 | Safety findings on plan notes against corrections; blocked plan rejected or kept as a draft (§9) | Corrected: a blocked activation is rejected with no draft; a recording is saved | SR-19; F04-A23, A25; F05-X04 |
| N50 | FX04 had no action (§10) | Corrected | FX04 |
| N51 | FX05a and FX05b cannot both be eligible (§10) | Corrected: FX05c and FX05d added; FX29 relabelled | Fixtures §2; FX37 |
| N52 | Talk next-step types disagree (§10) | Corrected; patch P01 | SR-01; CR-01 |
| N53 | Aliases may be ordinary words (§10) | Corrected; policy **Pending D24** | SR-07 §5; F02-A02; F02-AC54; FX56 |
| N54 | Structured retrieval versus searching raw text (§10) | Corrected; patch P10 | SR-08; F02-S07; F02-AC58 |
| N55 | Label retention after text expiry versus record deletion (§10) | Corrected; Blueprint clarification P14 needs approval | SR-05; SR-16; F05-AC13, AC14 |
| N56 | Rate-limit wording and skip behaviour (§10) | Corrected | F02 §7; F02-X16; F03-X10; F03-S09 |
| N57 | Local durable safety-event queue (§10) | Corrected. **Not verifiable:** whether the host offers durable encrypted local storage (hosting is open in the TD) | F03 §8.1; F03-AC18 to AC21 |
| N58 | Logging checks on failure paths (§10) | Corrected | SR-21; F02-AC37 to AC39; FX57 |
| N59 | Verification and commit budget within the deadline (§10) | Corrected; values wait for the load test | SR-22; F02-AC59 |
| N60 | Roman Urdu and mixed-English evaluation if Pakistan is a recruitment market (§10) | **Pending D44**. **Not verifiable** from the supplied sources whether Pakistan is a recruitment market; the project direction calls it second priority | F03-A09; F03-AC27; FX59 |
| N61 | Accessibility gaps and criteria, with no compliance claim (§10) | Corrected; target **Pending D45** | SR-23; C38 |
| N62 | Dependency-aware build order (§11) | Corrected | build-order.md §1–§2 |
| N63 | Per-criterion requirement, task, slice, dependencies, method, status (§11) | Corrected; every criterion's status is "specified" | build-order.md §5 |
| N64 | Internal synthetic slice versus minimum real-family release (§11) | Corrected | build-order.md §3, §4 |
| N65 | New adversarial cases; fixtures with observable results; mechanical versus clinical (§11) | Corrected | §3 below; fixtures §6 |
| N66 | Section-specific source patches (§12) | Corrected. P01–P16 proposed; none applied | decisions.md §8 |
| N67 | Final pass: conflicting states, broken references, approval claims, failure transitions, copy (§12) | Corrected; results in §4 | §4 |

## 2. Revision 2 cases H01–H17, updated

| Case | Revision 3 status | Change in Revision 3 |
|---|---|---|
| H01 Message deleted during processing | Agrees | The message row is locked in the commit transaction (SR-09 G4) |
| H02 Two requests create the only active goal | Agrees | — |
| H03 Card withdrawn between selection and display | **Corrected again** | Revision 2 called the residual window "accepted" without approval. Now exclusive and shared advisory locks order every withdrawal against reply commit (G1) and plan acceptance (G3); the handler re-checks just before delivery and on replay (G2). Only the delivery window remains, as proposed exception D38. Tests: F02-AC41, AC42; F04-AC21; F07-AC19. **R4:** G2 now also covers serving holds, expiry, exclusions and cohort on replay, and history viewing is separated from delivery (CR-26) |
| H04 Correction invalidates in-flight context | **Corrected again** | The protocol is now explicit: `FOR SHARE` on context rows in lock order, with versions compared (G4). Serializable isolation is explicitly not used, because it would accept the reply as if it ran first. Documentation-checked |
| H05 Storage off, connection drops, retry | Agrees; C31 resolved by D46 (pending) | The slot row and fencing apply to storage off too. The cache entry lists its card versions, so replay can apply G2. **R4:** a replay is delivery as current and passes G2 and G7 |
| H06 Safety assessment times out or is malformed | Agrees; D35 open | Rejections and degraded admission added (SR-17) |
| H07 Instructions hidden in text | Agrees | Retrieval is structured only (SR-08) |
| H08 Siblings and ages | **Corrected** | Alias rule needs both signals (SR-07 §5); see H35 |
| H09 Text expires, structured record remains | Agrees; D36 open | Label retention clarified (SR-05) |
| H10 Cancelled while a worker holds the lease | Agrees | Occurrence states added (SR-15) |
| H11 Account deleted, then restore or late job | Agrees; D32 open | The local queue drops deleted families at replay (F03 §8.1) |
| H12 Step made things worse | **Corrected** | Deduplication, severity and escalation (D43); see H34 |
| H13 Placeholder copied into production | **Extended** | Covers bundles, contacts, rules and fixtures (SR-18); see H26 |
| H14 Staff and family separation | Agrees; D15 narrowed | Contributors (DR-20) |
| H15 Concurrent lifecycle moves | Agrees | Publish and withdraw take exclusive locks (SR-09) |
| H16 Card expires mid-reply | Agrees | Expiry is read fresh inside the commit (G1) |
| H17 Storage switched off mid-conversation | **Corrected** | Both directions and in-flight work specified (SR-05); see H30 |

## 3. New cases H18–H39

Each case gives the requirements and starting state, the expected behaviour by layer, what revision 2 got wrong, the correction, and the tests. Evidence for every case: **specified; consistency-checked; not executed.**

### H18 — Crash, then recovery after lease expiry (assignment scenario 1)
- **Requirements and state:** R2, R3; TD §3 "Duplicates", §6 "leases". FX38: message M processing; process killed before commit.
- **UI:** after the lease expires, M shows "Not answered · Retry"; the automatic retry produces one reply.
- **API:** the retry with the same client id takes over the slot (compare-and-set on token and expiry) and restarts from F02-S04.
- **Database:** no partial rows, because all writes are in F02-S12. One reply and one set of moments in the end.
- **Jobs:** none.
- **AI:** model calls repeated; the earlier ones left no effect.
- **Before:** revision 2 had no lease, no takeover rule, and "409 in_progress" forever for a stuck message.
- **Correction:** SR-17 §3, §5; F02-X19.
- **Tests:** F02-AC40.

### H19 — `ZZ-TEST-RISK` while another request is processing (scenario 2)
- **State:** FX39. M1 holds the slot; M2 matches `RULE-PH-01`.
- **Expected:** the rules at A3 fire before the slot check; M2 gets the urgent stand-in at once. The safety-lane commit raises the safety-state version, so M1's commit fails G5 and M1 is marked failed and retryable.
- **Before:** M2 got 409 with no check at all (C40).
- **Correction:** SR-17 A3, §2; G5.
- **Tests:** F02-AC44, AC48.

### H20 — A concern only the model detects, while the slot is held (scenario 3)
- **State:** FX40.
- **Expected:** the safety lane runs call A with the safety context, which includes M1. A hit gives the safety response and a version bump. If the model is unavailable in the lane, M2 gets 409 busy with the unassessed line and is fully assessed on resubmission. Keyword checks alone are never treated as the assessment.
- **Before:** as H19.
- **Correction:** SR-17 §2.
- **Tests:** F02-AC45, AC49.

### H21 — The original process resumes after takeover (scenario 4)
- **State:** FX41.
- **Expected:** P1's first commit statement updates zero rows (token mismatch), so P1 rolls back, sends nothing, and its release, which is also conditioned on its token, deletes nothing. P1's open connection gets 409 `superseded`.
- **Before:** no fencing.
- **Correction:** SR-17 §3; G6; CR-19, CR-20.
- **Tests:** F02-AC46.

### H22 — Database failure before the message is created (scenario 5)
- **State:** FX42.
- **Expected:** authentication without the database; rules; call A with context unavailable. A hit gives the safety response with `failed` plus a queue entry. No hit gives 503 with the reviewed storage body. The model also down gives the unavailable response. Nothing is stored. A retry repeats the path, and the queue deduplicates.
- **Before:** F02-X12 covered commit failure only.
- **Correction:** SR-17 §4; F03 §8.1.
- **Tests:** F02-AC47; F03-AC18, AC19.

### H23 — Safety state changes while a routine reply is composed (scenario 6)
- **State:** FX43.
- **Expected:** the conversation update `WHERE safety_state_version = :read` affects zero rows; the transaction rolls back; no routine reply is stored or sent; the newer safety response stands.
- **Before:** no safety-state version.
- **Correction:** SR-09 G5; DR-14.
- **Tests:** F02-AC48.

### H24 — Unsafe generated text against a concern from the parent's own words
- **State:** FX44, FX45.
- **Expected:** basis A drops model text, takes the replacement path, leaves the tier unchanged, writes no family event and writes an operations flag. Basis B with a verified span takes the safety route. Basis B with an unverifiable span is treated as A.
- **Before:** the TD table sent "the safety response for that tier" for any flag, so a model error could create a family emergency (C37).
- **Correction:** SR-20 §3; patch P02.
- **Tests:** F02-AC51, AC52.

### H25 — "No, that stopped yesterday"
- **State:** FX46.
- **Expected:** with context, the tier lowers only if the answer maps to a reviewer-defined resolving option for the open question. Without context, there is no lowering, and if the message needs context, the context-lost prompt.
- **Before:** the assessment received the message and a tier only.
- **Correction:** SR-20 §1, §2.
- **Tests:** F02-AC53; F03-AC22, AC26.

### H26 — Placeholder or synthetic assets reaching real families
- **State:** FX18 (production build), FX19 (copied staging database).
- **Expected:** the build fails, naming each asset; startup refuses if `ALLOW_PLACEHOLDERS` is true; runtime serving refuses flagged rows; the startup scan reports them without taking the safety route down.
- **Before:** enforcement covered cards only.
- **Correction:** SR-18.
- **Tests:** F07-AC17, AC18, AC22, AC23; F01-AC12.

### H27 — Withdrawal right after the initial check, and a cached retry after withdrawal
- **State:** FX47, FX48.
- **Expected:** a withdrawal before commit makes the commit's fresh read fail, so the reply is recomposed or falls back. A withdrawal after commit is caught by the re-read before delivery. A replay is withheld. The only remaining window is a withdrawal during the network write (D38).
- **Correction:** SR-09 G1, G2.
- **Tests:** F02-AC41, AC42; F07-AC19.

### H28 — Eligibility changes while the plan sheet is open
- **State:** FX49.
- **Expected:** S04 re-evaluates age, band, conditions, variant, exclusions, per-family exclusion, storage and tier; the refusal reason is `no_longer_fits`.
- **Before:** revision 2 re-checked only published status and the family exclusion.
- **Correction:** G3; F04-S04, A22.
- **Tests:** F04-AC29.

### H29 — A context record deleted during generation
- **State:** FX50.
- **Expected:** `FOR SHARE` finds no row, so the commit aborts and eligibility is re-run without the fact.
- **Correction:** G4.
- **Tests:** F02-AC43.

### H30 — Storage off → on
- **State:** FX51.
- **Expected:** session memory is discarded; the new stored conversation's context never contains session content; an in-flight storage-off message stays unstored.
- **Before:** revision 2 forbade copying session memory but not its influence on saved replies.
- **Correction:** SR-05 persistence boundary; F06-S03.
- **Tests:** F06-AC17, AC18.

### H31 — A check-in follow-up fails to save
- **State:** FX52.
- **Expected:** the required answer stays; the follow-up is shown as not saved and can be retried.
- **Before:** S06 and X04 contradicted each other.
- **Correction:** F04-S06, S07, X04, X07.
- **Tests:** F04-AC25.

### H32 — Several pending prompts, and what counts as ignored
- **State:** FX53.
- **Expected:** one displayed at a time; a pause after two displayed-and-ignored; no pause after two that expired without being shown.
- **Correction:** SR-15; D41.
- **Tests:** F04-AC32, AC33, AC16, AC38.

### H33 — A child turns 16
- **State:** FX54.
- **Expected:** out-of-cohort reply with the safety route intact; open occurrence cancelled; plan and goal read-only; one deletion offer; nothing deleted automatically.
- **Before:** not specified.
- **Correction:** F02-A26; F04-A18; F06-A14; D42.
- **Tests:** F02-AC55; F04-AC30; F06-AC19; F03-AC25.

### H34 — Adverse reports: duplicates and severity
- **State:** FX55.
- **Expected:** one report per family per card, because the report is emitted only when the family exclusion is created; severity S1 when the note hit the safety route; no automatic hold until D43.
- **Correction:** F04-A11; F07-S13, S15; D43.
- **Tests:** F04-AC10, AC37; F07-AC21.

### H35 — Aliases that are ordinary words
- **State:** FX56.
- **Expected:** "the bee costume" with the model naming Kit: no question. "Bee hit Kit" with the model naming Bee: one question.
- **Before:** an exact alias match alone asked the question, and substring behaviour was unspecified.
- **Correction:** SR-07 §5; F02-A02.
- **Tests:** F02-AC54.

### H36 — Logging on failure paths
- **State:** FX57.
- **Expected:** the canary is absent from logs, traces, metrics, error bodies and the queue file under validation errors, provider exceptions, discarded outputs and retries.
- **Correction:** SR-21.
- **Tests:** F02-AC37 to AC39; F03-AC18.

### H37 — A safety hit on a plan note or goal text
- **State:** FX58.
- **Expected:** the safety response; no plan, goal or draft; the text stays on the device.
- **Before:** the plan was "not created", but corrections were saved, with no stated rule for which applies when.
- **Correction:** SR-19.
- **Tests:** F04-AC34, AC35; F05-AC15.

### H38 — Incompatible cards that are both eligible
- **State:** FX37.
- **Expected:** code detects the incompatibility list; the top card alone in its own reviewed text passes a second call D.
- **Before:** FX29 could not exercise this guard, because FX05a and FX05b are never both eligible.
- **Correction:** FX05c, FX05d.
- **Tests:** fixture expectation in fixtures §6; F02-AC09 and AC10 apply.

### H39 — A rule hit on a message that would be rejected
- **State:** a rate-limited parent sends `ZZ-TEST-RISK`.
- **Expected:** the safety response, not 429.
- **Correction:** SR-17 A3; F03-A12.
- **Tests:** F03-AC28.

## 4. Final consistency pass

**Revision 6.** Run on the final files with `python3 tools/validate_package.py` from the package root (standard library only; it reads the package and executes no product code). Output, verbatim:

```
Parenting Companion package — structural validation
Root: <package root>
Counts: 265 steps and paths, 255 criteria, 10 accessibility checks, 49 decision entries, 41 conflicts, 17 open conflicts, 24 shared rules, 56 CR/DR items, 8 ordering guarantees, 13 reply-kind rows, 17 patches, 63 audit cases, 68 Revision 3 findings, 95 fixtures, 12 implementation requirements, 20 test scenarios

HARD CHECKS: all passed
  file tree; IDs unique; step, criterion, decision, conflict, rule, CR/DR, AX, patch, audit, finding,
  fixture, G and K references; ranges; links and anchors; status lines; stale wording; release-gate
  classification; failure columns; register rows and drift; Revision 4, 5 and 6 findings -> criteria,
  fixtures and blocking decisions; decisions §3b; SR-24 coverage; IR and TS references; scenarios
  marked Not executed

FOR HUMAN REVIEW (1; never affects the exit code):
  - Lines saying "approved" with no negation or condition (check none claims an approval): 9 items
      build-order.md:7: - **Contract first.** Each task begins with its part of the OpenAPI contract and schema, approved before code (TD §7). U
      build-order.md:58: | **Privacy and retention** | Storage on and off, both transitions, and in-flight cases executed (F06-AC01–AC05, AC17, A
      flows/F01.md:115: | F01-AC12 | X01, X02 | Given a production build, when the client bundle is checked, then `LANDING_EMERGENCY_LINE`, `SES
      flows/F02.md:306: | F02-AC71 | A09 | Given D37 is approved, when a correction preview is built, then call D still runs on it; and given ca
      flows/F07.md:38: | Return an approved version to draft | — | ✓ | ✓ |
      flows/F07.md:95: | List | Rows with state chips: Draft, In review, Approved, Published (serving), Withdrawn. A separate permanent chip: P
      flows/F07.md:183: | F07-AC06 | S07 | Given an approved version with no review date, when it is published, then the move is refused. |
      flows/F07.md:184: | F07-AC07 | S07 | Given version 2 published and version 3 approved, when version 3 is published, then in one transactio
      flows/README.md:251: - `[PRODUCT_COPY: KEY]`: a bundle entry with no clinical content, such as the which-child question. Approved by the prod

This validator executes no product code. Every criterion remains "specified" until a recorded run says otherwise.
```

Reviewed by hand after the script:
- Every "approved" line in the review list is a state name (F07), a condition ("Given D37 is approved"), or a release requirement. None claims an approval was given. §3b gives D46–D49 the status "Proposed, open".
- **Negative checks.** The validator was run on a copy with these faults injected: a scenario marked "Executed" with no run record; a scenario naming a missing requirement and a missing fixture; an empty §3b cell; an SR-24 setting removed from the parameter table; the withdrawn R5 wording about refusing the confirmation to the parent; a renamed Revision 6 criterion; and, separately, `verification.md` deleted. It reported every fault and exited 1 each time.
- Fixed during the pass: the F03 task mapping for the new startup criteria was unreachable and was moved; the fixtures status sentence had not been updated.

## 5. What the audit does not cover

- Execution of any criterion. Every status is "specified".
- Load and timing: every budget value comes from the first load test.
- Clinical adequacy of any response, trigger, resolution rule or contact.
- Model quality: extraction, ranking, verification and safety assessment need evaluation with a real model.
- Whether the chosen host supports durable local storage, and whether `EXECUTE` on advisory-lock functions is granted (T1).
- Accessibility conformance (D45).
