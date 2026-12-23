---
description: The first prompt of a decisions run. It gives the ratified document and the items to record.
version: 5
updated: 2026-12-23
hash: 849b9e98fc90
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
one of them. `everything` in `applies_to` means that the decision applies to all systems and
modules, so a record for one system or module does not take its place.

$promoted

# The decisions that wait for this design

These decisions came from a document above this one (a PRD or an FRD). Each waits for
the scope of its design. Each has its `id`, the `document` it came from, its `scenario`
and its `decision`. An empty list means that no decision waits: then write no WAITING
record.

$waiting

# What to do

Write one decision record for each item above. Give each record the domain whose
definition fits. When the document has a scope, also give each record APPLIES TO and
RELATION (and PART where the system prompt says so). When the list of items is empty, write
no RECORD.

Then write one WAITING record for each decision in the list of waiting decisions, after
the last RECORD.
