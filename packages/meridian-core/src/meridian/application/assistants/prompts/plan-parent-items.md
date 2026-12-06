---
description: The part of a plan review prompt that tells how to raise a finding on the parent low-level TDD (parent_item), with the open items that the plan raised there.
version: 4
updated: 2026-12-06
hash: f77f22331c95
---
# Findings on the $parent_type

When the $parent_type has a fault (two of its items do not agree, or a scenario that no
component can prove), raise the finding on the $parent_type, not on the plan. Give `parent_item`: the
full id of the item of the $parent_type, for example `$example`. Meridian puts the
finding on that item, and the owner corrects the design there. Give `section` as for an
item of this document; Meridian does not use it for this finding. For each other item,
give `parent_item` as null. A detail that the $parent_type does not say is not a fault: it
is a gap, $gap.

This plan raised these items on the $parent_type, and they are open. `block` is a block
of the $parent_type. Do not raise them again:

$items
