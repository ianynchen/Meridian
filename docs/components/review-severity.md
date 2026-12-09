# Review severity (MERIDIAN-91)

Status: built, 2026-11-27; measured 2026-11-27 (§5): the prompt rules gave no gain. Closed 2026-12-08 (§7).
Scope: every document type; the measure is on the low-level TDD.

## 1. Why

A review item is `blocking` or `advisory`. The declaration's test for `blocking` is: "If this
item stays as it is, would someone who builds from this document build the wrong thing, or be
unable to build it?" Ratification is refused only while a blocking item is open.

In trial 6 (the Import service low-level TDD, 2026-11-27) the gate allowed Ratify while about
10 items that pass this test were open. Each was rated `advisory`. Examples:

- "What is the clock of the deadline that the service passes to the mapper?" The mapper
  compares the value with its own clock, so a wrong clock fails every import at the time cap.
- "Who calls release and drop?" Two statements disagree; a builder who follows one leaves the
  lock held.
- "What do status and cancel do when the store raises StoreError?" The model's own note said
  "Probable: any database outage during an import", and it still rated the item advisory.

## 2. Measured cause (trial-6 database, 2026-11-27)

The 10 items (11 entries; one item came through two paths) came through three paths:

| Path | Items | Cause |
|---|---|---|
| 1. Builder sort, pile `agent-call` | 4 of the 10 `agent-call` items of this document | Code rates every `agent-call` item advisory (`_builder_sort`). The prompt's test for the pile is "the coding agent can make the call". A coding agent *can* pick a clock, a type or a shutdown rule, but a wrong pick breaks the build when another component depends on it. |
| 2. Review, by its own rating | 5 (2 `conflict`, 1 `ambiguous`, 1 `missing`, 1 `out-of-lane`) | The rule "State the real scenario and how probable it is. When it is not probable, rate it advisory" names only the advisory side. The model rates a probable scenario advisory too. |
| 3. Revise runs | 2 (1 `conflict`, 1 `confirmation`) | The revise prompt has no rating rule for an item that a run raises because it cannot make a change (a conflict that the owner's note leaves). |

Other facts from the same database:

- Only 1 item of the whole trial carries `(quote not found)`, so the code that stores a
  finding with a bad quote as advisory is not a cause.
- Across the three trial-6 documents, 25 of the 44 `conflict` findings are advisory. 4 of the
  25 say "same root as" another finding, and 1 is the `(quote not found)` item.
- A blind judge (a subagent that did not see the ratings) applied the blocking test to the 43
  conflicts with found quotes. Of the 24 stored advisory, it rated 13 blocking and 11
  advisory. Of the 19 stored blocking, it rated 13 blocking and 6 advisory. It said "probable"
  for all 11 advisory ones. Its reason: one statement is the authority (the parent's contract,
  a decided decision) and the other is stale wording, so a builder still builds the right
  thing. So "every conflict is blocking" is wrong for about half of them, and a code rule is
  dropped (§3.1).
- The judge also rated 2 of the 10 items of §1's list advisory (b084d5a5, b4a876c6). Two
  judges of the blocking test do not agree, so the measure (§5) uses 3 judges by majority.

## 3. Design

Three changes, all in prompts, and one small code change for §3.2. Each keeps the owner's rule
that a low-probability case is advisory (review-fitness §2: "Low probability: rating
`advisory`").

### 3.1 Prompt: when a `conflict` is blocking

The review prompt says which conflicts are blocking: a builder can follow either statement, and
the two give different builds. A conflict where one statement is clearly the authority and the
other is only stale wording is advisory.

Not chosen: code that stores every checked conflict as blocking. The judge's data (§2) shows
that about half of the trial-6 advisory conflicts are right as advisory.

### 3.2 Prompt and code: the builder sort's test

- The `agent-call` pile keeps its advisory rating. Its test changes from "the coding agent can
  make the call" to "any reasonable call gives a correct build".
- A question that touches what another component sends or receives, what happens when a step
  fails or stops, or two statements that disagree, goes to `owner`.
- Code: an `owner` entry may also carry a `call`. The blocking finding then ends with
  "Proposed call: …", so the owner can accept it in one reply. Today a `call` on an `owner`
  entry is dropped.

### 3.3 Prompt: the blocking side of the probability rule

The review rule names both sides: a probable scenario where a builder builds the wrong thing is
blocking; advisory only when the scenario is not probable, or the document is already right to
build from.

## 4. The exact prompt changes

### 4.1 `review-builder.md`

Old:

```
- `agent-call`: the documents do not answer it, and the coding agent can make the call. Give
  in `call` the call that you propose. Meridian raises an advisory `[plannable]` finding on
  the question's block, with your call.
- `owner`: only the owner can answer it. Meridian raises a blocking `[plannable]` finding on
  the question's block.

Give null for a `quote` or a `call` that the pile does not use.
```

New:

```
- `agent-call`: the documents do not answer it, and any reasonable call gives a correct
  build: the choice stays inside this component, and no other component, contract, flow or
  test depends on it. Give in `call` the call that you propose. Meridian raises an advisory
  `[plannable]` finding on the question's block, with your call.
- `owner`: the documents do not answer it, and a wrong call can make the build wrong. This is
  always so when the question is about what another component sends or receives (a type, a
  unit, a clock, who calls what), what happens when a step fails or is stopped, or two
  statements that disagree. Give in `call` the call that you propose, or null when you have
  none. Meridian raises a blocking `[plannable]` finding on the question's block, with your
  call, so that the owner can accept it in one reply.

Give null for a `quote` that the pile does not use, and for the `call` of an `answered` entry.
```

Added to the example paragraph:

```
The question "Which clock gives the deadline that the service passes to the mapper?": give
`owner`, because the mapper compares the value with its own clock. The question "What is the
name of the helper that builds the log line?": give `agent-call`.
```

### 4.2 `review-system.md`, the class list

Old:

```
- conflict: two statements disagree, or the document and its parent disagree.
```

New:

```
- conflict: two statements disagree, or the document and its parent disagree. It is
  blocking when a builder can follow either statement and the two give different builds. It
  is advisory when one statement is clearly the authority (the parent's contract, a decided
  decision) and the other is only stale wording.
```

### 4.3 `review-system.md`, "For each finding on a criterion"

Old:

```
- State the real scenario and how probable it is. When it is not probable, rate it
  advisory.
```

New:

```
- State the real scenario and how probable it is. Then rate it by the blocking test. When
  the scenario is probable and a builder who follows the text builds the wrong thing, or
  cannot build it, rate it blocking. Rate it advisory only when the scenario is not
  probable, or when the document is right to build from and the finding only makes it
  clearer. A `goals-fit` finding stays advisory. A gap in what another component sends or
  receives, or in what happens when a
  probable step fails, is blocking, unless the text leaves it to the low-level TDD of a named
  component. Example: "status raises StoreError while the database is down; probable: any
  outage while the page polls" is blocking. A clearer name for a field is advisory.
```

The same rating rule also goes into the paragraph "## What you review" (after "Give each
finding its class."), so that an `ambiguous` or `conflict` finding that is not on a criterion
gets it too:

```
Rate each finding by the blocking test: blocking when a builder who follows the text builds
the wrong thing, or cannot build it, in a probable scenario.
```

### 4.4 The design text that follows the code

- design-review-loop §5: an `owner` entry may carry a `call`.
- Each changed prompt file gets a new `hash:` and `updated:` (prompt-versions).

## 5. Measure (before the PR is merged)

The trial-6 database stays as it is. The measure uses a copy (`meridian_sev_test`).

1. **Offline, done (§2):** the blind judge on the trial-6 conflicts. It removed the code rule.
2. **Replay, the prompts:** cut the copy back to the state at the start of the Import service
   review that raised the 10 items: delete the revisions, runs, threads and messages made after
   that review started (as `r7/cut2.sql` did for trial 4). Then the review reads the same latest
   revision, the builder pass runs again (no succeeded full review), and no later thread
   suppresses the items. Run the builder pass and one full review 2 times with the old prompts
   and old code, and 2 times with the new prompts and the §3.2 code.
3. **Judge:** 3 blind judges (subagents that do not see the ratings or the arm) rate every
   item of the 4 reviews by the blocking test. The majority of the 3 is the judged rating.
   - Under-rated: the judge says blocking, the review says advisory.
   - Over-rated: the judge says advisory, the review says blocking.
4. **Targets:**
   - under-rated items fall by at least half;
   - over-rated items rise by at most 2 for each review. Each blocking item costs the owner a
     reply. On a low-level TDD it cannot be deferred, and a rejection requests a review before
     Ratify, so a wrong blocking item can cost a review run.
   - Two runs for each arm on about 10 items is a small sample. The result is given as a range
     (the lower and the higher run), not as one number.
5. Path 3 (answer runs) is not replayed and not changed; see §6.

If a target fails, I bring the numbers to the owner before any more change.

## 6. Known limits

- Path 3 (2 items of answer runs) is not changed. The judge rated one of them (b4a876c6)
  advisory. Record as an issue if answer-run conflicts are mis-rated again.
- The trial-6 `confirmation` (e31b54a9) came from an answer run that broke "Raise no new items".
  This design does not cover it. Record as an issue if it comes again.
- The judges are models. Their ratings drift; the measure uses 3 by majority, and compares old
  and new prompts under the same judges, so the drift affects both sides.
- All three changes are prompt rules: the model can still mis-rate.

## 7. Outcome (closed 2026-12-08)

- **The §5 replay ran on 2026-11-27.** Under-rated items: old prompts 3 of 12 and 7 of 14; new
  prompts 6 of 15 and 4 of 9. The target (under-rated items fall by at least half) failed. The
  prompt rules stay, because they did no harm.
- **The rating pass** (`rating-pass.md`) came next. Against the owner's gold set of 20 items, it
  agreed on 3 of 20; with the rule "the builder is a coding agent" (never committed), on 11 of 20.
  The target was 18. About half of the errors come from design intent that a rater cannot know.
  The pass stays off.
- **Owner ruling (2026-11-28):** "missing severity is ok, but missing an issue is bad". The owner
  can decline a model's item. So the aim moved from the rating to finding every issue: the
  completeness pass (`completeness-pass.md`, PR #79).
- **Known issues, recorded and not designed for:**
  - a review's rating can be wrong in both directions (trial 7: an item whose own text says
    advisory was stored as blocking). The owner decides severity, item by item;
  - the owner's probability rule for a coding agent is not settled: a rare gap that code must
    handle (a race, a failure, a clean-up), blocking or advisory? Settle it if the rater is
    taken up again;
  - the rater's "coding agent" rule was not committed. A new rater needs new gold data (the
    owner's ratings from trials).
