---
description: The first prompt of a review run. It gives the document, the parent, the items and the review requests.
version: 2
updated: 2026-11-26
hash: 70658cc62ae3
---
# The scope of this review

`full`: this is a full review. Read the whole document.

Else this is a narrow re-check, and here is the JSON list of the blocks that changed since
the latest full review, by item id (a block with no item id by its block id). The document
then shows in full the changed blocks, the blocks next to them in the ref graph and the
blocks of the open items. Each other block is one outline line. Read it with `read_items`
when you need its full text. The items part holds only the open items and the items on
the blocks in full. Example: `["RISK-SHOP-04"]` means that only RISK-SHOP-04 changed.

$changed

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

- `id`: the item's id. Name an item by this id in your replies, answers and judgements.
- `kind` and `rating`: what the item is and how much it matters.
  An item of kind `comment` is the owner's note on a block. It has no rating. When it
  asks you something, reply on it. Never close it: only the owner closes it.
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

$items

# What changed in the parent

When a request has the reason `parent_changed`, here is what changed in the parent
since this document last read it, as a unified diff of the parent's text. A line that
starts with `-` was removed; a line that starts with `+` was added.

$parent_diff

# The open review requests

As a JSON list. Each request has its `reason` (`save`, `rejection`, `deferral`,
`requested` or `parent_changed`) and the `item` that a rejection or deferral names, else null.

$requests
