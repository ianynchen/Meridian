---
description: The first prompt of a builder run. It gives the low-level TDD and its parents (the items it names in full, the others as outline).
version: 1
updated: 2026-11-26
hash: ac511cf7ba68
---
# The document

The low-level TDD that you must plan from. Each block follows its `<!-- mdid:… -->` marker;
the marker holds the block id.

$document

# The parent documents

The TDD, and the FRD and the PRD above it. The items that this document names are in full,
with the realized FRs and their acceptance criteria. Each other item is one outline line.
Read an item with `read_items` when you need its full text.

$parent

# What to do

List each question that you would have to guess to write the implementation plan, in
`questions`.
