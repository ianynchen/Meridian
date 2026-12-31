# Surprising examples before an FRD is approved (MERIDIAN-295)

Status: built, 2026-12-31. The design and its reasons are in
`docs/superpowers/specs/2026-12-31-surprising-examples-design.md`. How to use it is in `docs/RUNBOOK.md`, "Surprising examples".

An FRD can be clear and still give a result that the owner does not want. Example: "The system charges a fee for each calendar
day that a book is late." A book that comes back one minute after midnight costs a full day. The review of an FRD shows at most
five such cases, and the owner answers each one before the approval.

## Parts

| Part | Its one task |
|---|---|
| `application/assistants/examples.py` | The requirements to examine, the `examples` session, the checks of its output, the items |
| `application/authoring/examples.py` | Pure rules: the parts of an example, the criterion of "Correct", "out of date", the set to examine |
| `application/authoring/example_metrics.py` | The metric `meridian.examples` and its log line |
| `application/assistants/review.py` | `_ExamplesTask`, before the rating pass; `review_scope` and `new_blocking` leave examples out |
| `application/authoring/service.py` | `confirm_example`, `example_current`, the closes of the other answers, the store with the review |
| Prompts `examples-system.md`, `examples.md`, `examples-repair.md` | The session |
| Web `ExampleItem.tsx` | The block with the three answers, in "Waiting on you" and in the Items list |

## The session

- It runs in a review of an FRD with `[agents] examples_pass` on, after the checks of the review's output, when a requirement is in
  the set. It has at most 300 seconds, and it leaves time for the rating pass.
- The set: with no base (no review with a good session, no ratification), each requirement. With a base, each one whose own text
  changed since it, and each one whose example was withdrawn since then. The base is the later of two revisions: that of the newest
  review whose session succeeded, and that of the last ratification. Example: an FRD that was ratified before the first session gets
  examples only for the requirements that changed after that. An answered requirement stays out. So does one with an open example
  that is still current. A changed criterion does not put a requirement in the set.
- It gets the FRD, its parents in outline (`read_items` gives an entry in full), the set, the items of this review, and each earlier
  example with its state and reason. Its verb is `examples`, of the agent type `reviewer`.
- Code checks each example: the requirement is in the set, the quote is in the FRD or a parent, no part is empty, the criterion of
  "Correct" passes the save checks, at most five, at most one for a requirement. A failure gives one repair turn. An example that
  still fails is dropped alone.
- A failed session does not fail the review. It withdraws nothing, so the next review examines the same set.
- `usage["examples"]` of the review run: `requirements` (the number examined), `examples`, `dropped`, `tokens`, `state` (`ok` or
  `failed`) and `reason`. A review that opens no session has no such key.

## The item

A review item on its requirement: kind `question`, class `example`, rating `blocking`. Its parts are in `thread.example`
(migration 0061): `requirement`, `quote`, `given`, `when`, `then`, `why`, `proposal`, and `read`, the hashes of the requirement and
its criteria. The rating pass, the explain session and the appraisal leave it out. A review cannot close it as answered, and the
owner cannot defer it.

## The answers

| Answer | What code does |
|---|---|
| Correct | One save: the behavioural criterion with the next id, and the example `accepted`, "Confirmed: added as AC-..." |
| Change it | A reply, then the answer run. Each suggestion adds or changes a criterion of the requirement, or removes the requirement. Accept closes the example `answered` |
| Not useful | The example is `rejected` with the reason. No save, no review request |

"Correct" is refused while a suggestion of an answer run on the example waits: "Accept or reject the waiting suggestion for this
example first." Else the FRD could get two opposite criteria. The store checks this under the document lock, with the check that the
example is open, so no answer run can store a suggestion between the check and the save.

An example is **out of date** when the requirement or one of its criteria changed after it was made, or its quote is gone. Then
"Correct" and "Change it" are refused. The next review with the switch on and a good session withdraws it and examines its
requirement again. With the switch off, a review only withdraws it. After a failed session it stays open. A save that edits the
requirement by hand withdraws it at once.

## Known limits

- A requirement with two surprising cases shows only the better one.
- An answered requirement gets no new example, also when its text changes a lot.
- One agent judges what is surprising. No second one filters; the measure shows if that is needed.
- The check of "Change it" looks for a criterion, not for the case of the example in it. A suggestion that removes the requirement
  and adds a new one passes without a criterion.
- With the switch off, a review withdraws an out-of-date example. When the FRD did not change after the base (only the PRD changed),
  its requirement is not examined after the switch is on again.
