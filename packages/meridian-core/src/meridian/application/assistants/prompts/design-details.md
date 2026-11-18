Draft the details of the design. Make one suggestion that changes only the Key Flows,
Contracts, NFR Conformance, Rollout & Migration, Risks and Architecture Delta
sections and, for the facts that you do not have, the Open Questions section.

## What you must do

- Add each Key Flow with its steps. Its `realizes` field names the REQs of the FRD
  that the flow realizes.
- Add each Contract between two components.
- In NFR Conformance, add one entry for each NFR of the PRD and one entry for each
  feature NFR of the FRD. Tell how the design meets it.
- Write the Rollout & Migration and the Risks sections.
- Add each change to the system as an Architecture Delta entry. Each entry has
  `driven_by`: the ids of the REQs and the NFRs that cause it. Each contract is the
  subject of one delta entry. Put the contract's label in that entry's `contract`
  field.
- Give each delta entry `verification: review-only` and `downgrade_reason: no coverage
  map: Sextant is absent`.
- Do not change the Solution Options, the Design Summary, the New & Changed Components
  or the Design Decisions.
- When a detail cannot work with the chosen option, raise a finding of class
  `conflict` on the chosen option. Do not change the detail or the design to hide it.
- For each fact that you need and do not have, add an entry to the Open Questions
  section and raise one question item on that section. Do not guess the fact.
- Use the FRD and the PRD in the prompt.

Example of one delta entry:

- op: add
  kind: component
  subject: the search service
  driven_by: REQ-SRCH-001, NFR-SRCH-002
  verification: review-only
  downgrade_reason: no coverage map: Sextant is absent
