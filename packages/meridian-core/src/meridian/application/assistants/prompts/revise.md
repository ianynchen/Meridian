---
description: The first prompt of a revise run. It gives the document, the parent, the items and the note of the owner.
version: 1
updated: 2026-11-17
hash: 8827fbf2f578
---
# The document

Each block follows its `<!-- mdid:… -->` marker; the marker holds the block id.

$document

# The parent document

When this document has a parent, here is the parent's latest ratified revision, with
its block markers. Read it; do not change it. Name its items by their ids and its
passages by their block ids. When the parent has a parent of its own, that document
follows under its own heading.

$parent

# The items on the document

Every item, open or closed, as a JSON list; an empty list `[]` means there are none.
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
