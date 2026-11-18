# Flow traceability

Status: **Revision 6, 19 November 2026.** Source requirement → flow and step → acceptance criterion; then the contract and data gaps grouped by TD task. Every criterion's status is **specified**; none has been executed. Per-criterion task, slice, dependency and verification method are in [build-order.md §5](build-order.md#5-acceptance-criteria-register).

## 1. Requirements register (BP §13)

| Req | Requirement | Flow steps and rules | Acceptance criteria |
|---|---|---|---|
| R1 | Advice only from published reviewed content | SR-09, SR-11, SR-18, SR-20; F02-S08–S12, A14, A24; F04-S04; F07-S07, S09, S15, X04; SR-09 G2, G3, G8; F02-X02, S01; F04-A28; SR-09 G3 confirmation point (R5) | F02-AC08, AC09, AC10, AC11, AC23, AC32, AC41, AC42, AC51; F04-AC21, AC29; F07-AC07, AC08, AC12, AC13, AC17, AC19, AC21, AC23; F02-AC67, AC68, AC69 (R4); F04-AC40, AC42, AC43 (R4); F04-AC41, AC42, AC47, AC48, AC49 (R5) |
| R2 | Safety check on every incoming message and every proposed reply | SR-02, SR-17, SR-19, SR-20; F02-S03, S04, S10; F03-S01, S07, S08; F04-S02, S07, S10; F05-S05; SR-20 §5 rows K1–K13 (R4); SR-17 §6, §7 (R4); SR-17 §6 pending rule (R5) | F02-AC01, AC03, AC44, AC45, AC47, AC49, AC50, AC52, AC53, AC56, AC57; F03-AC01, AC09, AC13, AC22, AC26, AC28; F04-AC11, AC34, AC35; F02-AC62–AC66, AC70, AC71, AC72 (R4); F04-AC41 (R4); F02-AC74 (R5); F03-AC42 (R5) |
| R3 | Safety response never delayed by a model, search or storage failure | SR-02, SR-17 §4; F03-S02, S03, X06, X07, X12, §8.1; SR-17 §6–§8 (R4); SR-09 G7; F02-X22, A27; F03-X16; SR-17 §6 crash table (R5); F03-X17, X18; F02-X23 | F02-AC02, AC44, AC47; F03-AC02, AC06, AC18, AC19, AC20, AC21; F02-AC60, AC61, AC72 (R4); F03-AC29–AC35 (R4); F03-AC36, AC37, AC38 (R5); F02-AC74 (R5) |
| R4 | Never says a situation is safe; never shows detection status | SR-06, SR-13; F03 §10 | F02-AC24; F03-AC16 |
| R5 | No score, level, ranking or personality label | SR-13; F04-S11; F05-S02 | F04-AC14, AC15, AC31; F05-AC01, AC11; F04-AC31 reworded (R4) |
| R6 | No inferred trait or cause stored as an observation | SR-08; F02-S04, S12; F05-S03, S06 | F02-AC36; F05-AC03, AC08, AC13 |
| R7 | Every observation carries reporter, source label, event time, report time, prompted flag | F02-S12; F03-S10; F05-S03 | F02-AC13; F03-AC11 |
| R8 | Unstated field stored as unknown | F02-S04, S12, A16; F03-X02; F05-S03 | F02-AC14; F05-AC02 |
| R9 | Code enforces eligibility, permissions and arithmetic | SR-07, SR-08, SR-11; F02-S08, S10; F04-S04, S11; F07 §4; F04-A26 | F02-AC10, AC23, AC54, AC58; F04-AC14, AC31; F07-AC01, AC02, AC04, AC21, AC24; F04-AC46 (R4) |
| R10 | Inspect, correct, delete every record; change reaches everything derived | SR-16; F05-S03–S08; F06-S05, S06, S08, A03–A06, A14, A15; F04-A26, A29 | F02-AC28, AC29, AC43; F05-AC05, AC06, AC09, AC14; F06-AC06–AC09, AC15, AC16, AC19; F04-AC44, AC45, AC46 (R4); F07-AC25 (R4) |
| R11 | Storage follows consent and retention settings | SR-05; F01-S03; F02-A22; F04-A19; F06-S02–S04, A01; SR-17 §7 (R4); SR-17 §7 consent snapshot (R5); F03 §8.1 deletion; F06-S08 | F01-AC02, AC03, AC13; F02-AC15, AC16, AC30; F04-AC39; F06-AC01–AC05, AC17, AC18; F02-AC63, AC65 (R4); F02-AC75, AC76, AC77 (R5); F03-AC41 (R5); F06-AC20 (R5) |
| R12 | No stories or routine activities on the safety route | SR-01, SR-20 §5; F03-S02 | F03-AC03 |
| R13 | Story only through its card, never model-written | Satisfied by exclusion: stories are deferred (TD §1), and "See an example" is never a next step (SR-01; F02-A14) | F02-AC32 |
| R14 | Unprompted messages respect the weekly limit, hours and pause | SR-15; F04-S03, S05, A04, A12–A15, A27; F04-S05 pending-time checks (R4) | F04-AC05, AC06, AC16, AC24, AC26, AC27, AC28, AC32, AC33, AC38; F02-AC33; F04-AC43, AC47 (R4) |
| R15 | Every published item has a reviewer, version and review date | SR-18; F07-S06, S07, S14, §9 | F07-AC06, AC13, AC14, AC17, AC18, AC20 |
| R16 | No release ships with a failing evaluation set | **Not a user flow** (TD T1, T12). The language gate is specified in F03-A09 | F03-AC27 |

Project blocker with no BP requirement ID — conversation text in logs (TD §6): SR-21; F02-AC37, AC38, AC39; F03-AC18.

## 2. First-release boundary (TD §1)

| Feature | Flows | Acceptance criteria |
|---|---|---|
| Accounts, consent, retention settings | F01-S01–S04; F06-S01–S03 | F01-AC01–AC03, AC06, AC09, AC13; F06-AC01, AC13, AC17, AC18 |
| Child profile | F01-S05, S08 | F01-AC04, AC08, AC10, AC11 |
| Talk, eleven-stage pipeline | F02 | F02-AC01–AC59, AC60–AC73 (R4), AC74–AC79 (R5) |
| Safety route on messages and replies | F03-S01–S08; SR-17, SR-20 | F03-AC01–AC09, AC13–AC28, AC29–AC35 (R4), AC36–AC43 (R5), AC44–AC49 (R6) |
| Card library, applicability rules, fallback | F02-S08–S10; F03-S09–S12; F07 | F02-AC07, AC08, AC26; F03-AC10–AC12 |
| Optional plan with check-ins | F04-S01–S08, A28, A29 | F04-AC01–AC11, AC17–AC30, AC32–AC39, AC40–AC45 (R4), AC47–AC49 (R5), AC50–AC54 (R6) |
| One active goal per child | F04-S09–S12, A05, A06, A26 | F04-AC12–AC15, AC31, AC46, AC47 (R4) |
| Check-in as an in-app prompt | F04-S05, S06; SR-15 | F04-AC05–AC09, AC16, AC25–AC28, AC32, AC33, AC38 |
| Journey as a dated list with source labels | F05-S01–S04 | F05-AC01–AC04, AC10–AC12 |
| Inspect, correct, delete any record | F05-S05–S08; F06-S05, S06 | F05-AC05–AC09, AC13, AC14; F06-AC06–AC08, AC15 |
| Minimal staff content review | F07 | F07-AC01–AC25 |
| Evaluation harness | **Not a user flow.** Explicit exclusion; release gates in build-order §4 | F03-AC27 |
| Per-band switches; 12–15 off | F01-A03; F02-A05; F03-S13 | F01-AC05; F02-AC06; F03-AC15 |
| Launch countries | F01-S04, A04; F03-A01, A02 | F01-AC07; F03-AC04, AC05 |
| Placeholder content gate | SR-11, SR-18; F07-S03, S14, X04, X06, X07 | F02-AC08; F07-AC13, AC14, AC17, AC18, AC22, AC23 |

Deferred features with an explicit treatment inside the pilot: Activities (F02-A14, F03-S12), stories (SR-01), Portrait and patterns (F05 §2), push notifications (SR-15), sharing and billing (not reachable).

## 3. Documented and specification rules

| Rule | Source | Steps | Acceptance criteria |
|---|---|---|---|
| Admission order and degraded path | SR-17 §1, §4 (NEW) | F02-S03, X01, X12, X15, X16, X21 | F02-AC37, AC47, AC50 |
| Safety lane | SR-17 §2 (NEW) | F02-X18 | F02-AC44, AC45, AC49 |
| Lease, fencing, takeover | SR-17 §3, §5, A7 (R4) | F02-X19, X02 | F02-AC40, AC46, AC73 |
| Routine reply only after commit | TD §3 corrections; BP §7 | F02-S12, X12 | F02-AC12, AC13 |
| Duplicates, replay, tombstoned ids | TD §3; SR-10 | F02-X02, X11 | F02-AC16, AC17, AC28, AC30, AC42 |
| Which child, including ordinary-word aliases | TD §3; SR-07 | F02-S05, A01–A04, A25, A26 | F02-AC04, AC05, AC27, AC54, AC55 |
| Advice, plan and goal are different | TD §3 | SR-03; F02-S14; F04 §2 | F02-AC18; F04-AC01, AC02, AC13, AC19 |
| Talk next-step types `try | question | none` | TD §3 (C34, P01) | SR-01; F02-S14 | F02-AC15, AC32 |
| Ranking may select nothing | TD §3 corrections | F02-A19; F03-S11 | F02-AC26; F03-AC12 |
| Output-check routing by basis | TD §5 as amended (P02) | SR-20 §3; F02-X07; F03-S08 | F02-AC51, AC52; F03-AC09 |
| Replacement-validation path | SR-20 §4 (D14 pending) | F02-X07, X09, X10 | F02-AC56 |
| Output-check table by reply kind (K1–K13) | SR-20 §5 (R4, authoritative); SR-02 item 4; D37 pending, no exemption assumed | F02 §5.4, A05, A09, A26; F03-S11–S14 | F02-AC57, AC70, AC71 |
| Safety context and resolution | SR-20 §1, §2 (NEW) | F02-S04, X20; F03-S07 | F02-AC53; F03-AC07, AC22, AC23, AC26 |
| Held card: answer first, then ask, with Skip | BP §8 step 1; TD §5 | F02-A17; F03-S09, S10, A08 | F02-AC07; F03-AC10, AC11, AC24 |
| Context retrieval structured only | TD §3 (C35, P10) | SR-08; F02-S07 | F02-AC58 |
| Ordering guarantees G1–G6 | SR-09 (documentation-checked; G2, G3, G5 rewritten in R4) | F02-S12; F04-S04; F07-S07, S09 | F02-AC29, AC41, AC43, AC46, AC48; F04-AC21, AC29; F07-AC19 |
| Content withdrawal and classification | TD §4; BP §8; D17 | SR-09; F04-A17; F07-S09, S10, S16 | F02-AC11; F04-AC17; F07-AC09, AC10, AC20 |
| Reviewed-asset metadata enforcement | SR-18 (NEW) | F07-S14, X06, X07 | F01-AC12; F07-AC17, AC18, AC22, AC23 |
| Recording versus activating | SR-19 (NEW) | F04-A23, A25; F05-X04 | F04-AC34, AC35; F05-AC15 |
| Storage modes, expiry, labels, transitions | TD §4; SR-05 | F01-S03; F02-A22; F05-A02; F06-S02–S04 | F02-AC15; F05-AC04, AC13, AC14; F06-AC01–AC05, AC17, AC18 |
| Correction and deletion cascade | TD §4; SR-16 | F05-S05; F06-S05 | F05-AC05, AC09; F06-AC06–AC08 |
| Account deletion and restore | TD §4, §6, T13 | F06-S07–S10, A08, A15 | F06-AC09–AC12, AC14, AC16 |
| Local safety-event queue | TD §6 (P13) | F03 §8.1 | F03-AC18–AC21 |
| **R4:** Safety ordering after detection (detect → invalidate → deliver → persist) | SR-17 §6; SR-09 G7; CR-27, CR-28; DR-25 | F03-S03; F02-S12, X22 | F02-AC60, AC61; F03-AC29 |
| **R4:** Fast-path persistence safeguards | SR-17 §7; SR-17 A3 | F02-S03; F03-S03 | F02-AC62–AC66 |
| **R4:** Single API process, background jobs, deployment overlap | SR-17 §8; D46; P17; `P_DRAIN_TIMEOUT_S` | F03-X16 | F03-AC34 |
| **R4:** Queue replay by trigger and event id | F03 §8.1; DR-22 | F03-X16 | F03-AC30–AC35 |
| **R4:** Replay eligibility versus history viewing | SR-09 G2; SR-10; CR-26; DR-25 | F02-S01, X02 | F02-AC67, AC68, AC69 |
| **R4:** Plan confirmation under the global lock order | SR-09 G3, lock-order table | F04-S04, A11 | F04-AC40, AC41, AC42 |
| **R4:** Plan reconciliation after eligibility changes | SR-09 G8; DR-23 | F04-A28, S05 | F04-AC42, AC43 |
| **R4:** Urgent follow-up while a reply is pending | SR-17 A3, §8; CR-29 | F02-A27, S02 | F02-AC72 |
| **R4:** Expired-lease takeover at admission | SR-17 A7 | F02-X02, X19 | F02-AC73 |
| **R5:** Pending safety record and new requests | SR-17 §6, A6; SR-09 G7 | F02-S03, X23 | F02-AC74 |
| **R5:** Crash between delivery and persistence (accepted window D47) | SR-17 §6 crash table; D47 | F03-S03, X17 | F03-AC36, AC37 |
| **R5:** Admission consent snapshot on the fast path | SR-17 §7; SR-05; CR-15; DR-26 | F02-S03 | F02-AC75, AC76, AC77 |
| **R5:** Queue retention, deletion and active-state restoration | F03 §8.1; D48; D32; D40 | F03-X18; F06-S08, A15 | F03-AC35, AC39, AC40, AC41; F06-AC20 |
| **R5:** Detection order keys; resolutions only in the database | F03 §8.1; DR-22, DR-26 | F03-S07, X15 | F03-AC31, AC38 |
| **R5:** Plan confirmation point (proposed D49) | SR-09 G3; lock table | F04-S04, A24, A28 | F04-AC41, AC48, AC49 |
| **R5:** Multi-tab and reconnect display | CR-28, CR-30 | F02-X22 | F02-AC78, AC79 |
| **R6:** Plan confirmation and detection interleavings; saved with check-ins on hold | SR-09 G3; F04 §5.1; D49 | F04-S04, A24, A30 | F04-AC48, AC50–AC54 |
| **R6:** Queue lifecycle and permanent loss | F03 §8.2; D48 | F03-X17, X18, X19 | F03-AC47, AC48, AC49 |
| **R6:** Configuration contract and single admitting process | SR-24; D46 | F03-X20 | F03-AC44, AC45, AC46 |
| Check-in occurrences, pause, ignore counting | BP §10; SR-15 | F04-S05–S08, A12–A15, A27 | F04-AC05–AC09, AC16, AC24–AC28, AC32, AC33, AC38 |
| Goal observations, amendment recomputes totals | BP §9; DR-17 | F04-S11, A26 | F04-AC14, AC15, AC31, AC46, AC47 |
| Step reported harmful; adverse escalation; amendment escalation | BP §8 step 3; D43; DR-24 | F04-A11, A29; F02-A08; F07-S13, S15 | F04-AC10, AC11, AC37, AC44, AC45; F02-AC31; F07-AC21, AC25 |
| Sensitive text never logged | TD §6; SR-21 | F02-S03, X03, X07 | F02-AC37–AC39 |
| Reply deadline budget | TD §5; SR-22 | F02-S09, X06, X13 | F02-AC25, AC59 |
| Aging out at 16 | BP §2; D42 | F02-A26; F04-A18; F06-A14 | F02-AC55; F04-AC30; F06-AC19; F03-AC25 |
| Accessibility | SR-23 (D45 pending) | All screens | AX-01–AX-10 |

### BP §7 intent table

| Intent | Steps | Acceptance criteria |
|---|---|---|
| Help now | F02-S07–S14 | F02-AC13 |
| Give me an idea | F02-A14 | F02-AC32 |
| Share a win | F02-A06 | F02-AC19, AC57 |
| My own hard moment | F02-A13 | F02-AC35 |
| Overloaded | F02-A07; F04-A12 | F02-AC33; F04-AC26 |
| Caregiver disagreement | F02-A12 | F02-AC35 |
| That did not work | F02-A08; F04-A20 | F02-AC20, AC31; F04-AC22 |
| Correction | F02-A09 | F02-AC34 |
| Reply to a prompt | F02-A10; F03-S07 | F02-AC21, AC53 |

## 4. Decision sheet items

| DS item | Register | Where it lands |
|---|---|---|
| D01 Pilot countries | OPEN (list) | F01-S04, A04; F03-A01, A02 |
| D02 Safety metadata with storage off | Documented, to confirm | SR-05; F03-A06, §8.1 |
| D03 Reply deadline | Documented; budgets in SR-22 | F02-X13; F03-X09 |
| D04 Retry cache | Documented; C31 open | SR-05; F02-X02 |
| D05 Safety assessment failure | Documented; wording open | F02-X03; F03-X01 |
| D06 Retention periods | OPEN | SR-05; F06-S04 |
| D07 Ages 12–15 | Documented | F01-A03; F02-A05; F03-S13 |
| D08 Plans without goals | Documented, to confirm | F04 throughout |
| D09 Structured records after expiry | Documented; D36 open | SR-05; F05-A02; F06-S04 |
| D10 Turning storage off | OPEN; defaults specified | SR-05; F06-S02, A02; F04-A19; F02-A22 |

## 5. Contract and data gaps by TD task

Full wording: [flows/README.md §5](flows/README.md#5-contract-and-data-requirements). None is an approved endpoint or table.

| TD task | Contract | Data | Decisions, conflicts and patches |
|---|---|---|---|
| T1 repository, contract stub, stack | CR-18 (admission order), CR-19, CR-20 | — (**R6:** configuration validation and the single-process layers, SR-24; IR-01, IR-02, IR-07) | Host durable local volume (F03 §8.1); advisory-lock `EXECUTE`; deployment keeps the previous release (SR-18); **R4:** one API process, drain-then-start deploys (D46, `P_DRAIN_TIMEOUT_S`) |
| T2 schemas, roles | — | DR-06, DR-10, DR-11, DR-12, DR-13, DR-14, DR-16, DR-17, DR-20, DR-21 | D32; C33, C41; P05, P07, P09, P12 |
| T3 sign-in, settings, child | CR-06, CR-10, CR-15 | — | D31, D33 |
| T4 content and review screen | CR-12, CR-14 | DR-02, DR-03, DR-15, DR-19 | D15, D17, D21, D26, D29, D43; P16 |
| T5 model adapter | — | — | D35; SR-21 logging for provider errors |
| T6 safety mechanics | CR-16, CR-18, CR-25, CR-27, CR-28, CR-29, CR-30 | DR-05, DR-14, DR-18, DR-22, DR-25, DR-26 | D27, D30, D37, D40, D46, D47, D48; P02, P11, P13, P17 |
| T7 understanding | — | DR-09 | — |
| T8 guidance | CR-03 | DR-01 | D14, D20, D21; P10 |
| T9 messages and Talk | CR-01, CR-02, CR-04, CR-19, CR-20, CR-21, CR-26 | DR-01, DR-21, DR-25 | D12, D24, D38; C34, C40; P01, P11, P15 |
| T10 plans, goals, check-ins | CR-05, CR-07, CR-08, CR-09, CR-22, CR-23, CR-24 | DR-04, DR-07, DR-08, DR-16, DR-17, DR-23, DR-24 | D08, D41, D42; C36; P04, P06, P08 |
| T11 Journey, correction, deletion | CR-17 | — | D34, D36; P14 |
| T13 account deletion, retention | CR-11 | DR-06 | D32, D36, D39, D40 |
| T14 settings, bands, countries | — | — | D01, D07, D42, D44 |
| T12 evaluation gates | — | — | D44 (language items); BP §11 gates |
