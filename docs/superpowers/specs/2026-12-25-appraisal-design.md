# Appraisal: Meridian scores what its agents raise (MERIDIAN-241, step 1)

Status: waits for the owner's approval.

## Intent

Meridian must improve its own prompts. This is a function of the product, not a side project. For that it
must first know which of its findings and questions were useful, which were not and why, and what it missed.
Each round of real use gives that data: the agents raise items, the owner answers, and later documents show
what an earlier review did not see. Today nobody reads that data again.

The full loop has four steps. **This design is step 1 only.**

| Step | What Meridian does |
|---|---|
| 1. Appraise | After each round, an agent sorts the items of the round. Meridian saves and shows the result |
| 2. Correct the PRD and FRD reviews | With the owner's rules below; the scores show the effect |
| 3. Compare | Meridian runs an old and a new prompt on the same saved documents |
| 4. Propose | When the scores show a repeated problem, an agent proposes a prompt change, step 3 tests it, the owner approves it |

## The owner's decisions (2026-12-25)

1. A PRD review reports only PRD-level gaps: goals, user roles, limits, quality targets, assumptions.
   Missing features and behaviour belong to the FRD.
2. **An item is worth raising when at least one is true:**
   1. The person who writes the next document would go wrong.
   2. A choice serves a requirement or goal badly. The item names the requirement, what goes wrong in a
      probable case, and another choice that serves it better.
   3. A requirement does not serve the PRD goal that it comes from. The item is on the document that holds
      the requirement, and quotes the goal.
3. A review may question a decided decision one time, only with the three parts of 2.2.
4. Real use is the main source. Trial data only verifies that the appraisal is good.
5. A human does as little as possible.
6. From 2026-12-23: an evaluator must not need LangFuse. So the results are in Meridian's database.

## Goals

- Each round of each document type gets a result with no work from the owner.
- Each result names the exact prompts, model and declaration that raised the item.
- The appraisal agrees with the owner on a sample before anything is built on its scores.

## Not in this work

- Any change to a review prompt (step 2). The first scores are the starting point to compare with.
- Severity. An agent judge agreed with the owner on 11 of 20 ratings at best (`review-severity.md` §7).
- The findings of code reviews (`dev_finding`). They have their own states; they come after the documents.
- Items that code writes, for example "the fix did not land". No prompt can improve them. The author does not show
  this (a review stores all its items as `agent:`), so an item with no agent session counts as written by code.
- Sending the scores to LangFuse or Grafana.
- Planted defects. We add them only when real use shows too few misses.

## Approaches

| | Trade-off |
|---|---|
| **An appraisal run of its own, after the answers** (chosen) | It sees the owner's answers, and holds up nothing |
| One more pass inside each review | The answers do not exist yet, and the owner waits longer for the review |
| Scores by code only (accepted = good) | No cost, but wrong: in the trials, 13 of 16 PRD findings about FRD behaviour were accepted |

## What it judges

**An item that an agent raised** (a finding, or a question of a drafting step) gets one outcome. The first
"no" decides:

| Question | Outcome on "no" | Example on a PRD |
|---|---|---|
| Is it true? | `not-true` | "No speed target", but NFR-2 has one |
| Does it belong in this document? | `wrong-document`, with the right type | "What does the user see after a cancel?" (FRD) |
| Is it still open? | `already-settled` | "Is the problem real?" (the owner gave it) |
| Is it worth raising, by decision 2? | `no-effect` | "What if a member has 10,000 loans?" |
| All yes | `useful` | "No goal says if scanned files count" |

An item on a decided decision with the three parts of 2.2 counts as open the first time.

**A problem that somebody else found** gets `missed` or `came-later`. It is `missed` when an agent could have
seen it in the text of that time. There are two sources: a comment that the owner starts, and an item that a
later document raises on this one. Example of `came-later`: the TDD decides "no sign-in", and then an FRD
criterion about a second user cannot be tested.

An item that an FRD review raises on the PRD gets two results: one as an item of the FRD review (was it useful?),
and one as a problem on the PRD (did the PRD review miss it?).

A miss counts against the last **full** review of the document before the item was raised. A narrow re-check reads
only the changed blocks, so it never gets a miss. A question that a coding run raises on a low-level TDD is also a
problem that a later step found.

**A known limit:** of 1,811 trial items, only one was a comment that a person started. Most misses will come
from later documents, so the count of misses is late and too low. The page says so.

## How it works

**When.** The owner does nothing. The coordinator starts an appraisal when the next review of the document
starts, and when the document is ratified. Most answers of the round are there by then. It takes each item with no
result yet: the items that agents raised on this document, the owner's comments on it, and the items that this
document raised on its parents. An item that is still open is judged with no answer, and is not judged again
later: the four questions are about the item, and the answer is only a help. When Meridian starts, it appraises
the ratified documents that have items left, so a failure after Ratify is not lost.

**What a round is.** One review run is one round, with the sessions that work for it (the builder, the executor and
the completeness pass). Items from drafting and design steps are not in a round: the page has them in one row,
"Drafting".

**No lock.** An appraisal does not take the document's run lock, so it never stops the owner's next step. Its
failure changes nothing for the document: it is logged, and the next appraisal takes the same items.

**What the agent gets.** The item with its replies and the owner's answer, the text that it was raised on
(a revision, or the proposal for a first draft),
the parents, and the standard of the document type: its lane, its review criteria and its next writer. The
prompt says that an accepted item can still be in the wrong document. For each item the agent gives, in this
order: the reason with a quote, the outcome, and whether it is sure. The reason comes first because a model
that gives its verdict first rarely changes it (arXiv 2611.21678). Code checks that each item has one outcome
and that each quote is in the text; the existing repair turn handles a bad output.

**The model** is a profile in `[agents.verbs] appraise`, like each other verb. The shipped example sets
another model than the reviewer, because a model can favour its own work. `[agents] appraisal` turns it off.
It is on by default, because without data there is no improvement. The cost is about one agent session for
each review round.

## The parts

Each part has one job:

| Part | Job |
|---|---|
| Declaration v31: `next_writer` for each document type | Who writes the next document. In this step only the appraisal reads it |
| `thread.session_id` (migration) | The agent session that wrote the item. `agent_session` already has its verb, prompts, model and run. A run is not sufficient: one review run stores items of several sessions. Old items have none and are not counted by prompt |
| `agent_session.declaration` (migration) | The declaration version that the session used. A revision has only the version of its save |
| Table `appraisal` (migration) | One row for each item and view (as raised, as missed): outcome, right type, reason, sure or not, the prompt and model of the appraiser, and the owner's correction |
| `assistants/appraisal.py` | Selects the items, runs the session, checks and saves |
| `prompts/appraise-system.md`, `appraise.md` | The questions above |
| `RunCoordinator` | The two starts |
| API and the page "Review quality" | The result |

## The page

```
Review quality                                     Document type [PRD v]

              Items  Useful  Wrong doc  Settled  Not true  No effect  Missed
Drafting          5       4          0        1         0          0       -
Review 1         12       8          3        1         0          0       1
Review 2          4       4          0        0         0          0       0

By prompt      review v10, declaration 31, sonnet       16 items   75% useful
Most frequent  Wrong document: belongs in the FRD (3)              Show items

Not sure (2)
  "What does the user see after a cancel?"    wrong document -> FRD
  Reason: the PRD gives no user steps ...                [Right] [Change]
```

- The rounds are apart, because a second round always has fewer items than the first.
- Fewer than 20 items for a prompt: the page shows the counts and no percentage.
- The owner can correct any outcome. The correction counts in place of the agent's outcome. The page shows how
  often the owner and the agent agree. Nothing asks the owner to do this.

## Test run before the build

With throwaway scripts, on the trial data, before any of this is built: an agent sorts the 54 PRD findings, names
the weak point of the prompt and proposes a change. Then the old and the new prompt review the same saved PRD
three times each. If the appraisal does not find the problem that is known (16 of the 54 belong in the FRD), this
design changes first. The result goes here.

## Verify the appraisal, one time

The trial databases have 1,811 items. The driver answered the later ones from the owner's brief.

1. I choose 40 items: PRD, FRD, TDD and low-level TDD, about half of them useless in my judgement.
2. The owner gives each an outcome, and does not see mine or the agent's.
3. The appraiser runs on 15 of them, and we correct its prompt. Then it runs one time on the other 25.
4. **It passes when it agrees with the owner on at least 21 of the 25, and finds at least 80% of the items
   that the owner calls useless.** Agreement alone is not sufficient: an appraiser that always says "useful"
   agrees on about half.

If it fails, the page shows "not verified", steps 3 and 4 wait, and I bring the numbers to the owner. 25 items
give a rough result only; the owner's corrections in real use make it better.

This check is a script in `packages/meridian-core/evals/`. It uses the product's own appraisal code.

## Errors

- The agent fails or stops at its time limit: the items stay with no result, and the next appraisal or the next
  start of Meridian takes them.
- The server stops during an appraisal: nothing is saved in part, because the rows of one appraisal are
  written in one transaction.

## Tests

- The choice of items, the two starts, "no lock", a failure, an item with two results, items of several sessions in one run, the items left at a start, and the counts with
  an owner's correction: with a recorded engine and a real test database.
- The page: unit tests and a check of the rendered page.
- The quality of the outcomes: only the check with the owner's 40 labels. It uses a real model, so it is not in CI.

## Left to the builder

The names of columns and routes, the text of the prompts, the place of the page in the navigation.
