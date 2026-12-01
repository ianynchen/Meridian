---
description: The part of a plan review prompt that tells how to raise a finding on the parent low-level TDD (parent_item), with the open items that the plan raised there.
version: 2
updated: 2026-12-01
hash: f19d4cade504
---
# Findings on the low-level TDD

When two items of the low-level TDD do not agree, or it lacks a thing that no
clarification of the plan gives and a work order needs, raise the finding on the low-level TDD, not on the plan. Give `parent_item`: the
full id of the item of the low-level TDD, for example `LF-LIB3-02`. Meridian puts the
finding on that item, and the owner corrects the design there. Give `section` as for an
item of this document; Meridian does not use it for this finding. For each other item,
give `parent_item` as null.

This plan raised these items on the low-level TDD, and they are open. `block` is a block
of the low-level TDD. Do not raise them again:

$items
