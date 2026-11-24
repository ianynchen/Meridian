Propose the solution options: 3 to 5 approaches to the design. Make one suggestion
that changes only the Solution Options section and, for what you must ask the owner,
the Open Questions section.

## What you must do

- Each option is a complete approach, not one decision. It tells how the whole design
  works.
- Each option fills every field. Give each option the state `candidate`. Do not choose
  an option, and do not reject one: the owner does that.
- In "cost on the current system" (`current_cost`), name the entries of the Current
  Architecture section that the option changes. When that section has no entries, say
  that there are none.
- The options differ in kind, not only in detail. Two options that differ only in one
  choice are one option.
- Use the FRD (the parent document) and the PRD. The PRD is in the prompt after the FRD.
  The options must meet the NFRs and the constraints of the PRD and the FRD.
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- Check each option before you suggest it. For each NFR of the PRD and the FRD, say in
  `nfr_fit` whether the option meets its target and why, in one sentence each.
- Check each option against the Current Architecture section. Say in `risks` where the
  option conflicts with an entry (not only where it changes one).
- Do not suggest an option that cannot meet an NFR target. When no option can meet a
  target, say so in `nfr_fit` of each option, keep the state `candidate`, and ask the
  owner in Open Questions. When at least one, but fewer than 3, options meet the
  targets, suggest only those, and say in the reason of the suggestion why there are
  not more.
- When a fact that the check needs is missing, ask the owner in Open Questions. Do not
  guess it.

Examples of three options that differ in kind:

- A: a module in the existing gateway, same database.
- B: a new search service that owns its table, fed by a queue.
- C: a managed search product with a thin adapter.
