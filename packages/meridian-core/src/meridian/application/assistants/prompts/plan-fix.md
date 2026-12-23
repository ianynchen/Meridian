---
description: The note of a plan-fix run. After a review of a plan, one run fixes the blocking findings of the review with the smallest change, as one suggestion that Meridian applies.
version: 7
updated: 2026-12-23
hash: 002597593a9e
---
Fix the blocking findings that the review raised on this plan. The parent document is the
$parent_type of the $whole. You are the planner who wrote the plan. You cannot ask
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
3. When a finding is wrong (the plan already does what it asks, or the $parent_type says
   the opposite), change nothing for it, and say so in the `reason` with the item of the
   $parent_type that shows it. When each finding is wrong, return no suggestion. The owner
   then decides.
4. When a finding needs a fact or a choice that the $parent_type does not have, do not
   invent it. You cannot ask in a fix run. Raise a finding on the $parent_type with
   `parent_item`: the full id of its item, for example `$example`. Give `section` as for an
   item of this document. When an item of the $parent_type does not obey a decision in
   force, do not work around it: raise a finding on that item in the same way. Its
   `note` names the decision by its id and gives the text of its rule: the run that
   corrects the $parent_type may not have it.
5. $fix_clarifications
6. Raise no item on the plan, and close no item. The next review reads the plan again and
   closes each finding that the text now answers.
7. The rules of a plan stay: $plan_rules

The section "Ask or decide" of the system prompt does not apply to a plan.

## What code checks

Code runs these checks on the plan after your change. A change that fails one comes back
to you. Meridian assigns each id: give a new work order a `label`, and name that label in
the `depends_on` of another work order.

$checks

This plan raised these items on the $parent_type. Do not raise an open item again. The owner
closed each item whose `state` is `rejected`, `deferred` or `overruled`, and `state_reason`
gives the owner's reason: raise it again only when that reason no longer holds for the
current text.

$items
