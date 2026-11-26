---
description: The first prompt of a revise run. It gives the document, the parent, the items and the note of the owner.
version: 2
updated: 2026-11-26
hash: 4da9a0788496
---
# The document

Each block follows its `<!-- mdid:… -->` marker; the marker holds the block id.

The document and its parent can be a slice: some blocks are in full text, and each other
block is one outline line. An outline line gives the item id and the start of the first
field, and it ends with "…". An outline line is not the full text. To get the full text of
a block, call `read_items` with its item id or its block id. Example: the outline line
`- id: LOAN-LIB-07; rule: A member can borrow…` is not the rule; read `LOAN-LIB-07` first.

$document

# The parent document

When this document has a parent, here is the parent's latest ratified revision, with
its block markers. Read it; do not change it. Name its items by their ids and its
passages by their block ids. When the parent has a parent of its own, that document
follows under its own heading.

$parent

# The items on the document

Every item, open or closed, as a JSON list; an empty list `[]` means there are none.
When the document is a slice, the list holds only the item that the owner answered and the
open items on the blocks in full text.
Each item has:

- `id`: the item's id.
- `kind` and `rating`: what the item is and how much it matters.
  An item of kind `comment` is the owner's note on a block. It has no rating. Do not
  close it.
- `class`: the finding class, or null.
- `block`: the block id the item is on.
- `state`: `open`, or how the item was settled.
- `state_reason`: why it was settled, or null.
- `reopened_at`: when a review reopened the item, or null.
- `reopened_reason`: when a review reopened the item, the owner's reason it challenged;
  null otherwise.
- `block_changed`: true when its block, or its whole section for an item on a section
  heading, changed since the item was settled; false for an open item, or when it is
  not known.
- `messages`: the item's messages in order, each with its `author` and `body`. The
  first message is the item's note; the others are replies.

Do not raise again an item that is already settled.

$items

# Suggestions still waiting for the owner

The `reason` of each waiting suggestion, as a JSON list; an empty list `[]` means there
are none. Do not suggest these again.

$waiting

# The owner's note

$note
