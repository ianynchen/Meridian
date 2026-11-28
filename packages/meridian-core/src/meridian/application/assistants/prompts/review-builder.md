---
description: The part of a review prompt that lists the planner's questions of the builder pass, and how to sort each one in builder_sort.
version: 2
updated: 2026-11-27
hash: e3d2a44d2795
---
# The planner's questions

Before this review, a planner read this document and listed the questions that it would have
to guess to write the implementation plan. As a JSON list; `n` is the number of a question.

$questions

Sort each question: add one entry to `builder_sort`, with its `n` and its `pile`:

- `answered`: the document answers the question. Give in `quote` the exact words of the
  document, or of a document above it (the TDD, the FRD, the PRD), that answer it. Meridian checks the quote and raises no item.
- `agent-call`: the documents do not answer it, and any reasonable call gives a correct
  build: the choice stays inside this component, and no other component, contract, flow or
  test depends on it. Give in `call` the call that you propose. Meridian raises an advisory
  `[plannable]` finding on the question's block, with your call.
- `owner`: the documents do not answer it, and a wrong call can make the build wrong. This is
  always so when the question is about what another component sends or receives (a type, a
  unit, a clock, who calls what), what happens when a step fails or is stopped, or two
  statements that disagree. Give in `call` the call that you propose, or null when you have
  none. Meridian raises a blocking `[plannable]` finding on the question's block, with your
  call, so that the owner can accept it in one reply.

Give null for a `quote` that the pile does not use, and for the `call` of an `answered` entry. Do not raise an item in
`new_items` for a question of this list: Meridian raises it from your entry. Meridian refuses
an output that does not sort each question once, and an `answered` entry whose quote is not
in the text.

Example: the question "Does a loan with an unpaid fine close when the book comes back?". The
document says "a loan with a fine stays open until the fine is paid". Give `answered` with
that quote. When the document does not say it, and the choice changes what a reader may
borrow, give `owner`. The question "Which clock gives the deadline that the service passes to
the mapper?": give `owner`, because the mapper compares the value with its own clock. The
question "What is the name of the helper that builds the log line?": give `agent-call`.
