# Owner brief (MERIDIAN-89)

Status: built, 2026-11-30.

## 1. Why

A TDD or a low-level TDD is long because a coding agent builds from it. Trial 7: the TDD has 18,577
words, the Meridian web low-level TDD 16,529, the Meridian API low-level TDD 13,467. That detail
is needed; its length is not the problem (owner ruling 2026-11-30). The problem: the owner cannot
read all of it, and nothing helps the owner get the essential points quickly.

The owner's reading test (2026-11-30, Meridian web low-level TDD, with "What needs you",
what-needs-you.md) failed for three reasons:

1. **No overview.** Nothing says what the design is about or how it works. The Design Summary is
   one dense paragraph (136 words); the flows are folded and written for the builder.
2. **Terms assume knowledge.** Example, a DD-PRI1 question: "How does the web know the direction
   and the distance of a Back or Forward move?" Nothing says why the web needs to know it.
3. **Blocking items need a jump.** "Waiting on you" shows one line and a link; the owner jumps to
   the item to understand it, so reading time does not go down.

## 2. What it does

- After each review of a TDD or a low-level TDD, one model session writes an **owner brief** of the
  reviewed revision, in five parts: what this is, how it works, the decisions that matter, the
  risks, and what is not built. Each statement cites the blocks it comes from; code checks the
  citations.
- The page shows the owner brief at the top. Each statement links to its blocks.
- Each item in "Waiting on you" opens in place: its explanation (readable-items) and the reply and
  accept controls, with no jump.

The owner brief is a reading aid, not part of the document: it is not a section, the review does
not read it, the builder does not build from it, and nobody ratifies or edits it. A fix goes to
the sections; the next review makes the owner brief again.

Name: "owner brief" (`owner_brief` in code), never "brief", because the PRD's brief already exists
(`brief_problem`, `brief_proposal`).

## 3. Design

### 3.1 Where it runs

In the review run's `submit`, for a document of type `tdd` or `low-level-tdd` only. A fourth side
session of the run (after completeness, rating and explain), session verb `owner_brief` (added to
`SESSION_VERBS` in the CLI config, like `explain`; a session verb needs no migration).

- It does not use the review's items, so it runs **at the same time as the explain pass**
  (`asyncio.gather`), after `apply_review`. With the explain pass off, it runs alone at that
  point.
- Same failure and time rule as the explain pass (readable-items §3.6): its own inner time-out
  (the smaller of 300 seconds and the cap's time left less 30 seconds), no run with less than 60
  seconds left, a failure loses only the owner brief and records `failed`; the review stays
  `succeeded`.
- `usage["owner_brief"]` is `{"state": "running"}` before `apply_review`, as `usage["explain"]`,
  and the page's pending rule (`_explain_pending` and the poll window) covers it the same way, so
  the page keeps polling until the owner brief is stored or failed.
- A run that `apply_review` refuses makes no owner brief.

### 3.2 Its input

- The whole reviewed revision: `render_markdown(declaration, title, stored)` with its block
  markers, as the explain pass.
- For a low-level TDD: the text of each parent Design Decision in its Design Summary's `follows`,
  in the prompt (short; from the ratified parent).
- The `read_items` tool with its own `ReadBudget`, for any other ancestor block.
- No review items: the owner brief is about the design, not about the open findings.

### 3.3 Its output

The side session reads a list (`_side_session` asserts a list), so the output is a list of one:

```json
{"owner_brief": [{"what": [S], "how": [S], "decisions": [D], "risks": [S], "not_built": [S]}]}
S = {"text": str, "cites": [block id]}
D = {"id": str, "background": str, "choice": str, "effect": str, "cites": [block id]}
```

- `what`: 3 to 5 sentences. What the component or system is for, who uses it, and where it sits.
- `how`: 3 to 8 numbered steps of the main flow, from the owner's view ("You choose a file. The
  page sends it to the server …"). Other flows by name only, in one closing step.
- `decisions`: at most 8. Only decisions whose choice changes what the owner or a user gets, or
  what it costs; not a technical choice that a builder can change with no visible effect.
  - `id`: the item id of a Design Decision of this document, or of one in its `follows`.
  - `background`: why this is a question at all, in at most 3 sentences.
  - `choice`: what was chosen, in plain words.
  - `effect`: what it means for the owner or a user, with one example.
- `risks`, `not_built`: at most 5 each, from the Risks section and the `not_built` field.
- Every term that a reader outside this project does not know is explained where it first
  appears (readable-items §3.4, "each explanation stands alone"). No ids in `text`, `background`,
  `choice` or `effect`; ids go in `cites` and `id` only.
- ASD-STE100 (the shared `ste.md` rules).

### 3.4 Code checks

- **Citations are block ids.** Sections with no `id_pattern` (Design Summary, Risks, Internal
  Structure, Current Architecture) have no item ids, so `cites` holds block ids (the markers that
  `render_markdown` writes). Each must be a block of this revision or of an ancestor's ratified
  revision. A citation that is not is dropped; a statement left with no citation is dropped.
- **A decision's `id`** must be the item id of a Design Decision of this document, or one listed
  in its Design Summary's `follows` (read from the block). Else the decision is dropped.
- **No ids in the text parts:** the id pattern of the document graph (`_id_pattern`) finds none in
  `text`, `background`, `choice` or `effect`.
- The counts of §3.3; no control character; every part present.
- A failed check that is not a drop (count, id in text, missing part) gets one repair turn. At most
  2 turns. `usage["owner_brief"]["dropped"]` lists the drops.
- An empty `what` or `how` after the drops: no owner brief is stored (`failed`, with the reason).

### 3.5 What code stores and shows

- A new nullable column `owner_brief jsonb` on `revision` (migration 0024, the column only),
  written on the reviewed revision (`run.base_revision_id`). A later review of the same revision
  writes it again.
- **Code resolves each citation when it stores:** each block id becomes
  `{document_id, section_id, block_id}`, so the page can link to a block of this document (open
  its section, then scroll: `showBlock`) or of an ancestor (a link to that document's page with
  the block anchor).
- The document view gets `owner_brief`: the stored content and the `revision_seq` of the newest
  revision that has one; null when none has. The API and its generated types.
- The page shows the owner brief above "What needs you", in its five parts, open. Each statement
  has links to its cited blocks. A decision shows its id as the link, then background, choice and
  effect.
- When the owner brief's revision is not the latest, the page says: "This brief is from revision
  N. The document is now at revision M; the next review makes a new brief." While
  `usage["owner_brief"]` is `running`, the page says "A new brief is being written."
- `usage["owner_brief"]`: the state, the counts per part, the drops and the tokens.

### 3.6 Blocking items open in place

Web only. The reply box and the **Accept** button of `ItemRow` move into one component that both
use (today they are inline in `ItemRow`, with local state). Each line of "Waiting on you"
(what-needs-you §3.1) is a fold. Open, it shows the item's full note, its explanation
(`ExplanationParts`, the same component as the Items list), and that reply and accept component.
The fold has no `item-<id>` anchor, so the link to the item in the Items list still goes to the
Items list.

### 3.7 The switch and the model

`[agents] owner_brief_pass`, default `true` since 2026-11-30: the owner's reading test (§4.3) passed
("this is way better ... so much easier to read").
`[agents.verbs] owner_brief` names its profile.

## 4. Measure

1. Unit tests: the checks of §3.4 (a citation that is no block, a statement with none, a decision id
   that is not a Design Decision or not followed, an id in a text part, a count over its limit),
   the citation resolve, the store and the view field, the page's "from revision N" and "being
   written" lines, and the fold with its reply and accept.
2. On copies of the trial-7 database: one review each of the TDD and the Meridian web low-level
   TDD with the switch on. Script checks: every sentence 25 words or fewer; the time the session
   adds.
3. The owner reads the Meridian web page for 10 minutes, the owner brief first. Target: the owner
   can say what the component is, how it works, and which decisions matter, and asks no "what does
   this term mean" question. The owner's notes say what is still missing.
4. Cost and time added to each review.

## 5. Known limits

- The owner brief is a model's text: it can say a choice less exactly than its block ("blocks moves
  during the import" for "blocks moves from the moment the web sends the upload"). Code checks
  only that the cited blocks exist. The link shows the exact words.
- Between a change and the next review the owner brief is old; the page says so (§3.5).
- The choice of "decisions that matter" is the model's. A decision it leaves out is still in the
  "Decisions to check" table.
- The PRD and the FRD get no owner brief: they are short (the trial-4 FRD has 3,269 words).
- The time estimate (§3.1) is from the code, not measured; the measure (§4.2) records it.
