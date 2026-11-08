---
id: "DEC-0003"
title: "Binnacle and Portolan serve different pieces; no decision projection"
status: superseded
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:binnacle, component:portolan, component:meridian]
supersedes:
  - {id: "DEC-0001", part: "the projection ruling (promoted decisions projected into Portolan); DEC-0001's framing of Binnacle as the system of record stands"}
superseded_by: ["portolan:FLEET-0001"]
---

# DEC-0003 — Binnacle and Portolan serve different pieces; no decision projection

> **Superseded 2026-11-07 by Portolan `FLEET-0001` (one store, one vocabulary, and the
> naming scheme).** The separation this record defends is reversed: Portolan's design is
> built into Binnacle as one store, and Portolan becomes the name of the whole system.
>
> What was overtaken: this record's rejection of a *projection* — copies of decisions pushed
> into a second store — was right in its day, but with one store there is nothing to
> project into, so the ruling is moot rather than standing; the merge achieves its goal
> by a different route.
> Ids are native rather than corresponded, so Portolan decision `0004`'s
> `binnacle_ref_map` is unnecessary.
>
> What was wrong: the defence rested on the two systems needing differently-shaped
> relationship vocabularies — an open governed catalog for documents, a closed enum for
> decisions. Portolan's own decision `0002` defines exactly four relationship types and
> requires extraction to map into them, so both are closed sets deliberately extended.
> The distinction did not exist, and keeping them apart meant defining replacement,
> supplementation, definition and mention twice.

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:binnacle · component:portolan · component:meridian |
| evidence refs | portolan/docs/decisions/0002-v1-knowledge-vocabulary.md (the unsettled `decision` category) · binnacle/packages/binnacle-core (0.4.0, shipped) · portolan/packages (five scaffolds, unbuilt) |

## Scenario

[DEC-0001](DEC-0001-binnacle-portolan-separation.md) ruled that promoted
Binnacle decisions are projected deterministically into Portolan as typed hub
nodes, so that Meridian's validation query becomes one temporally-filtered
traversal. Should that projection be built?

## Outcome

**No projection. Each system serves a different piece.** Portolan manages
document and entity relationships; Binnacle manages decisions and business
rules (which are also decisions). Both are reached through Meridian, which
performs the join at the application level. Where a query needs to span both,
Portolan holds a **correspondence** between its node ids and Binnacle's subject
refs — never a foreign key inside Binnacle.

## Reasoning

1. **Portolan's own vocabulary rejected the projection's shape.** Decision 0002
   left this open: *"if the Binnacle projection joins the artifact category,
   `decision SUPERSEDES document` becomes legal while Binnacle itself permits
   only decision-to-decision."* Dropping the projection closes that; a merged
   or projected vocabulary would make the collision permanent. Hub nodes also
   have no other v1 instance, so the projection was Portolan's only reason to
   exercise an untested mechanism.
2. **The sequencing argument from DEC-0001 now points the other way.** Binnacle
   is 0.4.0 with 404 tests and a mountable router; Portolan is five empty
   package scaffolds. DEC-0001's own revisit trigger required "when Portolan's
   spine is live" — it is not.
3. **Separate custody preserves the diff.** Meridian's value is comparing
   intent with observation. Portolan holds derived, re-derivable facts;
   Binnacle holds governed intent behind a human gate. Collapse them and
   "what we decided" versus "what we observed" degrades from a custody
   boundary to a column value.
4. **In-process deployment ([DEC-0004](DEC-0004-embedded-modules.md)) already
   captured the integration benefit** — one process, one database, function
   calls — without paying the custody cost. Sync lag, the projection contract,
   and network hops all disappear without merging anything.

## Correspondence, not foreign key

Binnacle subject refs stay self-contained strings. Portolan maintains the
mapping `(ref_kind, ref_identifier) ↔ node_id` alongside its existing alias
machinery.

Putting Portolan node ids *inside* Binnacle refs was considered and rejected:
it would make Portolan the identity authority for Binnacle's data, impose a
hard ordering (no decision recordable until its entity exists in Portolan),
end Binnacle's standalone usability, and — decisively — point authoritative
data at derived data, so that re-extraction or entity retirement leaves the
governed record with dangling references. Dependencies must point toward the
stable component.

Consequences of the correspondence form: resolution is asynchronous and
optional; an unresolved ref is a valid resting state (Portolan already treats
unresolved mentions as first class); entity merges update the mapping, leaving
the decision record saying exactly what it said, which is also the better
audit answer.

## Options considered

- **Project promoted decisions into Portolan** (DEC-0001) — rejected: see
  reasoning 1–4.
- **Merge Binnacle into Portolan** — rejected. Write discipline is a property
  of a table, and Portolan's performance model depends on cheap bulk
  re-derivation while Binnacle's correctness model depends on `FOR UPDATE`
  serialisation and no post-insert content mutation. A merged schema can
  enforce both only by kind-predicated triggers, which converts Binnacle's
  invariant from structurally impossible to predicate-enforced-and-remembered.
  Note also that the fleet stays federated regardless: Sextant's facts live in
  DuckDB, so merging two of three stores does not deliver one query planner.
- **Node ids as Binnacle refs** — rejected: dependency inversion, above.
- **Separate custody with a Portolan-held correspondence** — **chosen.**

## Consequences

- Portolan gains the correspondence table and its maintenance (owned by the
  Portolan repo).
- Binnacle gains an optional multi-subject `relevant(subjects=[...])` form so
  an entity's whole ref set resolves in one query; N single-subject calls are
  correct until fan-out measures as a problem.
- Shared conventions are required where separate implementations would drift:
  one embedding model and dimension, and one as-of contract. Binnacle's
  `embedding_dim` is templated into its migration, so the convention is a
  config choice there, not a code change.
- Meridian's authoring UI SHOULD autocomplete subject refs from Portolan
  entities, so the string recorded is usually already canonical — a
  convenience that raises mapping hit rates without creating a dependency.
- Supersedes DEC-0001's projection ruling. DEC-0001's framing of Binnacle as
  the system of record for decisions stands unchanged.

## Revisit trigger

When queries appear in which decision or rule predicates must participate
*inside* a multi-hop graph traversal, and the application-level fan-out is
measured as the bottleneck. The move then is not a product merge but re-basing
Binnacle's storage on Portolan's graph behind Binnacle's unchanged client API,
with kind-predicated triggers carrying the write discipline — additive,
because Binnacle's callers never touch storage and import-linter enforces it.
