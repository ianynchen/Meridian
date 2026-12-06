---
description: The part of a plan review prompt that lists the coding agent's questions of the executor pass, and how to sort each one in builder_sort.
version: 4
updated: 2026-12-06
hash: ea4740f59f33
---
# The coding agent's questions

Before this review, a coding agent read each work order of this plan as if it must build
it, and listed the questions that it would have to guess. As a JSON list; `n` is the number
of a question, `work_order` the work order that it is about, and `about` the item of the
design that the coding agent named for it (a good first choice for `parent_item`, when it
is an item of the $parent_type and not a work order).

$questions

Sort each question: add one entry to `builder_sort`, with its `n` and its `pile`:

- `answered`: the plan or the design answers the question. Give in `quote` the exact words
  of the plan, of the $parent_type or of a document above it that answer it. Meridian
  checks the quote and raises no item.
- `asked`: an item of this plan asks the same thing already, in these or in other words:
  an open question, an open finding, or a line of an open list "The agent's calls". The
  coding agent of this pass is new at each review, so it often asks an old question again.
  Give in `item` the id of that item, from the list "The items on the document". It must be
  an open question or finding. Meridian raises no item. Check this pile before the three piles below. When the item is closed
  and its answer is in the Clarifications of the plan, give `answered` with a quote of the
  entry, not `asked`.
- `agent-call`: the documents do not answer it, and any reasonable call gives a correct
  build: the choice stays inside this work order, and no other work order, component,
  contract or scenario depends on it. Give in `call` the call that you propose, as one
  rule that a coder can follow. Meridian puts all calls of this review on one list "The
  agent's calls". When the owner keeps the list, each call becomes an entry of
  Clarifications, and the coding agent gets it with its work order.
- `owner`: the documents do not answer it, and a wrong call can make the build wrong or a
  scenario fail. This is a gap: the owner decides it. Give in `call` the call that you
  propose, or null, so that the owner can accept it in one reply. Give in `home` where the
  answer is kept: `design` when it matters to another component, an operator, a later plan
  or a person who changes the component; `plan` when only the coder of this work order
  needs it. Meridian raises a blocking question on the work order. The owner's answer
  becomes an item of Clarifications of the plan, and the design is not opened again.
- `parent`: the design has a fault, not a gap: two items of the $parent_type that do not
  agree, or a scenario that no component can prove. No answer of the owner can be a
  clarification, because the design must change. Give in `parent_item` the full id of the
  item of the $parent_type, for example `$module_example`, and in `call` the change that you
  propose, or null. Meridian raises a blocking finding on that item of the $parent_type.

Give null for a field that the pile does not use. Do not raise an item in `new_items` for a
question of this list: Meridian raises it from your entry. Meridian refuses an output that
does not sort each question once, an `answered` entry whose quote is not in the text, a
`parent` entry with no `parent_item`, an `owner` entry with no `home`, and an `asked` entry
whose `item` is not an open question or finding of this plan.

Example: the question "What does renew return when the catalog does not answer?". The
design says "when the catalog does not answer, the loan is refused with `CatalogDown`".
Give `answered` with that quote. When no document says it, give `owner` with the home
`design`: another component sees the result. When the design says in one item "refused"
and in another item "retried", give `parent`. The question "What is the name of the helper that builds the
log line?": give `agent-call`.$note
