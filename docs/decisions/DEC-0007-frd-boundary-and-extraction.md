---
id: "DEC-0007"
title: "The FRD boundary is own-ACs-own-blueprint; FRDs are flat and extracted"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:frd, concept:prd]
---

# DEC-0007 — The FRD boundary is own-ACs-own-blueprint; FRDs are flat and extracted

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | process |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:meridian · concept:frd · concept:prd |
| evidence refs | docs.8090.ai/modules/requirements (Product Overview vs Feature Requirements) · 8090.ai/blog/part-3-seven-properties-of-an-aligned-system · this repo docs/software_factory_analysis.md §1.2–1.3 · this repo FR-1.2, FR-1.10–1.12 |

## Scenario

The PRD/FRD split came from 8090's software factory, but the boundary was never
decided here — only inherited. Is the intermediate layer necessary at all, and
if so, what distinguishes an FRD from its PRD? Two defects forced the question:
FR-1.2 declared FRDs flat while FR-1.11 still carried a nested-feature
"parent/child split test", and nothing in the requirements said how an FRD
comes into existence.

## What 8090 actually does

They do not use the terms PRD or FRD. Their artifacts are **Product Overview**
— six documents (Business Problem, Current State, Product Description,
Personas, Success Metrics, Technical Requirements) — and **Feature
Requirements**, "one authoritative feature specification." Requirements "define
what the product should do and why, without prescribing how it is built", and
the handoff is explicit: "Feature Requirements describe product intent. Feature
Blueprints describe the technical design that delivers it." Their Feature
Requirements are hierarchical, parent to child.

They publish no features-per-product count, no per-document authorship rule,
and no failure-mode account of omitting the layer — so necessity is decided
here on its merits, not by citation.

## Outcome

**Keep the layer.** The boundary is **not specificity**, which is a slider that
settles nothing. It is:

> An FRD is a capability with **its own acceptance criteria and its own
> blueprint**. Anything lacking both belongs in the PRD or in another FRD.

Three further rulings:

1. **FRDs are flat.** An FRD's parent is a PRD, never another FRD — a
   deliberate divergence from 8090. Nesting multiplied by the
   one-blueprint-per-feature binding multiplies the cases every gate must
   reason about, for no MVP gain. Hierarchy stays available as an additive
   change.
2. **One PRD, not six documents.** 8090's Product Overview is six artifacts;
   FR-1.10 keeps one PRD with those sections. One document is one gate, which
   suits a single operator. Also a deliberate divergence.
3. **Features are extracted, not authored** (FR-1.14). An FRD cannot be
   created from a blank template; it is instantiated from a human-confirmed
   feature node that carries the PRD passages justifying it.

## Reasoning

Why the layer earns its place:

- **It is the unit of design.** A blueprint declares which FRDs it realizes.
  Without FRDs a blueprint either covers a whole product — too large to gate —
  or slices the PRD arbitrarily, and an arbitrary slice has no stable identity
  to reference.
- **It is where acceptance criteria live.** `AC-[PREFIX]-NNN.N` is the
  verification contract work orders cite by id and the PR gate checks. An AC
  belongs to a capability; product-wide ACs are meaningless.
- **It is the unit of change.** PRDs change rarely, features constantly.
  FR-5.3's stale-fact machinery wants small change units.
- **It is the granularity conflict detection needs.** FR-1.11's dependencies
  and affected components is what makes two in-flight features touching one
  service detectable — the capability §5 of the 8090 analysis identifies as
  structurally unavailable to a project-scoped platform.

Why extraction is the load-bearing half: the standing objection to a middle
layer is ceremony, and extraction removes the authoring cost, leaving only
review. It also converts the characteristic failure — the mixed document —
from something **detected** into something **impossible**, which is the same
move the fleet makes elsewhere (Binnacle defines no method that can mutate
content post-insert; Portolan's section nodes are parser-produced and never
reviewed). Validation catches what it remembers to look for; construction
cannot be forgotten.

## Options considered

- **Collapse FRDs into the PRD** — rejected: ACs lose their owner, blueprints
  lose a stable target, and change granularity becomes the whole product.
- **Collapse FRDs into blueprints** (feature intent stated inside the design) —
  rejected: it destroys the intent/design separation both 8090 and FR-2.3 rest
  on, and makes "what did we want" unanswerable once the design changes.
- **Keep nested FRDs as 8090 has them** — rejected for the MVP; additive later.
- **Keep flat FRDs, extracted, with the own-ACs-own-blueprint test** —
  **chosen.**

## Consequences

- FR-1.2 states flatness explicitly; FR-1.11's nested-feature split test is
  replaced by FR-1.14a's test.
- FR-1.14/1.14a/1.14b/1.14c add extraction, the test, identity disposition
  across split and merge, and FRD→PRD provenance with its coverage lint.
- Identity under restructuring becomes a real obligation: a split must name the
  surviving node id and divide the ACs, or the blueprint and ACs referencing it
  are orphaned. Same problem as block ids under FR-1.4, same answer — a named
  survivor, human-confirmed.
- A new product-level coverage lint joins FR-4.1b and FR-4.1c: every PRD
  requirement is claimed by at least one feature node.
- ARCHITECTURE gains a `feature_node` table and `document.feature_node_id`; an
  FRD with no node cannot exist, enforced by a NOT NULL constraint rather than
  by a check.
- The UI has no "new FRD" action. Creating a feature is a decomposition review.

## Revisit trigger

When a single feature's FRD repeatedly needs internal structure that cannot be
expressed without splitting it — at which point nesting is the additive change
FR-1.2 already anticipates. Or, if extraction quality proves poor enough that
humans end up rewriting proposed features wholesale, the authoring ban is the
first thing to relax.
