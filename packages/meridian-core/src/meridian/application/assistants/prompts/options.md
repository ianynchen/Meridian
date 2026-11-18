Propose the solution options: 3 to 5 approaches to the design. Make one suggestion
that changes only the Solution Options section and, for the facts that you do not
have, the Open Questions section.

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
- For each fact that you need and do not have, add an entry to the Open Questions
  section and raise one question item on that section. Do not guess the fact.

Examples of three options that differ in kind:

- A: a module in the existing gateway, same database.
- B: a new search service that owns its table, fed by a queue.
- C: a managed search product with a thin adapter.
