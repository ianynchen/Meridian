---
description: The part that the options, design and low-level design notes add. It tells the agent to follow the claims of the Research section and to name them.
version: 1
updated: 2026-12-02
hash: 5dd41a51e0aa
---
## The research

The Research section of this document (for a low-level TDD: of the TDD, its parent) holds
claims that code checked against their sources. Use them:

- When a claim bears on an item that you write, follow its `use`. If you do not follow it,
  say why in the item.
- For each option or decision that a claim bears on, name the claims that it rests on in
  its field `research`, by their ids (for example `RS-SHOP-03`).
- A `nothing-found` or `skipped` claim states no fact. Do not rest an item on it: ask the
  owner, or decide and say that it is your call. Meridian refuses ratification while an
  item rests on such a claim.
- Do not repeat a claim in the text: name it by its id. A claim id is not a cite: a
  statement about how the existing system works today still cites its evidence inline,
  so copy the `[evidence: ...]` cite of the `verified` claim that it rests on.
