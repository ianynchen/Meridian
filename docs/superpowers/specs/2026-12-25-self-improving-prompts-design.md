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
8. **The start is a setting in the Settings panel: manual or automatic**, after how many reviews, and how many rounds. The number of reviews
   applies to both modes: automatic starts then, and manual enables the button then. Manual is the default, to save cost.
9. **Everything is in the portal.** There is no command. The button is called "Evolve" and is on every page.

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
start ─────────► learn (GEPA) ──► final check ──► offer ──► owner approves ──► active version
                  │      ▲                                                        │
                  └──────┘ replay + score          next reviews use it ◄──────────┘
```

### 0. What may change

Only the part of a prompt that the replays test. For the review that is the text on what to look for, what is worth a finding, how to
rate it and how to write it. The rest stays as it is: coherence groups, narrow re-checks, claims, replies, rejections. A replay
does not use those rules, so a loop could remove them and nobody would see it. The part that may change moves to its own file.

### 1. Start

The Settings panel gets a section "Prompt improvement":

```
Start          [ manual ▾ ]        manual | automatic
Start after    [ 10 ] reviews      both modes
Rounds         [ 12 ]              the most new texts that one improvement tries
```

**One rule says when an improvement is ready, for both modes:** at least "Start after" reviews were judged since the last improvement ended,
one or more of them has a bad result, none runs, and no offer waits for the owner.
A review that started before the last approval does not count (decision of 2026-12-26), so that the approved text gets its own reviews first.

- **Manual** (the default): when it is ready, the button "Evolve" is on. Before that it is off.
- **Automatic:** when it is ready, Meridian starts it. After an improvement that failed or was stopped, Meridian does not start the next
  one by itself, because a usage limit would then cost again and again; the owner presses "Evolve".
- **Rounds:** in one round the agent writes one new text, and Meridian tests it on the learning documents. Fewer rounds cost less and find
  less. GEPA has this limit (`MaxCandidateProposalsStopper`).

An improvement that failed or was stopped does not use up its reviews: the button stays on.

**The button "Evolve" is at the right end of the site header, so it is on every page.** The words beside it always open the page "Prompts".

| State | At the right of the header |
|---|---|
| Not ready | "6 of 10 reviews", and "Evolve" as an outline, off. With enough reviews and no bad result: "no bad results" |
| Ready | "12 new reviews", and "Evolve" on a light ground |
| Running | "Round 4 of 12" and the tag "evolving" (state colour `work`); in the later steps "Final check" in place of the round |
| An offer waits | "Check new prompt" on the ground `you`, which opens the page "Prompts" |

"Evolve" opens a small panel under it: the new reviews and bad results, the rounds, the time (about 2 hours), "Start", and a link to the settings.
It asks one time because the button is on every page and one press costs more than an hour of reviews. On a narrow window the group goes to its own line.

An improvement runs inside `meridian serve`, one at a time. The page "Prompts" shows its step, the texts tried and their scores while it
runs, and has a "Stop" button.

### 2. Replay and score one review

**Replay.** Meridian copies one saved revision and its ratified parents into a scratch schema of the same database, runs the
normal review there with the text under test, and drops the schema. So the review is the real one, with all its checks,
and nothing on the owner's document or in its scores changes. It replays the revision of the document's first full review, because
later ones have points that the owner already settled. A replay is always a first, full review: no earlier items,
no source code, no web.

**Score.** The appraiser of MERIDIAN-256 judges it. It is not told which version it judges. The score of one review is

    2 × useful / (2 × useful + bad + not asked + known defects not found)

This is the F1 score, the usual measure for "finds what matters, and little else". A prompt that says almost nothing gets a low
score, and a prompt that says everything too. "Bad" is: wrong document, bad question, nothing to do. A review with nothing to find and no finding scores 1.
An answer that fails the review's checks also after the repair scores 0. Any other failure (a usage limit, a time limit, no connection, the
appraiser) is not the fault of the prompt: it gives no score, see "Errors".

### 3. Learn

GEPA gets the part of the active version that may change, replays it, and gives the proposer agent that text with, for each bad
result, the finding, the fault and the appraiser's reason. The agent returns a new text. GEPA replays it on the same documents, keeps
it when the score is higher, and goes on from the best versions until the limit. We use our own instructions for the proposer: those of
GEPA ask for facts of the domain, and a prompt must hold general rules only.

A new text is refused before any replay when it is more than 25% longer than the text in the repository, or when it has an item id or the title of a
document of this improvement.

**Luck.** With few documents, the version with the highest score is often only lucky: in a simulation where no new text was
better, the winner still showed a gain of about 0.1. So the best three versions get five more replays on the
learning documents, and the best average goes to the final check. If that is the active version, the improvement ends as "no gain shown".

### 4. Final check

The best version and the active version each review the check documents and the control documents, ten times each.

1. **Bad findings:** compared only on documents that the learning never used.
2. **Known defects:** counted on all control documents, 15 in total. A loss is one defect or more, on average. A judge matches findings to
   defects; it moves from the check script into Meridian. 10 of the 15 are on documents of the learning, and the page says so.
3. **The score** is not lower on the check documents. Else a prompt that only says less could win.
4. **Not more than 25% more findings.** Else a prompt could win when it splits each finding into two.
5. **Larger than the normal difference:** a permutation test inside each document (one-sided, 5%).

| Result | What happens |
|---|---|
| All five, and one third fewer bad findings | Offered as clearly better |
| All five, and less than one third | Offered as "smaller gain" |
| Else | Not offered. The page shows it in the history, with the reason |

**What ten runs can show** depends on the bad findings of the active version in one run over the check documents (simulation):

| Bad findings in one run | Chance to show "one third fewer" | Chance to show "half" |
|---|---|---|
| 2 | 27% | 48% |
| 4 | 44% | 77% |
| 6 | 61% | 92% |

So the first work is to measure the current prompt on the check documents. The more real documents there are, the better the loop sees a gain. The
report says "no gain shown", never "there is no gain".

### 5. The documents

- **Real documents:** each document with a judged full review. A PRD and all documents below it go together, because a review reads
  the parents. Each such family is for learning or for the check, chosen once and kept, so no text moves from one to the other. The first real family is for the check, which has only one small PRD today.
- **Control documents:** the test documents that we have. Import PRD (4 known defects) and Import FRD (6) are for learning,
  Order Tracker PRD (5) and the Shift Swap PRD and FRD (no known defects) for the check. They ship with Meridian, so the loop works before there are many real documents.

The check has one document of each type: the newest real one, else the control one. The learning gets at most one real document more. The control
documents with known defects always stay.

### 6. Approve

The page "Prompts" shows for each prompt: the active version, the version on offer with the changed text, the numbers of
both versions, and the history with the reason for each result. The owner can:

- **Approve:** the next run uses the version. Runs that work now finish with theirs.
- **Refuse**, with a reason. The proposer gets that reason in the next improvement.
- **Use this version** on any earlier one, the file included. Not while an improvement runs or an offer waits, because
  the offer is compared with the version in use.

**An offer** is an improvement that ended with a gain, that has no decision, and that started from the version in use. An
improvement of MERIDIAN-259 is an offer too. The version number is assigned at the approval: one more than the highest one until then.

```
Prompts
Review prompt  version 12, from the improvement of 26 Dec     New reviews  3 (a start needs 10)

New text                                                            [ waits for you ]
The new text is clearly better: 90% fewer bad findings.
[ Approve ]  [ Refuse ]
… the numbers and the changed text, as today

Versions
12   in use    improvement of 26 Dec, approved 27 Dec
11             the file of Meridian                                 [ Use this version ]
```

The page "Review quality" already counts by prompt version, so real use shows if the new version is as good as promised.

## The parts

| Part | Responsibility |
|---|---|
| `PromptVersions` | The offer, the versions, approve, refuse and "use this version". It says which text is in use. |
| The prompt module | Which text a prompt name has now: the text under test inside a replay, else the version in use, else the file. The one place that loads a prompt. |
| `ReviewReplay` | One review of one saved text with one prompt text, in a scratch schema. It says if a failure is the fault of the prompt. |
| `ReviewScore` | The counts and the score of one replay. |
| `PromptLearner` | The GEPA adapter: replay, score, feedback, proposal. It is the only part that imports `gepa`. |
| `FinalCheck` | The comparison and its result. |
| `PromptImprover` | The steps of one improvement. It uses the parts above and knows nothing of reviews. |
| `Improvements` | Starts, stops and records improvements in `meridian serve`, one at a time. The API and the automatic start use it. |

Another prompt joins with its own replay and score. An improvement has its own engine, as development has, so a change of the settings
does not wait for it. Its telemetry is marked, so the Grafana numbers of real reviews stay correct.

## What it reports (the owner, 2026-12-25)

- **LangFuse:** one session for each improvement, with the traces of the improvement and of each replay, and their numbers. No text of a document, a prompt or an agent.
- **Grafana:** successes, errors and duration of the improvements and of the replays; the evolution score, for the current text and the new ones; a table with the version of each prompt that is in use. Replays do not count as real reviews.
  With MERIDIAN-260 the score of the real reviews, one line for each version, in the same graph. It has no part for known defects, so compare it only with itself.
- **Loki:** the start, each step and round, each repeat after a failure, and the end.

## Cost

One review with Sonnet 5.6 took about one minute, and its price at API rates was 0.29 USD in the real run. The judge comes on top.
The number of rounds is a setting. The other limits are fixed:

| | Reviews | Time |
|---|---|---|
| Learn, 12 rounds | about 60 | about 75 min with two documents (two at a time) |
| The best three again, and the current one | 30 to 40 | about 17 min |
| Final check | 20 for each document | about 35 min for the five control documents, and more for each real one |

So a first improvement takes about 2 hours beside the normal work; the first real one cost 95 USD at API prices. All of it is on the subscription.

## Errors

- A replay that fails for a reason outside the prompt (no connection, a usage limit) is repeated one time; then the improvement ends as
  "failed" with the reason, and no version changes. GEPA itself hides such errors, so our adapter keeps the first one and stops it.
- A stop of Meridian, or the button "Stop", ends the improvement as "stopped". What it tried stays on the page. The owner can start a new one.
- A scratch schema that a crash left behind is dropped at the next start. Its name has a fixed prefix.

## When Meridian itself is updated

A new release can change the file of a prompt, for example because the output has a new field. An older stored text would
then not fit the code. So **when the file changes, the file is active again**, the page says so, and the next improvement
starts from the file and tries the stored text as its first proposal.

## Not in this work

- Approval by Meridian alone. The owner approves each version, also after an automatic start.
- Other prompts than the review's. Each needs its own replay and score.
- The review criteria in the declaration, and the prompts of the appraiser. A loop that changes its own judge can cheat.
- Code reviews.

## Limits

- The loop can only learn what the appraiser sees. The appraiser is weakest on the line between PRD and FRD. The known defects are
  the one check in the loop that does not come from it. The owner's corrections change only the counts that the owner sees before a start;
  a replay makes new findings, so they cannot correct its score.
- Today there are no real documents, only trials of one product. The first improvements learn from the control documents.
- Replays have no source code and no web, so rules about claims on today's system are not tested.

## Beside this work (MERIDIAN-261)

`VERIFIED`, its field in the API and the text "Not verified yet" go from "Review quality". `appraisal_eval.py` loses `choose` and the limit of 21.

## Order of the work

The risk is in the learning, so it comes first. Each is one ticket and one PR.

1. (MERIDIAN-259, done) The loop, the button "Evolve", the page "Prompts", and one real improvement: clearly better, 90% fewer bad findings.
2. (MERIDIAN-260) The versions in the database, approve, refuse and go back, the setting manual / automatic, and the score of the real
   reviews in Grafana.
3. (MERIDIAN-264) The documents: see "Changes after the first real improvement". Independent of 2.

## Changes after the first real improvement (2026-12-26)

The first improvement worked, but its text has four weak points: it invents a value, it leans to the Import product, no TDD was in the
test, and in one test on a TDD it did not raise a security gap. **There are no real documents today, so they cannot correct this.** So
MERIDIAN-264 does this:

1. **Two TDDs become control documents:** the Import TDD to learn, with known defects from the trial (the security gap is one), and a
   Shift Swap TDD, which Meridian writes, for the check.
2. **An invented value is a fault.** The appraiser gives `no-options` also to an item that needs a decision and gives one value as the answer, when no document
   says where the value comes from. The loop then learns it. Example: "delete each swap record 12 months after the shift date".
3. **Real documents take the place of control documents** (section 5). Example: a real FRD replaces the Shift Swap FRD in the check. So the cost does not grow with the number of documents.

Two more documents cost about 25% more: about 2.5 hours, and 120 USD at API prices (an estimate).

## Tests

With recorded engines and a real test database: the replay leaves the real schema unchanged and drops its own; the score; the refused
texts; the results of the final check; a usage limit in the middle; a stop; approve, refuse, go back, and a changed file. The quality of the
loop needs a real model, so it is the real improvement in part 1 and not in CI.
