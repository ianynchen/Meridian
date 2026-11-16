---
id: "DEC-0017"
title: "The operator settles each feature, and can add one"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, component:meridian-web, concept:frd, concept:prd]
supersedes:
  - {id: "DEC-0011", part: "ruling 2's Feature set row (accept or reject the proposed set as a whole; split, merge and rename by comment and Revise); every other ruling stands"}
---

# DEC-0017 — The operator settles each feature, and can add one

## Context

DEC-0011 ruling 2 let the operator accept or reject the proposed feature set
only as a whole, and ask for a split, merge or rename by comment and Revise.
The milestone-1 design ([prd-frd-journey.md](../components/prd-frd-journey.md))
first put buttons on each feature, and the review found that this went
against DEC-0011. The owner chose the buttons.

## Decision

The owner's ruling (2026-11-16): "I actually like B, where I get to make some
adjustments before starting on the details for each FRD. That's more
flexibility. I should also have the ability to add features that the agent
might have missed."

1. **Each proposed feature has Accept, Reject, Rename, Split and Merge.** A
   split or merge asks which feature id survives and how the PRD passages and
   goal claims divide (FR-1.14b).
2. **The operator can add a feature** that the agent missed (`origin =
   'manual'`), naming the goals it claims and the PRD passages that justify
   it (FR-1.14c).
3. **Accept does not start an FRD.** A separate **Draft FRD** button on an
   accepted feature starts it (DEC-0011 ruling 2's Draft FRD row stands).

## Reasoning

The operator adjusts the feature set before any FRD detail is written, with
no agent run for each small change. FR-1.14 already names accept, reject,
split, merge and rename as human acts, so the requirements do not change.
Adding a feature by hand still needs its provenance, so "features are
extracted, not authored" holds in what matters: no FRD exists without a
feature node that names its PRD passages and goals.

## Options considered

- **DEC-0011 as written** (the set as a whole; changes by Revise). Not
  adopted: each small change needs an agent run.
- **The set as a whole, plus a direct rename.** Not adopted: less
  flexibility than the owner wants.

## Consequences

- The features page and the core's feature-node acts implement 1 to 3.
- DEC-0014's split and merge rules guide the agent's proposals; the
  operator's acts are not limited by them.

## Revisit triggers

- Features added by hand are often missing passages or goals that the agent
  would have found.
