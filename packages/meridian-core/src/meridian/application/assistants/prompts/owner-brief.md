---
description: The first prompt of an owner brief session. It gives the whole reviewed revision of a TDD or a low-level TDD, and the parent decisions that it follows.
version: 1
updated: 2026-11-30
hash: a5b0cffa1d14
---
# The document

$document

# The parent decisions that this document follows

Each entry gives the `block` id of a Design Decision of the parent TDD and its fields. The list
is empty for a document that follows no parent decision. To read another block of a parent,
use `read_items` with its id.

$follows

# What to do

Write the owner brief of the document in its five parts. Return a list with one entry.
