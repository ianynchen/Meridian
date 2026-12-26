# The appraisal (MERIDIAN-256)

Status: built, 2026-12-25; on by default. The one-time check against joint answers (§8) is not done
yet, so the page says "Not verified yet".
Spec: `docs/superpowers/specs/2026-12-25-appraisal-design.md`.

## 1. What it is for

An agent looks back at each review and each draft. It says which items were useful, which were not and
why, and what the review missed. The results show how good the prompts are. They change no document, no
item and no gate.

Example: a PRD review asks "What happens to a goal with no metric?", but the PRD says that a missing
metric is asked. The result is: a decision is needed, in the FRD, `wrong-document`.

## 2. The parts

| Part | Job |
|---|---|
| `application/assistants/appraisal_groups.py`: `Selection`, `Group` | Selects the items with no result yet, and puts them in groups on one text |
| `application/assistants/appraisal.py`: `Appraiser` | One session for each group, the checks of the answer, one repair turn, and the save |
| `application/assistants/review_score.py` | The metric of the score of each judged full review |
| `prompts/appraise-system.md`, `appraise-missed-system.md`, `appraise.md`, `appraise-repair.md` | The questions |
| `RunCoordinator` | The starts and the stop (`run-coordinator.md` §1 and §2) |
| Declaration v31: `owns` and `next_writer` of each document type | What the type decides, and who writes next. Only the appraisal reads them |
| `application/review_quality.py`: `ReviewQuality` | The counts, and the owner's corrections |
| `GET /review-quality`, `PUT /review-quality/{appraisal_id}/correction`, the page "Review quality" | The result for the owner |

## 3. When it runs

There are three starts: the next review of the document, Ratify, and a start of Meridian (the ratified
documents that have items left). It works in the background and takes no run lock, so no step waits for
it. A failure is logged and changes nothing for the document: its items have no result, and the next
appraisal takes them.

## 4. What it judges

**Each item that an agent raised** (view `raised`). The answers are:

| Field | Values |
|---|---|
| `need` | `decision`, `correction`, `nothing`, `not-decided` |
| `document` | The highest document where the decision is missing or the text is wrong |
| `form` | `good`, or the first fault: `wrong-document`, `question-for-a-correction`, `wrong-person`, `no-options` |

**The review as a whole**: at most three decisions that the review did not ask for (`not-asked`), and at
most three texts that belong in a later document (`later-text`).

**A problem that somebody else found** (view `missed`): a comment of a person, an item that a later
document raises on this one, or a question of a coding run. The answer is `missed`, `came-later` or
`nothing` (no problem of this document, or a problem that was already raised on it). It counts against
the last full review that ended before the item.

One review run is one round. The items of drafting and other steps are not in a round; the page shows
them in the row "Drafting". The agent gets the text and the ratified parents as they were at that time,
without the Research section and the evidence markers.

**The earlier items.** A review is told not to raise again what is settled or already asked. So the agent
also gets the items that were raised on the same document before the review started. For a `missed`
item, these are the items up to the time of that item. Each one has its class, block, note, state and
reason. Three rules use them: a point in this list was asked, so it is not `not-asked`; an item that
repeats a settled one with no new fact needs `nothing`; a decided decision can be questioned one time
only. When the prompt is too long, the oldest earlier items go first, then the parents. The document and
the items of the round always stay.

**A narrow review** read only the changed blocks. Its items are judged, but the review as a whole is not:
it gets its row `round`, and no `not-asked` and no `later-text`. A review with no stored scope counts as
narrow here.

It does not judge:

- as raised, an item with no agent session: code wrote it, or a person, or it is older than migration
  0055 (a comment of a person can be judged as missed);
- a confirmation, and the list of the agent's own calls (a list to accept, not a question);
- a review that failed, or whose sessions have no declaration version (an old one);
- the severity, and the findings of code reviews.

## 5. The table

`appraisal` (migration 0055) has one row for each item and view, one row `round` for each judged review,
and one row for each entry of the two lists (only of a full review). A row has the answers, the reason, the quote, `sure`, and
the session of the appraiser. The rows of one group are written in one transaction. An item has one
result for each view: when two appraisals judge the same item, the first result stays.

`thread.session_id` is the agent session that wrote the item. `agent_session` has the prompts, the model
and the declaration version of that session, so the page can count by prompt. The review prompt has four
files: the page groups by the hashes of all of them, and shows the highest version among them.

The owner's correction is in the same row (`corrected`, `corrected_by`, `corrected_at`). It counts in
place of the agent's answer, which stays.

## 6. The page

"Review quality" shows, for one document type: the counts for Drafting and for each review number, the
counts by prompt (a percentage only from 20 items), the most frequent fault, the decisions that were not
asked, the text for a later document, the results where the agent is not sure, and all results. "Right"
and "Change" save the owner's answer. Nothing asks the owner to do this.

## 7. Settings

- `[agents] appraisal = false` turns it off; the Settings page has the same switch. The page keeps the
  results that exist.
- `[agents.verbs] appraise = "<profile>"` sets its profile. Give it another model than `review`: a model
  can favour its own work.

See `docs/RUNBOOK.md`, "Appraisal".

## 8. The check against joint answers

`packages/meridian-core/evals/appraisal_eval.py` chooses 25 findings that nobody has judged and writes a
sheet for the owner, with one file for each finding that has the whole document and its parents. After the owner and Claude agree on each answer, it gives the findings to the same
`Appraiser`. The check passes when need and document are both as agreed for 21 of the 25. Then
`VERIFIED` in `review_quality.py` becomes true, and the page no longer says "Not verified yet".

The check gives each finding alone, with the scope of its review and the items that were raised before
that review. In use, the agent sees all items of a review together.

## 9. Known limits

- The count of misses is late and too low: most misses show only when a later document is written.
- A miss counts only against a full review whose sessions have a declaration version. An item after an
  older full review gets no `missed` result.
- A finding of the review of all plans gets a `missed` result on the document that holds it, but no
  `raised` result for the integration plan: the parents of that plan do not hold the text of the finding.
- The state and the reason of an earlier item are those of the time of the appraisal, not of the start of
  the review: Meridian does not store when a state changed.
- In a prompt that is too long, the earlier items go first. For a very large document (some low-level TDDs) none
  can be left, and then a point that was asked before can show as "Not asked".
- The earlier items are those on the document itself. When an FRD review raises an item on the PRD, its
  `raised` result does not see what was raised on the PRD before; its `missed` result on the PRD does.
- Low probability: an appraisal that waits for another one of the same document can judge the next review
  before its answers are there. The first one must then last longer than that whole review.
- Low probability: a stop of Meridian has no time limit for the end of the appraisals. A database that
  does not answer can hold the stop.
- Low probability: the time of an item is from the application or from the database. When the two clocks
  differ, an item at the edge of a review can be in the wrong round.
