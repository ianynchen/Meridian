---
description: The first prompt of an explain session. It gives the whole document and the items of a review, each with the block that it is on.
version: 1
updated: 2026-11-28
hash: c83f3201fffd
---
# The document

$document

# The items

Each item has its number `n`, its class, its note and its quotes. `quote` is null for an
item with no quote. `on` gives the block that the item is on: its section and its fields, or
the text of the section and the first line of each of its items. `parent` gives the parent's
item, for an item on the parent. When an item has no `on` and no `parent`, read its block
with `read_items`.

$items

# What to do

Write the four parts for each item. Give one entry for each `n`, and no other entry.
