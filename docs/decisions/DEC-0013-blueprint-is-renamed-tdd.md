---
id: "DEC-0013"
title: "Blueprint is renamed TDD (technical design document)"
status: accepted
date: 2026-11-15
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, concept:bootstrap]
---

# DEC-0013 — Blueprint is renamed TDD (technical design document)

## Context

The design document that sits between the FRD and the work order is called a
"blueprint" in the requirements, the architecture, the component specs, the
document-model declaration and the store. The owner wants the common name for
it instead.

## Decision

The owner's ruling (2026-11-15): "TDD is blueprint. Let's call it TDD, which
stands for technical design document. Rename blueprint to TDD."

1. **The document type "blueprint" is now "TDD" (technical design document).**
   Its place in the loop, its relation to FRDs and work orders, and its gate
   (FR-2.3) do not change. FR and section numbers stay the same.
2. **What changed:**
   - REQUIREMENTS, ARCHITECTURE, PROJECT, the component specs and the
     CHANGELOG say TDD. Each document expands it once: "TDD (technical design
     document)".
   - The document-type value is `tdd`: `STREAM_TYPES` in the domain, and the
     `document.doc_type` CHECK in the store (migration
     `0002-tdd-rename.py`, which also renames existing `blueprint` rows).
   - The document-model declaration gains v4: `goes_to: tdd` and the TDD
     wording in the FRD's Feature Summary guidance. v3 is frozen and keeps
     `goes_to: blueprint`; the loader accepts that retired name only for
     versions up to 3, so v1 to v3 still load.
3. **History is not rewritten.** Records DEC-0001 to DEC-0012 stay as ratified,
   migration `0001-authoring.py`, `v1.yaml` to `v3.yaml`, the delivered plans
   and `docs/software_factory_analysis.md` keep the word "blueprint". Wherever
   an earlier record says "blueprint", read TDD. No ruling
   in those records changes, so this record replaces none of them, whole or in
   part (see Reasoning).

## Reasoning

"TDD" is the name the owner uses for this document, and it says what the
document is. A rename needs no new design: the type keeps its meaning. A
frozen declaration version is the repository's way to record a change to the
document model (RUNBOOK, "Changing the declaration"), so the rename is v4 and
the stored revisions under v1 to v3 stay readable under their own rules.

A `supersedes` entry would be wrong here. It marks a ruling as replaced, and the
lint then asks every record that cites it (in any repository of the fleet) to be
re-reviewed against the replacement. Nothing was ruled differently; only a word
changed. This record is the mapping instead: read TDD for "blueprint".

## Options considered

- **Edit v3 in place.** Rejected: a merged declaration version is frozen, and
  the freeze test pins its hash.
- **Rewrite the earlier records.** Rejected: ratified records are history; the
  mapping is recorded here instead.
- **Partially supersede DEC-0001, 0004, 0005, 0007, 0008 and 0010 by wording.**
  Rejected: tried, and the decision lint then flags `portolan:0002`, which cites
  DEC-0001, for a review of a ruling that did not change.

## Consequences

- New documents and revisions record `declaration_version` 4.
- A database that holds `blueprint` rows is migrated by `0002`; no document
  of that type exists in the MVP yet, so the update is a no-op in practice.
- "TDD" also names test-driven development in this industry. In Meridian's
  documents it means the technical design document; the expansion is given
  on first use in each document.

## Revisit triggers

- A second use of the abbreviation "TDD" in the same codebase makes the
  two meanings collide in code or in an agent's instructions.
