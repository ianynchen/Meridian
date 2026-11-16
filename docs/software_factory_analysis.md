# 8090 Software Factory — Analysis

**Purpose:** Reference analysis of 8090's Software Factory, and what it implies for Limen, Portolan, Stratum, and a future TDD generator.
**Sources:** 8090 public documentation (`8090.ai/docs`, `8090.ai/learn`), read August 2026.
**Status:** Notes for design discussion.

> **Naming note (2026-09-03):** written before the product line settled. Read
> the names below as: **Corpus → Portolan** (knowledge graph), **Stratum →
> Sextant** (architecture from code), **Limen → Meridian** (this authoring
> platform); Waypoint is the execution control plane. Original names kept
> below for fidelity.

> Their documentation is inconsistent across pages — module names changed (Requirements → Refinery, Blueprints → Foundry, Work Orders → Planner) and the blueprint taxonomy differs between the module docs and the writing guide. Where pages disagree, this analysis notes it rather than picking one.

---

## 0. Why this is worth reading

8090 is building the pipeline we originally described: PRD in, reviewed technical design out, implementation tasks after that. Their framing of the problem matches ours — development was never the bottleneck; deciding what to build and how it fits the larger system is where teams struggle, and delay comes from misalignment, missing context, and rework rather than from typing code.

The pipeline:

```
Artifacts → PRD → Feature Nodes (FRDs) → Blueprints → Work Orders → Code
             └──────────── Validator: feedback back into requirements ────┘
```

Four modules: **Refinery** (requirements), **Foundry** (blueprints), **Planner** (work orders), **Validator** (feedback).

The single most important structural fact, and the one that drives everything in §5: **their architecture layer is project-scoped and derived from the PRD hierarchy.** It has no independent existence.

---

## 1. Per-project PRD and FRD creation — Refinery

### 1.1 Raw material in

Artifacts are external files that give the agents additional context while generating requirements, blueprints, and work orders — notes, transcripts, designs, images, audio, mocks, and the indexed codebase. They are uploaded through the PRD Editor or Project Console → Artifacts.

Artifacts are a **flat, project-scoped pool**, not a per-document folder tree. Agents search across it; precision comes from explicit internal linking layered on top — you can link from selected text to artifacts, PRD sections, blueprint headings, features, work orders, and code files.

### 1.2 Document types

Refinery organizes requirements into categories, of which two are documented in detail:

- **Product Overview Documents** — high-level strategic context shared across the team. Default sections: Business Problem, Current State, Personas, Product Description, Success Metrics, Technical Requirements.
- **Feature Requirements Documents (FRDs)** — one per feature, hierarchical, parent to child.

The parent/child split test: a parent feature delivers complete value on its own; the child extends it but is not required for the parent to work; the child is meaningless without the parent.

### 1.3 Extraction, not validation

> **Note (2026-11-16).** The current 8090 pages
> (`docs.8090.ai/modules/requirements`, `docs.8090.ai/opinions/requirements-writing-guide`)
> do not use the terms "Feature Extraction" or "Feature Nodes". They say the agent can
> "propose features" and "suggest creating, splitting, merging, or reorganizing features",
> with its edits arriving as tracked suggestions. "Feature extraction" and "feature node"
> are Meridian's terms (FR-1.14, DEC-0007). The guide's split and merge rules are adopted
> in DEC-0014.

**Decomposition is enforced by construction.** Raw input can be as mixed as you like. The agent drafts a narrative PRD from artifacts, then Feature Extraction produces Feature Nodes, and each node instantiates an FRD from a template with a fixed outline.

There is therefore no such thing as a "mixed" FRD in their system. Mixing is impossible downstream of extraction rather than detected and rejected. Ongoing structure remains agent-suggested and human-confirmed: the agent can propose creating, splitting, merging, or reorganizing features, and all structural changes require user confirmation.

### 1.4 Writing conventions

Their requirements writing guide is the most directly borrowable artifact in the whole product:

- Requirement IDs as `REQ-[PREFIX]-NNN`, prefix derived from the feature name, zero-padded sequence, child features appending their own suffix.
- User stories as "As a [role], I want to [action], so that I can [outcome]."
- Acceptance criteria as `AC-[PREFIX]-NNN.N`, each beginning "When [condition], the system shall [behavior]."
- Modal verbs: **shall** mandatory, **should** recommended, **may** optional.
- A terminology section defining terms specific to the feature that might be ambiguous, excluding obvious industry-standard terms.
- Paired good/bad examples, where the bad example is labelled with *why* it fails — no outcome, generic role, untestable criteria like "handled appropriately."

None of this is proprietary; it is essentially IEEE 830 plus RFC 2119. The value is the specificity.

### 1.5 Review

The Refinery agent analyzes artifacts to draft structured requirements and propose features, reviews documents for ambiguity, gaps, conflicts, and duplication, surfaces issues as flagged comments with summaries in an agent panel, answers targeted questions with references to source content, and monitors drift between Feature Requirements and Foundry Blueprints.

Their changelog describes the review agent flagging issues as **Ambiguous**, **Conflict**, or **Missing** — a taxonomy of the *nature* of the problem, orthogonal to severity.

Documents are versioned, with old versions read-only, and editing is owner-gated to avoid conflicts.

---

## 2. TDD generation — Foundry

Blueprints are the TDD analogue: human-readable technical specifications that serve as the definitive source of truth for how a system should be built.

### 2.1 Blueprint types

Per the module documentation:

| Type | Contents |
|---|---|
| **Foundations** | Project-wide technical context — architectural principles, technology stack, security requirements, standards, deployment conventions. Anything that must be consistent across features. |
| **System Diagrams** | Focused single-diagram blueprints — architecture diagrams, ERDs, flow diagrams. |
| **Feature Blueprints** | Per-feature technical plans — APIs, UI behaviour, data models, testing requirements. |

The blueprint *writing guide* describes a finer, C4-shaped taxonomy that does not appear in the module docs:

| Blueprint | Sections |
|---|---|
| **Container** | Container Summary, Infrastructure, Entry Points and Boundaries, System Contracts, ADRs |
| **Component** | Capability Summary, Core Components, System Contracts, ADRs |
| **Feature** | Feature Summary, **Component Blueprint Composition**, Feature-Specific Components, System Contracts, ADRs |

The bolded section is the interesting one: a feature-level design is expressed primarily as a *composition of already-documented components*, with only genuinely new elements described fresh. That is the grounding constraint — compose documented architecture, do not invent it — made structural by giving it a heading.

### 2.2 The mention syntax

Components are declared in structured code blocks that act as graph nodes; anything declared with a component block in one document can be referenced as `#ComponentName` from any other. Relationship paragraphs form the edges. Schemas and contracts use backticks; system entities and documents use `@`.

**This is the most portable idea in the product.** It produces a knowledge graph out of prose without a modelling tool, and — unlike the rest of their architecture — it does not require owning the authoring surface. It is a text convention that would work in GitLab markdown and Confluence alike.

### 2.3 Creation and editing

Project initialization requires selecting a template; templates define which Foundations, System Diagrams, and Feature Blueprint outlines are created, and may carry pre-written content plus agent instructions guiding how the agent assists with each blueprint.

Feature Blueprints are created automatically per extracted feature. The agent proposes edits as structured, reviewable suggestions rendered as colour-coded diffs, accepted or rejected by users with appropriate permissions.

### 2.4 Coupling to requirements

Feature Blueprints are tightly linked to the feature hierarchy in Refinery: renaming a blueprint renames the underlying feature, and parent features automatically receive an overview blueprint summarizing their children.

That coupling is the design decision with the largest consequences. See §5.

---

## 3. Ticket generation — Planner

Work orders are structured, traceable tasks generated from blueprints — **not** directly from requirements. Each bundles title, status, assignee, timing, description, upstream context, implementation guidance, and collaboration history, and carries an implementation plan aware of the existing codebase, highlighting files to update or create.

Each work order carries a knowledge-graph connection linking to upstream requirements and blueprints, with the ability to fetch concrete references.

The Planner agent's tools span requirements, blueprints, work orders, artifacts, and a dedicated code-search sub-agent that finds similar implementations, discovers integration points, and learns how the project structures code. Because it understands both the planning layer and the underlying architecture and code, it maintains alignment between what was said and what is being built.

**The ordering matters.** Tickets derive from technical design, not from requirements. A work order therefore carries architecture context with it, which is what makes it consumable by a coding agent.

---

## 4. Drift and feedback

Foundry continuously analyzes changes in requirements and codebase to detect drift from existing blueprints, flags affected blueprints, and surfaces alerts. Engaging an alert launches a guided, human-in-the-loop workflow where the agent explains the issue, suggests updates, and helps restore alignment.

Drift is detected in both directions — requirements changed, and code changed. The second is the harder and more valuable one.

Validator closes the outer loop, turning user feedback into development tasks.

---

## 5. The structural limitation — and the two-stream alternative

### 5.1 What their model assumes

A Software Factory **project** is product-shaped: one project, one PRD hierarchy, one blueprint set, one indexed repository, one set of Foundations. Architecture is *derived from and owned by* the PRD hierarchy — a Feature Blueprint is bound one-to-one to a Feature Node, and Foundations are project-wide, not organization-wide.

This works well for greenfield product builds and for legacy modernization, where a project genuinely *is* a system.

### 5.2 Why that does not describe our estate

In a microservice estate:

- Services are **permanent**; projects are **transient**.
- One project affects many services.
- Many projects affect the same service, often concurrently.

Under 8090's model, two projects touching `inventory-service` each get their own Foundations, their own blueprints, and no shared node between them. There is no place to record what is true about a service independent of whoever is currently changing it.

### 5.3 Two streams

The alternative is two first-class streams joined at the service.

| | **Project stream** | **Architecture stream** |
|---|---|---|
| Shape | Tree — overview → feature → sub-feature | DAG — system, domains, services, components |
| Lifetime | Transient; starts, ships, ends | Permanent; versioned continuously |
| Identity | Arbitrary project name | Service IDs matching reality — repos, deploy names |
| Owner | A PM | Service team or architecture guild |
| Change rate | Fast during design, then frozen | Slow, continuous |
| Source | Confluence | GitLab, SHA-pinned |
| Authority | Project owner decides | Reviewed; nobody unilateral |

```
Project ──contains──► Document ──touches──► Service ◄──describes── ArchDoc
   │                                          │
   └──────────── affected_services ───────────┘
```

Two distinct edge types, which should not share a table:

- **Containment** — a document belongs to exactly one project.
- **Reference** — a document touches N services; a service is touched by N documents.

The service registry is the spine. It is the only thing both streams point at, and it is what makes the many-to-many navigable rather than a similarity search.

Position within the architecture stream must be **declared, not inferred** — a per-repo manifest stating each document's level and the services it describes. Repo layout is not a reliable signal and rots silently.

### 5.4 Honest cost

8090's coupling buys automatic propagation and zero configuration. Two streams means maintaining a join and two things that can drift apart. The trade is their simplicity for the ability to represent an estate where services outlive projects.

### 5.5 The feedback edge

The architecture stream is org-owned, permanent, and reviewed. A project cannot write into it directly, or it stops being authoritative within a quarter.

Because the architecture stream lives in GitLab, **the feedback edge is a merge request.** The project proposes; the service team reviews and merges. That is correct governance rather than a workaround, and it is free.

The delta should be an **explicit structured output of the TDD**, not something inferred from prose afterwards:

```yaml
architecture_delta:
  - kind: new_endpoint
    service: inventory-service
    contract: POST /reservations/walk-in
    driven_by: REQ-BOPIS-004
  - kind: changed_property
    service: inventory-service
    property: reservation_visibility
    from: eventually_consistent_30s
    to: read_your_writes_within_store
    driven_by: REQ-BOPIS-007
  - kind: new_dependency
    from: checkout-service
    to: promotions-service
```

Each entry maps to a hunk in an MR against that service's architecture document — reviewable by the owning team, traceable to the requirement that caused it, and never requiring an agent to diff prose against prose.

### 5.6 Proposed is not actual

If a delta merges when the TDD is approved, the architecture stream now describes a system that does not exist. The next project reads it as fact and designs against something that may never ship.

Architecture facts therefore need a state, not just a value:

```
PROPOSED ──(TDD approved)──► COMMITTED ──(shipped)──► ACTUAL
    │                            │
    └────(project cancelled)─────┴──► WITHDRAWN
```

with the originating project recorded as provenance on every proposed fact. A PRD reviewed against `PROPOSED` facts should be told so — *"this design depends on a change proposed by BOPIS Walk-In, not yet shipped"* — which is a genuinely useful finding and one a project-scoped platform structurally cannot produce.

This is the same provenance-and-supersession problem Portolan addresses, applied to generated content rather than to legacy documents. Worth checking whether one model serves both before building two.

### 5.7 Where our pieces land

| Component | Role |
|---|---|
| **Limen** | Gates the project stream. Is this PRD good enough to design from? |
| **Stratum** | Keeps the architecture stream *true*. Extracts facts from service and system documents, and eventually from code, so `ACTUAL` means something. |
| **Portolan** | Traces definitions across both streams — which document is authoritative for a term, and has the PRD linked a superseded one? |
| **TDD generator** | The join. Consumes both streams; emits a design plus the architecture delta. |

The two streams do not validate each other on their own. Stratum against code is what prevents the architecture stream becoming aspirational fiction — the role 8090 fills with blueprint-to-code drift detection.

---

## 6. Worth borrowing

Ranked by value relative to effort.

1. **Requirement format as a rubric target** (§1.4). Turns a fuzzy testability dimension into largely deterministic checks: does every requirement have an ID, a specific role, a stated outcome, and at least one AC in when/shall form? The model then handles only the residual judgment.
2. **Deterministic lint.** Modal verbs, ID format, AC structure, terminology coverage — all parseable without a model. Notably, 8090 does *not* appear to enforce these mechanically; their review is model-based throughout. Lint results are unarguable, instant, and free, which enables a "quick check" mode distinct from full review.
3. **The mention syntax** (§2.2). A graph over prose that does not require owning the documents.
4. **Component Blueprint Composition as a section** (§2.1). Makes "compose, do not invent" structural rather than a prompt instruction.
5. **Terminology section** (§1.4). Backs the reference-integrity dimension with a concrete requirement.
6. **Issue taxonomy: Ambiguous / Conflict / Missing** (§1.5). A useful second axis alongside severity — each implies a different resolution, and "conflict" is the one that must point at both sides.
7. **Parent/child split test** (§1.2). Crisp enough for an agent to apply when a document bundles unrelated features.
8. **Agent edits as reviewable colour-coded diffs** (§2.3), and **drift alerts as guided workflows** rather than notifications (§4).
9. **Document typing driving criteria** (§1.2). Applying acceptance-criteria checks to a product overview document is a confident false positive on someone's first use.

## 7. Worth not borrowing

- **Project-scoped architecture** (§5.1). The core structural mismatch.
- **Owning the documents.** Their propagation depends on it; our adoption depends on not requiring it. A half-graph built on partial migration would be wrong half the time.
- **Enforced decomposition by construction** (§1.3). Only possible when you own document creation. For us, mixed documents are the *majority* case and must be first-class, with split suggestions offered as concrete outlines rather than enforced.

---

## 8. Open questions this raises

1. **Architecture document granularity.** Prose makes the delta hard to apply mechanically; structured blocks make it trivial but impose a schema every service team must maintain. This choice determines how much of the loop is automatable.
2. **Does the Portolan provenance model cover proposed-versus-actual architecture facts**, or are they separate concerns?
3. **Cross-project conflict detection** — two in-flight PRDs changing the same service in incompatible ways. Impossible in a project-scoped model, available to us once affected services are recorded per document. Needs enough registered documents to be non-empty before it is worth surfacing.
4. **Whether the architecture stream should itself be reviewed by Limen**, with an engineering-audience rubric. The pipeline is source-agnostic; only the rubric differs.
