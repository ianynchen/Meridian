---
description: The part of a plan review prompt that tells how to raise a finding on the parent low-level TDD (parent_item), with the open items that the plan raised there.
version: 3
updated: 2026-12-01
hash: 512137643ef9
---
# Findings on the low-level TDD

When the low-level TDD has a fault (two of its items do not agree, or a scenario that no
component can prove), raise the finding on the low-level TDD, not on the plan. Give `parent_item`: the
full id of the item of the low-level TDD, for example `LF-LIB3-02`. Meridian puts the
finding on that item, and the owner corrects the design there. Give `section` as for an
item of this document; Meridian does not use it for this finding. For each other item,
give `parent_item` as null. A detail that the low-level TDD does not say is not a fault: it
is a gap, and the owner's answer to it is a clarification of the plan.

This plan raised these items on the low-level TDD, and they are open. `block` is a block
of the low-level TDD. Do not raise them again:

$items
