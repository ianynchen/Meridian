# The Review Prompt as a Table of Parts: Implementation Plan (MERIDIAN-214)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The first prompt of a review run comes from a list of parts, so a new part is one entry.

**Architecture:** In `assistants/review.py`, the nested function `first_prompt` of
`_ReviewRuns.run_review` loads a `_ReviewContext`, asks each class of `_REVIEW_PARTS` for its text,
and gives the texts to the size rule as today. The slice of a narrow re-check moves to its own
method. The form follows the answer side of the same file (`_ReviewTask`, `_REVIEW_TASKS`).

**Tech Stack:** Python 3.13, pytest (async), the fake engine of the tests (`FakeEngine`), Postgres
test database.

**Spec:** `docs/superpowers/specs/2026-12-17-authoring-split-design.md`, "Part 3" and "Proof" 4, 5.

## Global Constraints

- No change of a prompt text: each recorded prompt is the same character for character.
- No change of behaviour, of a route, a response, a message or the database.
- The order of the parts in the prompt is the order of today (the table in the spec, 1 to 8).
- The size rule (`_Sessions.fit_first`) gets all parts, as today.
- The query tests of MERIDIAN-128 pass with no change of a limit.
- Only `packages/meridian-core/src/meridian/application/assistants/review.py` changes in `src`.
- `mypy --strict` and `ruff` are clean on `src`. Do not run `ruff format .` at the repository root.
- Versions and the CHANGELOG: the controller sets them before the PR. Do not change them.

## Review Focus

1. A part that changes the review state: part 2 sets `review.markers`; the narrow re-check sets
   `review.landed` and narrows `review.groups`. After the change the answer tasks must see the same
   values. Task 2's recorded prompts and the present tests of the claims and of `landed` cover it.
2. A narrow re-check: the document shows only the slice, and `changed_part` is the list of changed
   items. Task 1 records a narrow prompt.
3. A review with no part at all (a PRD with no sources): the prompt ends with the base prompt.
   Task 1 records it.
4. A plan with builder (executor) questions: part 8 uses the executor text, not the builder text.
   Task 1 records it.
5. An exception in a part: it must fail the run as today (`_Sessions.attempts` handles it). No new
   `try` in the parts.

---

### Task 1: Record the prompts of today

**Files:**
- Create: `packages/meridian-core/tests/integration/test_review_prompt_parts.py`
- Create: `packages/meridian-core/tests/integration/golden/review_prompt/<case>.txt` (one per case)

**Interfaces:**
- Consumes: the helpers of the present tests, for example `FakeEngine` (`test_draft_runner`),
  `turn` and `saved_prd` (`test_revise_runner`), `review` (`test_review_runner`), `ratified_frd`
  (`test_store_parent_state`), `ratified_tdd` (`test_decisions_runner`), and the set-up of
  `test_plan_runner`, `test_low_level_design_runner`, `test_prompt_budget`. The first prompt of a
  review is `fake.sessions[0][3].prompts[0]` (see `test_review_decisions.review_prompt`).
- Produces: `first_review_prompt(...) -> str` and `stable(text: str) -> str` in the new test module;
  Task 2 uses them.

- [ ] **Step 1: Write `stable(text)`.** It replaces each UUID by `<id-N>`, where N is the order of
  its first occurrence, and each other value that changes between two runs (find them in step 3).
  Nothing else changes.

- [ ] **Step 2: Write one parametrized test `test_the_first_prompt_is_as_recorded[case]`.** For each
  case it builds the documents, runs a review with the fake engine, and compares
  `stable(prompt)` with the file `golden/review_prompt/<case>.txt`. With the environment variable
  `MERIDIAN_RECORD_PROMPTS=1` it writes the file and does not compare. A missing file fails the test
  when the variable is not set.

  The cases (each on the code of today, no change in `src`):

  | Case | Must contain |
  |---|---|
  | `prd` | no part: the prompt ends with the base prompt |
  | `frd` | the parent in the prompt |
  | `tdd` | part 3 (decisions), part 4 (web note; `web_lookups=True`) |
  | `tdd-sources` | part 1 (sources), part 2 (the evidence to read, and "Statements that need a cite") |
  | `tdd-builder` | part 8 with the builder text |
  | `tdd-groups` | part 7 ("Coherence groups") |
  | `low-level-tdd` | part 5 (the items of the parent) |
  | `plan` | part 6 (the routed items of the parent) |
  | `plan-executor` | part 8 with the executor text |
  | `tdd-narrow` | a second review after a fix: `changed_part` is a JSON list, not `full` |

  A second test `test_the_recorded_prompts_show_each_part` asserts, for each row, one short text of
  the named part in the golden file (for example `"Coherence groups ("` in `tdd-groups`). It proves
  that the records cover all eight parts and the narrow re-check. If one case cannot reach its part
  with the present helpers, build the state through the service as the present test of that part
  does; do not drop the case.

- [ ] **Step 3: Record, then run two times.** Run with `MERIDIAN_RECORD_PROMPTS=1`, then two times
  without it. Expected: both runs pass. A difference shows a value that `stable` must replace.

- [ ] **Step 4: Commit** the test and the golden files:
  `test: record the first prompt of a review for each document type (MERIDIAN-214)`.

### Task 2: The parts as a table

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/review.py` (`run_review`,
  about lines 1193 to 1455; new classes before `_ReviewRuns`)
- Modify: `packages/meridian-core/tests/integration/test_review_prompt_parts.py`
- Modify: `docs/ARCHITECTURE.md` (the section of the assistants: one paragraph on the table of parts)

**Interfaces:**
- Consumes: `first_review_prompt`, `stable` and the golden files of Task 1.
- Produces, all in `review.py`:
  - `@dataclass class _ReviewContext`: what the parts read. Fields: `runner: _ReviewRuns`,
    `review: _Review`, `view: DocumentView`, `stored: StoredContent`, `graph` (the item graph),
    `web` (the web session or None), `plan_parent: str | None`. It holds no value that `_Review`
    already holds (`sources`, `groups`, `gaps`, `asked`, `markers`, `verified` stay on `_Review`).
  - `class _ReviewPart` with `def __init__(self, context: _ReviewContext)` and
    `async def text(self) -> str | None` (None: the part is not in this prompt). The text has no
    leading `"\n\n"`: `first_prompt` adds it.
  - Eight subclasses, in this order in `_REVIEW_PARTS: tuple[type[_ReviewPart], ...]`:
    `_SourcesPart`, `_EvidencePart`, `_DecisionsPart`, `_WebNotePart`, `_ParentItemsPart`,
    `_RoutedItemsPart`, `_GroupsPart`, `_QuestionsPart`.
  - `_EvidencePart` gives up to two texts today (the evidence to read; the statements that need a
    cite). It returns them joined by `"\n\n"`, which gives the same prompt.
  - `async def _narrow(self, review, since, stored, ancestors, graph) -> tuple[frozenset[str], str]`
    on `_ReviewRuns`: the slice of a narrow re-check (`full`) and `changed_part`; it sets
    `review.landed` and narrows `review.groups` as today.

- [ ] **Step 1: Write the failing test `test_a_new_part_is_one_entry`.**

  ```python
  async def test_a_new_part_is_one_entry(service, monkeypatch):
      class _Extra(review_module._ReviewPart):
          async def text(self) -> str | None:
              return "An extra part of the test."

      monkeypatch.setattr(
          review_module, "_REVIEW_PARTS", (*review_module._REVIEW_PARTS, _Extra)
      )
      prompt = await first_review_prompt(service, "prd")
      assert prompt.endswith("\n\nAn extra part of the test.")
  ```

  Add `test_the_parts_are_in_the_order_of_the_prompt`: the names of `_REVIEW_PARTS` are exactly the
  eight names above, in that order.

- [ ] **Step 2: Run them.** Expected: FAIL (`_ReviewPart` does not exist).

- [ ] **Step 3: Move the code.** Each `if` block of the `tail` in `first_prompt` becomes the `text`
  of its part, with the same condition and the same text. The narrow re-check block becomes
  `_narrow`. `first_prompt` then: loads the view and the context, calls `_narrow` when `since` is
  set, builds `tail = ["\n\n" + t for part in _REVIEW_PARTS if (t := await part(context).text())]`,
  and calls `fit_first` and `review_prompt` as today. Read `_REVIEW_PARTS` at call time (the test
  replaces it).

- [ ] **Step 4: Run the tests.** In the foreground, one pytest process at a time:
  `tests/integration/test_review_prompt_parts.py` (expected: all pass, the golden files not
  changed: `git status` shows no change under `golden/`), then every test file that names
  `run_review`, `start_review` or `review_prompt` in `tests/integration` and `tests/unit`, then
  `tests/architecture`. Then `mypy` and `ruff check` on the package.

- [ ] **Step 5: Commit:** `refactor: the review prompt comes from a table of parts (MERIDIAN-214)`.
