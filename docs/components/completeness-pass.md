# The completeness pass (MERIDIAN-91)

Status: built, 2026-11-28.

## 1. Why

The owner's rule: a wrong rating or a wrong item costs one Reject; a missed problem costs a wrong
build. So the review must find every problem first.

A seeded-defect test measured what the review misses (2026-11-28). Ten defects were put into the
trial-6 Import service low-level TDD, revision 8, the state before its first review. Two full first
reviews (Sonnet, the current `main`) each found **6 of 10**, the same six:

- **Found:** contradictions. A number in one place against three others; an order of steps
  against another statement; a renamed function; two test scenarios against the design; a
  contract input against its use.
- **Missed:** omissions. A failure path removed; a clean-up step removed from one finish path; a
  field removed from its definition but still used; an output removed from a contract but still
  used by the next step. When something is gone, no two statements disagree, and the review does
  not notice.

A focused session with one task, "find what is missing", ran on the same document, 2 times on
Sonnet and 2 times on Opus:

| Run | Missed seeds it found (of 2, 4, 5, 10) | Other gaps: real / false |
|---|---|---|
| Sonnet 1 | 5, 10 | 9 / 2 |
| Sonnet 2 | 2, 5, 10 | 7 / 4 |
| Opus 1 | 4, 5, 10 | 13 / 0 |
| Opus 2 | 4, 5, 10 | 15 / 2 |

No run found the contradiction seeds (1, 3, 7), which the review found. So the two tasks add up:
the review and one Opus run together found 9 of 10.

## 2. What it does

In a full review of a low-level TDD, after the review's output passes its checks, one more session
(the "complete" session) runs four checks over the whole document. Its gaps become findings of the
same review, before the rating pass and before the items are stored. So they are rated, stored,
explained and shown like any other finding, and the owner can reject a wrong one.

Example (seed 5): ImportJob's field list no longer has `known_ids`, but CD-PRI1-05 still keeps
`known_ids` in the job. The session raises: "CD-PRI1-05 uses ImportJob.known_ids, but the ImportJob
entity has no field known_ids", class `missing`, quoting CD-PRI1-05.

## 3. Design

### 3.1 Where it runs

- In the review run's `submit`, after `if found: raise ChecksFailed(found)`, and before the rating
  pass. Its gaps are appended at the **end** of `new_items`, and their indices are added to the
  rating pass's candidates (`rate_at`) and to the explain session's (`explain_at`), so they are rated,
  counted in `new_blocking`, stored and explained like the review's own.
- The evidence rows link to the items by index (`rows(threads)` zips the items that
  `_evidence_output` saw with the stored threads). The gaps come after those items, so `rows` gets
  only the first threads (`threads[:n]`, `n` = the number of items before the gaps).
- When `apply_review` refuses the review's own output and the attempt repeats, the pass does not
  run again: its checked gaps from the first run are kept (the run lock keeps the document the
  same) and appended again.
- A side session (the pattern of `_side_session`): the session verb `complete` (`kind="session"`
  in `actions/table.py`, a profile name only), its own inner time-out, at most 2 turns (one
  repair), and no effect on the review when it fails. `_side_session` gets a `seconds` parameter:
  the pass has at most 300 seconds, and it leaves at least `_RATE_LEAST` for the rating pass after
  it.
- Only in a **full** review of a **low-level TDD** (the four checks are about operations, flows and
  their endings). A narrow re-check does not run it. Other document types: record as an issue if
  the owner wants it there.

### 3.2 Its input

- The whole document (`render_markdown`, the full text), and the `read_items` tool with its own
  `ReadBudget`, for the parent's items.
- The review's own new items (number, section, item, note), with the rule: do not raise a problem
  that one of them already states. Duplicates stay a prompt rule, as for the review itself
  (design-review-loop §6).
- The open items of the document (their notes), with the same rule.

### 3.3 The four checks (its prompt, `complete-system.md`)

The text of the tested prompt (comp test, 2026-11-28), in ASD-STE100:

1. **Endings.** For each operation and each flow, list every way it can end: success, each failure,
   cancel, time-out. For each ending, check that the document says what is cleaned up (a lock, a row,
   memory, a session, a registry entry) and what is written. A gap: an ending with no clean-up or no
   final write, where other endings have one.
2. **Names.** For each name that a step uses (a field, a type, a function, a setting, an error),
   check that its definition exists and holds it.
3. **Inputs and outputs.** For each step that uses what another step or contract operation gives,
   check that the other one produces it.
4. **Errors.** For each error that an operation can raise or receive (also from a race, such as two
   writers), check that an entry says what happens.

Only gaps where the document is silent or incomplete; no contradictions and no wording (the review
does those). The builder is a coding agent that follows the text. At most 25 gaps, the clearest
first. When several blocks have the same gap, raise one gap that names all of them (the review's
rule), so a field missing from its definition gives one gap, not one for each use. A neutral
example (a library loan), not from a trial document.

### 3.4 Its output, and the checks

A schema with only what a gap needs: `section`, `item`, `note`, `quote` and `rating` (no
`parent_item`, no `quote_other`). Code sets `kind` to the classed kind and `class` to `missing`.
The note starts with "[complete: endings]", "[complete: names]", "[complete: inputs]" or
"[complete: errors]", so the owner and the measure see where it came from. This prefix is not a
criterion id; no code reads it.

Each gap passes, before it joins `new_items`, the same item checks that `apply_review` runs, through
**one shared helper** that both call: `ReviewItem` validation, the operation anchor (`op_anchor`),
the note checks (`_note_findings`) and the item-level document checks (`ITEM_CODES`) on the
reviewed revision. So a gap can never make `apply_review` refuse the review's output.

- The quote rule applies as for the review: a quote that is not in the text makes the gap advisory
  with `(quote not found)` (with no `parent_item`, it never becomes a repair finding).
- A gap that fails an item check gets one repair turn; a gap that still fails is dropped alone, and
  `usage["complete"]` records it. The other gaps stay. The review's own items are never touched.
- `usage["complete"]`: the number of gaps, by check, the dropped ones, the tokens and the state.

### 3.5 The switch and the model

`[agents] completeness_pass`, default `false` until the measure (§4) passes; `[agents.verbs]
complete` names its profile. The test says Opus: it found as many missed seeds as Sonnet with fewer
false gaps (0 and 2, against 2 and 4).

## 4. Measure

The seeded test again, with the product code, on **fresh** seeded copies (made again from the
trial-6 database cut back to before the first review, with the 10 seeds applied to revision 8; the
earlier copies already hold a first review). Each starts with the same 3 open items as before. Check
before each run: the latest revision is 8, and the review scope is full. The pass is on (Opus), and
the same blind judge matches the items. When gaps are counted by prefix, a note can start with
`(quote not found) ` and end with `(Rating pass: …)`.

- **Target: at least 9 of 10 seeds found in each review** (the review's items and the pass's gaps
  together).
- **Duplicates:** how many of the pass's gaps state a problem that a review item already states.
  Target: at most 2 per review.
- **False gaps:** at most 3 per review.
- Time and tokens for each review.
## 5. Known limits

- One document and 10 seeds; the seeds were placed by a model. The next trial is the real test.
- Seed 2 (a failure path removed after a race) was found by one run of four.
- The review loop: each full review runs the pass, and a model finds some new gaps each time. The
  owner can end the loop (owner, 2026-11-28: finding most issues comes first), so it is not tested.
- The pass adds items for the owner to read: about 13 to 15 real gaps on the trial document. By the
  owner's rule, a missed problem costs more than an extra item.

## 6. Measured (2026-11-28)

On fresh seeded copies, with the product code and the pass on (Opus), two full first reviews each
found **8 of 10** seeds (the review alone: 6 of 10), with 0 duplicates and 1 and 2 false gaps. The
pass added seeds 5 and 10 (a field missing from its definition, an output missing from a contract).

Seeds 2 and 4 (a failure path removed after a race; a clean-up removed from one ending) were found
by no product run, in 14 runs of these variants: the default; the review's items left out of the
prompt; effort "xhigh" (about 7 minutes a run; "max" passed 15 minutes with no result); an
analysis field before the gaps; a `search_document` tool; the document replaced by an outline, so
the session had to read and search (it did: 22 calls in 2 runs). A free agent with Claude Code's
tools, reading the file and answering in a file, found seed 4 in 3 of 6 runs and seed 2 in 1 of 6.

So an omission in one branch of one flow is hard for a model to find in prose. The planned fix is
structural: flows stored with their endings, each ending with its clean-up, checked by code
(MERIDIAN-94). One run of the analysis variant was refused by the model's safety filter on a
normal design document; the pass failed alone, as designed.
