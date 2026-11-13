---
id: "DEC-0005"
title: "The MVP ships without Portolan; an ingestion outbox makes the follow safe"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:portolan, component:binnacle]
---

# DEC-0005 — The MVP ships without Portolan; an ingestion outbox makes the follow safe

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:meridian · component:portolan · component:binnacle |
| evidence refs | this repo FR-2.1 (grounding sources optional, degrade gracefully) · FR-5.1–5.4 (Portolan ingestion) · portolan/docs/REQUIREMENTS.md (twelve FR groups, none marked v1) · binnacle 0.4.0 shipped |

## Scenario

Portolan is unbuilt and its requirements span twelve FR groups at uniform
depth — a hybrid search subsystem, multilingual retrieval, VLM image
description, continuous watch with section-level change detection, staging,
catalog governance, hub nodes. Meridian's grounding and ingestion requirements
(FR-2.x, FR-5.x) depend on it. Does the MVP wait for Portolan?

## Outcome

**No. The MVP ships on Binnacle plus files, and Portolan is a fast follow.**
FR-2.1 already requires each grounding source to be optional and absence to
degrade gracefully, stating what could not be checked — that requirement is
the licence for this sequencing, not a workaround of it.

To make "fast follow" safe rather than hopeful, three obligations land in the
MVP (see the requirements amendments this decision carries):

1. **An ingestion outbox.** Every ratification appends an event to a Meridian
   outbox. With no Portolan mounted the outbox accumulates; when Portolan v0
   lands it is drained. The risk changes from "information was never captured"
   to "a queue has a backlog."
2. **Backfill asserts at ratification time.** Ingested facts take the
   document's ratification timestamp, never `now()`. Without this rule the
   whole pre-Portolan period collapses to a single assertion date and every
   as-of query over it is wrong — the one genuinely lossy failure, and it is
   free to prevent and expensive to repair.
3. **Mentions are structured records, not prose.** An unresolved `#mention` is
   stored with its surface form, block id, document, author and timestamp, so
   later resolution has the context the author had. Portolan already treats
   unresolved mentions as first class, so this hands it exactly what it needs.

## Reasoning

- **The requirements already permit it.** FR-2.1 requires each grounding
  source to be optional and absence to degrade gracefully, stating what could
  not be checked — the licence for this sequencing, not a workaround of it.
- **Waiting costs too much.** Portolan's full specification is quarters of
  work; the factory would deliver nothing meanwhile, and nothing would be
  learned about what grounding is actually needed.
- **Delay loses little.** Portolan is a derived store — late ingestion is
  delayed, not lossy. The documents, the decisions, the architecture deltas
  and Sextant's ACTUAL facts are retained regardless of when it arrives.
- **The three obligations cover what delay would otherwise lose.** Without
  them, timeline fidelity, mention context, and the enumerability of the
  subject-ref backlog are at risk. With the outbox, the risk changes from
  "information was never captured" to "a queue has a backlog."
- **The follow must be fast.** Cross-project conflict detection does not
  happen in the gap, and a conflict that ships in month two cannot be
  un-shipped.

## What delay cannot lose, and what it can

Retained regardless of when Portolan arrives: the documents themselves
(normalised markdown with block ids, ratified against a content hash), the
decisions (Binnacle, with refs, reasoning and transitions), the architecture
deltas (blueprint structured parts), and Sextant's ACTUAL facts, which are
regenerable from code by definition. Portolan is a derived store — late
ingestion is delayed, not lossy.

At risk without the three obligations above: timeline fidelity, mention
context, and the enumerability of the subject-ref backlog.

Genuinely unrecoverable, and the reason the follow must be fast:
**cross-project conflict detection does not happen in the gap** (FR-1.11's
dependencies-and-affected-components input). A conflict that ships in month
two cannot be un-shipped.

## Portolan v0 scope (the follow)

Deliberately thin — decision 0002's vocabulary and nothing more: `document`
and `section` nodes from the deterministic parser, entity extraction behind
the promotion gate, the four relationship types, the correspondence table
([DEC-0003](DEC-0003-separate-custody-no-projection.md)), and basic hybrid
search. Explicitly deferred: VLM image description, multilingual retrieval,
the watch subsystem, hub nodes and n-ary relations, catalog governance beyond
the seeded vocabulary. The detailed cut is owned by the Portolan repo and
derived from what this architecture actually asks of it on day one.

## Options considered

- **Wait for Portolan** — rejected: its full specification is quarters of
  work; the factory would deliver nothing meanwhile, and nothing would be
  learned about what grounding is actually needed.
- **Build a reduced document graph inside Meridian as a stopgap** — rejected:
  it would be Portolan, built twice, with the second one holding the data.
- **MVP on Binnacle plus files, with an outbox and a thin Portolan v0 follow**
  — **chosen.**

## Consequences

- The MVP is a working factory with no Portolan dependency: documents as
  normalised markdown with `mdid` markers, the deterministic lints,
  hash-recorded ratification, LLM review through Tradewind, decisions recorded
  and promoted in Binnacle, work orders to GitHub Issues.
- Blueprint gates run gap-aware: grounding against Binnacle decisions and
  Sextant facts, with Portolan absence reported rather than synthesised around
  (FR-2.1).
- Portolan v0's scope is derived from Meridian's ARCHITECTURE rather than
  specified speculatively.
- The outbox is a Meridian table from day one, with its drain path defined but
  unimplemented until Portolan v0.

## Revisit trigger

If the outbox backlog grows past the point where draining it is a single
reviewable operation, or if a shipped cross-project conflict demonstrates the
gap's cost, Portolan v0 becomes the priority over remaining MVP polish.
