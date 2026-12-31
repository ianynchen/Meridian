# Surprising Examples: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Before the owner approves an FRD, a separate agent shows at most five concrete cases where clear text gives a surprising result, and the owner must answer each one.

**Architecture:** One new task of the review run opens a side session (`examples`), as the completeness pass does. Its output becomes blocking question items of the class `example`, with their parts in a new column. Pure rules (which requirements, out of date, the criterion of "Correct") are in one module of `authoring`; the service has three small changes that call it; the page has one new component.

**Tech Stack:** Python 3, pytest, PostgreSQL (`_test` database), yoyo migrations, FastAPI, Next.js, Meridian prompt files, OpenTelemetry.

**Spec:** `docs/superpowers/specs/2026-12-31-surprising-examples-design.md`

`APP` = `packages/meridian-core/src/meridian/application`. `T` = `packages/meridian-core/tests`.

## Global Constraints

- Test first: see each new test fail for the right reason before the code.
- One responsibility per file. `authoring/examples.py` is pure: no store, no agent. `authoring` never imports `assistants`.
- Only an FRD (`doc_type.id == "frd"`). Any other type, or the switch off: no session, no new usage key.
- Item: kind `question`, class `example`, rating `blocking`. The class name has one home: `EXAMPLE_CLASS: Final = "example"` in `authoring/examples.py`.
- At most 5 examples in a review, at most 1 for a requirement. Session time: 300 seconds, and it leaves `_RATE_LEAST` for the rating pass.
- A failed session never fails the review.
- `RunnerSettings.examples_pass` is `False` in the core (as the other passes); the configuration `[agents] examples_pass` is **`true`** by default.
- Metric `meridian.examples`, label `meridian.result`: exactly `raised`, `correct`, `changed`, `not_useful`, `withdrawn`. No text, id or path in a metric or its log line.
- Prompt files: header `description`, `version`, `updated: 2026-12-31`, `hash` = first 12 characters of the sha256 of the body without trailing newlines.
- English in prompts, docs, pages and messages is ASD-STE100. Web work goes through impeccable.
- Versions: Core 0.43.0, API 0.22.0, CLI 0.19.0, web 0.30.0; with `uv.lock`, `openapi.json` and `api.d.ts`.
- Only `_test` databases. Read and list nothing under `~/.config`. Run no command that deletes files. Start each test run through the given `run.sh`.

## Review Focus

- The owner accepts the fix of another finding, and it adds a criterion to the requirement of an open example: "Correct" is refused, and nothing is written. (Task 2)
- The owner presses "Correct" two times fast: one criterion, and the second press gets "not open". (Task 2)
- The session fails while a stale example is open: the stale example stays open, so approval still waits, and the next review tries again. (Task 4)
- A PRD change sends an old, ratified FRD to a review: no example on a requirement that did not change. (Task 4)
- The owner writes "it depends on the branch" in "Other": the run gives a finding and no suggestion, the example stays open, and the page still has the three answers. (Tasks 5, 6)

---

### Task 1: The column, the item and the pure rules

**Files:** create `packages/meridian-core/src/meridian/adapters/store/migrations/0061-examples.py`, `APP/authoring/examples.py`; modify `APP/ports.py` (`NewThread`, `ThreadRow`), `adapters/store/store.py` (`_THREAD`, `_insert_thread`). Tests: create `T/unit/test_examples.py`; extend the store tests for threads and the migration tests.

**Interfaces, produces:**

```python
# migration 0061: ALTER TABLE thread ADD COLUMN example jsonb   (rollback: DROP COLUMN)
# ports.py: NewThread.example: Json = None ; ThreadRow.example: Json | None = None

# authoring/examples.py
EXAMPLE_CLASS: Final = "example"

@dataclass(frozen=True)
class Example:
    """The parts of an example, as the column `example` holds them."""
    requirement: str      # REQ-LIB-007
    quote: str
    given: str
    when: str
    then: str
    why: str
    proposal: str
    read: dict[str, str]  # block id -> hash: the requirement's block and each criterion of it

    def as_json(self) -> dict[str, object]: ...
    @classmethod
    def of(cls, thread: ThreadRow) -> "Example | None": ...   # None: the thread is no example

def read_of(stored: StoredContent, requirement: str, rules: Normalization) -> dict[str, str]
def is_current(example: Example, stored: StoredContent, texts: Sequence[str], rules: Normalization) -> bool
def criterion_change(example: Example) -> dict[str, object]
def note_of(example: Example) -> str
def to_examine(stored: StoredContent, changed: Collection[str] | None,
               examples: Sequence[tuple[Example, str]], stale: Collection[str]) -> list[str]
```

- `read_of` uses `block_hashes`. `is_current`: `read_of(now) == example.read` **and** the quote is in `texts` (`quoted`; `texts` = the FRD and its ancestors). So a new, changed or removed criterion makes it out of date.
- `criterion_change`: one `insert` in `acceptance-criteria` with `label` `NEW-1`, `requirement`, and a `behavioural` criterion, in the form that `to_change_ops` takes.
- `note_of`: the text of the item: the quote, the three parts and the reason, each on its line. It is what an answer run and "Waiting on you" read.
- `to_examine`: requirement ids in document order. `changed` = the changed block ids (None: every requirement). `examples` = each example with its thread state. In the set: a requirement whose own block is in `changed`, or in `stale`. Out of it: one with an example in the state `accepted`, `answered` or `rejected`, and one with an open example that is not in `stale`.

**Tests, the assertions:**

- [ ] A thread stored with `example` reads back equal; one without reads None. Migration up and down.
- [ ] `test_a_new_criterion_makes_the_example_out_of_date`, `test_a_removed_quote_...`, `test_a_change_of_another_requirement_does_not`.
- [ ] `criterion_change` through `to_change_ops` and `apply_changes` gives `AC-LIB-007.3` when `.1` and `.2` exist, with the exact three parts.
- [ ] `to_examine`: first time all; a changed statement in; a changed criterion block alone not in; each answered state out, also when changed; `withdrawn` in when changed; stale in; open and current out.
- [ ] Steps: failing tests → run → code → run → commit `feat: the item and the rules of a surprising example (MERIDIAN-295)`.

### Task 2: The owner's answers

**Files:** modify `APP/authoring/service.py` (`accept_item`, `reject_item`, `_settle`, `_accept`, `_save_closes`, `_answered_closes`, `can_defer`), create `APP/authoring/example_metrics.py`. Tests: create `T/integration/test_example_answers.py`, `T/unit/test_example_metrics.py`.

**Interfaces, consumes:** Task 1. **Produces:** `example_counted(result: Literal["raised", "correct", "changed", "not_useful", "withdrawn"], n: int = 1) -> None` (as `earlier_metrics.py`: the API of OpenTelemetry only, one log line, never raises); `AuthoringService.confirm_example(thread_id: UUID, actor: Actor) -> RevisionRow`.

- `accept_item` of an open example calls `confirm_example`. It checks `is_current`, applies `criterion_change` to the latest revision, runs `new_failures` as `_accept` does, and stores with **one** `save_revision` call: the revision (saved by the owner, the new block authored by the agent, a `save` review request) and `ThreadClose(id, "accepted", "Confirmed: added as AC-LIB-007.3", revision_id)`.
- `save_revision` skips a thread that was settled meanwhile. For this call that would write a second criterion, so the close must be required: the double press writes nothing. Do this in the store's transaction, with a parameter that names the thread that must be open.
- Out of date: `ValueError("The text changed after this example. Press Review.")`, for accept and for a start of an answer run.
- `reject_item`: state `rejected`, the reason, **no** review request. `can_defer` is false for the class; `defer_item` refuses.
- `_accept` of a suggestion whose run has `item_id` = an open example: the same transaction closes it `answered`, reason `Changed in revision N`.
- `_save_closes`: an edit by hand of the anchored block closes an open example as `withdrawn`, reason `edited in revision N`.
- `_answered_closes`: an `answered` entry for an example is refused with `only the owner answers an example`.
- Each closed example counts its result after the store.

**Tests, the assertions:**

- [ ] Ratify is refused while an example is open (`1 blocking item open`), and not for it after each of the three answers.
- [ ] Correct: the criterion is there with the next id, the state and the reason are exact, one open review request `save`.
- [ ] Two `accept_item` at the same time (`asyncio.gather`): one criterion, one error.
- [ ] A save that the checks refuse: no revision, the example is open.
- [ ] Out of date: refused; no revision; `reject_item` still works.
- [ ] Not useful: no new review request. Defer: refused.
- [ ] A suggestion accepted: `answered`; rejected: open. A suggestion of another item's run: the example does not close.
- [ ] Edit by hand: `withdrawn`. The review's `answered`: a finding, and nothing stored.
- [ ] Each metric result one time, with no text in the log line.
- [ ] Commit `feat: the owner's answers to an example (MERIDIAN-295)`.

### Task 3: The session

**Files:** create `APP/assistants/examples.py`, prompts `examples-system.md`, `examples.md`, `examples-repair.md`; modify `prompts/__init__.py`, `docmodel/schema.py` (`examples_schema()`), `actions/table.py` (`Action(name="examples", agent_type="reviewer", kind="session")`), `passes.py` (only the `_Verb` and one public door to `_side_session` when the module cannot use what is there). Tests: create `T/unit/test_examples_prompt.py`, `T/integration/test_examples_session.py`; the tests that list all prompts and verbs.

**Interfaces, produces:**

```python
# output of the session: {"examples": [{requirement, quote, given, when, then, why, proposal}]}, all strings
async def find_examples(
    passes: _Passes, run: RunRow, stored: StoredContent, ancestors: Mapping[str, StoredContent],
    requirements: Sequence[str], items: Sequence[Mapping[str, object]],
    earlier: Sequence[tuple[Example, str]], deadline: float | None,
) -> tuple[list[Example], dict[str, object]]
```

- The second value is `usage["examples"]`: `{"requirements": n, "examples": n, "dropped": [{"n", "problems"}], "tokens", "state": "ok" | "failed", "reason"}`. It never raises.
- The checks, one line each: the requirement is one of `requirements`; the quote is in the FRD or an ancestor; no blank text and no control character; not two for a requirement; not more than 5; the change of `criterion_change` passes `to_change_ops` and `new_failures`. One repair turn; then each example that fails is dropped alone, and of more than 5 the first 5 stay.
- `examples-system.md` has the four conditions of the spec, part 2, "None is a good answer", and the library example (due on Monday, returned on Tuesday at 00:01). `then` says the result that the **text** gives, never the better one. `proposal` is a full answer that the owner can send with no other word.
- `earlier` goes in with its state, and the prompt says not to repeat one.

**Tests, the assertions:**

- [ ] A good output gives the examples with `read` filled. Each check above: one bad example → the repair prompt has its line → a good second turn is used.
- [ ] Still bad after the repair: dropped alone, the others stay, `dropped` says why.
- [ ] Time-out, an engine error, no structured output: `([], state "failed" with the reason)`.
- [ ] The first prompt has the document, the ids, the items of the review and the earlier examples.
- [ ] Commit `feat: the session that finds surprising examples (MERIDIAN-295)`.

### Task 4: The review run

**Files:** modify `APP/assistants/review.py` (`_ExamplesTask` before `_RatingTask`, `_Turn`, `review_scope`, `_note_usage`), `authoring/service.py` (`apply_review`: the parameters `examples: Mapping[int, Example]`, offset → example, and `withdraw: Collection[UUID]`), `assistants/settings.py` (`examples_pass: bool = False`), `appraisal_groups.py` (leaves the class out), `improvement/replay.py` (`examples_pass=False`), `prompts/review-system.md` (one rule). Tests: create `T/integration/test_review_examples.py`; extend `T/integration/test_narrow_review.py`, `test_improvement_replay.py`, the appraisal tests.

- `_ExamplesTask.on()`: the type is `frd`. The base revision for `to_examine`: that of the newest succeeded review with `usage["examples"]["state"] == "ok"`; with none, the revision of the last ratification; with none, None. `changed` = `changed_since(document, base)`.
- Switch off, or an empty set: no session and no usage key. Stale open examples are then withdrawn too.
- The session ran and was `ok`: the examples go in with `turn.add`, not rated and not explained; the stale ones are withdrawn. The session **failed**: nothing is withdrawn.
- A withdrawal is a `ThreadClose(id, "withdrawn", "The text changed after this example", revision)` in the transaction of the review.
- A repeated attempt of the same run uses the result of the first session, as `review.complete` does.
- `review_scope` and `new_blocking` leave out the class. The text "Narrow re-check: N blocking" too.
- `review-system.md`: an item of the class `example` is a question for the owner; do not reply on it and do not close it; what the owner answered is given input. New version.
- After the store: `example_counted("raised", n)` and `("withdrawn", n)`.

**Tests, the assertions (scripted engine, the real store):**

- [ ] The first review of an FRD: the items with kind, class, rating, block and `example`; Ratify refuses.
- [ ] Five times Correct, then Review: scope `narrow`, no session opened with the verb `examples`.
- [ ] A changed statement: only that requirement in the prompt. A changed criterion: no session.
- [ ] Ratified before, then a PRD change: no session; with one changed statement: that one only.
- [ ] A stale example: withdrawn, and its requirement examined again. The same with a failed session: still open, and the next review has the same set.
- [ ] A failed session: the review is `succeeded`, its other items are stored, `usage["examples"]["reason"]` is there.
- [ ] PRD and TDD reviews, and the switch off: no session. The rating, explain and appraisal sessions never see an example.
- [ ] Commit `feat: a review of an FRD shows surprising examples (MERIDIAN-295)`.

### Task 5: "Change it"

**Files:** modify `APP/assistants/revise.py` (the check of an answer run), `runner.py` (`start_answer`: refuse an example that is out of date), `prompts/revise-answer.md`. Tests: extend `T/integration/test_example_answers.py` or create `test_example_change.py`.

- In an answer run on an example with **one or more suggestions**: at least one change has the section `acceptance-criteria`, action `insert` or `replace`. Else the finding `example-no-criterion`: `The answer changes the rule, and no acceptance criterion has the case with its new result. Add it, or change the one that has it.` With no suggestion: no such check.
- `revise-answer.md`: when the item is an example, change the rule and write its case with the new result as a criterion of the same requirement. New version.

**Tests, the assertions:**

- [ ] A suggestion with only the statement: the repair prompt has the finding; the second turn with a criterion is stored.
- [ ] A finding and no suggestion: the run is `succeeded`, the example is open, and a second reply starts a second run.
- [ ] A finding on an item that is not an example: no new check.
- [ ] Reply → run → Accept: the text, the criterion and the state `answered`, through the API routes.
- [ ] Commit `feat: a changed example gives the new rule and its criterion (MERIDIAN-295)`.

### Task 6: The API, the setting and the page

**Files:** API `schemas.py` (`ExampleOut`: `requirement, quote, given, when, then, why, proposal, current`; `ItemOut.example: ExampleOut | None`), `documents.py`, `settings.py`; CLI `config.py`, `serve.py`, `settings.py`, `docs/meridian.example.toml`; web: create `apps/meridian-web/src/app/documents/[id]/ExampleItem.tsx` and its test, modify `ItemParts.tsx` and `page.tsx` (both lists use it for an item with `example`), `src/app/settings/page.tsx` (`["examples_pass", "Examples"]`), `openapi.json`, `api.d.ts`.

- `examples_pass` is `True` when the key is absent; a value that is no boolean gives `[agents] examples_pass: true or false is required`.
- `current` is computed on the server with `is_current`.
- The page, as the sketch in the spec, part 7. "Correct" → `accept`. "Change it" → `reply` with the chosen text, then `suggest`. "Not useful" → `reject` with the reason. Without a choice or a reason, the button is off and says why, as the present buttons do.
- Out of date: the three parts stay, "Correct" and "Change it" are off, with "The text changed after this example. Press Review." "Not useful" stays on.
- When the last review has `usage.examples.state === "failed"`: "The examples were not made: <reason>. Press Review to try again."
- No reply box, no "Suggest edit from this answer", no Defer for an example. A closed example shows its state and reason, and its parts.
- "Waiting on you" shows as its line: `Example: <when> → <then>`.
- Impeccable, then screenshots at 1280 and 390, light and dark: open, out of date, a run works, closed, failed session. The controller checks the images.

**Tests, the assertions:**

- [ ] API: the item has the parts and `current` true, then false after a new criterion; an item that is no example has null.
- [ ] CLI: default true, false is read, a wrong value is refused; the settings page saves it.
- [ ] Web: each button sends exactly its calls; the off states; a failed `suggest` after a saved reply does not send the reply again.
- [ ] Commit `feat: the page shows examples with three answers (MERIDIAN-295)`.

### Task 7: The panel, the documents and the live test

**Files:** `grafana/meridian.json` (panel 69, "Surprising examples", beside "Tests of earlier scenarios: results", the same query form), `T/unit/test_grafana_dashboard.py`; create `docs/components/surprising-examples.md`; modify `docs/RUNBOOK.md` (a part "Surprising examples": what you see, the three answers, out of date, the switch, a failed session, how to read the panel; the metric table; the live tests), `ARCHITECTURE.md`, `REQUIREMENTS.md`, `PROJECT.md`, `README.md` (the passes), `docs/research/software-factories.md` ("Built"), `docs/components/design-review-loop.md` (scope), `document-storage.md` (the column), `CHANGELOG.md`, the versions. Create `T/live/test_examples_live.py`.

- The live test (never in CI): an FRD with the calendar-day rule and two dull requirements. It asserts: at least one example on the rule's requirement, the checks passed, `confirm_example` stores it. It prints the examples for a person to read.
- [ ] The dashboard test: the metric name, the label and the five results.
- [ ] Commit `docs: surprising examples, the panel and the live test (MERIDIAN-295)`.

## Order

Task 1 first. Then Tasks 2 and 3 can run at the same time (their files are different). Then 4, 5, 6, 7. Then the final review of the branch, one fix wave, the screenshots, the full gate, and the pull request.
