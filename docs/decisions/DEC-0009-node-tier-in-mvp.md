# DEC-0009 — A Node tier is in the MVP, as a presentation tier that cannot attest

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:yining |
| confidence | high |
| valid_from | 2026-11-06 |
| subject refs | component:meridian · component:meridian-web · concept:attestation |
| evidence refs | this repo NFR-1 (Yjs/pycrdt, "one contained Node sidecar as fallback — never a second backend") · NFR-2 (BlockNote + Mantine) · NFR-7 (identity on the MVP path) · [DEC-0004](DEC-0004-embedded-modules.md) rule 6 (one attestation site) · [DEC-0006](DEC-0006-ui-ownership.md) |

## Scenario

The architecture first specified Node as a **build-time** dependency only:
`meridian-web` builds static assets that `meridian-router` serves, with no Node
process running. That was argued from attestation — a Node tier holding the
session becomes a second place that could mint an `Actor`.

The owner's judgement is that a static front end will not carry Meridian:
it is substantially a document-authoring and review product, and the Node
framework ecosystem — routing, SSR, and the Yjs/BlockNote collaboration path —
is where that work is cheapest.

## Outcome

**Node is in the MVP as a running presentation tier.** The attestation
invariant is preserved not by excluding Node but by denying it the ability to
attest, through three rules that are checkable rather than aspirational.

### Rule 1 — Python authenticates independently; Node cannot forge identity

`meridian-router` MUST be able to authenticate every request **without trusting
the Node tier**. The browser presents a verifiable assertion — a token signed
by the Python tier at login for the MVP, an SSO ID token later — and
`meridian-web` forwards it verbatim. Python validates it on every request and
resolves identity to an `Actor` in `meridian.application.identity`, the one
site DEC-0004 rule 6 names.

Explicitly forbidden: any header asserting a user id that Python accepts
because Node sent it. If Python's only evidence of identity is "the front end
said so", then the front end is an actor factory and Binnacle's central
guarantee is gone.

The property this preserves: a compromised or merely buggy Node tier can
**drop or garble** a request; it can never **elevate** one.

### Rule 2 — Node holds no application logic and no data access

The Node tier renders and routes. It MUST NOT contain gate logic, lint logic,
document mutation, or any direct data access: no database driver in
`meridian-web`'s `package.json`, no connection string, no embedded module. Its
only backend dependency is the generated OpenAPI client, and every mutation
goes through the Python API.

This is the same rule DEC-0008 places on the CLI — *an adapter, not a second
implementation* — and for the same reason: two implementations of the gate
pipeline would drift, which is the one-rule-two-homes defect FR-1.16 exists to
remove.

**Known tension, stated so it is not discovered by accident:** the most
idiomatic patterns in modern Node frameworks — server components and server
actions fetching data directly — are precisely what this rule forbids.
Following a framework tutorial will violate it. Server-side rendering is
permitted; server-side *data access* is not, beyond calling the Python API.

### Rule 3 — Types are generated, never mirrored

Unchanged from §6: the Node tier's request and response types are generated
from the OpenAPI document the Python tier emits.

## Reasoning

1. **The product is UI-heavy.** Authoring, review, threads, findings, diagrams
   and a decision browser are the surface, not an afterthought; the ecosystem
   that serves that best is worth a second process.
2. **It makes the collaboration follow-on cheaper, not harder.** NFR-1 already
   contemplated "one contained Node sidecar" for the Yjs path. With a Node tier
   present, Hocuspocus is a capability that tier gains rather than a new
   component to introduce — and OQ-1's spike gets easier to run.
3. **The attestation objection is answerable.** It argued against Node *holding
   the trust decision*, which Rule 1 prevents. Excluding Node was a sufficient
   defence, not a necessary one.
4. **Operational cost is modest and local.** Two processes on one host for a
   single operator, which the split python/web CI jobs already anticipate.

## Options considered

- **Static assets served by FastAPI** (the previous text) — rejected: cheapest
  for attestation, but the owner judges it insufficient for the product, and it
  makes the Yjs path a later new component rather than an extension.
- **Node as the only server, Python as a library behind it** — rejected
  outright: Python owns the embedded modules, the pool and the attestation
  site; inverting that would put Binnacle's guarantee behind a tier that cannot
  defend it.
- **A reverse proxy terminating identity and both tiers trusting it** —
  deferred: it works, and it is the natural shape if a third surface appears,
  but it adds a component for no MVP gain while Rule 1 holds.
- **Node as a presentation tier that cannot attest** — **chosen.**

## Consequences

- NFR-1's "never a second backend" is clarified rather than contradicted: the
  Node tier is not a backend, because Rule 2 denies it application logic and
  data access. A Node tier that acquired either *would* be the second backend
  NFR-1 forbids.
- `meridian-web` is an MVP package, not a deferred one; CI's web job builds,
  type-checks and tests it from the start.
- Two processes to run and supervise locally; a process manager enters the
  runbook.
- Login must mint a verifiable assertion in the MVP, which slightly enlarges
  NFR-7's identity work — it can no longer be satisfied by network trust alone.
- A `meridian-web` dependency audit joins the architecture tests: no database
  driver, no direct module import.

## Revisit trigger

If the Node tier accumulates logic the Python API does not have — the signal is
a bug fixable in either place — Rule 2 has failed, and the fix is to move the
logic down, not to accept two implementations. If a third client surface
appears, reconsider the reverse-proxy shape so identity is terminated once.
