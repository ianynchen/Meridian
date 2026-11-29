---
description: The first prompt of an explain session. It gives the whole document and the items of a review, a revise run or a design round, each with the block that it is on.
version: 2
updated: 2026-11-29
hash: be4f8d6dc4b8
---
# The document

$document

# The items

Each item has its number `n`, its `kind`, its class, its note and its quotes. `quote` is null for an
item with no quote. `on` gives the block that the item is on: its section and its fields, or
the text of the section and the first line of each of its items. `parent` gives the parent's
item, for an item on the parent. When an item has no `on` and no `parent`, read its block
with `read_items`.

$items

# What to do

Write the four parts for each item. Give one entry for each `n`, and no other entry.

An item with the `kind` `question` asks the owner to choose. For it, `plain` says what the
owner must choose and why the documents do not settle it. `effect` says what changes between
the options, and for whom: give one example with values for each option. Example: for "Q2.
How long a hold waits", the `effect` is "With A (3 days), a member who is away for a week
loses the hold. With B (7 days), the next member waits up to 4 more days for the book."
