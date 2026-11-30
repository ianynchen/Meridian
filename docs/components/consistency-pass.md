# The consistency pass (MERIDIAN-87, option B)

Status: built, 2026-11-27. Scope: the low-level TDD, and the TDD since 2026-11-29 (§8).

## 1. Why

In trial 4 the low-level TDD needed 6 more review rounds after the first review. Of the 14
blocking findings in those rounds, 10 came from fixes, not from faults in the first draft
(MERIDIAN-87): an answer run changed a fact in some blocks, and another block that states the
same fact kept the old text. The answer run sees only a slice of the document, and the narrow
re-check reads only the changed blocks and their neighbours, so nothing looks for the stale
copies elsewhere. The next full review finds them, one per round, and each costs the owner a
reply.

Measured before this design (MERIDIAN-87 comments, 2026-11-27):

- A detect-only pass (the changes, plus the whole document, in; the stale blocks, as plain
  text, out) named 4 of the 8 stale blocks of 6 trial fixes by majority of 3 runs, with 0-1
  other blocks per run, in 10-26 seconds. It finds a fact still written in its old form, in
  the same or other words. It does not find a conflict that must be reasoned out (an order of
  steps, an example that a new rule makes invalid); only a full review finds those.
- Options tested and dropped: write each fact once (D: no fewer copies, no shorter draft,
  less stable design runs); update every mention (M: 2 of 8, larger prompts); two first
  reviews (E: about 0.4 more faults found early).
- About half of the copies come from review fixes, not from the first draft (control first
  drafts: 74-109 extra copies; the ratified trial-4 document: 207).

Goal: move the stale copies that a round of answers leaves into the same round, so that the
owner accepts one fix and the next review does not find them.

## 2. Goals, non-goals, anti-goals

Goals:
- After a round of accepted answers, find the blocks that the round's changes made stale, and
  offer one suggestion that fixes them, before the next review reads the document.
- Cost the owner at most one Accept for each round.
- Cheap: one short model pass for each round; one fix run only when the pass finds something.

Non-goals:
- Conflicts that must be reasoned out (order of steps, invalid examples). They stay with the
  full review.
- The FRD and PRD. (The TDD was a non-goal until trial 7 showed the gain; see §8.)
- Removing copies from the document (option D failed).

Anti-goals (a failure even if it works):
- The agent changes the document without the owner's Accept.
- The pass raises items that the owner must reply to (that moves work, it does not cut it).
- The fix changes blocks that the pass did not name.
- The pass runs again and again in one round (a loop).

## 3. Approaches

1. **A consistency step when the owner presses Review (chosen by the owner).** Described
   below.
2. After each accepted answer: earlier, but about 50 passes and 50 small suggestions for one
   low-level TDD, and the fixes of two answers in one round can conflict.
3. Inside the review, as findings: cheapest to build, but each stale block becomes an item
   that the owner must reply to, so it saves no owner work.

## 4. The design

### 4.1 When it runs (code decides)

On the owner's Review of a TDD or a low-level TDD (§8; `start_review`), before the review starts, code
starts a `consistency` run when all of these are true:

- the document is a TDD or a low-level TDD;
- it has a succeeded full or narrow review (the first review of a low-level TDD has the
  builder pass instead);
- the latest revision differs from the revision that the latest succeeded review read (its
  base revision) in at least one block;
- no `consistency` run has started since the latest succeeded review started (one pass for
  each round: this stops the loop after the fix is accepted).

Otherwise the review starts as today. The open review request stays open through the whole
step; the review answers it.

### 4.2 The pass (turn 1 of the `consistency` run)

Input:
- The round's changes: each block that differs between the latest review's base revision and
  the latest revision, before and after, named by its item id (or its section and name when
  it has no id). A deleted or added block is shown as such.
- The whole latest document, rendered as the other runs render it.

Task (prompt `consistency.md`, system `consistency-system.md`): find each other block whose
text the changes made false, out of date or inconsistent (an old signature, argument, value,
rule or order of steps; a scenario whose example no longer fits). A block that only becomes
less complete, or that agrees, is not a finding. Report only what the changes caused.

Output: one text field (never an array of objects: MERIDIAN-86). Records:

```
BLOCK: <item id, or section and name>
TEXT: <the words that are now wrong>
WHY: <what the change made them wrong>
```

or `NONE`. Code parses it as the decisions output is parsed (labels, markdown around a label
allowed). A name that is not a block of the document, or a block that the round changed, is a
`consistency-format` finding for the repair turn. The run's usage records the named blocks
and the counts.

### 4.3 The fix (a revise run that code starts)

- `NONE`: the run succeeds, and code starts the review at once (as the builder pass chains
  to its review).
- One or more blocks: the run succeeds, and code starts one revise run (verb `revise`, no
  item) with a note that code writes from the records: "These blocks no longer agree with the
  latest accepted changes. Make each agree. Change only these blocks." plus each BLOCK, TEXT
  and WHY. The run's usage marks it `consistency_fix`, with the named block ids.
- The fix may only `replace` a named block: code refuses an insert, a delete, or a replace of
  any other block (finding `consistency-outside`; the `answer-unseen` check alone allows
  inserts anywhere, so it is not enough). The run raises no item (finding
  `consistency-item`); the one exception is the tool-limit item that code itself adds. It
  makes one suggestion.
- The suggestion waits for the owner, as every suggestion does. The review request stays
  open.

### 4.4 After the fix

- The owner accepts the fix (`/suggestions/{id}/accept`): code starts the review at once (no
  second click) when the suggestion's run is marked `consistency_fix`, a review request is
  open, and no review run has started since that fix run. The consistency condition is false
  now (one pass for each round), so the review starts. (Builder call: the accept route
  reaches the runner through the API's dependencies.)
- The owner rejects it, or the fix run fails or makes no suggestion: the owner presses Review
  again, and the review starts (the pass does not run twice).
- A failed `consistency` run (refusal, three bad turns, time cap) never blocks the review:
  code starts the review, as for a failed builder run.

### 4.5 Suggestions still waiting at Review

The pass reads only accepted text, as the review does. An answer suggestion that still waits
when the owner presses Review is not part of the round's changes; if the owner accepts it
later, the next round's pass covers it. (Builder call: the owner normally accepts the
answers of a round before Review; blocking the pass on waiting suggestions would add a rule
for a rare case.)

### 4.6 What the owner sees

- A run "consistency" before the review, then either the review, or a suggestion whose reason
  lists the stale blocks.
- The page keeps polling between the consistency run, its fix run and the review, as it does
  between the builder run and its review.

### 4.7 Settings

- Verb `consistency` in the agent limits (`[agents.verbs.consistency]`): the time cap of
  every run (1800 s), 3 attempts, no tools, no web.
- A config switch `[agents] consistency_pass = true` (default true) so a trial can turn it
  off.
- A migration adds the verb `consistency` to the run verbs, as `0020-builder-verb.py` did for
  `builder`.

## 5. Measures for the trial

For each low-level TDD drive: consistency runs, blocks named, fixes accepted or rejected, and
for each review after the first: blocking findings, and how many were stale copies (a block
that kept a fact that an earlier accepted change changed). Compare with trial 4: 6 more review
rounds after the first, 14 late blocking findings, 7 of them stale copies. The run counts are
in each run's usage; which late findings were stale copies is counted by hand, as in
MERIDIAN-87.

## 6. Left to the builder

- Where the chain lives (`start_review` and the suggestion accept path), the store queries
  for "changed blocks since the latest review's base", and how the note is rendered.
- The exact prompt words, within §4.2 and §4.3, and the examples (from another domain).
- The web page label of the new verb, and `keepsPolling` (`runStatus.ts`) for `consistency`
  and for a `revise` run with `consistency_fix`, as for `builder`.
- Tests: unit tests for the condition and the parser; integration tests with the fake engine
  for the chain (NONE → review; records → fix run → Accept → review; reject → Review →
  review; a failed pass → review; the pass does not run twice in a round).

## Built

Commits: `73f6be7` (the verb and its switch), `89276cf` and `10e1311` (prompts and the
stale-block parser), `ce9d39a` (the pass runs before a low-level review), `35c1da5` (the fix
run and the review after its Accept), `67ffc88` (the fix makes one suggestion).

Settled in the build:
- The fix run makes one suggestion (`consistency-one-suggestion`). Two suggestions would need
  two Accepts, and the review could start before the second fix lands.
- The fix run gets the same read tools as other revise runs.
- `AuthoringService.get_suggestion` is added.

Known limits (recorded, not fixed):
- The pass prompt does not use the prompt-size rule. A prompt that is too large fails the
  pass, and the review still starts.
- The label of a removed block can equal the positional label of a live block.
- `consistency-outside` names the block id.

## 7. Parent changes (MERIDIAN-90, design 2026-11-27, built 2026-11-27)

### 7.1 Why

The pass reads only the child's own changes. When the parent changes, the child keeps its old
text until a full review finds the conflict, one round late. Trial 5: a TDD answer made
`CON-PRI-04.assemble` return `known_ids`, and the low-level TDD still said that two components
compute it (2 of review 2's 4 blocking findings). Trial 6: TDD revision 37 added inputs to
`create_imported_document`, and the low-level TDD still said the contract had none (b084d5a5).

What exists already (DEC-0016, journey §7): a parent save makes a ratified child draft at
once; the child cannot ratify while an ancestor is draft; a parent re-Ratify opens a
`parent_changed` review request on the child, which makes the child's next review full (R5).
So the child's next Review is the one place where the child returns to Ratify after a parent
change. The pass runs there.

### 7.2 Approaches

1. **At the parent's re-Ratify, one pass for each child.** Rejected: a TDD with several
   low-level TDDs gets several passes and several fix suggestions at once, for documents the
   owner may not work on now; each pass needs that child's run lock, which a child in a round
   holds.
2. **In the child's own pass, at its next Review (chosen, owner 2026-11-27).** Each child gets
   the parent's changes at its own Review. One pass and one fix for each round, as today.

### 7.3 The design

- **The parent's changes.** At a child's Review, the parent's changes are the blocks that
  differ between a *from* and a *to* revision of the parent:
  - *to*: the parent's latest ratified revision (the child cannot be reviewed against a draft
    parent: the gate already refuses Ratify then, and the pass skips the parent part while the
    parent is draft);
  - *from*: the parent revision that the latest succeeded `consistency` run of this child
    read (its usage records `parent_revision`), else `parent_diff_base` (the revision the
    child's latest ratification pins, or the one the child was made from).
  - A pass records the *to* revision in its usage as `parent_revision`, also when it found
    nothing, so the next pass starts there and no parent change is checked twice.
- **When the pass is due.** §4.1 becomes: the child changed since its latest review (as
  today) **or** the parent's changes are not empty. The other conditions stay: a low-level
  TDD, a succeeded earlier review, and no pass since that review started.
- **The input.** The prompt gets a second list, "The parent's changes", with the parent's
  item ids, before and after, marked as the parent's. The task stays §4.2: name each block
  **of this document** that the changes made false or out of date. A parent block name is not
  a label of this document, so the parser already refuses it (`consistency-format`).
- **The fix.** As §4.3: one revise run, only the named child blocks, one suggestion, and the
  review starts on its Accept. The WHY of each record says what changed, the parent's change
  included.
- **The parent's labels** carry the prefix `parent: `: the TDD and the low-level TDD share
  sections, so an unprefixed parent label could also be a label of the child.
- **A child of a child.** Only the direct parent is read. A change two levels up reaches the
  child through its parent's own re-Ratify (the parent goes draft, then its review and pass).

### 7.4 Measures

In the next low-level trial: the parent changes that reached the child, the child blocks
that the pass named because of them, and the late blocking findings that were parent-change
conflicts (trial 5: 2 of 4; trial 6: at least 1).

### 7.5 Left to the builder

The store query for the parent's changed blocks (reuse `changed_since` on the parent's
revisions), the prompt words (ASD-STE100, examples from another domain), and the tests: a
parent change alone makes the pass due; the pass records `parent_revision`; a second Review
does not send the same parent change again; a parent block name is refused; a draft parent
gives no parent part.

### 7.6 Built

`consistency_due(runs, changed, parent_changed)`; `_ConsistencyRuns.parent_changes` (from, to,
blocks); the pass prompt's section "The parent's changes"; the pass usage adds
`parent_changed` (a count) and `parent_revision`. Tests: `test_consistency_due.py`
(`test_a_parent_change_alone_is_due`), `test_consistency_pass.py` (a parent change alone runs
the pass with the parent's changes; the same parent change is not sent twice; a draft parent
gives no parent part; a parent label is refused).

Known limit (recorded, not fixed): the parent's changed blocks are counted against the parent's
latest revision, not the ratified one read for the text; they are the same while the parent is
ratified, and a save to the parent between the two reads is the only gap.

## 8. The TDD too (MERIDIAN-109, 2026-11-29)

### 8.1 Why

Trial 7 measured the pass on four low-level TDDs: 27 consistency runs and 8 fix runs, and the
low-level documents settled fastest (the Meridian API in one re-check). The TDD had no pass,
and it had the long tail: about nine re-checks in one day, each with one or two new real gaps,
mostly side effects of earlier fixes. Example: a fix let `convert` return markers such as
`[unsupported chart]`; a block of the TDD that states the Draft runner's readable-text rule
kept the old text. Each TDD fix then sent three or four children back for a review.

### 8.2 The design

The same pass, with no new mechanism:

- **When:** as §4.1 and §7.3, for a TDD as for a low-level TDD: on the owner's Review, after a
  succeeded review, when the TDD changed since that review or its parent (the FRD) changed
  since the TDD was last checked against it, and no pass ran since that review started.
- **The pass, the fix and the measures:** as §4.2 to §5. The system prompt names "a design
  document (a TDD or a low-level TDD)".
- **Not changed:** the builder pass stays a low-level step; the FRD and the PRD get no pass.
- **The children:** a TDD fix still reaches each child through §7 (the child's own pass reads
  the parent's changes at its next Review). This section only makes the TDD itself consistent
  before its review.

### 8.3 Measures

In the next trial: the TDD's consistency runs, the blocks named, the fixes accepted, and the
TDD re-checks after the first review (trial 7: about nine).
