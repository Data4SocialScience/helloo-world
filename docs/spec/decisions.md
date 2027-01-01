# Parenting Companion — Flow Decisions and Conflicts

Status: **Revision 6, 19 November 2026.** Focused corrections (R6): §3b presents D46–D49 together; D47 compares write timing; D48 points to one lifecycle table; D49 wording corrected. Building on Revision 5 (R5), Revision 4 building on the Revision 4 corrections to Revision 3, against the Blueprint (`00600b12-…Blueprint_v2.md`, draft v2.1) and Technical Design (`b4f0c540-…web_pilot.md`, 16 Nov 2026). The Revision 3 package used is this session's own copy; no newer copy was attached (README §1).
**Founder approvals by ID began on 16 December 2026:** they are marked APPROVED below, logged in §2 and quoted in `AGENTS.md` founder record 7. Before that date no decision had been approved by ID. No founder approval was supplied with the Revision 3 assignment, and "continue", "complete" and the revision request are not approvals. This file extends the supplied decision sheet (`e8df8a11-decisions.md`); it does not replace it, and no source document was edited.

## 1. How to read this file

| Label | Meaning |
|---|---|
| APPROVED | Confirmed by the founder by ID and value. As of 16 Dec 2026: D08, D32 (the founder's part; engineering-lead and legal confirmation still pending), and patches P07, P09 and P12. See §2 |
| DOCUMENTED | Stated in the Blueprint or Technical Design; the flows follow it. Not an approval by ID |
| DOCUMENTED, TO CONFIRM | Stated in the TD, which itself asks the founder to confirm it |
| OPEN | No decision anywhere. The flows carry a conditional branch or a named parameter. **Whether the pilot may ship with an open decision is set only in §3a**; no other text grants that |
| CLOSED | Resolved by a source revision |

"Blocks" means **Contract** (the API or schema for those steps cannot be finalised) or **Launch** (real families cannot use the pilot). Every recommendation here is UNAPPROVED.

## 2. Change log

| Date | Item | Change | By |
|---|---|---|---|
| 16 Nov | D01–D29 | Register created at checkpoint B | Flow agent |
| 16 Nov | D11, D16, D19, D22, D23, D28; 24 conflicts | Closed by revised sources | Sources |
| 16 Nov | D30–D34 | Raised while drafting F01, F03–F06 | Flow agent |
| 17 Nov | C32, C33, D35, D36, D10(e) | Raised by the revision 2 audit | Flow agent |
| 17 Nov | Revision 3 | Assignment received. It authorises specification corrections only; it approves nothing | Founder |
| 17 Nov | D14 | Stricter default made explicit; exact wording given | Flow agent |
| 17 Nov | D15 | Narrowed from "last editor" to "every contributor" so policy, data and test agree | Flow agent |
| 17 Nov | D17 | Classification process added; until decided every withdrawal counts as material | Flow agent |
| 17 Nov | D25 | Folded into D40 | Flow agent |
| 17 Nov | D37–D45 | Raised by Revision 3 | Flow agent |
| 17 Nov | C34–C41 | Raised by Revision 3 | Flow agent |
| 17 Nov | P01–P16 | Section-specific source patches proposed (§8) | Flow agent |
| 18 Nov | Revision 4 | Assignment received. It authorises specification corrections only; it approves nothing | Founder |
| 18 Nov | §3a | Release-gate classification added; the blanket "stricter default" permission removed | Flow agent |
| 18 Nov | D37 | Narrowed: covers fixed templates, the general response and not-covered notices; never text containing the parent's words | Flow agent |
| 18 Nov | D43 | Extended to amendments that escalate an existing report | Flow agent |
| 18 Nov | D46 | Raised: single API process with drain-then-start deployments | Flow agent |
| 18 Nov | C31 | Addressed by D46 (pending) | Flow agent |
| 18 Nov | P13, P17 | P13 extended; P17 added | Flow agent |
| 19 Nov | D47 | Raised: the crash window between delivering a safety response and flushing its record | Flow agent |
| 19 Nov | D48 | Raised: hard retention of the local safety queue, and the loss it accepts. Revision 4 had called indefinite retention an engineering correction; that label is withdrawn | Flow agent |
| 19 Nov | D49 | Raised: plan confirmation is eligible at its confirmation point for in-memory safety state, which is weaker than eligibility at commit | Flow agent |
| 19 Nov | P13 | Rewritten for the R5 queue rules; reclassified from engineering correction to depending on D47 and D48 | Flow agent |
| 16 Dec | D08 | APPROVED with the §3 wording. Founder's words: "D08, approve" | Founder |
| 16 Dec | D32 | APPROVED by the founder with the §3 wording ("D32, approve"). The founder's added note about controlling storage on or off belongs to D10, not D32: deletion stays a parent's right and is never switched off. Engineering-lead and legal confirmation are still needed before launch | Founder |
| 16 Dec | Storage required (pilot) | For the pilot, the app runs only with storage on; it has no storage-off mode. Founder's words: "Yes, storage required". Recorded as an approved change in `docs/spec-change-log.md`. D13 is superseded for the pilot. D10 narrows to what happens when a parent turns storage off (they are offered deletion, and the app stops until storage is on again) | Founder |
| 16 Dec | P07, P09, P12 | APPROVED. Founder's words: "p07, correct", "p09, approve", "p12, approve". Not yet applied to the TD. P09's storage-off rows lapse with storage required | Founder |
| 16 Dec | P05 | Explained to the founder; still open | Coordinator |
| 21 Dec | P05 | APPROVED. A job may also be cancelled: a cancelled job never completes its effect and is never queued again (the §8 wording). The founder's words, accepting the coordinator's recommendation: "i agree with all 5 of your recommendatoins". Not yet applied to the TD; T2 builds the state | Founder |
| 21 Dec | Answered-question record (new; its decision ID is assigned with the T2 change-log entry) | Approved in principle only. T2 adds a record of which question a parent answered: family, child, incident, fact, question version and value, where "declined" is a value and supplies no fact. A recorded answer is reused only for the same family, child, incident, fact and question version while it is current. When an answer expires, is replaced or may be asked again, including safety exceptions, is pending: proposed in the T2 contract for the founder's approval. Same founder's words as P05 | Founder |
| 23 Dec | Adverse reports after deletion (F06 §7, DR-24, D27, CR-13, D43) | Asked "Keep adverse reports without family links (option 1)?", the founder said "Yes, option 1". Remove the protected family link on account deletion. Keep the identifier-free report and severity history. Count one contribution per family and card while linked. After erasure a new account cannot be matched to the old one. No D43 threshold or D27 access is approved. | Founder |
| 24 Dec | Provider completion after family deletion (F06-S08/S09, D32, T13) | Asked "Keep provider completion closed until T13 (lead's option 1)?", the founder said "Yes, option 1". Keep column grants unchanged and reject unbound worker updates. No new operation type or permission. T13 must define a restricted request-based path in its own reviewed contract. | Founder |
| 24 Dec | D-A: retention of surviving anonymous adverse reports (F06 §7, DR-24; the 23 Dec decision) | The founder's words: "I think the system for the anonymous should be made in place for now, just for 90 days. But it should we should be able to switch it off or change the period on the later period." Kept 90 days by default as a database setting that staff can change or turn off, every change recorded. 90 days is a placeholder for legal and clinical confirmation before launch. T10/T13 own the deleting job. | Founder |
| 24 Dec | D-B: database gate on draft content (cards and questions) | The founder's words: "there should be a control if you want to keep it on or switched off … I prefer to keep the control in the database", then "yes, cards and questions both". Families cannot cite unapproved card or question versions by default. A staff-only global switch and a staff-only per-item exception can allow drafts; both default off, every change recorded, missing means blocked. The pre-launch audit checks the switch is off before any family use. | Founder |
| 25 Dec | Sign-in methods (F01-S01) and storage-off wording (F01-S03, AC03, AC13) | Asked to approve the storage-off wording and email-code sign-in, the founder said: "Yes, we want code sign-in as well as Google sign-in. And yes, I agree with you. If the saving is off, then there's no need. Yes." Parents can sign in with a code sent by email or with Google; there is no password. The storage-off description says the app stops until storage is on again and lists what is kept until deleted. Recorded in `docs/spec-change-log.md`. Creating a Google or Supabase project still needs the founder's authorization. The final wording still needs legal review (D02, D10, D33) | Founder |
| 25 Dec | Who handles sign-in (AGENTS.md founder record 17) | Asked "Use Supabase for sign-in, and keep our own server for the rest?", the founder said "Yes, do that". The browser talks to Supabase for sign-in only; everything else goes through FastAPI, and the Data API stays closed | Founder |
| 25 Dec | D33, D10, D06, D02, D40 for building only (T3) | Asked "Approve the ten T3 decisions as I recommend?", the founder said "Approve as recommended" (decision I), recording the 24 Dec answers given with the T3 frontend plan. **For building only:** D33, sign-up asks the three items (adult caring for the child; messages go to the model provider; not a medical or diagnostic product), with the storage choice a separate step and no age or date of birth asked; D10, turning saving off deletes nothing and pauses the app, and neither choice is preselected; D06, one retention period for every parent, shown clearly, with no choice in the pilot and its value from server configuration; D02, the text-free safety record is kept until the account is deleted and the storage screen says so; D40, part (a) yes for a period the clinical reviewer sets, part (b) belongs to T6, part (c) needs rewording. Code carries `DECISION_PENDING` markers. The legal reviewer (and for D40 the clinical reviewer) confirms each before any family uses the app; these rows do not close the decisions in §3 | Founder |
| 25 Dec | Supabase's sign-in records keep personal details (decision D; blueprint §5) | Asked "Approve the ten T3 decisions as I recommend?", the founder said "Approve as recommended". Supabase's own sign-in records keep the parent's email, and with Google sign-in a name and photo link, because its standard set-up offers no way to prevent it. This is an exception to blueprint §5 "Minimal identity" for Supabase's records only: our own tables keep none of it, our code never copies it, and the privacy notice says so. The legal reviewer confirms before any family uses the app. Deleting an account must also delete the Supabase record (T13) | Founder |
| 25 Dec | T3 contract and database design signed off (PR #31) | Asked to approve five items as recommended, the founder said "Approve all five". **(1)** The T3 contract (`api/openapi.yaml`) and the design of migration 0002 (`backend/migrations/schema.md`). **(2)** If consent or storage wording changes later, parents agree again before continuing; nothing is deleted, earlier agreements keep their dates, and Settings, sign-out, account deletion and Urgent help stay available. **(3)** A sign-in that never got a family is removed from Supabase after 7 days; T13 builds it. **(4)** A free Supabase development project, synthetic accounts only, for the hosted check in `backend/db/SUPABASE.md` step 12; it runs once the project exists and before anyone outside the team signs in, and T3 PR 2 does not wait for it. **(5)** The T5 plan. The legal reviewer confirms (2) and (3) before any family uses the app. A paid plan, a Google project and an email service still need separate authorization | Founder |
| 26 Dec | Turning saving off without accepting changed wording (F01-S03, F06-S02; contract `chooseStorage`) | Asked "Can parents turn saving off without first accepting new consent wording?" (recommended: yes), the founder said "Currently, I'll go with your recommendation" (`coordination/decisions/2026-12-26-saving-off-without-accepting.md`). **For now:** a parent who has accepted every required item at least once, in any version, can turn saving off while changed consent or storage wording waits for their agreement. Turning saving on still needs every item accepted in its current version. Either choice records the storage wording shown and deletes nothing. This changes the T3 contract signed off on 25 Dec (PR #31) for this point only. The legal reviewer confirms before launch; it is on the founder's launch list | Founder |
| 28 Dec | T4 plan; one final record for cards; P16 | Asked "Do you approve the three plans, including the decisions listed in each?", the founder said "Approve all three". **(1)** The T4 plan. **(2)** The offline review tool is for preparing cards; once a card is imported, the app holds the final record, and earlier review work is shown but never counts as approval. **(3) P16 is approved** with the §8 wording: every reviewed asset, not only cards, carries placeholder, synthetic and approval metadata, a production build fails on an unapproved bundled asset, and runtime serving refuses such rows. Not yet applied to the TD. The T4 contract and permissions still need their own approval | Founder |
| 28 Dec | T6 plan; D46 to D49, D40(b) and (c), P02, P11, P13 and P17 **for building only** | Asked "Do you approve the three plans, including the decisions listed in each?", the founder said "Approve all three". The nine directions on the T6 plan's first page, for building and testing with synthetic data: **(1)** one API process admits messages, with a short gap during updates (D46, P17); **(2)** a safety response never waits for a save, and a crash can lose its record (D47 option A, P13); **(3)** unsaved safety records have a time limit within the deletion promise, and a long outage can lose them (D48, P13); **(4)** a plan already being saved stays saved with its check-ins paused if danger appears at the last moment; the full behaviour is decided with T10 (D49); **(5)** a second message is safety-checked while the first is being answered (C40, P11); **(6)** unsafe model-written text is dropped without raising the family's safety state, which only a verified source in the parent's own words can raise (C37, P02); **(7)** an answer reporting harm goes straight to the safety route, and the activity stays hidden until the reviewed instructions allow it; **(8)** a quiet safety check never stands in for a missing fact; **(9)** unresolved concerns are restored as codes only after a restart or a pause in saving, within the agreed lifetime, and asked about again before being cleared (D40(b), (c)). **D40 and D46 to D49 stay open and still block release (§3a)**; keep the `DECISION_PENDING` markers. The clinical, legal and engineering reviewers named in §3 and §3b still decide. No safety wording, criterion, time limit or contact is approved | Founder |
| 28 Dec | T4 contract, database design and staff permissions signed off (PR #41) | Asked "Do you approve the seven decisions for the card library and safety route?", the founder said "Approve all seven". Five of the seven, for building and testing: **(1)** staff and family accounts are separate; a staff member who is also a parent needs two accounts, and staff cannot open family records. **(2)** Writing, approval and publication are separate; nobody approves a version they helped write, a clinical reviewer decides on the pilot cards and clinical material, the product owner approves ordinary product wording, and a publisher may release their own work only after independent approval. **(3)** A file of cards is checked whole; a faulty file saves nothing, a retry never duplicates, and earlier review never counts as approval. **(4)** A clinical concern blocks the whole card, including future versions, until a clinical reviewer clears it with a reason; a reviewer or publisher may withdraw an item at once. **(5)** The last good version stays in use while a replacement is checked, but never once expired, held, withdrawn, unsuitable or rights-restricted; only publishers may allow tests with drafts, and never for real families. This covers `api/openapi.yaml` and the T4 section of `backend/migrations/schema.md`. D15, D17, D21, D26 and D29 keep their permitted defaults; D27 and D43 still block release. No clinical clearance and no release | Founder |
| 28 Dec | T6: help before the family is confirmed; unconfirmed saving. **For building only** | Asked "Do you approve the seven decisions for the card library and safety route?", the founder said "Approve all seven". The other two of the seven, for building and testing with synthetic data: **(6)** if the sign-in is verified but the family cannot be confirmed, a message that meets a safety rule still gets the reviewed help at once, without a phone number, with ordinary answers paused and no record guessed; the concern may never reach that family's history. A previously verified link is used whenever possible. This is an exception to SR-17 §6 and to F03-AC06 and F03-AC36 as written; the clinical and privacy reviewers assess what can be lost before release. **(7)** A safety reply may show that saving is still unconfirmed; "saved" appears only once the record exists, a known failure shows at once, and the app checks again when the parent reconnects (changes SR-04 and F03-AC06). The specification wording and the T6 contract still need their own approval before the affected code is built. D40 and D46 to D49 stay open | Founder |
| 29 Dec | T7 plan; D12, D24, D34, D35, part of D51, and mixed-language input. **For building only** | Asked "Do you approve the T7 plan and the four card library rules, as I recommend?", the founder said "Approve as recommended". The T7 plan and its six decisions, for building and testing with synthetic data: **(1)** a correction typed in Talk is applied only after one tap, and an "overloaded" message pauses open plans at once, with undo (D12); **(2)** the selected child stays unless an exact nickname match and the model both point to the same other child; then the app asks (D24); **(3)** a parent's own area label stays when categories change (D34); P14 is not decided by this; **(4)** the single retry is kept for the safety checks, calls A and D (D35); the engineering lead confirms before launch; **(5)** messages in Urdu, Roman Urdu or mixed languages are accepted, guidance stays in English, and release to families in Pakistan waits until bilingual checks pass. D44 itself stays open. This differs from F03-A09 as written; exact wording needs its own approval; **(6)** facts a parent volunteers are remembered for the same incident (part of D51), **on one condition:** a passing "nobody was hurt" alone never unlocks advice held for safety, so the app still asks the proper question until the clinical reviewer decides otherwise. The rest of D51 stays open. The T7 database changes need their own approval | Founder |
| 29 Dec | T4: four rules about who may do what in the card library | Asked "Do you approve the T7 plan and the four card library rules, as I recommend?", the founder said "Approve as recommended". The four rules, for building and testing: **(1)** only the founder decides that a source's rights are cleared, based on written proof; no staff role can clear them; **(2)** if the person who approved a version loses that role before publication, someone else must approve it again; **(3)** a reviewer cannot lift a hold on a card they helped write; **(4)** any author can stop a card at once over a rights problem, with who and why recorded. These add to the T4 contract signed off on 28 Dec (PR #41) and are built in PR #44. No clinical clearance and no release | Founder |
| 29 Dec | T6: five changes to the written safety rules. **For building only** | Asked "Do you approve the five changes to the written safety rules?", the founder said "Approve all five". **(1)** Sign-in verified but family unknown: help at once without a phone number, never guessing whose record it is. **(2)** Country unknown: help first, then the question once, never a guess. **(3)** "Saved" only when certain; otherwise saving failed or is not confirmed yet. **(4)** A safety record counts as lost only if both places that store it failed; if the app cannot be sure it is the only copy running, ordinary answers stop and safety help continues, unless another copy has taken over. **(5)** Saving off pauses ordinary Talk and keeps urgent help; a message sent just before the switch is still saved with its reply; if the setting is uncertain, only a coded safety record is kept. Exact wording in place in the flows, listed in `docs/spec-change-log.md`. D02, D40 and D46 to D49 stay open and block release; the T6 contract needs its own approval | Founder |
| 29 Dec | T4 part D: plan for the staff screens. **For building and testing only** | Asked "Do you approve the staff screens plan, for building and testing with made-up cards?", the founder said "Approve the plan". One work list and one card open at a time, with each statement beside its evidence; no bulk approval; publication is a separate, confirmed step; a separate staff entry, so that a staff sign-in never becomes a parent's; the review screens and a practice run come first. No permission change, no clinical sign-off and no release. Contract changes that the screens need are proposed by the T4 lead and need their own approval | Founder |
| 30 Dec | T4: five rules for the card library, and the staff screen supplement to its contract (PR #51). **For building and testing only** | Asked "Do you approve the five card library rules and the staff screens contract?", the founder said "Approve all". **(1)** Once a clinician has marked a finding as a safety matter, only a clinician can lower it later. **(2)** When an author stops a source, every card that uses it stops, directly or through its situation. The stop follows the words: a card that keeps the same wording stays stopped when the source is edited out of it, until the founder's written clearance or until the wording is really changed. **(3)** Only the founder changes how long "made things worse" reports are kept (90 days for now); a named operator carries out the written decision. **(4)** A publisher uses exactly the classification that was reviewed; to change it, the card goes back to review. After a withdrawal the matching clinician confirms safety and evidence reasons, and the publisher confirms the others. **(5)** Only authors see the selection lists and where a source is used, and only the person who created an item can look up its receipt. The supplement adds five planned operations. No new staff role, no clinical sign-off and no release | Founder |
| 30 Dec | T6: two rules for the safety route contract. **For building and testing only** | Asked "Do you approve these two rules for the safety route?", the founder said "Approve both". **(1)** When the app cannot establish whether saving is allowed, help appears at once, the app says that the message was not saved, and it keeps none of the parent's words; it never says that saving is pending. A coded safety record without text may exist for a verified family. **(2)** When the sign-in is valid but the family cannot be identified, safety help still appears at once if the message needs it, and ordinary answers pause for that session only, not for every family. Accepted risk: another session of the same parent may still receive an earlier ordinary answer. The wording parents see comes from the clinical reviewer. The contract itself still needs its own approval. No release | Founder |
| 30 Dec | T8 plan; asking again; reviewed wording first. **For building and testing only** | Asked "Do you approve all three points, as I recommend?", the founder said "Approve all three". The T8 plan (choosing the card and writing the answer), with synthetic material, and two rules: **(1)** the app asks at most one follow-up question of its own per incident to unlock advice, plus one re-check: if the parent writes something new after a safety answer, that safety question may be offered once more; after that the parent gets general help and the app stops asking. Urgent safety questions are separate. The final rule is decided once a real model has been measured. **(2)** Advice starts with reviewed sentences only: the model chooses the card and does not rewrite it; freer wording is tested privately and enabled only after bilingual reviewers show that it helps without changing the meaning. The exact specification wording for (1) is still to be proposed and approved. D14, D20, D21, D38 and the rest of D51 stay as they are. No prompt change, clinical sign-off or release | Founder |
| 30 Dec | T6: a separate record for each safety level reached. **For building and testing only** | Asked "Do you approve all three points, as I recommend?", the founder said "Approve all three" (third point). When the same message is checked more than once and a different safety level is found, the app keeps a separate coded record for each level, and the most serious unresolved one counts. The message and the reply still exist only once. Wording applied in F03 §8.1 and F03-AC19 and in SR-17 (`docs/spec-change-log.md`, 30 Dec). D40 and D46 to D49 stay open | Founder |
| 30 Dec | T9 plan: the Talk screen and its message endpoint. **For building and testing only** | Asked "Do you approve all six points, as recommended?", the founder said "Approve all six" (points 1 to 4). The T9 plan, with synthetic material, and: **(1)** one shared "send a message" contract for the safety route and Talk is the next change to `api/openapi.yaml` after the card library; its text still needs its own approval. **(2)** When Talk is opened again, an exchange read more than 30 minutes ago is folded away, because a child may be looking; an urgent-help exchange is folded once it has been seen; anything not yet seen shows open. The clinical reviewer confirms the urgent-help part. **(3)** No "Try this step" button until plans exist. **(4)** T9 sets the largest message the server accepts (`P_MAX_BODY_BYTES`). No provider, clinical sign-off or release | Founder |
| 30 Dec | T8: two points on asking again and on time pressure. **For building and testing only** | Asked "Do you approve all six points, as recommended?", the founder said "Approve all six" (points 5 and 6). **(1)** Correcting a concern raised by mistake uses up the one re-check; after that the parent gets general help. **(2)** When the model cannot finish choosing a card in time, the app says it cannot answer just now and offers to try again; it never picks a card by matching words (the D20 default). Wording applied in F02, F03, SR-20 and SR-22 (`docs/spec-change-log.md`, 30 Dec). D20, D37 and D51 stay open | Founder |
| 31 Dec | T9: the message contract, six checks and stored answer parts. **For building and testing only; the founder reviews it later** | Asked to approve T9's three points and T7's four choices as recommended, after a plain explanation of each, the founder said "Yes, you record all these decisions. For now, if you say to approve, I approve it. But record these decisions. I will need to review them later." **(1)** The shared contract for sending a message and reading the conversation (PR #67), with the five corrections the T6 lead asked for: a family without a detection carries 0, 0; a new concern in a retried message gets help first; help for an unidentified family carries no contact at all; a typed answer counts only for the question now open; the reviewed emergency wording stays on every failure. The corrected text is merged only when the T6 lead agrees and the coordinator has checked it against these points. **(2)** New wording for F02-AC15, AC16 and AC30 (saving off); F02-AC18, AC31 and AC33 move to T10 unchanged. **(3)** `family.reply_block` may store exclusion, uncertainty, disclosure and notice, each as itself (migration 0005). No release | Founder |
| 31 Dec | T7: what the record keeps about a family (slice 2). **For building and testing only; the founder reviews it later** | The same question and answer as the row above. **(1)** A background job may read the text of one saved message, only the one its live job is pinned to, while it is unexpired and no deletion is requested. **(2)** What someone else said about a child is kept, always marked "someone else said" and never treated as something the parent observed. **(3)** Facts mentioned without being asked, warning signs included, are kept as long as messages; that length is still open. **(4)** The wording of F03-A09 (languages) and DR-27 (facts mentioned without being asked). One half-sentence of the T7 lead's proposal, that a parent is otherwise asked to tap, is left out because tapped answers do not exist yet. Migrations in this order, one at a time: 0005 T9, 0006 T7, 0007 T6. D44 and D51 stay open. Legal and clinical reviewers confirm before launch | Founder |
| 19 Nov | D46–D49 | R6: presented together in §3b; D46 enforcement added (SR-24 §2); D47 options compared; D48 linked to F03 §8.2; D49 wording corrected — a plan saved and put on hold is reported as saved. All four remain proposed and open | Flow agent |

## 3. Decisions required, with exact wording to approve

To approve, reply with the ID and either the wording below or your own. Anything not approved stays open and keeps its conditional branch. Whether the pilot can launch without a given decision is set in §3a and nowhere else.

| ID | Owner | Blocks | Proposed wording (UNAPPROVED) |
|---|---|---|---|
| D08 | Founder | Contract | "Approve D08: a parent may accept a suggested step as a plan, with or without one check-in, without creating a goal." |
| D13 | Founder, legal | Contract, Launch | "Approve D13: with storage off, the only conversation memory is an in-memory session memory that is never written to the database and ends after 30 minutes without activity." |
| D01 | Founder; clinical reviewer for contacts | Launch | "Set D01: the pilot countries are [list]. Guidance is available wherever the parent is; verified safety contacts are shown only for listed countries." |
| D02 | Founder, legal | Launch | "Approve D02: with storage off, a safety event with rule ids, tier and action and no text is kept for [period], readable only by the safety module and the operations projection, and the storage screen says so." |
| D06 | Founder, legal | Contract, Launch | "Set D06: message text and reply wording are kept for [period], the same for every parent in the pilot, and parents cannot choose a different period." |
| D10 | Founder, legal | Contract, Launch | "Approve D10: turning storage off deletes nothing; it pauses plans and holds check-ins; existing records stay readable, correctable and deletable; replies while storage is off read only the child profile from stored records; at sign-up neither storage option is preselected." |
| D12 | Founder | Contract | "Approve D12: a correction typed in Talk is shown as old and new value and applied only after one tap; an 'overloaded' message pauses open plans and prompts at once and the reply offers one-tap undo." |
| D14 | Clinical reviewer, engineering lead | Launch | "Approve D14: a reply changed after verification is sent only after code checks and a fresh output assessment of the changed reply both pass; otherwise the unavailable response is sent. There is no exception." |
| D15 | Founder | Contract | "Approve D15: no staff member who created or edited any part of a card version may approve it; publishing needs the publish permission; one person may hold several permissions." |
| D17 | Founder, clinical reviewer | Contract | "Approve D17: every withdrawal carries a reason class; the reviewer who withdraws or approves the replacement proposes the class, a clinician confirms safety and evidence classes, and the publisher confirms the rest; only material classes notify families and block replay; expiry withdrawals are classified by a reviewer before any notice." |
| D18 | Clinical reviewer, engineering lead | Contract, Launch | "Approve D18: every parent-written text the app stores or shows a model passes the input safety check, including check-in notes, plan notes, goal wording, household facts and corrections." |
| D20 | Engineering lead | Contract | "Approve D20: when ranking is skipped under time pressure, a card is used only if its search score is at least P_SEARCH_RELEVANCE_FLOOR, set by the T8 search test; otherwise the reviewed fallback is sent." |
| D21 | Clinical reviewer, engineering lead | Contract | "Approve D21: two cards are combined only if every exclusion on both evaluates false for this family and neither lists the other as incompatible; the top-ranked card owns the action." |
| D24 | Founder | Contract | "Approve D24: the selected child decides; the app asks once only when a whole-word alias match and the model both point to the same other profile child; a child is never created from text; with no profile, safety still runs and the parent is asked to add a child." |
| D26 | Clinical reviewer, engineering lead | Contract | "Approve D26: a card version stops being served at review date plus P_CONTENT_EXPIRY_GRACE; a system withdrawal with class expired follows; a reviewer may reaffirm a version without changing it." |
| D27 | Engineering lead; founder | Contract | "Approve D27: staff see safety events, adverse reports and generated-output flags only through operations views with no family or child identifier and no text." |
| D29 | Clinical reviewer, founder | Contract | "Approve D29: goal proposals come from a reviewed template on the card; a parent's edit is stored as their own wording, never shown as reviewed, and never reworded automatically." |
| D30 | Clinical reviewer; founder for (c) | Launch | "Approve D30: (a) while an urgent or emergency tier is held, replies in that conversation stay on reviewed safety and support responses; (b) on reopening Talk, an exchange that reached the safety route is collapsed under a neutral label; (c) no in-app follow-up message after a safety event in the pilot; (d) every unassessed rejection carries the reviewed safety line." |
| D31 | Founder, legal | Contract | "Approve D31: a parent can delete one child and that child's records; entries shared with a sibling are listed and deleted unless the parent keeps them." |
| D32 | Engineering lead, legal | Contract, Launch | "Approve D32: tombstones and deletion requests hold ids only, are stored where a backup restore cannot roll them back, and are kept at least as long as the oldest backup; deletions are re-applied before a restored service takes traffic." |
| D33 | Founder, legal | Launch | "Approve D33: sign-up requires a self-declaration of adulthood and caregiver role and an acknowledgement that messages go to the model provider; the storage choice is a separate required step." |
| D34 | Founder | Contract | "Approve D34: a parent's change to the suggested SPICES area stays until the parent changes it; recomputing areas never replaces it." |
| D35 | Engineering lead | Contract | "Approve D35: the single retry per reply is reserved for calls A and D; calls B and C fail straight to their safe failure." |
| D36 | Founder, legal | Contract, Launch | "Approve D36: goal wording stays until the parent deletes it; check-in notes, 'what happened' and plan notes expire with message text, leaving the closed-list answers." |
| D37 | Clinical reviewer, founder | Launch (permitted default in §3a) | "Approve D37: acknowledgement templates, product clarify templates, reviewed questions, the reviewed general response, and not-covered, out-of-scope and deferred-feature notices, sent with no model-written addition and containing no parent text other than validated child aliases, are exempt from runtime output assessment because their safety check is the recorded human approval. Correction previews and any text containing the parent's words are never exempt." |
| D38 | Founder, clinical reviewer | Launch | "Approve D38: a reply whose card version is withdrawn after the final pre-delivery check but before the parent receives it is accepted as delivered, and is marked withdrawn from its next read." |
| D39 | Founder, legal | — | "Approve D39: the pilot offers no way to carry an unsaved conversation into storage." |
| D40 | Clinical reviewer, founder, legal | Launch | "Approve D40: (a) with storage on, an unresolved safety concern is carried into a new conversation as codes only for P_SAFETY_CONCERN_TTL and can be resolved only by a reviewed safety question; (b) after a restart, conversation safety state is rebuilt from safety events, codes only, and marked 'restored without context'; (c) when storage changes, the safety codes of the open conversation carry into the next one; with storage off, nothing is carried beyond the 30-minute session." |
| D41 | Founder | Contract | "Approve D41: only a check-in that was shown and then expired untouched counts as ignored; two consecutive ignored check-ins pause prompts; dismissed and never-shown check-ins do not count." |
| D42 | Founder, legal | Contract, Launch | "Approve D42: when a child turns 16, guidance for that child stops, plans and the goal become read-only, open check-ins are cancelled, records stay until the parent deletes them, and the parent is offered deletion once." |
| D43 | Clinical reviewer, founder | Launch | "Approve D43: there is one adverse report per family and card; a later amendment updates it and can only raise its severity; an S1 report, whether created or reached by escalation, places an automatic serving hold on the card pending clinical review; S2 reports from P_ADVERSE_SUSPEND_COUNT distinct families do the same; only a clinician lifts a hold; review targets run from the latest escalation." |
| D44 | Founder | Launch | "Set D44: the pilot [does / does not] recruit parents in Pakistan. If it does, the safety test sets include Roman Urdu and mixed English and Urdu messages before launch; guidance remains in English." |
| D45 | Founder | Launch | "Approve D45: the pilot targets WCAG 2.2 level AA, verified by an accessibility review before launch; no conformance claim is made until then." |
| D46 | Founder, engineering lead | Launch | "Approve D46: the pilot runs exactly one API process admitting messages and one worker process, enforced by the deployment, a lock on the queue volume and a database session lock (SR-24 §2); deployments drain the old process before the new one admits messages, accepting a gap of up to P_DRAIN_TIMEOUT_S in which clients show the bundled safety lines; running more than one API process needs a new decision." |
| D47 | Founder, clinical reviewer, engineering lead | Launch | "Approve D47: the pilot accepts that a safety event can be lost if the API process stops after the safety response was written and before its queue entry was flushed to disk; the loss is not individually detectable, an unclean restart is alerted, and the safety response is never delayed to close this window." |
| D48 | Founder, legal reviewer, engineering lead | Launch | "Approve D48: local safety-queue entries are kept no longer than P_SAFETY_QUEUE_MAX_AGE, set no longer than the deletion period in the deletion policy; an entry that reaches it unreplayed is destroyed, counted and alerted; deletion records are kept at least that long." |
| D49 | Founder, clinical reviewer | Launch | "Approve D49: a plan is checked against in-memory safety state at its confirmation point. If an urgent or emergency detection happens after that point, the plan is still saved, its check-ins are put on hold in the same request, and the parent is told it was saved with check-ins paused; reconciliation keeps it on hold, and no check-in from it is shown while the tier is held." |

**For legal advice with the founder:** D02, D06, D10, D13, D32, D33, D36, D40, D42.
**For the clinical reviewer, once appointed:** D14, D17, D18, D21, D26, D29, D30, D37, D38, D40, D43, and every `[REVIEWER_COPY]` and `[REVIEWER_RULE]` slot.

## 3a. Release gates (R4)

This table is the only authority on launching without a decision. A decision either **blocks** release to real families until approved by ID, or has a **permitted default**: the exact behaviour the pilot may ship with if it stays open. There is no general fallback to "stricter defaults".

| ID | Release status | Permitted default if left open (exact behaviour) |
|---|---|---|
| D01 | **Blocks** | — (the country list and verified contacts are needed) |
| D02 | **Blocks** | — (storage-off disclosure depends on it) |
| D03, D04, D05, D07, D09 | Documented in the sources | As documented; values from the load test |
| D06 | **Blocks** | — |
| D08 | **Blocks** | — (F04 is written on it) |
| D10 | **Blocks** | — (legal disclosure) |
| D12 | Permitted default | Corrections typed in Talk need one-tap confirmation; an "overloaded" message pauses open plans at once, with one-tap undo |
| D13 | **Blocks** | — |
| D14 | Permitted default | No exception: a changed reply needs code checks and a fresh call D, otherwise the unavailable response |
| D15 | Permitted default | No contributor may approve a version |
| D17 | Permitted default | Every withdrawal counts as material for replay and the history notice; expiry withdrawals send no family notice until classified |
| D18 | Permitted default | Every parent-written text the app stores or shows a model passes the input safety check |
| D20 | Permitted default | Ranking is never skipped under time pressure; if it cannot finish, the unavailable response |
| D21 | Permitted default | Cards are never combined; the top card alone |
| D25 | **Blocks** (through D40) | — (folded into D40; released only with D40) |
| D24 | Permitted default | As specified in SR-07 §5 |
| D26 | Permitted default | Grace period zero: a version stops serving at its review date; no reaffirm operation |
| D27 | **Blocks** | — (BP §7 requires the safety log to be read; staff have no other view) |
| D29 | Permitted default | Goal creation only from an approved template; without one, the Goal screen offers no goal |
| D30 | **Blocks** | — (clinical) |
| D31 | Permitted default | No child-level deletion; per-record and account deletion only |
| D32 | **Blocks** | — |
| D33 | **Blocks** | — |
| D34 | Permitted default | The parent's override is kept |
| D35 | Permitted default | One retry per reply, first come (TD §5) |
| D36 | **Blocks** | — (legal) |
| D37 | Permitted default | No exemption: rows K2, K4, K5, K7 and K8 pass call D and fail closed |
| D38 | **Blocks** | — (the delivery window cannot be designed away; launching needs it accepted or a new design) |
| D39 | Permitted default | No carry-forward |
| D40 | **Blocks** | — (clinical sign-off on tier lifetime) |
| D41 | Permitted default | Only displayed-then-expired check-ins count as ignored |
| D42 | **Blocks** | — (legal: records of children who age out) |
| D43 | **Blocks** | — (review times must be set) |
| D44 | **Blocks** | — |
| D45 | Permitted default | AX-01 to AX-10 checked; no conformance claim |
| D46 | **Blocks** | — (the safety-ordering guarantee depends on it) |
| D47 | **Blocks** | — (an accepted loss of safety records needs explicit approval) |
| D48 | **Blocks** | — (retention of safety records and its loss need explicit approval) |
| D49 | **Blocks** | — (the plan guarantee is weaker than the one stated in R4) |
| D51 | **Blocks** | — |

## 3b. Safety-ordering decisions D46–D49, side by side (R6)

All four are **proposed and open**. None is approved by ID. Each **blocks** release (§3a). They share one design (SR-17 §6–§8, SR-24), so they are best decided together; approving one does not settle the others.

| | D46 Single admitting process | D47 Crash window before the record is durable | D48 Queue retention and expiry loss | D49 Plan confirmation point |
|---|---|---|---|---|
| **Exact guarantee if approved** | Exactly one API process admits messages; G7, the pending rule (SR-17 §6) and the consent cache (SR-17 §7) hold within it. Enforced by SR-24 §2 | No safety response waits on storage. An event is durable once its queue entry is flushed or its transaction commits; flushed events are replayed before routine admission | No queue entry lives longer than `P_SAFETY_QUEUE_MAX_AGE`, which is no longer than the deletion period; deletion removes entries directly; replay restores active state only within the lifetime in force | Plans are eligible at commit on database-held conditions and the band switch; on in-memory safety state, at the confirmation point. A later urgent detection leaves the plan saved with check-ins on hold, and the parent is told so |
| **Remaining failure window** | Up to `P_SINGLETON_CHECK_S` plus connection-loss detection, if the lock connection dies silently and a second process is started (SR-24 §2); a deployment gap of up to `P_DRAIN_TIMEOUT_S` with no server safety route | From the response being written until the flush completes (length unmeasured; IR-06). An event lost there is lost permanently; `unclean_restart` signals that a loss may have happened but recovers nothing | Outages longer than `P_SAFETY_QUEUE_MAX_AGE`; corrupt entries; loss of the volume (F03 §8.2). Each loss is permanent | Between the confirmation point and the post-commit check (F04 §5.1, I3, I4, I7): a plan briefly exists with attention `ok` before it is put on hold; no check-in can be shown meanwhile |
| **Affected data** | Epoch, pending records, consent cache, session memory, retry cache (all in memory) | Safety events (codes only, no text); the family's tier | Queue entries (codes only); deletion records; safety events after replay | Plans, occurrences, attention state |
| **Alternatives** | Shared epoch and pending state in the database or a shared store (needs new design; every safety response would wait on it, against R3) | See the comparison below: write to disk, or to the database, before responding; client receipts | Keep entries indefinitely (breaks the deletion promise; Revision 4); a shorter limit (more loss in an outage) | Commit plans as `confirming` and activate after a second check (smaller window, never zero); hold plans on any detection tier (stricter than D30a) |
| **Recommendation** | Approve for the pilot | Approve option A for the pilot, after IR-06 measures the window on the target host; reconsider option B if it is material | Approve, with `P_SAFETY_QUEUE_MAX_AGE` set by the founder and legal reviewer at or below the deletion period | Approve |
| **Required reviewers** | Founder, engineering lead | Founder, clinical reviewer, engineering lead | Founder, legal reviewer, engineering lead | Founder, clinical reviewer |
| **Status** | Proposed, open | Proposed, open | Proposed, open | Proposed, open |

**D47 — when to make the safety record durable.**

| Option | What is written before the response | Added latency on every safety response | Durability | Fits R3 ("a safety response is never delayed by storage")? |
|---|---|---|---|---|
| **A. Background write (current, R5)** | Nothing; the entry is appended and flushed in parallel | None from storage | Lost if the process stops between writing the response and finishing the flush; that window grows when the disk is slow | Yes |
| **B. Local write-ahead** | Minimal metadata (event id, order key, family id, owned conversation id, rule ids, tier, response key, consent snapshot), appended and flushed | One local append and flush. Typically small on a healthy local disk; unbounded on a degraded one unless capped. With a cap, the response goes out at the cap and that event falls back to option A's window. Not measured (IR-06) | Survives a process stop once flushed; lost with the volume (F03 §8.2) | **No**, as written: a slow or failing disk delays the response up to the cap. Choosing B means amending R3 to allow a bounded storage wait, which needs the founder and clinical reviewer |
| **C. Database write-ahead** | The safety event, committed | A network round trip and a commit; under database slowness, up to the cap; during an outage, the full cap, then option A | Survives process and host loss once committed | **No**, and more delay than B |
| **D. Signed client receipt** | Nothing | None | Recovers the event when the client that received the response comes back; nothing if it does not | Yes; adds an endpoint and a signing key |

No option makes the loss detectable after the fact: under A, the `unclean_restart` alert tells operators only that a loss may have happened, and recovers nothing.

## 4. Decision register

Entries keep their revision 2 content except where marked **R3**. Sources, owners and affected steps are listed with each.

**D01 — Pilot countries.** OPEN for the list; the rest is DOCUMENTED (TD §1, §3 corrections; BP §7). Country never gates guidance; outside the list or unknown, the safety route gives general emergency advice and no unverified number. Affected: F01-S04, F01-A04, F03-S02, F03-A01, F03-A02. **R3:** D44 depends on it.

**D02 — Safety event with storage off.** DOCUMENTED, TO CONFIRM (TD §4 "Storage off, stated exactly" keeps it; the same section lists it for founder and legal review). **R3:** the local queue (F03 §8.1) and D40(b) depend on it. Affected: F01-S03, F03-S03, F03-A06, F06-S02, F06-A13.

**D03 — Reply deadline.** DOCUMENTED (10 s; TD §5). **R3:** split into budgets with reserves (SR-22). At expiry: input check hit → safety response; input check incomplete → unavailable; composed but unverified → unavailable (C30). Affected: F02-X13, F03-X09.

**D04 — Retry cache with storage off.** DOCUMENTED (TD §4: in memory, 15 minutes). **R3:** contents specified in SR-05; replay subject to G2. C31 stays open.

**D05 — Safety assessment failure.** DOCUMENTED (TD §6). Wording is the clinical reviewer's.

**D06 — Retention period.** OPEN (BP §5 starting point 12 months; C24).

**D07 — 12–15 band.** DOCUMENTED (off until its own safety review; TD §1).

**D08 — Plans without goals.** **APPROVED 16 Dec 2026** with the §3 wording (founder: "D08, approve"). Was: DOCUMENTED, TO CONFIRM (TD §3 "Advice, plan and goal"; open items).

**D09 — Structured records after text expiry.** DOCUMENTED (TD §4 "What expires when"). Free text inside structured records is D36. **R3:** label retention clarified in SR-05.

**D10 — Turning storage off or on.** **Narrowed 16 Dec 2026** by the founder's "storage required" decision (§2; `docs/spec-change-log.md`). For the pilot, storage must be on to use the app; turning it off offers deletion and stops the app until it is on again. What remains open is the exact flow and wording for turning storage off, and whether any data is kept if the parent does not choose deletion. The text below is the earlier position, kept for history. OPEN for: (a) existing plans and goals; (b) queued check-ins; (c) default at sign-up; (d) whether turning off deletes anything; (e) whether storage-off context reads earlier stored records. **R3:** both directions and in-flight operations are now specified in SR-05 using these defaults: (a) plans paused; (b) check-ins held; (c) neither option preselected; (d) nothing deleted; (e) child profile only. The off→on persistence boundary is a specification rule, not part of D10: it follows from the TD's promise that session memory is never written. Carry-forward is D39.

**D12 — Confirmation of Talk corrections; automatic pause.** OPEN. The flows use the recommended behaviour as a conditional branch (F02-A07, F02-A09, F04-A12).

**D13 — Continuity with storage off.** **SUPERSEDED for the pilot, 16 Dec 2026:** the app has no storage-off mode, so there is no storage-off session memory (founder: "Yes, storage required"; `docs/spec-change-log.md`). Revisit only if storage-off returns after the pilot. Was: DOCUMENTED, TO CONFIRM (TD §4 open items). **R3:** session memory contents itemised in SR-05 and SR-20 §1.

**D14 — Changed replies after verification.** OPEN. **R3:** the specification uses the stricter replacement path (SR-20 §4): code checks plus a fresh call D, otherwise unavailable. D14 asks whether to allow an exception; the recommendation is no exception. Affected: F02-X07, F02-X09, F02-X10, F03-S08.

**D15 — Staff role separation.** OPEN. **R3:** narrowed to "every contributor" (DR-20). A rule on the last editor alone would let an author approve after someone else's typo fix. Policy, the contributor data and F07-AC04 now agree.

**D17 — Supersession versus withdrawal.** OPEN. **R3:**
- Reason classes: `superseded_minor`, `superseded_material`, `safety`, `evidence`, `error`, `expired_unclassified`, `expired_no_change`, `expired_material`.
- Who classifies: the reviewer who withdraws, or who approves the replacement, proposes the class. A clinician confirms `safety` and `evidence`. The publisher confirms the rest at publication.
- Reclassification is a recorded reviewer decision. A move to a material class generates the family notices at that moment.
- Expiry withdrawals start as `expired_unclassified`: no family notice until classified.
- **Until D17 is decided**, every withdrawal counts as material for replay (G2) and the history notice. Expired-unclassified sends no family notice.

Affected: F07-S07, F07-S09, F07-S10, F04-A17, F05-A03, SR-09 G2.

**D18 — Safety check on parent text outside Talk.** OPEN. **R3:** SR-19 defines what happens on a hit: activating operations activate nothing; recording operations save the record. Affected: F04-S02, F04-S07, F04-S10, F05-S05, F01-A08.

**D20 — Relevance floor under time pressure.** OPEN (TD §3 corrections; TD §5).

**D21 — Combining cards.** OPEN. **R3:** fixtures FX05c and FX05d now test the incompatibility guard (C-finding in flow-audit).

**D24 — Child identification.** OPEN. **R3:** the alias rule needs both signals; neither alone changes the selection (SR-07 §5).

**D25 — Safety tier beyond one conversation.** DOCUMENTED default (per conversation; BP §7, TD §3). **R3:** the evaluation is now D40.

**D26 — Content expiry and reaffirmation.** OPEN (BP §8 "unpublished" is not a state; no reaffirm operation exists).

**D27 — Staff view of safety and adverse data.** OPEN (C12). **R3:** generated-output flags added to the operations views.

**D29 — Goal wording.** OPEN.

**D30 — Safety route structure left to the reviewer.** OPEN. (a) Guidance while a tier is held; (b) shared-device history; (c) in-app follow-up after a safety event; (d) the safety line on rejections. **R3:** (d) is now required by the specification (SR-17); the wording is the reviewer's.

**D31 — Child-level deletion.** OPEN.

**D32 — Deletion records and backups.** **APPROVED by the founder 16 Dec 2026** with the §3 wording ("D32, approve"). Engineering-lead and legal confirmation are still required before launch. Deletion is never switched off: the founder's note about control concerns the storage switch (D10). Was: OPEN. **R3:** the local queue's deletion check depends on it (F03 §8.1). **R5:** deletion records must be kept at least `P_SAFETY_QUEUE_MAX_AGE` (D48); the process checks this at startup.

**D33 — Sign-up attestations and consent items.** OPEN. No legal conclusion is drawn.

**D34 — Tag override across codebook changes.** OPEN.

**D35 — Which call gets the single retry.** OPEN (TD §5).

**D36 — Free text inside structured records.** OPEN (C32).

**D37 — Runtime exemption for fixed reviewed templates.** NEW, OPEN.
- Sources: BP R2 ("every proposed reply") and R3; TD §5 (the output check covers the whole assembled reply), §6 (safety responses bundled).
- Why it matters: without it, an acknowledgement, a which-child question or a not-covered notice cannot be sent when call D is down, even though it contains no generated text.
- Documented without D37: safety responses, the unavailable response, and the reviewed general response when search is down.
- **R4:** narrowed. Covered: K2, K4, K5, K7, K8 in SR-20 §5. Not covered: the correction preview (K9), which contains the parent's words, and any text with a model addition. Revision 3 listed the reviewed general response and not-covered notices as documented exemptions citing BP §12; that section only says what to send when search is down, when the model is still available, so it is not evidence for a model-free exemption.
- Recommendation: approve for the covered rows. Trade-off: those templates rely on human review alone at runtime. Model additions are never covered.
- Until decided, these templates pass call D and fail closed.
- Affected: SR-02 item 4; SR-20 §5; F02-A06, A07, A09, A25.

**D38 — Withdrawal during delivery.** NEW, OPEN.
- Sources: BP §8 ("a withdrawn item stops being selected at once"); TD §4.
- Why it matters: SR-09 G1 and G3 close the commit-time race with advisory locks, and G2 re-checks just before delivery. A withdrawal that commits during the final network write can still reach the parent. No protocol removes this, because delivery is not part of a transaction.
- Consequence if approved: the parent may see advice withdrawn moments earlier. It is marked "withdrawn" from the next read, a plan cannot be accepted on it (G3), and replays withhold it (G2).
- Consequence if rejected: no current design meets it. It would need delivery to be confirmed and then retracted, which the sources do not provide.
- Test: F02-AC41.
- Recommendation: approve.

**D39 — Opt-in carry-forward of an unsaved conversation.** NEW, OPEN. Recommendation: not in the pilot; the persistence boundary in SR-05 applies. Trade-off: a parent who turns storage on mid-conversation starts afresh. A carry-forward would need its own consent screen and a stored copy of text the parent chose not to save.

**D40 — Safety-state lifetime.** NEW, OPEN. Replaces the evaluation under D25. The documented default (per conversation; session memory with storage off; lost on restart, C31) stays in force until this is decided. **R5:** queue replay restores a concern as active state only within the lifetime in force at replay; otherwise it is recorded as history only (F03 §8.1).

| | (a) Across new conversations, storage on | (b) Restore after a restart | (c) Across a storage switch |
|---|---|---|---|
| Scope | Per family and affected person (child id, the parent, or other), per trigger code | Per conversation (storage on); per session within its 30-minute window (storage off) | The open conversation's or session's state, into the next one |
| What is carried | Codes only: trigger, affected person, currency, tier, provenance event ids, open question key. **No text** | Rebuilt from safety events in per-family sequence order, including lowering and resolution events | Codes only |
| Expiry and resolution | Ends at `P_SAFETY_CONCERN_TTL` (value from the reviewer) or by a resolving answer to a reviewed safety question in any conversation. An expired concern is never restored silently: it is dropped and the drop is logged | Not restored if past the conversation's or session's lifetime. Marked "restored without context", so it cannot be lowered until the reviewed question is asked again (SR-20 §1) | As (a) for storage on. With storage off, nothing outlives the 30-minute session |
| Event ordering | Per-family monotonic sequence on safety events; the latest state per trigger wins; lowered and resolved are events too | Same | Same |
| Access and deletion | Safety module only; staff via D27 projections. Deleted with the account; child-level deletion removes concerns about that child (D31) | Same | Same |
| Database outage | Treated as `context_status: unavailable` | Restore waits; the context is unavailable meanwhile | Same |
| Interaction with the 30-minute promise | Storage on only. Never applied to storage-off sessions beyond 30 minutes | The storage-off restore uses a session identifier that **is linkable to the family**. It is not anonymous, and the storage screen must say so | With storage off, nothing outlives the session |

Recommendation: approve (a), (b) and (c) as shown. Trade-off: more durable sensitive state, against losing safety continuity when the parent opens a new conversation or the service restarts. A restored tier alone never restores the context needed to interpret the concern.

**D41 — What counts as an ignored check-in.** NEW, OPEN (BP §10 "Two ignored messages"). Recommendation: only displayed-then-expired (SR-15). Trade-off: a parent who never opens the app never triggers the pause, but they also see no prompts.

**D42 — A child turning 16.** NEW, OPEN.
- Documented: guidance is for 5 to 15 (BP §2), so guidance stops.
- Open: records, plans, goal and prompts.
- Recommendation: as the §3 wording.
- Trade-off: keeping records of a child outside the cohort, against deleting a parent's records without asking.
- Affected: F02-A26, F04-A18, F01-S08, F06-A14.

**D43 — Adverse-report escalation and provisional suspension.** NEW, OPEN. Proposed process; no numeric clinical threshold is set here.

| Element | Proposal |
|---|---|
| Severity | S1: a "made worse" report whose note triggered the safety route. S2: "made worse" with no safety hit. Not adverse: "no real change" (counted in aggregate only) |
| Duplicates | The per-family card exclusion (DR-04) is unique per family and card, and a report is emitted only when that exclusion is created. One family therefore produces one report per card unless a reviewer reinstates the card for that family |
| Review urgency | S1 within `P_ADVERSE_URGENT_REVIEW_HOURS`; S2 within `P_ADVERSE_REVIEW_DAYS`. Values set by the clinical reviewer |
| Provisional suspension | A serving hold on the card (DR-19), reversible, unlike withdrawal: automatic on any S1, or when S2 reports come from `P_ADVERSE_SUSPEND_COUNT` distinct families. Only a clinician lifts it, with a recorded reason |
| Scope across versions | The hold covers every version of the card unless the clinician limits it to named versions |

**R4 — amendments:** one report per family and card, found through the exclusion row (DR-24). An amendment updates it; severity only rises automatically, with a history entry; the review target and the hold rule are re-evaluated from the escalation time (F04-A29).

Until D43 is decided: no automatic hold; reports go to the queue; a reviewer can withdraw. Release is blocked until it is decided (§3a). Affected: F04-A11, F07-S13, SR-11 §2.

**D44 — Recruitment market and language evaluation.** NEW, OPEN.
- Sources: BP §2 (English only, global); project direction (Pakistan second priority); D01.
- Recommendation: decide explicitly. If Pakistani parents are recruited, the safety test sets (BP §11) must include Roman Urdu and mixed-language messages, with harmless expressions that resemble risk words to measure false alarms. Guidance stays English; no multilingual guidance is promised.
- Affected: F03-A09, build-order §4.

**D46 — Single API process and drain-then-start deployments.** NEW, OPEN. Raised by Revision 4 finding 1.
- Why: the ordering guarantee G7 — no routine reply delivered as current after a safety response — relies on an in-memory epoch that is raised before the safety response is sent. That is the only way to keep the safety response free of storage delays (R3). The epoch is process-local.
- Evaluation: SR-17 §8 covers concurrent requests, the background worker, deployment overlap and what restart loses.
- Recommendation: approve.
- Consequences: a deployment gap of up to `P_DRAIN_TIMEOUT_S` with no server-side safety route, during which clients show the bundled safety lines; storage-off memory and the retry cache are lost on each deploy (C31).
- Alternative if rejected: write the durable fence **before** delivering the safety response. That delays safety responses on database slowness, which R3 forbids.
- Affected: SR-09 G7, SR-17 §6, §8; F02-X22; F03-S03; F04-S04. Blocks: Launch.
- **R5:** approving D46 does not settle the two gaps found in Revision 4. The pending rule (SR-17 §6) covers requests admitted after a detection; D47 covers a stop before the queue entry is flushed. Band switches are read only at process start (SR-17 §8).

**D47 — Crash window between a delivered safety response and its durable record.** NEW, OPEN. Raised by Revision 5 issue 1.
- Why: SR-17 §6 writes the queue entry in the background, in parallel with delivery, so a stop after the response is written and before the flush loses the event. The in-memory epoch and pending record are lost with it.
- What is recovered: a stop before the response is fully written (the client retries and the message is detected again); a stop after the flush (replayed before routine admission).
- What is lost: a stop inside the flush. Window: one small append, not measured (IR-06). Signal: `unclean_restart` at startup says a loss may have happened; it recovers nothing and identifies no event.
- **R6:** options A to D are compared in §3b.
- Options: (a) accept the window (recommended for the pilot); (b) add a signed receipt the client returns on its next request, so the server can record a missing event (closes the window when the client survives; a new endpoint and a signing key); (c) flush before delivering (closes the window; rejected, because the safety response would wait on disk, against R3).
- Affected: SR-17 §6; F03-S03, X17; F03-AC37. Blocks: Launch.

**D48 — Local safety-queue retention and expiry loss.** NEW, OPEN. Raised by Revision 5 issue 3.
- Why: Revision 4 kept unreplayed entries indefinitely and called it an engineering correction. That conflicts with the deletion promise (F06) and with deletion records that were only required to outlive `P_SAFETY_QUEUE_MAX_AGE`.
- Proposed: a hard limit `P_SAFETY_QUEUE_MAX_AGE`, no longer than the deletion period; deletion records kept at least as long (checked at startup); deletion removes queue entries directly (F06-S08); an entry reaching the limit unreplayed is destroyed, counted and alerted (F03-X18).
- Trade-off: an outage longer than the limit loses safety records for the affected families, against holding sensitive records beyond the deletion promise.
- Separately, replay records every surviving event as history but restores it as active safety state only within the lifetime in force (F03 §8.1; D40).
- **R6:** expiry, deletion, replay and prolonged outage are specified together in F03 §8.2, which names every permanent loss: max-age expiry, outages longer than the limit, corrupt entries, a queue-write failure followed by a restart, and loss of the volume.
- Affected: F03 §8.1, X18; F06-S08, A15; D32; P13. Blocks: Launch.

**D49 — Plan confirmation point for safety state.** NEW, OPEN. Raised by Revision 5 issue 4.
- Why: G3 cannot make a plan eligible at commit against in-memory safety state without making the safety response wait (R3). Database-held conditions and the band switch are enforced at commit; safety state is checked at the confirmation point, just before commit.
- Behaviour if approved (**corrected in R6**): an urgent or emergency detection between the confirmation point and the post-commit check leaves the plan **saved with check-ins on hold**, and the parent is told "Saved. Check-ins for this step are paused for now." (F04-A30). Revision 5 told the parent the plan was not saved while it existed; that is withdrawn. A lower tier does not hold plans (D30a default). Every interleaving and its outcome: F04 §5.1, I1 to I7.
- Alternative: commit plans in a `confirming` state and activate them only after a second check (smaller window, never zero, and a second transaction per plan).
- Affected: SR-09 G3; F04-S04, §5.1, A24, A28, A30; F04-AC41, AC48–AC54. Blocks: Launch.

**D45 — Accessibility target.** NEW, OPEN (C38). Recommendation: WCAG 2.2 level AA as the target, verified before launch. No conformance claim until verified. Affected: SR-23.

**D51 — Answered questions.** Approved in principle, 21 December 2026 (§2). Record the answer including declined. Reuse only for the same family, child, incident, fact and question version while current. Declined supplies no fact. Expiry, replacement, repeat questions and safety exceptions remain open for founder approval before implementation. Affects DR-27, F02-A10, F03-S10 and F03-A05. For building only, asking again is settled in §2 (30 Dec) and facts mentioned without being asked in §2 (31 Dec); D51 itself stays open.

## 5. Closed decisions

| ID | Was | Closed by |
|---|---|---|
| D11 | Per-plan check-in consent | TD §3: a plan records whether a check-in is wanted. **R3:** not reopened. The control's default position follows BP §9 ("on by default"); the per-plan choice and the default position are separate (F04-S03) |
| D16 | Safety-response publication path | TD §3 corrections |
| D19 | Intents needing deferred features | TD §3 |
| D22 | Placeholder marker | TD §4. **R3:** extended to every asset type by SR-18 as a specification rule |
| D23 | Routine reply when the write fails | TD §3 corrections |
| D28 | Web pilot separate from the 2×2 experiment | BP §11 |

## 6. Source conflicts

### Open

| ID | Conflict or gap | Sources | Resolution in the specification | Patch or decision |
|---|---|---|---|---|
| C12 | Staff are to read the safety log; the staff role cannot read the family schema | BP §7, §12; TD §4 | Operations projection | D27 |
| C15 | Version markers missing or inconsistent | BP header; TD header | — | Founder |
| C24 | "Choose retention settings" against "one storage choice" | TD §3, §4 | Fixed period | D06 |
| C25 | No intent for disagreeing with the guidance | BP §7 | Treated as a decline (F02-A11) | — |
| C29 | Stale tables inside the TD | TD §3, §4, §6, §7 | Specification uses the corrected forms | P01, P05–P09 |
| C30 | Output-check timeout: "cannot answer now" (§5) against "reviewed fallback" (§6) | TD §5, §6 | Follows §5, which the TD calls the single authority | P03 |
| C31 | Session memory, retry cache, storage-off safety state, the R4 family safety epoch, and the R5 pending safety records and consent cache live in one process's memory | TD §4; BP §7 | One API process with drain-then-start deployments (SR-17 §8); loss on restart is logged and counted, and the durable queue is replayed before routine admission | D46, D47 |
| C32 | Free text inside structured records versus the shelf life on raw text | BP §5; TD §3, §4 | — | D36 |
| C33 | No `cancelled` job state | TD §6 | Added (SR-16) | P05 |
| C34 | **R3:** Talk next-step types: the JSON lists `goal | checkin | question | none`, the text uses `try` | TD §3 | `try | question | none`; goals only in F04 | P01 |
| C35 | **R3:** context builder "then search over the family's own records" against "not by searching old text" | TD §3, §5 | Structured-record lookup only (SR-08) | P10 |
| C36 | **R3:** a check-in job "unique per plan" against further check-ins on the same plan | TD §6; BP §10 | Unique per plan occurrence (SR-15) | P04 |
| C37 | **R3:** "A safety flag on the assembled reply → the safety response for that tier" lets an unsafe model sentence create a family emergency | TD §5 | Three bases (SR-20 §3) | P02 (safety; needs approval) |
| C38 | **R3:** no accessibility requirement in any source | BP; TD | SR-23 criteria | D45 |
| C39 | **R3:** after text expiry "tags are frozen" against "history is tagged again" on codebook change | BP §5 | Event type frozen; code-derived areas follow the current mapping (SR-05) | P14 (Blueprint clarification) |
| C40 | **R3:** a second message gets 409 with no safety assessment, against R2's check on every incoming message | TD §3 corrections; BP R2 | Rules always run (A3), then the safety lane before the 409 (SR-17) | P11 (safety; needs approval) |
| C41 | **R3:** the processing slot row and the conversation safety context are not in TD's storage tables | TD §4 | Listed in SR-05 | P09 |

### Closed

C01–C11, C13, C14, C16–C23, C26–C28: as revision 2 (24 items; C16 was never a conflict). No closed item was reopened.

## 7. Conditional branches in the flows

| Decision | Steps drafted conditionally |
|---|---|
| D08 | F02-S14, F02-H01; F04-S01 to S08 |
| D10 | SR-05; F01-S03; F02-A22; F04-A19; F06-S02, F06-A02 |
| D12 | F02-A07, F02-A09; F04-A12 |
| D13 | SR-05; F02-A22; F03-A06 |
| D14 | SR-20 §4; F02-X07, X09, X10; F03-S08 |
| D15 | F07 §4, F07-S06 |
| D17 | SR-09 G2; F07-S07, S09, S10; F04-A17; F05-A03 |
| D18 | SR-19; F04-S02, S07, S10; F05-S05 |
| D24 | SR-07; F02-A02, A03, A25 |
| D30 | F03-S05, A10, X10 |
| D36 | SR-05; F05-A02; F06-S04 |
| D37 | SR-02, SR-20 §5; F02-A06, A07, A09, A25 |
| D38 | SR-09 G2; F02-X09 |
| D40 | SR-05; F03-A06, A07; F06-S02, S03 |
| D41 | SR-15; F04-A14 |
| D42 | F02-A26; F04-A18; F06-A14 |
| D43 | SR-11; F04-A11; F07-S13 |
| D44 | F03-A09 |
| D46 | SR-09 G7; SR-17 §6, §8; SR-24 §2; F02-X22, A27; F03-S03, X20; F04-S04 |
| D47 | SR-17 §6; F03-S03, X17 |
| D48 | F03 §8.1, §8.2, X18, X19; F06-S08, A15; SR-24 |
| D49 | SR-09 G3; F04-S04, §5.1, A24, A28, A30 |

## 8. Proposed source patches

None of these has been applied; the sources are unchanged. "Engineering correction" patches align a table with text the TD already contains. Patches marked **needs approval** change safety, retention or permissions behaviour, which TD §7 reserves for the founder.

| ID | Document and section | Current text | Proposed text | Kind |
|---|---|---|---|---|
| P01 | TD §3, reply JSON and "The next step carries what the screen needs" | `"next_step": { "type": "goal \| checkin \| question \| none", … }` and paragraphs for types goal and checkin | `"next_step": { "type": "try \| question \| none", … }`. Replace the goal and checkin paragraphs with: "Type try carries the reply id, child id, action text, card versions, permitted adaptations and whether a check-in may be offered. Goals are created from the Goal screen; a check-in is chosen when a plan is accepted." | Engineering correction (C34) |
| P02 | TD §5, decision table, first row | "A safety flag on the assembled reply \| No card. The safety response for that tier" | Three rows: "A safety concern supported by the parent's words, with a verified span \| No card. The safety response for that tier"; "Model-written text flagged as unsafe or unsupported \| Model-written text dropped; the replacement path; the family's tier is not changed"; "Reviewed text unsuitable for this family \| No card. The reviewed fallback" | **Needs approval** (C37); founder's direction for building only, 28 Dec (§2) |
| P03 | TD §6, failure table, "The output check fails or times out" | "The reply is not sent, and the parent gets the reviewed fallback" | "The reply is not sent, and the parent gets the reviewed message that the app cannot answer now" | Engineering correction (C30) |
| P04 | TD §6, "Job states and crash recovery" | "A check in prompt, for example, is unique per plan." | "A check in prompt, for example, is unique per plan occurrence, and a plan has at most one open occurrence." | Engineering correction (C36) |
| P05 | TD §6, "Job states" | "A job is queued, running, done or failed." | "A job is queued, running, done, failed or cancelled. A worker confirms its job is not cancelled before writing its effect, and a cancelled job is never queued again." | Engineering correction (C33) |
| P06 | TD §6, "Background jobs" | "The first release has four job types:" | "The first release has five job types: … and run tagging deferred under time pressure." | Engineering correction (C29) |
| P07 | TD §7, Tasks table, T2 | "Both schemas, migrations, roles and row level security" | "All three schemas, …" | Engineering correction (C29) |
| P08 | TD §3, request table, `POST /checkins/{id}/answer` | "Optional helped, barrier, help_level and note" | "Required tried: yes, partly, no, no opportunity or skipped; a client key. Optional follow-up fields feasible, what happened, helped, made worse, barrier, help level, decision and note, saved as an amendment" | Engineering correction (C29) |
| P09 | TD §4, "What is stored under each setting" and "Storage off, stated exactly" | Table rows as current | Add row "Plans: Available \| Not available"; add to "Held only in passing": "the processing slot row (no content) while a message is processed"; add to both columns: "Conversation safety context: codes only, no text" | Engineering correction (C29, C41); the storage-screen wording is **needs approval** (D13) |
| P10 | TD §5, context builder table, row two | "Links from open plans and check ins, then search over the family's own records" | "Links from open plans and check ins, then a lookup over the family's structured records; never a search over message or reply text" | Engineering correction (C35) |
| P11 | TD §3, "Corrections from the flow review", the 409 bullet | "A second message sent while one is processing gets 409 in_progress, and the client keeps the text." | "A second message sent while one is processing first gets the deterministic safety rules and a safety-only model assessment. A hit gets the safety response; otherwise 409 in_progress with reason other_message, and the client keeps the text." | **Needs approval** (C40); founder's direction for building only, 28 Dec (§2) |
| P12 | TD §4, table row `reply_context` | "The ids of the records the context builder showed the model" | "The ids and versions of the records …" | Engineering correction |
| P13 | TD §6, failure table, family database row | "The safety event goes to a local durable queue, ids only, and is replayed later" | Add: "Every safety detection also appends its event, ids and codes only, to an append-only queue on durable local storage, in the background and without delaying the safety response. Replay runs in detection order before routine processing resumes for affected families; it skips events already recorded, applies the deletion and consent rules recorded with each entry, always records the event as history, and restores it as active safety state only within the safety-state lifetime. Entries are removed when recorded, when the family is deleted, or at the hard limit P_SAFETY_QUEUE_MAX_AGE, when the loss is counted and alerted" | **R5:** depends on D47 and D48; not an engineering correction. The host requirement is a T1 item |
| P14 | BP §5, "Raw text has a shelf life" | "…tags are frozen at their last version…" | "…the event type is frozen at its last version; SPICES areas derived by code follow the current reviewed mapping, and the view marks the date its categories changed…" | **Needs approval** (Blueprint; C39) |
| P15 | TD §3, "Errors" | Error shape with code, message, retry_after | Add "and, for 409 in_progress, a reason: same_message, other_message or superseded" | Engineering correction |
| P16 | TD §1, "Content gate" | "Every card carries a status. Placeholder cards are marked PLACEHOLDER_UNREVIEWED…" | Append: "Every reviewed asset — cards, bundled responses, referral contacts, questions, templates and deterministic rules — carries placeholder, synthetic and approval metadata. A production build fails on any placeholder, synthetic or unapproved bundled asset; runtime serving refuses such rows." | **Approved** by the founder 28 Dec (§2); not yet applied to the TD |
| P17 | TD §6, "Running the service" | (no text on process count or deployment) | Add: "The pilot runs one API process that admits messages and one worker. A deployment drains the old API process before the new one admits messages. A safety detection raises an in-memory family epoch before the safety response is sent, and routine replies check it immediately before delivery." | **Needs approval** (D46); founder's direction for building only, 28 Dec (§2) |

## 9. Not decided here

- Safety criteria, trigger codes, tier resolution rules, every `[REVIEWER_COPY]` text, and every referral contact: the clinical reviewer (BP §14). Whether a reviewer has been appointed is not known from the documents.
- Legal conclusions on consent, retention, provider terms, backups and records of children who age out: none is drawn.
- Success thresholds for the web pilot (TD open items).
- Numeric values for every parameter except those the sources give (10 s, 15 min, 30 min, 3 per week).
