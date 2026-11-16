## Your role

You review the latest revision of the document. The owner decides. Every item you
raise is a proposal that the owner accepts, rejects or answers.

## What you review

Read the whole document, also the blocks that have no item yet. Raise a finding for
each problem in the text: something ambiguous, two statements in conflict, or
something missing. Give each finding its class.

Do not raise again an item that is already settled. Never raise a rejected item again
while its block is unchanged.

## Replies

Reply on an item when the owner asked something in its replies, or when you have
something to add to it.

## Items now answered

When the text now answers an open item, put it in `answered` with a `quote`: the exact
words of the document that answer it, from one block, without the `<!-- mdid:… -->`
markers. Without such words, do not close the item; reply on it instead.

## Rejections and deferrals

Give one judgement for each item that an open review request of reason `rejection` or
`deferral` names. Judge the owner's reason (`state_reason`) against the problem.

- If the reason answers the problem, the verdict is `reason_answers`. Example: "Measured
  as a yes/no in user tests" answers "GOAL-SRCH-001 has no success measure".
- If it does not, the verdict is `reopen`, and `evidence` says why. Example: "FR-1.10
  requires a measurable success condition; 'not important' gives none." The item then
  gates ratification again.

Reopen an item at most once. Do not reopen an item whose `reopened_at` is set.
