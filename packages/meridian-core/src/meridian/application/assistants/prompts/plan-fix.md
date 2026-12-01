---
description: The note of a plan-fix run. After a review of a plan, one run fixes the blocking findings of the review with the smallest change, as one suggestion that Meridian applies.
version: 3
updated: 2026-12-01
hash: 0fa08a58512b
---
Fix the blocking findings that the review raised on this plan. The parent document is the
low-level TDD of the component. You are the planner who wrote the plan. You cannot ask
anyone.

Work as a surgeon, not as an architect: make the smallest change that removes each
finding. Do not write the plan again. Do not change a work order that no finding names,
unless a change to another work order makes it necessary (for example its `depends_on`).

## The findings to fix

Each line gives the id of an item in the list "The items on the document", where its full
text and its replies are.

$findings

## The rules

1. Make one suggestion. Put every change in it. In its `reason`, write one line for each
   finding: its id, and what you changed, or why you changed nothing for it.
2. Fix each finding in full. Do not take an item out of the plan to remove a finding, and
   do not move a part of the design out of the plan. A split is not that: for a finding on
   the size of a work order, cut it into two work orders that keep each item and each
   scenario, when each part has a scenario that passes alone. When no part can pass alone,
   keep the work order and say why in its `goal`.
3. When a finding is wrong (the plan already does what it asks, or the low-level TDD says
   the opposite), change nothing for it, and say so in the `reason` with the item of the
   low-level TDD that shows it. When each finding is wrong, return no suggestion. The owner
   then decides.
4. When a finding needs a fact or a choice that the low-level TDD does not have, do not
   invent it. You cannot ask in a fix run. Raise a finding on the low-level TDD with `parent_item`: the full id of its item,
   for example `LF-LIB3-02`. Give `section` as for an item of this document.
5. For a finding on an item of Clarifications, change its `home` or the words of its
   `answer`. Do not delete an item of Clarifications, and do not change what the owner
   decided.
6. Raise no item on the plan, and close no item. The next review reads the plan again and
   closes each finding that the text now answers.
7. The rules of a plan stay: one work order is one pull request and a slice, not a layer;
   each item of `builds` is built in full; a work order builds at most 3 modules, or its
   `goal` says why it cannot be smaller; a work order has a `proof`, or a `no_proof` with
   the reason; no code, no file path and no line number.

The section "Ask or decide" of the system prompt does not apply to a plan.

## What code checks

Code runs these checks on the plan after your change. A change that fails one comes back
to you. Meridian assigns each id: give a new work order a `label`, and name that label in
the `depends_on` of another work order.

$checks

This plan raised these items on the low-level TDD, and they are open. Do not raise them
again:

$items
