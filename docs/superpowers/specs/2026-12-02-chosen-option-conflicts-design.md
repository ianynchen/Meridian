# A chosen option that breaks a requirement raises an item where the requirement lives

Status: approved by the owner, 2026-12-02; corrected while building (Lifecycle). Follows research.md §17.

## Why

research.md §17 has two checks. Check 1 (each option of a design question names its
conflicts in "Conflicts:") works: code refuses an option without the line, and the live check
of 2026-12-02 showed the repair turn add it. Check 2 (the answer run checks the owner's answer
against the documents and the code) is a prompt rule only, and it failed the live check: on the
low-level TDD "Import store", the answer "B: only the lists leave out the hidden PRD" chose an
option whose own line said "Conflicts: REQ-PRI-003 and REQ-PRI-005 (the failed import keeps no
PRD)". The answer run wrote B as a decided Design Decision and added a Risks entry. It raised
nothing. The low-level TDD now disagrees with two FRD requirements, and only a later review
would find it (as Q4 of the import TDD showed: one phase late, a second question, a rework).

The person who answers saw the conflict when they chose. Asking them again is noise. Leaving the
conflict silent is the defect. So the conflict must close in the document that owns the broken
text.

## Goals

1. When an answer chooses an option of a question, and that option's "Conflicts:" names ids,
   Meridian raises one blocking item on each named id, in the document that holds it. The
   answer is still written.
2. Code does it, not the model: same input, same items, every time.
3. The item names the person who chose, by their user name (from the reply's author, for
   example `human:ianynchen` gives "ianynchen"), not the role "owner".

## Non-goals

- No new question to the person who chose: they saw the conflict.
- No change to the format of a design question (research.md §17 check 1 stays as it is).
- No change to how a conflict that no "Conflicts:" line names is found: the prompt rule of
  revise-answer.md stays for that case.
- No portal work beyond what an item on an ancestor already shows.

## Anti-goals

- The answer never fails because of this rule. No repair turn, no refused output.
- No item when the chosen option says "Conflicts: none found".

## Approaches

1. **Prompt only:** the answer prompt tells the model to raise the items. Smallest, but the
   live check showed the model skips such a rule (check 2 is this, and it failed).
2. **Code raises the items (chosen).** At the submit of an answer run, code reads the chosen
   option from the reply, takes that option's "Conflicts:" ids, and adds one blocking item for
   each, with a fixed text. It never fails the answer. It needs routing to any ancestor, not
   only the parent.
3. **Code checks the model:** the model writes the items and code refuses an output that misses
   a named id. More flexible text, but two failed repairs fail the answer run, and it needs the
   same routing.

The owner chose 2 (2026-12-02): code decides, the model only where code cannot.

## The design

**When.** An answer run (a revise run with `item_id`) on an item of kind `question` whose text
(its first message) has two or more options, as `options_without_conflicts` reads them (the
same option lines).

**Which option was chosen.** From the latest reply by a human on that item (author
`human:<id>`), each option that the reply names:
- a reply line that starts with the option's letter, then `.`, `:` or `)` (for example
  "B: only the lists…", "B." or "B)"); or
- a reply line that equals the text of an option line after markup is removed (what the
  portal's radio buttons send, `choiceReply`).
A reply that names no option (free text) gets no item from this rule: the prompt rule of
revise-answer.md still applies. A reply that names two options gets the items of both.

**Which ids.** In the chosen option, the text after "Conflicts:" up to the end of the option.
Each token that is an item id of this document or of an ancestor (the ids that the document
graph knows) is one target. "none found" gives nothing.

**The item.** For each target: kind `finding`, class `conflict`, rating `blocking`, note:

> <user name> chose option <letter> of "<question title>" (<question item id or section>),
> which names this conflict: <the option's Conflicts text>. Change <id> so that it agrees with
> the choice, or ask <user name> to choose again.

- A target in an ancestor: the item is raised on that ancestor, anchored on that item (as
  `parent_item` does today, extended from the parent to any ancestor).
- A target in this document: a local item anchored on that item.
- A "Conflicts:" text with words but no id (for example a code rule, "`run.document_id` is
  NOT NULL with a foreign key (migration 0003)"): one local item anchored on the question's
  block, with the same note and "Change the design or the code rule".

**Lifecycle.** The items are part of the answer run's output, as the model's items are. A
suggestion reject does not withdraw them, as it does not withdraw the model's items today: the
store keeps no link from an item to the suggestion that raised it (correction of 2026-12-02,
found while building). Known issue, low probability: the user chooses an option, then rejects
the suggestion that writes it; the conflict item stays open, and the user closes it by hand. A
second answer run on the same item does not raise an item whose note equals the first message
of an open item on the document where it lands.

**What changes.**
- revise.py: at the submit of an answer run, the parse of the chosen option and the items above
  (next to `options_without_conflicts`, which it reuses).
- The store's routing of a review item: `parent_item` may name an item of any ancestor; the
  thread goes on that ancestor's document with `origin_document_id`, as for the parent today.
- research.md §17 and the CHANGELOG: correct the claim that check 2 works; describe this rule.

## Tests (each through the real path)

- An answer "B: …" to a question whose option B names REQ-X of the parent: the suggestion is
  stored, and one blocking conflict item is on REQ-X in the parent, naming the user and the
  letter.
- The same with REQ-X in the grandparent (a low-level TDD answering against an FRD
  requirement): the item is on the FRD.
- The portal form of the reply (the option's text): the same items.
- "Conflicts: none found": no item. A free-text reply: no item from this rule.
- A code-rule conflict with no id: one local item on the question's block.
- A second answer run on the same item: no duplicate item.

## Left to the builder

- The exact regex of a chosen letter and the markup that is removed before a text match.
- Where in the store the routing change sits, and whether the child's gate line ("The FRD has
  1 open item from this document") already counts an item on a grandparent; if not, make it.
- The section and item fields of a local item on the question's block.
