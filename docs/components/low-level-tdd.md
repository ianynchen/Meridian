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
parent's prefix.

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
  as for the high-level TDD.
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
3. **Review and Decisions** on the new type, the `parent_changed` request
   limited to the affected low-level TDDs, and the B part of
   LIVE-TESTING.md (a low-level TDD for the sample shop).

## Known issues, recorded and not designed for

- **An FRD change reaches a low-level TDD only through a cited high-level
  item** (decision 13). `realizes` and `nfr` point into the FRD and the PRD,
  but they are not cites. Example: you change REQ-ACME-04 in the FRD; the
  high-level TDD goes draft (DEC-0016). If you edit the COMP item that
  realizes REQ-ACME-04, its low-level TDD goes draft. If not, the low-level
  TDD stays ratified with the old reading of REQ-ACME-04. A removed REQ is
  still found by the low-level review (the ref does not resolve).

- **Item ids repeat across low-level TDDs.** Each low-level TDD uses the
  parent's prefix, so the low-level TDDs of C1 and C2 can each have a
  `DD-ACME-01`. Ids are per document, and the Binnacle sweep keys on the
  document id, so nothing breaks. When people talk about such a decision,
  they also name its component.
- **A by-reference delta entry restates the high-level entry's fields.**
  The v9 fields are required, so an entry with `parent_entry` repeats `op`,
  `kind` and `subject`. If the restatement disagrees with the high-level
  entry, the review reports it.
- **A contract cite is not checked against the contract's parties.**
  `parties` is free text, so a low-level TDD can detail a contract its
  component is not a party to. The review reads both and can report it.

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
  component refuses with `ChildExists` ("... already has its LOW-LEVEL-TDD for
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
  working"). Cost if wrong: copy only.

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
  LOW-LEVEL-TDD has a run working".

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
- **The verb is not added to `_VERB_SECTIONS`.** Its scope is every agent section, which
  the schema already gives. Cost if wrong: none.
- **The live test uses haiku by default** (`MERIDIAN_LIVE_MODEL`) and the 900 s cap of A6
  and A8. Cost if wrong: the cost of one run.

Recorded, not designed for:

- **The high-level `design.md` note has the same tension** with `revise-system.md`
  ("each suggestion is one item"). It is not changed.
- **Low-level review and decisions runs now get the read tools and the 600 s cap**
  (decision 6).
- **The one-suggestion check raises before the other checks.** A split answer that also
  has another error needs two repair turns.
