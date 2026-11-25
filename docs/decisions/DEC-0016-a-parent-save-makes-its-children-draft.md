---
id: "DEC-0016"
title: "A parent save makes its children draft"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:frd, concept:prd]
---

# DEC-0016 — A parent save makes its children draft

## Context

A document's state is derived, never stored
([document-storage.md](../components/document-storage.md) §6): a document is
ratified while its latest ratification covers its latest revision, and a
child's ratification pins its parent's ratification. §6 made a child draft
when its parent **re-ratifies**. So while a PRD had saved changes that were
not yet ratified, its FRDs still showed "ratified" against the older PRD.

## Decision

The owner's ruling (2026-11-16): "I want X. It can be a typo, or it can be
something big. There's nothing for us to tell. Stay on the safe side." (The
owner first chose the re-ratification rule, then changed to this one.)

1. **A child is ratified only while** (a) its latest ratification covers its
   own latest revision, (b) that ratification pins the parent's latest
   ratification, and (c) that parent ratification covers the parent's
   latest revision.
2. So **a parent save makes every child draft at once**, with nothing
   written to the children. A child cannot be ratified while its parent is
   draft.
3. **The work that a parent change starts runs at the parent's
   ratification**, not at each save: the program checks on each child and a
   `parent_changed` review request for each child
   ([prd-frd-journey.md](../components/prd-frd-journey.md) §7). A child
   cannot be ratified before then, so a review of text that is not final is
   wasted.

Example: FRD revision 2 is ratified against PRD revision 5. Saving the FRD as
revision 3, or saving the PRD as revision 6, makes the FRD draft at once,
whether or not it has open items.

## Reasoning

Meridian cannot tell a typo from a large change, so every parent change
counts. The state stays derived, so the rule needs no write and cannot
disagree with the data.

## Options considered

- **The child becomes draft when the parent re-ratifies** (storage §6 as
  written). Not adopted: a child shows "ratified" while its parent has saved
  changes that nobody agreed yet.

## Consequences

- `document-storage.md` §6 says "when a parent saves a new revision" in place
  of "when a parent re-ratifies".
- Work after the children (TDDs, work items, later) stops at each parent save
  until the parent and the children are ratified again. This is the price of
  the safe side.

## Revisit triggers

- Parent saves that change nothing of substance often stop work downstream.

## Amendment (2026-11-25): the upstream notice

The owner's ruling (2026-11-25), after the gap was found: the state is computed one level at
a time (the `document_state` view compares a document only with its direct parent), so a
PRD save made the FRD draft while the TDD and its low-level TDDs still showed "ratified",
with no warning.

4. **A document below a draft document gets a notice**, and its Ratify is refused, while any
   document above it is draft. The notice names the nearest draft ancestor. Example: after a
   PRD save, the TDD and each low-level TDD show "The FRD is draft until a change above it is
   ratified; this document may be out of date". The state of those documents does not change,
   and no review starts early: the `parent_changed` reviews still run one level at a time, at
   each Ratify (rule 3).
5. **Later, with work items** (owner, 2026-11-25): once work items exist for a document, a
   change to that document or to a document above it is locked. Not designed until work items
   are designed.
