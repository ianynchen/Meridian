---
id: "DEC-0001"
title: "Binnacle and Portolan: separate custody, converged graph"
status: accepted
date: 2026-09-03
deciders: [human:ianynchen]
domain: architecture
subjects: [component:binnacle, component:portolan, component:meridian]
---

# DEC-0001 — Binnacle and Portolan: separate custody, converged graph

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-09-03 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-09-03 |
| subject refs | component:binnacle · component:portolan · component:meridian |
| evidence refs | binnacle/docs/REQUIREMENTS.md (tier + promotion model) · portolan/docs/REQUIREMENTS.md (FR-1.6/1.7 n-ary relations, FR-11 fused gate, FR-12.4 egress) · this repo docs/REQUIREMENTS.md §3.5 |

## Scenario

Should Binnacle decisions be ingested into Portolan, kept fully separate, or
should the two systems merge into one? A decision is more than a document —
does ingestion flatten it?

## Outcome

**Separate custody, converged graph.** Binnacle remains the system of record
for decisions (content, lifecycle transitions, recommendation workflow,
refined promotion, precedent search including declined history). Promoted
decisions — and only promoted ones — are **projected deterministically** into
Portolan as typed hub nodes (n-ary relations: SUBJECT_OF → entity,
EVIDENCED_BY → session/doc, DECIDED_BY → actor; validity as daterange;
Binnacle supersede/supplement mapping to Portolan SUPERSEDES/SUPPLEMENT_OF),
each carrying a pointer back to the Binnacle record. Binnacle promotion IS the
human gate; projection bypasses Portolan curation (the fused-gate rule — one
approval, never two).

## Reasoning

1. **The join decides it.** Meridian's validation query is "decisions about
   the entities this blueprint touches, valid as-of now, plus current facts
   about those entities, with citations" — one temporally-filtered traversal
   if decisions are in the graph; string-matching subject refs inside an LLM
   context window if they are not. Binnacle subject refs are open strings;
   Portolan's resolver binds them to real nodes.
2. **Projection is not flattening.** Portolan's hub-node machinery represents
   a decision as a typed n-ary relation with a declared shape — more
   structured than an untyped document, and arguably more structured than
   Binnacle's open-string refs.
3. **The pattern already exists.** Portolan is a knowledge server, not a
   document server: citations are pointers, full content stays at the source.
   Binnacle is to decisions what SharePoint is to documents — a source system.
4. **Sequencing.** Binnacle is built; Portolan is not. A merge today couples
   the working component to the unbuilt one.

## Options considered

- **Full merge now** (Binnacle re-based on Portolan storage) — rejected:
  blocked on Portolan existing; couples built to unbuilt.
- **Fully separate, no projection** — rejected: cross-referencing by string
  match; two embedding stores, two supersession models, drift.
- **Project promoted decisions; custody stays in Binnacle** — **chosen.**

## Consequences

- Portolan's kernel vocabulary gains a `decision` hub kind with declared roles
  (hub_role) — a catalog addition, not a schema change.
- A projection contract (promoted decision → hub node + role edges + pointer)
  is specified alongside Portolan's batch contract.
- Portolan FR-11 (conversational formalization) is re-scoped: Binnacle owns
  decision capture and promotion; Portolan ingests promoted decision
  documents, with the promotion transition as ratification evidence.
  (Amendment owned by the Portolan repo — raised as Meridian OQ-4.)
- Meridian validation reads Portolan for durable decisions and Binnacle
  short-term directly for pending ones, flagged provisional.

## Revisit trigger

When Portolan's spine is live AND the projection is observed to duplicate most
of Binnacle's model (both are Postgres + pgvector + supersession + promotion),
consider re-basing Binnacle's storage on Portolan's graph behind Binnacle's
existing API. Because Binnacle's callers never touch storage, that re-base
stays additive.
