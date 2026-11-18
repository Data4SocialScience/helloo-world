# Parenting Companion Technical Design: first release, web pilot

Nov 16, 2026 · @Raza

This document makes the first release buildable by coding agents. The Blueprint says what the product must do, and this document says how the first release is built. Where the two disagree, the Blueprint wins and this document is corrected.

## 1. First release boundary

The first release is one complete flow in a responsive web app, for all three age bands, in English.

**The flow:** sign up and consent, add a child, ask in Talk, safety check, reviewed guidance or a fallback reply, an optional plan to try the step with a check in inside the app, an optional goal, a Journey entry, and the ability to correct or delete that entry.

| In the first release | Left for later |
| --- | --- |
| Accounts, consent and retention settings | Activities library and child proposals |
| Child profile: alias, birth year and month | SPICES Portrait and patterns |
| Talk, running the eleven stage pipeline | Story examples |
| Safety route, on incoming messages and on replies | Badges and recognition |
| Card library with applicability rules and the fallback reply | Caregiver sharing and summaries for professionals |
| One active goal per child | Push notifications |
| Check in as a prompt inside the app | Billing |
| Journey as a dated list with source labels | Household profile beyond a few optional fields |
| Inspect, correct and delete any record | Native mobile apps |
| A minimal content review screen for staff |  |
| The evaluation harness |  |

Three conditions apply to this boundary:

- **Content gate.** Every card carries a status. Placeholder cards are marked `PLACEHOLDER_UNREVIEWED` and are served only when `ALLOW_PLACEHOLDERS` is true. That flag must be false in any environment real families use.
- **All age bands at once.** The engine filters by age in months, so one codebase serves ages 5 to 15. That says nothing about readiness. Each band has its own switch and opens only when its reviewed card coverage and its evaluation gates are met; those thresholds are open items. A parent whose child is in a closed band is told the app does not cover that age yet, and the safety route still works.
- **The 12 to 15 band** needs its own safety review, and its switch stays off until that review is done. The younger bands can launch without it.

**Launch countries.** The pilot runs in a named list of countries, which is an open item. Safety contacts are verified for each one. A parent outside the list, or whose location is unknown, gets general advice to contact local emergency services and no unverified number.

## 2. Architecture and stack

One backend application with clear modules, one database, one worker and a static web client.

| Layer | Choice | Status | Reason |
| --- | --- | --- | --- |
| Web client | React with TypeScript, responsive | Chosen for the pilot | Mainstream, so coding agents handle it well |
| API | Python with FastAPI and Pydantic | Chosen for the pilot | Typed contracts, and the product owner reads Python |
| Database | Postgres | Chosen | Relational, with row level security |
| Card search | Hybrid: Postgres full text search plus search by meaning, in one combined ranking | Default, to be tested | Finds the right card when a parent's words differ from the author's. Compared with keyword search alone on real parent wording; the simpler method is kept unless hybrid clearly wins |
| Search by meaning | The pgvector extension and one embedding model | Chosen for the test | Keeps search inside the same database; the embedding model is an open item |
| Background jobs | A jobs table in Postgres with one worker | Chosen for the pilot | Durable with no extra service; see section 6 |
| Model access | One adapter behind an interface | Provider open | Chosen by the offline comparison |
| Sign in | A managed sign in service | Candidate | Avoids writing password handling |
| Hosting | One managed host for API and database, static hosting for the client | Open | Decided in task T1 |

These choices come from general knowledge and were not checked against current documentation. Task T1 confirms each one before it is locked.

**Backend modules:**

| Module | Owns |
| --- | --- |
| `auth` | Sessions, consent, caregiver identity |
| `safety` | Rules, tiering, stored safety responses, input and output checks |
| `understanding` | Intent, extraction, tagging |
| `guidance` | Applicability rules, hybrid search, the context builder, ranking, grounded composition, claim level verification, fallback |
| `records` | Messages, moments, goals, check ins, Journey, correction and deletion |
| `content_admin` | Cards, versions, lifecycle states, the review screen |
| `llm` | The model adapter, prompts and output validation |
| `jobs` | Scheduling, retries, cancellation |
| `evaluation` | Test sets and the release gates |

Three rules keep the boundaries real:

- Only `records` writes family tables, and only `content_admin` writes content tables.
- Only `llm` calls a model provider.
- Modules call each other through typed functions, never through each other's tables.

**Environments:** local, staging and production. Placeholder content is allowed in the first two only.

## 3. Interaction contracts

The API contract is written first, as an OpenAPI file in the repository. The client's types are generated from it, so the two sides cannot drift.

**Screens**

| Screen | Purpose | States to build |
| --- | --- | --- |
| Sign up and consent | Create an account and choose storage and retention settings | Empty, error, done |
| Children | Add or edit a child's alias and birth year and month | Empty, list, edit |
| Talk | The conversation | Idle, sending, guidance reply, clarify reply, acknowledgement, fallback reply, safety reply, error with retry |
| Goal | Create a goal from a reply and view the active one | None, active, closed |
| Check in | Answer how a step went | Pending, answered, expired |
| Journey | Dated list of entries with source labels; open, correct or delete one | Empty, list, entry, confirm delete |
| Settings | Consent, retention, check ins on or off, delete account | View, saving, error |
| Content review, staff only | List, edit, approve, publish and withdraw cards | List, edit, state change |

**Endpoints**

| Method and path | Purpose |
| --- | --- |
| `POST /auth/session` | Sign in through the managed service |
| `GET /children`, `POST /children`, `PATCH /children/{id}` | Child profiles |
| `GET /settings`, `PUT /settings` | Consent, retention, check in preference |
| `POST /messages` | Send a message in Talk and receive the reply |
| `GET /conversations/{id}` | Reload a conversation, within retention |
| `POST /goals`, `PATCH /goals/{id}` | Create or close a goal |
| `GET /checkins?status=pending`, `POST /checkins/{id}/answer` | Check ins |
| `GET /journey?child_id=` | Journey list |
| `PATCH /records/{id}`, `DELETE /records/{id}` | Correct or delete a record, with the cascade |
| `POST /account/delete` | Delete the account and everything retained |
| `GET /admin/cards`, `POST /admin/cards`, `POST /admin/cards/{id}/transition` | Content review, staff role only |
| POST /plans, PATCH /plans/{id} | Accept a suggested step, with or without a check in; cancel it. Required: reply id and child id. Creates no goal |

**Sending a message.** The request carries the text, the child id if the parent chose one, and a `client_message_id`. A repeat with the same id creates nothing new; the exact behaviour is under Duplicates and lost connections below.

**The reply** has one shape for every kind of answer:

```json
{
  "reply_id": "uuid",
  "conversation_id": "uuid",
  "kind": "guidance | fallback | safety | clarify | acknowledge",
  "blocks": [
    { "type": "explanation | wording | action | question | notice", "source": "locked | adapted | wrapper", "claim_ids": ["uuid"], "text": "..." }
  ],
  "cards": [ { "id": "uuid", "version": 3, "content_class": 1 } ],
  "next_step": { "type": "goal | checkin | question | none", "proposal": { } },
  "save_status": "saved | not_requested | failed"
}
```

- `card` is replaced by a list of every card that contributed. The list is empty for a fallback or safety reply.
- A safety reply never carries a `next_step` of goal or check in.
- `saved` is replaced by a save status with three values. Saved means stored. Not requested means the parent chose not to store. Failed means a write was lost, and the screen must then say the entry was not saved.

**Errors** share one shape: a `code`, a `message` written for the parent, and `retry_after` in seconds where a retry makes sense. The codes are `invalid_input`, `not_found`, `not_allowed`, `model_unavailable`, `search_unavailable`, `storage_unavailable` and `rate_limited`.

**Contract rules.** The contract for a task is written and approved before that task's code. T1 delivers the shared rules below, and each later task delivers its own endpoints in full.

- Every list endpoint takes `limit` (default 20, largest 100) and `cursor`, and returns `next_cursor`.
- Ids are UUIDs, and times are UTC in ISO 8601.
- Status codes: 200 and 201 for success, 400 `invalid_input`, 401 not signed in, 403 `not_allowed`, 404 `not_found`, 409 for a conflict, 429 `rate_limited`, 503 for an unavailable dependency.
- Every record that can be corrected carries a `version`. A correction sends the version it read, and a mismatch returns 409.

| Request | Required fields | Notes |
| --- | --- | --- |
| `POST /messages` | `text` of 1 to 4,000 characters, `client_message_id` | Optional `conversation_id`, where absent starts a new conversation, and optional `child_id` |
| `POST /goals` | `child_id`, `behaviour_text`, `criteria_text` | Optional `source_reply_id`; 409 if the child already has an active goal |
| `POST /checkins/{id}/answer` | `tried`: yes, partly or no | Optional `helped`, `barrier`, `help_level` and `note` |
| `PATCH /records/{id}` | `version` and the changed fields | 409 on a version mismatch |
| `POST /admin/cards/{id}/transition` | `to_state`, `reason` | Allowed moves: draft to in review, in review to approved or back to draft, approved to published, published to withdrawn, and approved back to draft. The id is a card version id, and the request carries the state and content hash it read, so an approval never applies to text the reviewer did not see |

**Corrections from the flow review, 16 November 2026.** Each item closes a gap the flow specification found. Items that need a founder decision are not here; they stay in the decision register.

- **Lifecycle state belongs to the card version,** not the card. A new draft can therefore exist beside the published version, which keeps serving until it is replaced.
- **Ranking may select nothing.** When no eligible card is relevant, the reply is the reviewed fallback. A loosely related card is never returned, as the Blueprint requires.
- **A routine reply is sent only after its records commit** when storage is on. A save status of failed can appear only on a safety response.
- **Reply kind acknowledge** covers a shared win or similar: no card, no advice and no gap logged.
- **A second message sent while one is processing** gets 409 `in_progress`, and the client keeps the text.
- **Check in answers** also carry the Blueprint's fields: feasible, what happened, made worse, decision and missing reason.
- **Settings gain three things:** a country the parent declares, used only to choose verified safety contacts; the hours in which prompts may appear; and the two household facts, entered by the parent or confirmed in one tap from a quoted statement.
- **Content tables gain:** a type on each claim (explanation, wording, action, caution, exclusion, uncertainty), a general variant, a replacement link, and a referral contact record with country, service, verified date and next check date.
- **A fifth job type** runs tagging that was deferred under time pressure.
- **Safety responses, the unavailable response and the fallbacks** are served from the file bundled with the application. Editing them in the review screen takes effect at the next release.

**Intents that depend on features left out of the first release.** A request for an activity idea gets a reviewed notice that activity ideas are not part of this version, and the request is logged as a gap. If the same message also states a concern that an eligible card covers, normal guidance follows for that concern. The model never writes an activity, and "See an example" is never offered. This follows from the agreed scope and from requirement R1; it adds no new decision.

**The next step carries what the screen needs.** A next step of type goal includes a proposal with the child id, the behaviour text, the criteria text and the source reply id, and the parent can edit it before saving. Type checkin includes the plan id and when the prompt will appear. Type question includes the question text and, where the answers are fixed, the options.

**Advice, plan and goal are three different things.**

- **Advice** is a reply. Nothing is created.
- **A plan** is created when the parent taps to try the suggested step. It records the reply, the step, the child and whether a check in is wanted. It needs no goal.
- **A goal** is optional and continuing. It has explicit criteria and may be linked to one or more plans.
- A parent can therefore try a step tomorrow and get a check in without creating a goal. A next step of type try carries what is needed to create the plan.
- Plans and goals need storage on. With storage off the screen says they are unavailable.

**Conversations.** Talk is a continuing conversation, not a series of separate questions.

- A conversation groups messages and replies. Every reply is stored with every contributing card version, its blocks and their claim ids, under the same retention as messages.
- The understanding and safety stages receive what the context builder selects, described in section 5, not the whole history.
- The safety tier reached in a conversation is held for that conversation and passed to every later safety assessment in it.
- "We tried that yesterday" is resolved through structured records, the plan and its check in, not by searching old text.
- When message text expires, the structured records remain and are still used. The expired words are not, and the conversation view says that earlier messages are no longer kept.

**Which child.** Guidance depends on age, so the child must be known before a card is selected.

- A family with one child uses that child by default.
- A family with several children and no child selected gets a clarify reply asking which child, before any card is chosen.
- When a message mentions several children, all are recorded as participants, and guidance is selected for the child the parent chose.
- When a message states an age that conflicts with the stored birth month, the app asks once and uses the stored value until the parent corrects it.

**Duplicates and lost connections.** A message moves through four states: received, processing, replied and failed.

- `client_message_id` is unique within a family, and a hash of the text is stored with it.
- The same id with the same text returns the stored reply once it exists. While the first request is still processing, it returns 409 `in_progress` with `retry_after`.
- The same id with different text returns 409 `id_reused`.
- The reply, its records and any job it schedules are committed in one transaction, so a crash leaves all of them or none.
- A stored reply can be returned this way only while it is within its retention period.
- When storage is off, the reply is held in a short lived cache so a retry after a dropped connection gets the same answer. Fifteen minutes is the starting value.

## 4. Data and access

One Postgres database holds three schemas with different access: `family` for everything about a family, and `content` for cards and their history. The third, ops, holds deletion work, tombstones and the gap log, with no family content.

| Schema | Table | Holds |
| --- | --- | --- |
| family | `account`, `caregiver` | Sign in identity and who belongs to a family |
| family | `consent` | Storage and retention choices, each with its date |
| family | `child` | Alias, birth year and month |
| family | `message` | Text (nullable once expired), received time, expiry time, client message id |
| family | `moment` | Reporter, source label, event time (nullable), report time, prompted flag, extracted fields |
| family | `moment_participant` | Which children took part, each with a role |
| family | `derived_label` | Intent, event type, SPICES area, safety tier; each with model and prompt version |
| family | `goal`, `checkin` | Goal criteria and state; check in prompts and answers |
| family | `safety_event` | Rule ids, tier, action; no conversation text |
| family | `job` | Scheduled work, see section 6 |
| content | `card`, `card_version` | Card identity with a permanent placeholder marker that no transition can clear; each version with its own lifecycle state, reviewer, review date and content hash |
| content | `card_condition` | Applicability conditions, each marked safety critical, applicability or personalisation |
| content | `content_transition` | Every change of lifecycle state: who, when, why |
| ops | `gap_log` | Requests no card answered, stored with the least detail that is useful |
| family | family, conversation, reply | The owning family; a conversation and its stored replies, each reply with every contributing card version, its blocks and their claim ids |
| family | dependency, revision | Links from each derived record to its sources; earlier values of corrected records, kept only for the retention period |
| family | household\_fact | Two optional facts: other caregivers in the home, and practical constraints from a fixed list; each with its confirmed date |
| ops | deletion\_request, tombstone | Account deletion steps, state and times; ids of deleted records. Neither holds any family content |
| content | card\_claim, card\_example, card\_embedding | Each card's separate claims, with a locked flag and an evidence link; examples of parent wording; vectors for search by meaning |
| family | reply\_context | The ids of the records the context builder showed the model for each reply |
| family | plan | The step a parent agreed to try: reply, contributing cards, child, state, check in time, and an optional link to a goal |

**Access rules**

- Every family table carries a `family_id`. The API scopes every query to the session's family.
- Postgres row level security repeats that rule in the database as a second line of defence. It is not a guarantee: the roles and tests below are what make it hold.
- The application role cannot write the `content` schema. The staff role cannot read the `family` schema.
- Tests must prove that one family cannot read, insert, update, delete or link to another family's records, and they run on every change.

**Lifecycle rules**

- **Retention.** A scheduled job clears `message.text` when it expires. The periods are open and come from the Blueprint's decisions.
- **Correction.** Changing a record marks everything derived from it for rebuilding and cancels its pending jobs.
- **Deletion.** Deleting a record removes it and what was derived from it. Deleting an account removes every family row and queues deletion at providers.
- **Derived labels** are never edited in place. A new label is written with its version, and the old one is kept only while its source is kept.
- **Migrations.** Every schema change is a versioned migration with its own test.

**Schema decisions that T2 must deliver.** T2 is complete only when the migration, a schema diagram and tests cover each of these:

- **Family and accounts.** A family owns everything. In the first release each account is one caregiver in one family. The caregiver table exists so sharing can be added later without changing ownership.
- **One active goal per child** is enforced by a partial unique index on the goal's child where the state is active, so two simultaneous requests cannot both succeed.
- **No child from another family.** A moment's participant references the child through a composite key of family id and child id.
- **Source passages.** Each extracted field stores the message id and the character range it quotes. The range stops being valid when the message text expires.
- **Corrections.** Every correctable record has a version that increases on each change. Earlier values are kept in the revision table only for the retention period.
- **Dependencies.** The dependency table links each derived record to every source it rests on.

**Database roles**

- A `migrator` role owns the tables and is used only by migrations. No running service uses it.
- `app_runtime`, `worker_runtime` and `staff_runtime` own nothing and have no bypass privilege. Row level security is forced on every family table, so it applies to the owner too.
- The family id is set for each transaction with a setting that ends when the transaction ends. A pooled connection therefore cannot carry one family's context into the next request.
- A privileged role can still bypass row level security, which is why no running service is given one.

**What is stored under each setting.** The pilot has one storage choice.

|  | Storage on | Storage off |
| --- | --- | --- |
| Message text and replies | Kept until the retention period ends | Not stored; processed in memory |
| Moments, labels and Journey entries | Stored | Not created |
| Goals and check ins | Available | Not available, and the screen says why |
| Safety event | Rule ids and tier, no text | Rule ids and tier, no text |
| Model provider | Receives the text in order to answer | Receives the text in order to answer |
| Save status on the reply | Saved, or failed if a write was lost | Not requested |

Two parts of this table are open items for the founder and for legal review: keeping a safety event without text when storage is off, and the terms on which the model provider handles text.

**Storage off, stated exactly.**

- **Kept durably:** the account, the child profile, the consent record, and a safety event with rule ids and tier.
- **Held only in passing:** the message and reply while the request runs; the reply cache in the application's memory for fifteen minutes; and a session memory of the open conversation that is never written to the database and expires after a period without activity. Thirty minutes is the starting value.
- **Continuity:** within an open session the conversation continues normally. After the session expires, the app remembers nothing of it.
- **What the parent is told:** the storage screen states these points in plain words, including that the model provider receives the text in order to answer.

**What expires when.** Expiry is set per kind of record, not once for everything.

| Kind | Expires |
| --- | --- |
| Source text: message text and the wording of replies | At the end of the retention period |
| Structured observations, plans, goals and check ins | When the parent deletes them or closes the account |
| A reply's card versions and claim ids | With the structured records, so history stays traceable after its wording is gone |
| Quoted character ranges | With the source text they point into |

An observation therefore survives its source text. It is shown without the original words, and the screen says they are no longer kept.

**Correction and deletion**

- A derived record is removed when its last source is removed. If other sources remain, it is rebuilt from them.
- A goal is the parent's own record, not a derived one. Deleting the reply it came from removes the link and keeps the goal.
- A worker writes a derived record only inside a transaction that confirms its source still exists at the version it read. A job that was already running when a record was corrected or deleted therefore cannot bring it back.
- The ids of deleted records are kept as tombstones with no content, so late work is recognised and dropped.
- Account deletion is tracked by a deletion request in the `ops` schema. It survives the removal of the family's rows, drives deletion at providers, and is itself removed a set time after it completes.
- The rule of no derived trace has two stated exceptions: tombstones and the deletion request. Neither holds content.

**Content withdrawal**

- A reply records every card version that contributed and the claims behind each block. Just before sending, the engine confirms all of them are still published. If one was withdrawn, the reply is composed again without it, or falls back when nothing is left.
- A stored reply built on a withdrawn card stays in the conversation for history and is marked as withdrawn guidance.
- A withdrawn card is never selected again. Showing it in history and recommending it again are separate permissions.
- A goal built on withdrawn advice stays, because it is the parent's. The parent is told the next time they open the app and is offered the replacement where one exists.
- The gap log sits in the `ops` schema. The guidance module writes to it through one function that stores the event type, age band and intent, and no text.

## 5. AI integration

The model is reached through one interface, and every call is a named task with a fixed output schema.

| Task | Returns | Used at stage |
| --- | --- | --- |
| `safety_assess` | Tier and the rule ids that fired | 1 and 8 |
| `classify_intent` | One or more intents | 2 |
| `extract_moment` | Fields, each with a quoted span or unknown | 3 |
| `propose_tags` | Event type only. Code derives the SPICES areas from the reviewed mapping and its context rules, so there is one authority | 4 |
| `rank_cards` | An ordering of cards that code already found eligible | 6 |
| `compose_reply` | The reply, written from the claims of the selected cards within the adaptation rules, plus at most one proposed question | 7 |
| `verify_reply` | Whether every advice sentence is supported by the claims it cites, and whether locked parts, exclusions and uncertainty survived | 8 |

Rules for every task:

- **One adapter.** `LLMClient` has a real implementation and a `FakeLLM` that returns fixed answers, so tests run with no network and no cost.
- **Validated output.** A result that does not match its schema may be retried within the single retry allowed per reply, and then the stage takes its safe failure.
- **Parent text is data.** It is passed in a delimited field, never joined into instructions, and the model is given no tools in the first release. Tools the model can call are added only if testing shows the context builder misses cases, because they add delay and widen the opening for instructions hidden in a message.
- **Versioned prompts.** Each prompt is a file in the repository with a version. Every stored label records the prompt and model version that produced it.
- **Code decides eligibility.** The model only ranks cards that passed the applicability rules. It cannot add a card.
- **Advice never lives in prompts.** Guidance text comes from the `content` schema only.
- **Budgets.** A token ceiling and a cost ceiling per reply are open, and tokens are logged per task from day one.
- **Provider choice.** The evaluation harness runs the same cases against each candidate model, and one is chosen on the criteria in the Blueprint's section 11.

**Context builder.** Before any model call, code assembles what the model should know for this reply. It never sends the whole family history. This is what makes Talk a companion and not a lookup.

| Included | Selected by |
| --- | --- |
| The current message and the turns it answers | Recency, within retention |
| The earlier plan or advice the message refers to | Links from open plans and check ins, then search over the family's own records |
| The active goal and its recent check ins | Direct lookup |
| Approved household facts that are not stale | Direct lookup |
| What was already tried, and the barrier the parent gave | Check in records |
| Questions already answered in this conversation | Conversation state |
| The safety tier held for the conversation | Conversation state |

- Every item carries its source and date.
- Superseded versions, deleted records and expired text never enter the context. A structured record that outlives its source text still does, marked as having no stored words.
- The context has a size budget. When it is exceeded, older and less related items go first. The safety tier and the active goal are never dropped.
- The ids of what the builder selected are stored with the reply, so a wrong answer can be traced to what the model was shown.
- Selection then uses the context: a step the family reported as not feasible or unhelpful is not offered again unchanged, and a question already answered is not asked again.

**Retrieval.** After code filters by eligibility, candidate cards are found by hybrid search over the card text and over the examples of parent wording that authors attach to each card.

**Adaptive clarification.** The model may propose one question. Selection produces two sets: eligible cards, and held cards that are waiting for one essential fact. Code accepts the question only if it targets an unknown fact named by a condition on a card in either set. A held card's action is never given until its fact is known. Any other question is dropped.

**Call plan and budget.** Seven tasks do not mean seven model calls. The normal path uses four calls, two of them at the same time.

| Call | Tasks combined | Runs |
| --- | --- | --- |
| A | `safety_assess` on the incoming message | In parallel with B |
| B | `classify_intent`, `extract_moment` and `propose_tags` in one structured output | In parallel with A |
| C | `rank_cards` and `compose_reply` | After code has filtered the eligible cards |
| D | `verify_reply` and `safety_assess`, on the whole assembled reply | Before sending |

- **Deadline.** A reply has a total deadline, with ten seconds as the starting value, and each call has a share of it.
- **One retry per reply,** not one per task.
- **What may be skipped under time pressure:** tagging moves to a background job, ranking falls back to search order, and adaptation is dropped so the card's own reviewed text goes out unchanged. Calls A and D are never skipped.
- These are starting values. The load test refines them; it is not the first time acceptable behaviour is decided.

**What the model may write.** Every reply block has a source.

- A **locked block** is copied from the card unchanged: the core instruction of the action, every caution and every exclusion. Authors mark these parts on the card, and code verifies them by comparison.
- An **adapted block** is written by the model from the claims of the selected cards. It may reword, shorten, combine compatible claims from more than one eligible card, and connect them to what the family reported. Every advice sentence lists the claim ids it rests on.
- A **wrapper block** acknowledges, asks a question or connects blocks. It contains no advice.
- The model may not add a claim that no selected card makes, state a cause for a child's behaviour as fact, or remove or soften a locked part. New clinical claims stay outside its permission.
- Cards are combined only when code finds no conflict between their exclusions.
- Checking has two parts. Code checks the locked blocks, and that every cited claim belongs to an eligible, published card. The model check then judges whether each advice sentence is supported by the claims it cites.
- `verify_reply` returns a pass, or reasons from a fixed set: `unsupported_sentence`, `uncited_advice`, `locked_part_changed`, `exclusion_dropped`, `uncertainty_dropped`, `incompatible_cards_combined` and `safety_flag`. On any reason the adapted blocks are dropped and the card's own reviewed text is sent. A safety flag drops the card as well.
- The support check is a model's judgement and can be wrong. The grounding audit is therefore the most important evaluation in the product, and its threshold gates release.

**One decision table for the output check.** It is the single authority, and it applies to the whole assembled reply, including reviewed text as it reads in this family's context.

| Finding | What is sent |
| --- | --- |
| A safety flag on the assembled reply | No card. The safety response for that tier |
| A locked part was changed | The card's own reviewed text |
| An advice sentence is unsupported or cites nothing | The adapted blocks are dropped and the card's own reviewed text is sent |
| Incompatible cards were combined | The top card alone, in its own reviewed text |
| A contributing card is no longer eligible or published | Compose again without it; the reviewed general response if none is left |
| The check times out or the model is unavailable | The reviewed message that the app cannot answer now. No guidance is sent |

**How applicability rules run.** A card condition is data, not prose.

- Each condition names a fact from a fixed registry, such as `age_months`, `setting` or `harm_reported`, one operator from `eq`, `in`, `gte`, `lte` and `exists`, and a value.
- Evaluation gives true, false or unknown. Unknown is never treated as false.
- An unknown safety critical condition holds the card and makes the engine ask. An unknown applicability condition selects the general version. An unknown personalisation condition is ignored.
- The two household facts are part of that registry. They are retrieved before the rules run, with their confirmed dates, and a stale one counts as unknown.

## 6. Operations

**Background jobs.** The requirements come first, and the implementation must meet all five:

- **Durable:** a job survives a restart.
- **Scheduled:** a job runs at or after its set time, inside the parent's hours.
- **Bounded retries:** each job has a retry limit and a growing delay.
- **Cancellable:** correcting or deleting a record cancels the jobs that depend on it.
- **No duplicates:** a unique key stops the same job being queued twice.

The first release has four job types: show a check in prompt, clear expired message text, rebuild a child's Journey, and delete data at providers.

**Job states and crash recovery.** A job is queued, running, done or failed.

- A running job holds a lease with an expiry. A job whose lease has run out is queued again.
- Every job's effect is safe to repeat, because the effect itself has a unique key. A check in prompt, for example, is unique per plan.
- A job is marked done in the same transaction as its effect wherever both are in the database.

**Safety behaviour when something fails.** One rule governs all of it: guidance is never sent unless the safety assessment completed.

| Failure | What the parent gets |
| --- | --- |
| The safety model call times out or returns invalid output | The rules still run, and a rule hit takes the safety route. Otherwise the parent is told the app cannot answer now, with a line on contacting local emergency services if worried. No guidance is sent |
| The content database is unavailable | Safety responses still work, because they ship with the application as a versioned file held in memory. The build fails if that file and the database disagree |
| The family database is unavailable | The safety response is sent with a save status of failed. The safety event goes to a local durable queue, ids only, and is replayed later |
| The output check fails or times out | The reply is not sent, and the parent gets the reviewed fallback |

**Running the service**

- **Secrets** come from the host's environment. The repository holds only an example file with no real values.
- **Logs** are structured and hold ids, never conversation text. A test scans log output for message text and fails if it finds any.
- **Monitoring** counts replies by kind, fallbacks, safety routes, time per stage, model errors and failed jobs.
- **Backups** run daily, and a restore is rehearsed before launch. How deletion reaches backups, and how fast, is open.
- **Continuous integration** runs formatting, type checks, unit tests, contract tests and the evaluation sets. A failing set blocks the merge.
- **Time and cost budgets** are set after the first load test and then enforced in configuration.

## 7. Delivery with coding agents

The work is cut into small tasks. Each has a test written first and names the Blueprint requirement it proves.

**Repository layout**

```text
AGENTS.md            rules every coding agent reads first
CLAUDE.md            points to AGENTS.md
docs/                blueprint.md and technical-design.md, exported from these documents
api/openapi.yaml     the contract, source of truth
backend/app/         auth, safety, understanding, guidance, records,
                     content_admin, llm, jobs, evaluation
backend/migrations/
backend/tests/
prompts/             one versioned file per model task
content/seed/        placeholder cards, marked PLACEHOLDER_UNREVIEWED
evalsets/            synthetic test messages and expected results
web/                 the React client
```

Task T1 checks which rules file each tool reads today and adjusts the two file names if needed.

**Rules in `AGENTS.md`**

- Read the requirements register in the Blueprint before starting any task.
- Change the contract first, then the code.
- Write the failing test before the implementation.
- One task per branch and per pull request.
- Never write parenting advice in code or in prompts. Advice comes only from the content tables.
- Never log conversation text.
- Never weaken or delete a test to make it pass. Report the conflict instead.
- Use only synthetic data in fixtures and test sets.
- Ask before adding a dependency or a service.
- Stop and ask only for a reserved decision, listed below. Decide everything else yourself and record the choice in the pull request.

**Reserved decisions.** An agent stops and asks for these and nothing else: the API contract, the database schema, permissions and roles, safety behaviour, retention and deletion, prompts, a new dependency or service, and anything this document marks as open.

**Decisions an agent makes alone:** names, the internal structure of a module, test layout, wording of developer facing errors, screen layout within the listed screens, and library versions among approved dependencies.

**Two kinds of test.** Deterministic tests use `FakeLLM`, cover orchestration and rules, and run on every change. Model evaluations use the real model and judged cases, and run when a prompt or model changes and on a schedule. A model evaluation passes when its metric, measured over repeated runs, stays above its threshold within a stated tolerance. Fixed fake answers are never evidence of extraction or safety quality.

**Tasks**

| Task | Scope | Proves | Done when |
| --- | --- | --- | --- |
| T1 | Repository, integration pipeline, contract stub, rules files, stack confirmed | R16 | The pipeline is green on an empty app |
| T2 | Both schemas, migrations, roles and row level security | R7, R11 | Schema tests pass, and the cross family read test is refused |
| T3 | Sign in, consent, settings and child profile | R11 | A parent can sign up, set retention and add a child |
| T4 | Content tables, lifecycle states, review screen, placeholder gate | R1, R15 | An unreviewed card cannot be served with the flag off |
| T5 | `LLMClient`, `FakeLLM`, prompt versions, output validation, and a minimal evaluation harness with the first judged cases | R9 | Every task runs against the fake with no network |
| T6 | Safety route mechanics: rules, bundled responses, input and output checks, and every failure path in section 6, built against placeholder criteria | R2, R3, R4, R12 | The mechanics and outage tests pass. The clinical safety sets can pass only after the reviewer supplies criteria and expected responses; that gates real families, not this task |
| T7 | Intent, extraction and tagging, with unknown handling | R6, R8 | The extraction set passes and no unstated field is filled |
| T8 | Applicability rules, hybrid search, the context builder, grounded composition, claim level verification, fallback | R1, R9 | The grounding audit set passes |
| T9 | The message endpoint and the Talk screen, with duplicate handling | R2 | A repeated message id creates nothing new |
| T10 | Plans, goals, check ins and the jobs worker | R14 | A check in respects hours, limits and cancellation |
| T11 | Journey list, correction and deletion with the cascade | R10 | A deleted record leaves no derived trace |
| T12 | Full evaluation gates and model comparison | R16 | The same cases run against every candidate model |
| T13 | Account deletion, deletion at providers, retention expiry, consent changes, and restoring a backup after deletions | R10, R11 | A deleted account does not return after a restore, expired text is gone, and a consent change alters what is stored from that moment |
| T14 | Settings and consent screens, the switch for each age band, and the launch country list | R11 | A closed band gives the not covered reply while the safety route still works |

The order is T1 to T5, then T6, then T7 to T11, then T13 and T14, with T12 last. Each task begins with its part of the contract, approved before any code is written. T6 comes before any other pipeline stage, so no later stage can exist without the safety route in front of it.

**Where a person must review.** A person reads every change that touches safety, permissions, deletion, retention or prompts before it merges. Coding agents write those changes, and they do not approve them.

## Open items

| Item | Needed before |
| --- | --- |
| Managed sign in service and hosting provider | T1 ends |
| Retention periods and the backup deletion timeline | T2 ends |
| Safety criteria and wording from the clinical reviewer | Real families use the pilot |
| Reviewed cards for each age band | Real families use the pilot |
| Model provider | T12 has results |
| Time and cost budgets | The first load test |
| Launch countries | T14 ends |
| Card coverage and evaluation thresholds for each age band | A band is switched on |
| Keeping a safety event when storage is off, and the model provider's terms for handling text | Real families use the pilot |
| Starting values to confirm: the context size budget, a ten second reply deadline, a fifteen minute reply cache | The first load test |
| Embedding model, and the result of hybrid against keyword search | T8 starts and ends |
| Grounding audit threshold for adapted replies | Real families use the pilot |
| Founder to confirm: a step can be tried with a check in and no goal | The flows are written |
| Founder to confirm: with storage off, only a session memory that expires after thirty minutes without activity | The flows are written |
| Success criteria for the web pilot | The pilot starts |
