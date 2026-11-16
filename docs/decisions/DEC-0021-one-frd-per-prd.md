---
id: "DEC-0021"
title: "One FRD for each PRD, with one section for each feature"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, component:meridian-web, concept:frd, concept:prd]
supersedes:
  - {id: "DEC-0007", part: "one FRD for each feature, and ruling 3's FRD instantiated from a feature node; the layer itself, flatness, one PRD, and 'features are proposed by the agent and confirmed by a human' stand"}
  - {id: "DEC-0014", part: "ruling 1 ('DEC-0007 stays: one FRD for each accepted feature node'); the split and merge rules stand and now guide feature items in the one FRD"}
  - {id: "DEC-0017", part: "all of it: the per-feature acts on feature nodes and the Draft FRD button for each node; features are now items in the one FRD"}
---

# DEC-0021 — One FRD for each PRD, with one section for each feature

## Context

DEC-0007 made one FRD for each feature, created from a confirmed feature node.
Its test for a feature is "its own acceptance criteria **and its own TDD**"
(technical design document), and FR-1.14d gives extraction the system's
architecture so that a feature boundary "respects the seams the system
actually has". In milestone 1 there is no architecture input, so the agent
guesses the boundaries. The milestone-1 design
([prd-frd-journey.md](../components/prd-frd-journey.md)) then needed
machinery between documents to correct those guesses: goal claims on feature
nodes, per-feature acts, and rules for an FRD whose feature is split, merged
or retired.

## Decision

The owner's rulings (2026-11-16): "I'm starting to think the multiple FRD
approach might not be a good idea. Maybe it makes more sense to create a
single FRD, one feature per section. Then break it down when we create the
work orders? As the feature grouping really depends on architecture as
well." Then: "One FRD per PRD with one section per feature, yes."

1. **Each PRD has exactly one FRD.** Its parent is the PRD. FRDs stay flat.
2. **Each feature is an item in that FRD** with a stable id (`FEAT-{prefix}-NN`),
   a name, a summary, the PRD goals it claims and the PRD passages it derives
   from. Each requirement (`REQ-…`) names its feature; acceptance criteria
   belong to requirements, as before.
3. **Features are still proposed by the agent and confirmed by the
   operator**, now as suggestions in the FRD (DEC-0020): extraction suggests
   the feature items, and the operator accepts or rejects each one, or adds
   one by hand. A split, merge, rename or removal is a change to the FRD,
   suggested by the agent through Revise or made by the operator; block
   identity rules apply (one part of a split keeps the id; a merge names the
   surviving id, FR-1.14b).
4. **The details come after the features.** Each accepted feature has a
   "Draft details" act: the agent suggests that feature's requirements and
   acceptance criteria.
5. **The FRD is ratified as a whole.**
6. **The cut into units of work happens later**, when the architecture is
   known: at the TDD and the work orders. Direction for that stage (not
   decided here): one high-level TDD for each PRD and FRD pair, and one or
   more low-level TDDs, each a separate document, for each component the
   high-level TDD names.

DEC-0014's split and merge rules now guide the agent's feature items in the
one FRD.

## Reasoning

Without architecture input, a cut into many documents is a guess, and the
machinery to correct guesses between documents costs more than it gives.
Inside one document, a split, merge or removal is an ordinary change with the
existing tools: block identity, suggestions, the program checks and the
review. Goal claims have one owner, the FRD. A PRD change affects one child.

## Options considered

- **Keep one FRD for each feature** (DEC-0007). Not adopted: the reasons
  above.
- **Low-level design as sections of one TDD.** Not adopted as the direction:
  at that stage the cut is known, designs change often during coding, and
  work on one component must not stop because another component's design
  changed.

## Consequences

- REQUIREMENTS FR-1.2, FR-1.13 and FR-1.14 to FR-1.14f are amended to this
  model; ARCHITECTURE §4 and §5.2a follow.
- The `feature_node` table and the `document.feature_node_id` CHECK are
  removed (migration 0003; no FRD exists yet). A PRD has at most one FRD.
- Declaration v5 restructures the FRD: a Features section of `FEAT-` items;
  a `feature` reference on each requirement and feature NFR.
- Accepted costs, to be decided at the TDD stage: with DEC-0016, any FRD save
  makes every TDD below it draft; and all features are ratified together.

## Revisit triggers

- The FRD for one PRD becomes too large for a review to read well.
- Waiting for all features to be ratified together delays TDD work.
