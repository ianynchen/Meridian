# Evidence, the Review of All Plans, and the Run Records: Implementation Plan (MERIDIAN-213)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The evidence, the review of all plans and the run records are classes in their own
modules that do not import `authoring/service.py`.

**Architecture:** As the research service of MERIDIAN-212. `EvidenceService` and
`PlanReviewService` take `(reads, store, declaration)`; the core makes them and gives them as the
fields `service.evidence` and `service.plan_review`. `RunRecords(store)` is a base class of
`AuthoringService`, as `DocumentReads` is, so the about 500 calls of the run methods do not
change. This is a move of code: no rule changes.

**Tech Stack:** Python 3.13, pytest (async), psycopg store, import-linter, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-17-authoring-split-design.md`, "Part 2", "How a caller
gets a service" and "Proof" 1, 2, 3, 7.

## Global Constraints

- No change of behaviour, of a route, a response, a message, a prompt text or the database.
- A move of code: the body of a moved method changes only where it must (`self.document` becomes
  `self._reads.document`; a helper gets its new name). No rule, no text of an error and no order of
  store calls changes.
- The constructor `AuthoringService(store, declaration)` does not change.
- The old methods of the evidence and of the review of all plans go away from `AuthoringService`:
  there is one way to call. No alias and no forwarding method stays. The run methods stay callable
  on the service, because it inherits them.
- `evidence.py`, `plan_review.py` and `runs.py` do not import `authoring/service.py`. The
  import-linter contract "queue and reads are free of AuthoringService" names them; it is the proof.
  Do not add a test that reads the imports of one file.
- A new service gets the core only as a `DocumentReads` (its type), so it cannot call a core method.
- In tests only calls, constructions, imports and patch targets change. No assertion changes.
- A test that patches a moved name on the service object, or a name of the module
  `authoring.service` whose caller moved, patches the new place. For each one, the report gives the
  proof: the test fails when the patch is removed.
- The default test run skips `tests/live` and `evals`: search them too, and check that they still
  import and collect (`pytest --collect-only`).
- The query tests of MERIDIAN-128 pass with no change of a limit.
- `mypy --strict` on `src`, `ruff check` and `lint-imports` (7 contracts kept, 0 broken) are clean.
  Do not run `ruff format .` at the repository root.
- Versions and the CHANGELOG: the controller sets them before the PR. Do not change them.

## Review Focus

1. Two base classes: `AuthoringService(DocumentReads, RunRecords)`. `DocumentReads.__init__` does
   not call `super().__init__`, so the constructor of `RunRecords` does not run by itself. The core
   calls both constructors by name. A test of Task 3 proves that `use_actions` still refuses an
   unknown verb on a new service.
2. The research service calls `store.start_run` and `store.succeed_run` directly, with no check of
   the verb. That stays as it is.
3. The gate of Ratify on an integration plan reads the status of the review of all plans. After the
   move it must give the same reasons. The present tests of that gate
   (`tests/integration/test_system_review_service.py`) cover it and must pass with no change of an
   assertion.
4. A `MagicMock` service in the API tests accepts any call. A route that still calls a moved method
   on the service object passes there with no effect. Search `apps` for each moved name.
5. The review run reads the evidence gaps, the verified evidence and the open evidence findings in
   its first prompt. The recorded prompts of MERIDIAN-214
   (`tests/integration/test_review_prompt_parts.py`) must pass with no change of a golden file.

---

### Task 1: `EvidenceService`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/evidence.py`
- Modify: `authoring/service.py`, `authoring/__init__.py` (export `EvidenceService`),
  `packages/meridian-core/pyproject.toml` (the contract gets
  `meridian.application.authoring.evidence`)
- Modify: the callers: `assistants/review.py` and any other that a search of `packages` and `apps`
  finds (for example `apps/meridian-api/src/meridian/adapters/api/documents.py`)
- Create: `packages/meridian-core/tests/integration/test_evidence_service.py`
- Modify: the tests that call an evidence method (about 8 calls)

**Interfaces:**
- Produces:

  ```python
  # authoring/evidence.py
  class EvidenceService:
      """The evidence of a document: the gaps, the cites that code attaches, the checks."""
      def __init__(
          self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
      ) -> None: ...
      # with the signatures of today:
      # evidence_gaps, attach_evidence, insert_evidence_checks, verified_evidence,
      # open_evidence_findings, latest_evidence_checks
  ```

  The private `_evidence_gaps` and the module function `_attach_op` move with it. They use
  `checks` and `new_revision` of `authoring/content.py`. `AuthoringService.__init__` makes
  `self.evidence = EvidenceService(self, store, declaration)`.

- [ ] **Step 1: Write the failing test** `test_evidence_service.py`:
  `test_the_evidence_service_works_with_no_authoring_service`: build a TDD that has an
  `evidence-required` gap with the helpers of the present evidence tests
  (`tests/integration/test_evidence_review.py`, `tests/unit/test_evidence_required.py`), make
  `EvidenceService(DocumentReads(meridian_store), meridian_store, load_declaration())`, and assert
  that `await evidence.evidence_gaps(doc_id)` equals the gaps that the present test of the gaps
  expects for that document. `test_the_core_has_no_evidence_method`: none of the six names is an
  attribute of `AuthoringService`.
- [ ] **Step 2: Run it.** Expected: FAIL (no module `evidence`).
- [ ] **Step 3: Move the code; change the callers** (`service.evidence_gaps(...)` becomes
  `service.evidence.evidence_gaps(...)`).
- [ ] **Step 4: Change the tests, live tests and evals** that call or patch an evidence method.
- [ ] **Step 5: Run the checks** in the foreground, one pytest process at a time, each with one
  `-q` so the counts show: the new test; `mypy` on core, CLI and API; `ruff check`; `lint-imports`;
  `tests/unit`, `tests/architecture`; the integration files with `evidence` or `review` in their
  name; `tests/integration/test_review_prompt_parts.py` (no golden file changes); the API suite.
- [ ] **Step 6: Commit:** `refactor: the evidence is its own service (MERIDIAN-213)`.

### Task 2: `PlanReviewService`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/plan_review.py`
- Modify: `authoring/service.py`, `authoring/__init__.py` (the same exported names, now from
  `plan_review.py`; add `PlanReviewService`), `pyproject.toml` (the contract gets
  `meridian.application.authoring.plan_review`)
- Modify: the callers: `assistants/system_review.py`,
  `apps/meridian-api/src/meridian/adapters/api/documents.py`, and any other that a search finds
- Create: `packages/meridian-core/tests/integration/test_plan_review_service.py`
- Modify: the tests that call one of the five methods (about 30 calls)

**Interfaces:**
- Consumes: `tdd_documents`, `tdd_latest`, `document` of `DocumentReads`; `item_threads` of
  `content.py`.
- Produces:

  ```python
  # authoring/plan_review.py
  class PlanReviewService:
      """The review of all plans of a TDD: what it reads, its result, its status."""
      def __init__(
          self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
      ) -> None: ...
      # with the signatures of today:
      # tdd_item_homes, review_sources, system_review_status, store_system_review,
      # system_review_threads
  ```

  `SystemReviewStatus` and the module function `_homes` move with it.
  `AuthoringService.__init__` makes `self.plan_review = PlanReviewService(self, store, declaration)`.
  `raised_elsewhere` and `_review_reasons` stay in the core; `_review_reasons` calls
  `self.plan_review.system_review_status(...)`.

- [ ] **Step 1: Write the failing test** `test_plan_review_service.py`:
  `test_the_plan_review_service_works_with_no_authoring_service`: build the TDD with its low-level
  TDDs and its integration plan with the helpers of
  `tests/integration/test_system_review_service.py`, make
  `PlanReviewService(DocumentReads(meridian_store), meridian_store, load_declaration())`, and assert
  that `(await reviews.system_review_status(plan_id)).last is None` and that
  `await reviews.review_sources(tdd_id)` has the TDD's id as a key.
  `test_the_core_has_no_plan_review_method`: none of the five names is an attribute of
  `AuthoringService`.
- [ ] **Step 2: Run it.** Expected: FAIL (no module `plan_review`).
- [ ] **Step 3: Move the code; change the callers.**
- [ ] **Step 4: Change the tests, live tests and evals** that call or patch one of the five methods.
- [ ] **Step 5: Run the checks** as in Task 1, with the integration files that have `system_review`,
  `integration_plan`, `ratify` or `routing` in their name, then the rest of `tests/integration` in
  groups, the API suite and the CLI suite.
- [ ] **Step 6: Commit:** `refactor: the review of all plans is its own service (MERIDIAN-213)`.

### Task 3: `RunRecords`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/runs.py`
- Modify: `authoring/service.py`, `authoring/__init__.py` (export `RunRecords`), `pyproject.toml`
  (the contract gets `meridian.application.authoring.runs`)
- Create: `packages/meridian-core/tests/integration/test_run_records.py`
- Modify: `docs/ARCHITECTURE.md` (the section "The parts of `authoring`": `EvidenceService`,
  `PlanReviewService`, `RunRecords`, and how the core gives them)
- Modify: the tests that import `ChecksFailed` or `OWNER_GATE_CODES` from `authoring.service`:
  they import them from `meridian.application.authoring` (a note of the review of MERIDIAN-212)

**Interfaces:**
- Produces:

  ```python
  # authoring/runs.py
  class RunRecords:
      """The run rows of the documents: start, end, usage, reads."""
      def __init__(self, store: DocumentStore) -> None: ...   # sets the store; no verb check yet
      def use_actions(self, is_run: Callable[[str], bool]) -> None: ...
      # with the signatures of today:
      # start_run, succeed_run, fail_run, add_run_usage, fail_running_runs,
      # get_run, runs_for, running_runs

  # authoring/service.py
  class AuthoringService(DocumentReads, RunRecords):
      def __init__(self, store: DocumentStore, declaration: Declaration) -> None:
          DocumentReads.__init__(self, store)
          RunRecords.__init__(self, store)
          ...
  ```

  No caller changes: the methods are inherited. `answer_fixes_since`, `set_explanations`,
  `set_owner_brief` and `owner_brief` stay in the core.

- [ ] **Step 1: Write the failing tests** `test_run_records.py`:
  `test_the_run_records_work_with_no_authoring_service`: make a PRD with the present helper, then
  `runs = RunRecords(meridian_store)`; `run = await runs.start_run(prd_id, "draft", None)`;
  assert `(await runs.get_run(run.id)).state == "running"` and
  `[r.id for r in await runs.running_runs()] == [run.id]`; then
  `await runs.fail_run(run.id, "stopped", ...)` with the arguments of today and assert the state
  `failed`.
  `test_a_new_service_refuses_an_unknown_verb_after_use_actions`: on
  `AuthoringService(meridian_store, load_declaration())`, after `service.use_actions(lambda v: False)`,
  `await service.start_run(prd_id, "draft", None)` raises `ValueError("unknown action 'draft'")`.
  `test_a_new_service_has_no_verb_check_before_use_actions`: without `use_actions`, the same call
  gives a running run (Review Focus 1: the second constructor ran).
- [ ] **Step 2: Run them.** Expected: FAIL (no module `runs`).
- [ ] **Step 3: Move the nine methods and the field `_is_run`**; make `AuthoringService` inherit
  from `RunRecords` and call both constructors by name.
- [ ] **Step 4: Change the imports of `ChecksFailed` and `OWNER_GATE_CODES` in tests** to the
  package `meridian.application.authoring` where it exports the name, else to `authoring.content`.
- [ ] **Step 5: Run the checks** in the foreground, one pytest process at a time, each with one
  `-q`: the new tests; `mypy` on core, CLI and API; `ruff check`; `lint-imports`;
  `pytest --collect-only` on `tests/live` and `evals`; the core suite in parts (unit, architecture,
  integration in groups), the API suite and the CLI suite.
- [ ] **Step 6: Commit:** `refactor: the run records are a class of their own (MERIDIAN-213)`.
