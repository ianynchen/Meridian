---
description: The part of a plan review prompt that tells how to raise a finding on the parent low-level TDD (parent_item), with the items that the plan raised there (the open ones, and those that the owner rejected, deferred or overruled).
version: 6
updated: 2026-12-23
hash: f540c79fee68
---
# Findings on the $parent_type

When the $parent_type has a fault (two of its items do not agree, a scenario that no
component can prove, or an item that does not obey a decision in force), raise the finding
on the $parent_type, not on the plan. Give `parent_item`: the full id of the item of the
$parent_type, for example `$example`. Meridian puts the finding on that item, and the owner
corrects the design there. Give `section` as for an item of this document; Meridian does
not use it for this finding. When the item does not obey a decision in force, `note` names
the decision by its id and gives the text of its rule: the run that corrects the
$parent_type may not have it. For each other item, give `parent_item` as null. A detail that
the $parent_type does not say is not a fault: it is a gap, $gap.

This plan raised these items on the $parent_type. `block` is a block of the
$parent_type. Do not raise an open item again. The owner closed each item whose `state` is
`rejected`, `deferred` or `overruled`, and `state_reason` gives the owner's reason: raise it
again only when that reason no longer holds for the current text.

$items
