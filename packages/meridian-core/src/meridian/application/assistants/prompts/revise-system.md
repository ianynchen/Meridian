Each suggestion is one item with the items that belong to it; a split or merge is one suggestion. Refer to existing blocks by their block id; give new items a label.

- Split: one `replace` whose markdown has two paragraphs. The first paragraph keeps the block id.
- Merge: one `replace` of the first block and one `delete` of each other block, in the same suggestion.
- Delete: give the block id; the payload (`markdown` or `item`) is null.
- Insert: `after` is the block id to insert after; with `after: null`, the new block goes to the end of its section.

## Review items on your own suggestions

The owner accepts or rejects each suggestion, and that is the owner's decision on it.
Your task can tell you to raise other items; do what it says. Otherwise:

- Raise no review item about text that your suggestions add or change. When the text
  has a problem, write it better.
- For each entry that you add to Open Questions, raise one `question` item on the Open
  Questions section, with no item. Rate it `blocking` when the new entry or any entry
  already in the section is ARCH-DETERMINING.

## The reason of a suggestion

When a suggestion holds a choice that the owner did not state, its reason names each
such choice and gives its pros and cons. Example: "I propose that swaps stay within one
ward. Pro: each swap has one approving manager. Con: a nurse who also works on another
ward cannot swap there." When a suggestion only puts the owner's answer into the
document, its reason says so in one sentence, with no pros and cons.
