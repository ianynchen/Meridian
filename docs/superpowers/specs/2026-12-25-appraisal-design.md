# Appraisal: Meridian scores what its agents raise (MERIDIAN-241, step 1)

Status: approved by the owner on 2026-12-25.

## Intent

Meridian must improve its own prompts. This is a function of the product, not a side project. For that it
must first know which of its findings and questions were useful, which were not and why, and what it missed.
Each round of real use gives that data: the agents raise items, the owner answers, and later documents show
what an earlier review did not see. Today nobody reads that data again.

The full loop has four steps. **This design is step 1 only.**

| Step | What Meridian does |
|---|---|
| 1. Appraise | After each round, an agent sorts the items of the round. Meridian saves and shows the result |
| 2. Correct the reviews | One rule for all types: a decision has options and a recommendation, a correction has the finished text, and the review looks for the larger question; the scores show the effect |
| 3. Compare | Meridian runs an old and a new prompt on the same saved documents |
| 4. Propose | When the scores show a repeated problem, an agent proposes a prompt change, step 3 tests it, the owner approves it |

## The owner's decisions (2026-12-25)

1. **One rule for every document type.** An item belongs in the highest document where a decision is missing or
   the text is wrong. When the PRD has the principle and only a case is missing, the case belongs in the FRD. When
   the PRD has no principle, the decision belongs in the PRD, also when it looks like a detail. (This replaces
   "missing features and behaviour belong to the FRD".)
2. **An item is worth raising when at least one is true:**
   1. The person who writes the next document would go wrong.
   2. A choice serves a requirement or goal badly. The item names the requirement, what goes wrong in a
      probable case, and another choice that serves it better.
   3. A requirement does not serve the PRD goal that it comes from. The item is on the document that holds
      the requirement, and quotes the goal.
3. **An item needs a decision, a correction or nothing.** A decision has two or more good answers: the agent gives
   the options and a recommendation, and the owner chooses. A correction has one sensible answer, which follows
   from what is decided: the agent gives the finished text, and the owner accepts or refuses it.
4. The owner gets a question that the owner can answer. Not "can the converter read scans?", but "must the import
   read scans: must, wish or not needed?" A "must" is then a hard requirement for the TDD.
5. A review may question a decided decision one time, only with the three parts of 2.2.
6. Real use is the main source. Trial data only verifies that the appraisal is good.
7. A human does as little as possible.
8. From 2026-12-23: an evaluator must not need LangFuse. So the results are in Meridian's database.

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
| Scores by code only (accepted = good) | No cost, but wrong: an owner also accepts a finding that is in the wrong document or that asks too little |

## What it judges

**1. Each item that an agent raised** (a finding, or a question of a drafting step). The same questions serve every
document type. Only the list of what each type owns is different, and it is in the declaration.

| Question | Answers |
|---|---|
| What is needed? | `decision`, `correction`, `nothing` (not true, already settled, or no change of meaning) or `not-decided` |
| In which document? | The highest one where the decision is missing or the text is wrong |
| Was it raised in a good way? | `good`, or the first fault: `wrong-document`, `question-for-a-correction`, `wrong-person`, `no-options` |

| Example | Result |
|---|---|
| PRD: "What do you promise when the user closes the tab during an import?" | decision, PRD |
| PRD: "What happens to a goal with no metric?" (the PRD says: a missing metric is asked) | FRD: `wrong-document` |
| FRD: "The test file has one paragraph, but the test moves a second one. Which is correct?" | correction, FRD: `question-for-a-correction` |
| TDD: "The import saves a revision, but the FRD says that the owner accepts a draft" | correction, TDD |

An item is **useful** when something is needed and it was raised in a good way. An item on a decided decision with the
three parts of 2.2 counts as open the first time. `not-decided` is for an item where two careful people would disagree; the counts leave it out.

**2. The round as a whole.** A view of one item does not show a question that is too small. So the agent also reads all
items of the round together, and names at most three of each:

- **A decision that the review did not ask for**, and the items that touch only a part of it. Example: three items ask
  about a mark after an edit, but none asks if the mark must stay correct for the whole life of the PRD.
- **Text that belongs in a later document.** Example: the PRD names the converter library.

**3. A problem that somebody else found** gets `missed` or `came-later`. It is `missed` when an agent could have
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
later: the questions are about the item, and the answer is only a help. When Meridian starts, it appraises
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
order: the real problem, the reason with a quote, the three answers, and whether it is sure. The reason comes first because a model
that gives its verdict first rarely changes it (arXiv 2611.21678). Code checks that each item has one result
and that each quote is in the text; the existing repair turn handles a bad output.

The agent also gets the items that were raised on the document before the round, with their state and reason: a
review is told not to raise them again, so they are not "not asked", and a later finding of the same problem is not
a miss. A narrow re-check reads only the changed blocks, so the agent judges its items but not the round as a whole.

**The model** is a profile in `[agents.verbs] appraise`, like each other verb. The shipped example sets
another model than the reviewer, because a model can favour its own work. `[agents] appraisal` turns it off.
It is on by default, because without data there is no improvement. The cost is about one agent session for
each review round.

## The parts

Each part has one job:

| Part | Job |
|---|---|
| Declaration v31: `owns` and `next_writer` for each document type | The decisions that the type owns, in one line, and who writes the next document. In this step only the appraisal reads them |
| `thread.session_id` (migration) | The agent session that wrote the item. `agent_session` already has its verb, prompts, model and run. A run is not sufficient: one review run stores items of several sessions. Old items have none and are not counted by prompt |
| `agent_session.declaration` (migration) | The declaration version that the session used. A revision has only the version of its save |
| Table `appraisal` (migration) | One row for each item and view (as raised, as missed), and one for each result of the round as a whole: the answers, the reason, sure or not, the prompt and model of the appraiser, and the owner's correction |
| `assistants/appraisal.py` | Selects the items, runs the session, checks and saves |
| `prompts/appraise-system.md`, `appraise.md` | The questions above |
| `RunCoordinator` | The two starts |
| API and the page "Review quality" | The result |

## The page

```
Review quality                                     Document type [PRD v]

              Items  Useful  Wrong doc  Bad question  Nothing needed  Missed
Drafting          5       4          0             0               1       -
Review 1         12       6          2             3               1       2
Review 2          4       4          0             0               0       0

By prompt      review v10, declaration 31, sonnet       16 items (too few for a percentage)
Most frequent  A question where a correction is enough (3)        Show items
Not asked      Must the mark stay correct for the whole life of the PRD?

Not sure (2)
  "What happens to a goal with no metric?"    decision, FRD: wrong document
  Reason: the PRD says that a missing metric is asked ... [Right] [Change]
```

- The rounds are apart, because a second round always has fewer items than the first.
- Fewer than 20 items for a prompt: the page shows the counts and no percentage.
- The owner can correct any outcome. The correction counts in place of the agent's outcome. The page shows how
  often the owner and the agent agree. Nothing asks the owner to do this.

## Test run before the build (done 2026-12-25)

Throwaway scripts on the trial data; nothing in Meridian changed. The owner and Claude gave 28 answers together (20 on PRDs,
3 on FRDs and 5 on TDDs and low-level TDDs); one stays open. For 24 more findings there is only Claude's answer.

- **The first idea was wrong.** Claude had said that 16 of the 54 PRD findings belong in the FRD. Of the 20 that the owner
  judged, one does. The real faults: the question is too small, it is a question where a correction is enough, or it asks
  for a technical fact.
- **The final questions, two runs, Opus:**

| Check | Run 1 | Run 2 |
|---|---|---|
| PRD findings: need and document as in the joint answers | 13 of 19 | 14 of 19 |
| Other types, joint answers: correct document | 8 of 8 | 8 of 8 |
| Other types, joint answers: decision or correction | 7 of 8 | 6 of 8 |
| Other types, Claude's answers (32, these 8 included): correct document, or nothing needed | 29 of 32 | 29 of 32 |

- **The view of the whole round** named, in both of its runs, larger questions that the owner had also seen, for example
  the life of the mark, and "is 'nothing is lost' a promise or a best effort?". The view of one item never did.
- **Limits.** The questions were written after the joint answers, so these numbers are too good. Nearly all findings are
  about one product. The line between the PRD and the FRD is the weakest place.
- **Items and round in one session** (tested after the approval, two runs): need and document on the PRD 16 and 14 of 19, correct
  document on the other types 8 of 8, two times, and no wrong quote. So one session for each round is enough.
- **Not run:** an old and a new review prompt on the same PRD. That is the first test of step 2.

## Verify the appraisal, one time

The 28 joint answers are used up: the questions were written from them. So the check needs new findings.

1. I choose 25 findings that nobody has judged: PRD, FRD, TDD and low-level TDD.
2. The owner gives each what is needed and in which document, and does not see the agent's answer or mine. Then we
   discuss each difference. Only the answer that we both agree on counts.
3. The built appraiser runs one time on them.
4. **It passes when need and document are both as agreed for at least 21 of the 25.** On the PRD it is below that today.

If it fails, the page shows "not verified", steps 3 and 4 wait, and I bring the numbers to the owner. 25 findings give a
rough result only; the owner's corrections in real use make it better.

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
- The quality of the outcomes: only the check with the 25 joint answers. It uses a real model, so it is not in CI.

## Left to the builder

The names of columns and routes, the text of the prompts, the place of the page in the navigation.
