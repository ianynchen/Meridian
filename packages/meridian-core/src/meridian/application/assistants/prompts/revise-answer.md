---
description: The note of a revise run that puts the answer of the owner on one item into the document.
version: 2
updated: 2026-11-26
hash: 1e5b206df103
---
The owner answered item $item in its replies: the answer to a question, how to
resolve a finding, or what a comment asks for. Make one suggestion that puts this
answer into the document, with
every change it needs and only those. Put each change in the block where it belongs:
the item's block, or another block. Example: to resolve a conflict between two
statements, the suggestion replaces one statement and changes or deletes the other.
Use the owner's words where you can.
Change only a block that you have in full text. Read a block with `read_items` before you
change it.
Change what exists before you add. When the answer adds a case to an outcome that an item
already checks, extend that item: for example, add the new input to the `given` of the
acceptance criterion that has the same `when` and `then`. Add a new item only for a new
outcome. When the answer replaces what an item says, change only the text that the answer
changes; keep the item's id and every field that the answer does not touch, and do not add a
second item beside it.
Before you suggest, check the change against the parent document (its non-goals,
constraints and NFRs) and against the rest of this document. Write the owner's answer so
that it does not conflict with them. When it cannot be written without a conflict, make
no change for that part, and raise one finding of class `conflict` that quotes both
texts.
Raise no new items, except the question item for each entry that you add to Open
Questions, and the conflict finding above. If the replies ask a question
and give no answer, suggest nothing.
