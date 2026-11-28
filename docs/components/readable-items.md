# Readable review items (MERIDIAN-91)

Status: design, 2026-11-28.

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

- **Background:** The sink is a small object that the mapper calls after each attempt. It adds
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

- In the review run's `submit`, after `ChecksFailed` is not raised, and before the rating pass
  (rating-pass §3.1). The same pattern as the rating pass: a second session of the same run,
  with the session verb `explain` (added to `SESSION_VERBS`), its own inner time-out, and no
  effect on the review when it fails.
- Before the rating pass, so a later rater can read the explanation (rating-pass §6, to be
  measured; not in this design).

### 3.2 What it explains

The same items as the rating pass sends (rating-pass §3.2), and also the builder sort's `owner`
items and `goals-fit` findings: every finding that the owner must read. Not explained: code
findings (fix-landed, tool-limit, evidence) and a finding with `(quote not found)`.

### 3.3 Its input

- The whole document (its blocks in the review's text form), cut by the size rule like the
  review's own prompt.
- For each item: `n`, class, note, `quote`, `quote_other`, and the block it is on.
- The `read_items` tool, so the session can read a block of the parent or of an ancestor by id.

### 3.4 Its output, and the rules

`{"items": [{"n": int, "background": str, "plain": str, "says": [{"id": str | null, "quote":
str}], "absent": str | null, "effect": str}]}`

- `background`: at most 3 sentences. Explain each name that the note uses and that a reader
  outside this document does not know, and what the part is for.
- `plain`: the item in 1 to 3 sentences.
- `says`: the exact words of the documents on the point, each with the id of its item (null for
  a narrative block). `absent`: what the documents do not say, when that is the point.
- `effect`: what goes wrong if the item stays as it is: for whom (the user, the operator, a
  test, the next component), and one example with values. The builder is a coding agent that
  follows the text.
- All four in ASD-STE100 (the shared `ste.md` rules).
- Facts only: no rating, and no word that judges how much the item matters (blocking,
  advisory, minor, major, critical, important, severe, serious, small, harmless).

Code checks: one entry for each `n`; each `says` quote is in the text of the document or of an
ancestor (`quoted`, the review's quote rule); no control character; no word of the list above.
A quote that is not found is dropped and the entry gets "(a quote was dropped: not in the
text)". A failed check of another kind gets one repair turn. At most 2 turns.

### 3.5 What code stores and shows

- A new nullable column `explanation jsonb` on `thread` (migration 0023), with the four parts.
  Not a thread message: answer runs read the messages, and an agent's explanation must never
  read as the owner's answer.
- `ItemOut` gets `explanation` (the API and its generated types). The page shows it under the
  item's text, in four labelled parts; the `says` quotes as quotes with their ids.
- `usage["explain"]`: the number explained, the dropped quotes, the tokens and the state.

### 3.6 Failure and time

As the rating pass (rating-pass §3.6): its own inner time-out (the smaller of 300 seconds and
the cap's time left less 30 seconds), no run with less than 60 seconds left, and a failure
leaves the items without an explanation and records `failed`. The review never fails because
of it.

### 3.7 The switch and the model

`[agents] explain_pass`, default `false` until the measure (§4) passes, then `true`.
`[agents.verbs] explain` names its profile; the measure says which model.

## 4. Measure

1. Run the explain session (the product code, through a script like the rater's) on the owner's
   20 rated gold-set items, on Sonnet and on Opus.
2. Code: every quote found, no banned word, the STE checks of `ste.md`.
3. The owner reads the explanations of 5 items that the owner has not seen with an explanation
   (from items 21 to 40) and says, for each, whether the owner can rate it from the note and
   the explanation alone. Target: 5 of 5.
4. Cost and time for each review.

## 5. Known limits

- Items that revise runs raise are not explained. Record as an issue if the owner needs them.
- The explanation is a model's text: it can be wrong where it is not a quote. Only the quotes
  are checked by code.
- The whole document in the prompt makes this session cost about as much as a review's first
  turn.
