# Component: the low-level TDD (milestone 2)

**Status: design, for the owner's approval (2026-11-18).** It designs the
low-level TDD: one for each component that a high-level TDD names
([DEC-0022](../decisions/DEC-0022-tdd-levels-and-invalidation-by-cited-item.md)).
It starts from the high-level TDD as built
([high-level-tdd.md](high-level-tdd.md)), the research in
[tdd-structure-and-agent-help.md](../research/tdd-structure-and-agent-help.md)
§3.4 and §3.5, and the owner decisions of 2026-11-17 in high-level-tdd.md.
It changes them only where an owner decision below says so. Work orders and
tickets are a later design.

## Terms

The terms of the high-level TDD (high-level TDD, delta entry, source, walk 2)
keep their meaning. New terms:

- **Low-level TDD:** the design of one component that a high-level TDD names
  in New & Changed Components (a `COMP-{prefix}-NN` item). A separate
  document of the new type `low-level-tdd`. Its parent is the high-level
  TDD (type `tdd`).
- **Cite:** a ref from a low-level TDD into an item of its high-level TDD:
  the COMP item of its component, a CON item, a DELTA item, or a Design
  Decisions (DD) item (DEC-0022 ruling 2 uses the cites). Example: the
  low-level TDD of COMP-ACME-02 "Order store" cites COMP-ACME-02,
  CON-ACME-01, DELTA-ACME-003 and DD-ACME-02.
- **Unclaimed item:** a COMP, CON or DELTA item of a high-level TDD that no
  low-level TDD of that high-level TDD cites.

## Purpose

The operator goes from a ratified high-level TDD to a ratified low-level TDD
for each component, with agent help, so that work orders can come from the
low-level TDDs.

### Success

On the owner's machine:
1. On a ratified high-level TDD, the operator starts the low-level TDD of
   one component.
2. The agent reads the sources and suggests the whole design of that
   component. The operator accepts the suggestion and edits it.
3. The review checks the cites and the promoted decisions. The operator
   ratifies, and the local design decisions go to Binnacle.
4. The operator edits a contract in the high-level TDD. Only the low-level
   TDDs that cite that contract go draft.
5. The high-level TDD page shows the items that no low-level TDD cites.

## Owner decisions (2026-11-18)

Settled before this design, and not reopened here:
- Two document types; the low-level sections of research §3.4; the delta
  lives in the high-level TDD, and a low-level TDD refers to it
  (high-level-tdd.md owner decisions 1, 3 and 4).
- One low-level TDD for each component; a high-level save makes a low-level
  TDD draft only when it changes an item that the low-level TDD cites
  (DEC-0022).
- Every agent run on a TDD reads the configured sources (DEC-0023). So a
  component with `op: change` is designed from the real code, without
  Sextant. (Builder check ruling 1: this design makes the code follow it
  for the new type; see §3.)

Decided in this design:

1. **A low-level TDD starts from a button on its component**, not
   automatically at the high-level Ratify. The owner's reason: "depending on
   what we decide for high level design, the low level tdds or services that
   need changing can change and we have to get alignment at high level
   first before starting on low level". The button shows only while the
   high-level TDD's latest revision is ratified. Every component still gets
   its low-level TDD (DEC-0022 ruling 1); the button sets only *when*.
2. **One agent run, "Draft the design"**, fills the whole low-level TDD as
   one suggestion. The high-level walk (options, design, details) is not
   repeated: the high-level TDD already made the big choices. A local choice
   (example: "a queue or a cron job") is a Design Decisions item with its
   alternatives, as in walk 2.
3. **Review, Ratify and Decisions are the existing acts**, applied to the new
   type.
4. **No `component` field on high-level delta entries.** The low-level TDD
   cites the DELTA items; the cites find a component's entries.
5. **The unclaimed list shows information only.** The work-order design
   decides if it stops anything.

The builder check (2026-11-18) found eight Important findings. The owner
ruled on each:

6. **Every type in the `design` stream reads the sources** (`tdd` and
   `low-level-tdd`), in place of "a type with the section
   `current-architecture`" (§3).
7. **The migration adds** `'low-level-tdd'` to the `document.doc_type`
   CHECK, a nullable `component` column with a unique index on
   (`parent_id`, `component`), and the store maps that index to
   `ChildExists` (§2).
8. **`children_of` everywhere, in slice 1.** The gate, Ratify and the API use
   `children_of` for every parent; for a PRD or an FRD it gives a list of one
   (§2).
9. **For a low-level TDD, DEC-0016 rules (b) and (c) are both replaced** by
   DEC-0022 ruling 2 (§5).
10. **The state stays in the SQL view.** At each save, Python stores a
    normalized hash for each item of a `tdd` revision and the cite ids of a
    `low-level-tdd` revision; the view compares the hashes (§5).
11. **A low-level TDD cites the high-level Design Decisions that bind it**
    (the `follows` field, §1). DD items are not in the unclaimed list.
12. **The low-level delta field `contract` is a ref to `tdd.contracts`**,
    optional, without `covers`, and it is a cite (§1).
13. **An FRD change reaches a low-level TDD only through a cited high-level
    item.** Recorded as a known issue.

## Design

### 1. The type (declaration v10)

v10 adds the type `low-level-tdd`: `parent: tdd`, `created_from: parent`.
Its stream is `design` (the `_STREAMS` map in the authoring service; the
stream is not a declaration key). Its lane:
- belongs: "one component's internals: modules, data model, error handling",
  "the detail of the contracts this component provides or uses", "the
  decisions that bind only this component".
- does not belong: "the component cut and the contracts between components"
  (goes to `tdd`), "per-ticket steps and file hints" (goes to `work-order`).

The v9 `tdd` lane line "one component's internals: structure, data model,
error handling" changes its `goes_to` from `tdd` to `low-level-tdd`.

The sections (research §3.4, in this order):

| Section | Holds | Fields (and the cites) |
|---|---|---|
| Parent TDD link | record, `populated_by: system` | `tdd` (text); `component`: ref `tdd.components`, required. Meridian fills both at Start |
| Design Summary | record | `summary`; `realizes`: ref `frd.functional-requirements`, many; `follows`: ref `tdd.design-decisions`, many, optional (the high-level decisions that bind this component) |
| Internal Structure | list | `module`, `responsibility`, `depends_on` (text) |
| Contracts (detail) | list | `contract`: ref `tdd.contracts`, required; `detail` (fields, errors, versions) |
| Data Model | list | `entity`, `fields`, `constraints`, `changes` (text) |
| Error Handling | list | `failure`, `handling` (text) |
| Flows (v16) | list | `LF-{prefix}-NN`; each operation and internal flow, step by step, with its endings ([low-level-flows.md](low-level-flows.md) §3.1). Error Handling gets `outside_flows` |
| Design Decisions | list, `settle` as in v9 | the v9 fields; id `DD-{prefix}-NN` |
| NFR Conformance | list | `nfr`: ref `[prd.nfrs, frd.feature-nfrs]`; `how` (the NFRs that the parent allocated to this component) |
| Risks | list | as in v9 |
| Open Questions | list, `role: gate` | as in v9 |
| Architecture Delta | list | `parent_entry`: ref `tdd.architecture-delta`, optional; the v9 fields, except that `contract` is a ref to `tdd.contracts`, optional, without `covers`. An entry with `parent_entry` takes up a high-level entry; an entry without it is a change inside the component |

**The cites are every ref into the parent's items**: `component`, each
`follows`, each `contract` (in Contracts (detail) and in Architecture Delta)
and each `parent_entry`. There is no separate list of cites, so a cite
cannot disagree with the content.

**No field of this type has `covers: true`.** `realizes` and `nfr` name only
what the parent allocated to this component, so a per-document coverage
check would ask every low-level TDD to name every REQ, and Ratify would
refuse. The cite fields do not use it either: one low-level TDD names only
its own component, so a per-document check would report every other
component. Coverage counts the cites of all low-level TDDs of the same
high-level TDD (§6).

### 2. Start

Each COMP item of a high-level TDD gets a button, "Start the low-level
TDD", while the high-level TDD's latest revision is ratified (decision 1)
and the component has no low-level TDD. Start makes revision 1, saved by the
operator, that holds only the Parent TDD link: `tdd` gets the parent's
id, and `component` gets the COMP id (today `_first_content` writes the
parent's id into every system field; it changes for this field). The title
is the component's `name`, not the parent's title. The prefix is the
parent's prefix plus the component's number (owner ruling, 2026-11-26), set by code. Example:
parent prefix `ACME`, component `COMP-ACME-01` gives `ACME1`.

- The migration (decision 7) adds `'low-level-tdd'` to the
  `document.doc_type` CHECK and a nullable `component` column (the COMP
  id), with a unique index on (`parent_id`, `component`). `insert_child`
  maps a violation of that index to `ChildExists`, as it does for
  `document_one_frd` and `document_one_tdd`. The FRD's `document_one_tdd`
  index stays.
- `children_of(parent_id)` replaces `child_of` in the gate, in Ratify and in
  the API, for every parent (decision 8). For a PRD or an FRD it gives a
  list of one. Example: at a high-level Ratify, the "a child has a run
  working" check looks at every low-level TDD, not at one.
  `start_child` takes the component id when the child type is
  `low-level-tdd`.
- A component that the high-level TDD later removes keeps its low-level TDD.
  The cite no longer resolves, so the review reports it (§4).

Under v27 the Parent TDD link also has `repo` (text). Start copies it from the component's
`repo`, and leaves it out when the component has none (MERIDIAN-144).

### 3. Draft the design (one agent run)

A new verb, `low-level-design`, with its prompt files. The run reads the
sources (DEC-0023). Today `_sources_for` gives the sources only to a type
with the section `current-architecture`; it changes to every type in the
`design` stream (decision 6), so the review and decisions runs of a
low-level TDD read the sources too. The run gets the high-level TDD's
latest ratified revision:
the component, the contracts, the delta entries and the design decisions.
It gives one suggestion that fills every section except the Parent TDD link,
including the `follows`, `contract` and `parent_entry` cites. The operator accepts or
rejects it (DEC-0020), then edits by hand. The act can run again; the second
run sees the sections that exist.

Example: for COMP-ACME-02 "Order store" (`op: change`), the agent reads
`db.py`, lists the modules in Internal Structure, gives the `orders` table
in Data Model, details CON-ACME-01 in Contracts (detail), takes up
DELTA-ACME-003 in Architecture Delta, and adds DD-ACME-01 "Soft delete or
hard delete" as a pending decision with both alternatives. It puts the
high-level DD-ACME-02 "all stores use Postgres" in `follows`.

### 4. Review, Ratify and Decisions

These are the existing acts.
- **The review** runs the existing checks on the new type:
  `check_against_parent` resolves each cite in the high-level TDD and each
  `realizes` and `nfr` ref in the FRD and the PRD. The Binnacle decisions
  part checks the content against the promoted and provisional decisions,
  as for the high-level TDD. The promoted ones are those of the component's module and of each
  system that lists it, and the not-pinned ones (`decisions-pages.md`, "What a run reads"). The
  authoring runs on the document get the same list.
- **Ratify** needs the high-level TDD's latest revision ratified, as for
  every child, and pins that ratification.
- **Decisions.** Design Decisions has `settle`, so `is_deciding` is true.
  Ratify starts the `decisions` run, and the sweep records each decided item
  in Binnacle, in the domain `architecture`.

### 5. The state (DEC-0022 ruling 2)

A low-level TDD is ratified while:
1. its latest ratification covers its latest revision, and
2. each item it cites is the same in the high-level TDD's latest revision as
   in the revision that its ratification pins. An item changes when its
   block is changed or removed.

For a low-level TDD, DEC-0016's rules (b) "the ratification pins the
parent's latest ratification" and (c) "that parent ratification covers the
parent's latest revision" are both replaced by rule 2 above (decision 9).
If (b) stayed, every high-level re-ratification would make every low-level
TDD draft. So a high-level save or Ratify that changes no cited item leaves
the low-level TDD ratified, also while the high-level TDD is draft.

**Where it is computed** (decision 10). The state stays in the SQL view,
the one place every document read uses. At each save, Python stores:
- for a `tdd` revision, a hash of each item, made with the same normalized
  comparison as a block change today (`_block_contents`). Example: an edit
  that changes only the whitespace of CON-ACME-01 keeps its hash.
- for a `low-level-tdd` revision, its cite ids.

The view compares, for each cite id of the low-level TDD's latest revision,
the hash in the pinned high-level revision with the hash in the high-level
latest revision. A missing hash (a removed item) is a change. The migration
fills the hashes and the cite ids for revisions that exist.

At the high-level TDD's next ratification, only the low-level TDDs that went
draft from ratified get the program checks and a `parent_changed` review
request (DEC-0016 ruling 3, limited by ruling 2). A low-level TDD that was
never ratified gets none: its own Ratify runs the checks.

Example: the high-level TDD has components C1, C2 and C3 and contract K1
between C1 and C2. A save changes K1: the C1 and C2 low-level TDDs are
draft, and C3 stays ratified. At the next high-level Ratify, C1 and C2 get a
`parent_changed` review request; C3 gets none.

### 6. The unclaimed list

The high-level TDD page shows, under its components, the unclaimed items of
its latest revision. Example: "Not taken by a low-level TDD: COMP-ACME-03,
CON-ACME-02, DELTA-ACME-004". A COMP item is claimed by its low-level TDD's
`component`; a CON item by any `contract` cite; a DELTA item by any
`parent_entry` cite. The cites are read from the latest revision of each
low-level TDD, draft or ratified. DD items are not in the list (decision
11): a high-level decision need not bind any one component. The list shows information only (decision 5). It covers
DEC-0022's consequence: "A new high-level item that a component must take up
... needs a check that each such item is claimed by a low-level TDD".

## Interface changes

- Declaration v10: the type `low-level-tdd` (§1) and the `tdd` lane line.
- Migration: `'low-level-tdd'` in the `document.doc_type` CHECK; the
  nullable `component` column and its unique index; the item hashes and
  cite ids on `revision`, filled for revisions that exist; the state view
  (§5); the verb `low-level-design` in the `agent_run.verb` CHECK.
- API: start the low-level TDD of a component; the document read of a
  high-level TDD gives its low-level TDDs (id, component, state) and the
  unclaimed items; the low-level TDD gets the existing acts.
- Web: the Start button on each component, the link to each low-level TDD,
  the unclaimed list, and the low-level TDD page (the existing document
  page for the new type).

## Slices

1. **The type, Start, `children_of`, the state and the unclaimed list.**
   The operator writes the low-level TDD by hand. Tests: start twice for one
   component refuses; start on a draft high-level TDD refuses; a save that
   changes a cited item makes only that low-level TDD draft; a whitespace
   edit of a cited item does not; a high-level re-ratification with no
   cited change keeps it ratified; the gate sees a run on any low-level
   TDD; the unclaimed list.
2. **Draft the design.** The `low-level-design` verb, its prompts and a live
   test (A part of LIVE-TESTING.md).
3. **Decide first, plannable** (replaced 2026-11-25; see "Slice 3" at the end): the
   rounds, Integration Scenarios, NFR `verification`, the low-level review criteria and
   the gate. The `parent_changed` limit was built in slice 1.

## Known issues, recorded and not designed for

- **An FRD change reaches a low-level TDD only through a cited high-level
  item** (decision 13). `realizes` and `nfr` point into the FRD and the PRD,
  but they are not cites. Example: you change REQ-ACME-04 in the FRD; the
  high-level TDD goes draft (DEC-0016). If you edit the COMP item that
  realizes REQ-ACME-04, its low-level TDD goes draft. If not, the low-level
  TDD stays ratified with the old reading of REQ-ACME-04. A removed REQ is
  still found by the low-level review (the ref does not resolve).

- **Item ids do not repeat across low-level TDDs.** Each low-level TDD has the
  parent's prefix plus its component's number, so C1 and C2 give `DD-ACME1-01` and
  `DD-ACME2-01`, and neither equals the TDD's `DD-ACME-01`. A reference into the parent keeps
  the parent's ids. Known limit: a parent prefix `PRI` with component 12 and a parent prefix
  `PRI1` with component 2 both give `PRI12`. Ids are per document, so nothing breaks.
  A parent prefix of more than 6 characters fails at Start with a clear error.
- **A by-reference delta entry restates the high-level entry's fields.**
  The v9 fields are required, so an entry with `parent_entry` repeats `op`,
  `kind` and `subject`. If the restatement disagrees with the high-level
  entry, the review reports it.
- **A contract cite is checked against the contract's parties** (design-review-loop §2a).
  The TDD contracts are structured: `parties` is a list of refs to New & Changed
  Components, each contract has nested `operations` records, and a flow or a detail names
  an operation as `<CON>.<op>` (example: `CON-LIB-02.renew_loan`). Code refuses a
  Contract Detail whose operation refs name an operation of another contract
  (`op-ref-contract`), or whose component is not a party of the contract
  (`contract-not-party`). Before this, `parties` was free text.

## Left to the builder

- How the declaration says "coverage over siblings" (§1).
- `_parent_markdown` calls every ancestor above the parent "the parent's
  parent". For a low-level TDD the PRD is the parent's grandparent; the
  label changes.
- The prompt text of `low-level-design`.

## Acceptance (per slice)

Each slice: the gate is green (`scripts/check.sh`), the slice's tests pass,
and the RUNBOOK and CHANGELOG say what changed. Slices 2 and 3 add their
steps to LIVE-TESTING.md; the owner runs the live tests.

## Built in slice 1

What was built:

- **Declaration v10** with the type `low-level-tdd` (§1), the `Field` key `claims`, and
  one more forced rating: an `ARCH-DETERMINING` open question on a low-level TDD is
  `blocking`.
- **Start, per component.** `start_child(parent_id, operator, item)`. A child type is
  per-item when its system section has a ref into the parent. The item must be in the
  parent's latest revision, in that ref's target section. Example: `COMP-ACME-01` "Api"
  gives the low-level TDD "Api", with `component: COMP-ACME-01`. A second Start of the same
  component refuses with `ChildExists` ("... already has its low-level TDD for
  COMP-ACME-01"). An FRD still has one TDD.
- **`children_of`** replaces `child_of` everywhere (decision 8).
- **The hashes and the cites.** Each revision stores `item_hashes` and `cites`. Migration
  0011 fills them for every revision that exists, with a Python step
  (`backfill_revisions`). The view `document_state` gives a low-level TDD the rule of §5.
- **The API.** The document read gives `children` (id, title, state, item),
  `child_item_section`, `can_start_items` and `unclaimed`. `child_id` is removed.
  `POST /documents/{document_id}/child` takes an optional body `{"item": ...}`.
- **The page.** Each COMP block shows **Start the low-level TDD**, or a link to its
  low-level TDD. The page links to each child by its title. Under the sections, the line
  "Not taken by a low-level TDD: ..." lists the unclaimed items (§6).

The rulings made while planning:

- **`ref-self` applies only to same-document refs.** A dotted ref points into another
  document, so it cannot point at its own item. Before, a low-level `DELTA-ACME-001` with
  `parent_entry: DELTA-ACME-001` was refused. Cost if wrong: none.
- **`claims` is a declaration key, not code.** It says which cites take a parent item
  (COMP, CON, DELTA) and which do not (`follows` → DD), as decision 11 needs. It replaces
  the design's "coverage over siblings". Cost if wrong: small (rename).
- **`child_of` is removed** from the store, the port, the service and the runner; every
  caller uses `children_of` (decision 8). The FRD and TDD one-child rules stay in their
  indexes and in "`children_of(...)` is not empty". Cost if wrong: none.
- **The view keys on `doc_type = 'low-level-tdd'`.** DEC-0022 ruling 2 is for this pair
  only. Cost if wrong: small.
- **At a high-level Ratify, `_check_child` runs only on a low-level TDD that went draft
  from ratified** (its latest ratification covers its latest revision, and its state is
  now `draft`). Every other child type keeps "every child". The design put this limit in
  slice 3. It is here because `children_of` would otherwise give every low-level TDD a
  review request at each high-level Ratify. Cost if wrong: small.
- **Decisions on a low-level TDD work from slice 1.** Design Decisions has `settle`, so
  the existing generic sweep runs at Ratify. Slice 3 adds its live test. Cost if wrong:
  none.
- **`realizes` is optional** in the low-level Design Summary: an infrastructure component
  can realize no REQ. Cost if wrong: none.
- **The service messages keep `doc_type.upper()`** ("The LOW-LEVEL-TDD has a run
  working"). Cost if wrong: copy only. Changed 2026-12-06: the messages name a type as the
  web does (`type_name`: "The low-level TDD has a run working").

Recorded, not designed for:

- **A low-level TDD that stays draft gets another `parent_changed` request at each later
  TDD Ratify.** Example: COMP-ACME-01 changes, the TDD is ratified, and the low-level TDD
  goes draft. Nobody ratifies it again. Each later TDD Ratify adds one more request.
- **The low-level gate says "The TDD changed…" while the TDD is draft**, also when the
  low-level TDD shows `ratified`. Ratify needs the TDD ratified (§4), so the gate is
  correct, but the two lines can look contradictory.
- **Migration 0011 imports the live hash functions.** A later change to the hash recipe
  does not change 0011, so it needs its own backfill of the hashes.
- **The service messages say "LOW-LEVEL-TDD"**, not "low-level TDD". Example: "The
  LOW-LEVEL-TDD has a run working". Fixed 2026-12-06 (`type_name`).

## Built in slice 2

What was built:

- **The verb `low-level-design`** (migration 0012) and `DraftRunner.start_low_level_design`.
  It is a revise run with the fixed note `prompts/low-level-design.md`. The note says that
  one suggestion replaces the general rule "each suggestion is one item" (the owner's
  review ruling; the check stays).
- **`can_low_level_design`** and the API route `POST /documents/{id}/low-level-design`.
  Another type gives 400 "Only a document that designs one item of its parent can draft
  this design". The page shows **Draft the design**; the run status is "drafting the
  design".
- **The one-suggestion check** `low-level-design-one`: "A low-level-design run makes
  exactly one suggestion". The agent gets a repair turn.
- **Decision 6.** Every run on a `design`-stream document reads the sources. For a type
  without `current-architecture`, the prompt has no Current Architecture text, and the
  tool-limit finding lands on the gate section (`open-questions`). In a low-level prompt,
  the PRD is "the parent's grandparent".
- **The live test** `test_low_level_design_live.py` (Part A, A10 of LIVE-TESTING).

The rulings made while planning:

- **"Offered" uses the per-item rule of slice 1**, not a type name and not "no choice
  section". Cost if wrong: small.
- **The Current Architecture text is split, not rewritten.** The `tdd` prompts stay
  byte-identical. Cost if wrong: none.
- **The tool-limit finding for other types goes on the gate section.** Every design type
  has one. Cost if wrong: small.
- **"Exactly one suggestion" is a check for this verb only.** The other design verbs say it
  in their notes. Cost if wrong: small.
- **The verb has no list of sections (the field `scope` of its entry).** Its scope is every
  agent section, which the schema already gives. Cost if wrong: none.
- **The live test uses haiku by default** (`MERIDIAN_LIVE_MODEL`) and the 900 s cap of A6
  and A8. Cost if wrong: the cost of one run.

Recorded, not designed for:

- **The high-level `design.md` note has the same tension** with `revise-system.md`
  ("each suggestion is one item"). It is not changed.
- **Low-level review and decisions runs now get the read tools and the 600 s cap (now 1800 s for every run, cf478c6)**
  (decision 6); the design rounds have 1800 s.
- **The one-suggestion check raises before the other checks.** A split answer that also
  has another error needs two repair turns.

## Slice 3: decide first, plannable (design, 2026-11-25)

**Status: design, for the owner's approval.** It replaces slice 3 of "Slices" above. The
review and decisions acts of §4 stay; this slice gives them low-level criteria.

### Why

A low-level TDD is the last document before the code. **A planner (a person or a coding
agent) must be able to write the implementation plan from it alone, with no question about
a choice, a data shape, an error rule, a contract or a check.** Today one
`low-level-design` run writes the whole design at once and leaves each unclear choice as a
`pending` Design Decision with alternatives and no recommendation. The rest of the design
is then written around an open choice, and a later answer run must change it again. The
high-level TDD had the same problem; decide-first fixed it (drive 1: 59 agent runs became
26, 45 owner answers became 21; `tdd-decide-first.md`). The `low-level-tdd` type also has
no review criteria in v14, so a review does not check a low-level design.

### Goals

1. The agent asks the local choices first, and writes the design from the answers.
2. When the rounds end, no choice is open: each one is decided by the owner or is an
   agent's call that the owner kept.
3. The design gives each integration test scenario (input and expected output), and the
   measured check of each NFR.
4. The review checks that a plan can be written with no question.

### Non-goals and anti-goals

- **No unit tests in the document.** The coding agent writes unit tests and a reasonable
  number of integration tests; the document gives the integration scenarios it must cover.
- **No file list and no function bodies.** The planner reads the repository and finds the
  files (GSD, Compound Engineering and superpowers all put paths in the plan, not the
  design). Internal Structure names the units and their interfaces.
- **No end-to-end tests across components.** They come from the TDD's Key Flows, and no
  document holds them today (a known issue below).
- **No work-order type.** The plan is written from the low-level TDD by the planner.
- **Anti-goal:** a round that asks again a decision of the TDD. The TDD's Design Decisions,
  contracts and chosen option are given; a disagreement is a finding on the TDD.

### Research behind the test shape (owner's request, 2026-11-25)

| Framework | Tests in the plan |
|---|---|
| superpowers `writing-plans` | each test as code, before the code |
| GSD `gsd-planner` | a `<behavior>` list of cases; the executor writes the tests |
| gstack `plan-eng-review` | a review that lists the tests each code path needs ("do not build the proposed tests") |
| Compound Engineering `ce-plan` | test scenarios with inputs and expected outcomes, "without becoming test code" |
| Matt Pocock `to-tickets`, `tdd` | acceptance criteria only; tests one at a time |

Owner ruling: follow GSD and gstack: scenarios with input and expected output, for
integration tests only.

### Approaches (owner picked A)

> **Superseded in part** by `design-evidence.md` §3 and "Built" (2026-11-26): the phase
> comes from the document state, by code; design phases ask nothing; Accept closes an
> answered question. Superseded: "the last round writes the design" in A below, §1 "When
> the rounds end" and §6. The rest of this slice stays valid.

- **A. The `low-level-design` run becomes rounds** (same button "Draft the design", same
  verb, no migration). Each press is one round; the last round writes the design. This is
  the high-level `design` verb's pattern, with its empty-round guard and its agent's-calls
  list.
- B. A new verb `low-level-decide` for the rounds, then today's run writes the design.
  Rejected: a new verb, migration and button, and a second copy of the round logic.

### 1. The rounds (verb `low-level-design`)

Each run is one round and one suggestion, as `tdd-decide-first.md` §2 for the `design`
verb:

1. **Closes** each question whose decision is in the latest revision, as `answered`.
2. **Reads the replies** and writes each answered choice as a `decided` Design Decision
   (choice, alternatives with the reason for each rejection, rationale quoting the reply).
3. **Looks up the facts** the next questions need, in the sources (the code of an
   `op: change` component), the TDD and the web. **Owner ruling (2026-11-25):** the open
   web search of the high-level `design` rounds and `tdd` review (`tdd-decide-first.md`
   ruling 3) also applies to `low-level-design` and to the `low-level-tdd` review, under
   the same `[agents] web_lookups` switch.
4. **Asks the frontier** of local choices, each as one question item on Design Decisions,
   rated `blocking`, in the form of `tdd-decide-first.md` §2.1: 2 or 3 options with pros
   and cons, stakes and the cost to reverse, a recommendation with its reason and what it
   gives up.
5. **Keeps its own calls** for the agent's-calls list (§2.3 there). At the low level the
   test is stricter: **every** open local choice is either a question or a call. A call is
   a choice with one clear answer that changes no FR, AC or NFR outcome. Example: "the log
   field is named `import_id`" is a call; "refuse a loan to a member with an unpaid
   fine, or permit it" is a question. A choice with a low cost to reverse and a recommendation from
   the documents is a call too, unless its options give a user or the owner a different
   result, or change whether an NFR is met, and the documents do not settle it
   (tdd-decide-first §2.3, MERIDIAN-100).
   **Ask the class before the case** (owner idea, 2026-11-29). Before a round asks about one
   case of a kind (one file format, one browser, one kind of fault, one test tool), it asks
   once for the rule of the kind; each case that the rule settles is a call, and so is each
   later case that only gives more detail of an owner answer. Measured on the Converter
   adapter of trial 7, three runs per arm from the same TDD, each recommendation accepted:
   today's prompt asked 9, 9 and 11 questions (about 4, 3 and 6 follow-on cases of an earlier
   answer; one run reached no calls list in 8 rounds); with the rule, 4, 8 and 5 (about 0, 2
   and 1 follow-on cases). Known limit: a case that fits no class can be missed (one run left
   out display formats such as 50% read as 0.5); the review catches it. The TDD prompt
   (`design.md`) has the same rule (owner, 2026-11-29), not measured there yet
   (tdd-decide-first §2.3).
   **The builder owns an operation's details** (owner ruling, trial 7, MERIDIAN-107). A
   low-level TDD defines the input and output shapes, the errors and the finding codes of
   an operation only when its component builds that operation; a caller names them by
   reference. The builder comes from the TDD (each component's `responsibility`, the
   contract's `description`); when the TDD does not say, the run raises a defect of the
   TDD on the contract. A caller still details how it uses each operation, and still
   writes an Error Handling item for each error it meets, naming the builder's error or
   code. The `fits` review criterion checks it. Trial 7 found the need: the Draft runner
   (caller) and the Authoring service (builder) gave the same `append_part` faults
   different codes, and no check compares sibling documents. A read of a ratified sibling
   is now built (trial 7c: the Meridian API agent wrote that the builder's class names
   "are not known yet"): `read_items` of a low-level run also reads each ratified sibling
   low-level TDD, read only, and its description lists each sibling with its contract
   details and their operations, so a caller can use the builder's exact names. A draft
   sibling is not read, because it still changes.

**What a round walks** (the low-level area walk):
- the TDD items this component takes up: its COMP item, each contract whose `parties` name
  it, each delta entry about it, each TDD Design Decision that binds it;
- each quality area whose TDD Cross-cutting Concerns entry names this component in
  `components` (v14). The area question, applied to this component. Example: the
  `performance` entry names COMP-PRI-04, so a round asks "where is the limit of a part"
  if it is not decided;
- **each extension seam** that the TDD's `extensibility` entry gives to this component
  (owner ruling A): Internal Structure must name the seam (the interface and where it
  sits). Example: "the extractor is a port; a new format is one adapter with
  `extract(bytes) -> list[Block]`".
- each NFR that the TDD's NFR Conformance gives to this component: the open NFR choices
  (a cap, a timeout, a pool size, where a check runs).

**When the rounds end:** a round that finds the frontier empty raises the agent's-calls
list. The round after the owner keeps it writes the whole design: every section except the
Parent TDD link, in one suggestion, from the decided decisions only. It adds no decision.
The rounds write no `pending` Design Decision.

**Checks:** the empty-round guard (`_EMPTY_ROUND`, today on the `design` path) applies to
`low-level-design`. The one-suggestion check `low-level-design-one` stays (each round has
at most one suggestion); a round with only items and no suggestion is valid.

**Gate of the button** (my call, from the builder check): "Draft the design" is offered
while the document is per-item and its Design Summary has no item, as `_design_refusal`
does for `design`. After the design is written, changes go through the review and Answer
and suggest, as at the high level. There is no new "a suggestion waits" refusal (neither
`design` nor this verb has one today).

**A round that asks writes only Design Decisions** (my call, a program check): a
`low-level-design` suggestion that raises a question item, or the agent's-calls list,
may change only Design Decisions (and the gate section, Open Questions). Only a round that
asks nothing writes the other sections. This stops an early round from writing the design
around an open choice.

### 2. Integration Scenarios (new section, declaration v15)

A list section after Error Handling. Fields:

| Field | Type | Meaning |
|---|---|---|
| `name` | text, required | one line |
| `kind` | tag: `positive`, `negative`, `boundary`, `rule` (v32); required | |
| `given` | text, required | the state before |
| `input` | text, required | the call or event |
| `expected` | text, required | the exact result and the state after |
| `covers` | ref, many, required | to `frd.functional-requirements`, `frd.acceptance-criteria`, `contract-details`, `error-handling`, `nfr-conformance` |

Example (ImportRunner):
```
name:     A cancel races the success write
kind:     boundary
given:    an import_run row in state running; the last part has ended
input:    POST /imports/{id}/cancel, while the success write runs
expected: the write refuses (row not running); no PRD exists; the answer is 204
covers:   AC-PRI-021.2, CD-PRI-03, EH-PRI-02
```

**Owner rulings on what needs a scenario:**
- **Each FR the component realizes** (the Design Summary's `realizes`) has at least one
  `positive` and one `negative` scenario, and a `boundary` scenario where the FR, its ACs
  or the design have a limit (a size, a count, a time, a state edge). Example of a
  boundary: "a part of exactly the configured size is not split; one character more makes
  two parts".
- **A rule that many inputs can break** has a `rule` scenario (v32, MERIDIAN-240): an
  `invariant` AC whose inputs can vary, or a total, a limit or a state of the component. `given`
  is the state, `input` is what varies and its range, `expected` is what holds for each such
  input. Example: given "an order of any price", input "1 to 20 refunds of any amount",
  expected "the sum of the accepted refunds is never more than the price". None when two or
  three examples show the same. It does not take the place of the `positive` and the
  `negative` scenario. The prompt and the review (`plannable`) decide this; code does not.
- **Each AC of those FRs** is covered by a scenario. An AC always belongs to an FR (the FRD
  `acceptance-criteria.requirement` ref goes only to Functional Requirements), so no NFR
  comes in this way.
- **Each contract detail and each error item** is covered.
- **Each pass/fail NFR** (most security, privacy and data-integrity rules) is covered,
  mostly by `negative` scenarios. Example: "the upload holds an instruction to the agent ->
  the session has no tools; no action runs; the text stays plain text".
- **A measured NFR** (performance, scalability, cost) has no scenario; its check is the
  `verification` of its NFR Conformance entry (§3).

**The save check** (mechanical, a completeness finding so a draft can save): each FR in
`realizes`, each AC of those FRs, each contract detail, each error item is named by the
`covers` of at least one scenario. This is a coverage **relative to `realizes`**, not
`covers: true` on the FRD section (§1 above: that would ask every low-level TDD to name
every FR). How the declaration says it is left to the builder.

**The review** (`plannable`, §4) checks the kinds (positive and negative for each FR,
boundary where a limit exists), which NFRs are pass/fail, and that each `expected` is
exact. The agent decides whether an NFR is pass/fail or measured; there is no field for it.

### 3. NFR Conformance gets `verification`

The low-level NFR Conformance item gets one required field, `verification` (text): the
method (scenario, load test, eval, benchmark), the load or data size, and the threshold.
`how` gives the component-level mechanism with exact values, not the target again.

Example (scalability, under the `performance` area): `how`: "parts run one after another;
one import at a time for each operator, a second one gets 409; a part holds at most
100,000 characters". `verification`: "load test: 20 imports of a 30-page PDF, one at a
time; p95 <= 2 min; peak memory <= 500 MB".

### 4. Review criteria for `low-level-tdd` (v15)

| id | Question |
|---|---|
| `plannable` | Could a planner write the implementation plan from this document, with no question about a choice, a data shape, an error rule, a contract or a check? Does each unit in Internal Structure give its job and its interface? Does each realized FR have a positive and a negative scenario, and a boundary scenario where a limit exists? Does each pass/fail NFR have a scenario? Is each `expected` exact (the result and the state after)? |
| `fits` | Does the design keep the TDD's contracts, Design Decisions and chosen option, and take up each delta entry, contract and extension seam that the TDD gives to this component? Does it define shapes, errors and finding codes only for the operations that this component builds? A definition of an operation that another component builds is a finding: the document must name those details by reference. (MERIDIAN-107) |
| `failure` | Does each failure of this component (a dependency down, a refused write, a timeout, bad input) have its handling and a visible result? A failure with no handling is blocking. |
| `meets` | Does the design realize each FR in `realizes`? Does each NFR entry give a mechanism and a `verification` that can show the target? |

`simplest` and `component-cut` are not used: the TDD review checks the size and the cut.
The high-level TDD's `quality-areas` criterion is not used either: the area walk enters
through the TDD's Cross-cutting entries (§1).

### 5. The gate (owner ruling, 2026-11-25)

- **A blocking item on a low-level TDD cannot be deferred.** It is answered, or rejected
  with a reason. Defer is refused for it (the service and the API; the page hides the
  action). A low-level TDD with an open blocking item is not ready to plan from.
- **An advisory item can still be deferred** ("unless the question is unblocking"). It is
  a known gap the planner sees, and it does not stop the plan.
- The round questions are `blocking` (§1), as at the high level. The forced ratings of
  v10–v14 stay (an `ARCH-DETERMINING` open question is `blocking`); a `DEFERRABLE` one
  keeps its own rating.

### 6. Prompts

> **Superseded** by `design-evidence.md` §3 and "Built" (2026-11-26): the phase comes from the document state, by code; design phases ask nothing; Accept closes an answered question. The text below shows the earlier design.

- `low-level-design.md` becomes the round note (the `design.md` pattern), with the
  low-level walk, the "every choice is a question or a call" rule, and the last round that
  writes the design. The example stays in another domain (the prompt-domain guard).
- The draft instructions for the new section and field come from the declaration
  (`format_instructions`), as today.
- The review gets the criteria of §4 from the declaration, as for the other types.

### 7. Evals (by hand, not CI; cap 10 model runs)

A trial drive on the trial instance (its own config, database and scratch folder; the
transcripts are deleted): rebuild drive 2's TDD from
`~/meridian-backups/trial-docs-2026-11-25.json` under v15, run design-details, review, settle
the TDD items by reject-with-reason (no runs), ratify, start the low-level TDD of one
component (ImportRunner), then the rounds, the design and one review. Record in
`evals/README.md`: rounds, questions, calls, scenarios (by kind), uncovered items, review
findings by criterion, owner answers, agent runs, and a planner check: a fresh agent reads
only the ratified low-level TDD and lists the questions it would need to ask before it
could write a plan (the target is 0).

### Known issues, recorded and not designed for

- **End-to-end tests across components** have no home. Example: the import flow from the
  upload to the PRD crosses five components; each low-level TDD tests only its part.
- **A document drafted under an earlier declaration** has no header for a section that a
  later declaration adds (found in slice 3c). A low-level TDD started before v15 cannot get
  Integration Scenarios. Today none exists outside test data. v15 adds item ids to Contracts (detail), Error Handling
  and NFR Conformance, so a v14 item there has no id; it gets `id-missing` and its gate stays
  blocked until the item is deleted and added again, and no Integration Scenario can name it.
- **The pass/fail versus measured split of an NFR is the agent's call**, checked only by
  the review.

### Left to the builder

- How the declaration says coverage relative to `realizes` (and to the ACs of those FRs).
- The id prefix of a scenario item (for example `IS-{prefix}-NN`).
- The prompt text.

## Built in slice 3

What was built: declaration v15 (Integration Scenarios, `verification` on NFR Conformance,
the criteria `plannable`, `fits`, `failure` and `meets`); the rounds for `low-level-design`
on the `design` round path (`low-level-round-scope`); the note `low-level-design.md` v2;
the review closes the open round questions after the last round; a blocking item on a
low-level TDD cannot be deferred (service, API 400, `ItemOut.can_defer`, the page).

The rulings made while building:

- **The tool cap is 150, the same as design.** Cost if wrong: more tool calls.
- **Owner ruling: the note cancels "decide a smaller choice yourself".** Every open choice
  is a question or a call. The walk adds the stored data and the error rules.
- **Owner ruling: the review closes the last round's open questions** ("Items now
  answered"), as at the high level. No new mechanism.
- **The scope message says "a round that asks changes only Design Decisions and Open
  Questions".**

Added by `design-evidence.md` (built): evidence cites, two ratings, routing a finding to the
TDD, and the design in two phases (rounds; design 1; design 2, chosen by code from the
document state). The rulings are in "Built" of that document. `covers_from` coverage is a
Ratify check, not a save check.

The known issues of the slice 3 design stay as recorded there.

## Built in slice 4 (the design review loop)

Design: `design-review-loop.md` (its "Built" section lists the rulings and the finding
codes). What changed for a low-level TDD:

- **Design 2 checks, by code** (`low-level-design-2-missing`, `low-level-design-2-scenario`).
  Each FR in Design Summary `realizes` needs a `positive` and a `negative` Integration
  Scenario whose `requirements` name the FR or one of its ACs. Each scenario needs `contracts`
  or `errors`. Each TDD delta entry of the component needs a delta entry with the matching
  `parent_entry`. Example: a component `fine-calculator` that realizes `FR-LIB-03` (late
  fees) gets a `positive` scenario ("a return one day late: fee 0.50") and a `negative`
  scenario ("a return with no loan: refused") before the phase ends.
- **Contract refs.** A Contract Detail names operations of its own contract only, and its
  component is a party of that contract (see Known issues above).
- **The builder pass** (design-review-loop §5, a trial, this level only). The first review
  of a low-level TDD starts a `builder` run: a fresh session that is told to write the
  implementation plan and may only ask questions. The review that follows sorts each
  question (`answered` with a quote, `agent-call`, `owner`), and code raises the
  `[plannable]` items. A second review runs no builder.
- **A review is full or a narrow re-check.** A parent that changes after its Ratify makes
  the next review full.
