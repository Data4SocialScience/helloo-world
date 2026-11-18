# Parenting Companion — First-release flow specifications

**Revision 6, 19 November 2026.** A focused revision: D46–D49 presented together, D47 write timing compared, the queue lifecycle and every permanent loss specified, D49 outcomes corrected, a configuration contract (SR-24), and verification split into document checks, implementation requirements and unexecuted test scenarios. IDs are preserved; new ones are appended. **D46–D49 remain proposed and open; release stays blocked.**

| | Status |
|---|---|
| Flow coverage | **Drafted** for all seven flows |
| Cross-file consistency | **Checked** by script: `python3 tools/validate_package.py` |
| Decisions | **Pending.** None is approved by ID |
| Tests | **Specified**, as acceptance criteria |
| Behaviour verified by execution | **None** |

This package does not claim the product, its safety route or its content is ready for families. Like Revision 4, this revision authorises specification corrections only; it grants no product, clinical or legal approval.

This is the **root README** (review guide). [flows/README.md](flows/README.md) is a different file: the shared rules, terminology, parameters and contract requirements.

## 1. Sources and authority

| Source | File | Marker |
|---|---|---|
| Blueprint (BP) | `00600b12-Parenting_Companion_Blueprint_v2.md` | "draft v2.1, 16 November 2026" |
| Technical Design (TD) | `b4f0c540-Parenting_Companion_Technical_Design_first_release__web_pilot.md` | 16 Nov 2026, with "Corrections from the flow review" |
| Decision sheet (DS) | `e8df8a11-decisions.md` | Draft, 16 November 2026 |
| Revision 4 request | Message of 18 November 2026 | Findings 1–8 and four extra items |
| Revision 5 request | Message of 19 November 2026, with its attached list of issues | Issues 1–5 and two smaller fixes |
| Revision 6 request | Message of 19 November 2026 | Items 1–6; states that it is not approval of D46–D49 |
| Database behaviour | Postgres 18 official documentation | Checked 17 November 2026 for SR-09 |

- **Revision 6 input.** No files were attached; Revision 6 starts from the Revision 5 package delivered earlier the same day.
- **Revision 5 input.** Only the list of issues was attached. Revision 5 starts from this session's Revision 4 files, the package delivered on 18 November.
- **Substitution recorded (Revision 4).** The Revision 4 request said the Revision 3 package, Blueprint and Technical Design were attached. No files arrived with it. With the founder's agreement ("Use what you have"), this revision starts from this session's own Revision 3 files and the Blueprint and TD copies named above. If the attached copies differ from these, the differences were not seen.
- **No founder approval was supplied.** "Continue", "complete" and the revision request were not treated as approvals.
- Authority order: founder decisions by ID (none), then the Blueprint, then the Technical Design. Conflicts are in decisions.md §6. Proposed source changes are section-specific patches P01–P17 in decisions.md §8. No source was edited.

## 2. Folder structure

Unzip and keep this tree. Two files are called `README.md`; they are different files, and flattening the folders loses one of them.

```
parenting-flows/
├── README.md               this review guide
├── decisions.md            decisions with approval wording, release gates (§3a), conflicts, patches
├── flow-audit.md           Revision 6 (§0b), 5 (§0a), 4 (§0) and 3 (§1) dispositions; cases H01–H63
├── flow-fixtures.md        synthetic fixtures FX01–FX91 with expected results
├── flow-traceability.md    requirement → step → criterion; gaps by TD task
├── build-order.md          slices, real-family release checklist, per-criterion register
├── verification.md         document checks, implementation requirements IR-01–IR-12, test scenarios TS-01–TS-20 (none executed)
├── flows/
│   ├── README.md           shared rules SR-01–SR-23, guarantees G1–G8, reply kinds K1–K13, CR/DR, AX
│   ├── F01.md              onboarding
│   ├── F02.md              conversation (Talk)
│   ├── F03.md              safety and failure
│   ├── F04.md              plans, check-ins and goals
│   ├── F05.md              Journey
│   ├── F06.md              privacy and deletion
│   └── F07.md              staff content review
└── tools/
    ├── validate_package.py   structural validation (exit 1 on a hard failure)
    └── generate_register.py  regenerates or checks the build-order register
```

## 3. Reading order

| # | File | What to read |
|---|---|---|
| 1 | [decisions.md §3b](decisions.md#3b-safety-ordering-decisions-d46d49-side-by-side-r6), then [flow-audit.md](flow-audit.md) §0b, §0a, §0 | D46–D49 side by side; then each Revision 6, 5 and 4 change: verification, change, criteria, fixtures |
| 2 | [decisions.md](decisions.md) §3a | Which decisions block release and which have a permitted default |
| 3 | [flows/README.md](flows/README.md) | SR-09 (lock order, G1–G8), SR-17 §6–§8 (the ordered safety procedure with the pending rule and crash table, persistence with the consent snapshot, single process), SR-20 §5 (reply kinds K1–K13) |
| 4 | [flows/F03.md](flows/F03.md), [flows/F02.md](flows/F02.md), [flows/F04.md](flows/F04.md) | Safety route and queue replay; conversation; plans |
| 5 | [flows/F01.md](flows/F01.md), [flows/F05.md](flows/F05.md), [flows/F06.md](flows/F06.md), [flows/F07.md](flows/F07.md) | Onboarding; Journey; privacy and deletion; staff review |
| 6 | [build-order.md](build-order.md), [verification.md](verification.md) | Slices, the minimum real-family release, the register; what is checked, required and still to be tested |
| 7 | [flow-fixtures.md](flow-fixtures.md) | Fixtures, including FX60–FX74 (Revision 4) and FX75–FX86 (Revision 5) |
| 8 | [flow-traceability.md](flow-traceability.md) | Requirement and rule coverage |

Size (counted by the validator): 7 flows; 265 numbered steps and paths; 255 acceptance criteria plus 10 accessibility checks; 24 shared rules; 8 ordering guarantees; 13 reply-kind rows; 56 contract and data items; 49 decision entries (21 block release, 17 have a permitted default, 5 documented in the sources, 6 closed); 41 conflicts (17 open); 17 proposed source patches; 63 adversarial cases; 95 fixtures; 12 implementation requirements; 20 test scenarios, none executed.

## 4. Revision 6 changes

| Request | Change | Where |
|---|---|---|
| 1 D46–D49 together | One table: exact guarantee, remaining failure window, affected data, alternatives, recommendation, required reviewers, status. All four proposed and open | decisions §3b |
| 2 D47 write timing | Options A (background write, current), B (local write-ahead of minimal metadata), C (database write-ahead), D (client receipt) compared on latency, durability and R3. B and C would need R3 amended. The `unclean_restart` alert is a signal that recovers nothing | decisions §3b; SR-17 §6; F03-X17; IR-06 |
| 3 D48 lifecycle | One table for detection, restart, replay, alert age, maximum age, deletion, deletion-record expiry, prolonged outage, corrupt entries, write failure and volume loss, with every permanent loss marked. A lost volume now stops the start until the loss is recorded (X19) | F03 §8.2; F03-AC47–AC49 |
| 4 D49 outcomes | "Not saved", "saved with check-ins on hold" and "saved" defined. A plan committed and then put on hold returns A30, "Saved. Check-ins for this step are paused for now." — Revision 5's "not saved" message for such a plan is withdrawn. Seven interleavings with outcomes | F04 §5.1, A30; F04-AC48, AC50–AC54 |
| 5 Configuration | SR-24: types, proposed bounds, relations and owners; any missing or invalid setting stops the start with no fallback. Single process enforced by deployment, a volume lock and a database session lock, each with its residual window | SR-24; F03-X20; F03-AC44–AC46 |
| 6 Verification | Document checks, implementation requirements and behavioural scenarios separated. Twenty scenarios, all **Not executed** | verification.md |

Revision 5 and 4 changes are recorded in [flow-audit.md §0a and §0](flow-audit.md#0a-disposition-of-the-revision-5-issues).

## 5. Decisions still required

Exact wording is in [decisions.md §3](decisions.md#3-decisions-required-with-exact-wording-to-approve); release classification is in [§3a](decisions.md#3a-release-gates-r4).

**Block release to real families until approved by ID:** D01, D02, D06, D08, D10, D13, D25 (through D40), D27, D30, D32, D33, D36, D38, D40, D42, D43, D44, D46, **D47, D48, D49 (new in R5)**.

**May launch unapproved only with the exact default stated in §3a:** D12, D14, D15, D17, D18, D20, D21, D24, D26, D29, D31, D34, D35, D37, D39, D41, D45.

The ones that most change implementation:
- **D47:** "Approve D47: the pilot accepts that a safety event can be lost if the API process stops after the safety response was written and before its queue entry was flushed to disk; the loss is not individually detectable, an unclean restart is alerted, and the safety response is never delayed to close this window."
- **D48:** "Approve D48: local safety-queue entries are kept no longer than P_SAFETY_QUEUE_MAX_AGE, set no longer than the deletion period in the deletion policy; an entry that reaches it unreplayed is destroyed, counted and alerted; deletion records are kept at least that long."
- **D49 (corrected in R6):** "Approve D49: a plan is checked against in-memory safety state at its confirmation point. If an urgent or emergency detection happens after that point, the plan is still saved, its check-ins are put on hold in the same request, and the parent is told it was saved with check-ins paused; reconciliation keeps it on hold, and no check-in from it is shown while the tier is held."
- **D46:** "Approve D46: the pilot runs exactly one API process admitting messages and one worker process, enforced by the deployment, a lock on the queue volume and a database session lock (SR-24 §2); deployments drain the old process before the new one admits messages, accepting a gap of up to P_DRAIN_TIMEOUT_S in which clients show the bundled safety lines; running more than one API process needs a new decision."
- **D08:** "Approve D08: a parent may accept a suggested step as a plan, with or without one check-in, without creating a goal."
- **D13:** "Approve D13: with storage off, the only conversation memory is an in-memory session memory that is never written to the database and ends after 30 minutes without activity."
- **D37 (narrowed in R4):** the proposed exemption covers acknowledgement and clarify templates, reviewed questions, the reviewed general response and the fixed notices. It never covers correction previews or any text containing the parent's words. Until approved, all of these pass call D.
- **D43:** severity thresholds and review times for adverse reports, now including escalation by amendment.
- **D40:** the safety-state lifetime.

## 6. Remaining blockers

**Implementation (contract and schema):**
- D08, D13, D46, D47, D48 and D49 to remove conditional branches.
- D32, for where deletion records live.
- T1 confirmations: a durable, encrypted local volume for the safety queue; advisory-lock `EXECUTE` for the runtime roles; a host that supports one API process with drain-then-start deployments; the Postgres version.

**Release to real families:** see [build-order.md §4](build-order.md#4-minimum-release-usable-by-real-families-r1). In short: a clinical reviewer appointed and every reviewer slot written and signed off; verified contacts per country; real cards per open band; BP §11 evaluation gates passed with the real model; every §3a blocking decision decided by ID; the safety-ordering, replay and deployment drills run; the restore rehearsal recorded; canary logging checks passed; the accessibility review done; web-pilot thresholds set.

## 7. Document checks, implementation requirements and behavioural tests

This is a **specification-only package**. [verification.md](verification.md) keeps the three apart:

| Kind | Revision 6 state | Evidence |
|---|---|---|
| **Specified** | Every change in §4, with acceptance criteria and fixtures | The flow files |
| **Document checks** | Run: file tree; unique IDs; every reference including IR and TS; links and anchors; status lines; stale wording; §3a and §3b; SR-24 settings in the parameter table; register rows and drift; each finding linked to existing criteria; every scenario marked Not executed. 0 hard failures. Negative checks: run on altered copies, each failure caught | `tools/validate_package.py`; [flow-audit.md §4](flow-audit.md#4-final-consistency-pass) |
| **Documentation-checked** | Postgres 18 statements in SR-09 and SR-24 §2 | Official documentation |
| **Implementation requirements** | IR-01 to IR-12 written; none implemented | verification.md §2 |
| **Behavioural tests** | TS-01 to TS-20 written; **none executed**. No code, test, simulation or database run exists | verification.md §3 |

**Limitations:**
- The validator checks structure, not truth. It cannot tell whether a guarantee is correct, only that what it names exists.
- CR-28 depends on the client. A tab or device that has received no response, broadcast or reconnect since a detection can still show an older routine reply as current. This applies to ordinary clients. No minimum client version check is specified.
- The D47 window is real and its length is unmeasured (IR-06, TS-20). The pending wait, queue ages, deletion period and singleton check interval have no values; SR-24 refuses to start without them.
- The single-process layers leave a short window if the database lock connection dies silently (SR-24 §2).
- The consent cache relies on all storage switches passing through the one API process (D46). A change made directly in the database would not be seen; none is specified.
- The family epoch and pending records are lost on restart. Flushed events are replayed before routine admission (F03-X16), which depends on a durable local volume (T1); events never flushed are the D47 window.
- The register's task and verification-method columns come from keyword rules in `tools/generate_register.py`. Review them; they are a plan, not evidence.
- The project's copy of `flow-fixtures.md` is older than this package. Replace it with this version.
- `tools/validate_package.py` exempts flow-audit §0a and §0 from the stale-wording check, because those dispositions quote the wording they correct.

## 8. Recommended next task

1. Read decisions §3b and decide D46, D47, D48 and D49 together, by ID, with the reviewers named there; take the IR-06 measurement first if you want evidence for D47. Then D08 and D13.
2. Then commission S0 (T1, T2) from [build-order.md](build-order.md). Its first migration should include the slot, safety context, metadata, occurrences, observations, versions, tombstones, and the R4 and R5 fields DR-22 to DR-26.
3. In parallel, appoint the clinical reviewer, who gates every reviewer slot, D37 and D43, and any use by real families.
