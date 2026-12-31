---
description: The first prompt of an examples session. It gives the FRD, its parents in outline, the requirements to examine, the review's items and the earlier examples.
version: 1
updated: 2026-12-31
hash: c85ed7023799
---
# The document

$document

# The parents, in outline

Each entry has its first words, with its id or its block id (`mdid`). To read an entry in full, use
`read_items` with that id.

$parents

# The requirements to examine

Give examples only for these requirements. Read the other parts of the document too: they can
change the result of a case.

$requirements

# The review's items

The items that the review raised in this run. Do not give a case that one of them already states.

$items

# The earlier examples

The examples of earlier reviews, each with its `state`:

- `accepted`: the owner said "Correct".
- `answered`: the owner changed the rule.
- `rejected`: the owner said that the example is not useful. `state_reason` has the owner's words.
- `open` or `withdrawn`: the owner gave no answer.

The reason of a `rejected` example is the best hint about what this owner does not want to see. Use
it for each requirement of the list, not only for the requirement of that example. For example, the
reason is "The library is closed at night". Then a case at night cannot happen, so do not give one.
When the reason is about that one case only, other cases stay possible. In each other state,
`state_reason` is a note of the system, not a hint.

Do not give an example that the owner answered again, also not for another requirement. An example
with no answer can be on a requirement of your list. Then the text changed after it: work out its
case again with the present text, and keep it only when all four conditions are true.

$earlier

# What to do

Do the steps for each requirement in the list. Give the best cases in `examples`: at most five, at
most one for a requirement, and none when no case meets all four conditions.
