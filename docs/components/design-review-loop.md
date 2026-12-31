# Component: the design review loop (design, 2026-11-27)

**Status: built (2026-11-27).** The "Built" section at the end lists the rulings made
while building and the finding codes. Plan: `docs/superpowers/plans/2026-11-27-review-loop.md`.
It comes from trials 2 and 3 (`.superpowers/sdd/2026-11-26-trial-fixes/trial-2-report.md`,
`trial-3-report.md`, the trial sections of `packages/meridian-core/evals/README.md`), the
research report `.superpowers/research/self-review-borrow.md`, and the owner rulings in
`.superpowers/sdd/2026-11-26-trial-fixes/progress.md` (2026-11-26). It builds on
`design-evidence.md` (and its "Built" section) and `low-level-tdd.md`.

Owner rules that apply to every part:

- Gates, phases and state are decided by **code**. The model decides only where code cannot
  (example: whether a statement is true, whether two texts conflict).
- Quality first, then cost. The budget must stay reasonable.
- No ghost cases. A case with a low probability is a known issue, not a design.
- One item for each answer run (no batch answer run). The page can show the full list of
  open items first.

## Owner rulings on the open points (2026-11-27)

The first draft of this spec had six open points. The owner ruled on each:

- **R1 (was O1), Ratify and the decisions run: B.** Ratify stores the ratification as today.
  Until the decisions run (or "Record the decisions") succeeds, code treats the ratification as
  **not finished**: the page shows "Ratify is not finished: the decisions are not recorded";
  Start of a child, and a child's Ratify, are refused with the same reason. The owner retries
  the recording. Also approved: the decisions output field `reasoning` becomes `rationale` (the
  prompt, the schema, the parser, the tests). Trial 3: run e5a6c6ed failed 3 times on the API
  refusal `reasoning_extraction`, and the low-level TDD stayed ratified with no decision in
  Binnacle.
- **R2 (was O2), where contract operations live: B.** Operations are a **nested list of
  records** inside each contract item: a new field type "list of records" in the document
  model, its save checks and its web display. There is no `contract-operations` section.
  References stay checkable by code (item 2a).
- **R3 (was O3), owned data: A.** Code checks that an operation that writes the data of a
  component belongs to a contract that has that component as a party. The model judges "only"
  in the component group of the coherence step (item 3).
- **R4 (was O4), the cite on a contract: C.** Code requires a cite on a contract when it
  changes something that exists (`op: change`, or a party that is a Current Architecture
  entity), or when its text names a Current Architecture entity (a `#mention`, for example
  `#draft-runner`). The claim list (item 6) covers every other statement.
- **R5 (was O5), the stop rule and a parent change: A.** A changed (re-ratified) parent makes
  the child's next review full.
- **R6 (was O6), the builder pass: A.** The low-level TDD only, as a trial. Revisit with data.

## Terms

- **Block**: a narrative block or a structured item, named by its block id.
- **Item id**: the domain id of a structured item (`CON-PRI-05`). Some sections have none.
- **Ref graph**: for each block, the blocks it names and the blocks that name it. A block
  names another by a ref field, or by its item id in a text field. Code builds it.
- **Slice**: what a run sees. Some blocks in full text; every other block as one outline line.
- **Full set**: the blocks of a slice that are in full text.
- **Group**: a set of blocks that must agree with each other (item 3). Code builds it.
- **Full review** / **narrow re-check**: the two review scopes (item 4).

## 1. Slices: code builds what a run sees

### Problem (trial 3)

- Revise runs a001f6ef and 002c5ac5 on the low-level TDD (about 120,000 characters) said "I
  could not read the current text in this session". They raised 18 items about their own
  unfinished changes, in place of edits.
- 002c5ac5 wrote lossy replaces: IS-PRI4-53 lost 10 ACs, contracts and errors; NC-PRI4-05/06
  lost their `how` text. The coverage gate caught the lost ACs. The owner accepted one by
  mistake, because one suggestion held many blocks.
- The answer run for b99bf0db replaced DD-PRI4-13 with the text of DD-PRI4-17.
- Review beb40229, attempt 1: "Prompt is too long".

Cause: each run gets the whole document, its parent, its grandparents, and every item with
every message. After a repair turn the session is long, and the read tools add up to 60 results
of 20,000 characters each.

### Rule

**The ref graph (code).** `item_graph` reads the stored content of the document and its
ancestors. An edge goes from block A to block B when A has a ref field whose value is B's item
id, or when a text field of A holds B's item id as a whole word. Example: the scenario
IS-PRI4-53 has `contracts: CD-PRI4-02` and its `expected` says "EH-PRI4-17"; it names both.
An operation reference (`CON-PRI-06.add_failed_cleanups`, item 2a) is an edge to the
contract's block.

**An answer run (one item).** Code builds the full set:

1. The block of the item (for an item on a section header: every block of that section).
2. Each block whose item id or block id is in the item's messages (the note and the replies).
3. One hop in the ref graph from 1 and 2: the blocks they name and the blocks that name them.
4. In the ancestors: each block that the full set names, and the sections that every answer
   must check (`non-goals`, `constraints-assumptions`, `nfrs` of the PRD, `feature-nfrs` of the
   FRD).

Every other block shows as one outline line: its block id, its item id, and the first 100
characters of its first field. Example:

```
<!-- mdid:7f3c… -->
- id: DD-PRI4-13; question: Which brief does a part draft get when the owner gives none? …
```

The items part holds the answered item with all its messages, and each open item on a block
of the full set. Closed items on other blocks are left out.

**The read tool (code).** Each run on a document of the design stream gets `read_items`: it
takes item ids or block ids, and returns their full text from the latest revision (or the
ancestors). Code records each block it returned.

**The scope check of an answer run (code).** A `replace` or `delete` may name only a block of
the full set or a block that `read_items` returned in this run. Any other is a repair finding
`answer-unseen`: "read DD-PRI4-17 with read_items before you change it". An `insert` may go
after any block. This stops a replace of a block the run did not see.

**A review.** A full review reads the whole document when it fits the budget (below). A narrow
re-check (item 4) gets a slice: the changed blocks and one hop of their neighbours in full, and
the outline of the rest.

**The size rule (code).** The first prompt has a budget of `prompt_chars` characters (config
`[agents] prompt_chars`, default 300,000, about 75,000 tokens). When the prompt is over the
budget, code removes, in this order, until it fits:

1. The messages of closed items (each keeps its id, state, block and first line, at most 200
   characters).
2. The grandparents: the blocks the document names in full, the rest as outline.
3. The parent: the same.

When the document alone is still over the budget, the run goes on and code logs a WARNING
(known issue). The tool results of a run have a budget of `read_chars` characters (config
`[agents] read_chars`, default 300,000). After it, each read tool answers "the read budget is
used; write your answer now", and the run adds the tool-limit item, as at the call cap.

### Code checks, model judges

- Code: the graph, the full set, the outline, the budget, the scope check, the read budget.
- Model: what to change inside the full set, and when to read more.

### Data and prompts

- `agent_run.item_id` (nullable thread id, migration 0018): the item an answer run answers.
  Item 4 needs it.
- `revise.md`, `review.md`: say that the document part is a slice, that an outline line is not
  the full text, and that `read_items` gives the full text. `revise-answer.md`: "Change only a
  block that you have in full text. Read a block with `read_items` before you change it."

### Edge cases

- An item on a section header of a large section (Integration Scenarios, 60 items): the full
  set holds the whole section. It still fits the budget at trial sizes.
- An answer that names an item only by its words ("the brief rule"): it is not in the full
  set. The run reads it with `read_items`; the scope check stops a blind replace.
- A suggestion of another run waits on a block of the full set: the "waiting" part lists its
  reason, as today.

### Tests (no live model)

- Unit: `item_graph` on a fixture low-level TDD (a ref field edge, a text-id edge, no edge for
  "CON-PRI-0" inside "CON-PRI-05").
- Unit: `render_markdown(..., full=...)` gives the outline line for a block outside `full`.
- Unit: the size rule drops the parts in the given order (character counts of fixture parts).
- Integration (fake engine): an answer run's first prompt holds the item block, its
  neighbours and outline lines; a `replace` of an outline block gives `answer-unseen`; the same
  replace after a scripted `read_items` call passes.
- Unit: the read budget refuses a read after `read_chars`.

## 2. Split TDD Details

### Problem (trial 2)

Details run e29d948f failed after 3 turns (`change-unknown-block`, `review-anchor-unresolved`
x3, then no output; 165,831 output tokens). 48e1d40c stopped at the time cap. 11c0bd01
succeeded on attempt 3 with 64 items. Cause: the design phase required only Design Summary and
New & Changed Components, so Details wrote 7 empty sections (about 55,000 tokens each turn).

### Rule

| Run | Writes | Required by code (`*-missing`) |
|---|---|---|
| design (phase design) | Design Decisions (the kept calls), Design Summary, New & Changed Components, Key Flows, Contracts with their operations (item 2a) | each of these sections has an item |
| design-details, phase details 1 | NFR Conformance, Cross-cutting Concerns, Risks | each has an item; one NFR Conformance item for each PRD NFR and FRD feature NFR (the gate's `covers` list) |
| design-details, phase details 2 | Rollout & Migration, Architecture Delta | each has an item or block |

- The phase comes from the document (code): details 1 while Cross-cutting Concerns has no
  item; details 2 while Architecture Delta has no item; else the run is refused "the details
  are drafted". The button stays "Draft the details"; the owner presses it twice.
- Each phase makes one suggestion, changes only its sections and the gate sections
  (`design-details-1-scope`, `design-details-2-scope`), and asks nothing except a question
  item on Design Decisions for an area with no decision (details 1, as today).
- The Sextant advisory finding goes with details 2 (the delta).
- The code uses `PHASES` (`actions/details.py`), `phase_missing` and `scope_findings`.

### Edge cases

- An old TDD with a design but no Key Flows (trial data only): its next Details press is
  refused "Key Flows has no item". The owner adds them by hand or starts a fresh TDD. The next
  trial starts from a fresh TDD.

### Tests

- Integration: the design phase output without Contracts gives `design-missing — contracts`.
- Integration: Details on a TDD with an empty Cross-cutting Concerns runs phase details 1; a
  change in Architecture Delta gives `design-details-1-scope`; after details 1, the next press
  runs details 2; after details 2, the press is refused.

## 2a. Structured contracts and flows (owner addition, 2026-11-27)

### Problem (trial 2)

All 5 items routed from the low-level TDD to the TDD were contracts that did not match the
flows or the components:

1. A flow step uses a check that no contract defines (CON-PRI-07 had no check calls).
2. A part-draft contract has no title field, but a flow checks the title.
3. A component owns data that no contract operation writes (record_usage, CON-PRI-06).
4. Two components claim one duty, and the existing port has no input for it (`open_session`
   takes no environment; an uncited fact about an existing interface).
5. A contract has no detail that the quote check needs (the join rule, CON-PRI-05).

Cause: in v15 a TDD contract has `parties` and `description` as free text, and a flow has
`steps` as free text. Code cannot check the links.

### Rule: a new field type, a list of records (owner ruling R2)

- A field of type `records` holds a list of records inside one item. The declaration gives
  its sub-fields (`fields:`, each with `name`, `type`, `required`, `many`, `to`) and its `key`
  (the sub-field that names a record; unique inside the item). A sub-field is `text`, `tag`,
  `ref` or `mention`. A record holds no records.
- Every part of the document model handles it: the loader (the declaration checks), the item
  checks (each record has its required sub-fields; the key is unique; a ref sub-field
  resolves), the output schema (an array of closed objects), the format instructions, the
  normalization and the hashes (each text sub-field normalized as a text field), the render
  (one indented line per record under its item), `quotable_texts` (each sub-field value), and
  the web page (a table of records under the item; the item edit form has one row per record,
  with Add and Remove).
- The item hash covers its records. A change to one operation changes the contract's hash, so
  a low-level TDD that cites the contract goes draft (DEC-0022), as for any field.

### Rule: contracts and flows (declaration v15, edited in place: it is not merged)

- **Contracts:** `parties` becomes a ref to `components` (many, required). New fields: `op`
  (`add`, `change`; required); `others` (mention, many, optional: the Current Architecture
  entities that are parties, for example `#tradewind-port`); `operations` (records, required,
  key `name`). The sub-fields of an operation: `name`, `input`, `output`, `errors` (text,
  required; `errors` may be "none"), `writes` (ref to `components`, many, optional: whose owned
  data the operation writes), `outside_flows` (text, optional: why no flow uses it). The inner
  detail of each field stays in the low-level Contracts (detail).
- **The operation reference:** `<contract id>.<operation name>`, for example
  `CON-PRI-06.add_failed_cleanups`. A ref field `to: contracts.operations` holds such values. In
  a text field, code finds the form by a regex on the contract id pattern.
- **Key Flows:** id `FLOW-{prefix}-NN`; new field `uses` (ref to `contracts.operations`, many,
  required). Each step that crosses a component boundary names its operation in the reference
  form.
- **Low level:** Contracts (detail) gets `operations` (ref to `tdd.contracts.operations`, many,
  required): the operations that the item details. The phase checks find "the contracts of
  this component" by the `parties` ref, not by a whole-word name match. Design 1 needs each
  operation of those contracts named by a Contracts (detail) item.
- **Anchors:** a review item or a routed item about an operation anchors on its contract item.
  Code maps `item: CON-PRI-06.add_failed_cleanups` (or `parent_item`) to `CON-PRI-06` and keeps
  the operation name in the note.

### Code checks (save, the repair loop)

- `op-ref-unknown`: a reference names a contract that does not exist, or a contract with no
  operation of that name. This covers a `uses` value, a reference in a step text, and a
  low-level `operations` value (checked against the parent TDD, `check_against_parent`).
- `flow-op-unlisted`: a step text names an operation that `uses` does not hold.
- `contract-op-unused`: an operation that no flow uses and that has no `outside_flows`.
  It refuses an agent's save only when the base does not already have it; it never refuses
  the owner's own edit (the owner may add a contract before its flow). The Ratify gate
  names it (fix ruling a, 2026-11-26).
- `op-ref-contract`: a low-level Contracts (detail) `operations` value names an operation of
  another contract than the item's `contract` (fix ruling b).
- `contract-not-party`: the component of the low-level TDD's Parent TDD link is not in the
  `parties` of the contract that a Contracts (detail) item details (fix ruling b).
- `contract-writes-party`: an operation `writes` a component that is not a party of its
  contract (R3).
- `record-dropped` (owner ruling B, 2026-11-26): an agent's change list that replaces an
  item and leaves out an existing record of a records field (matched by its key) is refused
  with a repair turn, unless the change lists that key in its `remove` list. The message
  names the dropped key and both ways out: "list it in remove to delete it, or copy it back".
  The owner's own edits on the page are never refused. It applies to every records field;
  `operations` is the first.
- **Rename or delete of an operation.** In the TDD, a save that renames or deletes an operation
  that a flow still names gets `op-ref-unknown` on each such flow (a suggestion must change
  the flows in the same suggestion; an owner edit is refused as for any bad reference). In a
  low-level TDD, the save-level check of `_check_child` at the TDD Ratify raises an `engine:`
  conflict finding on each Contracts (detail) item that still names the old operation, as for
  any reference into the parent that no longer resolves.

The model judges, in the component group (item 3), whether a flow step really crosses a
boundary without an operation, and whether data is written "only" through an operation (R3).

### Example

```
CON-LIB-02  name: loan events; kind: event; op: add; parties: COMP-LIB-01, COMP-LIB-03
  operations:
  - name: loan_closed; input: loan id, closed at; output: none;
    errors: duplicate event (ignored); writes: COMP-LIB-03
FLOW-LIB-01 name: return a book; uses: CON-LIB-02.loan_closed; steps: 1. The desk closes the
            loan. 2. The desk sends CON-LIB-02.loan_closed to the reminder service. …
```

`writes: COMP-LIB-03` passes: COMP-LIB-03 is a party of CON-LIB-02. A rename of `loan_closed`
to `loan_ended` with no change to FLOW-LIB-01 gives `op-ref-unknown` on FLOW-LIB-01.

### Edge cases

- The trial database holds TDDs with text `parties`. They fail the new checks at the next
  save. The next trial starts from a fresh TDD (owner ruling); the old ones are trial data.
- A flow inside one component (no boundary): it still needs one `uses` entry. A key flow goes
  "through the components" (the section guidance), so this is rare. Known issue.
- An operation name with a dot or a space: the declaration's `key` sub-field allows only
  `[a-z][a-z0-9_]*` (an item check), so the reference form is never ambiguous.

### Tests

- Unit (loader): a `records` field with no `key`, or a nested `records` sub-field, is refused.
- Unit (item checks): a missing required sub-field; a repeated key; a bad ref sub-field.
- Unit (render, normalization, hash, schema, `quotable_texts`): one test each on a fixture
  contract with two operations.
- Unit (docmodel checks): each code above; a good fixture gives none; a rename gives
  `op-ref-unknown` on the flow.
- Unit: a low-level `operations` value that the parent TDD does not have gives
  `op-ref-unknown` (against the parent).
- Integration: at the TDD Ratify, a low-level child that names a deleted operation gets an
  `engine:` conflict finding on its Contracts (detail) item.
- Unit: an item `CON-PRI-06.add_failed_cleanups` in a review output anchors on `CON-PRI-06`.
- Web: the page shows the operations table of a contract; the edit form adds and removes a
  row.

## 3. Self-check and coherence groups

### Problem

- Trial 2: the TDD review found 5 code mismatches and 2 blocking items; the low-level TDD
  raised 5 routed items on contracts that disagreed with flows (item 2a).
- Research report M2: no step checks a new Design Decision against the ones decided before.
- Trial 3: answer runs wrote text that the next review found in conflict with other items
  (DD-PRI4-13).

### Rule: the groups (code)

`coherence_groups` builds the groups from the ref graph:

| Level | Group | Blocks |
|---|---|---|
| TDD | component (one per COMP) | the component; each contract with it in `parties` (with its operations); each flow that uses one of them; each Design Decision, NFR Conformance, Cross-cutting, Risk and delta entry that names the COMP or one of those CON ids; each Current Architecture entry that one of them names |
| TDD | contract (one per CON) | the contract, its operations, its parties, each flow that uses an operation, each delta entry with the contract |
| TDD | choice | the chosen option, Design Summary, every component, every Design Decision |
| low level | summary | Design Summary, the TDD component, its realized FRs and their ACs |
| low level | contract detail (one per CD) | the CD item, its TDD contract and operations, each scenario that refs it, each error item that it names or that names it |
| low level | error (one per EH) | the EH item, each scenario that refs it, each CD item that names it |

The TDD component group is the **child preview**: it holds what a low-level parent check of
that component reads (owner addition). The review reads it as the low-level round 1 would.

### Rule: the self-check of a writing run (design phases, details phases, answer runs)

- The first prompt lists the groups: group id, kind, and the ids of its blocks.
- The output schema gets `coherence`: a list of `{group, result: ok | conflict, note}`.
- Code (after the run): a group is touched when the output changes one of its blocks, or adds
  a block that the group would hold. Each touched group needs an answer: else repair
  `coherence-unanswered`.
- A `conflict` answer: an answer run must also raise a `conflict` finding that quotes both
  texts (as `revise-answer.md` says today), else repair `coherence-conflict`. A design or
  details phase asks nothing, so it must fix the conflict in its suggestion: a `conflict`
  answer is a repair finding `coherence-conflict` ("fix it in the suggestion, or route it with
  `parent_item` when the parent is wrong").
- The model judges each group.

### Rule: the coherence step of a review (both levels)

- The review output gets the same `coherence` list. A full review answers every group; a
  narrow re-check answers each group that holds a changed block.
- Code: a missing answer is a repair finding. A `conflict` answer needs a new finding of class
  `conflict` whose two quotes (item 6) come from blocks of that group (or the other
  from any ancestor).

### Rule: the group check before the calls list (both levels)

- A round that raises "The agent's calls" answers the coherence check for the group that holds
  every Design Decision: `choice` (TDD; it exists once an option is chosen) or `summary` (low
  level). A conflict can involve more than two decisions, so one group answer covers all of
  them (owner ruling, 2026-11-26).
- The first prompt of a round lists that group (the part "Decision group"). The output gets
  `coherence` as a writing run does. A round with the calls item and no answer for the group
  is a repair (`coherence-unanswered`). A round without the calls item needs no answer.
- The group is built from the content after the round's changes: a Design Decision that the
  round writes is in it under its label. The answer of the group has `quotes`.
- A `conflict` answer with the calls item in the same output is refused (`coherence-conflict`).
  Without the calls item, code checks `quotes`: each occurs in a Design Decision of the group
  (`quoted`), and at least two quotes are held by two different decisions (a quote that
  several decisions hold counts for one); else repair `coherence-conflict`. Then code raises
  the question to the owner itself: on the last saved decision that a quote occurs in (when
  only new decisions are involved, on the Design Decisions section header), its note the
  answer's note and the quotes.

### Example

The answer run on "the brief rule" changes DD-PRI4-13. The group `summary` and the group of
CD-PRI4-03 hold DD-PRI4-13 (it names CD-PRI4-03). The output must answer both. The run reads
both groups and sees that its new text repeats DD-PRI4-17; it answers `conflict` and raises the
conflict finding, or it writes a correct text and answers `ok`.

### Edge cases

- A TDD with 9 components and 11 contracts has about 21 groups. Each answer is one line. The
  cost is small against a review of 60,000 output tokens.
- A block in many groups (Design Summary): it counts once per group; this is intended.
- The model answers `ok` with no real check: code cannot see it. The review's coherence step
  is the second net. Known issue.

### Tests

- Unit: `coherence_groups` on a fixture TDD (a component group holds the flow that uses its
  operation) and on a fixture low-level TDD (an error group holds the scenario that refs it).
- Integration: an answer run that changes a block of two groups and answers one gets
  `coherence-unanswered`; a design phase with a `conflict` answer gets `coherence-conflict`.
- Integration: a review with a `conflict` answer and no conflict finding gets a repair turn.
- Integration: a round with the calls item and no group answer gets `coherence-unanswered`; a
  three-decision conflict is raised as one question that quotes all three; a `conflict` answer
  with the calls item, or with quotes from fewer than two decisions, gets `coherence-conflict`;
  the calls round that writes a decision that conflicts with a saved one asks instead.

## 4. The stop rule (owner ruling, accepted as stated)

### Problem (trials 2 and 3)

The low-level TDD of trial 2 ran 5 full reviews (14, 7, 6, 2, 3 new findings). Trial 3 ran 5
more; the last two raised only advisory items. Each full review reads all of a 120,000-character
document. The loop has no end rule; the owner stopped at the round cap.

### Rule

- **Scope by code (`review_scope`).** The next review is **full** when one of these is true:
  1. The document has no succeeded full review.
  2. An open review request has the reason `full` (the owner asked for a full review).
  3. An open review request has the reason `parent_changed` (R5: a changed, re-ratified
     parent makes the child's next review full).
  4. A blocking item was raised on the document (by any run, by code, or routed from a child)
     since the latest succeeded full review.
  5. The latest succeeded full review raised a new blocking item.
  Else the next review is a **narrow re-check**.
  The surprising examples of an FRD (class `example`, MERIDIAN-295) do not count in rules 4 and 5: an answer that changes the text
  needs a re-check, not a full review.
- **The trigger.** A full review with 0 new blocking items starts the narrow mode. The owner
  fixes the advisory items one at a time (one answer run each), and presses Review.
- **The narrow re-check.**
  - The changed set: each block whose item hash differs between the revision of the latest
    full review and the latest revision, plus new and removed blocks.
  - The slice: the changed set and one hop of neighbours in full, the outline of the rest
    (item 1), and the open items of those blocks.
  - **Code checks that each fix landed.** For each suggestion accepted since that full review
    from an answer run (`agent_run.item_id` set): each `replace` or `insert` item still has, in
    the latest revision, the field values that the suggestion gave (normalized), unless a later
    accepted suggestion changed that field; each `delete` block is still gone. A fix that did
    not land is a code finding "the fix of item <ref> did not land: <id> <field> changed after
    it", on the block, with the rating of the item it answered.
  - **The model checks the coherence** of each group that holds a changed block (item 3), the
    evidence of the changed blocks, and the claims in them (item 6).
  - **No blocking item:** the review request closes, and the gate opens. New advisory items are
    raised and listed. The run result says "Narrow re-check: 0 blocking; 2 advisory listed (not
    required for Ratify)". They are not chased: no run starts for them.
  - **A blocking item:** the next review is full (rule 4).
- **The owner asks for a full review:** the button **Full review** (API
  `POST /documents/{id}/review {"full": true}`) writes a request with the reason `full`.
- The run stores `usage["review_scope"]` (`full` or `narrow`) and `usage["new_blocking"]` (a
  count). `review_scope` reads them. No new column.

### Example

Full review 1: 3 blocking, 4 advisory. Owner answers; review 2 is full (rule 5): 0 blocking,
2 advisory. Owner fixes one advisory item (DD-PRI4-13). Review 3 is narrow: the changed set is
DD-PRI4-13; its neighbours CD-PRI4-03 and IS-PRI4-11 are in full. Code finds the fix landed.
The model checks the two groups: no blocking, 1 new advisory. The gate opens; the owner can
ratify.

### Edge cases

- The owner edits a block by hand between reviews: it is in the changed set (item hashes), so
  the narrow re-check reads it.
- An answer run raises a blocking item about its own work (trial 3: 9 times): rule 4 makes the
  next review full. Item 1 should make this rare.
- A fix changes a block, and a later fix changes the same field on purpose: the later accepted
  suggestion is the one checked.

### Tests

- Unit: `review_scope` for each rule (fixture runs, requests and threads), and "narrow" after a
  full review with 0 blocking and a narrow one with 0 blocking.
- Unit: `unlanded` (fix landed) on fixture suggestions and revisions: a field changed by a
  later non-answer save is reported; a field changed by a later accepted fix is not.
- Integration (fake engine): a narrow review's first prompt holds the changed block in full and
  an unchanged block as outline; the run stores `review_scope`.
- API: `POST /documents/{id}/review {"full": true}` writes a `full` request; the next review is
  full.

## 5. The builder pass before the first review (low-level TDD; R6, a trial)

### Problem

Planner questions after ratification: 18 (evidence-routing drive), 6 (trial 2), 2 (trial 3).
They are found by hand after the loop. The `plannable` criterion is one of five in one review
pass; the reviewer is not put in the planner's role.

### Rule

- New verb `builder` (migration 0020: the verb CHECK). A fresh session: system prompt
  `builder-system.md` ("You are the planner. You must write the implementation plan from this
  document. You cannot ask anyone."), first prompt `builder.md` with the low-level TDD (size
  rule), the parent items it names in full plus the outline, the realized FRs and their ACs,
  and the read tools. It gets no item threads.
- Output: `questions`, each `{question, why, block}`: only a question where a wrong guess
  changes the code.
- **When (code):** the first review of a low-level TDD (no succeeded full review) starts a
  builder run first; when it ends, the RunCoordinator starts the review. A failed builder run does not
  stop the review; the page shows the failure.
- **The sort (in the review that follows):** its prompt lists the questions ("The planner's
  questions"). The output gets `builder_sort`, one entry per question:
  - `answered`: `quote` holds the words that answer it. The words can come from the document
    or from any ancestor (the parent, the grandparent, and so on). Code checks the quote
    (`builder-quote`). No item is raised; the run records it. Example: a question "does a
    late return fine the member?" is `answered` by a quote from the FRD, the parent.
  - `agent-call`: the review raises an advisory finding `[plannable]` on the block, with the
    proposed call. The owner answers it like any item. An `agent-call` entry needs its `call`.
  - `owner`: the review raises a blocking finding `[plannable]` on the block. An `owner`
    entry may also carry a `call`; the finding then shows it as the proposed call
    (review-severity §3.2).
  Code raises both items, so the model cannot forget one. The item sits on the block that
  the question names. A structured item or a narrative block that is in the document
  gets the item on that block (a narrative block: on its section header). An item id in
  place of the block id (`CD-LOAN1-03`) names that item. A question whose
  block is not in the document (the block of a parent, or a wrong id) goes to the section
  with `role: gate` (Open Questions). Example: a question on `LOAN-SVC` that the planner
  could not place gives an item on Open Questions.
  Code: each question needs exactly one entry (repair `builder-unsorted`: no entry, two
  entries, an `n` of no question, an `agent-call` with no call); an `answered` entry with
  a quote that is in no text is a repair finding (`builder-quote`).
- Code records the counts by pile in `usage["builder"]` of the builder run, so the owner sees
  the trend.

### Tests

- Integration: the first review press on a low-level TDD starts a builder run, then a review
  run whose prompt lists the questions; a second review press starts no builder run.
- Integration: a review output with one question not sorted gets `builder-unsorted`; an
  `owner` entry gives a blocking `[plannable]` item.

## 6. Claims, cites, quotes and duplicates

### Problem

- Design-evidence known issue: an uncited statement about today is found only by the model in
  one pass among eight criteria (research M1).
- Trial 2: the TDD review found 5 code mismatches; one uncited interface fact went to the
  low-level TDD as a routed item (`open_session` takes no environment).

### Rule: cites that code requires (save check, both levels)

The declaration marks a field `evidence: required`, with an optional condition. A save (and an
agent output) with such a field and no `[evidence: …]` marker in it is a finding
`evidence-required`.

| Section | Field | When |
|---|---|---|
| Current Architecture (TDD) | `evidence` | always (the field stays `required: false` and gets `evidence: required`; a missing cite on an owner entry is a Ratify gate reason) |
| Architecture Delta (both) | `from` | `op` is `change` or `remove` (`from` becomes required then) |
| Contracts (TDD) | `description` | `op` is `change`, or `others` is not empty, or a text field of the contract (its records included) holds a `#mention` of a Current Architecture entity (R4) |
| Contracts (detail) (low level) | `detail` | its TDD contract needs a cite by the row above |

### Rule: the claim list (review, both levels)

- The review output gets `claims`: each statement in the review's scope (full: the document;
  narrow: the full set) about how the existing system works today, as
  `{quote, verdict: cited | true | false, cite, note}`.
- Code checks each quote (the quote rule below).
- `cited`: the quote's field holds a marker. Code checks it. The evidence step reads it.
- `true` (uncited, and true): `cite` names the place the review read. Code checks the cite as
  the save check does (form, source, commit, a file read in this run). Then **code attaches**
  the marker `[evidence: <cite>]` after the sentence that holds the quote. All attaches of the
  run make one revision, saved by `engine:meridian` after the review is stored. It opens no
  review request (else the loop never ends) and needs no owner Accept (owner ruling). The
  revision history shows "Meridian attached 2 evidence markers (review <run>)". Code writes a
  `verified` evidence row for each new marker, with the new block hash.
- `false`: the review raises a blocking finding with the cite. Code: a `false` claim with no
  new finding that quotes it is a repair finding `claim-unraised`.
- **Re-read all cites of a statement:** when one marker of a block must be read (new, or its
  place changed), code sends every marker of that block to the review (`_markers`).

### Rule: the quote rule (review)

- Each new finding has `quote`: exact words of the document. A `conflict` finding also has
  `quote_other`, from this document, from any ancestor (the parent, the grandparent, and so
  on), or from the line of a decision that the prompt gives (MERIDIAN-222; `quote` and
  `quote_other` cannot both be from a decision). For `missing`, the quote is the nearest text that
  should hold the missing part.
- Code checks each quote as for `answered` (normalized text of one block or field). A finding
  with no valid quote (or a conflict with one of two) **cannot be blocking**: code sets it
  `advisory` and starts its note with "(quote not found)". It is not a repair turn, except
  for a routed finding (`parent_item`): its quote must be in the document or an ancestor, and
  a routed finding with no valid quote is a repair finding `review-quote-missing`, so that it
  reaches the parent with the parent's own words. (The earlier reason, the cite rule of
  design-evidence §2.1, was removed on 2026-11-29: a routed item keeps the review's rating.)
- A finding that quotes a `false` claim passes with that quote alone: the claim check checks
  it, and it has no second document quote. Backticks do not count in any quote check.
- Code findings (evidence, fix landed) have no quote and are not checked.

### Rule: the duplicate rule (review, prompt only)

`review-system.md`: "Two findings are one when one change to the document fixes both. When
you are not sure, keep them apart." The model judges it.

### Edge cases

- A code-attached marker changes a TDD item that a low-level TDD cites. At the next TDD Ratify
  the child gets a `parent_changed` request for it (DEC-0022). One extra child review. Known
  issue.
- A waiting suggestion reads a block that the attach changed: it becomes out of date. The
  attach runs at review time, when suggestions are normally accepted. Known issue.
- The review names a statement as `true` with a cite to a file it did not read: code refuses
  it (repair), as for any cite.

### Tests

- Unit: the `evidence-required` save check per row of the table.
- Integration: a review output with a `true` claim makes one `engine:` revision with the
  marker after the sentence, no review request, and a `verified` row; a `false` claim with no
  finding gets `claim-unraised`.
- Integration: a finding whose quote is not in the text is stored `advisory` with "(quote not
  found)"; a conflict with a valid `quote_other` from an ancestor stays blocking.
- Unit: `_markers` sends both markers of a block when one of them changed.

## 7. Small fixes from trial 3

- **Ratify and decisions (R1).** Until the decisions are recorded, Ratify is not finished:
  the page notice, Start of a child and a child's Ratify give "Ratify is not finished: the
  decisions are not recorded". The owner retries with **Record the decisions**. The decisions
  output field `reasoning` becomes `rationale` (prompt, schema, parser, tests); code maps it to
  the stored record.
- **A never-ratified child gets the parent check.** Today `ratify` skips a low-level child
  unless `_went_draft`. Rule: a child with a revision and no ratification gets `_check_child`
  at each parent Ratify (a `parent_changed` request and the save-level conflicts). Trial 3: the
  child gate went empty at once, with text that did not match the TDD.
- **The `realizes` wording (trial 2, f07a5da9 failed 3 turns).** The design-1 prompt gets the
  line "The TDD's item COMP-PRI-04 realizes: REQ-PRI-001, REQ-PRI-004. Copy these ids into
  Design Summary `realizes`." The finding message names the ids too.
- **Design 2 checks (code, `low-level-design-2-missing`):**
  - each FR in Design Summary `realizes` has a `positive` and a `negative` scenario whose
    `requirements` name the FR or one of its ACs;
  - each scenario names at least one contract detail or one error item
    (`low-level-design-2-scenario`);
  - each TDD delta entry of this component (its `contract` is a contract with the component in
    `parties`, or its `subject` names the component) has a low-level delta entry whose
    `parent_entry` is that entry.

Tests: unit tests of each `component_missing` rule on fixtures; integration for the child check
(a never-ratified child gets a `parent_changed` request at the parent Ratify).

## Data, config and declaration

- Migrations (yoyo, the `meridian` set, with rollback steps): `0018` `agent_run.item_id`
  (nullable, a thread id); `0019` `review_request.reason` gains `full`; `0020` the verb `builder` in the
  `agent_run.verb` CHECK. R1 needs no migration.
- Config: every agent limit is in the config file (owner ruling, 2026-11-26): `[agents]`
  `time_cap_seconds` (1800), `tool_calls` (60; 150 for `describe`, `design`,
  `low-level-design`), `max_attempts` (3), `prompt_chars` and `read_chars` (300,000). Each
  is a positive integer or `"none"` (no limit). The first three also go in
  `[agents.verbs.<verb>]`, and a verb table wins over `[agents]`. `builder` is a verb.
- Declaration v15 (edited in place, not merged): contracts (`parties` ref, `op`, `others`,
  `operations` records), the field type `records`, key flows (`FLOW` id, `uses`), `evidence: required` on the fields of
  item 6, Current Architecture `evidence` required.

## Evals (by hand, not CI)

The next trial (owner ruling): a full chain from a ratified FRD (fresh copy) to a new TDD and
a low-level TDD. Record: routed items (target fewer than trial 2's 5), Details turns, review
scopes and their findings, builder questions by pile, code-attached markers, quotes not found,
the planner questions after Ratify (target 0).

## Known issues, recorded and not designed for

- One suggestion with many blocks is accepted all or nothing (trial 3). Item 1 makes lossy
  blocks rare; a per-block Accept waits for evidence.
- A document over the prompt budget by itself runs anyway, with a WARNING.
- A key flow inside one component still needs a `uses` entry.
- The model can answer `ok` for a group with no real check.
- A deferred item that a fix resolved cannot be accepted (400); an answer run can end with no
  suggestion and no reply (trial 3, minor).

## Built

All 21 tasks of the plan are built on one branch. The design above stands. These are the
rulings made while building, and the finding codes that the plan added.

### Rulings made while building

- **Order of limits.** A verb table wins over `[agents]`, which wins over the shipped
  per-verb default, which wins over the global default. Example: an operator who sets
  `tool_calls = 40` in `[agents]` also lowers `design` from 150 to 40.
- **The time cap is on every agent run** (default 1800 s, `"none"` = no timeout). Before,
  a run with no tools had no time cap.
- **Where the groups live.** `application/assistants/groups.py`, next to the runner that
  owns the section tables. The document model package stays generic.
- **The group of an item that a run adds is named by the item's label**, because the model
  knows only labels. Groups are built from the content after the run, so a run that
  chooses an option or writes a Design Decision is checked too.
- **The low-level summary group.** A low-level Design Decision belongs to a group (the
  worked example of item 3 is binding over the table wording).
- **The calls-list check is a group check** (owner ruling). The round that raises the calls
  list answers the coherence check of the `choice` (TDD) or `summary` (low-level) group,
  which holds every Design Decision. The pair list is gone. A conflict becomes a question
  to the owner. Code writes the question on the last saved Design Decision that is quoted
  (else on the Design Decisions header). It needs at least 2 quotes from at least 2
  decisions, and code checks each quote.
- **Details 1 asks no conflict question.** A chosen option that a detail breaks is a Risk
  or an NFR Conformance entry marked "Not met", and the review raises the conflict.
- **Owner edits are never refused; agent saves are.** An agent suggestion that drops a
  record of a records field (by key) is refused unless the change lists the key in `remove`.
  `contract-op-unused` refuses an agent save but is a Ratify gate reason for the owner's own
  page edit. A missing cite on an owner entry (Current Architecture, `evidence-required`) is
  a Ratify gate reason too, and the gate message has no section title.
- **A low-level Contract Detail** names operations of the contract it details, and its
  component is a party of that contract (`op-ref-contract`, `contract-not-party`; R2).
- **Owner cites.** The claim list includes every item with an evidence-required gap, owner
  entries too. A true one gets its cite attached by code, which clears the gate reason; a
  false one is a blocking finding (`claim-missing`).
- **Attached markers.** The verify-once hash ignores the markers that code attached, so the
  attach does not make the block "changed". An existing row is read once more after the
  upgrade. The attach revision is made by `engine:meridian`, opens no review request, and
  is not part of the changed set of a narrow re-check.
- **A writing run gets every finding in one repair turn.** The runner's checks (scope,
  phase, recorded decisions, lane, coherence, evidence) and the save checks of the same
  output come back together, so a design phase does not use one turn per check. Only a
  shape refusal (more than one suggestion) and a change that cannot apply stop early.
  The lane check reads the model's questions only, not the conflict question that code
  writes from the model's note (final review I1, M1).
- **A routed finding with no valid quote is a repair turn** (`review-quote-missing`), not an
  advisory downgrade (owner ruling A). Other findings keep the downgrade. One backtick
  rule holds for every quote check: backticks do not count.
- **The code-raised builder items are exempt from the quote rule.** The owner pile stays
  blocking.
- **Ratify is not finished until the decisions are recorded** (R1). A parent re-Ratify
  checks a child that was never ratified and a child whose text was edited after its
  ratification, as for any other changed child.
- **Reads count against `read_chars`.** `read_items` and the source reads share one
  `ReadBudget`; a run that reaches the budget gets an advisory item (`budget_reached`).
- **A narrow re-check after a reopened blocking item is full.** A review run with no
  `usage["review_scope"]` counts as full (runs of older versions).
- **Migrations.** `0018` to `0020` as above, and `0021` (engine `saved_by` and
  `revision.note`) for the attach revisions.

### Finding codes this plan added

Code makes each finding; the model never does. Each is a repair finding (the run gets a
second turn) unless the line says "gate" (a Ratify reason) or "advisory".

| Code | Meaning |
|---|---|
| `record-missing-field` | A record in a records field lacks a required sub-field. |
| `record-key-form` | A record key is not a lowercase letter, then lowercase letters, digits and `_`. |
| `record-key-repeated` | Two records of one field have the same key. |
| `op-ref-unknown` | A ref to `<contract>.<operation>` names no contract, or no operation of it. |
| `flow-op-unlisted` | A flow step names an operation that the flow's `uses` does not hold. |
| `contract-op-unused` | An operation is in no flow `uses` and has no `outside_flows` (agent save: repair; owner edit: gate). |
| `contract-writes-party` | An operation writes the data of a component that is not a party of its contract (R3). |
| `op-ref-contract` | A low-level Contract Detail names an operation of another contract. |
| `contract-not-party` | The component of a low-level TDD is not a party of the contract it details. |
| `evidence-required` | A field that needs a cite has none (agent save: repair; owner edit: gate). |
| `record-dropped` | An agent change list that replaces an item leaves out a record of a records field (by key) and does not list the key in `remove` (agent save only; the owner's edits are never refused). |
| `answer-unseen` | An answer run replaces or deletes a block that its slice did not show in full. |
| `coherence-unanswered` | A coherence group that holds a changed block has no answer. |
| `coherence-conflict` | A `conflict` answer has no matching finding, or no quotes. |
| `low-level-design-2-missing` | Design 2 lacks a scenario kind for an FR, or a delta entry that no `parent_entry` takes up. |
| `low-level-design-2-scenario` | An Integration Scenario has neither `contracts` nor `errors`. |
| `builder-unsorted` | A builder question has no entry, two entries, or an `agent-call` with no call. |
| `builder-quote` | An `answered` quote is in no text. |
| `claim-quote` | A claim quote is in no block, or in more than one block. |
| `claim-cite` | A `true` or `false` claim has no cite that passes the save check, or a `cited` claim has no marker. |
| `claim-unraised` | A `false` claim has no new blocking finding that quotes it and names its cite. |
| `claim-missing` | An evidence-required gap block has no `true` or `false` claim. |
| `review-quote-missing` | A routed finding (`parent_item`) has no valid quote. |
| `decisions-missing`, `decisions-twice`, `decisions-unknown` | A decisions run lacks a record for a wanted decision, has two for one, or has one for none. |

The gate reason "Ratify is not finished: the decisions are not recorded" (`DECISIONS_PENDING`)
is a message, not a code. The fix-landed finding of a narrow re-check has no code: its note is
"the fix of item <ref> did not land".
