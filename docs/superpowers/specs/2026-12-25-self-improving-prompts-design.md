# Self-improving prompts (MERIDIAN-258, child of MERIDIAN-241)

## Intent

Meridian improves its own prompts. It scores what a prompt produces (built, MERIDIAN-256), an agent writes a better
version from the bad results, Meridian compares both versions on the same documents, and the owner approves the winner.
The deliverable is this loop, not a better prompt that a person writes. The review prompt is its first user.

## The owner's decisions (2026-12-25)

1. The capability is in Meridian. No hand-written prompt and no side script takes its place.
2. An approved prompt lives in **Meridian's database** and the next run uses it. The file in the repository is the first version.
3. A person does as little as possible: approve or refuse.
4. **Clearly better** means all three: at least one third fewer bad findings; no loss of known defects; a difference
   larger than between two runs of the same prompt.
5. "We might need to settle for less than ideal results." A smaller real gain is offered too, and it says so.
6. No fixed agreement limit for the appraiser (the "21 of 25" of step 1 is dropped).
7. Real use is the main source of documents.

## Approaches

| | A. GEPA (chosen) | B. Our own loop |
|---|---|---|
| What | The library `gepa` (MIT, no dependencies) chooses the version to change, asks an agent for a new text, tests it, and keeps the good ones | We write the same |
| Good | A published method with a stable adapter. Our part is one adapter | No dependency |
| Bad | It is synchronous, so it runs in a thread | We would write again what exists |

Tested with GEPA 0.1.4 and stand-in functions: the adapter and the model call go back to Meridian's async loop, and no
other package is needed. So the model calls go through Tradewind, with the owner's subscription.

## How it works

```
results of real reviews ──► start ──► learn (GEPA) ──► final check ──► offer ──► owner ──► active version
        ▲                              │      ▲                                                 │
        │                     replay + score ─┘                                                 │
        └───────────────────────────────── next reviews use it ◄────────────────────────────────┘
```

### 1. Start

An improvement of a prompt starts when its active version has 20 judged findings since the last improvement, and at least
5 bad findings or decisions not asked among the results. It also starts with a button. One improvement runs at a time.
`[agents] improve_prompts = false` turns the automatic start off.

### 2. Replay and score one review

**Replay.** Meridian copies one saved revision and its ratified parents into a scratch schema of the same database, runs the
normal review there with the text under test, and drops the schema. So the review is the real one, with all its checks,
and nothing on the owner's document or in its scores changes. A replay is always a first, full review: no earlier items,
no source code, no web.

**Score.** The appraiser of MERIDIAN-256 judges it. It is not told which version it judges. The score of one review is

    2 × useful / (2 × useful + bad + not asked)

This is the F1 score, the usual measure for "finds what matters, and little else". A prompt that says almost nothing gets a low
score, and a prompt that says everything too. "Bad" is: wrong document, bad question, nothing to do. A review with nothing to find and no finding scores 1.
An answer that fails the review's checks also after the repair scores 0.

### 3. Learn

GEPA gets the active version, replays it, and gives the proposer agent the current text with, for each bad result, the finding,
the fault and the appraiser's reason. The agent returns a new text. GEPA replays it on the same documents, keeps it when the
score is higher, and goes on from the best versions until the limit.

A new text is refused before any replay when it is more than 25% longer than the file in the repository, or when it has an item id or the
title of a document. A prompt must hold general rules, not the facts of the documents that it learned from.

### 4. Final check

The best version and the active version each review the **check documents**, ten times each.

- **Bad findings** decide, on documents that the learning never used.
- **Known defects** decide too, on the control documents. A loss is one defect or more of 15, on average.
- **Larger than the normal difference** is a permutation test inside each document (one-sided, 5%).

| Result | What happens |
|---|---|
| Clearly better | Offered |
| Real gain, less than one third, no defects lost | Offered as "smaller gain" |
| No gain shown, or defects lost | Not offered. The page shows it in the history |

Ten runs, because few runs miss a real gain. In a simulation with 12 bad findings in each run, a prompt with half the bad
findings passes 97% of the time with ten runs and 86% with five; one with a third fewer passes 53% and 41%.

### 5. The documents

- **Real documents:** each document with a judged full review. A PRD and all documents below it go together, because a review reads
  the parents. Each such family is for learning or for the check, chosen once and kept, so no text moves from one to the other.
- **Control documents:** the test documents that we have. Import PRD (4 known defects) and Import FRD (6) are for learning,
  Order Tracker PRD (5) for the check. They ship with Meridian, so the loop works before there are many real documents.

An improvement uses at most four documents to learn and four for the check, the newest real ones first, and always the control documents.

### 6. Approve

The page "Prompts" shows for each prompt: the active version, the version on offer with the changed text, the numbers of
both versions, and the history with the reason for each result. The owner can:

- **Approve:** the next run uses the version. Runs that work now finish with theirs.
- **Refuse**, with a reason. The proposer gets that reason in the next improvement.
- **Use this version** on any earlier one, the file included.

The page "Review quality" already counts by prompt version, so real use shows if the new version is as good as promised.

## The parts

| Part | Responsibility |
|---|---|
| `PromptStore` | The versions in the database: text, version, hash, state, the version it came from, who decided. |
| `ActivePrompts` | Which text a prompt name has now, the stored one or the file. The one place that loads a prompt asks it. |
| `ReviewReplay` | One review of one saved text with one prompt text, in a scratch schema. |
| `ReviewScore` | The counts and the score of one replay. |
| `PromptLearner` | The GEPA adapter: replay, score, feedback, proposal. It is the only part that imports `gepa`. |
| `FinalCheck` | The comparison and its result. |
| `PromptImprover` | Starts, runs and records an improvement. It uses the parts above and knows nothing of reviews. |

Another prompt joins with its own replay and score.

## Cost

One review with Sonnet 5.6 took about one minute, and its price at API rates was 0.29 USD in the real run. The judge comes on top.
Proposed limits, both settings:

| | Reviews | Time, four at a time |
|---|---|---|
| Learn | 60 at most | about 30 min |
| Final check | 20 for each check document | about 10 min for each |

All of it is on the subscription.

## Errors

- A replay that fails for a reason outside the prompt (no connection, a usage limit) is repeated one time; then the improvement ends as
  "failed" with the reason, and no version changes.
- A stop of Meridian ends the improvement as "stopped". The next start condition begins a new one.
- A scratch schema that a crash left behind is dropped at the next start. Its name has a fixed prefix.

## When Meridian itself is updated

A new release can change the file of a prompt, for example because the output has a new field. An older stored text would
then not fit the code. So **when the file changes, the file is active again**, the page says so, and the next improvement
starts from the file and gets the stored text as a proposal to learn from.

## Not in this work

- Approval by Meridian alone. The owner approves each version.
- Other prompts than the review's. Each needs its own replay and score.
- The review criteria in the declaration, and the prompts of the appraiser. A loop that changes its own judge can cheat.
- Code reviews.

## Limits

- The loop can only learn what the appraiser sees. The appraiser is weakest on the line between PRD and FRD. The known defects and
  the owner's corrections are the checks that do not come from it. A corrected result counts in place of the agent's.
- Today there are no real documents, only trials of one product. The first improvements learn from the control documents.
- Replays have no source code and no web, so rules about claims on today's system are not tested.

## Also in this change

`VERIFIED`, its field in the API and the text "Not verified yet" go from "Review quality". `appraisal_eval.py` loses `choose` and the limit of 21.

## Order of the work

The risk is in the learning, so it comes first. Each is one ticket and one PR.

1. Replay, score, and the learner with GEPA; one real improvement of the review prompt, started by hand. **Stop here and look:** does it find a better prompt?
2. The versions in the database, the final check, approve, refuse and go back, and the page.
3. The automatic start.

## Tests

With recorded engines and a real test database: the replay leaves the real schema unchanged and drops its own; the score; the refused
texts; the four results of the final check; approve, refuse, go back, and a changed file; the start condition. The quality of the
loop needs a real model, so it is the real improvement in part 1 and not in CI.
