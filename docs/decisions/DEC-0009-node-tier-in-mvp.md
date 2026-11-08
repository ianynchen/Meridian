---
id: "DEC-0009"
title: "A Node tier is in the MVP, as a presentation tier that cannot attest"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:meridian-web, concept:attestation]
---

# DEC-0009 — A Node tier is in the MVP, as a presentation tier that cannot attest

Recorded in Binnacle's decision shape (FR-1.1) so it can be ingested verbatim
once Meridian↔Binnacle integration exists.

| Field | Value |
|---|---|
| domain | architecture |
| source | design session 2026-11-06 (human decision, agent-drafted record) |
| actor | human:ianynchen |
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

### Rule 1 — Node may authenticate; Python never accepts an asserted kind

**Amended 2026-11-06.** This rule first required a user-bound assertion Node
could not forge. That was stricter than the threat warrants for a
single-operator MVP, and it is replaced by the narrower requirement below.

`meridian-web` MAY own the authentication flow and mint an internal token for
`meridian-router`. Two properties must hold:

1. **The token's human-ness is derived, never asserted.** A token may stand for
   a human only because a human authentication event produced it. Python
   derives the `Actor`'s kind from the token's provenance; it MUST NOT read a
   `kind` (or user id) that the caller supplied. A service token meaning "trust
   me, this is a human" is forbidden; a token that could only exist because a
   human logged in is fine, whoever minted it.
2. **Agent traffic never travels on a human credential.** Agents authenticate
   with their own credential and resolve to `agent:<id>`. No server-side call
   made while rendering may carry the operator's credential into work the
   operator did not request.

Resolution still happens in exactly one place,
`meridian.application.identity` (DEC-0004 rule 6). Deployment additionally
binds `meridian-router` to deny external connections, so the Node tier is the
only ingress — defence in depth against the perimeter threat, which is a
different threat from this rule's.

**The threat this addresses** is not an external attacker; it is custody of the
claim "a human did this." Binnacle's audit trail is valuable because it cannot
lie, and a false entry is undetectable precisely because it is internally
consistent. Network isolation does not help, because both realistic causes —
a session defect and agent traffic on a human credential — are inside the
perimeter.

**What makes it testable:** a request on the agent path cannot produce a human
`Actor` regardless of what it claims. That is an architecture test, not a
convention.

**Why this is proportionate.** With one human operator a session mix-up is not
a reachable failure, so the residual risk is small and the stricter design
bought little. What survives is the part that is cheap and load-bearing:
Python deriving kind rather than believing it.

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

The working formulation: **Node may pass bytes through; it may not interpret
them into decisions.** Two consequences of SSR specifically, since rendering
server-side necessarily means fetching server-side:

- **An SSR fetch carries the end user's credential, never a service
  credential.** Rendering "as the service" would attribute the resulting reads
  and writes to the wrong actor — Rule 1's provenance problem arriving through
  the render path rather than the agent path. Benign with one operator, and a
  habit worth forming before there are two.
- **Proxying is allowed; interpreting is not.** Streamed model output during a
  gate passes through the Node tier because `meridian-router` is local-only and
  Node is the sole ingress. Forwarding a stream is a pass-through, not data
  access. Parsing that stream to decide something — which findings to raise,
  whether a gate passed — would be.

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
- **A user-bound assertion Python validates, Node merely forwarding** — the
  rule as first written, now **deferred rather than rejected**. It is the
  natural shape once SSO arrives, since validating an IdP's ID token needs no
  key management of Meridian's own, and it is strictly stronger. It is not
  required while there is one human operator.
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
- Login may be owned by the Node tier; NFR-7's identity work is not enlarged
  beyond deriving kind from provenance and giving agents their own credential.
- Deployment binds `meridian-router` to local-only connections, so the Node
  tier is the sole ingress.
- A `meridian-web` dependency audit joins the architecture tests: no database
  driver, no direct module import.

## Accepted, and deliberately not hardened

**Impersonation against the API is a permanent property of exposing one, and is
accepted as a concern rather than an immediate threat** (owner, 2026-11-06).
Any API reachable by a caller can be called by a caller claiming to be someone
else; the answer is ordinary authentication, not architecture. For a
single-operator tool on a Tailscale-restricted network with
`meridian-router` bound to local-only connections, no further hardening is
warranted now, and its absence here is a decision rather than an oversight.

Worth keeping the two apart, since conflating them made this decision read as a
security argument when it is not one:

| | Problem | Status |
|---|---|---|
| **Authentication** | a caller may claim an identity that is not theirs | generic, permanent, answered by tokens plus network restriction; accepted as non-urgent |
| **Provenance** | correctly-authenticated agent work recorded as a human act | specific to this record's meaning; answered by Rule 1's two properties and one architecture test |

The second is not an attacker problem. Nobody spoofs anything: an agent holds a
valid agent credential and is not lying about being an agent. The defect is a
credential travelling into work its subject did not request — authentication
working perfectly while the record is wrong, undetectably, because it is
internally consistent.

## Revisit trigger

If the Node tier accumulates logic the Python API does not have — the signal is
a bug fixable in either place — Rule 2 has failed, and the fix is to move the
logic down, not to accept two implementations. If a third client surface
appears, reconsider the reverse-proxy shape so identity is terminated once.
