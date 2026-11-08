---
id: "DEC-0006"
title: "Meridian builds the UI for the MVP; module UIs are a later option"
status: accepted
date: 2026-11-06
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:binnacle, component:portolan]
---

# DEC-0006 — Meridian builds the UI for the MVP; module UIs are a later option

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
| evidence refs | binnacle `packages/binnacle-ui` (React + Vite library scaffold, 49 lines, Placeholder only) · this repo NFR-2 (BlockNote + Mantine) · [DEC-0004](DEC-0004-embedded-modules.md) (Meridian is the attestation point) |

## Scenario

Binnacle already carries a `binnacle-ui` package, and Portolan could carry an
equivalent. Each could plausibly run standalone or be embedded in Meridian's
shell. Meanwhile Meridian is the portal
([DEC-0003](DEC-0003-separate-custody-no-projection.md)) and needs decision and
graph views in its MVP. Who builds the UI?

## Outcome

**Meridian builds the UI for the MVP.** Module-owned UIs remain a deliberate
later option — each module may eventually carry a UI that runs standalone *or*
embeds in Meridian — but none is on the MVP path. `binnacle-ui` stays parked at
its current scaffold; no Portolan UI package is created yet.

## Reasoning

1. **Nothing is lost by waiting.** `binnacle-ui` is 49 lines — toolchain plus a
   Placeholder. Parking it costs nothing, and building it now would mean
   designing a component contract against a portal shell that does not exist.
2. **One UI is the shortest path to a usable portal.** The MVP's value is the
   document pipeline with decisions reachable beside it; two codebases and an
   embedding contract buy nothing yet.
3. **The seam is already the right shape**, so the option stays open cheaply:
   `binnacle-ui` is a Vite **library** build emitting types, with only `react`
   and `react-dom` as dependencies. Meridian's NFR-2 stack (BlockNote +
   Mantine) is React-based, so a component library is consumable later without
   a second runtime.

## Constraints that keep the later option cheap (normative when a module UI is built)

- **Component library, never an application.** No router, no app shell, no
  global providers assumed; Meridian owns layout and navigation.
- **No second design system.** A module UI either aligns on Mantine or ships
  presentational components with styling injected. Two design systems in one
  bundle is the failure mode this constraint exists to prevent.
- **Data access is injected.** Standalone operation goes through the module's
  router over HTTP; embedded operation receives a client from the host. The UI
  MUST NOT assume a base URL or construct its own transport.
- **A module UI never constructs an `Actor`.** Meridian authenticates the
  operator and builds the attesting actor in exactly one place (DEC-0004 rule
  6); an embedded UI receives it. Authority must not be re-derived at the view
  layer.
- **No global singletons** — state is owned by the host, so two module UIs can
  coexist in one page.

## Options considered

- **Modules own their UIs now, Meridian composes them** — rejected for the
  MVP: an embedding contract designed against a non-existent shell, two
  frontends to keep coherent, for no MVP value.
- **Meridian builds the UI; module UIs deferred with the seam recorded** —
  **chosen.**
- **Decide module UIs are never built** — rejected: standalone Binnacle is a
  real use (it is a library others can embed), and foreclosing it buys nothing.

## Consequences

- Meridian's UI covers the document pipeline plus read-and-manage views over
  both embedded modules, within NFR-7's identity requirement.
- `binnacle-ui` is marked parked in Binnacle's PROJECT.md, not deleted.
- No Portolan UI package is created; Portolan v0 (DEC-0005) is API-only.
- If a module UI is later built, the constraints above apply, and Meridian's
  shell is the integration point rather than an iframe.

## Revisit trigger

When a module needs a surface Meridian does not want to carry — for example
Binnacle used standalone by a team that has no Meridian — or when Meridian's
UI grows a module-specific area large enough that it would be better owned and
versioned beside that module's API.
