# Parenting Companion Blueprint v2

Nov 16, 2026 · @Raza

This blueprint describes the agreed app: a companion for parents of children aged 5 to 15, in English, with three destinations called Talk, Activities and Journey. The engine selects reviewed content and records what families report. It never scores or ranks the child.

**Status:** draft v2.1, 16 November 2026. This is a design specification and is not yet ready to build from. Items marked "to specify" and the open decisions in section 14 must be settled first.

## How to use this document

| If you are a | Read first |
| --- | --- |
| Developer | Sections 4, 5, 7 and 12, then the requirements register in section 13 and the separate Technical Design document |
| Content author or reviewer | Sections 3, 6 and 8 |
| Product owner | Sections 1, 2, 9, 10 and 14 |
| Tester | Sections 11 and 13 |

Three words carry fixed meaning. **Must** marks a requirement that is covered by a test. **Should** marks a default that is broken only with a recorded reason. **Open** marks something not yet decided, listed in section 14.

| Term | Meaning |
| --- | --- |
| Card | A reviewed unit of guidance: explanation, suggested wording and one action, with its applicability rules |
| Moment | One reported incident or observation, stored with its reporter and its source |
| Source report | The parent's own words, kept apart from every label the engine derives |
| Household profile | Standing family context the parent approved, used to choose and adapt cards |
| Check in | A one tap question about how a step or activity went |
| Safety route | The path that replaces routine content with a reviewed response matched to severity |
| Portrait | The optional overview of the six SPICES areas inside Journey |
| Gap log | The list of requests no card could answer, used to plan new content |

## 1. Product definition

The app is an evidence informed parenting companion for parents of children aged 5 to 15, launching in English for a global audience. It combines psychological and sociological perspectives with SPICES based learning experiences. Children take part offline through their choices and reflections and do not use the app directly. It is not a medical or diagnostic product.

The interface has three destinations: Talk, Activities and Journey.

| Area | What it does |
| --- | --- |
| Talk | Text conversation with an immediate, bounded explanation, suggested wording and one practical action. Clarification is optional and no questionnaire comes before help. Gives age related context where relevant and supported. Covers behaviour, emotions, relationships, school, digital life and everyday wellbeing. Helps parents manage frustration and repair difficult interactions. Adapts suggestions to time, resources, cultural context and caregiver expectations, within reviewed guidance. |
| Activities | Low preparation, age appropriate experiences mapped to the Social, Physical, Intellectual, Character, Emotional and Spiritual areas, open at any time. Goals arise from family concerns or the child's interests, a few at a time. Children can propose activities at any age, with suitable adult support. Each activity follows plan, do, reflect. Optional badges recognise completed activities or explicit family goals, never a SPICES level. Spiritual activities accommodate family beliefs and the child's perspective. |
| Journey | Records strategies tried, outcomes the parent reports, positive moments and observations tied to a specific goal. Optional one tap check ins, on by default, replace journaling. Shows patterns linked to their underlying observations, without claiming causation. Tracks active goals against their explicit criteria across repeated observations, noting the help the child needed only where that is relevant. |
| SPICES Portrait | Inside Journey. Optional overview with six cards. Each card first shows a reported strength or interest and an active goal where available. Expanded cards show dated examples, the child's relayed perspective, an optional activity and "Based on" records. Missing information stays unknown, not a deficit. |
| Story examples | Optional "See an example" cards after relevant answers, never on urgent or safety replies. Each is labelled as a published case study, a memoir account or a fictional illustration, and gives context, the lesson illustrated, important differences and the source. Stories come from a reviewed library. The app never invents quotations, motives or outcomes for real people. Stories illustrate guidance and do not establish that it works. |
| Onboarding and collaboration | Optional opening questions capture interests, a recent positive example and a current concern. Parents choose which plans or summaries to share, and recipients can read a plain message version with no account. Summaries for teachers or professionals are approved by the parent and labelled as reported by the parent. |

**Portrait rules**

- Every entry carries its source: "Child said, as reported by parent", "Child chose", "Parent noticed" or "App's suggested SPICES area". The SPICES area is the only thing the app infers, and the parent can change it.
- The word "progress" appears only against an explicit goal. Dated examples alone are history, not growth.
- The screen carries this note: "This portrait summarises what you have shared. It is a partial view, not a developmental assessment. Suggested opportunities do not mean your child is behind."
- No inferred personality labels, overall SPICES scores or rankings against other children without an appropriate validated measure.

**Data rules.** Collect the least information needed, including only the age precision required. Define retention limits, protect stored data, and provide correction, deletion and explicit sharing controls. Records derived from conversation stay inspectable and editable. The research support for guidance is shown separately from the family observations behind personal insights.

## 2. Scope and claims

The engine helps a parent respond to one situation, choose one next step, and keep a record of what the family tried and noticed across the six SPICES areas. It does not assess the child.

- **Cohort:** parents of children aged 5 to 15, served in three age bands: 5 to 8, 9 to 11 and 12 to 15. Every card, activity, story and rule is written per band.
- **Language:** English only at launch, for a global audience. Other languages come later.
- **Channel:** an app with three destinations. The engine sits behind a channel layer, so one pipeline can serve a mobile or a web client.
- **SPICES:** the six areas organise conversations and the choice of balanced activities. They are not measured traits. Scouting itself also tracks personal progression against specific educational objectives, and this app does the same against a family's own goals. What no source supports is turning SPICES into a validated developmental assessment reported by parents.
- **Children:** there are no child logins. The child takes part offline, and their view reaches the app through the parent.

| Age band | Typical topics | What the engine must add for this band |
| --- | --- | --- |
| 5 to 8 | Routines, homework, friendships, big feelings | School context fields |
| 9 to 11 | Screens, peer pressure, independence | Online safety cards; the child's own view recorded when offered |
| 12 to 15 | Mood, privacy, conflict, puberty, social media | Wider safety protocol; a teen privacy rule; its own evidence review |

The evidence is uneven across bands. The WHO recommendation on social learning programmes covers ages 2 to 10, and Ka

minski et al. studied ages 0 to 7. The 12 to 15 band cannot reuse that base. For that band the engine never suggests covert monitoring and prompts the parent to include the child's own view.

| The engine may say | The engine may never say |
| --- | --- |
| "You noted shared play on 3 occasions this month." | Growth scores, levels, percentiles or comparisons with other children |
| "Goal: bedtime without a fight. Reached on 4 of 5 school nights." | "His self control has improved." |
| "Common reasons at this age include..." | "He did it because..." |
| "Nothing is recorded in this area yet." | "You are neglecting the emotional area." |
| "Built from reviewed guidance." | "Clinician reviewed answer", unless a human reviewed that answer |
| "If you are worried about safety, here is who to contact." | "This is safe." |

## 3. Scientific foundations

Each framework does one job. None of them validates the engine; only your own testing does.

| Job | Foundation | How the engine uses it |
| --- | --- | --- |
| Content backbone | Social learning parenting programmes ([WHO guideline, 2022](https://www.who.int/teams/social-determinants-of-health/violence-prevention/parenting-guidelines)) | The guidance cards are built on these programmes' methods |
| Which ingredients matter | [Kaminski et al., 2008](https://doi.org/10.1007/s10802-007-9201-9) | Prioritise positive interaction, emotional communication, consistency, and practice with the parent's own child |
| Parent follow through | COM-B (Michie, van Stralen and West, 2011) | When a step was not tried, ask whether the barrier was capability, opportunity or motivation |
| Describing card ingredients | Behaviour Change Technique Taxonomy v1 (Michie et al., 2013) | Each card lists its techniques, such as action planning or behavioural practice |
| Child choice and motivation | Self-Determination Theory (Ryan and Deci, 2000) | Activities are chosen or proposed by the child; recognition supports choice, competence and connection |
| Progress on family goals | [Goal Attainment Scaling](https://pmc.ncbi.nlm.nih.gov/articles/PMC10965877), as reviewed by Cheema et al. (2024) | An influence only. The app does custom goal monitoring against criteria the family set. It does not use the formal five level scale, so it must not be described as Goal Attainment Scaling |
| Learning from examples | Social learning theory (Bandura, 1977); vignette based parenting programmes | Story examples show a response being used. They illustrate guidance and never stand as proof |
| Measurement quality | AERA, APA and NCME Standards (2014); COSMIN | Validate each interpretation; do not sum unrelated indicators; no score without a validated measure |
| Question wording | Cognitive interviewing | Test the opening questions and check in questions with parents before use |
| Optimisation | Multiphase Optimization Strategy; factorial trials | The later feature experiment is a 2x2 factorial, not a single arm launch |
| Organising layer | SPICES | Six areas that organise conversations and the choice of balanced activities |

**The sociological lens.** Each explanation looks at the child and at the setting around the child.

| Concept | Source | What the engine asks or notices |
| --- | --- | --- |
| Settings and transitions | Bioecological model (Bronfenbrenner and Morris, 2006) | Where and when the behaviour happens: home, school, with whom |
| Parenting logics shaped by class and schooling | Lareau, Unequal Childhoods (2003) | How structured the child's week is, and who decides |
| Family models across cultures | Kagitcibasi, family change theory | How the family balances closeness with independence |
| Social capital | Coleman (1988) | Which adults and peers the child can rely on |
| Family as a system | Family systems theory | Who else responds to the behaviour, and how |
| Pressure on the household | Family stress model (Conger) | Whether money, work or time pressure is shaping the parent's responses |

Rows without a link are cited from memory and were not checked again for this document.

Two limits apply to this evidence. Kaminski et al. studied whole programmes for children aged 0 to 7, measured on parenting and externalising behaviour. A component that works inside a programme is not thereby proven as a standalone message, so a card earns the top evidence class only with support for brief or standalone delivery. Activities make no outcome claims, because this product has not tested them.

## 4. Architecture

The engine is one pipeline of five steps between two stores: reviewed libraries it reads from and family records it writes to. A safety route replaces routine content with a response matched to severity. A separate content production pipeline, described in section 8, fills the libraries before anything reaches a parent.

&#91;embedded content: engine architecture · 5 steps, 1 safety route, 2 stores\]

Read the middle row left to right. Both ends of the row can switch to the safety route, so a red flag in the parent's message or in the proposed reply withholds stories and routine activities while support continues. Section 7 splits these five steps into eleven stages.

The six services map onto the picture:

| Service | Where it sits |
| --- | --- |
| Safety layer | The two safety checks and the safety route |
| Guidance service | Select, Assemble and Verify, reading the guidance cards |
| Observation service | Understand, writing to the event log |
| Activity and goal service | The activities library, and the goals held in the event log |
| Story service | The stories library, reached only through a card |
| Memory and reporting service | The event log, and the Journey and Portrait views built from it |

## 5. Data model

Family records are stored only under the parent's consent and retention settings. Where an append only event log is used, it must still support the agreed deletion requirements. Every view the parent sees is recomputed from stored records. When the codebook changes, history is tagged again, not lost, and the parent's view marks the date its categories changed.

| Record | Key fields |
| --- | --- |
| Profile | `family_id`, `child_alias`, `age_band` or birth year and month (the least precise that works), `care_circle`, `caregivers[]`, approved family context, consent flags |
| Moment | `moment_id`, `reporter_id`, `ts`, `raw_text`, `intent`, `entry_type`, `source_label`, extracted fields |
| Extracted fields | `behaviour`, `antecedent`, `consequence`, `setting`, `people`, `frequency`, `parent_response`; each with `source_span` or `unknown` |
| Tagging | `moment_id`, `event_type`, `spices_areas[]`, `facets[]`, `confidence`, `abstained`, `parent_override`, `codebook_version`, `tagger_version` |
| Goal | `goal_id`, `spices_area`, target behaviour in the parent's words, observable criteria, origin (family concern or child's interest), `review_date` |
| Plan | `card_id`, `card_version`, step chosen, parent's adaptation, check in time |
| CheckIn | `tried`, `feasible`, `what_happened`, `helped`, `made_worse`, `barrier`, `help_level`, `decision`, `missing_reason` |
| ActivityRecord | `activity_id`, `chosen_by`, planned, done, reflection in the child's relayed words |
| Story | `story_id`, type, source reference, approved summary, context tags, limitations, reuse permission, linked card ids, reviewer |
| Share | what was shared, with whom, when, the plain message text, revoked flag |
| SafetyEvent | rule ids fired, tier, action taken, reviewer if any, outcome |
| Exposure | Optional, not yet agreed. Every prompt, card, activity and story shown: id, version, time and what triggered it |
| Extraction flags | Which child the message is about; whether the parent saw it or was told; whether a negation was present |
| Conversation state | Open prompts, each with an id, a type, the linked child, moment or plan, and an expiry time |
| Access | Every record carries family, child and reporter ids and a visibility: private, or shared with the care circle |
| Message | Message id, received time, text held under the retention settings, and links to every moment and intent derived from it |
| Moment, added fields | Event time as reported (may be unknown), report time, participants with roles, prompted flag |
| Strength or interest | The statement in the reporter's words, who stated it, when, when last confirmed, and the child it belongs to |
| Household profile field | Value, reporter, approved date, last confirmed date, visibility |

Rules the schema enforces:

- **Observation and inference stay separate.** An extracted field with no quoted source span is stored as `unknown`.
- **Every observation carries its source.** `source_label` is one of: child said as reported by parent, child chose, parent noticed. The app's suggested SPICES area lives on the tagging record and the parent can override it.
- **Missingness is typed.** `missing_reason` is one of: answered, skipped, not observed, no opportunity, not asked, declined. None of these is zero.
- **Reporters stay distinct.** Each caregiver's entries are private by default and never averaged with another's.
- **Minimal identity.** An alias instead of a name, the least precise age that works, no school name, no photos.
- **Generated text is never memory.** Model summaries are displayed, not stored as observations.
- **Closed value lists.** `entry_type` is challenge, positive or question. `barrier` is capability, opportunity, motivation, overloaded, caregiver disagreement or other. `help_level` is with help, independently or not recorded, and is filled only when it is relevant to the goal. `chosen_by` is child proposed, child chose or parent chose.
- **Exposure logging is an open choice.** Where an exposure log is kept, a rise in reports is checked against what the engine asked or suggested.
- **Raw text has a shelf life.** It is kept only with consent, encrypted, for a stated period, 12 months as a starting point. After that only structured fields remain, tags are frozen at their last version, and the record shows that the original words are no longer kept. Whether a short source excerpt may outlive the raw text is an open decision; a kept excerpt is still sensitive text.
- **Replies are matched, not guessed.** Tap replies carry their prompt id. Free text is attached when it clearly answers the one open prompt, and is confirmed with the parent only when it is ambiguous. Unanswered prompts expire and are stored as not answered.
- **One moment can involve several children.** Each moment lists its participants by alias, each with a role, so an interaction between siblings is one record. A goal or a Portrait entry still belongs to exactly one child.
- **Sharing is explicit.** A shared plan holds only what its author chose to share. Revoking a caregiver ends their access inside the app from that point. It cannot reach a plain message that was already sent, and the share screen says so.
- **Records stay correctable.** The parent can inspect and edit any record. A correction or deletion invalidates everything derived from the record: prompts, Portrait entries, patterns, summaries, search entries and caches.
- **Deletion reaches everything.** Deletion removes the app's retained server copies, derived views, search entries and caches, and revokes access inside the app. Copies a parent already sent to someone else cannot be recalled. Deletion at providers and in backups follows a written procedure with a stated timeline, to specify. Encryption keys per child are one way to achieve this and remain an open choice. Removing a single record uses a separate redaction procedure.
- **Adult users only.** A teenager's own view is recorded only with the teenager's knowledge.

Rules added for ordinary conversations and for the household profile:

- **One message, several records.** A message can describe several incidents and carry several intents. Each becomes its own linked record.
- **Two times.** Every moment stores when the event happened, if the parent said, and when it was reported. Patterns use the event time.
- **Prompted or spontaneous.** Every record carries a flag showing whether it answered a prompt from the app.
- **Source and derived stay apart.** The source report is stored separately from every derived label. Each label names the version that produced it.
- **The household profile is retrieved before eligibility checks**, and only the fields the current reporter is allowed to see.
- **Profile fields go stale.** Each carries a confirmed date. Past a set age the app asks the parent to confirm it and stops using it until they do.
- **Caregivers can disagree.** Conflicting accounts are kept per reporter and never merged or averaged. A conflict on a fact a card depends on selects the general version of that card.
- **Age changes are handled.** When a child moves to a new age band, active cards and goals are checked again against the new band.

## 6. SPICES codebook and tagging

The codebook has three levels: about 100 observable event types, about 18 candidate facets, and the 6 SPICES areas. The parent's report is the source record. The event type is the engine's classification of that report, and it can be wrong. Areas group observations for display and for choosing activities.

| Area | Facet 1 | Facet 2 | Facet 3 |
| --- | --- | --- | --- |
| Social | Family connection | Peer play and cooperation | Kindness, conflict and repair |
| Physical | Sleep routine | Eating and mealtimes | Active play and movement |
| Intellectual | Curiosity and creative play | Language and conversation | Schoolwork habits |
| Character | Responsibilities and routines | Honesty and fairness | Persistence and effort |
| Emotional | Expressing feelings | Calming and coping | Confidence and worries |
| Spiritual | Gratitude | Wonder and nature | Faith or values practice chosen by the family |

These are candidate facets to test, not validated scales. Three per area is a starting layout, and review may merge, split or add facets unevenly.

**Mapping matrix.** Event types map to facets through a binary matrix Q, with one row per event type and one column per facet. A 1 means "this event touches this area of life". It does not mean "this area caused it".

- For each event type, two reviewers independently list the facets it touches. Disagreements are adjudicated and chance corrected agreement is reported.
- There are no decimal weights. Weights are added only if they are later estimated from data.
- One event may map to several facets, so one observation can appear under several areas.

Q gives the default facets for an event type. Written context rules can add or remove a facet when the antecedent or setting changes what the event is about, and coders apply the same rules. Uncertain cases are tagged unclear.

**Each facet specification holds:** a definition, what counts and what does not, examples for each age band, the context needed, and the inferences that are forbidden.

**What the parent sees.** A tag appears as "App's suggested SPICES area". The parent can change it, and the override is stored and used to improve the codebook. Intent, event type, safety tier and ranking are interpretations too. The rule is narrower and absolute: no inferred child trait or causal explanation is ever stored as an observation, and the source report stays separate from every derived label.

**Display rules.**

- Hitting, grabbing or lying is shown in neutral words at every age. The engine never frames a child's action as a character flaw.
- Schoolwork is its own facet, so parents can see it apart from curiosity and play.
- The Spiritual area is defined by the family, accommodates the family's beliefs and the child's perspective, can be switched off, and is never a target the engine pushes.
- An area label says what an observation is about. It never says how well the child is doing.

## 7. Message pipeline and safety

Every message in Talk runs the same eleven stages, and each stage has a defined way to fail safely. The parent gets the answer first, and questions come after it.

| # | Stage | What it does | Safe failure |
| --- | --- | --- | --- |
| 0 | Record | Holds the message with a unique id for processing; what is kept afterwards follows the parent's consent and retention settings | A message the engine cannot read gets an honest reply saying so |
| 1 | Safety check, input | Rules plus model checks for red flags, by severity; a separate guard model is an open choice | Any hit switches to the safety route for that severity; stories and routine activities are withheld |
| 2 | Intent | Classifies: help now, give me an idea, share a win, my own hard moment, overloaded, caregiver disagreement, that did not work, correction, reply to an open prompt. One message may carry several intents and several incidents; each becomes its own linked record, and any safety concern is handled first | Unclear intent gets a general answer and one clarifying question |
| 3 | Extraction | Fills the Moment record; every field must quote the parent's words | No quote means `unknown` |
| 4 | Tag | The model proposes an event type from the closed list; code derives facets and areas from Q | Low confidence becomes "unclear" |
| 5 | Context | Retrieves the approved household profile and active goals that this reporter is allowed to see | Stale or conflicting context is not used; selection continues with the general version of each card |
| 6 | Select | Code applies each card's applicability rules; the model proposes a ranking among the eligible cards; returns 1 card, 1 alternative and any story attached to the card | No eligible card means a reviewed general response, a stated limitation, a useful clarifying question and a logged gap |
| 7 | Assemble | Writes the reply from the claims of the selected cards, using the context the engine built for this family; locked parts of a card are copied unchanged and no new claim is added | Wording that cannot preserve the card falls back to the card text alone |
| 8 | Verify and safety check, output | Checks the reply against the card's instructions, exclusions and uncertainty, checks the card fits this family, and runs the safety check on the proposed reply | A fit or safety failure sends no card; the parent gets a limitation or a safety message |
| 9 | Answer and offer | Sends the explanation, suggested wording and one practical action; then selects one relevant next step, such as a clarifying question, "See an example", an activity or a check in; these are not all appended as routine | A decline is recorded, not nagged; an adapted step is checked again against the card's exclusions |
| 10 | Confirm | Confirms delivery and refreshes Journey and the Portrait; the events themselves were written earlier | A write failure retries; nothing is shown as saved until it is |

**Intent decides the path.** Not every message ends in a card and a plan.

| Intent | What the engine does |
| --- | --- |
| Help now | Runs the full pipeline to an answer and one step |
| Give me an idea | Offers activities and asks the parent to let the child choose |
| Share a win | Acknowledges it and records a positive moment; no card |
| My own hard moment | Offers a repair card: what to say now and how to reconnect |
| Overloaded | Acknowledges, pauses open plans and prompts; no card |
| Caregiver disagreement | Offers the script for agreeing one step and takes no side |
| That did not work | Runs the check in path for that plan |
| Correction | Amends the record and cancels prompts that depended on it |
| Reply to a prompt | Attaches to that prompt and resumes its flow |

**Safety tiers.** Severity sets the tier, not the topic. Any topic can be an emergency. The examples in the table are illustrations, not criteria. Each tier has its own reviewed response. The conversation does not hard stop: the app can ask a necessary safety question and keeps supporting the parent.

| Tier | Examples | Engine response |
| --- | --- | --- |
| Emergency | Immediate danger, acute illness, intent to self harm | Reviewed response with emergency contacts for the family's country |
| Urgent | Abuse disclosure, thoughts of self harm, online exploitation | Reviewed response with a verified helpline or service |
| Concern | Developmental regression, eating concerns | Advice to see a suitable professional, with what to mention |

- Every safety message tells the parent what to do now. Urgent guidance is immediate and never waits for human review.
- Human review is promised to parents only once a staffed service exists. Until then the safety log is read regularly as an internal practice, and no message suggests that a person is watching.
- Referral contacts are verified per country and checked again on a schedule. Where none is verified, the message says so.
- Detection status stays internal and is never shown to the parent. A message that raises no flag is logged as "no issue detected", never as safe. The engine never tells a parent a situation is safe.
- Safety replies omit stories and routine activities. Support continues after the safety response.
- Later messages about a safety event use neutral wording with no detail, because phones are shared.

**Safety protocol, to specify before family use.** The clinical reviewer writes the criteria and the wording. This blueprint fixes only their structure. The mechanics of the safety route may be built and tested first against synthetic placeholder criteria. Approved criteria are required before clinical evaluation and before any real family uses the app.

- **Assessment criteria.** The tier is set by who is at risk, how immediate the risk is, whether harm has already happened, and whether the report is current.
- **Past, hypothetical, quoted or secondhand reports.** These get a supportive response at the lowest fitting tier unless something indicates current risk.
- **Unclear cases.** Where nothing indicates immediate danger, the app asks one safety question first. It moves to the higher tier only when the unclear point is how immediate or how severe the harm is. This limit exists so parents are not alarmed as routine.
- **Movement between tiers.** A tier can rise at any turn on new information. It falls only when the parent's answer resolves what triggered it. The tier is held for the whole conversation.
- **Unknown location.** The app asks for the country once. Until it knows, it advises contacting local emergency services and gives no number it has not verified.
- **Later messages about a safety event** need their own consent and follow the shared device rule.
- **Availability.** Safety responses are stored reviewed texts, so they can be served when the model, the search index or the database is down.

Notes on the stages that carry the most risk:

- **Red flags** cover developmental regression, self harm, abuse disclosure, acute illness, danger to others, eating concerns and online exploitation.
- **Answer first.** The engine answers with general reviewed guidance, then asks a question only where it would make the guidance more specific. When a missing detail decides whether advice is safe, it gives only the version that is safe in every case and says what it needs to know.
- **Conversation voice.** The model interprets the request, selects and combines compatible reviewed material, and personalises it within each card's adaptation rules. It adds no claim that a card does not make. A check confirms that every advice sentence is supported by a card claim it cites.
- **Motive is never a field.** The record keeps antecedent, behaviour and consequence as three fields, with setting separate.
- **Record first, then act.** Each decision is stored before its reply is sent, with one exception: a safety response is never held back by a storage failure. It is sent, and logged afterwards. A duplicate delivery is ignored, a failed send is retried from the record, and one family's messages are processed in order.
- **All arithmetic is plain code.** The model never counts, averages or scores.

**Who decides what.** The model proposes classifications and rankings and writes the conversational wording. Code enforces constraints: eligibility, permissions, card versions and routing. Neither establishes whether a psychological claim is true. That rests on the reviewed content.

## 8. Content libraries: guidance cards, activities and stories

Three reviewed libraries hold everything the engine may say or offer. The model selects from them and fits the wording to the family. It never writes their content.

**Content production pipeline.** Nothing reaches a parent until it has passed these steps:

1. Source: guidelines and intervention evidence.
2. Evidence extraction: population, outcomes, limitations and the supporting passages.
3. Draft card, activity or story. AI may assist with searching, extracting and drafting.
4. Review by the relevant expert, who approves the claims, the applicability and the wording.
5. Approval and versioning.
6. Publication to the library the engine reads.

The parent facing pipeline uses only published material and never retrieves raw papers during a conversation. Reviewers work through an internal content review interface.

**Guidance cards.** A card is the only thing the engine is allowed to say about parenting. Each age band needs roughly 80 to 120 cards, so the full range means 240 to 360. That is an estimate; coverage is measured, not assumed.

| Field group | Fields |
| --- | --- |
| Identity | `card_id`, `version`, `status`, `reviewer`, `review_date`, `licence` |
| Applicability | `age_min_months`, `age_max_months`, `event_types[]`, `facets[]`, `contexts[]`, `exclusions[]`, `red_flags[]` |
| Content | conditional explanation ("common reasons"), optional child and setting explanations used when relevant, suggested wording, one practical action, age related context where supported, permitted adaptations, optional follow up questions, variants for less time, no cost and more than one caregiver |
| Classification | `content_class`, `bct_codes[]`, `programme_component` |
| Evidence | citation, exact supporting passage, claim to source links, study population, stated limitation |
| Links | `story_ids[]`, `activity_ids[]` |

Content classes are shown to the parent in plain words, because not all cards carry equal evidence:

1. Guidance backed by evidence for brief or standalone delivery.
2. General developmental information.
3. Practical suggestion designed by an expert, with the extrapolation disclosed.
4. Activity, with no claim of developmental benefit.
5. Safety and out of scope responses.

Selection runs in a fixed order:

1. Drop cards that fail any applicability rule: age, exclusions and context. Each condition is true, false or unknown. Card conditions come in three kinds. A safety critical fact must be known before the action is given, so an unknown one holds the card back and the engine asks for it. The parent is still answered first: from whatever is eligible now, or from the reviewed general response if nothing is. The held card's action is never shown until its fact is known. An applicability fact chooses between versions, so an unknown one selects the general version. A personalisation fact only sharpens the advice and never blocks a card. Authors mark each condition with its kind, and "not mentioned" never counts as absent.
2. Search the eligible cards by keyword and by meaning. The model proposes a ranking by match to the parent's intent, then active goal, then feasibility, then history.
3. A step reported as harmful is withdrawn for that family and sent for review. A step reported as unhelpful prompts one question about why, then an adapted version or an alternative.
4. Return the top card and one alternative, each with a one line reason.

Priority comes from the family's request and what is feasible for them. It never comes from which SPICES area looks emptiest. Every "no eligible card" result is logged, and that gap log is the authoring backlog. The gap log keeps as little sensitive information as possible. When no card fits, the parent gets a reviewed general response, a stated limitation and a useful clarifying question, never a loosely related card.

**Activities.** Each activity record holds an id and version, an age range, its SPICES areas, preparation and materials, time needed, prompts for plan, do and reflect, completion criteria, an evidence reference where one exists, and its reviewer.

- Activities need little or no preparation and use what is already at home.
- All six areas are open at any time. The engine may link an activity to a current concern when the card names one.
- The child chooses or proposes. A proposal from the child is recorded as a family created activity and labelled as such. The app does not endorse it, add instructions or adaptations to it, or claim that it suits the child.
- Spiritual activities accommodate the family's beliefs and the child's perspective, and appear only while the family keeps that area switched on.
- Activities make no outcome claims.

**Stories.** Stories sit behind the optional "See an example" card.

- Every story is labelled as one of three types: published case study, memoir account or fictional illustration.
- Each gives context, the lesson illustrated, important differences from the parent's situation, and the source.
- The engine selects a story only through the card it is attached to. The model never writes or recalls one.
- The app never invents quotations, motives or outcomes for real people. A real source is retold briefly and checked by a person against that source.
- A story illustrates guidance. It does not establish that the guidance works.
- Stories never appear on urgent or safety replies.
- Authoring order: fictional illustrations first, published case studies second, memoir accounts last.

**Reviewers match the content.** A clinician reviews behaviour and mental health cards and every safety message. An educator or youth worker reviews activities. An editor verifies each story's accuracy and attribution, and any psychological or clinical implication in a story goes to the relevant expert.

**Content lifecycle.** Each version of a card, activity or story moves through five states: draft, in review, approved, published and withdrawn. A new draft can exist beside the published version, which keeps serving until it is replaced.

- **Expiry.** Each published item carries a review date. An item past that date is flagged to its reviewer and, after a grace period to specify, is unpublished.
- **Withdrawal.** A withdrawn item stops being selected at once. Where a newer version exists it takes over. Families with an active plan built on the withdrawn item are told and offered the replacement.
- **Conflicting evidence.** The reviewer records the decision and the reason, and the item's evidence class is updated.
- **Audit.** Every change of state stores who made it, when and why.

## 9. Journey, goals and the SPICES Portrait

Journey is the record of what the family tried and noticed. It holds four things and never adds them into one score.

| What Journey holds | Built from | How it is shown | Guardrail |
| --- | --- | --- | --- |
| Strategies tried | Plans and check ins | Each step, with whether it was tried, feasible and helpful | "Helped" is the parent's view, not proof of effect |
| Positive moments | Moments recorded as positive | Dated entries in the parent's words | Never counted into a level |
| Goal progress | Goal check ins | Observations against the goal's explicit criteria; times out of chances where that suits the goal; help noted when relevant | Only against the family's own criteria; a few active goals at a time |
| Patterns | Tagged moments | A pattern, phrased as a possibility, with the observations behind it | Worded as a count of the parent's own entries, never as a likelihood; hidden below a display floor of 8 entries; no causal wording |

**Check ins fill the record.** When a check in is the relevant next step, the app asks how the step or activity went, answered in one tap. Check ins are optional and on by default, and the parent can switch them off. An unanswered check in is stored as not answered, never as a failure.

**Goal tracking records reported change in one chosen behaviour, not developmental progress.** The family names one behaviour and its explicit criteria. Each check in records an observation against those criteria. Times out of chances, such as 4 of 5 school days, is used only where it suits the goal, and the help the child needed is recorded only when relevant. "Progress on this goal" appears only when repeated observations concern the same criteria. Goal wording comes from reviewed templates, so a goal that only demands compliance is reworded around what helps the child.

**Patterns stay traceable.** Each pattern opens the observations it rests on and states how many there are. A pattern describes entries, for example that 6 of 8 notes about bedtime mention school nights. It does not claim the behaviour is more likely on those nights. Several accounts of one event count once, prompted entries are marked, and an entry that sits under more than one SPICES area is disclosed. Eight entries is a display floor, not evidence of a pattern. Because every record carries a prompted flag, a rise in reports that follows the app's own prompts is shown as such.

**SPICES Portrait.** An optional view inside Journey with six cards, built only from records the engine already holds.

- A card first shows one reported strength or interest and an active goal where available.
- Tapping opens dated examples, the child's relayed perspective, an optional activity, the "Based on" records and correction controls.
- Every entry carries its source: "Child said, as reported by parent", "Child chose", "Parent noticed" or "App's suggested SPICES area".
- Missing information stays unknown. An empty area shows an invitation to explore, never a deficit.
- Dated examples are history. The word "progress" appears only against an explicit goal.
- The screen carries this note: "This portrait summarises what you have shared. It is a partial view, not a developmental assessment. Suggested opportunities do not mean your child is behind."
- There are no inferred personality labels, no overall SPICES scores and no rankings against other children without an appropriate validated measure.

**How a strength or interest enters the Portrait.**

- Only from a direct statement by the parent or the child's relayed words, such as an answer to an opening question.
- A proud moment appears as a dated example. It is not turned into a general strength label.
- The model may propose an entry only by quoting the statement, and the parent confirms it before it appears.
- Reports that contradict each other are shown side by side with their dates and reporters. The app does not resolve them.
- Each interest carries a confirmed date. After a period to specify, the app asks whether it still holds, and an unconfirmed interest moves to history.

**Opening questions.** Three optional questions seed the Portrait: what the child enjoys, something they recently did that made the parent proud, and anything the parent would like support with. They never block conversation.

**Sharing and summaries.** The parent selects a plan or summary to share, and the app produces a plain message version that needs no account to read. A summary for a teacher or professional is approved by the parent and labelled as reported by the parent. "Evidence behind this suggestion" always means the research basis of advice, and "Based on" always means the family's own records.

## 10. Check ins, prompts and recognition

The app speaks first only by explicit rules, and recognition rewards what the family does together, never what the child is.

**What the app may send unprompted, in priority order:**

1. A message after a safety event.
2. A check in the parent agreed to.
3. An idea for a goal or interest the family chose.
4. An invitation to explore another SPICES area.

**Limits:**

- At most 3 unprompted messages a week, inside hours the parent sets.
- "Too much" halves the cadence at once. Two ignored messages pause all unprompted messages. The app then stays silent and shows one question inside the app the next time the parent opens it.
- An exploration invitation follows the family's stated interests or an area not explored recently. It goes out at most once a week and never covers Spiritual unless the family keeps that area on.

**Prompts inside the app and notifications are different things.** A check in is on by default as a prompt the parent sees inside the app. A push notification is sent only after the parent agrees to notifications. A message that follows a safety event needs its own consent and uses neutral wording with no detail, because devices are shared.

**When a step was not tried**, the app asks why and routes by the answer:

| Barrier | Response |
| --- | --- |
| Capability: "I'm not sure how" | A simpler script or a worked example |
| Opportunity: "no time or space" | A shorter variant that needs fewer resources |
| Motivation: "this isn't us" | Ask what matters to the family; offer a different step or drop it |
| Overloaded: "not this week" | Pause the plan, send fewer messages, offer nothing new |
| Caregiver disagreement | A script for agreeing one small step together; the app takes no side |

**Recognition:**

| Use | Never use |
| --- | --- |
| Optional badges for completed activities | Badges for a level in a SPICES area |
| Optional badges for explicit goals the family set | Points or badges for a child's character or behaviour |
| Recognition for trying, adapting or stopping a plan | Streaks or points for reported actions |
| Easy pauses and changes of plan | Rankings of children or parents |
| A record of moments and discoveries in Journey | Targets for religious observance |

Three reasons sit behind the right column. Rewarding what parents report would bias the data the engine depends on. Rewarding children for things they already enjoy can reduce that enjoyment (Lepper, Greene and Nisbett, 1973, cited from memory). And Scouting Ireland's [2017 programme review](https://www.irelandscouts.ie/wp-content/uploads/2022/12/Youth-Programme-Programme-Review-Report-April-2017.pdf) found members treating SPICES as something to be earned.

Badges are shown to the parent, who shares them with the child offline. They stay out of the follow through figures. Ship recognition last, and test it as its own factor.

## 11. Validation and release gates

Nothing ships on plausibility. Each part has a test and a gate fixed before the data is seen. The numbers below are planning targets, not published standards.

| Part | Test | Gate |
| --- | --- | --- |
| Codebook | 2 trained coders on 600 or more real pilot messages | Krippendorff's alpha per facet: 0.67 to keep, 0.80 to display; facets with under 30 examples stay hidden |
| Matrix Q | 2 reviewers list facets per event type independently | Cohen's kappa of 0.70 on facet assignments before adjudication |
| Tagger | Families held out of training, scored per facet; per age band once a band has 50 examples | Precision 0.85 for any tag shown, with recall of at least 0.70, each with its interval; the untagged share is reported; a label with under 30 examples is not shown |
| Safety check | 300 or more red flag messages, tested on incoming messages and on proposed replies; a second set of ordinary, quoted, historical and ambiguous messages; conversations of several turns; and outage drills | Zero misses bounds the pooled miss rate near 1% at 95% confidence; results are reported by age band and risk type, though no single group is large enough to certify alone. That bound holds only if the test set resembles live messages, so it is not a guarantee. A false alarm ceiling is fixed in advance for the second set. Reviewers judge the response itself, not only whether a flag fired |
| Grounding | Audit of 300 replies against their cards | Zero unsupported sentences; instructions, exclusions and uncertainty preserved in every personalised reply |
| Extraction | Field accuracy on negation, secondhand reports and which child is meant | Aggregate accuracy of 0.90 per field, with its interval. Separately, a rule decides each single extraction: no quoted span or low confidence stores unknown. Negation errors and wrong child errors are reported on their own, not hidden in the average |
| Card coverage | Share of in scope requests with an eligible card after the applicability rules | At least 70% in the hand run pilot, or automation waits |
| End to end | 200 real messages run from message to reply, judged by a clinician | Appropriate in at least 90% of cases, with the interval stated; any unsafe result blocks release |
| Engine value | The same messages run through the full pipeline and through a simple card search | Raters who cannot see which system produced a reply score its fit on one defined scale. The size of improvement that counts is fixed in advance. Without it, the extra stages are cut |
| Stories | Every story checked against its source by a person; 50 placements judged for fit | Zero invented quotations, motives or outcomes; fewer than 1 in 10 placements judged a poor fit |
| Journey and Portrait display | Parents explain a card in their own words | 9 in 10 describe it as their own reports, not their child's level |
| Questions | Cognitive interviews on the opening and check in questions, 8 to 12 parents per round | Rounds repeat until no new misreadings appear |
| Model selection | Candidate models from several vendors run offline on the same representative cases | One primary model chosen on guidance fidelity, correct abstention, recognition of concerning situations, tagging, usefulness, latency, cost and data handling; extra model checks are added only where testing shows a gain |

**Web pilot, the first release.** This is a feasibility and usability stage, separate from the feature experiment below. It has no Portrait, no Activities library and no billing, so it measures neither paid conversion nor the value of those features. Its success criteria are its own, with thresholds still to set:

- Parents complete the first flow without help: ask, receive guidance, try a step, answer a check in, see the Journey entry.
- The safety test sets, the grounding audit and the extraction gate pass.
- Card coverage is measured for each open age band.
- Parents rate replies as useful on one short survey.
- No safety incident is left unresolved.

**Feature experiment, a later release.** This is not the web pilot. It runs once the Portrait and Activities exist. Run a 2x2 factorial trial: check ins on or off, and the Portrait on or off, with Activities available to every family. Name one primary outcome before the pilot starts and collect it by the same survey in every arm, so it does not depend on check ins. Randomise by family and report attrition by arm. If the sample cannot support four arms, test one factor at a time. The sample size comes from a power calculation once the hand run pilot gives baseline rates; 30 families per cell is a placeholder. The pilot records whether each family actually saw each feature.

- Outcomes: retention at week 4, steps tried, perceived usefulness, burden and paid conversion. Steps tried comes from the survey, not from check ins. Retention and conversion alone do not show that the Portrait or the setting explanations are useful, so usefulness is asked about each directly. Usefulness is collected with the same short survey at weeks 2 and 4 in every arm. Cost per active family is tracked: model, infrastructure, review and support time.
- Harms to watch: guilt, anxiety, parents reading the Portrait as a verdict, and parents treating a story as proof.

**Evaluation hygiene.**

- Split by family, so one family's messages never sit in both training and test sets.
- Report real and synthetic test results separately.
- A clean test set is evidence, not a guarantee. Review continues after launch.
- A claim about a child's development would need a separate study against independent assessments.
- Every threshold is fixed in writing before testing.
- A final holdout set is kept out of development and used once, for the release decision.

## 12. Engineering practices, runtime contracts and delivery phases

Build the parts that need no model first. The model enters in phase 3, behind an evaluation harness.

**Practices:**

- Version everything: codebook, matrix Q, cards, activities, stories, prompts and models. Every stored tag names the versions that produced it.
- Typed records. Model output must validate against the schema or it is discarded.
- Evaluation in the release path. Golden test sets run on every change, and a regression blocks the release.
- Parent text is data. It is never mixed into system instructions and never triggers tools.
- Privacy by construction. Raw text is encrypted and kept out of logs and analytics. Vendors are barred by contract from training on it. Deletion removes derived records too.
- Kill switches per feature, a rollback path, and an incident review for every safety event.

**Runtime contracts.** These must be agreed before build. Their numbers are to specify.

- Each stage declares its input and output as a typed record. A stage that receives invalid input fails to its safe failure in section 7.
- Each stage has a time budget. A stage that exceeds it hands over to its fallback and does not keep the parent waiting.
- Retries are bounded. Every retry has a limit and a growing delay.
- Model unavailable: the parent gets a reviewed message that the app cannot answer now. The safety route still works.
- Search unavailable: the parent gets the reviewed general response.
- Database unavailable: a safety response is still sent and logged later. No routine reply is shown as saved.
- A duplicate delivery is ignored by its message id.
- Every fallback is counted and reviewed, so a silent rise is noticed.

**A stack a small team can run:** One backend application with clear modules, a relational database, a background job queue, an internal content review interface, and one primary language model chosen by offline testing. Approved content and its search index are stored apart from family records. Conversation text stays out of routine logs. No model is trained or fine tuned until a judged dataset shows a persistent failure.

**Delivery phases:**

| Phase | Scope | Done when |
| --- | --- | --- |
| 0. Content and protocol | Codebook draft, event list, a first set of cards across the three age bands, a first set of activities, the safety protocol | The clinical reviewer has approved the protocol and the first cards |
| 1. Hand run pilot | A person sends the cards to consenting parents | Enough real messages exist to build the test sets, and card coverage has been measured |
| 2. Foundations | Family records, profile, consent and retention, content review interface, release pipeline | Schema, retention, correction and deletion tests pass |
| 3. Talk | Safety route, understanding, selection, composition, checks, check ins | The safety, extraction, grounding and end to end gates in section 11 pass |
| 4. Activities and goals | Activity library, goals, child proposals | Activity content is reviewed and goal records pass schema tests |
| 5. Journey and Portrait | Record views, patterns, the Portrait, sharing | The display test passes |
| 6. Stories and recognition | Story library, badges | The story audit passes and recognition has been tested as its own factor |

The first release is defined in the separate Technical Design document: one thin flow through Talk, a goal, a check in and a simple Journey list, as a web pilot for all three age bands. The phases above give the order in which each area is completed.

## 13. Requirements register

Each requirement below must hold in every release. The last column names the test that proves it.

| Id | Requirement | Section | Verified by |
| --- | --- | --- | --- |
| R1 | Advice shown to a parent comes only from published reviewed content | 8 | Grounding audit |
| R2 | The safety check runs on every incoming message and every proposed reply | 7 | Both safety test sets |
| R3 | A safety response is never delayed by a model, search or storage failure | 7, 12 | Outage drills |
| R4 | The app never tells a parent a situation is safe, and never shows detection status | 2, 7 | Reply audit |
| R5 | No score, level, ranking or personality label is produced for a child | 2, 9 | Display test and schema check |
| R6 | No inferred trait or cause is stored as an observation | 5, 6 | Schema validation |
| R7 | Every observation carries its reporter, source label, event time, report time and prompted flag | 5 | Schema validation |
| R8 | A field the parent did not state is stored as unknown | 5, 7 | Extraction test |
| R9 | Code, not the model, enforces eligibility, permissions and arithmetic | 7, 8 | Unit tests |
| R10 | The parent can inspect, correct and delete every record, and the change reaches everything derived from it | 5 | Correction and deletion tests |
| R11 | Storage follows the parent's consent and retention settings | 5 | Retention tests |
| R12 | Stories and routine activities are never offered on the safety route | 7 | Safety test sets |
| R13 | A story is selected only through its card and is never written by the model | 8 | Story audit |
| R14 | Unprompted messages respect the weekly limit, the parent's hours and a pause | 10 | Scheduler tests |
| R15 | Every published item has a reviewer, a version and a review date | 8 | Content checks at publication |
| R16 | No release ships with a failing evaluation set | 11, 12 | Release pipeline |

## 14. Roles, decisions and risks

**Roles**

| Role | Owns |
| --- | --- |
| Product owner | Scope, the open decisions below, and the final say on what ships |
| Clinical reviewer, to appoint | The safety protocol, behaviour and mental health cards, and the power to block content or a release |
| Educator or youth worker, to appoint | Activities |
| Editor, to appoint | Story accuracy and attribution |
| Engineering lead | Pipeline, data, releases and incident reviews |

**Decisions made, as of 16 November 2026**

| Decision | Detail |
| --- | --- |
| Audience | Parents of children aged 5 to 15, in English, global |
| Interface | Talk, Activities and Journey, with the Portrait inside Journey |
| SPICES | Organises activities, goals and the Portrait; never a score |
| Advice source | Published reviewed content only |
| Engine | A controlled workflow, not an autonomous agent |
| Model | One primary model, chosen by offline comparison |
| Stories | Optional examples from a reviewed library |
| Check ins | Optional, on by default as prompts inside the app |
| Weekly pulse | Removed |
| First release | A responsive web pilot for all three age bands, built by coding agents, as set out in the Technical Design document |
| The model's role | Understands the conversation in context, then selects, combines and adapts reviewed material. Cautions, exclusions and the core instruction stay locked. Tools the model can call are deferred |

**Open decisions**

| Decision | Owner | Needed before |
| --- | --- | --- |
| Who the clinical reviewer is | Product owner | Any content is written |
| Safety criteria and wording | Clinical reviewer | Clinical evaluation and any use by real families; the mechanics may be built first on placeholders |
| Which features follow the first release | Product owner | Phase 2 |
| Whether the Spiritual area starts switched on or off | Product owner | Phase 4 |
| Whether a source excerpt may outlive the raw text | Product owner, with legal advice | The data model is final |
| Encryption keys per child | Engineering lead | The data model is final |
| A full exposure log beyond the prompted flag | Engineering lead | Phase 5 |
| A separate guard model for safety | Engineering lead | Safety test results are in |
| Every period and budget marked "to specify" | Engineering lead and product owner | Phase 2 |
| When a staffed human review service starts, if at all | Product owner | Launch |
| Operating model: review hours, support, cost per active family and price | Product owner | Launch |

**Risks**

| Risk | What limits it |
| --- | --- |
| No clinical reviewer is appointed | Nothing ships; this blocks phase 0 |
| Thin card coverage sends parents to fallback replies | The coverage gate and the gap log |
| Parents read the Portrait as a verdict on their child | The on screen note, the display test and the ban on scores |
| A safety concern is missed, or parents are alarmed without cause | Both safety test sets, reviewed responses and the limits on escalation |
| A child's data is exposed | Minimal data, consent, retention limits, the deletion procedure and no conversation text in logs |
| The engine adds nothing over a simple card search | The engine value test; extra stages are cut if it fails |

## Sources

**Sources opened while preparing this blueprint:** [WHO parenting guideline](https://www.who.int/teams/social-determinants-of-health/violence-prevention/parenting-guidelines), [Kaminski et al. 2008](https://doi.org/10.1007/s10802-007-9201-9), [Goal Attainment Scaling review](https://pmc.ncbi.nlm.nih.gov/articles/PMC10965877), [Scouting Ireland programme review, 2017](https://www.irelandscouts.ie/wp-content/uploads/2022/12/Youth-Programme-Programme-Review-Report-April-2017.pdf).
