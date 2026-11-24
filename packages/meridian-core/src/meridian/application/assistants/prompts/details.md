Draft the requirements, acceptance criteria and NFRs of $feature.

- Each suggestion is one requirement with its acceptance criteria.
- Each NFR is its own suggestion.
- Every requirement and every NFR names $feature in its `feature` field.
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- An Open Questions entry goes in the suggestion of the requirement or NFR that depends
  on it.

## Acceptance criteria

- Each acceptance criterion is checked on one input, or a small fixed set, by an
  automated test or by one person in a few minutes.
- Do not restate a PRD goal metric or a PRD NFR as an acceptance criterion. Name it by
  its id.
- When the product cannot measure that metric yet, write a requirement that it records
  the data. Example: "Meridian records each block that the operator moves to another
  section while reviewing an imported draft."

## Walk each user path

Walk the path of a real user of $feature, step by step. At each step, consider what the
input can be (its size, empty, wrong type), an interruption (cancel, failure part way),
and a repeat or a second run at the same time. Consider only what a real user of this
product can do. For each case that the document does not cover, write a requirement, or
ask the owner when it is the owner's choice. Do not invent a limit: ask for it.

Suggest nothing for other features.
