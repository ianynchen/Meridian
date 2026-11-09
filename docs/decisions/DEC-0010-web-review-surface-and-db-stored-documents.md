---
id: "DEC-0010"
title: "The web review surface replaces the CLI as the MVP surface, and documents are DB-stored from the start"
status: accepted
date: 2026-11-09
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:meridian-web, component:binnacle, concept:bootstrap]
supersedes:
  - {id: "DEC-0008", part: "the CLI-as-MVP-surface ruling; the artifacts-are-files ruling, for documents only (decision records stay on files); and Portolan v0 as the control case"}
---

# DEC-0010 — The web review surface replaces the CLI as the MVP surface, and documents are DB-stored from the start

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | sequencing session 2026-11-09 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-09 |
| subject refs | component:meridian · component:meridian-web · component:binnacle · concept:bootstrap |
| evidence refs | [DEC-0008](DEC-0008-bootstrap-and-cli.md) · [DEC-0009](DEC-0009-node-tier-in-mvp.md) (Node tier is in the MVP) · binnacle ADR 0002 §"Status of the implementation" (partial replacement shipped) · FLEET-0001 (Portolan-the-component no longer exists) · portolan `docs/ideas/fleet-bootstrap-sequencing.md` |

## Scenario

DEC-0008 ruled CLI-first with every artifact a file, on two assumptions that
have since moved. First, the UI was the slowest surface and the least necessary
— but DEC-0009 subsequently put the Node tier (`meridian-web`) into the MVP, so
a thin web surface no longer carries the full cost DEC-0008 priced in. Second,
the operator was assumed indifferent to the surface — but the owner is not:
a CLI is a surface the owner will not enjoy using daily, and a self-hosted tool
whose only user avoids it fails the bootstrap in a different way than slow
delivery does.

Separately, DEC-0008's control case — Portolan v0 — named a component that
FLEET-0001 has since dissolved: Portolan is now the system, not a component
with a PRD of its own.

## Outcome

**Three rulings of DEC-0008 are replaced; everything else stands.**

### Ruling 1 — The MVP surface is a minimal web review surface, not the CLI

The first surface is `meridian-web` doing exactly four things: list documents,
render one, show a proposed revision as a diff, and accept/reject it. It is a
**review** surface, not an authoring editor — the BlockNote editor and the
OT-vs-Yjs spike (OQ-1) stay deferred. Authoring remains agent-driven through
the pipeline.

The CLI returns to being deferred. DEC-0008's layering constraint transfers
intact: the web surface is an adapter over the same application layer as the
router (DEC-0009 rule 2 already binds it — no gate logic, no lint logic, no
data access beyond the Python API).

### Ruling 2 — Documents live in the `meridian` schema from the first step

DEC-0008's "every artifact is a file with durable ids" is replaced **for
documents**: PRDs, FRDs, blueprints and work orders are rows in the `meridian`
schema (document, revision, `content_hash`, audit) from the first step, not
files later migrated. Ratification is an in-app accept recorded with its actor
and audit row, playing the role PR-merge played in DEC-0008's gate story.

Two boundaries on this ruling:

- **Decision records are exempt.** They remain markdown, authored in a PR,
  ratified by merge, ingested into Binnacle thereafter — DEC-0008's authority
  split stands for them unchanged. They are the one artifact where git-as-gate
  costs nothing, and their pipeline (step 1) is already built.
- **Documents are not Binnacle nodes in v1.** The `meridian` schema is their
  home; projection into Binnacle's graph remains the deferred outbox follow
  (DEC-0005, FR-5.5). Nothing here waits on the FLEET-0001 widening.

**Fallback, so the gate is never unexercised:** if the review surface slips
past its timebox, proposed revisions additionally render to markdown and are
gated via PR until it lands. The DB remains authoritative; the files are a
rendered mirror, not a second source.

### Ruling 3 — The control case is the Binnacle widening, not Portolan v0

The first normally-shaped workload through the pipeline is the FLEET-0001
Binnacle widening: its PRD, FRDs, blueprint and work orders are authored in
Meridian, and the widening is implemented from those work orders. This
preserves DEC-0008's overfitting defence (a second specimen beside Meridian's
own self-referential docs) with a workload that actually exists.

## What stands from DEC-0008

Named here so the boundary is explicit: the document model declared once as
data; deterministic checks over data, never prose; no agent output surfaced
before it passes its own checks; the decision pipeline as step 1 and its
sequence thereafter (now gated in the web surface rather than a terminal); the
decision-source registry with its exit triggers and detectors; cross-repository
decision identity; and authority-after-ingestion for decision records.

## Reasoning

1. **DEC-0009 changed the price.** DEC-0008 rejected "wait for the UI" when the
   UI was a deferred package; with `meridian-web` already an MVP package with CI
   from DEC-0009, the increment to a four-verb review surface is small.
2. **The operator is the product's user.** A single-operator tool that its
   operator avoids does not get dogfooded, and every downstream judgement
   (extraction quality, gate ergonomics) depends on daily use.
3. **DB-first removes a known migration.** DEC-0008's files were always headed
   into the `meridian` schema (revision + `content_hash` were specified for
   documents from the start); storing them there from day one deletes the
   pickup-and-reorganise step rather than scheduling it.
4. **The review surface is the gate, and the gate was the point.** DEC-0008's
   real requirement was a reviewable, diffable proposal with a human accept.
   A diff in a browser satisfies it as well as a diff in a PR.

## Options considered

- **Keep CLI-first as ruled** — rejected: sound at DEC-0008's prices, but
  DEC-0009 moved them, and the operator's stated preference is load-bearing in
  a single-operator product.
- **UI-led: build the authoring editor first** — rejected: DEC-0008's reasoning
  still holds against it; the editor is the slowest surface and OQ-1 is
  unresolved. Review-only is the 10x-simpler version that still closes the loop.
- **DB-stored documents via Binnacle nodes** — rejected for v1: couples the
  pipeline to the FLEET-0001 widening and re-creates the circularity this
  sequencing exists to avoid.
- **Web review surface, documents in the `meridian` schema, decisions stay on
  files** — **chosen.**

## Consequences

- PROJECT.md's "Meridian CLI — planned, the MVP surface" row is re-deferred;
  the MVP surface row points at `meridian-web`'s review views.
- The document-model declaration (step 2) is unchanged and remains next after
  decision ingestion; it is surface-agnostic by design.
- Step 1b (corpus ingestion into Binnacle) is unblocked and scheduled first:
  binnacle ADR 0002's partial-replacement support has shipped in binnacle-core.
- An in-app ratification needs defined semantics (status transition + audit
  row + actor); this lands with the document schema, and DEC-0009's rule 1
  governs whose act it is recorded as.
- The Tradewind observability wrapper (logging via `on_event`, usage via
  `tw.usage()`) is built as a Meridian-side module, not a Tradewind change;
  promotion to a shared package waits for a second consumer asking.

## Revisit trigger

If the review surface's four verbs accumulate authoring features one accept at
a time — inline editing, section manipulation — that is the editor arriving
unplanned: stop and run OQ-1's spike instead of growing it by accretion. If
hand-editing proposals in the DB becomes routine because review-only is too
coarse, pull the editor forward deliberately. If the markdown-mirror fallback
is still in use a month after the surface lands, the surface has failed its
purpose and the gate story needs re-deciding, not patching.
