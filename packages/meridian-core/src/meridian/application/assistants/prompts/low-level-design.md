---
description: The note of a low-level-design run. It tells the agent to draft the design of one component in one suggestion.
version: 1
updated: 2026-11-22
hash: 64e66d7e5ccc
---
Draft the low-level design of one component. The Parent TDD link names the component
in its `component` field. The parent document is the TDD. Make exactly one suggestion
that fills the sections of this document. Put every change in it, also the changes to
many items and many sections. This rule replaces the rule "each suggestion is one
item". Do not change the Parent TDD link.

## What you must do

- Write one Design Summary item. It tells what the component does in this design. Its
  `realizes` field names the REQs that the TDD's item of this component realizes. Its
  `follows` field names each TDD Design Decisions item that binds this component. Name
  each TDD item by its full id.
- In Contracts (detail), add one item for each TDD contract whose `parties` name this
  component. Its `contract` field is the full id of the TDD contract.
- In Architecture Delta, add one entry for each TDD delta entry about this component.
  Its `parent_entry` field is the full id of that TDD entry. Write `op`, `kind`,
  `subject`, `driven_by` and `verification` again: they are required.
- For a change inside the component, add an Architecture Delta entry without
  `parent_entry`.
- Fill the Internal Structure, the Data Model, the Error Handling and the Risks
  sections from the TDD and the code.
- In NFR Conformance, add one entry for each NFR that the TDD's NFR Conformance gives
  to this component. Tell how the component meets it.
- When a local choice is not clear, add a Design Decisions item with the state
  `pending`. Fill `alternatives` with every alternative that you can find. Do not fill
  `choice` or `rationale`: the owner decides.
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- When the component's `op` in the TDD is `change`, read its code with the tools before
  you design it.
- When this document already has items, change them. Do not add a second item for the
  same thing.

Example of one delta entry that takes up a TDD entry:

- parent_entry: DELTA-SRCH-002
  op: add
  kind: component
  subject: the search service
  driven_by: [REQ-SRCH-001]
  verification: review-only
