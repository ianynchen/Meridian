---
id: "DEC-0019"
title: "Neither the human nor the agent has the last word alone on an item"
status: accepted
date: 2026-11-16
deciders: [human:ianynchen]
domain: process
subjects: [component:meridian, concept:frd, concept:prd]
---

# DEC-0019 — Neither the human nor the agent has the last word alone on an item

## Context

[authoring-pipeline.md](../components/authoring-pipeline.md) piece 4,
decisions 4, 6 and 7: the operator's rejection is final and takes effect at
once, whatever the reason; the agent may respond once to the rejection of a
blocking or major item, but only by pointing to a contradiction with another
part of the document or a standing decision; there is no second round. So a
blocking item could be closed with "not important", and the agent could not
answer. A deferral, which also takes an item out of the gate, had no answer
at all.

## Decision

The owner's ruling (2026-11-16): "I want to strike a balance between human
and agent. I don't want either side to be able to do things with full
freedom. I want both sides to contribute to the final outcome. So human
can't arbitrarily close an issue agent raised and agent can't block humans
forever on what the human thinks is a non-issue whereas the agent makes a
big fuss about it." Then: "B".

For a **blocking or major** item:

1. The operator rejects or defers it with a reason. This is recorded at once
   and writes a review request (`rejection` or the new `deferral`). Ratify
   waits for that review.
2. The review judges the reason. If the reason answers the problem, the item
   stays closed.
3. If it does not, the review **reopens the item once**, with its evidence as
   a reply. The item gates again. The agent may challenge a reason, not only
   point to a contradiction.
4. The operator then accepts the point, or **overrules** with a reason: the
   item closes `overruled`. That is final, with no second round.
5. The ratification snapshot lists each overruled item with both sides, and
   the agents of child documents receive the parent's overrules.

Advisory items keep the earlier rule: a rejection is final and writes no
review request.

Example: the agent raises (blocking) "GOAL-SRCH-001 has no success measure".
The operator rejects it with "not important". The review reopens it: "FR-1.10
requires a measurable success condition; 'not important' gives none." The
operator overrules with "We set the metric after the first user tests" — the item
closes `overruled`, Ratify is allowed, and the snapshot keeps both sides.

## Reasoning

Both sides contribute: the operator cannot close a blocking item with a
reason that does not answer it, without the agent's judgement; the agent
gets exactly one challenge; and every overrule stays visible after
ratification, to the operator and to the agents of later documents.

## Options considered

- **Keep piece 4, decisions 4, 6 and 7.** Not adopted: any reason closes a
  blocking item, and the agent's objection is lost.
- **A second agent decides disputes.** Not adopted: the operator must still
  accept or overrule its verdict, so it adds a run without a new outcome.

## Amendment (2026-11-26): two ratings

`major` is removed ([design-evidence.md](../components/design-evidence.md) §2a). Every rule
above that reads "blocking or major" now reads "blocking": a deferral or rejection of a
blocking item requests the agent's review, and only a blocking item is reopened. A stored
`major` thread became `blocking` (migration 0014); both refused Ratify, so no gate state
changed.

## Consequences

- authoring-pipeline piece 4, decisions 4, 6 and 7 are amended as above.
- document-storage: `thread.state` gains `overruled`; `review_request.reason`
  gains `deferral`; a deferral of a blocking or major item writes a request.
- The review verb's output can reopen an item once and close an item as
  `answered` ([prd-frd-journey.md](../components/prd-frd-journey.md) §4).

## Revisit triggers

- The operator overrules most reopened items: the agent's challenges are
  noise, and its prompt needs work.
- The agent reopens items whose reasons were sound.
