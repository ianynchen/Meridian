# Meridian — Requirements

**Status: seed.** Extracted from the 2026-09-03 design sessions. This document
states *what* Meridian must do; design decisions live in `docs/decisions/` and,
once written, ARCHITECTURE.md. Requirement keywords follow RFC 2119.

---

## 0. What Meridian is

Meridian is the document pipeline of the product line: the place where product
requirements become designs and designs become work orders, with LLM-assisted
validation and human gating at every transition — grounded at each step in what
the organization already knows and has decided (Binnacle), and has actually
built (Sextant).

Meridian is also the **portal** through which all of it is reached: one UI, one
identity, with Binnacle's graph and decisions both readable and manageable from
it. Portal does not mean custody — Binnacle owns the store: document and entity
relationships alongside decisions and business rules, in one vocabulary
(Portolan `FLEET-0001`, superseding
[DEC-0003](decisions/DEC-0003-separate-custody-no-projection.md)'s split
custody) — and Meridian joins it without absorbing it. For the MVP Binnacle runs
as an **embedded module in Meridian's process**, one database and two schemas,
under the boundary rules in
[DEC-0004](decisions/DEC-0004-embedded-modules.md) as amended by `FLEET-0001`.
Meridian owns no issue tracker of its own (FR-4.1).

### 0.1 The product line

| System | Role | Meridian's relationship to it |
|---|---|---|
| **Portolan** | The system (`FLEET-0001`): the name of the whole fleet, whose repository holds fleet-level decisions and the shared vocabulary — not a component | Meridian is one of its components: the portal and the document pipeline |
| **Binnacle** | The store (`FLEET-0001`): temporal knowledge graph (documents, entities, relationships — cited, as-of-queryable) and decision record & precedent engine (short-term tier → human promotion gate → long-term tier) | Reads it for grounding and validation; records decisions raised during gates, reading promoted ones and pending ones as provisional context; ratified documents ingest into its node store from the fast follow |
| **Sextant** | Derives an architecture model from compiled code (CLI, becoming a library) | Seeds the fact vocabulary; supplies observed (ACTUAL) architecture; re-derivation powers the PR-time diff gate |
| **Waypoint** | Workflow control plane supervising local agent execution | Consumes Meridian's work orders as tickets ([DEC-0002](decisions/DEC-0002-meridian-waypoint-division.md)) |
| **Tradewind** | LLM/agent invocation library (Anthropic API, Claude Agent SDK, Codex SDK, Cursor SDK) behind one port | All Meridian LLM and agent calls go through it |

### 0.2 The loop

```
  Meridian:  PRD ──► FRD ──► TDD ──► Work order ──► ticket
     ▲                                                      │
     │ grounding: facts · decisions · ACTUAL architecture   ▼
  Binnacle ◄── ingest ratified docs          implementation (Waypoint + agent)
     ▲                                                      │
     └───────────── Sextant re-derives ACTUAL ◄─────────────┘
```

TDD (technical design document) is the design document between the FRD and the work order.

---

## 1. Problem statement

Deciding what to build and how it fits the existing system is the bottleneck,
not typing code. Delay comes from misalignment, missing context, and rework:
requirements that contradict decisions already made, designs that assume
architecture that does not exist, and implementations that silently diverge
from their designs. Meridian resolves these frictions at the earliest stage
where they are visible, using LLMs to pull the relevant context — facts,
decisions, observed architecture — into every validation, and humans to gate
every transition that matters.

## 2. Glossary

| Term | Meaning |
|---|---|
| **PRD** | Product requirements document; root of the requirements stream. |
| **FRD** | Feature requirements document; child of exactly one PRD. |
| **TDD** | Technical design document (called "blueprint" before DEC-0013): the design/spec document; realizes one or more FRDs. |
| **Work order** | Per-ticket execution plan derived from a TDD; carries its delta slice. |
| **Stream** | One of the two typed document lineages: requirements (PRD → FRD) and design (TDD → Work order). |
| **Narrative / structured part** | Every document has prose for humans and a schema-validated structured part written only by the system; gates read the structured part, never prose. |
| **Architecture delta** | The structured statement of a TDD's intended end-state changes, expressed in Binnacle's governed vocabulary (`FLEET-0001`). |
| **Delta slice** | The subset of a TDD's delta one work order realizes. |
| **Ratification** | The human gate: recorded actor identity + content hash of the exact serialized artifact approved. |
| **Grounding sources** | Sextant architecture docs, Binnacle decisions, Binnacle-indexed documents — each optional. |
| **Observable claim** | A design claim Sextant can verify from code (endpoints, calls, data boundaries), vs a **review-only claim** (NFRs, runtime semantics) checked by humans. |
| **Acceptance criterion (AC)** | `AC-[PREFIX]-NNN.N`, in one of the declared shapes (FR-1.3b) — requirement-level verification, referenced by work orders (FR-4.1a). |
| **Completes / advances** | A work order's declared relation to an AC: this work order finishes it, or moves it forward while other work orders remain. |
| **`#mention`** | Inline reference from document text to a graph entity (`#checkout-service`), resolved by Binnacle's resolver — the graph-native form of code linking. An entity's current code coordinates are a read-time query against Sextant's model, never a stored link. |

---

## 3. Functional requirements

### 3.1 Document model

- **FR-1.1** Meridian MUST host exactly two typed document streams:
  requirements (PRD → FRD) and design (TDD → Work order). Types are
  closed; new types are a governance act.
- **FR-1.2** Parenting MUST be type-constrained: an FRD's parent is a PRD; a
  work order's parent is a TDD. A TDD MUST declare which FRD(s) it
  realizes. **FRDs are flat** — an FRD's parent is never another FRD
  ([DEC-0007](decisions/DEC-0007-frd-boundary-and-extraction.md)). 8090's
  Feature Requirements nest; Meridian deliberately does not, because nesting
  plus the one-TDD-per-feature binding multiplies the cases a gate must
  reason about for no MVP gain. Hierarchy is a later, additive change.
  **Each PRD has exactly one FRD, with one feature item for each feature**
  ([DEC-0021](decisions/DEC-0021-one-frd-per-prd.md), 2026-11-16, replacing
  DEC-0007's one FRD for each feature).
- **FR-1.3** Every document MUST carry a narrative part and a structured part.
  The structured part is written only by the system in response to explicit
  operations, is schema-validated at submission, and is the only surface gates
  read.
- **FR-1.3a** Deterministic checks MUST operate on the structured part as
  **data**, never by parsing prose, with one exception: a whole-word token that
  matches an id pattern of the declaration, or the label form `NEW-<n>`, is
  reference data. Checks may read such tokens in any text. They never read
  other wording. Apart from those id tokens, a requirement's `statement` and a
  criterion's clause text are payload nothing inspects; what is checked is
  field presence, id arithmetic, list cardinality and reference resolution
  (DEC-0008).
- **FR-1.3b** Acceptance criteria are **typed by shape**, each shape declaring
  its own fields, so no single grammar is forced on every criterion:
  `behavioural` (given / when / then), `threshold` (metric / operator / value
  / conditions), `invariant` (always). A shape's fields MUST all be present and
  non-empty; the lint checks presence, not meaning. New shapes are a
  governance act, like document types (FR-1.1).
- **FR-1.4** Every commentable block MUST carry one durable, opaque, globally
  unique block id that survives edit, move, split (one survivor keeps the id),
  merge, and round-trips; copy/paste mints new ids.
- **FR-1.5** Discussion threads MUST anchor to block ids; multiple independent
  threads per block; threads on deleted blocks become detached, never
  destroyed — unless a block carrying the same normalized content succeeds
  the deleted one, which an open thread then follows (document-storage §5).
- **FR-1.6** A **finding is a thread that gates**: review findings share the
  thread substrate, carry severity and lifecycle
  (open, then accepted / rejected / edited / answered / addressed /
  withdrawn / deferred / overruled — restated 2026-11-15 with the storage
  design, `overruled` added 2026-11-16 by DEC-0019; every
  non-open state carries a reason, typed for rejections and deferrals,
  auto-recorded otherwise), and gate the
  stream transition they were raised against **by severity**: an open
  **blocking** or **major** finding MUST refuse the transition, and leaves the
  gate only by being closed — accepted, answered, edited, rejected, deferred or
  withdrawn (restated 2026-11-15, owner ruling: there is no acknowledgement
  that lets an open major finding through); an **advisory** finding has no
  effect. Ratification also waits for the agent's review: every save, and
  every rejection of a blocking or major finding, requests one, and the
  transition MUST be refused while any requested review is incomplete
  (owner ruling, 2026-11-15; document-storage §6). **Amended by
  [DEC-0019](decisions/DEC-0019-human-and-agent-balance-on-items.md)
  (2026-11-16):** a deferral of a blocking or major finding also requests a
  review; that review judges the reason, and may reopen the finding once with
  its evidence; the human then accepts the point or overrules it, and the
  overrule, with both sides, stays in the ratification record. A review is
  also requested for a child when its parent is ratified, and when the
  operator asks for one (prd-frd-journey.md §3, §7). The agent that raises a finding chooses its severity;
  a human may raise it freely, and may lower a blocking one only with a
  recorded reason. The items a
  drafting agent raises about its own draft — a recommendation, a question, an
  assumption, a request to confirm an assumption — are findings and follow the
  same rules.
- **FR-1.7** Document lifecycle is **draft → ratified**, and back: any save on
  a ratified document returns it to draft, and re-ratification is a new
  ratification event (restated 2026-11-15; the earlier in-review stage is a
  derivable fact — a live proposal exists — not a stored state). Ratification
  MUST record the ratifier's identity and the content hash of the exact
  serialized artifact approved; a child document's ratification also records
  the parent ratification it was built against, and a parent's re-ratification
  returns its ratified children to draft. (Amended 2026-11-16: a parent's
  **save** returns its children to draft, DEC-0016; and with DEC-0020 there is
  no live proposal — the in-review fact is "suggestions wait", and Ratify
  refuses while they do.)
- **FR-1.8** The storage format is the typed content — blocks and structured
  items with durable block ids — and the ratification hash is computed over
  its canonical **normalized** serialization (restated 2026-11-15 with the
  storage design; presentation changes do not move the hash). The normalized
  markdown rendering, with block-id markers (`<!-- mdid:... -->`), is frozen
  into the FR-5.5 outbox payload at ratification. Block identity exists from
  the first document, so threads, findings and comments anchor to durable ids
  without a later migration; markers are not a live file-sync mechanism.
- **FR-1.9** Each document type MUST have a template with a fixed outline and
  writing conventions (requirement IDs `REQ-[PREFIX]-NNN`, acceptance criteria
  in a declared shape (FR-1.3b), and the sections its type's table in FR-1.10/FR-1.11/
  FR-1.11a names — terminology among them for the PRD only). Convention
  conformance MUST be checked by deterministic lint, separate from and prior
  to model review.
- **FR-1.10 PRD template.** Twelve sections. The **Role** column is normative:
  *material* is what feature extraction decomposes, *input* is consumed by a
  named mechanism, *context* is for human judgement and model grounding, and
  *gate* blocks a transition.

  | Section | What goes in it | Role | Consumed by |
  |---|---|---|---|
  | Business Problem | why this product exists; the cost of not building it | context | humans; model review |
  | Current State | what exists today, cited from Sextant ACTUAL facts (and Binnacle's node store once present) | context | extraction, to tell a new capability from an extension of an existing one |
  | Product Description | what the thing *is* and how someone encounters it — three to five sentences, not prose | context | extraction, as a hint at the product's natural surfaces |
  | Personas | the named roles, few | **material** | extraction: same role and same moment is a separability signal |
  | Goals & Success Metrics | `GOAL-[PREFIX]-NNN`, outcome-shaped goals, each with a measurable success condition | **material** | extraction (each goal is claimed by a feature, FR-1.14c); FRD user stories |
  | Non-Goals | each tagged **NEVER** or **NOT-YET** with a one-line why | **material** | extraction: NOT-YET means leave a seam, NEVER means do not — opposite consequences |
  | Product-wide NFRs | `NFR-[PREFIX]-NNN`, measurable targets | input | every FRD inherits them by reference (FR-1.12); TDD NFR conformance |
  | Constraints & Assumptions | facts imposed on the product, distinct from NFR targets; assumptions that would invalidate features if false | **material** | extraction (a constraint can move a boundary); TDD |
  | Grouping & Sequencing | which outcomes must ship together; which are meaningless before others — each entry names a subject goal, the relation (ships-with / requires), and the related goals, so direction is never ambiguous | **material** | extraction: decides one feature versus two with a dependency (FR-1.14d) |
  | Terminology | one name per concept, plus the near-synonyms that are deliberately *not* the same thing | **material** | extraction: synonyms are the main cause of overlapping proposed features |
  | Decisions | each choice the owner made about what the product does: question, alternatives with why each was rejected, choice, rationale (declaration v30) | context | ratification records each decided item in Binnacle (MERIDIAN-233) |
  | Open Questions | each tagged **ARCH-DETERMINING** or **DEFERRABLE** | gate | an open ARCH-DETERMINING question blocks confident decomposition; extraction MUST flag rather than guess |
  | Research | what a research run found before the requirements, one claim for each fact, each with a cite (`docs/components/research.md`) | context | the PRD draft; the FRD runs, which get it with the PRD |

  A PRD may be thin: Current State is largely generated, non-goals and open
  questions are one-liners, Terminology is a table. The effortful sections are
  Goals and Constraints.
- **FR-1.11 FRD template.** Nine sections. **Amended with declaration v6**
  (DEC-0021, 2026-11-16; prd-frd-journey.md §6): one FRD for each PRD, so
  Feature Summary and Goals Claimed are fields of each `FEAT-[PREFIX]-NN`
  item in a Features section, the Parent PRD link names the PRD only, and
  each requirement and feature NFR names its feature. A feature NFR's id
  inherits from the PRD: `NFR-[PREFIX]-xxx.y`, where `xxx` is the PRD NFR it
  tightens (or `000` for a new one), so a PRD id and an FRD id never collide.
  Meridian assigns every item id. The table below is the current declaration
  (v6), which a test keeps in step. The core is indeed Functional
  Requirements with their Acceptance Criteria — those are what a TDD
  realizes and what a work order cites — but the other sections do work no
  other document can do. The **Part** column binds to FR-1.3: *structured* is
  schema-validated and the only thing gates read; *narrative* is for humans
  and for model grounding.

  | Section | What goes in it | Part | Consumed by |
  |---|---|---|---|
  | Features | `FEAT-[PREFIX]-NN`, one capability each, with its name, summary, the PRD goals it claims and the PRD passages it is derived from; the **FRD test** (FR-1.14a): own acceptance criteria and own TDD | structured | FR-1.14c's coverage lint — the claim must be recorded, not inferred; every requirement and NFR names its feature |
  | Parent PRD link | the PRD this FRD was extracted from — filled by Meridian from the extraction (FR-1.14), never drafted by the agent | structured | provenance (FR-1.14); staleness on PRD amendment (FR-1.14f) |
  | User Stories | few, motivational: role, outcome, and the *so that* | narrative | humans judging whether the REQs are the right ones; agents resolving ambiguity |
  | Functional Requirements | `REQ-[PREFIX]-NNN`, one behaviour each, naming its feature | structured | the TDD REALIZES them; delta entries cite them in `driven_by` |
  | Acceptance Criteria | `AC-[PREFIX]-NNN.N`, each in a declared shape (FR-1.3b) and belonging to a REQ | structured | work orders cite them by id (FR-4.1a); the PR gate verifies them |
  | Feature-specific NFRs | `NFR-[PREFIX]-NNN.N`; only feature-specific ones or tightenings, PRD NFRs referenced by id and never restated (FR-1.12) | structured | TDD NFR conformance |
  | Dependencies & Affected Components | `#mentions` resolving to entities | structured | cross-project conflict detection — two in-flight features touching one service |
  | Out of Scope | what these features deliberately leave out, and where it goes instead | structured | stops duplicated design across features and siblings |
  | Decisions | as in the PRD | context | as in the PRD |
  | Open Questions | tagged as in the PRD | gate | an open ARCH-DETERMINING question blocks TDD design |

  Terminology is **not** an FRD section: one name per concept belongs in the
  PRD (FR-1.10). A genuinely feature-local term is a signal the feature is
  carrying product-level vocabulary and the PRD should absorb it.
- **FR-1.11a** TDD template sections: Design Summary (with REALIZES
  links to the REQ-IDs it realizes); **Current Architecture — composition**
  (the existing entities this design builds on, as `#mentions` citing ACTUAL
  facts as-of a stated date; every mention must resolve — compose documented
  architecture, never invent it); New & Changed Components (new entities are
  declared here and become PROPOSED entities at ratification); Contracts
  (APIs, events, schemas — each mirrored by delta entries); Design Decisions
  ({id, choice, alternatives with why-rejected, rationale} — recorded to
  Binnacle per FR-2.6); NFR Conformance (how each applicable PRD NFR and
  Binnacle policy is met); Risks; Open Questions (classed); Architecture
  Delta as the structured part (§3.3).
- **FR-1.12** NFR placement — there is **no separate NFRD document type**.
  Product-wide NFRs live in the PRD; an FRD states only feature-specific NFRs
  or tightenings, referencing PRD NFRs by ID, never restating them. Standing
  org-wide quality policy ("every service exposes health metrics") is not a
  per-product requirement at all: it is recorded and promoted in **Binnacle**
  (policy is in its charter) and surfaces at validation like any other
  promoted decision.
- **FR-1.14 Features are extracted, not authored.** An FRD MUST NOT be
  creatable from a blank template. **Amended by
  [DEC-0021](decisions/DEC-0021-one-frd-per-prd.md) (2026-11-16):** each PRD
  has exactly one FRD, created by extraction from the ratified PRD. The agent
  proposes a decomposition of the PRD into features — items of that FRD, each
  carrying the PRD passages that justify it and the goals it claims — and a
  human accepts, rejects, splits, merges or renames them. The human's gate is
  on the **decomposition**, not on prose. (As first recorded, each feature
  node instantiated its own FRD, which made a mixed FRD impossible by
  construction; with one FRD, a feature item that mixes two capabilities is
  caught by DEC-0014's split rule and by review.) (8090's Feature Extraction,
  `docs/software_factory_analysis.md` §1.3.)
- **FR-1.14a** The feature test, applied by extraction and by the lint in FR-1.13:
  a feature is a capability with **its own acceptance criteria and its own
  TDD** (with DEC-0021, the TDD part is judged at the TDD stage, when the
  architecture is known). Specificity is not the test — it is a slider and settles
  nothing. Extraction then sets each feature's boundary with two rules
  ([DEC-0014](decisions/DEC-0014-feature-split-and-merge-rules.md), from
  8090's requirements writing guide): **split** when "each feature delivers
  value independently, or different roles own the work"; **merge** when "the
  requirements break without each other, complete one task together, or fit
  naturally into one sentence". The rules are in the extraction prompt.
- **FR-1.14b** Every structural change to the feature set (create, split,
  merge, rename, reorder) MUST be human-confirmed and MUST record how identity
  was disposed: a split names which child keeps the original node id and how
  the parent's ACs and REQs are divided; a merge names the surviving id. A
  feature's id MUST survive restructuring wherever one survivor can be
  named, exactly as block ids do under FR-1.4 — otherwise a split orphans the
  TDD and the ACs that referenced it.
- **FR-1.14d Extraction inputs.** The **material** being decomposed is one
  **ratified** PRD revision — its goals and success metrics, non-goals *with
  their NEVER / NOT-YET tags* (the tags have opposite consequences for where a seam
  belongs, FR-1.10), constraints and assumptions, grouping and sequencing,
  personas and terminology.
  Everything else is **grounding**, each optional and gap-aware exactly as
  FR-2.1 requires:
  - **Sextant's ACTUAL architecture**, at entity level — so a proposed feature
    boundary respects the seams the system actually has. Absent, extraction
    MUST report that it decomposed without knowledge of the current system.
  - **Binnacle's current decisions and policy** — so boundaries respect
    standing rules, and so standing policy is never proposed *as* a feature
    (FR-1.12 puts org-wide quality policy in Binnacle, not in a document).
  - **The artifacts the PRD was drafted from** (notes, transcripts, mocks) —
    the PRD is a compression of them, and a co-shipping or grouping constraint
    stated in a transcript is often lost in the narrative.
  - **Binnacle's node store**, from the fast follow — existing features and
    entities across projects, for collision detection.
- **FR-1.14e Altitude discipline.** Extraction MUST NOT read raw code or file
  paths. Its view of the system is Sextant's architecture model, because the
  altitude of the input determines the altitude of the output: fed file paths,
  extraction proposes file-shaped features, and FR-3.7 forbids an FRD that
  references code. 8090 indexes the codebase as a flat artifact pool; Meridian
  deliberately substitutes a structured model for it.
- **FR-1.14f Extraction runs against a ratified revision**, and `derived_from`
  pins that revision's block ids. Extracting from a draft would anchor durable
  feature ids to moving text, invalidating provenance on every save. A later
  PRD amendment MUST raise advisory review items on the affected features
  (the `parent_changed` review, prd-frd-journey.md §7)
  rather than silently invalidating their provenance — the FR-5.3 stale-fact
  pattern, applied one layer up.
- **FR-1.14c** FRD→PRD provenance MUST be durable, so two lints become
  possible and are required (FR-1.13): every feature names the PRD
  passages it derives from, and **every PRD goal is claimed by at least one
  feature** — the symmetric partner, one layer up, of FR-4.1b's AC
  coverage and FR-4.1c's delta coverage. An unclaimed goal fails feature
  extraction as a decomposition gap. The claimable unit is the **goal**, not a
  numbered requirement: `REQ-[PREFIX]-NNN` ids are minted in the FRD
  (FR-1.11), so a PRD states outcomes the features must deliver and never
  requirements of its own.
- **FR-1.13** Further deterministic lints, each over the structured part:
  - every REQ has at least one AC, and every AC names a declared shape,
    carries all of that shape's fields (FR-1.3b) and belongs to a REQ;
  - every feature satisfies FR-1.14a — at least one requirement with an AC,
    and a TDD realizes it before its work orders are planned; every
    requirement names its feature;
  - **goal coverage, both directions**: every PRD goal is claimed by at least
    one feature (FR-1.14c), and every feature claims at least one goal
    — a feature claiming nothing is either a goal the PRD failed to state or a
    feature that should not exist;
  - every PRD goal carries a measurable success condition, every non-goal
    carries a NEVER/NOT-YET tag, every NFR states a measurable target, and
    every open question carries a class;
  - every `#mention` in a Dependencies & Affected Components section is
    syntactically resolvable (resolution itself needs the node store, FR-5.7);
  - PRDs and FRDs contain no code references (FR-3.7). This one is **not** a
    deterministic lint yet: a path inside a statement is prose, which FR-1.3a
    forbids a check from parsing. Until a structured form of it exists, it is
    judged by model review under the lane rubric (FR-1.17).

- **FR-1.15 No unvalidated agent output.** An agent proposal MUST NOT be
  persisted or surfaced to a human before passing every deterministic check
  that applies to it. Generation is constrained at the boundary (structured
  output against the schema, so a malformed proposal is rejected before it is
  written), and proposals are validated and repaired inside the operation that
  produced them — at most three attempts, after which the failure is surfaced
  with its reason rather than the proposal. A human seeing "the agent's
  suggestion violates the agent's own lint" is a harness defect, not an
  accepted cost (DEC-0008).
- **FR-1.16 One declaration for the document model.** Document types, their
  sections and roles, id patterns, allowed parent relationships, criterion
  shapes, the kinds and severities of findings (FR-1.6) and each type's lane
  (FR-1.17) MUST be declared in **one** artifact, from which the templates
  (FR-1.9–1.11a), the deterministic lints (FR-1.13) and the **agent
  instructions** are generated. The linter and the agent therefore cannot
  disagree about format: they read one source. Prose restating a declared rule
  is a defect — every contradiction found in this document so far existed
  because one rule had two homes. The declaration is **versioned**: every
  revision records the version it was written against, a ratified document is
  never re-checked against a later version, and a draft is checked against the
  latest at its next revision
  ([document-model-declaration.md](components/document-model-declaration.md)).
- **FR-1.17 Lane discipline.** Each drafting assistant works at its own
  document's level and MUST NOT write or ask about what belongs to another.
  The PRD assistant states the problem, the outcomes and the limits; it MUST
  NOT write individual requirements or acceptance criteria (the FRD's) or ask
  how the product is built (the TDD's). The FRD assistant states one
  feature's behaviours and how each is verified; it MUST NOT restate
  product-wide context (the PRD's) or ask how the feature is built. An
  ARCH-DETERMINING open question (FR-1.10) is a product question whose answer
  shapes the architecture, and is inside the PRD's lane. Lanes are declared
  per document type (FR-1.16). FR-1.14e is the same rule for extraction.

### 3.2 Grounding and validation

- **FR-2.1** The three grounding sources are each optional; absence MUST
  degrade gracefully. Validation output MUST be gap-aware: state what could
  not be checked and why, rather than omitting or synthesizing around it.
- **FR-2.2** PRD/FRD gate: LLM review (issues classified Ambiguous / Conflict /
  Missing, orthogonal to severity) + human ratification.
- **FR-2.2a** Before an FRD is ratified, its review SHOULD show the owner at most
  five concrete cases where clear text gives a result that can surprise. Each one
  gates ratification until the owner confirms it (it becomes an acceptance
  criterion), changes the rule, or rejects it (MERIDIAN-295).
- **FR-2.3** TDD gate: LLM validation against Binnacle — current facts
  and promoted decisions — and ACTUAL architecture, AND human ratification.
  TDDs drive tickets and code; they are never ratified by model output
  alone.
- **FR-2.4** Where authored claims conflict with observed facts, observed
  facts rank first for "what is"; conflicts MUST be surfaced, never silently
  resolved in either direction.
- **FR-2.5** Validation MUST additionally consult Binnacle's short-term tier
  and present pending decisions as explicitly provisional context.
- **FR-2.6** Decisions arising during authoring and gates MUST be recorded to
  Binnacle (short-term) with evidence refs (tradewind session, document,
  block).
- **FR-2.7** TDD ratification MUST sweep the session's recorded
  decisions and prompt for promotion, so decisions do not rot in short-term.

### 3.3 The architecture delta (load-bearing contract)

- **FR-3.1** Every TDD MUST emit its architecture delta as structured
  facts in Binnacle's governed vocabulary. The prose is for humans; gates and
  diffs operate on the delta only.
- **FR-3.2** The delta vocabulary MUST be seeded from Sextant's export schema,
  so TDD intent and Sextant observation are directly comparable.
- **FR-3.2a** Diffing requires shared identity: Sextant-derived entities MUST
  keep stable identities across re-derivations (otherwise every re-derivation
  reads as remove+add and diffs are noise), and delta subjects MUST resolve
  into the same identity space via Binnacle's resolver.
- **FR-3.3** Each delta entry carries: a stable id (`DELTA-[PREFIX]-NNN`);
  an op (`add | change | remove`); a kind from the delta-kind registry; a
  subject (a `#mention` resolving to a graph entity, or a new entity
  declared in this TDD); `from`/`to` attribute values where applicable;
  `driven_by` (one or more REQ-/NFR- ids — mandatory); and its verification
  tag (FR-3.5). Starter kind set, pending OQ-3 confirmation: `component`,
  `endpoint` (inbound surface), `dependency` (outbound call),
  `data-contract` (schema/payload crossing a boundary), `boundary-property`
  (config, consistency, visibility attributes).
- **FR-3.4** Every work order MUST carry its delta slice.
- **FR-3.5** A delta entry's verification tag — observable
  (Sextant-checkable) or review-only — is **derived, not chosen**: a
  (kind × attribute) coverage map maintained alongside Sextant's COVERAGE.md
  decides the default. Authors MAY downgrade an entry to review-only with a
  stated reason; they may never upgrade to observable. Review-only entries
  route to a human checklist at the PR gate and MUST NOT be reported as
  machine-verified.
- **FR-3.6** PR-time gate: Sextant re-derives the module's model; the gate
  diffs facts against the ticket's slice, answering two questions — (a) did
  the change alter architecture facts outside its slice (scope flag), and
  (b) does the realized slice match its spec (divergence flag). An empty diff
  passes silently; review attention follows change. The PR gate comprises
  three independent verification layers — AC verification (FR-4.1a), the
  delta-slice diff (this requirement), and the mechanical green check — and a
  pass in one is never reported as a pass in another.
- **FR-3.6a** Diff outcomes are enumerable, recorded per entry: **verified**
  (observed change matches its slice entry), **divergence** (observed differs
  from spec), **incomplete** (in slice, not observed — legitimate when the
  work order only *advances* the entry), and **out-of-scope** (an observed
  architecture change matching no slice entry). On completion, verified
  entries transition their Binnacle facts toward ACTUAL once the post-merge
  Sextant derivation confirms them.
- **FR-3.7** Code references are level-dependent and entity-first. PRDs and
  FRDs MUST NOT reference code — a requirement naming a file is design
  leaking upward (FR-1.13). TDDs reference architecture entities
  only, via `#mentions` resolving to graph entities; where those entities
  live in code today is answered at read time from Sextant's current model,
  never by a path stored in the document. Work orders bind to entities, delta
  slices, and AC refs; file hints ("likely touches…") are permitted as
  explicitly advisory, never contract. Escape hatch: an artifact Sextant does
  not model (config, schema files, COVERAGE.md gaps) MAY be referenced by a
  commit-pinned repo permalink — never a bare path — flagged
  unverified-by-Sextant and never counted as machine-checked.

### 3.4 Hand-off and feedback

- **FR-4.1** Work orders become tickets (GitHub Issues, Jira, Plane) carrying
  stable back-links: Meridian document id and Binnacle node refs. Ticket bodies are
  a convenience, never the context of record. Meridian MUST NOT implement issue
  management itself.
- **FR-4.1d** Tracker integration goes through a narrow **`IssueTracker` port**
  — create, link back, read status, comment — configurable per project. An MCP
  server is one adapter behind that port, never the port itself: MCP is
  model-facing, carries no webhooks or subscriptions (so status flow-back under
  FR-4.3 needs polling or native hooks regardless), gives no idempotency
  affordance (so the work-order→ticket-id mapping is stored Meridian-side with
  a dedupe key and reconciled on retry), and is loosely typed by design.
  Native adapters are preferred where ticket-state integrity matters.
- **FR-4.1a** Work orders reference acceptance criteria **by ID, never by
  copy** — an FRD amendment must not leave stale AC text in flight. Each
  referenced AC is declared **completes** or **advances** (the mapping is
  many-to-many and often partial) and carries a **verification mode**: unit,
  integration, e2e, or manual. `manual` routes to the human review checklist
  exactly as review-only delta claims do (FR-3.5). The executing workflow
  MUST refuse completion while any AC claimed *completes* lacks a named test
  (part of Meridian's verdict, DEC-0026; a work order's criteria come
  through its `proof` scenarios).
- **FR-4.1b** Plan-generation coverage lint (deterministic): every AC of the
  realized FRDs is claimed by at least one work order, and every work order
  claims at least one AC or is declared enabling-only (refactor,
  infrastructure). An unclaimed AC fails plan generation as a planning gap.
- **FR-4.1c** Delta coverage lint, symmetric with FR-4.1b: every delta entry
  of the TDD is claimed (completes or advances) by at least one work
  order; an unclaimed entry fails plan generation.
- **FR-4.2** Implementing agents take their context from Meridian's record,
  not from ticket prose. Meridian's own coding agent gets it in its brief
  (DEC-0026); an agent outside Meridian pulls it through **Meridian's MCP
  surface** via the back-links. With Binnacle embedded
  (DEC-0004) there is one surface over both modules rather than one per
  component.
- **FR-4.3** Meridian tracks which delta slices are realized. With DEC-0026,
  Meridian is the source of the status and writes it to the ticket (pull
  request link, close on merge).
- **FR-4.4** Meridian supervises code work through its development stage
  ([DEC-0026](decisions/DEC-0026-meridian-runs-the-development-stage.md), which
  supersedes DEC-0002): a coding agent per work order, a review before the
  pull request, a pull-request review with fix or dispute, a verdict computed
  by code, and the owner's merge.

### 3.5 Ingestion into Binnacle

- **FR-5.1** Ratified PRDs, FRDs, and TDDs ingest into Binnacle's node
  store through its batch contract, document together with structured facts;
  the single ratification covers both — no second extraction-curation review
  (Binnacle's fused-gate rule).
- **FR-5.2** Sextant architecture docs ingest as observed (ACTUAL) facts,
  superseding their own prior versions under Binnacle's supersession model.
- **FR-5.3** TDDs carry REALIZES links to requirement IDs, resolved to
  Binnacle nodes at ingestion; a PRD amendment MUST raise advisory review
  items on dependent TDDs (Binnacle's stale-fact machinery).
- **FR-5.4** Intent and observation MUST be distinguishable in Binnacle
  queries (proposed / committed / actual), so validation never conflates
  aspiration with reality.
- **FR-5.5** Meridian MUST append every ratification to an **ingestion
  outbox** from the first release, whether or not the ingestion drain is
  mounted ([DEC-0005](decisions/DEC-0005-mvp-without-portolan-outbox.md)).
  With no drainer the outbox accumulates and is drained when the `FLEET-0001`
  Binnacle widening lands, so a deferred graph is a backlog rather than lost
  information.
- **FR-5.6** Backfilled ingestion MUST assert facts at the document's
  **ratification timestamp**, never at ingestion time. Otherwise the whole
  pre-ingestion period collapses to one assertion date and every as-of query
  over it is wrong.
- **FR-5.7** An unresolved `#mention` MUST be stored as a structured record —
  surface form, block id, document, author, timestamp — never as prose alone,
  so resolution after the fact has the context the author had. Binnacle's node
  store treats unresolved mentions as first class; this supplies what it needs.
- **FR-5.8** Conventions MUST be stated once and implemented once, in Binnacle
  (`FLEET-0001`'s one store): **one embedding model and dimension** (Binnacle
  templates `embedding_dim` into its migration, so this is a config choice
  there; the choice is driven by the corpus's language requirements, not by
  Binnacle's current default), and **one as-of contract** defining what "valid
  at T" means for a fact, a decision, and a superseded thing. Node ids are
  native — `FLEET-0001` deleted the correspondence table DEC-0003's split
  custody required — so there is no second id space for Meridian to write into.

### 3.6 Authoring platform

- **FR-6.1** Collaborative block-based editing: real-time multi-user, with
  agents as first-class participants via the API.
- **FR-6.2** Agent edits are proposed as reviewable suggestions, accepted or
  rejected by humans — never silent direct writes to a document under review.
- **FR-6.3** Mermaid diagrams (source editing + live preview) and
  image/attachment upload are supported block types.
- **FR-6.4** The MVP authoring platform is a **minimal surface for authoring
  by direction** in `meridian-web`
  ([DEC-0010](decisions/DEC-0010-web-review-surface-and-db-stored-documents.md),
  widened by
  [DEC-0011](decisions/DEC-0011-authoring-by-direction-in-the-browser.md)).
  Its actions are: list documents, render one, start a PRD from a title and a
  two-part brief (the problem, then the intended solution), comment on a block
  (FR-1.5), ask for a revision, show a proposed revision as a diff, accept or
  reject it, close a finding with a reason
  (FR-1.6), ratify, accept or reject a proposed feature set (FR-1.14), and ask
  for an FRD draft from a confirmed feature. The operator types briefs,
  comments and reasons; the operator never types document text, and every
  proposal is written by one of Meridian's own agents under FR-1.15 and FR-6.2.
  It is an adapter over the same application layer as the router (DEC-0009
  rule 2 binds it), and not an editor — the block editor with FR-6.1 stays
  behind the OQ-1 spike. Accepting a proposed revision makes it the current
  draft; **ratifying** the current draft is a separate act, and it is the
  FR-1.7 act: it records the actor and content hash exactly as FR-1.7/1.8
  require.

---

## 4. Non-functional requirements

- **NFR-1** Backend is Python; the UI is a separate TypeScript toolchain. The
  collaborative-editing approach is decided by a spike (OQ-1) before any
  collaboration code is written; if the Yjs path wins, the server side targets
  pycrdt, with one contained Node sidecar as fallback — never a second
  backend. **A running Node presentation tier is in the MVP**
  ([DEC-0009](decisions/DEC-0009-node-tier-in-mvp.md)) and is not that second
  backend: it carries no application logic and no data access, and it cannot
  attest identity. A Node tier that acquired any of the three would be.
- **NFR-2** Editor stack: BlockNote (MPL 2.0) + Mantine. No AGPL dependencies
  in the product (Docmost evaluated and rejected: AGPL, EE-gated API, untyped
  page model).
- **NFR-2a** Meridian builds the UI, including the read-and-manage views over
  both embedded modules ([DEC-0006](decisions/DEC-0006-ui-ownership.md)).
  Module-owned UIs — runnable standalone or embedded — remain a later option,
  and when one is built it MUST be a React component library with no app shell,
  no second design system, injected data access, and no self-constructed
  `Actor` (NFR-7 and DEC-0004 rule 6 own attestation).
- **NFR-3** Every LLM and agent call goes through Tradewind; cost MUST be
  attributable per document and per gate.
- **NFR-4** Gates are mechanical-first (Waypoint's hierarchy): deterministic
  lint, then recorded checks, then human decision; an agent's opinion is never
  the deciding input.
- **NFR-5** Fixed pipeline first: the two streams are built as a fixed graph.
  A generalized workflow engine is deferred until at least two genuinely
  different pipelines exist; when generalized, borrow Waypoint's definition
  format (its NFR-4.5 names the engine replaceable and definitions durable).
- **NFR-6** Local-first, single-operator initially; multi-user/hosted
  operation is preserved as seams (identity on ratification records, API-only
  writes), not built. The seams are normative, not aspirational: every write
  goes through the API (never direct file or database edits), every mutation
  record carries identity, and no design may assume a single writer —
  documents stay addressable and mutable at block granularity, so the OQ-1
  spike can be deferred without cost.
- **NFR-7** Real identity is on the MVP's critical path, not deferred.
  "Manageable through Meridian" means Meridian carries the embedded module's
  authority semantics — Binnacle refuses non-human actors on promotion, and
  its node store's curation gate likewise requires a human — so Meridian MUST
  authenticate the operator and
  construct the attesting `Actor` in exactly one place (DEC-0004 rule 6).
  Transport trust is a Tailscale-restricted network first; SSO later, and not
  Google (the operator works from China). The Node tier (DEC-0009) MAY own the
  login flow, and `meridian-api` is bound to local-only connections so that
  tier is the sole ingress. Two properties are nonetheless required:
  `meridian-api` MUST derive an actor's **kind** from its credential's
  provenance rather than from anything the caller asserts, and agent traffic
  MUST carry its own credential rather than a human's. An architecture test
  asserts that a request on the agent path cannot produce a human `Actor`.

## 5. Out of scope / deferred (decisions, not gaps)

- Generalized workflow engine (NFR-5).
- **Graph grounding and ingestion in the MVP** — deferred to a fast follow
  behind the FR-5.5 outbox (DEC-0005). The fast follow is the `FLEET-0001`
  Binnacle widening, deliberately thin: document/section nodes, gated entity
  extraction, the four relationship types, basic hybrid search.
- **Collaborative real-time editing (FR-6.1) in the MVP** — authoring through
  the API first, with documents DB-stored from the first step and reviewed in
  the FR-6.4 views
  ([DEC-0010](decisions/DEC-0010-web-review-surface-and-db-stored-documents.md));
  capacity preserved by NFR-6's seams, and the OQ-1 spike runs before any
  collaboration code.
- A Meridian CLI — un-deferred 2026-11-06
  ([DEC-0008](decisions/DEC-0008-bootstrap-and-cli.md)) as the MVP surface;
  **re-deferred 2026-11-09**
  ([DEC-0010](decisions/DEC-0010-web-review-surface-and-db-stored-documents.md)):
  the MVP surface is `meridian-web`'s views (FR-6.4). Existing
  operational subcommands (`meridian decisions lint`) remain; what is deferred
  is the CLI as a pipeline surface.
- Conversational decision capture — Binnacle's domain.
- Meridian absorbing execution supervision — trigger recorded in
  [DEC-0002](decisions/DEC-0002-meridian-waypoint-division.md).
- Multi-tenancy.

## 6. Open questions

- **OQ-1** Collaborative editing approach — needs a proper spike before any
  commitment. Fixed: **BlockNote** as the editor. Probable: **Yjs**. To
  investigate first: (a) the **Google Docs approach** — operational
  transformation with a central authoritative server — and (b) the **Docmost
  approach** — Yjs CRDT synchronized through Hocuspocus, valuable as an open
  production codebase whose persistence model (Tiptap JSON + ydoc binary +
  plain text, compaction, reconnect) is readable end to end. Constraint to
  weigh: BlockNote's built-in collaboration is Yjs-native, so choosing OT
  means building the sync integration custom. Deliverable: a recorded
  decision (Binnacle-shaped) plus a working two-user + one-agent prototype on
  the chosen path; pycrdt evaluation belongs to the Yjs branch of the spike.
- **OQ-2** ~~Ticket target order~~ — **resolved 2026-11-06**: GitHub Issues
  first, as a native adapter behind FR-4.1d's port; Jira and Plane follow as
  further adapters, MCP-backed where no native client is warranted.
- **OQ-3** Delta schema detail — confirm and refine the FR-3.3 starter kind
  set and the FR-3.5 coverage map against Sextant's export schema and
  COVERAGE.md. Progress 2026-09-03: proposed Sextant-side requirements drafted
  (`sextant/docs/meridian-integration.md`, FR-21–24). Naming input from
  Sextant's glossary: the structural kind is **`module`/`service`**, not
  `component` (a component is an enrichment judgement there) — adopt at
  resolution.
- **OQ-4** Portolan FR-11 re-scope (conversational formalization vs Binnacle
  ownership) — an amendment owned by the Portolan repo, raised by
  [DEC-0001](decisions/DEC-0001-binnacle-portolan-separation.md).

## 7. References

- [docs/software_factory_analysis.md](software_factory_analysis.md) — 8090 analysis; borrow list §6, two-stream model §5.
- [docs/open_source_collaborative_markdown_editor_design.md](open_source_collaborative_markdown_editor_design.md) — block identity and comments design; superseded in part by NFR-2 (BlockNote supplies block ids natively; mdid codec survives at the ratification boundary only).
- Sibling docs: `portolan/docs/`, `binnacle/docs/`, `sextant/docs/` (esp. COVERAGE.md), `waypoint/docs/`, `tradewind/docs/`.
