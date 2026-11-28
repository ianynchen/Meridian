# The rating pass (MERIDIAN-91)

Status: built, 2026-11-27. Follows review-severity.md, whose prompt rules stay.

## 1. Why

A review finds problems and rates each one in the same run. The rating is unstable and often
wrong (review-severity §5, replay of the trial-6 Import service review, 6 reviews, 80 items):

- Two Sonnet reviews of the same revision with the same prompts rated 1 and 11 items blocking.
- 3 blind Opus raters that only rated the items agreed on 67 of the 80. Against their majority,
  the reviews mis-rated 3 to 7 items each (Sonnet) and 4 each (Opus).
- Sonnet raters agreed with each other almost as often (63 of 80), but rated 15 more items
  blocking than the Opus raters, all in one direction.

So a separate step that only rates, on Opus, is the most stable rating we measured. The owner's
gold set (40 items, `~/Documents/meridian-severity-gold-set.md`) will say how accurate it is.

## 2. What it does

At the end of a review run, after the review's output passes every check and before the items
are stored, one more session rates the review's findings. Code stores the rater's rating.

Example: the review raises "[failure] status raises StoreError while the database is down" as
advisory. The rater reads the note and the block that the finding is on, and rates it blocking:
a route builder who follows the text does not handle the error, and an outage while the page
polls is probable. The finding is stored blocking, with the rater's reason at the end of its
note.

## 3. Design

### 3.1 Where it runs

- Inside the review run, in its `submit` step, after `ChecksFailed` is not raised and before
  `apply_review`. So the rating is never stored twice, the gate never sees the review's rating
  first, and no migration is needed (no new run row, no new thread state).
- The rater is a second session of the same run, opened with the verb `rate`. The engine picks
  the profile by verb (`profile_for`), so `[agents.verbs] rate = "opus"` puts the rater on Opus
  while the review stays on its own profile.
- `rate` is a session verb, not a run verb: a new `SESSION_VERBS = {"rate"}` beside `RUN_VERBS`,
  which the `[agents.verbs]` check also accepts. `rate` takes a profile name only (no limits
  table: the rater has no tools, and §3.6 sets its time). No `agent_run` row has it, so the
  migrations' verb CHECK, the API and the page need no change.
- The session id is a new canonical UUID; the session is closed in `finally`.
- The rating runs after `if found: raise ChecksFailed(found)` and before
  `usage["new_blocking"]`. It keeps the order of the items, because the evidence rows link to
  the items by index.
- The rater runs only on an attempt whose output passed the runner's checks. If `apply_review`
  then refuses that output, the next attempt that passes calls the rater again: one more Opus
  session in that case.

### 3.2 What it rates

A review raises only findings (the schema fixes `kind` to the classed kind). Rated:

- the review's own findings whose quotes code found, also on a `parent_changed` request;
- false-claim findings (their quote is the claim);
- the builder sort's `agent-call` findings. They start advisory, so the rater can only keep them
  advisory or raise them. This replaces review-severity §3.2's "the `agent-call` pile keeps its
  advisory rating": the rater applies the blocking test to each one.

Not rated, the rating stays:

- the builder sort's `owner` findings: blocking by rule, because only the owner can answer them
  (design-review-loop §5);
- a finding whose note starts with `(quote not found)` (code rule: advisory);
- a `goals-fit` finding (prompt rule: advisory). Code test:
  `note.removeprefix(_QUOTE_NOT_FOUND).startswith("[goals-fit]")`;
- code findings: the "fix did not land" findings, the tool-limit finding, and the evidence
  findings of `_evidence_output`.

A routed item (`parent_item`) is rated. The service's cite rule (`_routed`) can still make a
cited routed item blocking after the rater; `usage["rating"]` records the rater's rating, not
the stored one, in that case.

### 3.3 The rater's input

For each item: its number `n`, class, note, `quote` and `quote_other`, and the text of the
block it is on (its section and the item's fields, or the narrative block). For an item on a
whole section (`item: null`), the section's id and the first lines of each of its items, cut to
the prompt size rule. For an item with
`parent_item`, the parent item's text. No tools: the judges were stable with less input.

### 3.4 The rater's prompt

`rate-system.md` (system) and `rate.md` (the items). The rules:

- The blocking test, from the declaration's `ratings`.
- The owner's probability rule: a scenario that is not probable is advisory; a probable one that
  builds the wrong thing is blocking.
- A `conflict` is blocking when a builder can follow either statement and the two give different
  builds; advisory when one statement is clearly the authority and the other is stale wording.
- A gap in what another component sends or receives, or in what happens when a probable step
  fails, is blocking, unless the text leaves it to the low-level TDD of a named component.
- Rate it advisory only when the scenario is not probable, or when the document is right to
  build from and the item only makes it clearer.
- A `goals-fit` finding stays advisory (a second guard; code does not send them).
- A `[plannable]` finding: blocking when a wrong guess by the coding agent makes the build wrong.
- Rate each item on its own. Do not rate an item down because another item names the same
  problem.

Output: `{"ratings": [{"n": int, "rating": <a declared rating>, "why": str}]}`. Code checks one
entry for each `n`, a declared rating, and no control character in `why` (the service refuses a
note with one, `door-control`, and the review cannot repair a note it did not write). A failed
check gets one repair turn in the same session. The rater has at most 2 turns. If both fail,
the review keeps its ratings.

### 3.5 What code stores

- The rater's rating replaces the review's rating of each rated item.
- When the rating changes, the note ends with "(Rating pass: <why>)", so the owner sees why.
- `usage["rating"]`: the number rated, each change (`n`, from, to), the rater's tokens, and the
  state (`ok`, or `failed` with the reason). `usage["new_blocking"]` counts after the pass.
- The prompt files go into the run's prompt record (`record.update` in `submit`, because only
  the review verb's prompts are added at the start).
- The rater's tokens are in `usage["rating"]` only; the run's top-level token totals stay the
  review's.
- Each new prompt file has its `hash:` frontmatter (prompt-versions).

### 3.6 When the rater fails

The review keeps its own ratings, and `usage["rating"]` records the failure. The rater runs
inside the review's time cap, so it has its own inner timeout: the smaller of 300 seconds and
the cap's time left less 30 seconds. On that inner timeout the review keeps its ratings and
records `failed`; the review's cap itself never fires inside the rater. With less than 60
seconds left, the rater does not run.

### 3.7 The switch

`[agents] rating_pass`, default `false`. The measure (§1) shows that a Sonnet rater over-rates,
so the pass is turned on with an Opus profile for `rate`, and the RUNBOOK says so. It applies to
every review (full, narrow, parent changed) of every document type: the rule is the same for
all types.

### 3.8 Opus 5.5 needs a newer Claude Code

Tradewind pins `claude-agent-sdk==0.2.151`, which bundles Claude Code 2.1.258. That version
refuses Opus 5.5 (2.1.280 or newer is needed). 0.2.189 (Claude Code 2.1.332) works.

- Tradewind: a PR that moves the pin to 0.2.189, with its gate. The owner merges and tags.
- Meridian: the PR of this design moves the Tradewind tag.
- Until the tag exists, the measure uses a throwaway environment with 0.2.189.

## 4. Measure

1. **Consistency:** the rater on the same items 3 times (the items of one replay review). Target:
   the 3 agree on at least as many items as the Opus judges did (84% all three). One review has
   about 13 items, so the result is a range, not one number.
2. **Replay:** 2 reviews on the cut-back trial-6 copy (review-severity §5) with the pass on (Opus).
   Report each review's ratings before and after the pass.
3. **Agreement with the Opus judges:** the same 3-judge blind method on the replay items. This is
   agreement, not accuracy.
4. **Accuracy:** when the owner has rated the gold set, a script builds the rater's input for
   those 40 items from their thread ids in the replay copies (`meridian_sev_*_test`) and runs
   the rater on them. Only the items the rater would rate (§3.2) count. Its ratings are compared
   with the owner's. Target: at least 90% agreement. Below that, a model
   rater is not good enough, and this design is changed.

## 5. Known limits

- The rater does not rate items that revise runs raise (path 3 of review-severity). Record as an
  issue if they are mis-rated again.
- The size rule weighs only the rater's items, not the text of `rate.md` around them: a
  prompt can pass `prompt_chars` by that text (about 500 characters).
- The rater adds one Opus session to each review: about 1 to 2 minutes and the cost of one Opus
  turn on the items only.
