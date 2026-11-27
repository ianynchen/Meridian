---
description: The part of a review prompt that lists the planner's questions of the builder pass, and how to sort each one in builder_sort.
version: 1
updated: 2026-11-26
hash: d3f5d7ae650a
---
# The planner's questions

Before this review, a planner read this document and listed the questions that it would have
to guess to write the implementation plan. As a JSON list; `n` is the number of a question.

$questions

Sort each question: add one entry to `builder_sort`, with its `n` and its `pile`:

- `answered`: the document answers the question. Give in `quote` the exact words of the
  document, or of a document above it (the TDD, the FRD, the PRD), that answer it. Meridian checks the quote and raises no item.
- `agent-call`: the documents do not answer it, and the coding agent can make the call. Give
  in `call` the call that you propose. Meridian raises an advisory `[plannable]` finding on
  the question's block, with your call.
- `owner`: only the owner can answer it. Meridian raises a blocking `[plannable]` finding on
  the question's block.

Give null for a `quote` or a `call` that the pile does not use. Do not raise an item in
`new_items` for a question of this list: Meridian raises it from your entry. Meridian refuses
an output that does not sort each question once, and an `answered` entry whose quote is not
in the text.

Example: the question "Does a loan with an unpaid fine close when the book comes back?". The
document says "a loan with a fine stays open until the fine is paid". Give `answered` with
that quote. When the document does not say it, and the choice changes what a reader may
borrow, give `owner`.
