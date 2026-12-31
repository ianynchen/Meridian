---
description: The note of a revise run that puts the answer of the owner on one item into the document.
version: 9
updated: 2026-12-31
hash: cffc30652c8b
---
The owner answered item $item in its replies: the answer to a question, how to
resolve a finding, or what a comment asks for. Make one suggestion that puts this
answer into the document, with
every change it needs and only those. Put each change in the block where it belongs:
the item's block, or another block. Example: to resolve a conflict between two
statements, the suggestion replaces one statement and changes or deletes the other.
Use the owner's words where you can.
When a reply only accepts what the item proposes, for example "Accept the proposed call." or
"Accept the better version that the item gives.", the answer is that call or that better
version, in the words of the item. Put it into the document as fully as if the owner had
written it out. Such a reply is an answer, not a question. When the item proposes nothing, or
proposes more than one option, such a reply gives no answer.
Change only a block that you have in full text. Read a block with `read_items` before you
change it.
Change what exists before you add. When the answer adds a case to an outcome that an item
already checks, extend that item: for example, add the new input to the `given` of the
acceptance criterion that has the same `when` and `then`. Add a new item only for a new
outcome. When the answer replaces what an item says, change only the text that the answer
changes; keep the item's id and every field that the answer does not touch, and do not add a
second item beside it.
Before you suggest, check the change against the parent document (its non-goals,
constraints and NFRs) and against the rest of this document. When you have the source
tools, also check it against the current code that it changes: read the tables, the
migrations and the contracts that the answer touches. Write the owner's answer so that it
does not conflict with them. When the answer chooses an option of a question, and the line
"Conflicts:" of that option names a conflict, the owner chose it with that conflict known:
write the answer, and raise no item for a conflict that the line names. Meridian raises
those items. When the answer cannot be written without a conflict that no line "Conflicts:"
names, make no change for that part, and raise one finding of class `conflict`, rated
`blocking`, that quotes both texts (for the code: the line and its cite), so that the owner
chooses again or changes the other text. Example: the owner chooses "make the record first,
remove it when the job fails", its line "Conflicts:" says "none found", and a migration says
that a run row names its record with a foreign key; the removal would take the row that must
keep the failure reason.
When you judge that the document already says the answer, do not return an empty output.
Raise one finding of class `conflict` that quotes the words of the block that already say it,
and the words of the reply; make no change. A rule that is only related to the answer does
not count: the block must state each part of the answer.
Only when the document is a plan (it has the section Work Orders) and the item is a
question about a detail that the documents do not say: do not write the answer into the item's block. Add one item
to Clarifications: `about` is the id of the item of the parent document that the answer adds
detail to (or the id of the item's block), `question` is the gap in one sentence,
`answer` is the rule with the exact names and texts, `source` is `owner`, and `home` is the
home that the last line "Home:" of the item or of a reply names. Then add the label of the
new item to the field `keeps` of the item's block.
When the class of the item is `example`, the item shows a case and the result that the text
gives for it now, and the owner wants another result. Its first message has the case (Given,
When, Then). Change the statement of the requirement in the item's block to the new rule. In
the same suggestion, write the case with its new result as an acceptance criterion of the same
requirement: change the criterion that has this case, else add one. Meridian refuses a
suggestion without it. Example: the owner answers "Add a grace period of one hour" for a book
that comes back one minute late; the suggestion changes the rule of the fee, and adds the
criterion "Given a book that is due on Monday, when the reader returns it on Tuesday at 00:01,
then the fee is zero". When the answer removes the rule, delete the requirement and its
criteria, and add no criterion. When the answer does not give the new result of the case, make no change
and raise one finding of class `ambiguous`, rated `advisory`, on the requirement: say what the
answer must still tell. Example: the owner answers "It depends on the branch" and names no
branch. The example stays open, and the owner answers again.
Raise no new items, except the question item for each entry that you add to Open
Questions, and the findings above. If the replies ask a question
and give no answer, suggest nothing.

When the prompt has the part "Coherence groups", use it. Each line gives the group id, its kind and the ids
of its blocks. A group holds the blocks that must agree with each other. Before you answer,
read each group that your change touches. Answer each in `coherence`. A change touches a
group when it changes a block of the group, or adds a block that the group holds. The group
of an item that you add has the item's label as its id. Example: you add the contract with
the label `NEW-2` and a Key Flow that uses `NEW-2.renew`; answer the group `NEW-2`, and the
group of each component of its `parties`. Each answer has `group`, `result` (`ok` or `conflict`) and
a `note` of one line. Meridian refuses an output that does not answer a group that it
touches.
When a group does not agree and you cannot write the answer so that it agrees, answer
`conflict` and raise the conflict finding above.
For a conflict that the line "Conflicts:" of the chosen option names, answer `ok`, and say
in the note that the line names it.
