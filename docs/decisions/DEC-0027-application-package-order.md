---
id: "DEC-0027"
title: "The application packages have one dependency order, checked in the gate"
status: accepted
date: 2026-12-16
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian]
---

# DEC-0027 — One dependency order for the application packages

## Context

import-linter checked `adapters → application → domain`. Nothing checked the order of the
packages inside `meridian.application`, and two pairs imported each other: `docmodel` with
`assistants`, and `systems` with `tickets`. To load the document checks, which are plain rules on
text, Python also loaded the module that runs Git for the agents.

## Decision

The packages of `meridian.application` have one order. A package imports only from the rows below
it, and packages in one row do not import each other.

```
development
tickets | assistants
authoring | systems
sweep
ingestion
docmodel | decision_lint
ports | identity | strict_yaml | trackers
```

The import-linter contract `application order` (`packages/meridian-core/pyproject.toml`) holds
it. The contract is `exhaustive`: a new package must get a place in the order, or the gate fails.

Two pieces of shared leaf code moved down: the text form of an evidence cite to
`application/docmodel/evidence.py`, and the tracker settings and issues link to
`application/trackers.py`.

The design: `docs/superpowers/specs/2026-12-16-application-package-order-design.md`.

## Reasoning

A cycle means that no package of the pair can be read, tested or changed without the other. Code
that checks the order stops a new cycle when it is written.

## Options considered

- **A: Move the leaf code down.** Adopted: it removes the cause, and only imports change.
- **B: Pass the functions in as arguments.** Not adopted: every caller of the checks would change,
  for a pure text function.
- **C: Accept the two imports in the contract (`ignore_imports`).** Not adopted: the two cycles stay.

## Consequences

- A branch that imports an old place gets an import error when it takes the new `main`.
