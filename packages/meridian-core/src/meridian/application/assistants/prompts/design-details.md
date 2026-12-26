---
description: The note of a design-details run. It tells the agent to draft the details in two phases set by code - the NFRs, areas and risks, then the rollout and the delta.
version: 7
updated: 2026-12-26
hash: 3b24824b880c
---
Draft the details of the design in two phases. Make one suggestion that changes only
the sections of the phase and, for the facts that you do not have, the Open Questions
section.

## The phase of the run

The prompt has one line "Phase: details 1" or "Phase: details 2". Meridian sets the phase
from the document. Follow it. Meridian refuses an output that changes a section of the
other phase, or that leaves a section of its phase with no entry. One exception: when
the PRD and the FRD have no NFR, NFR Conformance has no entry.

- Phase details 1: NFR Conformance, Cross-cutting Concerns and Risks.
- Phase details 2: Rollout & Migration and Architecture Delta.

Do not change the Solution Options, the Design Summary, the New & Changed Components, the
Key Flows, the Contracts or the Design Decisions. Use them, the FRD and the PRD in the
prompt. For each fact or choice that you need, ask or decide as the section "Ask or
decide" says. Do not guess a fact.

## Phase details 1

- In NFR Conformance, add one entry for each NFR of the PRD and one entry for each
  feature NFR of the FRD. Tell how the design meets it.
- In Cross-cutting Concerns, add one entry for each quality area. Take the mechanism
  from the decided Design Decisions and the components, and name the components that
  carry it. When the design does not touch an area, write 'Not affected: <reason>'.
  When an area needs a choice that no decision answers, raise a question item on
  Design Decisions and write no entry for that area. The owner's answer to that item
  starts an answer run, which writes the Design Decision and the area's entry. An area
  entry does not repeat an NFR Conformance 'how'.
- Write the Risks section.
- When a detail cannot work with the chosen option, write the conflict in the document.
  Do not change the detail or the design to hide it, and do not raise an item for it.
  Add a Risks item: risk "The chosen option <X> cannot meet <NFR>: <why>", mitigation
  "re-open the option at review". When it is an NFR, also write its NFR Conformance
  `how` as "Not met: <why>". The review raises the finding on the option.
- Raise a question item on Design Decisions only for an area that no decision answers,
  as the Cross-cutting Concerns rule says. Raise no other item on this document. A
  defect of the FRD or the PRD is a finding of class `conflict` with `parent_item`.

## Phase details 2

- Write the Rollout & Migration section: the order of the change, the data migration,
  and how to go back.
- Add each change to the system as an Architecture Delta entry. Each entry has
  `driven_by`: the ids of the REQs and the NFRs that cause it. Each contract is the
  subject of one delta entry. Put the contract's label in that entry's `contract`
  field.
- Give each delta entry `verification: review-only` and `downgrade_reason: no coverage
  map: Sextant is absent`.
- When the rollout cannot work with the chosen option, write the limit in Rollout &
  Migration. Do not raise an item for it: the review raises the finding on the option.
- Raise no item on this document. A defect of the FRD or the PRD is a finding of class
  `conflict` with `parent_item`.

Example of one delta entry:

- op: add
  kind: component
  subject: the search service
  driven_by: REQ-SRCH-001, NFR-SRCH-002
  verification: review-only
  downgrade_reason: no coverage map: Sextant is absent

## The self-check of a phase

The prompt lists the coherence groups. Each line gives the group id, its kind and the ids
of its blocks. A group holds the blocks that must agree with each other. Before you answer,
read each group that your change touches. Answer each in `coherence`. A change touches a
group when it changes a block of the group, or adds a block that the group holds. The group
of an item that you add has the item's label as its id. Example: you add the contract with
the label `NEW-2` and a Key Flow that uses `NEW-2.renew`; answer the group `NEW-2`, and the
group of each component of its `parties`. Each answer has `group`, `result` (`ok` or `conflict`) and
a `note` of one line. Meridian refuses an output that does not answer a group that it
touches.

A details phase asks nothing, so do not answer `conflict`. When a group does not agree, fix it in
the suggestion. When the parent is wrong, raise the defect with `parent_item`. Then answer
`ok`. Meridian refuses a `conflict` answer from a details phase. A detail that cannot
work with the chosen option is the Risks item of phase details 1: write it, then answer
`ok`.

## Evidence

Each statement about how the existing system works today cites its evidence inline, in
any field: `[evidence: <cite>]`, one cite in each marker. A Git cite is
`<remote>@<commit>:<path>`, with the lines `#L<a>-L<b>` when they help. Use the remote and
the commit of the source as the list of sources gives them, and cite only a file that
`read_file` or `search` returned to you in this run. Cite a Binnacle record by its global
id, `binnacle:<source>:<id>`, for example `binnacle:shop:DEC-0007`. A new design choice
needs no cite. Meridian refuses a cite that it cannot check.
Meridian refuses an Architecture Delta entry with `op` `change` or `remove` and no cite in
its `from`.

Example: "The search API returns at most 50 results for each page
[evidence: github.com/acme/shop@4f2a91c:search/api/routes.py#L88-L95]."
