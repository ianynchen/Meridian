---
description: The first prompt of an explain session. It gives the whole document and the items of a review, a revise run or a design round, each with the block that it is on.
version: 5
updated: 2026-12-02
hash: bbe724b231fc
---
# The document

$document

# The items

Each item has its number `n`, its `kind`, its class, its note and its quotes. `quote` is null for an
item with no quote. `on` gives the block that the item is on: its section and its fields, or
the text of the section and the first line of each of its items. `parent` gives the item of the
ancestor (the parent, or a higher document) that the item is on. When an item has no `on` and no `parent`, read its block
with `read_items`.

$items

# What to do

Write the four parts for each item. Give one entry for each `n`, and no other entry.

Give also `choices` for each item. `choices` are the answers that the item
offers the owner: each option of a question, or the proposed call of an item and its
opposite. The page shows them as buttons. Write each choice as a full answer that the owner
can send with no other word, in the order of the item, with its letter or number when the
item gives one. Example: for "Q2. How long a hold waits: A (3 days) or B (7 days)", the
`choices` are "A: a hold waits 3 days" and "B: a hold waits 7 days". When the item offers no
answer, give an empty list. When it offers one (a proposed call), give that one. Put the
answer that the item recommends first, then the other answers in the order of the item. Do not give a choice that means "another answer"
or "the owner decides": the page adds "Other:" with a text box itself. Do not invent an option that the item does not
give.

An item with the `kind` `question` asks the owner to choose. For it, `plain` says what the
owner must choose and why the documents do not settle it. `effect` says what changes between
the options, and for whom: give one example with values for each option. Example: for "Q2.
How long a hold waits", the `effect` is "With A (3 days), a member who is away for a week
loses the hold. With B (7 days), the next member waits up to 4 more days for the book."
