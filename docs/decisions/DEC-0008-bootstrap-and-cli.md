---
id: "DEC-0008"
title: "Meridian is built with Meridian, CLI-first, starting from the decision pipeline"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:binnacle, concept:bootstrap]
---

# DEC-0008 — Meridian is built with Meridian, CLI-first, starting from the decision pipeline

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists. This decision is also the first
candidate for that ingestion.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:meridian · component:binnacle · concept:bootstrap |
| evidence refs | 28 decision records across six fleet repos (meridian 6, sextant 14, portolan 4, tradewind 3, binnacle 1) · binnacle 0.4.0, 404 tests, no production data · this repo §5 (CLI deferred) · FR-1.3 (narrative/structured split) |

## Scenario

The MVP spine is specified but unbuilt, and the first module to write is not
obvious. The owner's instinct was to build Meridian *with* Meridian — an agent
that helps author a PRD, then one that decomposes it, then design and work
orders — without waiting for a UI. Two questions had to be settled: is that
sound, and what is the first loop?

## Outcome

**Build Meridian with Meridian, CLI-first, and make the first loop the
decision pipeline rather than the PRD pipeline.** The document model is
declared once as data, and every artifact is a file with durable ids from the
first step.

## Reasoning

1. **The manual loop already exists.** The fleet has twice run requirements →
   specs → adversarial review → plan → execution by hand, in a chat. Meridian
   is the codification of a process that demonstrably works; bootstrapping is
   extraction, not invention.
2. **The decision pipeline is the smallest complete loop, and all three of its
   parts already exist.** The corpus: 28 decision records as markdown across
   six repos — a decision database implemented as files. The system of record:
   Binnacle, finished and carrying no production data. The gate: authoring in
   markdown, reviewed in a PR, merged. Automating that needs no new component.
3. **It pays in the defect class that has actually bitten.** Portolan's
   decision 0002 was written against DEC-0001's projection assumption; when
   [DEC-0003](DEC-0003-separate-custody-no-projection.md) superseded DEC-0001,
   nothing flagged 0002 for review. Binnacle's supersession and subject
   queries detect exactly that.
4. **Authority resolves cleanly, in Meridian's own shape.** Markdown is the
   authoring surface, the PR is the gate, merge is ratification, and Binnacle
   is authoritative thereafter — the same pre/post-ratification split that
   `revision` + `content_hash` gives documents. There is no two-sources
   problem because the two are on opposite sides of a gate.
5. **Three single sources, and only one needs Portolan.** The *document model*
   is a local declaration verified by generation. *Decision consistency* is
   Binnacle's, and it is built. Only *term and entity authority across
   arbitrary prose* needs Portolan, which is the fast follow the FR-5.5 outbox
   already waits for. Single-sourcing therefore does not block on Portolan.

## Rulings

### The CLI is un-deferred and becomes the MVP surface

§5 deferred "A Meridian CLI" on the assumption that the UI was the surface.
Bootstrapping without a UI makes the CLI the surface instead. It is an
**adapter over the same application layer** as the router — not a second
implementation — so the layering and the single attestation site
([DEC-0004](DEC-0004-embedded-modules.md) rule 6) hold unchanged. The UI
([DEC-0006](DEC-0006-ui-ownership.md)) follows the CLI rather than preceding
it.

### The document model is declared once, as data

Document types, their sections with roles, id patterns, allowed parent
relationships and AC shapes are declared in one artifact. Templates, lints and
**the agent's instructions** are generated from it. This is what makes the
linter and the agent incapable of disagreeing about format: they read one
source. It also removes the defect class behind every contradiction found in
this repo so far — FR-1.2 against FR-1.11, FR-1.9 against the template tables,
DEC-0001 against Portolan 0002 — all of which existed because one rule had two
prose homes.

### Deterministic checks run over data, never over prose

A linter that parses English is not viable, and is not required. Gates read the
structured part only (FR-1.3); `statement` and criterion text are payload that
nothing inspects. Criteria are **typed by shape** with fields per shape, so
behavioural, threshold and invariant criteria are each checkable without
forcing one grammar on all of them.

### No agent output is surfaced before it passes its own checks

Generation is constrained at the boundary (structured output), and proposals
are validated and repaired inside the operation that produced them. "Your own
suggestion violates your own lint" is a harness bug, not an accepted cost.

### The sequence

1. **The decision pipeline** — structured front-matter on decision records,
   deterministic lints over it, ingestion into Binnacle on merge.
2. **The document-model declaration** — with templates, lints and agent
   instructions generated from it.
3. **The PRD assistant** — drafts and refines against the template, runs the
   lints after each pass, writes the file.
4. **The decomposer** — proposes feature nodes with provenance, writes them as
   a reviewable file, runs goal coverage in both directions.
5. **The blueprint assistant and the delta** — where Sextant grounding enters.
6. **Work orders and tickets** — with the FR-4.1b/4.1c coverage lints gating
   plan generation.

### Artifacts, not transcripts

Every step's deliverable is a file with durable ids. A step whose output lives
only in a chat transcript has taught something and built nothing.

### Portolan v0 is the control case

Extraction tuned only on Meridian's own PRD would be overfitted to an unusual
product: self-referential, single-operator, one persona, no external users.
Portolan v0 needs a PRD anyway and is normally shaped, so it is the second
specimen every step is tested against.

### The decision-source registry is temporary, and its exit is observable

The fleet's decision records live in six repositories, and no repository
publishes its decisions. Step 1 therefore reads them through a **registry
file** listing, per repository, its path and the id prefix its decisions use.

The registry is **not** a workaround for Binnacle's readiness — Binnacle is
released and accepts writes today. It is a workaround for the absence of a
publication mechanism. Naming the cause correctly matters, because "replace
this once Binnacle is ready" is a trigger that has already fired, and a
workaround whose trigger cannot fire is permanent.

**Exit triggers, any one of which ends the registry:**

1. **The ingester must run where the repositories are not checked out** — CI,
   another machine, or a cloud runner. Local paths do not travel, and this is
   the hard wall rather than an annoyance.
2. **A registered path goes stale without failing** — a repository moves or
   renames its decisions directory and ingestion silently reads nothing.
3. **Maintaining the registry costs more attention than it saves** — in
   practice, more than one surprise per quarter.

**Two detectors land with the registry**, converting its characteristic silent
failures into loud ones:

- **Per-source count floor.** The registry records the count last successfully
  ingested per source. Reading zero, or fewer than last time, fails the run
  rather than reporting success over a shrunken corpus.
- **Unregistered-sibling check.** Any sibling repository containing a
  decisions directory but absent from the registry fails the lint. A repository
  added to the fleet cannot become invisible.

At the exit, the replacement is each repository publishing its own decisions —
which is also the shape Portolan's ingestion takes, so the two converge rather
than compete.

### Cross-repository decision identity

Independent of the registry, step 1 MUST settle identity: Meridian numbers
decisions `DEC-NNNN`, Portolan numbers them `NNNN`, and other repositories
differ again, so local ids collide across the fleet. A decision's global id is
therefore **`<source>:<local-id>`** (`meridian:DEC-0003`,
`portolan:0002`), assigned at ingest from the registry's prefix. Without this,
a cross-repository supersession reference — Portolan 0002 citing Meridian
DEC-0001 — cannot be represented, which is the very drift this step exists to
detect.

### Authority after ingestion

Once a decision is ingested, its markdown file is the **historical artifact of
what was ratified**, not a live editing surface. A change of mind is a **new
decision that supersedes** the old one, never an edit to the ingested record —
Binnacle's model, and the reason it has supersession rather than UPDATE. A lint
flags a ratified record whose file content hash no longer matches what was
ingested.

## Risks accepted

| Risk | Mitigation |
|---|---|
| Prompt-as-product — a pile of prompts with no schema, ids or lints | artifacts-not-transcripts, above; lints land with the first prompt, not after |
| Sample size of one; a self-hosted tool is tested only on its own shape | Portolan v0 as the control case |
| Lints deferred because "the model catches most of it" | it catches most, non-deterministically; the lints are ~300 lines and land in step 1 |
| The no-UI gate degrades into a rubber stamp | proposals are files edited in git — diffable, reviewable, and a real gate surface |
| Trusting output before it is trustworthy | the human gate is already in the design; the risk is only in ceasing to exercise it |

## Options considered

- **Build the full spine, then use it** — rejected: gates nobody has exercised,
  and no feedback until the end.
- **Start with the PRD assistant** — rejected as the *first* step: drafting
  prose is the cheap part, and the PRD pipeline needs a gate engine and a lint
  runner that step 1 produces as a by-product.
- **Wait for the UI** — rejected: the UI is the slowest surface to build and
  the least necessary for a single operator.
- **Bootstrap CLI-first from the decision pipeline** — **chosen.**

## Consequences

- §5's CLI deferral is reversed; the CLI is specified as an adapter.
- New requirements: the model declaration, typed criterion shapes, and the
  no-unvalidated-agent-output rule.
- The fleet's 28 decision records become Binnacle's first real workload, which
  also makes them queryable for supersession and precedent.
- Some repos' decision records need mapping into the Binnacle shape; Meridian's
  six already carry it.
- Component specs are written in sequence order rather than layer order.

## Revisit trigger

If extraction quality proves poor enough that proposals are rewritten wholesale
rather than adjusted, the authoring ban in FR-1.14 is the first thing to relax.
If the CLI becomes a second implementation rather than an adapter — logic
appearing in it that the router lacks — that is a layering violation to fix,
not a reason to re-decide this.
