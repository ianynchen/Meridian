---
description: The first prompt of a completeness session. It gives the whole document, the review's own items and the notes of the open items.
version: 1
updated: 2026-11-28
hash: db6d4fc69135
---
# The document

$document

# The review's items

The items that the review raised in this run, each with its number `n`, its section, its item
and its note. Do not raise a gap that one of them already states.

$items

# The open items

The notes of the open items of the document. Do not raise a gap that one of them already
states.

$open_items

# What to do

Do the four checks on the whole document. Give each gap in `gaps`, at most 25.
