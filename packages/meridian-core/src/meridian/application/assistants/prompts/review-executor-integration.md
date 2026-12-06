---
description: The part of an integration plan review prompt, after the sort rules of the coding agent's questions, that says how an integration plan sorts them. It asks the owner nothing.
version: 1
updated: 2026-12-06
hash: e86318a42fee
---
An integration plan has no Clarifications, and the owner answers no question on it. So the
pile `owner` is not for this plan, and Meridian refuses an `owner` entry. Give a gap as
`parent` too: in `parent_item` the item of the TDD that does not have the fact, and in
`call` the fact that you propose. An `agent-call` raises no item: the coding agent makes
the call itself.
