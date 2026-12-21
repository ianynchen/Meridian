---
description: The first prompt of a decisions run. It gives the ratified document and the items to record.
version: 2
updated: 2026-12-21
hash: 97a0563dda15
---
# The ratified document

The document as the owner ratified it. Each block follows its `<!-- mdid:… -->` marker.

$document

# The items to record

Each item is one decision of the document. `fields` are the item's fields.
`alternatives` are the options that the document rejected, each with the reason.

$items

# The domains

Each decision gets one domain. These are the registered domains, each with its definition.

$domains

# What to do

Write one decision record for each item above. Give each record the domain whose
definition fits.
