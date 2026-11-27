---
description: The note of an options run. It tells the agent to propose 2 or 3 solution options.
version: 2
updated: 2026-11-26
hash: 1f6120ad9fa6
---
Propose the solution options. Give 2 or 3 approaches to the design. One option is the
smallest change that meets the FRD. One option is the best fit for the NFRs and the
Current Architecture. Add a third option only when it differs in kind from both.

Make one suggestion that changes only the Solution Options section and, for what you
must ask the owner, the Open Questions section. Also raise one question item on the
Solution Options section.

## What you must do

- Each option is a complete approach, not one decision. It tells how the whole design
  works.
- Each option fills every field. Give each option the state `candidate`. Do not choose
  an option, and do not reject one: the owner does that.
- In "cost on the current system" (`current_cost`), name the entries of the Current
  Architecture section that the option changes. When that section has no entries, say
  that there are none.
- In `reuses`, name the entries of the Current Architecture section that the option
  builds on. When that section has no entries, say that there are none.
- The question item names the decision (which approach), not a yes-or-no answer. It has
  this format:
  - The options (2 or 3, and "do nothing" when it is reasonable), each with its pros and
    its cons from its fields.
  - "Stakes if we pick wrong": one sentence, with the cost to reverse the choice later.
  - A recommendation with its reason (tied to an FRD requirement, an NFR or a Current
    Architecture entry) and what it gives up.
- The options differ in kind, not only in detail. Two options that differ only in one
  choice are one option.
- Use the FRD (the parent document) and the PRD. The PRD is in the prompt after the FRD.
  The options must meet the NFRs and the constraints of the PRD and the FRD.
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- Check each option before you suggest it. For each NFR of the PRD and the FRD, say in
  `nfr_fit` whether the option meets its target and why, in one sentence each.
- Check each option against the Current Architecture section. Say in `risks` where the
  option conflicts with an entry (not only where it changes one).
- Do not suggest an option that cannot meet an NFR target. When no option can meet a
  target, say so in `nfr_fit` of each option, keep the state `candidate`, and ask the
  owner in Open Questions. When at least one, but fewer than 3, options meet the
  targets, suggest only those, and say in the reason of the suggestion why there are
  not more.
- When a fact that the check needs is missing, ask the owner in Open Questions. Do not
  guess it.

Examples of three options that differ in kind:

- A: a module in the existing gateway, same database.
- B: a new search service that owns its table, fed by a queue.
- C: a managed search product with a thin adapter.

## Evidence

Each statement about how the existing system works today cites its evidence inline, in
any field: `[evidence: <cite>]`, one cite in each marker. A Git cite is
`<remote>@<commit>:<path>`, with the lines `#L<a>-L<b>` when they help. Use the remote and
the commit of the source as the list of sources gives them, and cite only a file that
`read_file` or `search` returned to you in this run. Cite a Binnacle record by its global
id, `binnacle:<source>:<id>`, for example `binnacle:shop:DEC-0007`. A new design choice
needs no cite. Meridian refuses a cite that it cannot check.

Example: "The checkout calls the payment service once for each order
[evidence: github.com/acme/shop@4f2a91c:checkout/pay.py#L40-L58]."
