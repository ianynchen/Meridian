---
id: "DEC-0014"
title: "Feature extraction applies a split rule and a merge rule"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:frd, concept:prd]
---

# DEC-0014 — Feature extraction applies a split rule and a merge rule

## Context

DEC-0007 makes one FRD for each accepted feature node, and its test is that
a feature has **its own acceptance criteria and its own TDD** (technical
design document) (FR-1.14a). The owner asked: "I don't think we need each
feature to have its own document, do we?" The answer depends on the size of
a feature, and the DEC-0007 test says what a feature must have, but not
where one feature stops and the next one starts.

8090's requirements writing guide gives two rules for that boundary
(<https://docs.8090.ai/opinions/requirements-writing-guide>, read
2026-11-16).

## Decision

The owner's ruling (2026-11-16): "Yes, put these rules in to the prompt,
let's record it so we don't lose them, the split and merge on feature, and
keep DEC-0007 with the split and merge rules."

1. **DEC-0007 stays as it is.** One FRD for each accepted feature node; FRDs
   are flat; features are extracted, not authored.
2. **Feature extraction applies two rules** when the agent proposes the
   feature set, and when it suggests a split or a merge of proposed features
   (FR-1.14b). The words are 8090's:
   - **Split** two capabilities into separate features when "each feature
     delivers value independently, or different roles own the work".
   - **Merge** them into one feature when "the requirements break without
     each other, complete one task together, or fit naturally into one
     sentence".
3. **The rules are in the extraction prompt** (the agent's instructions),
   beside the FRD test of FR-1.14a. A proposed feature must pass the FRD
   test; the two rules then set its boundary.

This record adds to DEC-0007 and replaces no ruling in it, so it supersedes
no record (the same reasoning as DEC-0013).

Example: for a search product, "save a search", "rename a saved search" and
"delete a saved search" break without each other and complete one task
together, so the merge rule makes them one feature, "Saved searches", with
three requirements in one FRD. "Search alerts" delivers value without saved
searches, so the split rule keeps it a separate feature with its own FRD.

## Reasoning

The concern was too many small FRDs. The DEC-0007 test alone does not stop
the agent from proposing "rename a saved search" as a feature, because a
small function can still have an acceptance criterion. The merge rule stops
that. The split rule stops the opposite failure, the mixed FRD that DEC-0007
was made to prevent. Both rules are judgement, not structure, so they belong
in the agent's instructions, and the operator's confirmation of the feature
set (FR-1.14) is the check. The PRD's Grouping & Sequencing entries
(FR-1.14d) are input to the same judgement: a "requires" entry between two
goals does not by itself mean "break without each other".

## Options considered

- **No sizing rules; the DEC-0007 test only.** Rejected: it leaves the
  boundary to the agent's habits, and the owner saw the risk of too many
  documents.
- **One FRD for each PRD, or one FRD for a group of features.** Not
  adopted: DEC-0007 stays.
- **8090's third rule, "nest"** (a child feature under a parent). Not
  adopted: FRDs are flat (DEC-0007 ruling 1).

## Consequences

- FR-1.14a names the two rules and this record.
- authoring-pipeline.md records the rules as a decision for piece 6; the
  extraction prompt carries them in these words when that piece is built.

## Revisit triggers

- The operator often merges or splits the agent's proposed features by hand:
  the rules, or the way the prompt states them, are not working.
