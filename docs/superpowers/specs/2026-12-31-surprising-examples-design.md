# Surprising examples before an FRD is approved (MERIDIAN-295)

Status: approved by the owner, 2026-12-31.

## Intent

An FRD says: "The system charges a fee for each calendar day that a book is late." The text is clear, so a review can pass it. But
a book that comes back one minute after midnight costs a full day, and perhaps the owner does not want that. Today the owner finds
this after the build. Then the FRD, the design, the code and the tests must change.

Before the owner approves an FRD, Meridian shows at most five concrete cases where clear text gives a result that can surprise. For
each case the owner says "Correct" or "Change it".

**Goals**

- The owner sees the surprising results of the text before approval, as cases with values.
- A confirmed case becomes an acceptance criterion, so it gets a test by the path that all criteria have.
- The number of questions stays small, and the examples come to an end.

**Not goals**

- Gaps, conflicts and text with two meanings: the review finds those.
- Other document types than the FRD.
- Examples for an FRD that is ratified already.
- The examples prompt in "Evolve" (the prompt improvement).

**What would make it a failure:** dull examples. The owner would then press "Correct" without reading.

## Decisions of the owner (2026-12-31)

1. The owner must answer each example before the FRD can be approved.
2. A separate agent finds the examples, after the review (approach A).
3. A confirmed example becomes an acceptance criterion of its requirement. A short re-check follows, as after each change.

## Approaches

| | How | Trade-off |
|---|---|---|
| **A (chosen)** | A separate session with one task, inside the review run | It looks only for surprises; the review of an FRD takes some minutes more |
| B | One more task in the prompt of the review | No extra session; that agent looks for faults and has many other tasks |
| C | A button "Show me examples" that must be pressed before approval | The owner chooses the moment; one more step, and a late change of the text |

From other products: Kiro shows accepted and rejected scenarios and keeps only the surprising ones; fspec collects examples before
it writes scenarios (`docs/research/software-factories.md`, idea 2). For A there is one measurement of our own, on low-level TDDs:
the review found 6 of 10 planted defects, and with a second session that had one task 9 of 10 (`completeness-pass.md` §1). It
supports A and does not prove it for examples.

## How it works

### 1. When it runs

The session is a part of the review run of an FRD, as the completeness pass is for a low-level TDD: after the checks of the review's
output, before the items are stored. So the examples and the findings of a review appear together.

It examines a set of requirements, and it does not run when the set is empty:

- **The first time:** all requirements of the FRD.
- **The first time, for an FRD that was ratified before:** only each requirement that is new, or whose statement changed, since the
  last ratification. Example: a small PRD change sends an old FRD to a new review; it brings no examples on requirements that are
  built already.
- **Later, in a full review or a re-check:** each requirement that is new, or whose statement changed, since the last review run in
  which the session succeeded, and each one whose example was withdrawn (part 6). A requirement for which the owner answered an
  example is left out, also when its text changed. A ratification that is later than that review run takes its place: a
  ratified requirement with no change is not examined again.

A new or changed acceptance criterion does not put its requirement in the set. So an answer to an example never brings a new example
for the same requirement, and the examples end.

When the session fails (time, engine), the review does not fail. The next review examines the same set. An FRD can then be approved
with no examples, and the page says: "The examples were not made: <reason>. Press Review to try again."

### 2. What the session does

It reads the whole FRD, the ids of the requirements to examine, the findings of the present review, and each earlier example with
its answer. It can read items of the PRD with `read_items`. It has at most 300 seconds.

Its task: for each requirement, try concrete cases at the edges (a limit, a moment in time, zero, a repeat, two rules together, a
rare user) and work out the result that the text gives. Keep a case only when all of these are true:

- The text gives one clear result. When it gives none, or two, that is the work of the review.
- A real user can reach the case.
- A reasonable owner could say "I did not want that".
- No acceptance criterion, decision or out-of-scope entry says the result already.

It gives the best five or fewer, and at most one for a requirement. None is a good answer.

For each example it gives: the `requirement`, a `quote` (the exact words that cause the result), `given`, `when` and `then` with
concrete values, `why` (one sentence: why it can surprise) and `proposal` (one other rule, as a full answer that the owner can send).

### 3. What code checks

- The `requirement` is in the set, and the `quote` is in the FRD or the PRD.
- The example can become an acceptance criterion: code builds the change that "Correct" makes and runs the save checks on it.
- No text is empty, there are at most five examples, and no requirement has two.

A failed check gives one repair turn. An example that still fails is dropped alone, and the run's usage records it.

### 4. How it is stored

Each example is a review item on its requirement: kind `question`, class `example`, rating `blocking`. The existing gate then
refuses approval while one is open. The parts of the example go into a new nullable column `example` (jsonb) of `thread`
(migration 0061). They are stored with the item, in the same transaction.

Special rules for the class `example`:

- It is not rated by the rating pass, not explained by the explain session, and not judged by the appraisal.
- An open or new example does not make the next review a full one: `review_scope` and the count `new_blocking` of the run leave
  examples out. A clean FRD with five answered examples gets a re-check.
- Only the owner closes it. An `answered` entry of the review for it is refused, as for the list "The agent's calls".
- It cannot be deferred.
- The review takes an answered example as input of the owner and does not question it (one rule in `review-system.md`).

### 5. The three answers

**Correct.** One press, no agent. Meridian adds the behavioural criterion (`given`, `when`, `then`) to the requirement with the next
free id and closes the example as `accepted`, both in one transaction. As each save, this opens a review request. "Correct" is
refused while a suggestion from "Change it" on the same example waits for a decision: the two answers would give opposite criteria.

**Change it.** The owner takes the proposal or writes another rule. The answer goes to the present answer run, which suggests the
edit. Two things are new for an example:

- A suggestion must have the case with its new result as an acceptance criterion, new or changed. Code checks that it changes the
  section, and else asks for a repair. The run can also give no suggestion, as today: when the answer is not clear or is in conflict
  with the PRD, it raises a finding. The example then stays open, and the owner answers again.
- With more than one suggestion, each one must have the criterion, because the owner can accept only one, and that closes the
  example. A suggestion that removes the requirement needs no criterion: "remove this rule" is a normal answer.
- When the owner accepts the suggestion, the example closes as `answered` in the same transaction. When the owner rejects the
  suggestion, the example stays open.

**Not useful.** The owner rejects the example with a reason. The FRD does not change. The rejection is final: no review judges the
reason. This is the way out for a wrong or silly example.

### 6. When the text changes under an open example

An example is out of date when the statement of its requirement, or the criteria of that requirement, changed after the example was
made, or when its `quote` is not in the text any more. Example: the owner accepts the fix of another finding, and it adds a grace
period to the same requirement. The result in the example can then be wrong. "Correct" and "Change it" are off, with the line "The
text changed after this example. Press Review." The next review closes it as `withdrawn` and examines its requirement again. An
edit by hand of the requirement also closes its open examples as `withdrawn`, not as `answered`.

### 7. What the owner sees

In "Waiting on you" and in the Items list, the same block:

```
Example · REQ-LIB-007
"The system charges a fee for each calendar day that a book is late."

  Given  a book that is due on Monday
  When   the reader returns it on Tuesday at 00:01
  Then   the fee is one full day

Why look at it: one minute costs the same as a full day.

Is this what you want?
  [ Correct ]

  Or change it:
  ( ) Add a grace period of one hour.
  ( ) Other: [                         ]
  [ Change it ]

  Reason: [                ]  [ Not useful ]
```

After "Correct", the item says "Confirmed: added as AC-LIB-007.3". After "Correct" or "Not useful", the example stays in view with
its result until the owner loads the page again. The normal reply box and the check box "Suggest edit from this
answer" are not shown for an example. The page follows the present style; the build goes through impeccable and a screenshot check.

### 8. The setting

A switch "Examples" with the other passes in the settings panel (`[agents] examples_pass`), **on by default**. The session has its
own verb, `examples`, of the agent type reviewer, so its model can be set as for each other verb. The replay of old reviews
("Evolve") and the evaluations keep it off.

### 9. The measure

- The run's `usage["examples"]`: the requirements examined, the examples, the dropped ones with the reason, the tokens, the state.
- The metric `meridian.examples` with the label `meridian.result`: `raised`, `correct`, `changed`, `not_useful`, `withdrawn`. One
  log line for each. No text, id or path goes out.
- One Grafana panel, "Surprising examples", with these five counts.

How to read it: many `changed` means that the examples find real problems. Almost only `correct` means dull examples. No code acts
on it.

## Parts

| Part | Its one task |
|---|---|
| `assistants/examples.py` | The set of requirements; the session's input; the checks; the items |
| `authoring/examples.py` | The answers: the criterion of "Correct", the closes, "out of date" |
| `authoring/example_metrics.py` | The metric and the log line |
| Prompts `examples.md`, `examples-system.md`, `examples-repair.md` | The session |
| `assistants/review.py` | One new task in the list of review tasks, before the rating pass; `review_scope` and `new_blocking` leave examples out |
| Web: `ExampleItem.tsx` | The block of part 7 |

The API gets the field `example` on an item (with `current`: true or false) and the switch in the settings. The routes stay the same:
accept, reply, suggest and reject.

## Tests

Test first, each through the real path with a scripted agent:

- The first review of an FRD stores the examples as blocking items; Ratify refuses until each is answered.
- "Correct" adds the criterion with the next id and closes the item; when the save is refused, neither happens.
- The review after five "Correct" is a re-check, not a full review, and gives no new examples.
- "Change it": a suggestion with no criterion goes back for repair; Accept closes the example; Reject leaves it open.
- "Change it" with an unclear answer: the run gives a finding and no suggestion, and the example stays open.
- "Not useful" opens no review request.
- An FRD that was ratified before the first session: only its changed requirements are examined.
- A changed statement brings its requirement into the set; a changed criterion does not; an answered requirement stays out.
- A new criterion from another fix makes the example of that requirement out of date. It is refused, then withdrawn at the next review, and its requirement is examined again.
- A failed session leaves the review successful, and the next review has the same set.
- A TDD or PRD review never starts the session, and neither does a review with the switch off.

One live test with a real agent, not in CI: an FRD with the calendar-day rule. The session must give at least one example on it, and
"Correct" must store it. A person reads the examples; a test cannot say if they surprise.

## Known limits

- A requirement with two surprising cases shows only the better one.
- An owner-answered requirement that changes a lot later gets no new example. The normal review still reads it.
- One agent judges what is surprising. There is no second one that filters; the measure tells if that is needed.
- A criterion is always behavioural. A limit such as "95 % in 2 seconds" cannot be an example.

## Left to the builder

The words of the prompts, the exact texts of refusals, the names inside the new files, and the layout details of part 7.
