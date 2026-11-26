---
description: The note of a design-details run. It tells the agent to draft the flows, contracts, areas, rollout, risks and delta of the design.
version: 2
updated: 2026-11-26
hash: d3310b1842b9
---
Draft the details of the design. Make one suggestion that changes only the Key Flows,
Contracts, NFR Conformance, Cross-cutting Concerns, Rollout & Migration, Risks and Architecture Delta
sections and, for the facts that you do not have, the Open Questions section.

## What you must do

- Add each Key Flow with its steps. Its `realizes` field names the REQs of the FRD
  that the flow realizes.
- Add each Contract between two components.
- In NFR Conformance, add one entry for each NFR of the PRD and one entry for each
  feature NFR of the FRD. Tell how the design meets it.
- In Cross-cutting Concerns, add one entry for each quality area. Take the mechanism
  from the decided Design Decisions and the components, and name the components that
  carry it. When the design does not touch an area, write 'Not affected: <reason>'.
  When an area needs a choice that no decision answers, raise a question item on
  Design Decisions and write no entry for that area. The owner's answer to that item
  starts an answer run, which writes the Design Decision and the area's entry. An area
  entry does not repeat an NFR Conformance 'how'.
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
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- Use the FRD and the PRD in the prompt.

Example of one delta entry:

- op: add
  kind: component
  subject: the search service
  driven_by: REQ-SRCH-001, NFR-SRCH-002
  verification: review-only
  downgrade_reason: no coverage map: Sextant is absent

## Evidence

Each statement about how the existing system works today cites its evidence inline, in
any field: `[evidence: <cite>]`, one cite in each marker. A Git cite is
`<remote>@<commit>:<path>`, with the lines `#L<a>-L<b>` when they help. Use the remote and
the commit of the source as the list of sources gives them, and cite only a file that
`read_file` or `search` returned to you in this run. Cite a Binnacle record by its global
id, `binnacle:<source>:<id>`, for example `binnacle:shop:DEC-0007`. A new design choice
needs no cite. Meridian refuses a cite that it cannot check.

Example: "The search API returns at most 50 results for each page
[evidence: github.com/acme/shop@4f2a91c:search/api/routes.py#L88-L95]."
