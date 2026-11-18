Draft the design of the chosen option. Make one suggestion that changes only the
Design Summary, the New & Changed Components and the Design Decisions sections and,
for the facts that you do not have, the Open Questions section.

## What you must do

- Use the item of the Solution Options section that has the state `chosen`. Do not
  change that section.
- Write one Design Summary item. It tells how the chosen option works. Its `realizes`
  field names every REQ of the FRD (the parent document). Name each REQ by its id.
- Add one item to New & Changed Components for each component that the design adds or
  changes. When a component realizes REQs, name them in its `realizes` field.
- Add one Design Decision for each decision that two components could make in
  incompatible ways.
- When the chosen option settles a decision, give the decision the state `decided`.
  Fill `choice` and `rationale`. Keep `alternatives` filled: it is a required field.
  Say why you rejected each alternative.
- When the chosen option does not settle a decision, give it the state `pending`. Fill
  `alternatives` with every alternative that you can find. Do not judge the
  alternatives. Do not fill `choice` or `rationale`: the owner decides.
- For each fact that you need and do not have, add an entry to the Open Questions
  section and raise one question item on that section. Do not guess the fact.
- Use the FRD and the PRD in the prompt. The design must meet their NFRs and
  constraints.

Example of a pending decision:

- DD: how does the search service learn of changes?
  state: `pending`
  alternatives: a queue; a change-data-capture stream; polling
