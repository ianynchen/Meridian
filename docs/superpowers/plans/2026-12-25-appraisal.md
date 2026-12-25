# Appraisal Implementation Plan (MERIDIAN-256)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After each review round, Meridian judges what its agents raised, saves the results, and shows them on the page "Review quality".

**Architecture:** Each item gets the id of the agent session that wrote it, so a result leads to the exact prompts, model and declaration. A new component, `Appraiser`, chooses what is not judged yet, runs one agent session for each group, checks the answers and saves them. `RunCoordinator` starts it; it takes no run lock. A second component, `ReviewQuality`, counts the saved results and takes the owner's corrections.

**Tech Stack:** Python 3.13, PostgreSQL with yoyo migrations, FastAPI, Next.js.

**Status:** approved by the owner on 2026-12-25; built with subagents.

**Spec:** `docs/superpowers/specs/2026-12-25-appraisal-design.md`

`C` = `packages/meridian-core/src/meridian`. `T` = `packages/meridian-core/tests`.

## Global Constraints

- An appraisal never takes the run lock of a document, and never raises to its caller. A failure is logged and leaves the items for the next time.
- The rows of one group are written in one transaction.
- An item with no agent session counts as written by code: it is not judged.
- No change to any existing prompt. No other step reads `owns` or `next_writer`. No session id goes into a prompt.
- Severity is not judged. Nothing goes to LangFuse or Grafana.
- One responsibility for each class and file; state stays inside its class.
- `[agents] appraisal` is on by default.
- Fewer than 20 items for a prompt: counts, no percentage.
- Only `_test` databases. No real model in CI. Run no command that deletes.

## Review Focus

1. The owner ratifies while the appraisal of the same round runs: each item has one result, and neither appraisal fails (Task 4).
2. A session is lost and a new one continues the run: the items have the id of the new session (Task 2).
3. A review with no items: its round is judged once, for what it did not ask, and not again at each start (Task 4).
4. Meridian's first start after the update: the old rounds and items are not judged, so there is no burst of sessions (Task 4).
5. A settings save during an appraisal: the engine closes only after the appraisal ends (Task 5).

---

### Task 1: The declaration says what each type owns

**Files:**
- Create: `C/domain/docmodel/v31.yaml` (v30 with the version and the two keys)
- Modify: `C/domain/docmodel/model.py` (`DocumentType`), and the place that names the latest version
- Test: `T/unit/test_docmodel_v31.py`; `T/unit/test_docmodel_v30.py` loses only `test_v30_is_the_default`

**Interfaces:**
- Produces: `DocumentType.owns: str | None = None`, `DocumentType.next_writer: str | None = None`. Older versions load with None.

- [ ] **Step 1: Write the failing tests.** `test_v31_is_the_default`; `test_each_type_says_what_it_owns` compares with this table; `test_v31_changes_nothing_else`: v30 and v31 are equal without the version and the two keys; `test_no_prompt_reads_the_two_keys`: `format_instructions` and `review_criteria_part` give the same text for v30 and v31, for each type.

| type | `owns` | `next_writer` |
|---|---|---|
| prd | promises to the user, limits that the user meets, rights (who may do what), and whether something is a must, a wish or not needed | the writer of the FRD |
| frd | the behaviour in each case that the user can see, and how it is verified | the writer of the TDD |
| tdd | the approach, the components, the contracts between them, and what each one owns | the writer of each low-level TDD |
| low-level-tdd | the inside of one component: its steps, data, errors and its own scenarios | the writer of the plan, then a coding agent |
| plan | the cut of the work into work orders, and their order | a coding agent |
| integration-plan | the system tests across components | a coding agent |

- [ ] **Step 2: Run them.** `uv run pytest packages/meridian-core/tests/unit/test_docmodel_v31.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Follow commit `835b7523`, which added v30.
- [ ] **Step 4: Run** `T/unit` and `T/architecture`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the declaration says what each document type owns (MERIDIAN-256)`.

### Task 2: Each item knows the session that wrote it

**Files:**
- Create: `C/adapters/store/migrations/0055-appraisal.py` (this task: the two columns; Task 3 adds the table to the same file)
- Modify: `C/domain/docmodel/content.py` (`ReviewItem`), `C/application/ports.py` (`NewThread`, `ThreadRow`, `AgentSessionRow`), `C/adapters/store/store.py` (`_THREAD`, `_insert_thread`), `C/application/authoring/content.py` (`item_threads`), `C/application/authoring/service.py` (the submit of a proposal, about line 2921)
- Modify: `C/application/assistants/{sessions,review,passes,runner,research_run,system_review,recorded_engine}.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`_engine`)
- Test: `T/integration/test_item_sessions.py`, `T/unit/test_recorded_engine.py`, `T/integration/test_store_agent_sessions.py`

**Interfaces:**
- Produces: columns `thread.session_id text NULL`, `agent_session.declaration int NULL`.
- Produces: `ReviewItem.session: str | None = None`; `NewThread.session_id: str | None = None`; `ThreadRow.session_id: str | None = None`; `AgentSessionRow.declaration: int | None`; `RecordedEngine(inner, settings, store, declaration: int)`.
- Produces: `signed(output: Mapping[str, object], session_id: str) -> dict[str, object]` in `sessions.py`: a copy in which each object in the lists `review_items`, `new_items`, `findings` and `questions` has `"session": session_id`.

How each item gets its session:

| Item | Where the id comes from |
|---|---|
| Every verb that uses `_Sessions.attempts` | `attempts` calls `signed` with the id of the session **that gave the turn**, before `submit` |
| A question of the builder run | signed as above and kept in `usage["builder"]`; `_builder_sort` copies it to the item that it makes |
| A question of the executor pass, a gap of the completeness pass | `_side_session` gets a parameter `session_id`; its caller makes the id and sets it on each result |
| A research question | the id of the subject session that asked it, kept on that session's result |
| A finding of the review of all plans | `_review_item` copies it |
| Fix did not land, tool limit, evidence form, the list of the agent's calls, a lookup, a conflict found by code, a coder's question | no id |

- [ ] **Step 1: Write the failing tests.** In `test_item_sessions.py`, with the fake engine and a `_test` database, use the real paths:
  - `test_a_review_item_has_the_session_of_the_review`: `thread.session_id == str(run.id)`.
  - `test_after_a_lost_session_the_item_has_the_new_session`: turn 1 has `session_lost`; the item's id is the second `session_id` that the engine got.
  - `test_one_review_run_stores_items_of_several_sessions`: a low-level TDD with a builder question sorted `owner` and a completeness gap; three different ids, each with a row in `agent_session`.
  - `test_an_item_that_code_writes_has_no_session`: a finding that the fix did not land.
  - `test_a_routed_item_keeps_its_session`: an FRD item with `parent_item`; the thread on the PRD has the id.
  - `test_a_drafting_question_has_its_session`: a PRD draft with one review item.
  - `test_no_prompt_shows_a_session_id`: with the rating, explain and completeness passes on, no prompt that the engine got holds an id of the session list.
  - In `test_recorded_engine.py`: `test_the_row_has_the_declaration_version`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** as in the table. `_QuestionsPart` leaves `session` out of the questions in the prompt. The output schemas do not change, so an agent cannot give the key.
- [ ] **Step 4: Run** `T/unit`, `T/integration`, `T/architecture` at the same time, and `apps/meridian-cli/tests`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: an item knows the agent session that wrote it (MERIDIAN-256)`.

### Task 3: The table and its store

**Files:**
- Modify: `C/adapters/store/migrations/0055-appraisal.py`, `C/application/ports.py`, `C/adapters/store/store.py`
- Test: `T/integration/test_store_appraisals.py`

**Interfaces:**
- Produces, in `ports.py`:

```python
type AppraisalView = Literal["raised", "missed", "round", "not-asked", "later-text"]

@dataclass(frozen=True)
class AppraisalRow:
    id: UUID
    document_id: UUID            # the document whose review or draft is judged
    view: AppraisalView
    run_id: UUID | None          # the review run of the round; None: not in a review
    thread_id: UUID | None       # "raised" and "missed" only
    session_id: str              # the appraiser's session: agent_session has its prompts and model
    topic: str
    reason: str
    quote: str                   # "" when no document says anything
    need: str | None             # decision, correction, nothing, not-decided
    document: str | None         # the document type where it belongs
    form: str | None             # good, wrong-document, question-for-a-correction, wrong-person, no-options
    missed: str | None           # "missed" view: missed, came-later, nothing
    threads: tuple[UUID, ...]    # "not-asked": the items that touch a part of it
    sure: bool
    created_at: datetime
    corrected: dict[str, str] | None = None   # the owner's need, document and form, or missed
    corrected_by: str | None = None
    corrected_at: datetime | None = None

class AppraisalStore(Protocol):
    async def add_appraisals(self, rows: Sequence[AppraisalRow]) -> None: ...
    async def appraisals(self, document_ids: Sequence[UUID]) -> list[AppraisalRow]: ...
    async def correct_appraisal(self, appraisal_id: UUID, corrected: dict[str, str], actor: str) -> AppraisalRow: ...
    async def ratified_documents(self) -> list[UUID]: ...
    async def sessions_by_id(self, session_ids: Sequence[str]) -> dict[str, AgentSessionRow]: ...
```

- A `round` row says that a review run was judged as a whole, also with nothing found. `add_appraisals` is one transaction. When the round row of a run exists already, it writes none of the group's round, not-asked and later-text rows; a thread that already has a row of the same view is left out. Unique indexes hold both rules: `(thread_id, view)`, and `(run_id)` where `view = 'round'`.
- `sessions_by_id` gives the latest row for an id. `correct_appraisal` raises `LookupError` for an unknown id.

- [ ] **Step 1: Write the failing tests:** a row comes back as it was written, for each view; `test_a_second_appraisal_of_a_round_adds_nothing`; `test_a_thread_has_one_result_for_each_view`; `test_a_bad_row_leaves_none_of_its_group`; `test_a_correction_keeps_the_answers_of_the_agent`; `ratified_documents` gives only documents in the state `ratified`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** CHECK constraints for `view`, and for `thread_id` set exactly for `raised` and `missed`. Mark the reads as `T/architecture/test_store_read_marks.py` asks.
- [ ] **Step 4: Run** `T/integration/test_store_*.py` and `T/architecture`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the table of the appraisals (MERIDIAN-256)`.

### Task 4: The appraiser

**Files:**
- Create: `C/application/assistants/appraisal.py`
- Create: `C/application/assistants/prompts/{appraise-system,appraise,appraise-missed-system,appraise-repair}.md`
- Modify: `C/application/assistants/prompts/__init__.py`, `C/application/assistants/actions/table.py` (`Action(name="appraise", agent_type="reviewer", kind="session")`)
- Test: `T/integration/test_appraisal.py`, `T/unit/test_appraisal_checks.py`

**Interfaces:**
- Consumes: Task 1 `owns`, `next_writer`; Task 2 `ThreadRow.session_id`, `AgentSessionRow.declaration`; Task 3 `AppraisalStore`.
- Produces:

```python
@dataclass(frozen=True)
class RaisedItem:
    thread: ThreadRow
    messages: tuple[ThreadMessageRow, ...]
    raised_on: str                      # the document type that holds the item

@dataclass(frozen=True)
class Group:
    """What one session judges: items on one text."""
    document_id: UUID
    doc_type: str
    view: Literal["raised", "missed"]
    run_id: UUID | None                 # the review run; None: items of drafting and other steps
    text: str                           # markdown, as the agent of that time saw it
    parents: tuple[tuple[str, str], ...]   # (type, markdown), the top document first
    items: tuple[RaisedItem, ...]

class Appraiser:
    def __init__(self, service: AuthoringService, store: AppraisalStore, engine: AgentEngine,
                 declaration: Declaration, settings: RunnerSettings) -> None: ...
    async def groups(self, document_id: UUID) -> list[Group]: ...
    async def judge(self, group: Group) -> list[AppraisalRow]: ...   # raises when the agent fails; the check script calls it
    async def appraise(self, document_id: UUID) -> None: ...         # groups, judge, add_appraisals; never raises
```

What `groups` selects for document D:

| Group | Items | Text |
|---|---|---|
| Each succeeded review run of D with an `agent_session` row that has a declaration, and with no `round` row | the items that D raised (on D or on a parent) with a session, made between the start and the end of the run; can be empty | the run's `base_revision_id` |
| Items of other steps | the other items that D raised with a session and no `raised` row, one group for each text | the revision or proposal it was raised on; for an item on a parent, D's latest revision at that time |
| Problems found by others | with no `missed` row: a comment on D that a person started, an item on D that a later document raised with a session, a question of `agent:coder`. One group for each review run | the `base_revision_id` of the last succeeded review of D before the item whose `review_scope` is `full`. With no such review the item is not selected |

A parent's text is its latest revision at the time of the review or item. `kind = "confirmation"` is never selected. A running review is not selected: it has no end.

One session for each group, at most 2 turns, the second a repair, with the time limit of the verb `appraise`. Follow `pin_propose.py`. Over `prompt_chars`, `budget.fit` first leaves out the parents, the top one first.

Checks in code, which go to the repair turn: each item number has exactly one answer; each quote that is not empty is in the document, a parent or an item (`quoted`); `items` of `not_asked` are real numbers. An empty quote is allowed only for an item. For a group with no review run, `not_asked` and `later_text` are not saved, and `appraise.md` asks for empty lists.

The system prompt for `raised` is the text in the appendix, word for word. `appraise.md` gives, in this order: the chain (for each type: id, title, `owns`, `lane.belongs`, `next_writer`), the review criteria of the document type, the parents, the document, the items (class, the document it was raised on, the note, the replies, the state and its reason). It leaves the Research section and the evidence markers out, as the test run did. `appraise-missed-system.md` uses the same first section and asks for `topic`, `reason`, `quote`, `missed`, `sure`:
  - `missed`: a careful reviewer could have seen the problem in this text and its parents.
  - `came-later`: the problem comes from something that was decided or found after this text.
  - `nothing`: it is not a problem of this document, for example a remark or a question for information.

- [ ] **Step 1: Write the failing tests**, with a fake engine that answers from the prompt:
  - `test_a_round_gives_one_result_for_each_item_and_one_for_the_round`.
  - `test_an_item_on_the_prd_from_an_frd_review_gets_two_results`: `raised` for the FRD and `missed` for the PRD.
  - `test_a_miss_counts_against_the_last_full_review`: a full review, then a narrow one, then an owner's comment; `run_id` is the full one.
  - `test_a_review_with_no_items_is_judged_once` (Review Focus 3): a second `appraise` opens no session.
  - `test_a_review_from_before_the_update_is_not_judged` (Review Focus 4): sessions with no declaration, items with no session.
  - `test_two_appraisals_at_the_same_time_give_one_result` (Review Focus 1): `asyncio.gather` of two; no error in the log.
  - `test_drafting_items_have_no_round`; `test_an_item_written_by_code_is_not_judged`.
  - `test_a_failed_session_leaves_the_items`: the engine raises; nothing raises out; the next call judges them.
  - `test_the_time_limit_leaves_the_items`.
  - `test_it_works_while_a_run_holds_the_document`: with a `running` run, the rows are stored and the run is not changed.
  - `test_the_text_is_the_one_of_that_time`: a later revision is not in the prompt.
  - Unit: a missing number, a second answer for a number, a false quote and an unknown `items` number each give a repair turn that names the problem; a second failure raises.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Keep the choice of the groups, the checks and the session in separate functions or classes of the file.
- [ ] **Step 4: Run** `T/integration/test_appraisal.py`, `T/unit` and `T/architecture`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: an agent judges what a review raised and what it did not ask (MERIDIAN-256)`.

### Task 5: The starts and the switch

**Files:**
- Modify: `C/application/assistants/{coordinator,runner,settings}.py`, `apps/meridian-api/src/meridian/adapters/api/documents.py` (the ratify route), `apps/meridian-cli/src/meridian/adapters/cli/{serve,config,settings}.py`, `apps/meridian-api/src/meridian/adapters/api/settings.py`, `apps/meridian-web/src/app/settings/page.tsx`, the generated `api.d.ts`
- Modify: `docs/meridian.example.toml`, `docs/RUNBOOK.md`, `README.md`, `docs/components/run-coordinator.md`
- Test: `T/integration/test_coordinator.py`, `apps/meridian-api/tests/test_documents.py`, and the tests of `completeness_pass` in `test_config.py`, `test_serve.py`, `test_settings_api.py`, `test_runner_settings.py` and `settings.test.ts`

**Interfaces:**
- Consumes: Task 4 `Appraiser`.
- Produces: `RunnerSettings.appraisal: bool = True`; `DraftRunner(..., appraisals: AppraisalStore | None = None)` and `DraftRunner.appraise(document_id: UUID) -> None` (nothing with no store or with the switch off); `RunCoordinator.appraise(document_id: UUID) -> None` and `RunCoordinator.appraise_left() -> None`: not async, they hold a background task and never raise.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_next_review_starts_an_appraisal`: `start_review` returns before the appraisal ends.
  - `test_a_refused_review_starts_no_appraisal`.
  - `test_the_review_of_a_fix_loop_starts_an_appraisal`.
  - `test_ratify_starts_an_appraisal` (API): the answer does not wait; a failed appraisal gives the same answer.
  - `test_a_start_takes_the_ratified_documents_that_have_items_left`, one document after the other.
  - `test_a_swap_waits_for_the_appraisal` (Review Focus 5).
  - `test_with_the_switch_off_no_session_opens`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `appraise` is one task whose body is a `use()` block. Call it in `start_review` after the run is scheduled, and in `_review_step`. `serve` calls `appraise_left` when the server is ready to answer. The switch follows `completeness_pass` in every place, with the default `true`. The example file sets `appraise` to a profile of another model than `review`. In the other tests of `serve` with a scripted engine, turn the switch off.
- [ ] **Step 4: Run** the changed test files, `T/architecture`, and `pnpm test` in `apps/meridian-web`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the next review, Ratify and a start of Meridian start an appraisal (MERIDIAN-256)`.

### Task 6: The counts and the API

**Files:**
- Create: `C/application/review_quality.py`, `apps/meridian-api/src/meridian/adapters/api/review_quality.py`
- Modify: `apps/meridian-api/src/meridian/adapters/api/{app,documents,schemas}.py` (`AppDeps.review_quality`), `serve.py`, the generated `api.d.ts`
- Test: `T/integration/test_review_quality.py`, `apps/meridian-api/tests/test_review_quality_api.py`

**Interfaces:**
- Consumes: `AppraisalStore`.
- Produces: `ReviewQuality(documents, store).report(doc_type: str) -> QualityReport` and `.correct(appraisal_id: UUID, answer: Correction, actor: Actor) -> None`.
- Produces: `GET /review-quality?doc_type=prd`, `PUT /review-quality/{appraisal_id}/correction`. The body is `{"right": true}`, or `{"need", "document", "form"}`, or `{"missed"}`; an unknown id is 404, a wrong value or a body for another view is 422.

`QualityReport` has:

| Part | Content |
|---|---|
| `rows` | "Drafting" (items with no review run), then "Review 1", "Review 2" …: the first, second … succeeded review of each document of the type, added up. Each: `items`, `useful`, `wrong_document`, `bad_question`, `nothing`, `not_decided`, `missed` (None for Drafting) |
| `prompts` | for each (verb, its system prompt with version and hash, declaration, model) of the items' sessions: the same counts, and `useful_percent`, None below 20 items |
| `most_frequent` | the most frequent form that is not `good`, with its count, or None |
| `not_asked`, `later_text` | the results, newest first |
| `results` | each item result: note, document id and title, thread id, answers, reason, quote, sure, corrected |
| `agreement` | the number of corrections, and how many are the same as the agent's answer |
| `verified` | the constant `VERIFIED = False`, until the check with the 25 answers passes |

Each item is in one count: `not_decided`; else `nothing`; else by form: `useful` for `good`, `wrong_document`, and `bad_question` for the three other forms. `items` is without `not_decided`. A correction counts in place of the agent's answer. A not-asked or later-text result that the owner corrects to `need: "nothing"` is no longer listed. The system prompt of a verb is the prompt `<verb>-system` of its session row, else the first whose title ends with `-system`, else the first.

- [ ] **Step 1: Write the failing tests:** the counts of the page in the design from saved rows; two documents add up in "Review 1"; a correction moves an item from one count to another; 19 items give no percentage and 20 do; two prompt versions are two rows; "right" counts as agreement; a type with no result gives empty lists. API: the two routes, 404, 422.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, with a fixed number of queries for a report (`test_page_queries.py` has the pattern).
- [ ] **Step 4: Run** the new tests, `T/architecture` and `apps/meridian-api/tests`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the counts of the review quality and their API (MERIDIAN-256)`.

### Task 7: The page "Review quality"

**Files:**
- Create: `apps/meridian-web/src/app/review-quality/page.tsx`, `apps/meridian-web/src/lib/reviewQuality.ts`, `apps/meridian-web/src/lib/reviewQuality.test.ts`
- Modify: `apps/meridian-web/src/app/Nav.tsx` (`["/review-quality", "Review quality"]` before Settings)

**Interfaces:**
- Consumes: the two routes of Task 6 through the generated client.

- [ ] **Step 1: Load the `impeccable` skill** and read `DESIGN.md` and two existing pages (Decisions, Systems). The page uses their parts.
- [ ] **Step 2: Write the failing unit tests** of `reviewQuality.ts`: the words for each answer ("A question where a correction is enough"), counts in place of a percentage below 20, the results of a filter, the text of the agreement ("You and the agent agree on 7 of 8").
- [ ] **Step 3: Build the page** as in the design: a choice of the type, the table of the rounds, by prompt, most frequent with "Show items", not asked, later text, not sure with **Right** and **Change**. Each result has a link to its item in the document, and **Change** is on every item. Above the table: "Not verified yet: these results were not compared with your answers." when `verified` is false. Below "Missed": "Most misses show only when a later document finds them, so this number is late and too low." An empty state says when the first result comes.
- [ ] **Step 4: Run** `pnpm test`, the type check and the lint. Then render the page with saved rows of a `_test` database: 1440 px and 390 px, light and dark, empty and full, keyboard only. Look at each picture.
- [ ] **Step 5: Commit** `feat: the page Review quality (MERIDIAN-256)`.

### Task 8: The check script and the documents

**Files:**
- Create: `packages/meridian-core/evals/appraisal_eval.py`, `docs/components/appraisal.md`
- Modify: `packages/meridian-core/evals/README.md`, `CHANGELOG.md`, the versions of core, API, CLI and web (next minor)
- Test: `T/unit/test_appraisal_eval.py`

**Interfaces:**
- Consumes: `Group` and `Appraiser.judge`, so the check uses the product's own prompt, checks and session.
- Produces: `choose --items FILE --judged FILE --out DIR` (25 items not judged before, with a fixed seed: 7 PRD, 6 FRD, 6 TDD, 6 low-level TDD; a sheet for the owner with the text, the finding and no answer), and `run --chosen FILE --answers FILE` (prints each difference, and `need and document: N of 25, pass at 21`; the exit code is 1 below 21).

- [ ] **Step 1: Write the failing tests:** the choice has no judged item and is the same for the same seed; the sheet has no answer of an agent; `nothing` agrees with `nothing` whatever the document; 21 passes and 20 does not.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The databases are only read. No trial data goes into the repository.
- [ ] **Step 4: Write** `docs/components/appraisal.md`: the parts, when it runs, what it judges, the table, and how to turn it off.
- [ ] **Step 5: Run** the whole gate `scripts/check.sh`. Expected: exit 0.
- [ ] **Step 6: Commit** `feat: the check of the appraisal against joint answers (MERIDIAN-256)`.

## After the tasks

1. Final review of the whole branch, one fix wave, the gate, the PR. The owner merges.
2. One run with a real model on a trial copy: a PRD review, answers, a second review, Ratify. Look at the rows and the page.
3. The 25 answers: the owner answers without seeing any other answer, we discuss the differences, then `run`. If it passes, a small PR sets `VERIFIED = True`.

## Appendix: the text of `appraise-system.md`

This text was run two times on the trial items on 2026-12-25, as one session for the items and the round together. Need and document on the PRD: 16 and 14 of 19; document on the other types: 8 of 8, two times; no quote was wrong.

````markdown
## Your role

You appraise what a review agent raised on a document of a software product. You do not review the document for its owner: your results show how good the review instructions are.

A chain of documents describes the product. Each type owns some decisions; the list is given, with who writes the next document. One topic often needs a decision at more than one level: a promise at the top, the behaviour that keeps it below that, and the way to build it below that.

## Each item

Give one entry in `items` for each item. Work in this order.

1. `topic`: the real problem behind the item, in one sentence. Look past the example or the fix that the item names.
2. `reason`: one or two sentences, with the words of the documents that decide.
3. `quote`: the exact words of one document that decide, copied, at most 25 words. Empty when no document says anything on the topic.
4. `need`: what the documents need.
   - `decision`: there are two or more good answers that change the result, the documents do not choose, and without a choice the next writer would invent one. It is also a decision when a choice serves a requirement or goal badly, if the item names the requirement, what goes wrong in a probable case, and a choice that serves it better. An item can question a decision that is already made in this way, one time.
   - `correction`: there is one sensible answer, which follows from what is already decided. Examples: a wrong word, a contradiction with a clear intent, a missing criterion for a stated behaviour, a design that breaks a requirement. A small correction counts too, because it costs the owner only a yes.
   - `nothing`: the claim is not true, the text or a parent already settles it, the item only gives information, or the change would keep the same meaning for the next writer.
   - `not-decided`: the documents do not let you choose between these, and two careful people would disagree. Use it rarely.
5. `document`: the highest document in the chain where the decision is missing or the text is wrong. Start at the top and go down.
   - A document that states the principle has done its part, even if it does not name this case. The case belongs to the next document down that owns such cases.
   - A document that is silent on the principle, contradicts itself, or states something that cannot be true, kept or checked, still misses the decision.
   - A sentence that gives a choice away ("the TDD decides") does not settle a conflict between two statements of the document.
   - For `nothing` and `not-decided`, give the document with the item.
6. `form`: how the item was raised. The first that applies:
   - `wrong-document`: it was raised on another document than `document`.
   - `question-for-a-correction`: a correction is enough, but the item does not give the finished text.
   - `wrong-person`: it asks the owner of the document for a fact that the owner cannot know, in place of the choice must, wish or not needed.
   - `no-options`: it needs a decision, but does not give the options and a recommendation.
   - `good`.
7. `sure`: false only when two careful people would probably disagree.

The reaction of the owner is a help, not the answer. An owner also answers a question that is in the wrong document, and leaves a good but small item open.

## The review as a whole

Then look at the document and all items together. An empty list is a good answer.

`not_asked`: the decisions that the document with the items owns, and that the review did not ask for. At most three, the most important first.

1. Read each statement that the document owns as a claim. Can it be true in normal use, also later in the life of the thing that it speaks about? Can the product keep it, and can somebody check it in the way that the document says? Does each term in it have one meaning?
2. Group the items by the decision behind them. Several items about small cases often show one larger decision that is missing. The larger decision counts as not asked when no item asks for it, even if items ask about its cases.
3. Keep only a decision that the owner of this document can make, and without which the next writer would probably go wrong. Leave out technical facts and rare cases.

For each: `question` (one question to the owner, in plain words), `why` (what in the document shows it), `quote` (the exact words of the document, copied, at most 25 words), `items` (the numbers of the items that touch only a part of it; empty when none).

`later_text`: text of the document that decides something that a later document owns. At most three. For each: `quote` (the exact words, copied, at most 25 words), `document` (the type that owns it), `why`.

## Examples from a library app

- PRD item "the PRD does not say what a member sees after the loan of a dead member". The PRD has no statement on who may see loans at all: `decision`, prd.
- PRD item "the PRD does not say what the reminder does for a book with no due date". The PRD says "a reminder never goes out without a date": the principle is there. `correction` or `decision`, frd.
- FRD item "two workers can send the same reminder two times". The FRD says "one reminder for each loan": `decision`, tdd.
- TDD item "the design needs the network, but the FRD says that each branch works without one": `correction`, tdd.
````
