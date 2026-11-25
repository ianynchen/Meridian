---
description: The first prompt of a decisions run. It gives the ratified document and the items to record.
version: 1
updated: 2026-11-17
hash: c6e30db17bb2
---
# The ratified document

The document as the owner ratified it. Each block follows its `<!-- mdid:… -->` marker.

$document

# The items to record

Each item is one decision of the document. `fields` are the item's fields.
`alternatives` are the options that the document rejected, each with the reason.

$items

# What to do

Write one decision record for each item above.
