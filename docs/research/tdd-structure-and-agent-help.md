# Research: TDD structure and agent help

**Status: research, for the owner (2026-11-17).** This file answers two
questions from the owner: "what the structure of a TDD (technical design
document) needs to be, and what help a user needs from an agent when creating
the TDD." It informs the design of the TDD stage. It decides nothing. The
rulings in REQUIREMENTS, ARCHITECTURE and DEC-0007, DEC-0013, DEC-0016,
DEC-0019, DEC-0020 and DEC-0021 stand. §5 names the places where outside
evidence shows a real cost in one of them.

**How to read the claims.** **Fact** means a source says it; the URL or the
repository path follows. **Inference** means this research concludes it. Names
marked *(proposal)* are new names that this file suggests; the owner decides.

## 1. Summary

- **High-level TDD** (one for each PRD and FRD pair; DEC-0021 direction),
  recommended sections: Design Summary (REALIZES) · Current Architecture —
  composition · New & Changed Components (the component cut, with the data each
  component owns) · Key Flows *(proposal)* · Contracts · Design Decisions · NFR
  Conformance · Rollout & Migration *(proposal)* · Risks · Open Questions ·
  Architecture Delta (structured part).
- **Low-level TDD** (one for each component that the high-level TDD names),
  recommended sections: Design Summary (REALIZES) · Parent TDD link
  *(proposal, system-filled: the parent's decisions and contracts for this
  component)* · Internal Structure *(proposal)* · Contracts (detail) · Data Model
  *(proposal)* · Error Handling *(proposal)* · Design Decisions (local) · NFR
  Conformance (allocated) · Risks · Open Questions · Architecture Delta (entries
  of this component).
- Every FR-1.11a section has a place. The real gaps are runtime flows, rollout
  and migration, a component's data model, and its error handling. Goals,
  glossary, quality goals, alternatives and the test level are covered
  elsewhere in Meridian.
- **Top agent-help acts:** (1) a two-step draft: first the component cut and
  the load-bearing decisions, then the details; (2) options with trade-offs for
  one design decision; (3) the architecture delta generated from the prose,
  with program checks; (4) program checks for REQ realization and NFR
  conformance, with a review that judges them; (5) a review against Binnacle
  and Sextant that reports what it could not check; (6) a decision sweep at
  Ratify, with the agent drafting each decision record.
- In the MVP, most grounding is absent. Every act still runs, and it raises a
  gap finding. The largest cost: on a product that already exists, the agent
  designs without knowing the current system (§5.2).

## 2. Sources read

| Source | URL | What it contributed |
|---|---|---|
| Malte Ubl, "Design Docs at Google" | https://www.industrialempathy.com/posts/design-docs-at-google/ | Section list (context and scope, goals and non-goals, design, system-context diagram, APIs, data storage, alternatives, cross-cutting concerns); what not to include; trade-offs as the core |
| arc42 template | https://docs.arc42.org/home/ | The 12 sections |
| arc42 section 5, Building Block View | https://docs.arc42.org/section-5/ | Levels (level 1 whole system, level 2 zoom); black-box template with "Fulfilled requirements" |
| C4 model | https://c4model.com/ · https://c4model.com/diagrams/container · https://c4model.com/diagrams/component | Container diagram recommended for all teams; component diagram only when it adds value |
| ISO/IEC/IEEE 42010:2022, publisher preview (table of contents) | https://assets.vde-verlag.de/iec-normen/preview-pdf/info_isoiecieee42010%7Bed2.0%7Den.pdf | Clause 6: stakeholders, concerns, viewpoints, views, correspondences, decisions and rationale |
| Rust RFC template | https://github.com/rust-lang/rfcs/blob/master/0000-template.md | Guide-level vs reference-level explanation; drawbacks; rationale and alternatives; unresolved questions split by when they are resolved |
| Kubernetes KEP template | https://github.com/kubernetes/enhancements/blob/master/keps/NNNN-kep-template/README.md | Goals/non-goals; Proposal vs Design Details; risks incl. security; test plan; rollout, upgrade, rollback; monitoring; failure modes |
| Python PEP 1 | https://peps.python.org/pep-0001/ (read from https://github.com/python/peps/blob/main/peps/pep-0001.rst) | Specification, rationale, backwards compatibility, security implications, rejected ideas, open issues |
| Michael Nygard, "Documenting Architecture Decisions" | https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions | ADR shape (context, decision, status, consequences); small documents; supersede, do not delete |
| MADR template | https://github.com/adr/madr/blob/main/template/adr-template.md | Decision drivers, considered options, pros and cons, consequences, confirmation |
| GitHub Spec Kit | https://github.com/github/spec-kit/blob/main/templates/plan-template.md · .../templates/commands/plan.md · .../commands/clarify.md · .../commands/analyze.md · .../commands/tasks.md · .../commands/checklist.md · https://github.com/github/spec-kit/blob/main/spec-driven.md | Plan template and phases; `[NEEDS CLARIFICATION]`; constitution gate; research.md (decision, rationale, alternatives); data-model.md, contracts/; coverage and consistency analysis |
| Kiro specs | https://kiro.dev/docs/specs/ · https://kiro.dev/docs/specs/feature-specs/ · https://kiro.dev/docs/specs/feature-specs/requirements-first/ · https://kiro.dev/docs/specs/best-practices/ | design.md contents; confirm requirements before design; "the design meets all requirements"; Analyze Requirements; Sync Files |
| BMAD Method, architecture skill | https://github.com/bmad-code-org/BMAD-METHOD/blob/main/skills/method/bmad-architecture/SKILL.md · .../assets/spine-template.md · .../references/reviewer-gate.md · https://github.com/bmad-code-org/BMAD-METHOD/blob/main/docs/plan/design-ux-and-architecture.md | The "spine" and its one test; altitude and inherited invariants; options shown before a load-bearing call; reviewer gate; common mistakes |
| Claude Code best practices | https://code.claude.com/docs/en/best-practices | Interview to a spec; review against the spec by a fresh reviewer; "a reviewer … will always find something" |

**Sources that failed or were skipped:**

- iso-architecture.org (the 42010 conceptual model page): connection refused.
  The publisher preview gave the clause list only, not the normative text.
- IEEE 1016 (software design descriptions): no first-party public outline was
  found. The only full copy found was a university mirror of the paid standard.
  It was not used.
- Uber RFC template: no first-party public template was found. Skipped.
- Kiro does not publish the section headings of design.md. The topic list on
  the Requirements-First page is used instead.

## 3. Structure findings

### 3.1 What the sources agree on

**Fact.** Design documents put the trade-offs first. Google: the design doc is
"the place to write down the trade-offs"; an "implementation manual" without
alternatives "adds little value"
(https://www.industrialempathy.com/posts/design-docs-at-google/). Rust asks
"Why is this design the best in the space of possible designs?"
(rust-lang/rfcs 0000-template.md). PEP 1 requires a Rationale and Rejected
Ideas (https://peps.python.org/pep-0001/). 42010 clause 6.10 is "Recording of
architecture decisions and rationale" (publisher preview).

**Fact.** Every source separates two altitudes:

| Source | Upper altitude | Lower altitude |
|---|---|---|
| Rust RFC | Guide-level explanation | Reference-level explanation |
| KEP | Proposal ("should not include things like API designs or implementation") | Design Details ("the real nitty-gritty") |
| arc42 §5 | Level 1, "white box description of the overall system" | Level 2, "zooms into some building blocks of level 1" |
| C4 | Container diagram, "recommended for all software development teams" | Component diagram, "only create component diagrams if you feel they add value" |
| BMAD | Initiative spine "keeps features" | Epic spine "keeps stories"; it inherits the parent's decisions "binding, read-only" |

**Inference.** DEC-0021's direction, one high-level TDD and one low-level TDD
for each component, matches this split. The BMAD test gives the rule for which
level a decision goes in. **Fact:** "If two units one level down built this
independently, could they choose incompatibly? Fix it here only when the
answer is yes, and the call is non-obvious, and it's a real trade-off"
(BMAD SKILL.md). Example: "the search service and the alert service both
read saved searches; who owns the table?" goes in the high-level TDD. "Which
index the search service uses" goes in the search service's low-level TDD.

**Fact.** The sources say what does not go in. Google: do not "copy-paste
formal interface or data definitions"; code only for novel algorithms. Spec
Kit: the plan "should remain high-level and readable"; code samples and
detailed algorithms go to a separate file (spec-driven.md). Google: the
context section "isn't a requirements doc".

**Inference.** These match Meridian's lanes (FR-1.17). The TDD must not
restate requirements (the FRD's) or carry code (FR-3.7). The work order, not
the TDD, carries file hints.

### 3.2 Proposed lanes for the two TDD levels

A lane is declared for each document type (FR-1.16, FR-1.17;
document-model-declaration.md §2.3). These are proposals in that format.

| Level | Belongs | Does not belong (goes to) |
|---|---|---|
| High-level TDD | the component cut; the contracts between components; the decisions that two components could make incompatibly; how each NFR is allocated to components; the order of rollout | behaviours and acceptance criteria (FRD); outcomes and product limits (PRD); one component's internals (low-level TDD); per-ticket steps and file hints (work order); code paths (FR-3.7) |
| Low-level TDD | one component's internals: structure, data model, error handling, local decisions, the detail of its contracts | a decision that binds another component (high-level TDD); behaviours (FRD); per-ticket steps (work order); code paths (FR-3.7) |

### 3.3 Section by section: high-level TDD

| Section | Purpose and content | Not in it (lane) | Traces to | Basis |
|---|---|---|---|---|
| Design Summary | The approach in a few sentences. REALIZES links to every REQ of the FRD | the requirements' text (cite ids only) | REQ, FEAT | FR-1.11a; Google "overview"; arc42 §4 Solution Strategy |
| Current Architecture — composition | The existing entities the design builds on, as `#mentions` citing ACTUAL facts with an as-of date | anything not observed or documented (FR-1.11a: "never invent it") | FRD Dependencies & Affected Components | FR-1.11a; Google system-context diagram; C4 context and container |
| New & Changed Components | The component cut. For each component: its responsibility, the REQs it realizes, and the data it owns. Each one becomes a low-level TDD | the component's internals | REQ, FEAT | FR-1.11a; arc42 §5 level 1; C4 container; BMAD "who owns shared data" |
| Key Flows *(proposal)* | For each main user flow: which components act, in which order. A Mermaid sequence diagram (FR-6.3) | error handling inside one component | REQ, AC (the behavioural ACs a flow satisfies) | arc42 §6 Runtime View; Kiro "sequence diagrams showing interactions"; C4 dynamic diagram |
| Contracts | APIs, events and schemas between components, as sketches. Each mirrored by delta entries | full formal definitions (Google); internal interfaces | REQ; delta `driven_by` | FR-1.11a; Google APIs; Spec Kit contracts/ |
| Design Decisions | `{id, choice, alternatives with why-rejected, rationale}`. Only decisions that cross components | local choices (low-level TDD) | REQ, NFR, PRD constraints | FR-1.11a, FR-2.6; MADR; Nygard; 42010 §6.10 |
| NFR Conformance | For each applicable PRD NFR, FRD NFR and Binnacle policy: how it is met, and which component carries it | new targets (PRD or FRD) | NFR | FR-1.11a, FR-1.12; arc42 §10; Spec Kit Constitution Check |
| Rollout & Migration *(proposal)* | Where new components run; the order of change; data migration; compatibility while old and new run together; how to roll back | ticket steps (work order) | delta entries with op `change`/`remove` | KEP rollout/upgrade/rollback; PEP 1 Backwards Compatibility; arc42 §7; C4 deployment |
| Risks | What can go wrong across components, and the mitigation | product risk (PRD) | REQ, NFR | FR-1.11a; arc42 §11; KEP Risks and Mitigations; Rust Drawbacks |
| Open Questions | Classed (see §3.6) | product questions (PRD/FRD) | — | FR-1.11a; Rust Unresolved questions; PEP Open Issues |
| Architecture Delta | Structured part: `DELTA-…` entries (FR-3.3) | prose | REQ, NFR (`driven_by`, mandatory) | FR-1.11a, FR-3.1–3.5 |

### 3.4 Section by section: low-level TDD

| Section | Purpose and content | Not in it (lane) | Traces to | Basis |
|---|---|---|---|---|
| Design Summary | What this component does in this design. REALIZES links to the REQs the parent allocated to it | other components | REQ | FR-1.11a |
| Parent TDD link *(proposal, `populated_by: system`)* | The parent's decisions, contracts and delta entries that bind this component. Filled by Meridian, never drafted | restated decisions (cite ids only) | DELTA, decision ids | BMAD "Inherited Invariants … by their original ids — read-only"; Meridian's Parent PRD link pattern (v6.yaml) |
| Internal Structure *(proposal)* | The modules inside the component and their dependencies | other components' internals | REQ | arc42 §5 level 2; C4 component diagram (optional) |
| Contracts (detail) | The detail of the contracts this component provides or uses: fields, errors, versions | new cross-component contracts (high-level TDD) | parent contracts; DELTA | Google APIs; Spec Kit contracts/ |
| Data Model *(proposal)* | The data the component owns: entities, relations, constraints, state changes | data owned by another component | REQ, AC | Google Data storage; Spec Kit data-model.md; Kiro "data models" |
| Error Handling *(proposal)* | How the component fails and recovers; what it does when a dependency fails | product decisions about failure (FRD) | REQ, NFR | Kiro "error handling approach"; KEP "known failure modes" |
| Design Decisions | Local decisions, same item shape | a decision that binds another component | REQ, NFR | FR-1.11a |
| NFR Conformance | How the NFRs that the parent allocated to this component are met | — | NFR | FR-1.11a |
| Risks, Open Questions | As in the high-level TDD, for this component | — | — | FR-1.11a |
| Architecture Delta | The parent's entries for this component, by reference, and entries for changes inside it | entries of other components | REQ, NFR | FR-3.1; see Q4 |

### 3.5 FR-1.11a compared with the sources

**Where each FR-1.11a section goes:**

| FR-1.11a section | High-level | Low-level | Note |
|---|---|---|---|
| Design Summary (REALIZES) | yes | yes | LL realizes only the REQs allocated to its component |
| Current Architecture — composition | yes | only when the component exists today | LL reads it from the parent |
| New & Changed Components | yes | no | in LL, "Internal Structure" takes its place |
| Contracts | yes (between components) | yes (detail) | |
| Design Decisions | yes (cross-component) | yes (local) | the BMAD test decides the level |
| NFR Conformance | yes (allocation) | yes (how) | |
| Risks | yes | yes | |
| Open Questions (classed) | yes | yes | |
| Architecture Delta | yes | by reference, plus local entries | Q4 |

**What the sources include that FR-1.11a lacks:**

| Topic | Sources that include it | Verdict |
|---|---|---|
| Context and scope / motivation | Google, Rust, KEP, PEP, arc42 §1, §3 | **Covered elsewhere:** PRD Business Problem and Product Description; the FRD. The TDD cites them |
| Goals and non-goals | Google, KEP | **Covered elsewhere:** PRD Goals and Non-Goals, FRD Out of Scope. One small part is missing: a NOT-YET non-goal means "leave a seam" (FR-1.10). Inference: the Design Summary should name each NOT-YET seam it leaves, by PRD block. No new section |
| Constraints | arc42 §2, Spec Kit Technical Context | **Covered elsewhere:** PRD Constraints & Assumptions (FR-1.10 names the TDD as a consumer); Binnacle policy (FR-1.12) |
| Alternatives considered | Google, Rust, PEP, MADR | **Covered:** Design Decisions carry alternatives with why-rejected |
| Runtime flows / sequence diagrams | arc42 §6, Kiro, C4 dynamic | **Real gap.** Contracts say what crosses a boundary, not in which order. Proposal: Key Flows |
| Data model / storage | Google, Spec Kit, Kiro | **Real gap for the low-level TDD.** The delta kind `data-contract` covers only data that crosses a boundary (FR-3.3). For the high-level TDD, data ownership goes in New & Changed Components |
| Failure modes / error handling | Kiro, KEP | **Real gap for the low-level TDD.** Risks covers cross-component failure in the high-level TDD |
| Security and privacy | Google cross-cutting, PEP 1, KEP | **Covered elsewhere, with a review check needed.** A security target is a PRD NFR or a Binnacle policy, and NFR Conformance answers it. When neither exists and the design adds an exposed surface, the review raises a Missing finding that goes to the PRD |
| Observability | Google, KEP Monitoring | **Covered elsewhere:** Binnacle policy (FR-1.12's own example: "every service exposes health metrics") through NFR Conformance |
| Rollout, migration, backward compatibility | KEP, PEP 1 ("may be rejected outright" without it), Rust | **Real gap.** Proposal: Rollout & Migration (high-level). Empty for a new product |
| Deployment | arc42 §7, C4 deployment | **Real gap, small.** Fold into Rollout & Migration |
| Testing strategy | Kiro, KEP Test Plan, Spec Kit quickstart.md | **Covered elsewhere:** the test level of each AC is declared on the work order (FR-4.1a); each delta entry has a verification tag (FR-3.5) |
| Quality goals / scenarios | arc42 §1, §10 | **Covered:** NFRs (PRD, FRD) and NFR Conformance |
| Glossary | arc42 §12 | **Covered elsewhere:** PRD Terminology (FR-1.10) |
| Traceability | 42010 §6.9 correspondences; arc42 "fulfilled requirements" | **Covered:** REALIZES (FR-1.11a, FR-5.3) and `driven_by` (FR-3.3) |
| Prior art | Rust | **Covered elsewhere:** Binnacle `precedent()` (ARCHITECTURE §5.3) |

**Inference.** All four real gaps can be optional sections
(`required: false`). Google says a small change needs a "mini design doc" of
one to three pages. An optional section stays empty when it does not apply,
as PRD sections do (FR-1.10: "a PRD may be thin").

### 3.6 Open question classes in a TDD

**Fact.** Rust splits unresolved questions by when they must be resolved:
"through the RFC process before this gets merged" or "through the
implementation … before stabilization" (0000-template.md). FR-1.11a says the
TDD's open questions are "classed", but it does not name the classes.

**Inference.** Reuse the two existing tags with TDD guidance, and add no new
term. In a high-level TDD, ARCH-DETERMINING means "the answer changes the
component cut, a contract or a delta entry"; it is forced to `blocking` as in
v6.yaml. DEFERRABLE means "a low-level TDD or a work order can settle it".
Example: "Do alerts need delivery within one minute?" changes whether a queue
exists: ARCH-DETERMINING. "Which retry interval?" is DEFERRABLE.

### 3.7 Two smaller structure points

- **Identity disposal.** The prd-frd-journey.md known issues say FR-1.14b's
  disposal record "has no field" and should be designed "with the TDD stage".
  Inference: REALIZES links point at REQ ids, not feature ids, so a feature
  split does not orphan a TDD while each REQ keeps its id. The field is needed
  only when a REQ itself is split. Low priority.
- **FR-1.14a "own TDD".** With one high-level TDD for each FRD, no feature has
  its own TDD. Inference: the nearest check is per-feature realization: every
  REQ of each feature is realized. §4 lists it as a program check.

## 4. Agent-help findings

### 4.1 What authors get wrong or skip, per the sources

| What goes wrong | Source (Fact) |
|---|---|
| The doc describes the solution but not the trade-offs | Google: an "implementation manual" adds little value |
| The author pastes full schemas and interface definitions | Google |
| The model fills a gap with a plausible guess | Spec Kit spec-driven.md: `[NEEDS CLARIFICATION]` "prevents the common LLM behavior of making plausible but potentially incorrect assumptions" |
| A whole dimension is left silent, often deployment and operations | BMAD reviewer-gate.md: "a whole dimension left silent is a finding, especially the operational/environmental envelope" |
| A requirement has no design element; a design element has no requirement | Spec Kit analyze.md "Coverage Gaps"; Kiro: validate that "The design meets all requirements" |
| The design breaks a standing rule | Spec Kit: a constitution conflict is "automatically CRITICAL" |
| Over-engineering | Spec Kit Complexity Tracking: "Simpler Alternative Rejected Because" |
| The load-bearing choice is made silently | BMAD: "shown, not silently made: lay out the realistic alternatives … then let the user choose" |
| A lower-level design contradicts the upper one | BMAD: "A new AD that contradicts or weakens an inherited one is a conflict to surface, not a local override" |
| The design is written once and not updated | BMAD common mistakes; Nygard: "Large documents are never kept up to date" |
| A reviewer floods the author with small points | Claude Code: "A reviewer that's asked to find problems will always find *something*"; its prompt says "report gaps that affect correctness and skip style" |

### 4.2 Constraints from Meridian that shape every act

- **Fact.** Meridian's agents run isolated: no tools, no files, no web
  (DEC-0018; prd-frd-journey.md §2). So the agent knows only what Meridian puts
  in the prompt. Spec Kit and BMAD agents read the code and the web; Meridian's
  agent cannot. Every "input needed" below is an input that Meridian must pass.
- **Fact.** Draft first, no interview before the draft (authoring-pipeline.md
  piece 4, decision 1; DEC-0011). Unknowns become items: recommendation,
  question, assumption, confirmation (v6.yaml).
- **Fact.** An open ARCH-DETERMINING question in the FRD blocks TDD design
  (FR-1.11). So the TDD draft starts only from a ratified FRD with no such open
  question.
- **Fact.** Meridian assigns every item id; agent output passes the program
  checks before it is stored, with at most three repair attempts (FR-1.15;
  prd-frd-journey.md §2).
- **Fact.** In the MVP, Binnacle's node store is absent; mentions stay
  unresolved `mention` rows and the gate records a `gap` (ARCHITECTURE §5.3).
  Sextant may be absent (FR-2.1). In milestone 1 there were no product-level
  decision records (prd-frd-journey.md §3).

### 4.3 The acts, mapped to Meridian

Status: **carries over** (same act, same mechanism), **changes** (same act,
new inputs or rules), **new** (a new act or check).

| # | Help the author needs | Evidence (Fact) | Meridian act | Status | Input needed | When the input is absent (MVP) |
|---|---|---|---|---|---|---|
| 1 | A full first draft of the high-level TDD from the ratified FRD | Kiro generates design.md "once you confirm the requirements"; Spec Kit `/plan` | **draft** | changes: the input is the ratified FRD and PRD, not a brief; two steps (row 2) | FRD and PRD ratified revisions with their overrules (DEC-0019); FRD Dependencies `#mentions`; Sextant model; Binnacle decisions and policy | The draft still runs. It raises one advisory `finding` (class Missing) for each absent source, with fixed text, as extraction does (prd-frd-journey.md "Built in slice 3") |
| 2 | See the component cut and the load-bearing decisions before the details are written | BMAD coaching path; Spec Kit Phase 0 (research) before Phase 1 (design) | **draft** in two steps: (a) Design Summary, New & Changed Components, Design Decisions, Open Questions; (b) after the operator accepts (a): Key Flows, Contracts, NFR Conformance, Rollout, delta | changes: same pattern as extract then Draft details (DEC-0021 rule 4) | as row 1 | as row 1 |
| 3 | Unknowns marked, not guessed | Spec Kit `[NEEDS CLARIFICATION]`; BMAD `[ASSUMPTION]`; Spec Kit clarify asks at most 5 questions, "Impact * Uncertainty" first | draft review items: question, assumption, confirmation, recommendation | carries over; add TDD guidance for the Open Questions classes (§3.6) | — | — |
| 4 | Options with trade-offs for one decision | Google; Rust; PEP 1 Rejected Ideas; MADR "Considered Options", "Pros and Cons"; BMAD | **revise** with a fixed note, as `details.md` is (prompt only) | new note, no new mechanism. Output: one suggestion, a Design Decision item whose `choice` is the recommendation and whose `alternatives` carry the others with why-rejected; plus a `confirmation` item | the decision's question; the REQ and NFR ids it touches; Binnacle promoted and pending decisions; `precedent()` | The options come from the model's general knowledge only. The item says "no precedent or standing decision was checked". The agent names technologies without versions (§5.4) |
| 5 | Current Architecture composed from known facts only | FR-1.11a "compose documented architecture, never invent it"; BMAD brownfield: "ratify the conventions already there" | **draft/revise** on that section, plus a save-level check: each `#mention` resolves | changes: a new check; the agent may cite only entities it was given | Sextant ACTUAL entities with an as-of date; Binnacle node store | Section left empty, with a gap finding. The mentions stay unresolved rows (ARCHITECTURE §5.3). Whether the operator may state entries by hand: Q3 |
| 6 | The architecture delta generated from the prose | FR-3.1, FR-3.3; Spec Kit Phase 1 turns design into data-model.md and contracts/ | **detail**-like run on the delta: suggestions of `DELTA-…` entries | new run note; the mechanism carries over (suggestions with labels, Meridian assigns ids) | New & Changed Components; Contracts; Current Architecture mentions; the delta-kind registry (FR-3.3 starter set; OQ-3 open); REQ and NFR ids for `driven_by` | Meridian, not the agent, sets the verification tag (FR-3.5: "derived, not chosen"). With no coverage map, every entry is review-only; it can never be upgraded. A subject that does not resolve stays an unresolved mention |
| 7 | Every REQ and NFR realized | Spec Kit analyze "Requirements with zero associated tasks"; Kiro "The design meets all requirements" | **program check**, completeness level: every REQ of the FRD has a REALIZES link; every `driven_by` resolves; each feature's REQs are all realized (§3.7). Then **review** judges whether the realization is real | new check, same mechanism as goal coverage (prd-frd-journey.md §6) | the FRD's REQ, FEAT and NFR ids | Always available: it needs only the FRD |
| 8 | NFR conformance checked | arc42 §10; Spec Kit Constitution Check "ERROR if violations unjustified"; KEP production readiness | **program check**: every PRD and FRD NFR has a conformance entry or "not applicable" with a reason. **review** judges each entry | new check; review rubric changes | PRD NFRs, FRD NFRs, Binnacle policy | With no policy records: a gap finding "standing policy not checked" (FR-2.1) |
| 9 | The component cut spawns the low-level TDDs | arc42 levels; C4; BMAD altitude | at high-level Ratify, Meridian creates one low-level TDD for each new or changed component, and fills the Parent TDD link; as extract creates the FRD | new act; it is a system act, not an agent act | the ratified high-level TDD | — |
| 10 | A first draft of each low-level TDD | BMAD epic spine inherits the parent | **draft** (low-level) | carries over on a new type | the ratified high-level TDD; this component's delta entries, contracts and decisions; Sextant facts for this component | Without Sextant, an existing component's internals are unknown: gap finding |
| 11 | Review against the grounding (the TDD gate) | FR-2.3, FR-2.4; Spec Kit analyze; Claude Code "skip style" | **review**: findings Ambiguous / Conflict / Missing; a Conflict finding quotes the fact or decision it conflicts with; pending decisions are shown as provisional (FR-2.5) | changes: new evidence in the prompt | Binnacle `relevant()` over the delta subjects; Sextant ACTUAL; parent TDD for a low-level TDD | The review states what it could not check; the gate records `gap` (ARCHITECTURE §5.3) |
| 12 | Find the silent dimension | BMAD "a whole dimension left silent"; Google cross-cutting; PEP 1 security and compatibility | **review** rubric: each optional section is filled or says why it does not apply | changes: rubric only | the sections | — |
| 13 | A low-level choice that breaks a high-level decision is caught | BMAD "a conflict to surface, not a local override" | **review** of the low-level TDD: Conflict finding | changes: the parent is in the prompt, as for the FRD | the high-level TDD | — |
| 14 | A design finding that belongs upstream | Kiro Design-First: "validate and regenerate requirements to ensure they remain feasible" | **notes forward** (`goes_to`): an advisory item naming the FRD or PRD; from a low-level TDD, naming the high-level TDD | carries over; new `goes_to` targets | the lane table | — |
| 15 | Upstream change flagged where it hits | Spec Kit spec-driven.md: "implementation plans automatically flag affected technical decisions"; Kiro "Sync Files" | **review** with reason `parent_changed`, reading the FRD diff | carries over | the parent diff | — |
| 16 | The operator's answer put into the text | — | **revise-answer** | carries over unchanged | — | — |
| 17 | Decisions not left to rot | FR-2.6, FR-2.7; Nygard; MADR | at Ratify, Meridian lists the session's Design Decision items; the agent drafts each decision record (context, decision, consequences); the operator promotes, as a human act (NFR-7) | new act | the Design Decision items; Binnacle short-term tier | Binnacle's decision store is embedded in the MVP (REQUIREMENTS §0), so it is present |

**Inference on noise.** The review prompt today asks for "each problem in the
text" (review-system.md). The Claude Code evidence says such a reviewer always
finds something. For the TDD, the review rubric should ask only for problems
that change the design or its verification. Example: "Contract C2 has no
error case for a full queue" is in; "rename section heading" is out.

## 5. Where the evidence shows a cost in a settled ruling

### 5.1 DEC-0016 with DEC-0021: one FRD save makes every TDD draft

**Ruling.** A parent save makes every child draft (DEC-0016). DEC-0021 records
this as an accepted cost "to be decided at the TDD stage", with "links by
requirement id" as the possible fix (prd-frd-journey.md, "Direction after
milestone 1").

**Evidence.** Designs change often during work: DEC-0021 itself says "designs
change often during coding". Spec Kit and Kiro flag the affected part, not the
whole plan (spec-driven.md: "flag affected technical decisions"; Kiro Sync
Files creates "new tasks that map to the new requirements").

**Cost.** With three levels (FRD, high-level TDD, low-level TDDs), the rule is
transitive. Example: the operator fixes a typo in AC-SRCH-004.1. The FRD is
draft, so the high-level TDD is draft, so every low-level TDD is draft. No
work order can be planned until all of them are ratified again. The cost grows
with the number of components. It is zero while the FRD does not change after
TDD work starts. **Recommendation:** keep DEC-0016 for the first TDD slice
(build to learn), and watch DEC-0016's revisit trigger. See Q5.

### 5.2 FR-1.11a "compose, never invent" with no Sextant and an isolated agent

**Ruling.** Current Architecture cites ACTUAL facts, and every mention must
resolve (FR-1.11a). Agents are isolated (DEC-0018). Extraction and TDDs work
from Sextant's model, never raw code (FR-1.14e, FR-3.7).

**Evidence.** Google: the shape of a design depends on its "degree of
constraint", from a new project with few limits to a legacy system. BMAD: for brownfield,
"investigate before you decide … read enough of the real code". Spec Kit's
plan reads the repository.

**Cost.** On a product that already exists, with no Sextant model, the agent
knows nothing about the current system. It proposes components that may
already exist, and its review cannot see a conflict with reality. For a new
product, the cost is zero. The gap finding (FR-2.1) makes the absence visible,
but it does not give the agent the facts. **Recommendation:** Q3.

### 5.3 DEC-0021: all features ratified together

**Evidence.** Google accepts a "mini design doc" for a small change; BMAD runs
a spine on "the whole system or the one slice a feature touches".

**Cost.** The high-level TDD cannot start until the whole FRD is ratified.
For one operator, this is small. DEC-0021 already has the revisit trigger
"Waiting for all features to be ratified together delays TDD work". No action
now.

### 5.4 DEC-0018: no web access for the agent

**Evidence.** BMAD: "Verify any named technology's current version and fit on
the web before binding it."

**Cost.** Low. A proposed library or version can be out of date. Record as an
issue. Mitigation without a new mechanism: the agent names a technology
without a version and raises a `confirmation` item; the version belongs to the
work order.

### 5.5 Draft first (DEC-0011 ruling 5) against "show the load-bearing call first"

**Evidence.** BMAD's default is coaching: the load-bearing calls are "shown,
not silently made"; Claude Code suggests an interview before a spec.

**Cost.** If a one-pass draft builds every contract on a wrong component cut,
the operator rejects most of the draft. Medium for a large design. The
two-step draft (row 2 in §4.3; Q6) removes most of this cost and keeps "draft
first": no interview, but the cut is settled before the details exist.

## 6. Open questions for the owner

1. **One TDD type with a level, or two declared types?** The two levels have
   different sections, lanes, parents and origins. **Recommended:** two
   document types in the next declaration version (a governance act, FR-1.1):
   the high-level TDD, parent FRD, created from a ratified FRD; the low-level
   TDD, parent the high-level TDD, created at the high-level Ratify. The work
   order's parent becomes the low-level TDD (FR-1.2 amended). The declaration
   format already supports this; a `level` field would need sections for each
   level, which is a new mechanism.
2. **Add the proposed sections?** Key Flows and Rollout & Migration
   (high-level); Internal Structure, Data Model and Error Handling
   (low-level); and the system-filled Parent TDD link (low-level).
   **Recommended:** yes. Make the content sections `required: false`, so a
   small design stays small. The Parent TDD link is filled by Meridian, as
   the FRD's Parent PRD link is.
3. **With no Sextant model, may the operator state Current Architecture
   entries by hand?** **Recommended:** yes, marked "stated, not observed", in
   the same way FR-3.7 flags a permalink "unverified-by-Sextant". A stated
   entry never counts as ACTUAL, and when Sextant observes the entity, the
   observed fact ranks first (FR-2.4).
4. **Where does the architecture delta live?** **Recommended:** the
   high-level TDD holds the delta entries; they are all boundary-level kinds
   (FR-3.3). Each low-level TDD claims its component's entries by reference
   and may add entries for changes inside its component. FR-4.1c then runs on
   both: every high-level entry is claimed by a low-level TDD, and every entry
   is claimed by a work order.
5. **Keep DEC-0016's cascade below the FRD for now?** **Recommended:** yes,
   for the first TDD slice. Build, then measure how often an FRD save stops
   TDD work. If it does often, change to "links by requirement id" (DEC-0021):
   a TDD becomes draft only when a REQ or NFR it realizes changes.
6. **Draft the high-level TDD in two steps?** **Recommended:** yes. Step one
   suggests the component cut, the load-bearing decisions (each with options,
   row 4) and the open questions. After the operator accepts them, step two
   suggests the contracts, flows, NFR conformance, rollout and the delta. This
   repeats the extract-then-details pattern of DEC-0021 rule 4.
