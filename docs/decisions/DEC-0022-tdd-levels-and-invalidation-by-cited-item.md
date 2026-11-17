---
id: "DEC-0022"
title: "High-level and low-level TDDs are separate documents; a low-level TDD goes draft only when an item it cites changes"
status: accepted
date: 2026-11-17
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:tdd]
supersedes:
  - {id: "DEC-0016", part: "rulings 1 and 2 for one parent and child pair only: a high-level TDD and its low-level TDDs, which follow ruling 2 of this record; every other parent and child pair keeps DEC-0016"}
---

# DEC-0022 — High-level and low-level TDDs are separate documents; a low-level TDD goes draft only when an item it cites changes

## Context

DEC-0021 gave a direction for the TDD (technical design document) stage, and
did not decide it: one high-level TDD for each PRD and FRD pair, and one or
more low-level TDDs, each a separate document, for each component that the
high-level TDD names. It also recorded a cost to decide at the TDD stage:
with DEC-0016, any parent save makes every child draft.

With separate documents, DEC-0016 makes any save of the high-level TDD put
every low-level TDD back to draft. The owner asked if one document with many
sections is better, and what common practice is.

The research is in
[tdd-structure-and-agent-help.md](../research/tdd-structure-and-agent-help.md)
§3.1 and §5.1. Every source separates two levels of design, but most keep
both levels in one document: the Rust RFC (guide-level and reference-level
explanation), the Kubernetes KEP (Proposal and Design Details), and arc42
(level 1 and level 2). BMAD keeps each level in a separate document; the
lower level inherits the upper level's decisions as "binding, read-only".
Spec Kit and Kiro mark only the affected parts of a plan when its input
changes.

## Decision

The owner's ruling (2026-11-17): "separate documents, and invalidation by
cited item - agree and record it as a decision".

1. **The high-level TDD and each low-level TDD are separate documents.** One
   high-level TDD for each PRD and FRD pair. One low-level TDD for each
   component that the high-level TDD names. The parent of a low-level TDD is
   the high-level TDD. DEC-0021's direction for these two levels is now
   decided.
2. **A save of the high-level TDD makes a low-level TDD draft only when the
   save changes an item that the low-level TDD cites.** An item changes when
   its block is changed or removed, compared with the high-level revision
   that the low-level TDD's ratification pins. A save that changes no cited
   item leaves the low-level TDD ratified.

Example: the high-level TDD names components C1 (API), C2 (worker) and C3
(store), and contract K1 between C1 and C2. The C1 and C2 low-level TDDs
cite K1; the C3 low-level TDD does not.

- A save changes the storage choice of C3: only the C3 low-level TDD is
  draft.
- A save changes K1: the C1 and C2 low-level TDDs are draft; C3 stays
  ratified.
- Under DEC-0016, either save makes all three draft.

## Reasoning

Separate documents let each component be ratified, and coded, without
waiting for the others. DEC-0021 already rejected low-level design as
sections of one TDD for this reason: "work on one component must not stop
because another component's design changed." Most public templates keep both
levels in one document, but they do not ratify one part of a document while
another part changes; Meridian does.

DEC-0016's rule, applied to this pair, would remove that gain: one edit to
one component in the high-level TDD would stop work on every component.
DEC-0016's own reason is that Meridian "cannot tell a typo from a large
change". Here Meridian can tell which change reaches which child: a
low-level TDD records the high-level items it cites, and Meridian already
checks each reference into a parent (`check_against_parent`, journey
slice 4). A change to an item that a child does not cite cannot change what
that child relies on.

## Options considered

- **One TDD with a section for each component.** Not adopted: an edit to the
  high-level part makes the whole document draft, and all components are
  ratified together, so one component's change stops all of them
  (DEC-0021).
- **Separate documents with DEC-0016's rule.** Not adopted: every
  high-level save makes every low-level TDD draft.
- **Separate documents, invalidation by cited item.** Adopted.

## Consequences

- DEC-0016 stays for every other parent and child pair: PRD and FRD, and,
  for now, FRD and high-level TDD (an open question for the TDD slice; see
  the research, Q5).
- A low-level TDD must record the high-level items it cites, so that ruling 2
  can find them. At least its component is cited.
- A new high-level item that a component must take up (for example, a new
  contract for C3) changes no item that C3's low-level TDD cites, so C3 stays
  ratified. The high-level side needs a check that each such item is claimed
  by a low-level TDD. It is designed with the low-level TDD slice.
- The low-level TDD slice designs how the state of a low-level TDD is
  derived under ruling 2. DEC-0016's derived-state rule (document-storage.md
  §6) does not apply to it.

## Revisit triggers

- A ratified low-level TDD is found out of date with the high-level TDD
  during coding, and the cause is a high-level change that ruling 2 did not
  reach.
