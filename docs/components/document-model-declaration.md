# Component: document-model declaration (DEC-0008 step 2, FR-1.16)

**Status: accepted (2026-11-13; amended 2026-11-14 after the owner's
adversarial review).** The design for the one declaration of the document
model, for the PRD and the FRD, and for what is generated from it.

It composes rules that already exist — FR-1.3/1.3a/1.3b (the structured part,
checks over data, criterion shapes), FR-1.9–1.13 (templates and lints), FR-1.15
(no unvalidated agent output), FR-1.16 (one declaration) — and settles what
none of them settled: where the declaration lives, how it is versioned, what
exactly it contains, and what "generated" means for each of its consumers.

Done looks like: one YAML file describes the PRD and the FRD; the template, the
single-document checks, the output schema and the format part of the agent
instructions for both types are produced from it by code that names no
document type; and adding a required field to the file makes a new check and a
new instruction line appear with no Python change.

This is the second of six pieces. The others, and the decisions already taken
for them, are in [authoring-pipeline.md](authoring-pipeline.md).

---

## 1. Placement

- **The declaration** is YAML, shipped as package data inside `meridian-core`:
  `meridian/domain/docmodel/v<N>.yaml` (`v1.yaml`, `v2.yaml`, `v3.yaml`, `v4.yaml`, up to `v25.yaml`). One file per
  version (§3). It is changed
  by pull request, like a decision record; there is no database copy and no
  browser editing.
- **The types** that describe a loaded declaration live in
  `meridian.domain.docmodel`: frozen, strict pydantic models (the fleet's house
  model choice, ARCHITECTURE §6), no I/O. Declaring the schema twice — once in
  pydantic, once in a hand-written dictionary walker — would be the one-rule-
  two-homes defect FR-1.16 exists to remove, so the loader validates through
  the models and translates `ValidationError` into its own error type.
- **The loader and the generators** live in `meridian.application.docmodel`.
  The loader uses the existing `strict_yaml` loader, so a repeated key is an
  error here as it is for decision records.
- **The workspace**: `meridian-core` (with the store and integrations adapter
  modules folded in) lives under `packages/`; the runnable entry points
  (`meridian-api`, `meridian-cli`, `meridian-web`) live under `apps/`
  (ARCHITECTURE §6, reorganised 2026-11-14).
- **Surface**: one operational command, `meridian docmodel show`, which prints
  a generated artifact for a document type (`--template`, `--checks`,
  `--schema`, `--instructions`). It exists so the owner can read what the
  declaration produces. It is not a pipeline surface, which DEC-0010 keeps
  deferred.
- **No storage, no agent, no browser page.** Nothing here touches PostgreSQL,
  Tradewind or `meridian-web`.

## 2. What the declaration contains

| Part | Content |
|---|---|
| `version` | an integer (§3) |
| `document_types` | `prd` and `frd` now. Each has its allowed parent (FR-1.2), how it comes to exist (an FRD only from a feature node, FR-1.14), its sections in order, and its lane (§2.3) |
| `criterion_shapes` | `behavioural` (given, when, then), `threshold` (metric, operator, value, conditions), `invariant` (always), each with its required fields (FR-1.3b) |
| `item_kinds` | the kinds of review item a drafting agent may raise (§2.4) |
| `ratings` | `blocking`, `major`, `advisory`, each with its effect on ratification, and the rules that force a rating (§2.4) |
| `normalization` | `strip`: the markdown marker classes that are presentation, not content, chosen from a closed vocabulary (`emphasis`, `strong`, `strikethrough`); the normalizer is specified in [document-storage.md](document-storage.md) §2. v3 and v4 (current): `[emphasis, strong]`; v1 and v2: `[emphasis, strong, strikethrough]` |

TDD (technical design document) and work order are not declared in this piece. The format admits
them; they are added when their assistants are designed.

### 2.1 A section

Each section declares:

- `id` and `title`;
- `part`: `narrative` or `structured` (FR-1.3). Gates and checks read only
  structured sections;
- `role`: `context`, `material`, `input` or `gate` (FR-1.10's Role column);
- `required`: whether the section must be present and non-empty;
- `populated_by`: `agent` (the default), `system` or `code` (v22: only Meridian's code
  fills it, from a run whose output it checked; it is not the link to the parent). A
  section that is not `agent` is
  rendered in the template and validated by the checks, but is never asked of
  the drafting agent: it is excluded from the output schema and the format
  instructions, because Meridian fills it from what it already knows (the
  Parent PRD link duplicates the `document.parent_id` and
  `document.feature_node_id` columns, and an agent asked to write it could
  only invent or contradict them);
- `guidance`: one or two sentences on what goes in it. This text has one home.
  The template and the agent instructions both print it;
- for a structured section, `holds` (`list`, `table`, or `record` for exactly
  one item) and the **item**: its fields, which fields are required, and its id
  pattern if items carry ids. A field is `text`, an enumerated tag, a reference
  to another item (in the same document or in the parent), a `#mention`, or a
  criterion shape. A criterion-shape field's value is a nested record naming
  the shape and carrying that shape's fields
  (`{"shape": "threshold", "metric": …, …}`), never the shape's fields
  flattened onto the item: nested, the fields cannot collide with the item's
  own and the schema wraps only the one field in a union.

### 2.2 The sections

PRD, eleven sections (FR-1.10):

| Section | Part | Item fields |
|---|---|---|
| Business Problem | narrative | |
| Current State | narrative | |
| Product Description | narrative | |
| Personas | structured | name, description |
| Goals & Success Metrics | structured | id `GOAL-[PREFIX]-NNN`, outcome, success_metric |
| Non-Goals | structured | statement, tag (NEVER, NOT-YET), why |
| Product-wide NFRs | structured | id `NFR-[PREFIX]-NNN`, statement, target |
| Constraints & Assumptions | structured | kind (constraint, assumption), statement |
| Grouping & Sequencing | structured | goal (reference), relation (ships-with, requires), related_goals (references), why |
| Terminology | structured | term, definition, not_the_same_as |
| Open Questions | structured | question, class (ARCH-DETERMINING, DEFERRABLE) |

FRD, ten sections (FR-1.11):

| Section | Part | Item fields |
|---|---|---|
| Feature Summary | narrative | |
| Goals Claimed | structured | goal (reference to a PRD goal id) |
| Parent PRD link | structured, system-populated | prd, feature_node |
| User Stories | narrative | |
| Functional Requirements | structured | id `REQ-[PREFIX]-NNN`, statement |
| Acceptance Criteria | structured | id `AC-[PREFIX]-NNN.N`, requirement (reference to a Functional Requirements id), criterion (a shape) and that shape's fields |
| Feature-specific NFRs | structured | id `NFR-[PREFIX]-NNN`, statement, target, tightens (optional reference to a PRD NFR) |
| Dependencies & Affected Components | structured | mention |
| Out of Scope | structured | statement, sibling |
| Open Questions | structured | question, class |

Required, meaning present and non-empty: for the PRD, Business Problem,
Product Description, Personas, and Goals & Success Metrics; for the FRD,
Feature Summary, Goals Claimed, Parent PRD link, Functional Requirements, and
Acceptance Criteria. Every other section may be empty (FR-1.10: "a PRD may be
thin"). Parent PRD link holds exactly one item.

`GOAL-[PREFIX]-NNN` was added to FR-1.10 with this design (2026-11-13): an FRD
claims PRD goals "by reference", and a reference needs an id.

Two rows were corrected in the 2026-11-14 review:

- **Grouping & Sequencing is directional.** A flat list of goals cannot say
  which goal requires which, and admits a one-goal group. Each item names a
  subject `goal`, the `relation`, and the `related_goals` it ships with or
  requires. The checks refuse a `related_goals` list that repeats an id or
  contains the subject goal.
- **Parent PRD link is system-populated** (§2.1). FR-1.14 instantiates an FRD
  from an accepted feature node; which PRD and node that was is Meridian's
  fact, not the agent's.

### 2.3 Lanes

Each document type declares its **lane**: what belongs in it, and what does
not and where that goes instead (FR-1.17).

| Type | Belongs | Does not belong (goes to) |
|---|---|---|
| PRD | the problem, who has it, outcomes and how success is measured, limits, what is out | individual requirements and acceptance criteria (FRD); how it is built, components, technology (TDD) |
| FRD | one feature's behaviours and how each is verified | product-wide context and vocabulary (PRD); how it is built (TDD) |

A lane is an instruction to the assistant and a rubric for model review. It is
judgement, so it is not a deterministic check. The one part the requirements once
listed as a lint, no code references in a PRD or FRD (FR-3.7), is left to
model review for now (§6).

An ARCH-DETERMINING open question in a PRD is inside the PRD's lane. It is a
product question whose answer shapes the architecture ("one operator or a
team?"), never a question about how to build ("PostgreSQL or SQLite?").

### 2.4 Review items and ratings

A drafting agent marks what it wrote without a basis in the operator's input.
The declaration fixes the vocabulary; storage and behaviour belong to later
pieces.

| Kind | Meaning |
|---|---|
| `recommendation` | the agent proposed this content |
| `question` | the agent could not know; it wrote an entry in Open Questions |
| `assumption` | the agent took this to be true; it wrote an entry in Constraints & Assumptions |
| `confirmation` | an assumption the agent is less sure of and asks the operator to confirm |

| Rating | Effect on ratification (v2 to v4; v4 is current) |
|---|---|
| `blocking` | `refuse`: refused while the item is open |
| `major` | `refuse`: refused while the item is open |
| `advisory` | `none` |

The agent chooses the rating. The effects are fixed here and the agent cannot
change them. The ratification gate reads each open item's effect from the
declaration its revision was written under; an item gates unless its effect is
`none`.

v1 (frozen) declares `major` as `acknowledge`: "allowed after one
acknowledgement of all open major items". The owner removed that
acknowledgement (2026-11-15), so v2 declares `major` as `refuse`, and the gate
treats v1's `acknowledge` as `refuse` too: nothing can give the acknowledgement
any more, and a v1 revision gets the owner's rule. `acknowledge` stays in the
effect vocabulary only so v1 still loads. One rating is forced by rule: a `question` whose Open Questions
entry is classed ARCH-DETERMINING is `blocking`.

**Review items are part of the draft's validated output** (2026-11-14, Issue 1
of the owner's review). The format instructions describe the kinds and
ratings, so the output schema must give the agent somewhere to put them —
instructions that demand ratings beside a schema that rejects every extra key
would contradict each other inside one generator set. A draft therefore
carries a `review_items` list (kind, rating, the section and item it is
about, and a note), and the single-document checks validate it: the kind and
rating are declared, the anchor resolves, and every rating a rule forces is
actually carried. Storage of items as threads stays with piece 3; behaviour
(when to raise what) stays with piece 4.

The same three ratings are the severity levels of a review finding (FR-1.6).

### 2.5 Blocks and identity

Content is made of blocks, so that comments, review items and revisions can
anchor to something durable (FR-1.4, FR-1.5) and so that a block editor can
later load a stored document unchanged (OQ-1):

- a narrative section is a **list of narrative blocks** (paragraphs), not one
  string;
- every structured item is also a block;
- every block carries a `block_id`, **minted by Meridian when the block is
  first stored and never changed by content edits**. The agent never writes
  one: a first draft arrives without block ids, and the output schema does not
  ask for them;
- an item's domain id (`GOAL-…`, `REQ-…`) is for cross-document reference and
  human reading; the `block_id` is for anchoring. They are different things
  and both survive edits.

In this piece the block model appears only in the content types the checks
read (a narrative block's id is optional there). Minting, storage and the
block-diff revision format are piece 3.

## 3. Versions

- The declaration carries an integer `version`. Every revision of a document
  records the version it was written against (a column added with storage).
- A ratified document is never re-checked against a later version. A draft is
  checked against the latest version at its next revision. A ratified document
  moves to the latest version only when it is amended.
- Each version is its own file (`v1.yaml`, `v2.yaml`, `v3.yaml`, `v4.yaml`, up to `v32.yaml`). The latest is the
  highest number. Older files stay, so a stored revision can always be read
  with the rules it was written under.
- `v1.yaml` may change freely until the storage piece ships, because no
  document can exist before then. From that point a merged version is frozen
  and a change means a new file. The storage piece adds the test that enforces
  this. v2 is the first such file (the `major` effect, §2.4); v1 is frozen.
- v3 (owner ruling, 2026-11-15) makes strikethrough content: its
  `normalization` strips only `emphasis` and `strong`, so striking text out
  changes the normalized text and the content hash. Nothing else changes; v1
  and v2 are frozen, and a revision stored under them keeps their rules. To
  remove a requirement or section, the author deletes its block; a struck-out
  block is still content.
- v4 (owner ruling, 2026-11-15, [DEC-0013](../decisions/DEC-0013-blueprint-is-renamed-tdd.md))
  renames the blueprint to TDD: a lane's `goes_to: blueprint` becomes `goes_to: tdd`,
  and the FRD's Feature Summary guidance says "TDD (technical design document)".
  Nothing else changes. The loader accepts the retired name `blueprint` in
  `goes_to` only for versions up to 3, so the frozen v1 to v3 still load.
- v7 (high-level TDD, slice 1) adds the document type `tdd`, parent `frd`, with the
  new `created_from: parent` and a forced `blocking` rating on its ARCH-DETERMINING
  questions. The sections are in [high-level-tdd.md](high-level-tdd.md) §1. Three fields wait
  for a later version: Design Summary `realizes`, NFR Conformance's NFR, and the delta's `driven_by`.
- v8 (high-level TDD, slice 2) adds the section key `choice` and puts it on the TDD's
  Solution Options: `choice: {field: state, chosen: chosen, rejected: rejected, reason: why_rejected}`.
  A `choice` is for a `list` section only. `field` is a single required tag of the item;
  `chosen` and `rejected` are two different values of it; `reason` is a text field. The
  checks: only one item is `chosen` (`choice-many`); an item that is `rejected` has its
  `reason` (`choice-reason`); at Ratify, one item is `chosen` (`choice-none`) and no item is
  neither `chosen` nor `rejected` (`choice-open`). Nothing else changes from v7.
- v9 (high-level TDD, slice 3) lets a dotted `to` name a section of any ancestor, not only the
  parent. A `ref` `to` may also be a list of two or more dotted targets; `stem` is refused with a
  list, and a `block` still names the parent. It adds the section key `settle` and puts it on the
  TDD's Design Decisions: `settle: {field: state, open: pending, settled: decided, needs: [choice, rationale]}`.
  A `settle` is for a `list` section only. `field` is a single required tag of the item; `open`
  and `settled` are two different values of it; `needs` is a non-empty list of text fields.
  The checks: a `settled` item has every `needs` field (`settle-needs`); at Ratify, no item is
  `open` (`settle-open`). The TDD gains the fields `realizes` (Design Summary, New & Changed
  Components), `nfr` (NFR Conformance), and `driven_by` and `contract` (Architecture Delta).
- v10 (low-level TDD, slice 1) adds the `Field` key `claims`, the type `low-level-tdd` (parent
  `tdd`) and one forced rating for its Open Questions. `claims` is for a `ref` whose every target
  is a section of the type's parent; it marks a cite that takes a parent item. The TDD lane line
  "one component's internals" now goes to `low-level-tdd`. `ref-self` applies only to a ref in
  the same document: a dotted ref may equal the item's own id.
- v11 (review fitness, slice 3b) adds `quality_areas` (`{id, title, question, types}`) and, on a
  document type, `review_criteria` (`{id, question, areas}`); both default to empty. It adds the
  finding classes `weak`, `redundant` and `out-of-lane`, widens the `finding` kind to "a problem in
  how well the document does its job", and gives the FRD an AC testability sentence and a lane
  line for rules on how a result is computed. Text and criteria are in
  [review-fitness.md](review-fitness.md).
- v16 (low-level flows, MERIDIAN-94) adds the low-level TDD section Flows after Error Handling,
  and the optional Error Handling field `outside_flows`. The fields and the checks are in
  [low-level-flows.md](low-level-flows.md) §3.1 and §3.3. Nothing else changes from v15.
- v17 (the plan stage) adds the type `plan`, the child of a low-level TDD: a Plan Summary and
  a list of work orders. It adds the kinds `data` and `configuration` to a low-level delta item,
  and the lane of a design names the plan in place of the work order. The fields and the checks
  are in [plan.md](plan.md) §3 and §5.1. Nothing else changes from v16.
- v18 (after the first plan trial) gives a module and a data entity of a low-level TDD an id
  (`MOD-`, `ENT-`), adds the scenario field `needs` and the low-level criterion `alone`, and
  changes a work order: `builds` names modules and data entities too, `follows` names Design
  Decisions, and `area` is gone. Design Summary has `proven_elsewhere` (a criterion that no
  scenario of this component can prove, with the reason), read by the new field attribute
  `covers_except`. [plan.md](plan.md) §3 and §5.6.
- v19 adds the plan review criterion `size`: one work order builds at most 3 modules, or its
  goal says why. [plan.md](plan.md) §5.1. Nothing else changes from v18.
- v20 adds the list section `clarifications` to `low-level-tdd` (ids `CL-`, with the new
  section attribute `amendment`: a save of a ratified document that only adds its items
  leaves the document ratified) and to `plan` (ids `PC-`). A work order can name the first
  in `follows` and the second in the new field `keeps`
  (`docs/components/plan-clarifications.md`).
- v21 adds the field `home` (`design` or `plan`) to a clarification of a plan. Code copies
  an entry with the home `design` into the low-level TDD when the plan is ratified
  ([plan-clarifications.md](plan-clarifications.md) §8).
- v22 adds the section `research` to a PRD and a TDD: one claim for each fact, with a
  subject, a status and a cite. The section has `populated_by: code`, a new value: only
  Meridian's code fills it, from a run whose output it checked, so no writing run and
  no hand edit can add a claim. The items of Constraints & Assumptions (PRD), Solution
  Options and Design Decisions (TDD, low-level TDD) get the optional field `research`,
  the claims that the item rests on ([research.md](research.md) §4.1, §4.5).
- v23 adds the review criterion `research` to the TDD: does the document follow each
  claim's `use`, name the claims an item rests on, and rest no item on a claim that states
  no fact? The PRD gets it with its research run ([research.md](research.md) §7, slice 4).
- v24 adds the review criterion `research` to the PRD, with the PRD's research run
  ([research.md](research.md) §16): the same questions, and does a fact about the users, the
  domain, its rules or comparable products rest on a claim?
- v25 gives a TDD contract its `provider`, the one component that provides it; the
  checks `provider-missing`, `provider-not-party` and `component-cycle` read it
  (spec 2026-12-03-component-dependencies-design).
- v27 gives a TDD the `system` (the Design Summary: the system that the design changes), and
  each of its components `repo` and `repo_op` (`existing` or `new`). The low-level TDD's Parent
  TDD link gets `repo`, copied from the component at Start. The checks `system-missing`,
  `repo-missing` (completeness) and `system-unknown`, `repo-unknown`, `repo-exists` (the Ratify
  gate) read them (spec 2026-12-07-tickets-design, Part 1).
- v28 gives a work order of a plan the optional fields `tier` (`small`, `standard` or
  `complex`) and `tier_reason` ([plan.md](plan.md) §3). Nothing else changes from v27.
- v32 (MERIDIAN-240) gives an Integration Scenario the kind `rule`: what is always true for
  each input in a range. The section's guidance and the criterion `plannable` say when one is
  needed; no check of code does. [low-level-tdd.md](low-level-tdd.md) §2. Nothing else changes
  from v31.

## 4. What is generated

All four are produced at run time from a loaded declaration. None is a
committed file, so none can drift from it.

1. **Template** (FR-1.9): for a document type, the section headings in order,
   each with its guidance, and an empty structured part.
2. **Checks** (FR-1.13): a function from a document's content to a list of
   findings. In this piece, the checks that need one document only:
   - every required section is present, and every required field is present
     and non-empty;
   - every tag is one of its declared values;
   - every id matches its pattern and is unique in the document;
   - every reference inside the document resolves, names no item's own id,
     and a list of references repeats no id and never contains a sibling
     single reference to the same section (a goal cannot ship with itself; the one
     exception is a contract's `provider`, which is one of its `parties`);
   - a dotted id matches the stem of the item it belongs to: `AC-AB-001.2`
     must reference `REQ-AB-001`, so the agent cannot number a criterion
     under one requirement and point it at another;
   - every REQ has at least one AC, and every AC belongs to a REQ;
   - every AC names a declared shape and carries all of that shape's fields
     and no others (an undeclared key is a `field-unknown` finding);
   - an FRD claims at least one goal;
   - every review item carries a declared kind and rating, anchors to a
     section and item that exist, and carries the rating when a rule forces
     one (§2.4).

   Checks read data, never prose (FR-1.3a). A finding names the check, the
   section, the item and the field.
3. **Output schema** (FR-1.15): a JSON Schema for what the drafting agent
   returns — the narrative blocks, the structured part and the review items —
   for constraining structured output at the boundary. It uses only the
   subset the LLM vendors' constrained decoding accepts (2026-11-14, Issue 2):
   objects with `properties`/`required`/`additionalProperties: false`, arrays,
   strings, `enum`, `const` and `anyOf`. No `oneOf`, no regex `pattern`, no
   length or cardinality keywords — the checks (artifact 2) enforce those
   deterministically with better error codes, inside FR-1.15's
   validate-and-repair loop. System-populated sections (§2.1) and block ids
   (§2.5) are not in it.
4. **Format instructions** (FR-1.16): for a document type, plain text stating
   its sections and their guidance (a system-populated section is stated as
   filled in by Meridian), each item's fields, tags and id patterns, the
   criterion shapes, the lane, and the item kinds, ratings and forced
   ratings.

The generators name no document type and no section. A test proves it: a
declaration made up in the test, with a type and fields that exist nowhere
else, produces a template, checks, a schema and instructions.

A second test compares the section titles and order in `v1.yaml` with the
tables in REQUIREMENTS FR-1.10 and FR-1.11. Those tables remain the place where
each section's reason is explained; the test stops the two from disagreeing
about what the sections are.

## 5. Out of scope

- **Checks that need more than one document**: goal coverage in both
  directions (FR-1.14c), a claimed goal existing in the parent PRD, a TDD
  realizing an FRD. They need stored documents and feature nodes and are built
  with feature extraction. The declaration already carries what they read.
- **How the agent behaves**: when it recommends, asks or assumes, and how it
  answers a rejection. This is the PRD assistant's design.
- **Storing and applying revisions, block ids, items as threads**: the storage
  piece.
- **TDD and work order types.**
- **Narrative quality.** Nothing here judges prose; that is model review
  (FR-2.2).

## 6. Open questions

- ~~OQ-dm-1~~ — **resolved 2026-11-13**: FR-1.9, FR-1.11 and FR-1.13 said
  acceptance criteria are in when/shall form. FR-1.3b, which is later, replaced
  that one grammar with three shapes checked by field presence. The three older
  lines now point at FR-1.3b; no behaviour changed.
- ~~OQ-dm-2~~ — **resolved 2026-11-13**: the no-code-reference rule (FR-3.7)
  is not a deterministic lint for now. A file path inside a requirement's
  `statement` is prose, and FR-1.3a forbids a check from parsing prose. It is
  judged by model review under the lane rubric (§2.3) until a structured form
  of it exists. FR-1.13 says so.
  Still holds after the FR-1.3a amendment of 2026-11-23: a file path is not an id token.
