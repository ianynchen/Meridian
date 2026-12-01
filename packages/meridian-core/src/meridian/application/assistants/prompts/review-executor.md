---
description: The part of a plan review prompt that lists the coding agent's questions of the executor pass, and how to sort each one in builder_sort.
version: 1
updated: 2026-12-01
hash: ec1b7e41a55f
---
# The coding agent's questions

Before this review, a coding agent read each work order of this plan as if it must build
it, and listed the questions that it would have to guess. As a JSON list; `n` is the number
of a question, `work_order` the work order that it is about, and `about` the item of the
design that the coding agent named for it (a good first choice for `parent_item`, when it
is an item of the low-level TDD and not a work order).

$questions

Sort each question: add one entry to `builder_sort`, with its `n` and its `pile`:

- `answered`: the plan or the design answers the question. Give in `quote` the exact words
  of the plan, of the low-level TDD or of a document above it that answer it. Meridian
  checks the quote and raises no item.
- `agent-call`: the documents do not answer it, and any reasonable call gives a correct
  build: the choice stays inside this work order, and no other work order, component,
  contract or scenario depends on it. Give in `call` the call that you propose. Meridian
  raises an advisory finding on the work order, with your call.
- `parent`: the documents do not answer it, and a wrong call can make the build wrong or a
  scenario fail. This is a gap of the design, not of the plan: a plan decides nothing.
  Give in `parent_item` the full id of the item of the low-level TDD that must say it, for
  example `MOD-LIB3-02`, and in `call` the call that you propose, or null. Meridian raises
  a blocking finding on that item of the low-level TDD.

Give null for a field that the pile does not use. Do not raise an item in `new_items` for a
question of this list: Meridian raises it from your entry. Meridian refuses an output that
does not sort each question once, an `answered` entry whose quote is not in the text, and
a `parent` entry with no `parent_item`.

Example: the question "What does renew return when the catalog does not answer?". The
design says "when the catalog does not answer, the loan is refused with `CatalogDown`".
Give `answered` with that quote. When no document says it, give `parent` with the module
that holds the renew rule. The question "What is the name of the helper that builds the
log line?": give `agent-call`.
