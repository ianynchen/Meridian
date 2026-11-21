# Component: the PRD → FRD journey (milestone 1)

**Status: design, for the owner's approval (2026-11-16).** It designs pieces
4, 5 and 6 of [authoring-pipeline.md](authoring-pipeline.md) together, as one
usable milestone. It starts from the decisions recorded there, in
[document-storage.md](document-storage.md), DEC-0010, DEC-0011, DEC-0012 and
DEC-0014, and changes them only where an owner decision below says so. Two
adversarial reviews (2026-11-15 and 2026-11-16) found 3 critical and 14
major issues; the owner decided each one (§"Owner decisions").

## Terms

Every special term in this document is defined here or in the record it
cites.

- **Operator:** the human who uses Meridian. In milestone 1, the owner.
- **Agent run:** one Tradewind session that Meridian starts for one document
  and one verb (§3), with its repair attempts.
- **Suggestion:** one item, with the items that belong to it, that an agent
  run offers for a document, for example "replace the text of B7", or "a new
  requirement with its two acceptance criteria" (DEC-0020 rule 2). It sits beside the document and is not
  part of it until the operator accepts it (DEC-0020).
- **Save:** the act that makes the next revision. Accepting a suggestion
  saves at once; the operator's own block edit saves when the operator
  presses Save. Every save is the operator's act (DEC-0012).
- **Review item** ("item"): a `thread` row anchored to a block, with a kind
  and a rating (storage §5). **Blocking** and **major** items gate Ratify;
  **advisory** items do not.
- **Review request:** a `review_request` row: a review the agent owes. Ratify
  is refused while one is open (storage §6).
- **Feature:** an item (`FEAT-{prefix}-NN`) in the one FRD of a PRD
  (DEC-0021): a name, a summary, the PRD goals it claims and the PRD passages
  it derives from. Each requirement in the FRD names its feature.
- **Feature extraction** ("extraction"): the step that creates a PRD's FRD
  from the ratified PRD (FR-1.14, ARCHITECTURE §5.2a). The agent suggests the
  feature items; the operator accepts or rejects each one. Example: from a
  search PRD, "Saved searches" (claims GOAL-SRCH-001) and "Search alerts"
  (claims GOAL-SRCH-002).
- **Goal claim:** a feature names the PRD goals (`GOAL-…`) it delivers. Every
  PRD goal must be claimed by at least one feature; an unclaimed goal is a
  **decomposition gap** (FR-1.14c).
- **Program check:** a deterministic check that code runs on a document
  (`check_document`), as opposed to the agent's judgement.

## Purpose

Get Meridian running as soon as possible, so that the owner can go from a
two-box brief to a **ratified PRD**, and from that PRD to its **ratified
FRD**, with agent help through Tradewind. TDD (technical design document)
creation, then work items and coding, come after this milestone.

### Success

On the owner's machine:
1. `meridian serve` starts the API on the local Postgres, and the portal
   opens.
2. The owner writes a brief, gets a full PRD draft from the agent, works it
   (suggestions, edits, reviews, items) and ratifies it.
3. The owner runs extraction, adjusts the features, has the agent draft the
   details of each feature, works the FRD, and ratifies it.
4. When the PRD is saved again, its FRD becomes draft at once. When the PRD
   is ratified again, the FRD gets the program checks and a review against
   the new PRD, and the problems show as items on the FRD.

## Goals, non-goals, anti-goals

- Goals:
  - the full journey above, end to end;
  - each slice usable when it lands;
  - the existing core (`AuthoringService`, the store, the document model)
    reused, not rewritten.
- Non-goals for milestone 1:
  - TDDs, work orders and tickets;
  - multi-user use, login and permissions (but nothing in this design may
    depend on there being one user: the run lock is in the database);
  - editing in place, comments on single blocks (owner decision 10 of
    [high-level-tdd.md](high-level-tdd.md) replaced this), the side-by-side diff
    view;
  - mentions;
  - the outbox drainer and Binnacle ingestion of documents;
  - Codex or LangChain as the engine of Meridian's agents (§2);
  - deployment beyond the owner's machine.
- Anti-goals:
  - an agent that changes a document without the operator's save (DEC-0011);
  - a ratification that the gate would refuse;
  - an agent that can read or write the owner's repositories or files;
  - Node code with app logic or data access (DEC-0009);
  - a test that touches the local production database.

## Owner decisions

### Scope (2026-11-15)

| # | Decision |
|---|---|
| S1 | **Thin slice first.** Pages to create a PRD, view it with its items, edit any block in a plain text box, revise with the agent, accept or reject suggestions, settle items, review and ratify. Then extraction and the FRD loop. |
| S2 | **Local only.** The only user is the owner, with no login. |
| S3 | **The locally installed Postgres is local production.** Docker Postgres (`pgvector/pgvector:pg18`, the CI image) is only for unit and integration tests ([DEC-0015](../decisions/DEC-0015-local-production-and-test-databases.md)). |
| S4 | **Cross-document checks and "children go back to draft" are in milestone 1.** |
| S5 | **Usable slices, one PR each, in order:** 1 start and first draft; 2 work the PRD; 3 PRD → FRD; 4 keep them consistent. |
| S6 | "Blueprint" is "TDD (technical design document)" (DEC-0013). |

### From the first review (2026-11-16)

Each row is the owner's decision on one critical (C) or major (M) finding.
A row that a later decision replaced says so.

| # | Finding | Decision |
|---|---|---|
| C1 | No FRD draft could pass the checks: no act created an FRD, and the system-filled section was never filled | Meridian fills every section declared `populated_by: system` from the document's origin; extraction creates the FRD (§6). *Goal claims: see C-1 and DEC-0021.* |
| C2 | An agent result could land on text the agent did not see | **The document is locked while an agent run works on it.** Each run records the revision it read (§2). |
| M1 | Program-check failures became review items, against FR-1.15 | Agent output that fails a program check is refused before it is stored and repaired in the run. No separate "cross-check" verb. **When a PRD is ratified again**, Meridian runs the program checks on its FRD against the new PRD and raises each failure as a gating item (§7). |
| M2 | No repair loop | Follow FR-1.15 "for now and see how that goes": at most 3 attempts in the same session, then the reason and Retry (§2). |
| M3 | My "flip" transaction contradicted storage §6 | State stays derived. **A PRD save makes its FRD draft at once** (owner: "it can be a typo, or it can be something big … stay on the safe side"; [DEC-0016](../decisions/DEC-0016-a-parent-save-makes-its-children-draft.md)) (§7). |
| M4 | Review findings had no item kind | A new kind `finding` with a class Ambiguous / Conflict / Missing (FR-2.2), in declaration v5 (§4). |
| M5 | The features page went against DEC-0011 ruling 2 | *Replaced by DEC-0021.* First decided as buttons on each feature node (DEC-0017); features are now items in the one FRD, settled as suggestions (§6). |
| M6 | Extraction was not specified | *Adjusted by DEC-0021:* extraction creates the FRD once, from the PRD's latest ratified revision; a failed run does not count. Later PRD changes reach the FRD through the program checks, the `parent_changed` review and Revise (§6, §7). |
| M7 | The review agent did not see earlier decisions | Every verb reads the full document and every earlier item, with its state, reason and replies (§3). |
| M8 | Questions on a narrative section anchor to its header, so no save closed them | **The review agent closes items that the text now answers**, with a quote as the reason (§4). |
| M9 | "No file access" was false | **Claude only, fully isolated** ([DEC-0018](../decisions/DEC-0018-meridian-agents-run-isolated.md)) (§2). |
| M10 | The run status did not fit the tables | A new `agent_run` table; a partial unique index is the C2 lock (§2). |
| — | **Balance between human and agent** (owner: "human can't arbitrarily close an issue agent raised and agent can't block humans forever") | The agent judges the reason of a rejection or deferral of a blocking or major item; it may reopen it once; the operator then accepts the point or **overrules**, and the overrule stays on record ([DEC-0019](../decisions/DEC-0019-human-and-agent-balance-on-items.md)) (§4). |
| — | When a review starts | **The operator starts it with a Review button.** One review covers every open request; Ratify stays disabled until a review completes (§3). |

### From the second review (2026-11-16)

| # | Finding | Decision |
|---|---|---|
| C-1 | Goal claims had no storage and no single owner | First decided: the feature node owns them, visibly. *Replaced by DEC-0021:* the claims are fields of the feature item in the FRD, so the FRD is the single owner and the operator sees and edits them there (§6). |
| M-1 | Revise and Review could read one version and write another | **Each suggestion is accepted on its own, and accept saves at once** ([DEC-0020](../decisions/DEC-0020-accept-saves-at-once.md)) (§2, §5). |
| M-2 | The overrule could be bypassed, and the snapshot lost both sides | Meridian records the reopen (once only); a reopened item offers only **Accept the point** and **Overrule**; the snapshot keeps the reasons and replies (§4). |
| M-3 | Nothing said what happens to an FRD when its feature is split, merged or retired | *Answered by DEC-0021:* **one FRD for each PRD, with one section for each feature** ([DEC-0021](../decisions/DEC-0021-one-frd-per-prd.md)). A split, merge or removal is a change inside the FRD (§6). |
| M-4 | The documents above this design were not updated | Updated in this change (Interface changes). |

### From the third review (2026-11-16)

| # | Finding | Decision |
|---|---|---|
| C1 | Each accepted suggestion is a save, and a save ran every check, so an FRD being built could not be saved | **"B": two levels of checks, and a suggestion is one item with the items that belong to it** (a requirement with its acceptance criteria) (DEC-0020 rules 2 and 8). Save runs the checks that must always hold; Ratify runs the completeness checks, which the page shows as gaps until then (§2, §6). |
| M1 | Two detail runs could suggest the same item ids | **"A": Meridian assigns every item id, not the agent.** Suggestions use temporary labels ("R1", "R1.1"); on accept, Meridian gives the next free id (`REQ-SRCH-001`, `AC-SRCH-001.1`) and rewrites the references inside the suggestion. Same rule as block ids (pipeline decision 1) (§2). |
| M2 | A PRD NFR and an FRD NFR could get the same id | **An FRD NFR's id inherits from the PRD** (the owner's `PREFIX-xxx.yyy` rule, agreed 2026-11-16): `NFR-SRCH-001.1` tightens `NFR-SRCH-001`; a new feature NFR that tightens nothing uses `000`: `NFR-SRCH-000.1`. A PRD id has one number part and an FRD NFR id two, so they never collide. Only NFRs exist in both documents; `FEAT`, `REQ` and `AC` exist only in the FRD (§6). |

### From the review of the fixes (2026-11-16)

| # | Finding | Decision |
|---|---|---|
| M-A | Raising review items still ran every document check, so a review of an FRD being built failed | **"A": raising items runs only the item checks** (kind, rating, anchor, forced ratings). Raising an item changes no text, so the document checks do not run (§2, §7). |
| M-B | An NFR id could disagree with its `tightens` field | **"A": `tightens` cannot change after the NFR is saved**; to change it, the operator removes the NFR and adds a new one, which gets a correct new id. A save-level check: the `xxx` of an FRD NFR id equals the number of its `tightens` (or `000` when empty), and a change of `tightens` is refused (§6). |
| M-C | A feature split could not be accepted: a separate suggestion pointed to a new item's label | **"A": a split or merge is one suggestion** that carries every change to existing items that it needs (DEC-0020 rule 2 extended to restructures). The operator accepts or rejects the whole split (§6). |

**Design reviews stop here** (owner, 2026-11-16): "stop reviewing. There will
always be issues. It's better to create the product so we can get a feeling
of how it works then move from there." Remaining questions are settled while
building.

## Design

### 1. Running Meridian (slice 1)

- **`meridian serve`**, a command in `apps/meridian-cli`, starts the API
  (`apps/meridian-api`) with uvicorn, **one worker and no reload** (agent
  runs are asyncio tasks in that process), and logs the URL. The CLI imports
  the API only in this command; the CLI's `serve` extra installs the API and
  Tradewind, so the other commands and the core tests do not need them.
- **Configuration:** `meridian.toml`; its path is a flag, with a default in
  the user's config folder. It holds:
  - the database DSN;
  - the operator's actor id (`human:…`);
  - the Tradewind profile (the Claude models for each tier);
  - the scratch folder for agent turns. It must be outside any Git
    repository; `serve` refuses to start otherwise.

  There are no secrets in it: the agents use the Claude subscription login.
- **Database:** the owner creates the database once (RUNBOOK: `createdb
  meridian`, then `CREATE EXTENSION vector`). `serve` applies pending
  migrations at start. It never creates or drops a database.
- **Tests:** `scripts/check.sh` starts a throwaway Docker Postgres when
  `MERIDIAN_TEST_DSN` is not set, and stops it afterwards. The test fixtures
  refuse any DSN whose database name does not end in `_test` (DEC-0015).
- **Portal:** `pnpm --filter meridian-web dev`. It calls the API through a
  TypeScript client generated from the API's OpenAPI schema (the generator
  is the builder's choice; it replaces the placeholder `client.ts`). The API
  allows CORS for the portal's origin only.
- **Identity:** `application/identity.py` stays the one place that builds an
  `Actor`. `operator()` takes its id from the configuration, not the
  hard-coded `OPERATOR_ID`. A new `agent()` builds the actor that raises
  agent items; `engine()` stays the actor of Meridian's own acts. No login
  (S2).

### 2. The agent runner (slice 1)

One application module, `meridian.application.assistants`, runs every agent
turn through Tradewind (NFR-3). Tradewind is called directly, with no
adapter package (ARCHITECTURE §6).

- **Engine: Claude only, isolated** (M9, DEC-0018). Each turn:
  - starts Claude with `setting_sources=[]`, through a new Tradewind option
    (Tradewind 0.14, a separate PR before slice 1). The Claude SDK then loads
    no user or project settings, plugins, hooks or MCP servers. Nothing
    edits `~/.claude`;
  - has Claude's built-in tools off (`tools=[]`, already in Tradewind);
  - uses a deny-all permission broker, so any tool call is refused;
  - runs in a fresh, empty folder under the scratch folder.

  A live test asks the agent to read a known file and shows that it cannot.
  Codex is not used for Meridian's agents until Tradewind can isolate it in
  the same way.
- **Structured output:** each turn passes a generated output schema as
  `output_schema`. Today `application/docmodel/schema.py` generates only the
  first-draft schema; the plan adds generated schemas for the change list
  (revise, detail), the extraction output and the review output, each inside
  the vendors' strict subset (no free-form `fields` object). The system prompt is
  `format_instructions` (which already carries the lane rules) plus the
  verb's own instructions. The result is `TurnResult.structured_output`.
- **Meridian assigns every item id** (third review, M1). The agent writes
  temporary labels in its suggestions ("R1", with "R1.1" and "R1.2" for its
  criteria; "F1" for a feature) and refers to them inside the suggestion.
  On accept, Meridian gives each new item the next free id of its pattern
  — the highest number ever used for that pattern in the document plus one,
  so a deleted id is never reused — and rewrites the references. This also
  holds for the first draft: the first-draft schema stops asking for `id`
  (`schema.py`), and `build_first_draft` assigns the ids. The agent never writes an item id, as it
  never writes a block id (pipeline decision 1); it may cite ids of saved
  items and of the parent PRD.
- **Accepting a suggestion** (DEC-0020):
  - it applies the suggestion to the latest revision and saves, in one
    transaction; it does not close items as `edited` (only the operator's
    own edit does that, storage decision 16), so an item on that block still
    goes through the review and DEC-0019;
  - an insert with no anchor goes to the end of its section; a suggestion
    whose anchor block, or whose target block, changed or was deleted after
    the run made it is out of date (DEC-0020 rule 7). Each suggestion records
    the hash of each block it reads, so the test is exact;
  - **Ratify is refused while suggestions wait**: decide them first, as the
    gate refused a live proposal before (storage §6).
- **Raising items runs only the item checks** (M-A): kind, rating, anchor
  block and forced ratings. It changes no text, so the document checks do not
  run; this holds for the review run, the extract gap report and the
  program-check findings of §7.
- **Two levels of checks** (DEC-0020 rule 8). The **save level** runs at every
  save and on agent output: each item's shape and fields, id format and
  uniqueness, references into the parent PRD, and references to saved items.
  The **completeness level** runs at Ratify and on the page: required sections
  filled, every requirement with an acceptance criterion, every goal claimed,
  every feature with a requirement. A gap at the completeness level never
  refuses a save. In finding codes: `section-missing`, `ref-uncovered` and the
  new goal and feature coverage codes are completeness level; every other
  code is save level.
- **Repair loop** (M2, FR-1.15): before anything is stored, the run's whole
  output, applied to its base revision, goes through the save-level checks
  (only a failure that the base does not already have counts), and through
  the legality of every close and reopen it asks for (§4), and through the
  run-level checks of its verb: extract — every PRD goal is claimed by at
  least one suggested feature; detail — every requirement suggestion carries
  at least one acceptance criterion. If any fails, or if the turn completed
  with no structured output, Meridian sends the reasons back in the same
  session ("R1.1 points to R3, which is not in your output. Fix it."). At most 3 attempts; then the run fails with the reasons. The cap is
  FR-1.15's, to be checked again with real runs.
- **All or nothing:** a run's whole result (suggestions, items, closes,
  reopens, and the review completion) is stored in one transaction. A
  Retry therefore never meets half of an earlier result.
- **Outcome rules** (piece 4, decision 12, for every verb): success needs
  status `completed`, `end_reason == "end_turn"` and output that passes the
  checks. Any other outcome stores nothing, shows the reason (Tradewind's
  message verbatim) and offers **Retry**.
- **Run records and the lock** (C2, M10): a new table `agent_run` (migration
  0003):

  | column | meaning |
  |---|---|
  | `id`, `document_id` | the run and its document (for extraction, the PRD) |
  | `verb` | `draft`, `revise`, `review`, `extract`, `detail` |
  | `base_revision_id` | the revision the agent read (NULL for a first draft) |
  | `state` | `running`, `succeeded`, `failed` |
  | `reason` | why it failed; NULL otherwise |
  | `attempts` | repair attempts used |
  | `usage` | Tradewind's usage for the run (tokens, cost), jsonb |
  | `started_at`, `ended_at` | times |

  - A partial unique index on `document_id WHERE state = 'running'` allows
    one running run per document. **This is the lock.** While it exists, the
    store refuses edits, accepted suggestions, item settlements and a second
    run on that document. It holds with more users and more processes.
  - A run's result is stored only if the document's latest revision is still
    `base_revision_id`; the items it raises anchor to that revision. The PRD
    revision that an FRD run read is not recorded or checked: a PRD
    ratification during the run reaches the FRD through the program checks
    and the `parent_changed` review, as every PRD ratification does (§7).
  - At start, `serve` marks each `running` row `failed` with "Meridian
    restarted", which releases the lock. The page offers Retry.
- **Observability:** an `on_event` logger and the run's usage are written to
  the log with the document id and run id (DEC-0010); the usage is also
  stored on the run, so cost can be summed per document and per gate.
- **Live tests:** each verb has a live test, gated by
  `MERIDIAN_RUN_AGENT_LIVE=1`, never in CI, run by the owner, time-boxed,
  with the cheapest model.

### 3. The verbs

| Verb | Input | Output |
|---|---|---|
| **draft** (PRD) | title and brief | one suggestion, the full PRD, plus items |
| **revise** (PRD or FRD) | the full saved document, the operator's note, all items with state, reason and replies, and the suggestions still waiting; for the FRD, the parent PRD | suggestions, one item with its dependants each, that cite the note (DEC-0020) |
| **review** (PRD or FRD) | the full latest revision; all items with state, reason and replies; the open review requests; for the FRD, the parent PRD and, for a `parent_changed` request, the PRD diff | new items, replies, items now answered, and judgements on rejection and deferral reasons (§4) |
| **extract** (creates the FRD) | the PRD's latest ratified revision, with its overrules | one suggestion for each feature item, plus a gap report (§6) |
| **detail** (one feature) | the FRD, the feature item, the parent PRD | suggestions for that feature's requirements, acceptance criteria and NFRs (§6) |

- The rules of piece 4 and piece 6 apply as written, except where §4 changes
  decisions 4, 6 and 7: draft first; four kinds of response on a draft; the
  agent rates and rules fix the effects; lanes; two response modes; new text
  gets a fresh review.
- **Full context** (M7): every verb that reads a document reads all of it,
  with every earlier item, its state, its reason and its replies. The agent
  needs this to avoid raising a settled item again (piece 4, decision 5), to
  review blocks that have no item yet (decision 12), and to judge reasons
  (§4).
- **When a review runs** (owner decision): saves, rejections and deferrals
  write review requests, as storage §6 says. **The operator starts the
  review with the Review button.** One review of the latest revision
  completes every earlier open request (storage §6). If no request is open,
  pressing Review writes one (reason `requested`), so the operator can ask
  for a review after a reply. Ratify stays disabled with "Review needed"
  while a request is open.
- **FRD runs need a ratified PRD.** Extract, detail, revise and review on the
  FRD start only while the PRD's latest revision is ratified; they read that
  revision.
- **Notes forward** (piece 4, decision 9): an agent writes nothing into
  another document. Content outside its lane becomes an advisory item that
  names the target document type, through the declared `goes_to` table.
- **Standing decisions** (piece 4, decision 8): there are no product-level
  decision records yet, so the agents read none in milestone 1.
- A run that raises no items does not call `raise_items`.

### 4. Items: kinds, closing, and the balance between human and agent

- **The `finding` kind** (M4): declaration v5 adds `finding`, with a field
  `class`: Ambiguous, Conflict or Missing (FR-2.2). v4 stays frozen. The
  store already accepts the kind and has the `class` column. Review runs
  raise findings; the draft verbs keep the four draft kinds. The program-check
  items of §7 are findings too, raised by Meridian (`engine:` actor), and
  anchor to the latest saved revision.
- **The agent closes answered items** (M8). Its review output can say that
  an open item of any kind is now answered, with a quote of the text that
  answers it. Meridian closes the item `answered`, with the quote as the
  reason. This is how a question on a narrative section's header closes
  after the operator edits the paragraph under it. To answer in words only,
  the operator replies on the item and presses Review.
- **The balance** (DEC-0019): neither side has full freedom.
  1. The operator rejects or defers a **blocking or major** item, with a
     reason. It is recorded at once and writes a review request (`rejection`
     or the new `deferral`). Ratify waits for that review.
  2. The review judges the reason. If it answers the problem, the item stays
     closed. Example: "Measured as a yes/no in user tests" answers
     "GOAL-SRCH-001 has no success measure".
  3. If it does not, the review **reopens the item once**, with its evidence
     as a reply. Example: "FR-1.10 requires a measurable success condition;
     'not important' gives none." The item gates again. Meridian records the
     reopen (`thread.reopened_at`); a second reopen fails the repair check.
  4. A reopened item offers only **Accept the point** (the operator then
     fixes the text) and **Overrule** (a reason). An overrule closes the item
     `overruled`; it is final, with no second round.
  5. The ratification snapshot keeps each item's reason and replies, so
     every overrule keeps both sides. The agents of child documents receive
     the parent's overrules (§3).

  Advisory items keep today's rule: a rejection is final and writes no
  review request.

### 5. The pages (slices 1–3)

All inputs are plain text (DEC-0011, DEC-0012).

- **Documents:** the PRDs, each with its FRD under it. Each row shows its
  state (draft or ratified, derived) and any running run.
- **New PRD:** the title and the two boxes. Submit starts the draft run.
- **Document** (PRD or FRD):
  - the blocks by section; each block has **Edit** (a text box, then Save or
    Cancel);
  - a **Revise** box: a note to the agent;
  - the waiting suggestions, each with **Accept** (saves at once) and
    **Reject** (a typed reason); an out-of-date suggestion cannot be
    accepted (DEC-0020);
  - while a block's text box is open (an unsaved edit), Accept, Revise,
    Review and Ratify are disabled;
  - the items, with Accept, Reject (reason), Defer (reason) and Reply; a
    reopened item offers only **Accept the point** and **Overrule**;
  - the **Review** button;
  - the run status and Retry; while a run works, every act on the document
    is disabled and the page says why;
  - **Ratify**, disabled while the gate would refuse, with the gate's reason
    from a read-only gate check in the API (piece 5, decision 4).
- **The PRD page also has:** **Extract** (when §6 allows it), and a link to
  its FRD.
- **The FRD page also has:**
  - the features, each with its goal claims and a **Draft details** button;
  - **Goal coverage:** each PRD goal with the features that claim it; a goal
    with none is marked as a gap;
  - when the PRD has changed: "The PRD changed (revision N, not ratified)",
    derived, never stored.

### 6. Extraction and the FRD (slice 3)

One FRD for each PRD, with one feature item for each feature (DEC-0021).

- **The FRD structure** (declaration v5):
  - **Features**: a list of `FEAT-{prefix}-NN` items, each with a name, a
    summary, `goals` (references to PRD goals) and `derived_from`
    (references to the PRD blocks it derives from);
  - each **requirement** (`REQ-{prefix}-NNN`) and each feature NFR has a
    required `feature` reference; acceptance criteria belong to requirements,
    as before;
  - **Parent PRD link**: system-filled, the PRD only;
  - the FRD uses its PRD's prefix and its title. `FEAT`, `REQ` and `AC` ids
    exist only in the FRD. A feature NFR's id inherits from the PRD (M2):
    `NFR-{prefix}-xxx.yyy`, where `xxx` is the PRD NFR it tightens, or `000`
    for a new one, and `yyy` counts within it. Example: `NFR-SRCH-001.1`
    tightens `NFR-SRCH-001`; `NFR-SRCH-000.1` is new. The v5 pattern is
    `NFR-{prefix}-NNN.N`. A save-level check replaces the stem rule for these
    NFRs: the `xxx` part equals the number of `tightens`, or `000` when it is
    empty; and `tightens` cannot change after the NFR is saved (M-B) — to
    change it, remove the NFR and add a new one;
  - other text that changes in v5: `created_from` (the FRD is created by
    extraction, not from a feature node); the lane text (the features of
    one product, not one feature); Out of Scope names other features, not
    sibling FRDs.
- **Extract** (once for each PRD): available on the PRD's latest revision
  when it is ratified and the PRD has no FRD yet. The run creates the FRD
  (Meridian fills the system-filled sections) and suggests one feature item
  for each feature. A failed run creates nothing, so Extract stays available.
  - The prompt carries the feature test (FR-1.14a: own acceptance criteria)
    and the split and merge rules of DEC-0014.
  - Program checks, with the repair loop: every cited goal and block exists
    in the PRD revision; every PRD goal is claimed by at least one suggested
    feature.
  - The run also raises a **gap report** as an advisory `finding` (class
    Missing) on the Features section: in milestone 1 there is no Sextant
    model and no Binnacle decision, and FR-1.14d says extraction "MUST
    report that it decomposed without knowledge of the current system".
- **The operator settles the features** as suggestions: Accept or Reject
  each one (DEC-0020). A split or merge is **one** suggestion with every change
  it needs — the changed feature, the new feature and the moved requirements
  (M-C) — accepted or rejected as a whole. The operator can add a feature by hand, or ask for
  one with Revise. A split, merge, rename or removal is a Revise suggestion
  or an edit; a split keeps the id on one part, and a merge names the
  surviving id (FR-1.14b).
- **Draft details:** on each accepted feature, the detail run suggests that
  feature's requirements, acceptance criteria and NFRs. The operator settles
  them as suggestions. This keeps the features adjustable before any detail
  is written.
- **Goal claims and coverage:** the claims are fields of the feature item,
  so the FRD owns them, shows them and edits them like any field.
  - Save level: each claimed goal and each cited block must exist in the
    PRD revision the FRD reads; each reference points to a saved item.
  - Completeness level, at Ratify and on the FRD page: every PRD goal claimed
    by at least one feature; every feature has at least one requirement with
    an acceptance criterion (FR-1.14a); every requirement names a feature;
    required sections filled. A gap is shown, and Ratify refuses, but a save
    that leaves a gap is allowed, so a split or merge can be done in steps.
  - A detail suggestion is one requirement with its acceptance criteria
    (DEC-0020 rule 2), so they are accepted together.
- **Ratify** the FRD as a whole (DEC-0021).

### 7. Keeping them consistent (slice 4)

- **The derived state** (M3, DEC-0016). The FRD is ratified only while:
  1. its latest ratification covers its own latest revision;
  2. that ratification pins the PRD's latest ratification; and
  3. that PRD ratification covers the PRD's latest revision.

  So a PRD **save** makes the FRD draft at once, with nothing written to the
  FRD. FRD Ratify refuses while the PRD is draft, and pins the PRD's latest
  ratification. Open items do not set the state; they gate the Ratify act.
  The `document_state` view gains condition 3 (migration 0003).
- **At each PRD ratification**, for its FRD:
  - Meridian runs the program checks against the new PRD (for example, every
    claimed goal still exists) and raises each failure as a gating `finding`
    (class Conflict or Missing), as `engine:` (M1). These are not agent
    output, so FR-1.15 does not apply to them;
  - Meridian writes a review request with the new reason `parent_changed`.
    The review reads the PRD diff between the PRD revision that the FRD's
    latest ratification pins (or, before any FRD ratification, the revision
    that extract read) and the new one, and raises judgement
    findings on the affected features, for example "Search alerts sends
    email, but the PRD now says no email notifications" (this is FR-1.14f's
    "advisory review items on the affected features", raised on the feature
    items, with the rating the agent gives);
  - the operator fixes the FRD with edits or Revise; a new goal with no
    feature shows as a gap in Goal coverage, and Revise can suggest a feature
    for it.

  These run at the ratification, not at each PRD save: the FRD cannot be
  ratified before then, so a review of text that is not final is wasted.
- **Known failures do not block other work.** A save or a suggestion on the
  FRD is refused only for a **new** program-check failure. A failure is
  known while an open `engine:` finding has the same check code on the same
  block. Example: the FRD has the open item "GOAL-SRCH-002 no longer
  exists"; the operator edits an unrelated block, and the save succeeds.

## Interface changes

- `apps/meridian-cli`: `meridian serve`, with a `serve` extra.
- `apps/meridian-api`: REST endpoints over `AuthoringService` and the
  assistants; reads for documents, suggestions, items, review requests, runs,
  goal coverage and the gate check. The OpenAPI schema is the contract for
  the generated client.
- `meridian.application.assistants`: the runner and the verbs.
- `meridian.application.identity`: the operator id from configuration;
  `agent()`.
- The core:
  - the run lock in every write act, and the base-revision guard;
  - suggestions: store a run's change list as separate suggestions; accept
    one (apply it and save, in one transaction); reject one; mark out of
    date (DEC-0020);
  - create the FRD at extraction, and fill system-populated sections;
  - items: the `finding` kind; close as `answered` by a review; reopen once
    by a review; `overrule`; a deferral of a blocking or major item writes a
    review request; an operator Review writes a `requested` request;
  - the parent conditions in the derived state and in Ratify;
  - the PRD-ratification step for the FRD (checks, `parent_changed`);
  - the program checks into the parent PRD, and the coverage checks at
    Ratify.
- Migration 0003:
  - `agent_run`;
  - suggestions replace whole proposals (DEC-0020): a state for each
    suggestion (waiting, accepted, rejected, out of date) and the block hashes
    it read; `proposal_one_live_idx` and the `live`/`superseded`/`saved`
    states of migration 0001 are dropped or replaced;
  - `thread.state` gains `overruled`; `thread` gains `reopened_at`;
  - `review_request.reason` gains `deferral`, `parent_changed` and
    `requested`; its CHECK that ties `thread_id` to `rejection` also covers
    `deferral`;
  - the ratification snapshot keeps each item's reason and replies;
  - `document_state` gains the parent's condition 3 (DEC-0016);
  - the `feature_node` table and the `document.feature_node_id` CHECK are
    removed; at most one FRD for each PRD (DEC-0021; no FRD exists yet).
- Declaration v5: the `finding` kind and its `class`; the FRD restructured
  (Features section, `feature` references; Parent PRD link without a feature
  node).
- Tradewind 0.14 (a Tradewind PR first): the Claude isolation option.
  Meridian pins it.
- Decision records: DEC-0015 to DEC-0021.
- Doc updates in this change: REQUIREMENTS (FR-1.2, FR-1.6, FR-1.7, FR-1.13, FR-1.14
  to FR-1.14f, the FRD sections table); ARCHITECTURE §3, §4 and §5.2a;
  `document-storage.md` §3 and §6; `authoring-pipeline.md` (piece 4,
  decisions 4, 6, 7, 11, 14 and 16; the pieces table); PROJECT.md rows.

## Built in slice 3

The rulings made while building:

- The features section is found by its dotted `covers` ref (for example `features.goals`
  covers `prd.goals`). No code names the section.
- The gap text is fixed: "Extraction decomposed the PRD without knowledge of the current
  system: no architecture model and no recorded decisions were available (FR-1.14d)."
- Draft details is a revise run with verb `detail` and a note from `prompts/details.md`.
- Extract runs on the PRD, with the PRD's run lock. One transaction then creates the FRD.
- The API sections report `item_fields` and `system_filled`, so the Add form knows the
  fields of an empty section.
- The stem check allows a single `feature` ref; numbering and the stem message stay
  in the stem rule.

## Built in slice 4

The rulings made while building:

- Engine findings at PRD ratification are kind `finding`, class `conflict`, rating `major`.
  The spec says "Conflict or Missing" and "gating"; a failing reference is the FRD
  conflicting with the PRD. Cost if wrong: small (one constant).
- A "known failure" is a failure that the base revision already has (the existing
  `_new_failures`). It is not "an open engine finding with the same code on the same
  block". The effect is the same in the real scenario, and no new check code is stored.
  Cost if wrong: small.
- PRD Ratify is refused while a run works on its FRD, because the child writes need the
  FRD's lock. Cost if wrong: small. The PRD's gate shows the same reason, so the Ratify
  button is disabled.
- The ratify gate lists every finding against the PRD (every reference that does not
  resolve), not only the completeness findings. A save may keep a known failure, and an
  edit of the block closes its engine finding, so without this rule an FRD with a broken
  reference could be ratified. Cost if wrong: none.
- A `parent_changed` request is written even when another request is open on the FRD (the
  store's dedupe is for the Review button only). The spec says each PRD ratification writes
  one; without it the review would miss the PRD diff. Cost if wrong: none.
- The diff base is the PRD revision that the FRD's latest ratification pins, or, before any
  FRD ratification, the extract run's `base_revision_id`. The diff ends at the PRD's latest
  ratified revision.
- No live test for slice 4: the `parent_changed` review is a review run, and the slice-2
  review live test covers the engine path. Cost if wrong: none.

## Direction after milestone 1 (not decided)

From DEC-0021: one high-level TDD for each PRD and FRD pair, and one or more
low-level TDDs, each a separate document, for each component that the
high-level TDD names; work orders come from the low-level TDDs. Two costs to
decide at that stage: with DEC-0016, any FRD save makes every TDD below it
draft (the fix, if needed, is links by requirement id); and all features are
ratified together.

Decided since: the two levels are separate documents, and a save of the
high-level TDD makes a low-level TDD draft only when it changes an item that
the low-level TDD cites
([DEC-0022](../decisions/DEC-0022-tdd-levels-and-invalidation-by-cited-item.md)).
The FRD-to-TDD cost above is still open.

## Known issues, recorded and not designed for

Low-probability cases in the real scenario.

- **A review closes an item as answered when it is not.** The quote shows
  the text it relied on. The operator replies and presses Review; a manual
  "reopen" act is not in milestone 1.
- **Two suggestions from one run change the same block.** Accepting one
  makes the other out of date (DEC-0020); the operator asks again.
- **An insert at the end lands inside a split block.** One suggestion
  replaces a section's last block with two paragraphs and also inserts at the
  end: the insert anchors to the replaced block's id, which only the first
  paragraph keeps, so the order is "A, C, B". The operator sees the
  suggestion before Accept, and can reject it and ask again.
- **The process dies during a run.** The run is marked failed at start; the
  operator retries.
- **FR-1.14b's "record how identity was disposed"** has no field once
  `feature_node` is gone: a feature split is a replace, an insert and changed
  references. Impact is low while no TDD exists; record the disposal in the
  suggestion's reason, and design a field with the TDD stage.

## Left to the builder

- Endpoint shapes and names, and the client generator.
- Page layout and styling: plain and usable.
- The polling interval for run status.
- The exact list of program checks into the parent PRD, from REQUIREMENTS
  (listed in the plan).

## Acceptance (per slice)

- **Slice 1:** `serve` starts on the local Postgres; a PRD is created; a
  real draft arrives as a suggestion (live test) and is accepted or
  rejected; the isolation live test passes; the lock refuses a second run.
- **Slice 2:** a block edit makes a revision; Revise makes suggestions, each
  accepted or rejected on its own; Review completes the open requests; items
  are settled, closed as answered, reopened and overruled; the gate refuses,
  then allows Ratify.
- **Slice 3:** Extract creates the FRD with feature suggestions and a gap
  report; features are accepted, added, split and merged; Draft details
  suggests requirements; Goal coverage shows gaps; the FRD is ratified.
- **Slice 4:** a PRD save makes the FRD draft; a PRD ratification raises the
  program-check findings and a `parent_changed` request; the FRD is ratified
  again against the new PRD.
- **Each slice:** unit and integration tests on Docker Postgres; the live
  agent tests, run by the owner; no test reaches a DSN whose name does not
  end in `_test`.

## Minor review findings, resolved in this design

First review:
1. Ratify shows the gate's reason from a read-only gate check.
2. The config holds only the operator's actor id.
3. ARCHITECTURE §3 shows Tradewind in the application layer.
4. Tradewind is installed only with the `serve` extra.
5. The test-database guard is a name rule (`_test`).
6. One uvicorn worker, no reload.
7. The scratch folder must be outside any Git repository.
8. A run with no items does not call `raise_items([])`.
9. The missing list reads are named (Interface changes).
10. The lane text is not repeated: `format_instructions` already has it.
11. CORS allows the portal's origin only.
12. The decision-11 update names all three Tradewind backends.
13. Usage is stored per run, so cost can be summed per gate.
14. M8's Answer button is replaced by the review closing answered items.

Second review:
1. Migration 0003 is listed in full: the `document_state` condition and the
   `deferral` CHECK included.
2. Program-check findings anchor to the latest saved revision.
3. A run's result is checked in full in the repair loop and stored in one
   transaction.
4. `identity.py` gains `agent()` and the configured operator id; `serve`
   installs through an extra; a turn with no structured output is a repair
   attempt.
5. Third review: Ratify waits for undecided suggestions; an accepted
   suggestion does not close items as `edited`; insert placement and the
   exact out-of-date test; the full migration list; storage §4 and §6,
   FR-1.7 and DEC-0014 amended; the identity-disposal gap recorded as a
   known issue; the `parent_changed` baseline; the parent check on a run's
   result; the schema work named; the remaining v5 text changes listed.
6. Builder questions answered in the design: Review with no open request
   (§3); FRD checks read the PRD's latest ratified revision (§3, §6); the
   key of a known failure (§7); the FRD's prefix and title (§6); which items
   a review may close (§4); FRD runs need a ratified PRD (§3); the diff of a
   `parent_changed` review (§7); what the lock refuses (§2).
