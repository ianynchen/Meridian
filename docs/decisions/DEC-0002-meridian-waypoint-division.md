---
id: "DEC-0002"
title: "Meridian owns the document pipeline; Waypoint owns execution supervision"
status: superseded
date: 2026-09-03
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:waypoint, component:tradewind]
superseded_by: ["DEC-0026"]
---

# DEC-0002 — Meridian owns the document pipeline; Waypoint owns execution supervision

> **Superseded 2026-12-09 by [DEC-0026](DEC-0026-meridian-runs-the-development-stage.md):** Meridian runs the development stage (coding, reviews, pull request, the owner's merge). Waypoint has no role in that flow.

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-09-03 (human decision, agent-drafted record) |
| actor | human:ianynchen |
| confidence | high |
| valid_from | 2026-09-03 |
| subject refs | component:meridian · component:waypoint · component:tradewind |
| evidence refs | waypoint/docs/REQUIREMENTS.md (NFR-1 integrity, NFR-5.4 local records, FR-2.2 function nodes) · waypoint/docs/workflows/01-delivery-spine.md · tradewind/README.md (backends) |

## Scenario

Meridian is Waypoint at larger scale — methodology, workflow, validation,
gating over documents. The only piece it does not handle is coding, which
Tradewind could invoke directly. Should Meridian absorb execution and retire
Waypoint?

## Outcome

**Keep the division.** Meridian owns the document pipeline and its gates;
Waypoint owns execution supervision of code work against a local working tree;
a ticket (work order) is the handoff; Tradewind is the invocation layer both
use. Implementation tickets run as Waypoint instances (delivery-spine plus a
Sextant-diff function node); Meridian consumes the outcome and never
supervises code work directly.

## Reasoning

1. **Invocation ≠ supervision.** Tradewind starts an agent; Waypoint is what
   keeps its work honest — findings that cannot slip, green-check function
   nodes, iteration caps, snapshot-frozen rules — all already built and
   verified against the local repo where code work actually happens.
2. **A hosted service driving local repo work through SDKs re-solves problems
   Waypoint has solved, worse** (working tree, test execution, artifacts are
   local).
3. **Economics.** Local Claude Code runs on the operator's subscription;
   hosted agents through Tradewind API backends bill per token. The local
   split is also the cheap configuration today.

## Options considered

- **Meridian absorbs execution now via Tradewind** — rejected: duplicates a
  built control plane; hosted-to-local supervision is awkward; API billing.
- **Meridian delegates to Waypoint via tickets** — **chosen.**

## Consequences

- Meridian FR-4.4: Meridian MUST NOT supervise code work directly.
- The PR-time Sextant diff gate is implemented as a Waypoint function node +
  gate + confirmation round, not as Meridian machinery.
- Waypoint's delivery workflows gain the Sextant-diff node (change owned by
  the Waypoint repo).

## Revisit trigger

When coding moves to the cloud as the norm — managed runners handling
implementation, hotfixes, RCA — headless API-billed supervised execution
becomes the requirement, and absorbing Waypoint's role into Meridian (or
running Waypoint itself in the runner) is re-decided on that evidence.
