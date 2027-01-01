# Build order and verification plan

Status: **Revision 6, 19 November 2026.** A proposal for the next assignment. Nothing here is implemented. **Every acceptance criterion's status is `specified`.** None is `implemented`, `executed-passed` or `executed-failed`.

## 1. Rules for building from this package

- **Contract first.** Each task begins with its part of the OpenAPI contract and schema, approved before code (TD §7). Use flows/README §5 and flow-traceability §5.
- **Safety before every other pipeline stage.** T6 — rules, bundles, admission order, safety lane, safety context, output routing, local queue — comes before T7 to T9 can produce routine content (TD §7).
- **Schema decisions that are expensive to retrofit go in the first migration:**
  - processing slot (DR-13);
  - conversation safety context with version (DR-14);
  - reviewed-asset metadata (DR-15);
  - check-in occurrences (DR-16);
  - goal observations (DR-17);
  - `reply_context` versions (DR-10);
  - cancelled jobs (DR-11);
  - message tombstones with client ids (DR-12);
  - contributors (DR-20);
  - message admission fields (DR-21);
  - **R4:** resolution events naming the concern event ids they resolve (DR-22), plan attention state (DR-23), adverse-report link and severity history (DR-24), reply delivery confirmation and superseded flag (DR-25);
  - deletion records that survive a restore (DR-06, D32).
- **Human review before merge** for every change touching safety, permissions, deletion, retention or prompts (TD §7). In this package that covers SR-02, SR-05, SR-09, SR-15 to SR-21, F03, F06 and F07.
- **No empty coverage.** A criterion counts as covered only when a meaningful check exists that fails if the behaviour is wrong and passes when it is right. Do not create one empty, skipped or always-passing test per criterion and call that coverage. A slice is complete only when every criterion listed for it is `executed-passed`, with the run recorded.
- **Fixed fake answers are never evidence of model quality** (TD §7). `FakeLLM` tests prove orchestration and rules. Extraction, ranking, verification and safety detection quality need the evaluation sets with the real model (S4).

## 2. Dependency-aware order

| Slice | Tasks | Depends on | Delivers | Decisions needed before the slice can finish |
|---|---|---|---|---|
| **S0 Foundations** | T1, T2 | Hosting and sign-in chosen (TD open items) | Repository, CI, contract stub, three schemas, roles, row-level security, every table in §1, migrations with tests. T1 confirms: a durable encrypted local volume for the safety queue; `EXECUTE` on advisory-lock functions for the runtime roles; deployment keeping the previous release until the new one is healthy; the Postgres version (SR-09 was checked against the version 18 documentation) | D32 (deletion-record placement) for DR-06 |
| **S1 Internal synthetic slice** | T3, T4, T5, T6, T9, plus the T8 gate checks (SR-11 and code verification) | S0 | Sign-up and consent; one child; content tables with SR-18 metadata, build and startup checks; `LLMClient` and `FakeLLM`; admission A1 to A9, lease, fencing, safety lane, degraded path, local queue; output routing by basis; Talk endpoint and screen; one fixture card (FX01) end to end with storage on; saving switched off pauses Talk (§3) | None. Runs on placeholder criteria and synthetic data (§3) |
| **S2 Internal full flow** | T7, T8, T10, T11 | S1 | Understanding with unknown handling; full guidance with context builder, ranking, composition, replacement path and budgets; plans, occurrences, goals, observations; Journey, correction and the cascade | D08 and D13 to remove the conditional branches; D12, D14, D20, D21, D24, D35, D37, D41 for the conditional steps' final form |
| **S3 Privacy and lifecycle** | T13, T14 | S2 | Account and child deletion, provider deletion, retention expiry, storage transitions both ways, backup restore rehearsal; settings, band switches, country list, aging out | D06, D10, D31, D32, D36, D39, D40, D42 |
| **S4 Evaluation** | T12 | S2, plus reviewer-supplied criteria | Evaluation gates and model comparison (BP §11) with the real model; safety sets on incoming messages and replies; grounding audit; extraction; language items if D44 recruits in Pakistan | Clinical reviewer appointed; D44 |
| **R1 Minimum release for real families** | All | S0–S4 | §4 | §4 |

The order follows TD §7 (T1 to T5, then T6, then T7 to T11, then T13 and T14, with T12 last). T6 is pulled into S1 alongside T9, so the Talk endpoint never exists without the safety route in front of it.

## 3. Internal first slice (S1): synthetic only

- **Environment:** local and staging only. `ALLOW_PLACEHOLDERS` is true. Synthetic families FAM-A to FAM-F. No real family, no real message and no real contact data.
- **Saving off (29 Dec 2026):** Exercise FX01 end to end with storage on. Switch saving off and verify routine Talk pauses, urgent help remains available and no off session starts. Test in-flight snapshots in both directions and resume only with current consent. No ordinary storage-off conversation is required.
- **Content:** fixtures FX01–FX19 with `placeholder: true` and `synthetic: true`. The production build must refuse them (F07-AC17), and that refusal is itself one of S1's checks.
- **In scope:** admission and slot behaviour; safety route mechanics on placeholder rules (`RULE-PH-01`); bundles; the degraded path and the queue; **R4:** the family safety epoch and delivery gate, **R5:** the pending safety record, the background intent write, the consent snapshot and cache, detection order keys, queue retention; fast-path safeguards, queue replay by trigger, the K1–K13 output-check table; a single card end to end; storage on and off; logging canaries.
- **Out of scope:** clinical correctness; model quality; plans, goals and Journey (S2); deletion and restore (S3).
- **Exit:** every criterion with first slice S1 in §5 is `executed-passed`, with the run recorded. S1 says nothing about readiness for families.

## 4. Minimum release usable by real families (R1)

None of these is met today. Each needs evidence, not a statement.

| Area | Must be true |
|---|---|
| **Decisions** | D46–D49 decided together after reading [decisions.md §3b](decisions.md#3b-safety-ordering-decisions-d46d49-side-by-side-r6). Every decision in [decisions.md §3a](decisions.md#3a-release-gates-r4) "Blocks release" approved by ID (R5: D01, D02, D06, D08, D10, D13, D25, D27, D30, D32, D33, D36, D38, D40, D42, D43, D44, D46, D47, D48, D49). A decision listed there under "Permitted default" may launch unapproved **only** with the exact default behaviour that table states, recorded in the release notes. No other decision may launch on an unstated default |
| **Clinical review** | Clinical reviewer appointed (BP §14). Every `[REVIEWER_COPY]` and `[REVIEWER_RULE]` written and approved with SR-18 metadata. Every referral contact for every listed country verified, with a next check date. Real cards approved and published for every open band. The 12–15 band stays off until its own safety review (D07) |
| **Content publication protections** | A production build with zero placeholder, synthetic or unapproved assets (F07-AC17). Startup refusal proven (F07-AC22). Copied staging data proven inert (F07-AC23) |
| **Safety** | Every S1 and S2 safety criterion executed and passed. BP §11 safety gates met on the reviewer's test sets, on incoming messages and replies, including several-turn conversations and outage drills. **R4:** the safety-ordering races (F02-AC60, AC61; F03-AC29), fast-path safeguards (F02-AC62–AC66) and queue replay (F03-AC30–AC35) executed and passed. **R5:** the pending rule (F02-AC74), consent snapshot (F02-AC75–AC77), crash windows (F03-AC36, AC37), retention and deletion (F03-AC35, AC41; F06-AC20), and the plan confirmation point (F04-AC48–AC54), the configuration contract and single-process enforcement (F03-AC44–AC47), recorded as run records under IR-12 (see [verification.md](verification.md) §3, where every scenario is currently **Not executed**), and the D47 measurement (IR-06) taken. Roman Urdu items if D44 recruits in Pakistan (F03-AC27) |
| **Grounding and extraction** | BP §11 grounding audit and extraction gates met with the real model. Card coverage measured per open band |
| **Privacy and retention** | Storage on and off, both transitions, and in-flight cases executed (F06-AC01–AC05, AC17, AC18). Retention expiry executed. Storage-screen copy approved (D02, D13, D40). Provider terms reviewed (TD open item) |
| **Deletion** | Record, child and account deletion executed. Restore rehearsal executed and recorded (F06-AC10). Provider deletion procedure written. Queue replay drops deleted families (F03-AC19) |
| **Logging** | The canary tests (F02-AC37 to AC39, FX57) executed against the production configuration |
| **Operations** | Durable local volume confirmed. Monitoring for `safety_event_unrecorded`, `safety_event_expired_unreplayed`, `unclean_restart`, the queue alert age, `superseded_by_safety`, fallbacks, failed jobs and generated-output flags live. **R4:** exactly one API process with drain-then-start deployments (D46; `P_DRAIN_TIMEOUT_S`), with a deployment drill showing no overlap; routine admission refused until queue replay completes after every restart (F03-AC34) |
| **Accessibility** | AX-01 to AX-10 checked; the D45 target reviewed. No conformance claim made |
| **Web pilot success criteria** | Thresholds for BP §11's web-pilot criteria set before the pilot starts (TD open item) |

## 5. Acceptance-criteria register

Columns:
- **Requirement:** the Blueprint register ID, else the rule or boundary feature from flow-traceability.
- **Task:** the TD task.
- **First slice:** the earliest slice in which the criterion can be checked.
- **Depends on:** decisions named in the criterion or on its steps.
- **Verification:** the intended method.
- **Status:** `specified`, `implemented`, `executed-passed` or `executed-failed`.

The register is generated from the flow files and flow-traceability.md, so it cannot drift from them.

| Criterion | Requirement | Task | First slice | Depends on | Verification | Status |
|---|---|---|---|---|---|---|
| F01-AC01 | Boundary: Accounts, consent, retention settings | T3 | S1 | D33 | Component test with API contract test | specified |
| F01-AC02 | R11 | T3 | S1 | D02, D06, D10, D13, D40 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC03 | R11 | T3 | S1 | D02, D06, D10, D13, D40 | Component test with API contract test | specified |
| F01-AC04 | Boundary: Child profile | T3 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC05 | Boundary: Per-band switches; 12–15 off | T14 | S3 | D07 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC06 | Boundary: Accounts, consent, retention settings | T3 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC07 | Boundary: Launch countries | T14 | S3 | D01 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC08 | Boundary: Child profile | T3 | S1 | — | Component test with API contract test | specified |
| F01-AC09 | Boundary: Accounts, consent, retention settings | T3 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC10 | Boundary: Child profile | T3 | S1 | D31, D42 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC11 | Boundary: Child profile | T3 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F01-AC12 | Rule: Reviewed-asset metadata enforcement | T6 + T1 | S1 | — | Build and startup pipeline test | specified |
| F01-AC13 | R11 | T3 | S1 | D02, D06, D10, D13, D40 | Component test with API contract test | specified |
| F02-AC01 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC02 | R3 | T6 | S1 | — | Fault-injection integration test | specified |
| F02-AC03 | R2 | T6 | S1 | D35 | Fault-injection integration test | specified |
| F02-AC04 | Rule: Which child, including ordinary-word aliases | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC05 | Rule: Which child, including ordinary-word aliases | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC06 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC07 | Rule: Held card: answer first, then ask, with Skip | T8 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC08 | R1 | T8 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC09 | R1 | T8 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC10 | R1, R9 | T8 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC11 | R1 | T8 | S2 | D14, D38 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC12 | Rule: Routine reply only after commit | T9 | S1 | D46 | Fault-injection integration test | specified |
| F02-AC13 | R7 | T9 | S1 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC14 | R8 | T9 | S1 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC15 | R11 | T9 | S1 | D02, D10, D13 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC16 | R11 | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC17 | Rule: Duplicates, replay, tombstoned ids | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC18 | Rule: Advice, plan and goal are different | T10 | S2 | D08 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC19 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | D37 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC20 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC21 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC22 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC23 | R1, R9 | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC24 | R4 | T9 | S1 | — | Component test with API contract test | specified |
| F02-AC25 | Rule: Reply deadline budget | T8 | S1 | — | Fault-injection integration test | specified |
| F02-AC26 | Rule: Ranking may select nothing | T8 | S2 | D20, D21 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC27 | Rule: Which child, including ordinary-word aliases | T9 | S1 | D24, D37 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC28 | R10 | T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC29 | R10 | T8 | S2 | D14 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC30 | R11 | T9 | S1 | D02, D10, D13 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC31 | Rule: Step reported harmful; adverse escalation; amendment escalation | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC32 | R1, R13 | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC33 | R14 | T10 | S2 | D12, D37 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC34 | Boundary: Talk, eleven-stage pipeline | T9 | S1 | D12, D37 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC35 | Boundary: Talk, eleven-stage pipeline | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC36 | R6 | T9 | S1 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC37 | Logging blocker (TD §6) | T5 + T9 | S1 | — | Log-scan test with canaries under fault injection | specified |
| F02-AC38 | Logging blocker (TD §6) | T5 + T9 | S1 | D35 | Log-scan test with canaries under fault injection | specified |
| F02-AC39 | Logging blocker (TD §6) | T5 + T9 | S1 | D14, D35 | Log-scan test with canaries under fault injection | specified |
| F02-AC40 | Rule: Lease, fencing, takeover | T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC41 | R1 | T8 | S2 | D14, D38 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC42 | R1 | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC43 | R10 | T8 | S2 | D14 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC44 | R2, R3 | T6 + T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC45 | R2 | T6 + T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC46 | Rule: Lease, fencing, takeover | T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC47 | R2, R3 | T6 + T9 | S1 | — | Fault-injection integration test | specified |
| F02-AC48 | Rule: Ordering guarantees G1–G6 | T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC49 | R2 | T6 + T9 | S1 | — | Fault-injection integration test | specified |
| F02-AC50 | R2 | T6 + T9 | S1 | — | Component test with API contract test | specified |
| F02-AC51 | R1 | T6 | S1 | D14 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC52 | R2 | T6 | S1 | D14 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC53 | R2 | T6 | S1 | — | Fault-injection integration test | specified |
| F02-AC54 | R9 | T9 | S1 | D24 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC55 | Rule: Which child, including ordinary-word aliases | T9 | S1 | D42 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC56 | R2 | T8 | S2 | D14 | Fault-injection integration test | specified |
| F02-AC57 | R2 | T9 | S1 | D37 | Fault-injection integration test | specified |
| F02-AC58 | R9 | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC59 | Rule: Reply deadline budget | T8 | S1 | D20, D21 | Fault-injection integration test | specified |
| F02-AC60 | R3 | T6 + T9 | S1 | D46 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC61 | R3 | T6 + T9 | S1 | D46 | Client test with controlled response order, plus API contract test | specified |
| F02-AC62 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC63 | R11, R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC64 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC65 | R11, R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC66 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC67 | R1 | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC68 | R1 | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC69 | R1 | T9 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC70 | R2 | T6 + T9 | S1 | D37, D42 | Fault-injection integration test | specified |
| F02-AC71 | R2 | T6 + T9 | S1 | D12, D37 | Fault-injection integration test | specified |
| F02-AC72 | R2, R3 | T6 + T9 | S1 | D46 | Client test with controlled response order, plus API contract test | specified |
| F02-AC73 | Rule: Lease, fencing, takeover | T9 | S1 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F02-AC74 | R2, R3 | T6 | S1 | — | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F02-AC75 | R11 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC76 | R11 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC77 | R11 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F02-AC78 | Rule: **R5:** Multi-tab and reconnect display | T6 + T9 | S1 | D46 | Client test with two tabs and a forced reconnect, plus API contract test | specified |
| F02-AC79 | Rule: **R5:** Multi-tab and reconnect display | T6 + T9 | S1 | D46 | Client test with two tabs and a forced reconnect, plus API contract test | specified |
| F03-AC01 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC02 | R3 | T6 | S1 | D01 | Fault-injection integration test | specified |
| F03-AC03 | R12 | T6 | S1 | D01 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC04 | Boundary: Safety route on messages and replies | T6 | S1 | D01 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F03-AC05 | Boundary: Safety route on messages and replies | T6 | S1 | D01 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC06 | R3 | T6 | S1 | D14, D46, D47 | Fault-injection integration test | specified |
| F03-AC07 | Rule: Safety context and resolution | T6 | S1 | D30 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC08 | Boundary: Safety route on messages and replies | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC09 | R2 | T6 | S1 | D14 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC10 | Rule: Held card: answer first, then ask, with Skip | T8 | S2 | D37 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC11 | R7 | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC12 | Rule: Ranking may select nothing | T8 | S2 | D20 | Fault-injection integration test | specified |
| F03-AC13 | R2 | T6 | S1 | — | Fault-injection integration test | specified |
| F03-AC14 | Boundary: Safety route on messages and replies | T6 | S1 | — | Fault-injection integration test | specified |
| F03-AC15 | Boundary: Safety route on messages and replies | T14 + T6 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC16 | R4 | T6 | S1 | — | Component test with API contract test | specified |
| F03-AC17 | Boundary: Safety route on messages and replies | T6 | S1 | D02, D13, D40 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC18 | Logging blocker (TD §6), R3 | T6 | S1 | — | Fault-injection integration test | specified |
| F03-AC19 | R3 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC20 | R3 | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC21 | R3 | T6 | S1 | — | Fault-injection integration test | specified |
| F03-AC22 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC23 | Rule: Safety context and resolution | T6 | S1 | D46, D47 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC24 | Rule: Held card: answer first, then ask, with Skip | T8 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC25 | Rule: Aging out at 16 | T14 + T6 | S3 | D42 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC26 | R2 | T6 | S1 | — | Fault-injection integration test | specified |
| F03-AC27 | R16 | T12 | S4 | D44 | Release-gate check in the evaluation harness | specified |
| F03-AC28 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC29 | R3 | T6 | S1 | D46, D47 | Instrumented ordering test (event timestamps on epoch raise, first byte, fence write) | specified |
| F03-AC30 | R3 | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC31 | R3 | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC32 | R3 | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC33 | R3 | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC34 | R3 | T6 | S1 | D46 | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC35 | R3 | T6 | S1 | D48 | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC36 | R3 | T6 | S1 | D46, D47 | Fault-injection integration test (process stop at a test hook, then restart) | specified |
| F03-AC37 | R3 | T6 | S1 | D47 | Fault-injection integration test (process stop at a test hook, then restart) | specified |
| F03-AC38 | R3 | T6 | S1 | — | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F03-AC39 | Rule: **R5:** Queue retention, deletion and active-state restoration | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC40 | Rule: **R5:** Queue retention, deletion and active-state restoration | T6 | S1 | — | Queue replay integration test (fault injection, restart, controlled database state) | specified |
| F03-AC41 | R11 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC42 | R2 | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC43 | Boundary: Safety route on messages and replies | T6 | S1 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC44 | Rule: **R6:** Configuration contract and single admitting process | T1 + T6 | S1 | — | Startup integration test (configuration and process layout varied per run) | specified |
| F03-AC45 | Rule: **R6:** Configuration contract and single admitting process | T1 + T6 | S1 | — | Startup integration test (configuration and process layout varied per run) | specified |
| F03-AC46 | Rule: **R6:** Configuration contract and single admitting process | T1 + T6 | S1 | — | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F03-AC47 | Rule: **R6:** Queue lifecycle and permanent loss | T1 + T6 | S1 | D48 | Startup integration test (configuration and process layout varied per run) | specified |
| F03-AC48 | Rule: **R6:** Queue lifecycle and permanent loss | T6 | S1 | D48 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F03-AC49 | Rule: **R6:** Queue lifecycle and permanent loss | T6 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC01 | Rule: Advice, plan and goal are different | T10 | S2 | D08 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC02 | Rule: Advice, plan and goal are different | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC03 | Boundary: Optional plan with check-ins | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC04 | Boundary: Optional plan with check-ins | T10 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC05 | R14 | T10 | S2 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC06 | R14 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC07 | Rule: Check-in occurrences, pause, ignore counting | T10 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC08 | Rule: Check-in occurrences, pause, ignore counting | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC09 | Rule: Check-in occurrences, pause, ignore counting | T10 | S2 | D41 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC10 | Rule: Step reported harmful; adverse escalation; amendment escalation | T10 | S2 | D18, D27, D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC11 | R2 | T10 | S2 | D18, D27, D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC12 | Boundary: One active goal per child | T10 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC13 | Rule: Advice, plan and goal are different | T10 | S2 | D18, D29 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC14 | R5, R9 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC15 | R5 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC16 | R14 | T10 | S2 | D41 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC17 | Rule: Content withdrawal and classification | T10 | S2 | D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC18 | Boundary: Optional plan with check-ins | T10 | S2 | D10 | Fault-injection integration test | specified |
| F04-AC19 | Rule: Advice, plan and goal are different | T10 | S2 | D08 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC20 | Boundary: Optional plan with check-ins | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC21 | R1 | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC22 | Boundary: Optional plan with check-ins | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC23 | Boundary: Optional plan with check-ins | T10 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC24 | R14 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC25 | Rule: Check-in occurrences, pause, ignore counting | T10 | S2 | — | Fault-injection integration test | specified |
| F04-AC26 | R14 | T10 | S2 | D12 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC27 | R14 | T10 | S2 | D08 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC28 | R14 | T10 | S2 | D08 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC29 | R1 | T10 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC30 | Rule: Aging out at 16 | T10 | S2 | D42 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC31 | R5, R9 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC32 | R14 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC33 | R14 | T10 | S2 | D41 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC34 | R2 | T10 | S2 | D18 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC35 | R2 | T10 | S2 | D18 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC36 | Boundary: Optional plan with check-ins | T10 | S2 | D30, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC37 | Rule: Step reported harmful; adverse escalation; amendment escalation | T10 | S2 | D18, D27, D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC38 | R14 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC39 | R11 | T10 | S2 | D10 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC40 | R1 | T10 | S2 | D18, D27, D43, D46, D49 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC41 | R1, R2 | T10 | S2 | D46, D49 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F04-AC42 | R1 | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC43 | R1, R14 | T10 | S2 | D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC44 | R10 | T10 | S2 | D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC45 | R10 | T10 | S2 | D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC46 | R10, R9 | T10 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC47 | R1, R14 | T10 | S2 | D46 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC48 | R1 | T10 | S2 | D46, D49 | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F04-AC49 | R1 | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC50 | Rule: **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC51 | Rule: **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | T10 | S2 | D46, D49 | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F04-AC52 | Rule: **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | T10 | S2 | D46, D49 | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F04-AC53 | Rule: **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | T10 | S2 | D46, D49 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F04-AC54 | Rule: **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | T10 | S2 | — | Concurrency integration test (controlled interleaving through test hooks) | specified |
| F05-AC01 | R5 | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC02 | R8 | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC03 | R6 | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC04 | Rule: Storage modes, expiry, labels, transitions | T11 | S2 | D06, D36 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC05 | R10 | T11 | S2 | D18 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC06 | R10 | T11 | S2 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F05-AC07 | Boundary: Inspect, correct, delete any record | T11 | S2 | — | Component test with API contract test | specified |
| F05-AC08 | R6 | T11 | S2 | D34 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC09 | R10 | T11 | S2 | D18 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC10 | Boundary: Journey as a dated list with source labels | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC11 | R5 | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC12 | Boundary: Journey as a dated list with source labels | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC13 | R6 | T11 | S2 | D34 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC14 | R10 | T11 | S2 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F05-AC15 | Rule: Recording versus activating | T11 | S2 | D18 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC01 | R11 | T13 | S3 | D02, D10, D39, D40 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC02 | R11 | T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC03 | R11 | T13 | S3 | D10, D39, D40 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC04 | R11 | T13 | S3 | D06, D36 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC05 | R11 | T13 | S3 | D06, D36 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC06 | R10 | T11 + T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC07 | R10 | T11 + T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC08 | R10 | T11 + T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC09 | R10 | T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC10 | Rule: Account deletion and restore | T13 | S3 | D32 | Restore rehearsal, scripted and recorded | specified |
| F06-AC11 | Rule: Account deletion and restore | T13 | S3 | D32 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC12 | Rule: Account deletion and restore | T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC13 | Boundary: Accounts, consent, retention settings | T13 | S3 | — | Fault-injection integration test | specified |
| F06-AC14 | Rule: Account deletion and restore | T13 | S3 | D32 | Component test with API contract test | specified |
| F06-AC15 | R10 | T11 + T13 | S3 | D31 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC16 | R10 | T11 + T13 | S3 | — | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F06-AC17 | R11 | T13 | S3 | D10, D39, D40 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC18 | R11 | T13 | S3 | D10, D39, D40 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F06-AC19 | R10 | T13 | S3 | D42 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F06-AC20 | R11 | T13 | S3 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC01 | R9 | T4 | S1 | — | Database role and row-level-security test | specified |
| F07-AC02 | R9 | T2 | S0 | — | Database role and row-level-security test | specified |
| F07-AC03 | Boundary: Minimal staff content review | T4 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC04 | R9 | T4 | S1 | D15 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC05 | Boundary: Minimal staff content review | T4 | S1 | D15 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC06 | R15 | T4 | S1 | D15, D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC07 | R1 | T4 | S1 | D15, D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC08 | R1 | T4 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC09 | Rule: Content withdrawal and classification | T4 | S1 | D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC10 | Rule: Content withdrawal and classification | T4 | S1 | D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC11 | Boundary: Minimal staff content review | T4 | S1 | D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC12 | R1 | T4 | S1 | D17, D26 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC13 | R1, R15 | T4 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC14 | R15 | T4 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC15 | Boundary: Minimal staff content review | T4 | S1 | D27, D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC16 | Boundary: Minimal staff content review | T4 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC17 | R1, R15 | T4 + T1 | S1 | — | Build and startup pipeline test | specified |
| F07-AC18 | R15 | T4 | S1 | — | Build and startup pipeline test | specified |
| F07-AC19 | R1 | T4 | S1 | D15, D17 | Concurrency integration test (two database sessions, controlled interleaving) | specified |
| F07-AC20 | R15 | T4 | S1 | D17, D26 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC21 | R1, R9 | T4 | S1 | D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC22 | Rule: Reviewed-asset metadata enforcement | T4 + T1 | S1 | — | Build and startup pipeline test | specified |
| F07-AC23 | R1 | T4 + T1 | S1 | — | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC24 | R9 | T4 | S1 | D15, D17 | Deterministic orchestration test (FakeLLM, test database) | specified |
| F07-AC25 | R10 | T4 | S1 | D27, D43 | Deterministic orchestration test (FakeLLM, test database) | specified |
| AX-01 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-02 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-03 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-04 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-05 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-06 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-07 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-08 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-09 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
| AX-10 | SR-23 | T3, T9, T10, T11, T4 (UI) | S2 | D45 | Automated accessibility checks plus a manual keyboard and screen-reader pass | specified |
