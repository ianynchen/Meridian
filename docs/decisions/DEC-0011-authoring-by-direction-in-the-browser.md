---
id: "DEC-0011"
title: "Authoring is done by direction in the browser: the operator types briefs and comments, Meridian's agents write the documents"
status: accepted
date: 2026-11-13
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:meridian-web, concept:bootstrap]
supersedes:
  - {id: "DEC-0010", part: "ruling 1's limit of the web surface to four actions (list, render, diff, accept/reject); the rest of ruling 1 stands — no authoring editor, the CLI stays deferred, the layering constraint — and rulings 2 and 3 stand"}
---

# DEC-0011 — Authoring is done by direction in the browser: the operator types briefs and comments, Meridian's agents write the documents

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-13 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-13 |
| subject refs | component:meridian · component:meridian-web · concept:bootstrap |
| evidence refs | [DEC-0010](DEC-0010-web-review-surface-and-db-stored-documents.md) · [DEC-0009](DEC-0009-node-tier-in-mvp.md) · [DEC-0008](DEC-0008-bootstrap-and-cli.md) · REQUIREMENTS FR-1.5, FR-1.6, FR-1.7, FR-1.14, FR-1.15, FR-1.16, FR-6.2, FR-6.4 |

## Scenario

DEC-0010 made the MVP surface a web page that does four things: list documents,
render one, show a proposed revision as a diff, and accept or reject it. It
said authoring "remains agent-driven through the pipeline" and re-deferred the
CLI.

That leaves no way to start or steer the authoring. With no CLI and a surface
that only reviews, the operator cannot ask for a PRD, cannot say what is wrong
with a draft, cannot close a finding, cannot confirm a feature set, and cannot
ask for an FRD. The first document could never reach the review page.

The owner's stated need is to create PRDs and FRDs with the help of agents,
store them in the database, and do all of it by typing in a browser. The
surface may be minimal.

## Outcome

**One part of DEC-0010's ruling 1 is replaced: the four-action limit. Everything
else in DEC-0010 stands.**

### Ruling 1 — The operator directs; the agents write

The operator never types document text. The operator types three kinds of
plain text, and each is stored as its own record, not as document content:

- a **brief**, in two parts and in the operator's own words: first the problem
  users face today, then what we want to do to solve it;
- a **comment** on a block of a document (a thread, FR-1.5);
- a **reason**, when closing a finding (FR-1.6).

An agent turns these into a proposed revision. The operator accepts or rejects
the proposal as a whole (FR-6.2). There is still no editor: no inline editing,
no section manipulation, no rich text. BlockNote and the OQ-1 spike stay
deferred, as DEC-0010 ruled.

### Ruling 2 — The surface's actions

`meridian-web` does these things and no others:

| Action | What the operator does | What Meridian does |
|---|---|---|
| List, render | opens a document | shows it (unchanged from DEC-0010) |
| New PRD | types a title and the two parts of the brief, each in its own box: the problem, then the intended solution | stores the brief with the document; the PRD assistant proposes the first revision |
| Comment | types a comment on a block | stores it as a thread anchored to the block id |
| Revise | presses one button | an agent reads the open comments and proposes a new revision |
| Diff, accept or reject | reads the diff, chooses | records the choice; an accepted revision becomes the current draft (unchanged from DEC-0010 except as ruling 3 states) |
| Close a finding | types a reason and a disposition | records it (FR-1.6) |
| Ratify | presses one button on the current draft | runs the gate; refuses while a finding is open; records the actor and content hash (FR-1.7) |
| Feature set | accepts or rejects the proposed set as a whole | extraction proposes the set from the ratified PRD (FR-1.14); a split, merge or rename is asked for by comment and Revise, and the proposal states how identity is disposed (FR-1.14b) |
| Draft FRD | presses one button on a confirmed feature | the FRD assistant proposes the first revision, instantiated from the feature node (FR-1.14) |

### Ruling 3 — Accepting a revision and ratifying a document are two acts

DEC-0010 and FR-6.4 describe accept as the ratification act where the
transition is a gate. With comment-and-revise there are many accepts before a
document is ready, so the two are separated. **Accept** makes a proposed
revision the current draft. **Ratify** is a separate act on the current draft,
and it is the FR-1.7 act: gated, attested, hashed.

### Ruling 4 — Every agent is Meridian's own

Every agent that writes a document is started from the browser and runs inside
Meridian's application layer, through Tradewind. Its instructions are generated
from the document-model declaration (FR-1.16), and its output passes the
deterministic checks before it is stored or shown (FR-1.15). No path exists by
which an agent outside Meridian submits a document in the MVP.

### Ruling 5 — The agent drafts first and never guesses silently

The PRD assistant does not interview the operator before writing. It returns a
complete draft, and for everything the brief does not say it does one of four
things, each visible in the draft:

- **recommends**: writes a concrete proposal the operator can overrule by
  comment;
- **asks**: writes a question into Open Questions instead of an answer, when it
  cannot know and a wrong guess would change the product's shape;
- **assumes**: lists what it took to be true under Constraints & Assumptions,
  labelled as its own assumption;
- **asks for confirmation** of an assumption it is less sure of.

The operator answers with comments and Revise. How each of these is
represented and checked is settled in the PRD assistant's design.

## What stands from DEC-0010

Named here so the boundary is explicit: the web surface is the MVP surface and
the CLI stays deferred as a pipeline surface; it is not an authoring editor;
it is an adapter over the application layer with no gate logic, no lint logic
and no data access of its own (DEC-0009 rule 2); documents live in the
`meridian` schema from the first step; decision records stay on files; the
markdown-mirror fallback; the Binnacle widening as the control case; and
DEC-0010's revisit triggers.

## Reasoning

1. **A review-only surface cannot be reached.** With the CLI deferred, nothing
   could create the first proposal for the review page to show. The four
   actions were the end of a loop that had no beginning.
2. **The operator's words are inputs, not content.** A brief and a comment are
   short plain text in ordinary form fields. They need none of what makes an
   editor expensive: no block editing, no concurrent-edit merge, no OQ-1
   decision. The surface gains authoring without gaining an editor.
3. **Threads and findings were already required.** FR-1.5 and FR-1.6 define
   them and the schema already has their tables. This record gives them a place
   to be typed; it does not invent them.
4. **One writer keeps the format rule enforceable.** FR-1.15 and FR-1.16 hold
   only if every proposal comes from an agent whose instructions and checks
   come from the declaration. An outside agent would have neither.
5. **The owner uses a browser.** DEC-0010's second reason, that a tool its only
   operator avoids is not dogfooded, applies to starting work as much as to
   reviewing it.

## Options considered

- **Keep the four actions; start and steer authoring from the CLI** —
  rejected: it brings back the surface DEC-0010 deferred because the owner
  will not use it daily.
- **Keep the four actions; let an agent outside Meridian draft and submit
  documents** — rejected: that agent has no generated instructions and its
  output is not validated inside the operation that produced it, so FR-1.15
  and FR-1.16 would not hold. It also moves the product's main job outside the
  product.
- **Pull the block editor forward** — rejected: DEC-0008's and DEC-0010's
  reasoning still holds. It is the slowest surface and OQ-1 is unresolved.
- **Interview first: the agent asks its questions before it drafts** —
  rejected for now: it gives a better first draft but needs a conversation
  screen. Draft first reuses the comment box, and an interview step can be
  added later without changing how documents are stored.
- **Plain-text direction in the browser, agents inside Meridian** — **chosen.**

## Consequences

- DEC-0010's revisit trigger says to stop and run OQ-1's spike if the review
  surface accumulates authoring features one accept at a time. This record is
  that stop, taken deliberately. What it adds is direction, not editing; the
  trigger's own examples (inline editing, section manipulation) remain out.
- The schema needs two additions that ARCHITECTURE §4 does not yet have: a
  state on a revision (proposed, accepted, rejected), and a stored brief per
  document. The brief is also an extraction input: FR-1.14d lists "the
  artifacts the PRD was drafted from" as grounding. Both land with the storage
  design.
- How the browser identifies the operator is decided in the surface's design,
  under ARCHITECTURE §5.7 and DEC-0009 rule 1.
- REQUIREMENTS FR-6.4, ARCHITECTURE §6 and PROJECT.md are reconciled with this
  record in the same change.
- The work order after this record: the document-model declaration for PRD and
  FRD, storage, the PRD assistant, the browser surface, then feature
  extraction and the FRD assistant. Each gets its own design.

## Revisit trigger

If comments routinely dictate exact wording ("replace this sentence with …"),
the operator is editing through an agent and paying for it: run OQ-1's spike
and decide the editor deliberately. If accepting or rejecting a feature set as
a whole forces repeated Revise rounds for one small change, add per-feature
actions by a new decision, not by accretion. If a need appears for an agent
outside Meridian to write documents (FR-6.1's agents as participants via the
API), that is a new decision with its own validation path, not an exception to
ruling 4.
