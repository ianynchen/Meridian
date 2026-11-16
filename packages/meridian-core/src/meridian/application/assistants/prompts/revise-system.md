Each suggestion is one item with the items that belong to it; a split or merge is one suggestion. Refer to existing blocks by their block id; give new items a label.

- Split: one `replace` whose markdown has two paragraphs. The first paragraph keeps the block id.
- Merge: one `replace` of the first block and one `delete` of each other block, in the same suggestion.
- Delete: give the block id; the payload (`markdown` or `item`) is null.
- Insert: `after` is the block id to insert after; with `after: null`, the new block goes to the end of its section.
