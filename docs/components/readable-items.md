# Readable review items (MERIDIAN-91)

Status: built, 2026-11-28.

## 1. Why

The owner rated 20 review items of the trial-6 Import service low-level TDD (the gold set). The
owner could not rate one item from its note alone. Each note was written for a reader who knows
the document: it names `sink`, `report_attempt`, `CON-PRI-05` or `TaskGroup` with no
explanation, and it does not say what goes wrong, or for whom. The owner rated each item only
after these parts were added by hand:

- a short background: what the part is, and what it is for;
- the item in plain words;
- what the documents say now about the point, with exact quotes and their ids;
- what goes wrong if the item stays as it is, for whom, with an example.

A human stays in the loop to catch bad design (for example, the trial's "one import at a time"
decision). The owner can only catch it from items that a human can read.

## 2. What it does

At the end of a review run, after the review's output passes every check, one more session (the
"explain" session) writes these four parts for each finding. Code checks the quotes and stores
the parts on the item. The page shows them under the note.

Example, for the trial's item 1 ("The sink replaces the usage of a label with the latest value"):

- **Background:** The sink is an object that the mapper calls after each attempt. It adds
  up the token usage of all sessions and writes the total on the import's record.
- **In plain words:** The sink keeps only the latest usage of each session. That gives the
  right total only if each report holds the total of the session so far.
- **The documents say:** CD-PRI1-04: "stores the attempt count and the latest usage of its
  label". The documents do not say whether a report holds one turn or the session so far.
- **If it stays:** a coding agent can make each report hold one turn. Then the import's
  recorded cost is too low; for example 3 tokens where the session used 15. The draft is not
  affected.

## 3. Design

### 3.1 Where it runs

- In the review run's `submit`, **after `apply_review`** has stored the items, and after the
  rating pass. `apply_review` returns the thread ids in `new_items` order; the explain session
  then writes the `explanation` column of those threads with one store call. This is the pattern
  of `service.evidence.insert_evidence_checks`: if the session or the write fails, only the explanation is lost.
- After the rating pass, because the rater changes the gate (`new_blocking`) and must have the
  time first; and so the explanation sees the final rating and note. An attempt that
  `apply_review` refuses never calls the explain session.
- A second session of the same run, with the session verb `explain` (`kind="session"` in
  `actions/table.py`, a profile name only, like `rate`), its own inner time-out, and no effect on
  the review when it fails.

### 3.2 What it explains

Every finding that the owner must read, as a code rule: the rating pass's candidates (the
review's own findings after the quote rule, and the builder's `agent-call` items) plus the
builder's `owner` items, with `goals-fit` findings kept (unlike `_rated`). Not explained: code
findings (fix-landed, tool-limit, evidence) and a finding with `(quote not found)`. Builder
items have no `quote`; the input gives `quote: null`.

### 3.3 Its input

- The whole document: `render_markdown(declaration, title, stored)` with the full text, also for
  a narrow review (whose own prompt holds only a slice). The document is far below
  `prompt_chars`; only the items' `on` blocks are dropped by `fit` when the size rule needs it, as
  `_rate_items` does.
- For each item: `n`, class, note, `quote`, `quote_other`, and the block it is on.
- The `read_items` tool, with its own `ReadBudget(read_chars)` (the review's budget can be used
  up), so the session can read a block of the parent or of an ancestor by id.

### 3.4 Its output, and the rules

`{"items": [{"n": int, "background": str, "plain": str, "says": [{"id": str | null, "quote":
str}], "absent": str | null, "effect": str, "choices": [str]}]}`

- `background`: at most 3 sentences. Explain each name that the note uses and that a reader
  outside this document does not know, and what the part is for. Each explanation stands
  alone (MERIDIAN-106): it defines each special term of the note, also when another item
  defines it, because the owner can read any item first.
- `plain`: the item in 1 to 3 sentences.
- `says`: the exact words of the documents on the point, each with the id of its item (null for
  a narrative block). `absent`: what the documents do not say, when that is the point.
- `effect`: what goes wrong if the item stays as it is: for whom (the user, the operator, a
  test, the next component), and one example with values. The builder is a coding agent that
  follows the text.
- `choices`: the answers that the item offers the owner, each a full answer; an empty list
  for none (§3.5).
- All four in ASD-STE100 (the shared `ste.md` rules).
- Facts only: no rating, and no word that judges how much the item matters (a prompt rule,
  checked by the measure, not by code: "blocking" and "critical" are also technical words, as in
  "a blocking call").

Code checks: one entry for each `n`; no control character (also in a choice); each `says` quote is in the text of
the document or of an ancestor (`quoted` over the review's `sort_texts`). A quote is shown with
its `id` only when it is in that id's item; else it is shown with no id. A quote that is in no
text is dropped, and the entry gets "(a quote was dropped: not in the text)". A failed check of
another kind gets one repair turn. At most 2 turns.

### 3.5 What code stores and shows

- A new nullable column `explanation jsonb` on `thread` (migration 0023), with the four parts.
  Not a thread message: answer runs read the messages, and an agent's explanation must never
  read as the owner's answer.
- `ItemOut` gets `explanation` (the API and its generated types). The page shows it under the
  item's text, in four labelled parts; the `says` quotes as quotes with their ids.
- `usage["explain"]`: the number explained, the dropped quotes, the tokens and the state.
- **Choices (owner request, 2026-12-01).** The explain session also gives `choices` (the
  answers that the item offers: each option of a question, or a proposed call and its
  opposite). Code keeps them in the
  explanation, and drops an empty one, a repeated one, and one that only means "another
  answer" (for example "Use another form: the owner gives the values"): the page has
  "Other:" for that. One answer is a choice too: the owner takes it, or writes another one.
  The reply box of the item shows them as radio buttons. Code decides the form, not a model:
  check boxes are only for the list "The agent's calls" of a plan, whose choices are its
  calls (read from the text that code wrote, not from the explain session), with "Select
  all" and "Clear"; none is selected at the start. The last choice is always "Other:" with
  a text box, which is enabled only while "Other:" is selected (owner, 2026-12-01). Send
  posts the chosen texts as the owner's reply, one line each; on the list of calls, "Keep
  the selected calls" keeps the ticked calls (plan-clarifications §8). An item with no choices has the reply box as
  before. The choices are the model's reading of the item, and no code checks them
  against the note: the owner reads the note, and "Other" is always there.

### 3.6 Failure and time

As the rating pass (rating-pass §3.6): its own inner time-out (the smaller of 300 seconds and
the cap's time left less 30 seconds), no run with less than 60 seconds left, and a failure
leaves the items without an explanation and records `failed`. The review never fails because
of it.

### 3.7 The switch and the model

`[agents] explain_pass`, default `false` until the measure (§4) passes, then `true`.
`[agents.verbs] explain` names its profile; the measure says which model.

### 3.8 The questions of a revise run and a design round (MERIDIAN-101)

Trial 7: the review's findings had explanations, but no question did (30 on the TDD, 19 on the
low-level TDD, 21 on the FRD). They come from design rounds (`submit_round`) and revise and
answer runs (`submit_suggestions`), which ran no explain session.

- **Where:** in `run_revise`'s `submit`, after the store, as in §3.1. The same switch
  (`explain_pass`), the same session verb and the same failure rule (§3.6): a failure loses only
  the explanations, and the run stays `succeeded`.
- **What:** each item of the run's output with `kind` `question` and no `parent_item`, but not
  the list "The agent's calls". Findings of these runs, and items routed to the parent, are not
  explained (they are rare; record an issue if the owner needs them).
- **Which thread:** the store makes the thread ids, so code finds each question by its note
  among the threads that were not there before the store (the note as the store writes it:
  `op_anchor` puts an operation's name in front). The run lock holds until the store, so only
  this run raised those threads; the read follows at once.
- **Input:** the latest revision (a waiting suggestion is not applied yet, so a question's new
  Open Questions block is not in it; the note holds the question in full), the ancestors, and
  each item's `kind` (now also given for a review's items).
- **A question's parts:** `plain` says what the owner must choose and why the documents do not
  settle it; `effect` gives, for each option, what changes and for whom, with values. A rule of
  `explain.md`.
- **The page:** `usage["explain"]` is `running` before the store, so the page waits as for a
  review (`explain_pending`).

## 4. Measure

1. A script in `packages/meridian-core/evals/` (beside the other evals) runs the product's explain
   session on the owner's 20 rated gold-set items, on Sonnet and on Opus.
2. Script checks: every shown quote is in the text; no rating word in `plain` and `effect`
   (outside quotes); every sentence has 25 words or fewer (the STE limit for a description).
3. The owner reads the same 5 items (from items 21 to 40, which the owner has not seen with an
   explanation) from both models, and says for each whether the owner can rate it from the note
   and the explanation alone. Target: 5 of 5 for the chosen model. 5 items is a small sample;
   the owner's notes say what is still missing.
4. Cost and time for each review.

## 5. Known limits

- The findings of revise runs and design rounds, and items routed to a parent, are not
  explained (§3.8). Their questions are.
- The explanation is a model's text: it can be wrong where it is not a quote. Only the quotes
  are checked by code.
- The whole document in the prompt makes this session cost about as much as a review's first
  turn.
- The review's own session stays open while the rate and explain sessions run: `_Sessions.attempts`
  closes it only after `submit` returns, and the rating pass runs before `apply_review`, whose
  refusal still needs that session for the repair turn.
