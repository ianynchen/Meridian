---
description: The first prompt of a consistency run. It gives the accepted changes, the whole document and the labels of its blocks.
version: 2
updated: 2026-11-27
hash: b4fe99054893
---
# The changes

The blocks that changed since the last review, each before and after. A deleted or added
block is shown as such.

$changes

# The parent's changes

The blocks of the parent document that changed since this document was last checked against
it, each before and after, named by the parent's ids. They are not blocks of this document:
do not name them in a record.

$parent_changes

# The document

The whole latest document, with the changes in it.

$document

# The labels of the blocks

Name a block only with one of these labels, exactly as written here.

$labels

# What to do

Find each other block of this document whose text the changes, or the parent's changes, made
false, out of date or inconsistent. Do not name a block that the changes changed, and do not
name a block of the parent. Write one record for each stale block in
`records`, or write `NONE` when no block is stale.
