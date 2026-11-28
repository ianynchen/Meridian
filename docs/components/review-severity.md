# Review severity (MERIDIAN-91)

Status: design, 2026-11-27. Scope: every document type; the measure is on the low-level TDD.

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
- Across the three trial-6 documents, 25 of the 44 `conflict` findings are advisory. A
  `conflict` means that two statements disagree, so a builder must pick one of them. 4 of the
  25 say "same root as" another finding, and 1 is the `(quote not found)` item.

## 3. Design

Four changes. §3.2 to §3.4 keep the owner's rule that a low-probability case is advisory
(review-fitness §2: "Low probability: rating `advisory`"). §3.1 does not look at probability;
that point is open for the owner (§3.1, last bullet).

### 3.1 Code: a checked `conflict` from an agent is blocking

- **Review runs:** in `_quote_rule` (runner), where code already checks the quotes. A
  `conflict` whose two quotes are both in the text gets the rating `blocking`. A conflict whose
  quotes are not found stays advisory, as today. The rule runs there, not in the service,
  because the service sees the note only after `_op_anchor` adds "Operation <name>: " to its
  start, and because the runner then counts the flipped rating in `usage["new_blocking"]`.
- **Answer runs** (revise with the owner's replies): `revise-answer.md` already says "When it
  cannot be written without a conflict, make no change for that part, and raise one finding of
  class `conflict` that quotes both texts." Code stores that finding as `blocking`. Revise items
  have no `quote` fields, so this conflict is not checked against the text. It is a run that
  could not apply the owner's answer, so the owner must look at it in any case.
- **Not changed:** design and details rounds must fix a conflict in their suggestion
  (design-review-loop §3, the repair `coherence-conflict`). The parent-change path, the
  fix-in-child path and lookups already store their conflicts as blocking.
- **Exception:** a `goals-fit` finding stays advisory (`review-system.md`: "A finding on the most
  likely way that a goal fails … is rated advisory").
- This covers path 2's two conflicts and path 3's conflict. It also covers a `fits` conflict on
  a parent change (b084d5a5 in trial 6).
- Code, not a check with a repair turn: a check would refuse about half the conflicts of a
  review and cost a turn each time. The rating is fixed by a rule, so code sets it.
- `review-system.md` and `revise-answer.md` say it, so the model does not argue against it.
- **Open for the owner:** whether a conflict whose scenario is not probable must still be
  blocking (review-fitness §2: "Low probability: rating `advisory`"). §5 step 1 gives the data
  first.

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

### 3.4 Prompt: answer runs say the rating

`revise-answer.md` says that its conflict finding is stored as blocking. No rule is added for a
`confirmation`: an answer run may not raise one (`revise-answer.md`: "Raise no new items,
except …"). The one trial-6 confirmation broke that rule; see §6.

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

### 4.2 `review-system.md`, the quote paragraph

Old:

```
Meridian checks each quote. A finding whose quote is not in the
text, or a `conflict` with only one of its two quotes, cannot be blocking: Meridian stores it
as advisory.
```

New:

```
Meridian checks each quote. A `conflict` with both quotes in the text is blocking: two
statements that disagree make a builder pick one, and Meridian stores it as blocking. A
finding whose quote is not in the text, or a `conflict` with only one of its two quotes,
cannot be blocking: Meridian stores it as advisory.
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
  clearer. A gap in what another component sends or receives, or in what happens when a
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

### 4.4 `revise-answer.md`

Old:

```
When it cannot be written without a conflict, make
no change for that part, and raise one finding of class `conflict` that quotes both
texts.
```

New:

```
When it cannot be written without a conflict, make
no change for that part, and raise one finding of class `conflict` that quotes both
texts. Meridian stores it as blocking.
```

### 4.5 The design text that follows the code

- design-review-loop §5: an `owner` entry may carry a `call`.
- design-review-loop §6: a conflict with both quotes is stored as blocking.
- Each changed prompt file gets a new `hash:` and `updated:` (prompt-versions).

## 5. Measure (before the PR is merged)

The trial-6 database stays as it is. The measure uses a copy (`meridian_sev_test`).

1. **Offline, the code rule:** apply §3.1 to the trial-6 conflicts. 24 advisory conflicts
   flip (25, less the `(quote not found)` one). An independent judge (a subagent that does not
   see the ratings) applies the blocking test to each, and says if the scenario is probable.
   Result: how many flips are right, and how many are right only by the probability rule.
2. **Replay, the prompts:** cut the copy back to the state at the start of the Import service
   review that raised the 10 items: delete the revisions, runs, threads and messages made after
   that review started (as `r7/cut2.sql` did for trial 4). Then the review reads the same latest
   revision, the builder pass runs again (no succeeded full review), and no later thread
   suppresses the items. Run the builder pass and one full review 2 times with the old prompts
   and old code, and 2 times with the new prompts and the §3.1 code.
3. **Judge:** the same kind of blind judge rates every item of the 4 reviews by the blocking
   test.
   - Under-rated: the judge says blocking, the review says advisory.
   - Over-rated: the judge says advisory, the review says blocking.
4. **Targets:**
   - under-rated items fall by at least half;
   - over-rated items rise by at most 2 for each review. Each blocking item costs the owner a
     reply. On a low-level TDD it cannot be deferred, and a rejection requests a review before
     Ratify, so a wrong blocking item can cost a review run.
   - Two runs for each arm on about 10 items is a small sample. The result is given as a range
     (the lower and the higher run), not as one number.
5. Path 3 (answer runs) is not replayed: it needs the owner's replies at that point. The code
   rule covers it, and a unit test proves it.

If a target fails, I bring the numbers to the owner before any more change.

## 6. Known limits

- A "same root as" finding is a second finding for one fix. The prompt already says to raise
  one finding that names all the blocks. §3.1 makes these blocking too. One fix closes all of
  them. But a rejection of each requests a review, so they can add a review run. Record as an
  issue if the replay shows many.
- An answer run's conflict is blocking with no quote check (§3.1).
- The trial-6 `confirmation` (e31b54a9) came from an answer run that broke "Raise no new items".
  This design does not cover it. Record as an issue if it comes again.
- The judge is a model. Its own rating can drift; the measure compares old and new prompts
  under the same judge, so the drift affects both sides.
- §3.2 and §3.3 are prompt rules: the model can still mis-rate. Only §3.1 is certain.
