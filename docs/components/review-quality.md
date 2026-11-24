# Review and drafting quality

Status: spec, 2026-11-23. One design review done; owner rulings recorded in §8.
§1 and §2 are built (slice 2). §4 is replaced by `review-fitness.md`, and the declaration
changes of §3 (AC guidance, lane line, classes) move there (slice 3b; `weak` replaces
`untestable`). The prompt rules of §3 are slice 3a.

## Why

The FRD drive of 2026-11-23 (FRD a7ec1152, 3 review rounds) ratified a usable FRD with
four kinds of defect that no step caught:

| Defect | Example | Cause in the code |
|---|---|---|
| Stale reference | Prose said "F2-N1" after Meridian assigned the real ids | `_rewrite_refs` rewrites labels only in `ref` fields. No check looks at ids in text (FR-1.3a forbade it). |
| Gaps | No file-size or page limit, no cancel, no language rule | `review-system.md` asks for problems "in the text". No step walks the user's path. |
| Heavy to verify | AC-PRI-008.2: 85% correct placement over 20 PRDs | The FRD copied a PRD goal metric as an AC. Nothing says what an AC must cost to check. |
| Bloat | The 85% target in two places; design detail of the nearest-section rule | The finding classes are only `ambiguous`, `conflict`, `missing`. The review is not told to check the lane. |

Also, the review prompt has two roles. `format_instructions` starts with "You are writing a
…" and ends with "Raise a review item for each choice you made". Then `review-system.md`
says "You review".

## Goal

Drafts that need fewer review rounds, and reviews that find these four kinds of defect.
The eval in §6 measures this. Opinion does not.

## 1. Ids in text (code, deterministic)

**FR-1.3a amendment** (owner ruling): "A whole-word token that matches an id pattern of the
declaration, or the label form `NEW-<n>`, is reference data. Checks may read such tokens in
any text. They never read other wording." Add a note to OQ-dm-2 that it still holds for
file paths.

- Labels have one form, `NEW-<n>`, unique across the whole change list (not per section).
  The instruction "a short label of your own, such as G1" changes to match.
- Meridian rewrites each `NEW-<n>` that the change list declares to its id in every place:
  `ref` fields, `text` fields and prose.
- A check reads only the text that the change list writes (never saved text). It fails the
  change list with `ref-unresolved` for a `NEW-<n>` token left after the rewrite, or for an
  id-pattern token that names no item of this document, the change or its ancestors. It fails
  with `id-duplicate` for a label declared in two sections and used in text. The repair retry
  then fixes it, as for other `ChecksFailed` findings.

Example: a suggestion adds a requirement with label `NEW-3` and AC text "see NEW-3".
Meridian writes "see REQ-PRI-020". If the text says "see NEW-7", or "see REQ-PRI-099", and
no such item exists, the check fails.

## 2. One role per prompt (owner ruling: minimal fix)

- The opening "You are writing a …" and the rule "Raise a review item for each choice you
  made …" move out of `format_instructions` into `prd-draft-system.md` and
  `extract-system.md`.
- The anchor rule (how to name a section, an item id, a label or `#n`) stays in
  `format_instructions`, because the review needs it too.
- The review gets the opening "You are reviewing a …".
- Revise is not changed. Its rule "Raise no review item about text that your suggestions
  add or change" stays.

## 3. Drafting rules (declaration v11 and `details.md`)

**Acceptance criteria.** New guidance in the declaration: "Each one is checked on one input,
or a small fixed set, by an automated test or by one person in a few minutes."

**PRD metrics.** New rule in `details.md`:
- "Do not restate a PRD goal metric or a PRD NFR as an acceptance criterion. Name it by its
  id."
- "When the product cannot measure that metric yet, write a requirement that it records
  the data." Example in the prompt: "The product records each swap that a manager approves
  late." (For the PRD-import FRD, the fix is to record each block that the operator moves to
  another section; the prompt does not use it, because the eval fixture tests it.) The 85%
  target then comes from real use,
  with no audit.

**Scenario walk.** New step in `details.md`: "Walk the path of a real user of this feature,
step by step. At each step, consider what the input can be (its size, empty, wrong type),
an interruption (cancel, failure part way), and a repeat or a second run at the same time.
Consider only what a real user of this product can do. For each case that the document does
not cover, write a requirement, or ask the owner when it is the owner's choice."

The Ask-or-decide rules in `revise-system.md` stay. A file-size limit changes what a user
can do, so the agent asks it. It does not invent it.

**Lane.** Add to the FRD `does_not_belong`: "rules for how the product computes a result
(algorithms, ranking, matching) (that belongs in the TDD)".

**Finding classes** (superseded: see `review-fitness.md` §1). v11 was to add `untestable`, `redundant` and `out-of-lane` to
`finding_classes`, for all document types.

## 4. Review checklist (replaced by `review-fitness.md`)

The review stays one session. `review-system.md` gets four checks in place of the one line
"Raise a finding for each problem in the text":

| Check | Job | Classes |
|---|---|---|
| Consistency | The text against itself and against the parent | ambiguous, conflict |
| Scenario walk | The walk of §3, on the document as written. Find what a real user reaches that the text does not cover. | missing |
| Testability | For each item with a `shape` field, write the test method in one line. Raise a finding when no cheap test exists, and propose a recorded measure. | untestable |
| Lane | Duplicates, restated parent text, content that `does_not_belong` | redundant, out-of-lane |

- A `missing` or `untestable` finding states the scenario and how probable it is.
  Low probability: rating `advisory`.
- The check text names no document type and no section (the rule of `instructions.py`).
- Replies, answered items, verdicts and parent changes do not change.

Parallel sessions (one per check, possibly on another backend) are a later step. We build
them only if the eval shows that one session misses defects. The design review listed what
they need: one session id per check, repair per check, profile fallback from
`review.<check>` to `review`, and no duplicate `missing` findings.

## 5. Out of scope

- Automatic fixes from findings. The owner still decides each item.
- More checks (security, accessibility). Add them later when the eval shows a need.
- Changes to the PRD draft content rules. The PRD flow was not part of the drive.

## 6. Eval (first, before the changes)

- **Review eval.** A new FRD fixture in `review_eval.py`, built from the ratified FRD
  a7ec1152. It has planted defects:
  - a missing file-size limit;
  - a PRD metric as an AC;
  - a target in two places;
  - a design detail;
  - a conflict between a requirement and its AC.

  It also has a clean variant, to count noise. The stale reference goes to a unit test of
  §1, not to the eval.
- **Draft eval** (owner ruling). `draft_eval.py` gets an extract step and a `details` step,
  so that it drafts an FRD from a fixed PRD. A judge counts:
  - the ACs that restate a PRD goal metric;
  - the ACs that one person cannot check in minutes;
  - the scenario cases (size, cancel, concurrency) covered or asked.
- First run today's code to get the baseline, then run each slice. Acceptance:
  - more planted defects found than the baseline;
  - the noise on the clean FRD is not more than twice the baseline;
  - fewer metric-restating ACs in the draft eval.

  Evals stay out of CI.

## 7. Slices

1. The eval fixtures and the baseline.
2. §1 the ids in text (with the FR-1.3a amendment), and §2 one role per prompt.
3. Replaced: see `review-fitness.md` §6 (slices 3a, 3b, 3c).

Each slice is one PR to `main`, with the eval result in the PR body.

## 8. Owner rulings (2026-11-23)

1. FR-1.3a is amended as in §1.
2. The checks run in one review session first; parallel sessions only when the eval needs them.
3. The role fix is the minimal one in §2.
4. The new finding classes go into v11 for all types, and `draft_eval.py` gets an FRD step.
