---
id: "DEC-0004"
title: "Binnacle and Portolan are embedded modules, not services"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:binnacle, component:portolan]
---

# DEC-0004 — Binnacle and Portolan are embedded modules, not services

> **Partially replaced 2026-11-07 by Portolan `FLEET-0001`; the replaced ruling is rule 1's
> "three schemas".** With one store, there are two embedded
> modules rather than three parties: Meridian embeds Binnacle, which now holds the
> document and entity graph too. The boundary rules below still apply — reach a module
> only through its client class, no shared transactions, Meridian owns the pool, migrations
> per module, and one attestation site — but rule 1's "three schemas" becomes two
> (`meridian`, `binnacle`), and the cross-schema-join prohibition applies to that pair.

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:meridian · component:binnacle · component:portolan |
| evidence refs | binnacle `BinnacleConfig` (dsn XOR pool) · binnacle-router (mountable REST surface) · portolan packages (core/router/contract) · binnacle `postgres_store.py` (hardcoded pool `max_size=4`) |

## Scenario

Binnacle and Portolan are separately-packaged libraries, each with a core and
a mountable router. For the MVP, should Meridian run them as separate services
or embed them in its own process?

## Outcome

**Embedded modules in Meridian's process, for the MVP.** One process, one
database, three schemas. The scale does not require separation, and both are
already built as libraries whose routers mount into a host.

Topology is not custody: [DEC-0003](DEC-0003-separate-custody-no-projection.md)
stands unchanged. The boundary rules below are what keep it true once the
network boundary is gone.

## Reasoning

- **The scale does not require separation.** Separate services now would mean
  three deployments and an auth story each, for nothing.
- **Both are already built for embedding.** Binnacle and Portolan are
  libraries whose routers mount into a host.
- **Embedding removes the network boundary, so the rules replace it.** In one
  process on one database, a cross-schema join is one keystroke away; the
  boundary rules below are what keep custody separate once the network
  boundary is gone.
- **The exit stays cheap.** Both routers already exist, so if scale ever
  demands separation, constructing the two clients in one place makes
  swapping an in-process client for an HTTP client a constructor change.

## Boundary rules (normative)

1. **One database, three schemas** (`meridian`, `binnacle`, `portolan`), no
   cross-schema foreign keys and **no cross-schema joins**. In one process on
   one database, a query joining Binnacle's `decisions` to Portolan's `node`
   is one keystroke away — and it is the merge DEC-0003 refused, arriving
   through the query planner.
2. **Reach a module only through its client class.** Meridian imports
   `binnacle_core.Binnacle` and Portolan's equivalent, never their `adapters`
   packages — bypassing the lifecycle engine bypasses every invariant it
   enforces. This MUST be an import-linter contract in Meridian, not a
   convention; all three repos already run import-linter.
3. **No shared transactions across modules.** Binnacle's engine owns one
   transaction per act and opens it with `SELECT … FOR UPDATE`; wrapping or
   nesting it breaks that discipline. Compose across modules with eventual
   consistency and idempotent steps instead.
4. **Meridian owns the pool and passes it in.** Binnacle hardcodes
   `min_size=1, max_size=4` when it builds its own pool, and that is not
   exposed through its config. A single blueprint gate fans out to Binnacle
   reads, Portolan reads and an LLM call; several documents at once will
   exhaust four connections. Meridian MUST pass its own sized pool via the
   `pool` parameter rather than handing over a DSN.
5. **Migrations stay per module.** Meridian invokes each module's `migrate()`;
   it does not build a unified runner. Each module owns its schema and its own
   yoyo set.
6. **Actor attestation is constructed in exactly one place.** Meridian
   authenticates the human and builds `Actor("human", …)` in a single function
   derived from the authenticated session, never assembled at call sites. In
   process there is no network boundary to stop a bug from presenting an
   agent-initiated action as human, and that is the one invariant Binnacle
   cannot defend for itself.

## Consequences

- Meridian hosts **one MCP surface** over all three modules rather than three.
  FR-4.2's "Portolan's MCP surface" is amended accordingly: the surface is
  Meridian's, serving Portolan's data.
- "Manageable through Meridian" (promotion, curation, registry changes) means
  Meridian carries both systems' authority semantics, so real identity is on
  the MVP's critical path rather than deferred — Tailscale-restricted network
  first, SSO later, not Google (operator works from China).
- The fused-gate rule still applies without projection: a decision ratified at
  a Meridian gate is not separately approved in Binnacle's queue.
- One dependency resolution for the whole process; module pins must stay
  mutually compatible.
- The exit stays cheap. Both routers already exist, so if scale ever demands
  separation, constructing the two clients in one place makes swapping an
  in-process client for an HTTP client a constructor change.

## Options considered

- **Separate services now** — rejected: no scale requirement, three
  deployments and an auth story each, for nothing.
- **Embedded modules with explicit boundary rules** — **chosen.**
- **Embedded and merged** (one schema) — rejected in DEC-0003.

## Revisit trigger

When a module's load profile diverges enough that it needs its own scaling or
its own availability envelope — or when Meridian moves to the cloud while
execution stays local, which DEC-0002 already names as its own revisit
condition.
