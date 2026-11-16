---
id: "DEC-0020"
title: "Each agent suggestion is accepted on its own, and accept saves at once"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: architecture
subjects: [component:meridian, component:meridian-web, concept:bootstrap]
supersedes:
  - {id: "DEC-0012", part: "ruling 2's proposal mechanics: a proposal saved as a whole, operator block-edits riding on a live proposal, and the lock to independent edits while a proposal is live; 'agent output never changes a document without the operator's save', saves by the operator alone, and every other ruling stand"}
---

# DEC-0020 — Each agent suggestion is accepted on its own, and accept saves at once

## Context

DEC-0012 ruling 2 stores agent output as one proposal, saved or rejected as a
whole, with the operator's block edits allowed on top of it, and the document
locked to other edits while it waits. The milestone-1 review
([prd-frd-journey.md](../components/prd-frd-journey.md)) found that this
leaves an unsaved version beside the saved document, and that a second Revise
or a Review could read one version while Meridian applied the result to the
other.

## Decision

The owner's rulings (2026-11-16): "An agent can make multiple suggestions at
once. But the human action or reaction to these shouldn't leave the document
in an undetermined state. So when a human accepts the suggestion, the
document is saved immediately and no actions can happen between the accept
and the save complete." Then: "A document is unsaved only when I manually
edit it, but if it's unsaved, I can't run review or accept more
suggestions." The owner also confirmed that Revise and Ratify wait for an
unsaved edit, and that a suggestion cannot be changed before it is accepted.

1. **The document is always a saved revision**, except while the operator
   edits a block.
2. **An agent run can make several suggestions.** Each one is one item with
   the items that belong to it (owner, 2026-11-16, "B"): for example "replace
   the text of B7", or "REQ-SRCH-001 with AC-SRCH-001.1 and AC-SRCH-001.2".
   A split or merge is one suggestion with every change it needs (owner,
   2026-11-16, "A").
   The suggestions sit beside the document; they are not part of it.
3. **The operator accepts or rejects each suggestion on its own.**
   - **Accept saves at once:** accept and save are one act, in one
     transaction, and nothing can happen between them. Each accepted
     suggestion makes the next revision.
   - **Reject** discards that suggestion, with a typed reason. The others
     stay.
4. **The operator's own edit is the only unsaved state.** It exists from the
   first keystroke in a block's text box to Save or Cancel, and only in the
   page; Meridian stores nothing until Save. While it is open, the operator
   cannot accept suggestions, Revise, Review or Ratify, because each of them
   would act on saved text that is not the text on the screen.
5. **A suggestion cannot be changed before it is accepted.** To adjust one,
   the operator accepts it and then edits the block, or rejects it with a
   reason and asks again.
6. **While an agent run works on a document**, the operator cannot edit it
   or accept suggestions (the run lock,
   [prd-frd-journey.md](../components/prd-frd-journey.md) §2).
7. **A suggestion whose block changed after the run made it is out of
   date.** It cannot be accepted; the operator asks again with Revise.
8. **Two levels of checks** (owner, 2026-11-16). At each save, the checks
   that must always hold: each item's shape, ids, and references to the
   parent and to saved items. At Ratify, the completeness checks: required
   sections filled, every requirement with an acceptance criterion, every
   goal claimed; until then the page shows them as gaps. A document that is
   still being built can therefore be saved one suggestion at a time.

Example: a Revise run suggests "shorten B7", "delete B9" and "reword B12".
The operator accepts the first (revision 4 exists at once), rejects the
second with a reason, and edits B12 by hand: while that text box is open, the
third suggestion cannot be accepted. After Save (revision 5), the B12
suggestion is out of date, because B12 changed after the run made it.

## Reasoning

Finish one thing, then the next. The document never has a second, unsaved
version that a run or a review could confuse with the saved one, and every
act reads and writes the same saved text. The agent still only suggests, and
every revision is still the operator's act.

## Options considered

- **Keep DEC-0012's whole proposal, with a second Revise working on it.** Not
  adopted: it keeps an unsaved version beside the document.
- **Keep the whole proposal, and disable Revise and Review while it waits.**
  Not adopted: one decision covers every change of a run, where the owner
  wants to decide each one.

## Consequences

- The store keeps a state for each suggestion (waiting, accepted, rejected,
  out of date); migration 0003 adds it.
- A first draft is one suggestion: the whole document, since there is no
  saved revision to apply single changes to.
- A new Revise while suggestions still wait adds its suggestions beside
  them; the agent sees the waiting ones (full context), and rule 7 marks any
  that its accepted changes make out of date.
- Each accepted suggestion writes a review request, like every save; the
  operator starts one review for all of them (prd-frd-journey.md §3).

## Revisit triggers

- Accepting many suggestions one by one becomes slow: an "accept all" that
  saves each in turn can be added without changing this rule.
