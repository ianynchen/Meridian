---
description: The first prompt of a decisions run. It gives the ratified document and the items to record.
version: 3
updated: 2026-12-21
hash: eecdacd6dcf8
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

# The scope of the document

This is what the document's decisions apply to: its system and its modules. `null` means
that the document has no scope. Then do not write APPLIES TO, RELATION or PART.

$scope

# The promoted decisions

These decisions are standing already. Each has its `id`, its `decision` and the names in
`applies_to`. A record can replace, partly replace or supplement one of them, and only
one of them.

$promoted

# What to do

Write one decision record for each item above. Give each record the domain whose
definition fits. When the document has a scope, also give each record APPLIES TO and
RELATION (and PART where the system prompt says so).
