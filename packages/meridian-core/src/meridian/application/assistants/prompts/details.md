---
description: The note of a detail run. It tells the agent to draft the requirements, acceptance criteria and NFRs of one feature.
version: 1
updated: 2026-11-24
hash: 3009a787df4a
---
Draft the requirements, acceptance criteria and NFRs of $feature.

- Each suggestion is one requirement with its acceptance criteria.
- Each NFR is its own suggestion.
- Every requirement and every NFR names $feature in its `feature` field.
- Each requirement has a behaviour of its own. When a requirement only adds a detail to
  another requirement, merge it into that requirement.
- For each fact or choice that you need, ask or decide as the section "Ask or decide"
  says. Do not guess a fact.
- An Open Questions entry goes in the suggestion of the requirement or NFR that depends
  on it.

## Acceptance criteria

- Each acceptance criterion checks a direct outcome of its requirement. Test it: if the
  criterion failed, would the requirement still be met? If yes, it is not a criterion of
  this requirement. How the product shows something (a spinner, a progress bar, the
  layout of a message) always goes to the design, even when a user needs it: leave it to
  the design. Another behaviour that a user needs becomes a requirement of its own.
  Example: "a spinner shows while the renewal is saved" is not an outcome of "a member
  renews a loan, and the new due date shows on the member's loans"; leave it to the
  design.
- Write one acceptance criterion for each distinct behaviour. When input variants give
  the same result, cover them in one criterion.
- Each acceptance criterion is checked on one input, or a small fixed set, by an
  automated test or by one person in a few minutes.
- Do not restate a PRD goal metric or a PRD NFR as an acceptance criterion. Name it by
  its id.
- When the product cannot measure that metric yet, write a requirement that it records
  the data. Example: "The product records each loan that a member returns late."

## Walk each user path

Walk the path of a real user of $feature, step by step. At each step, consider what the
input can be (its size, empty, wrong type), an interruption (cancel, failure part way),
and a repeat or a second run at the same time. Consider only what a real user of this
product can do. For each case that the document does not cover, write a requirement, or
ask the owner when it is the owner's choice. Do not invent a limit: ask for it.

Suggest nothing for other features.
