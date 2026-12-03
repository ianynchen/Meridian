# RunCoordinator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move every run chain out of `DraftRunner` into a `RunCoordinator` that holds the current runner, so a swap makes every later step of a chain use the new runner — with no change of behaviour.

**Architecture:** `coordinator.py` holds the current runner, a task set for chain work, and the chain functions moved unchanged. The runner keeps the steps: it prepares a run (row + checks) and hands back the unscheduled work; it never starts a step of another verb. The API, `serve.py` and the service callback reach runs through the coordinator.

**Tech Stack:** Python 3.13, asyncio, FastAPI, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-run-coordinator-design.md`

## Global Constraints

- No change of behaviour: every chain does what it does today; the existing tests keep passing (only their entry point may change from the runner to the coordinator).
- The run lock is unchanged: each chain still takes the lock for its next run first.
- A step never starts a step of another verb; the chain functions live only in `coordinator.py`.
- A chain reads `self.runner` when it starts its next step (never a runner captured at the chain's start).
- `swap(runner, close)`: the old runner is kept until its runs end, then the coordinator awaits `close()` (it closes the old engine). `aclose()` waits for every runner and chain, then closes every engine it holds.
- A setting that decides whether a next step runs is read from `self.runner` when the step ends (applies to #136's `rule` chain, Task 5).
- Test DSN: `postgresql://postgres:postgres@127.0.0.1:$(cat <scratchpad>/devpg.port)/meridian_test`; gate `env -u MERIDIAN_TEST_DSN scripts/check.sh` chained before each commit.

## Review Focus

1. A shutdown while a chain is between steps (the research ended, the draft not yet started) must wait for the chain, not cut it: `wait_idle` covers the coordinator's chain tasks; test in Task 1.
2. A route that still calls `deps.runner.start_prd` / `start_research` / `start_review` directly would bypass the coordinator and the swap: the architecture test in Task 4 also checks the API module.
3. The old engine must not be closed while the old runner still has a run: test in Task 1 (a held fake run, then swap, then release).
4. A chain whose first step fails still tries its next step exactly as today (research failed → the draft's gate decides): the moved tests in Tasks 2–3 keep these cases.
5. `review_after_fix` and the decisions callback (`service.on_decisions_pending`) are chains too and must reach the current runner after a swap: tests in Task 3.

---

### Task 1: The coordinator and its wiring (no chain moved yet)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/coordinator.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/__init__.py` (export)
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (build the coordinator; its `aclose` on the exit stack replaces the engine's; shutdown waits on `coordinator.wait_idle()`)
- Modify: `apps/meridian-api/src/meridian/adapters/api/__init__.py` (`AppDeps.coordinator`), `documents.py` (every `deps.runner.<op>` becomes `deps.coordinator.runner.<op>` for now), the API test conftest (`deps` builds a coordinator)
- Test: `packages/meridian-core/tests/integration/test_coordinator.py`

**Interfaces:**
- Produces: `class RunCoordinator: def __init__(self, runner: DraftRunner, close: Callable[[], Awaitable[None]] | None = None)`; `@property runner -> DraftRunner`; `def swap(self, runner: DraftRunner, close: Callable[[], Awaitable[None]] | None = None) -> None`; `def schedule(self, work: Coroutine[object, object, RunRow]) -> None` (chain work, held in the coordinator's task set); `async def wait_idle(self) -> None` (its tasks and every held runner's `wait_idle`); `async def aclose(self) -> None`. `AppDeps.coordinator: RunCoordinator` (keep `AppDeps.runner` only if removing it breaks many tests; then it is a property that returns `coordinator.runner`).

- [ ] **Step 1: Failing tests:** `test_swap_makes_the_new_runner_current`, `test_the_old_engine_closes_only_after_its_run_ends` (a held fake run on the old runner; swap; `close` not awaited; release; `close` awaited once), `test_wait_idle_waits_for_chain_work_and_every_runner`, `test_aclose_closes_each_engine_once`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** the class and the wiring.
- [ ] **Step 4: Run** the new tests, the API tests and the CLI tests (separate pytest calls); expect PASS.
- [ ] **Step 5: Gate and commit** (`feat: the RunCoordinator holds the current runner`).

### Task 2: The research chains

**Files:**
- Modify: `runner.py` (`start_research`, `start_prd`, `_then_draft`, `_then_describe`), `coordinator.py`, `documents.py` (create and research routes)
- Test: the tests that start these chains today (`test_research_prd.py`, `test_research_runner.py`, `test_describe_runner.py`), moved to the coordinator

**Interfaces:**
- Consumes: Task 1.
- Produces: `DraftRunner.prepare_research(self, document_id, sources, subjects=None) -> PreparedResearch` (frozen dataclass: `run: RunRow`, `work: Coroutine[object, object, RunRow]`, `describe: bool`, `sources: list[str]`; the checks and refusals of today's `start_research`; the Describe-only case gives the Describe run's work with `describe=False`); the runner's `start_research` stays for callers with no chain (it schedules `work` itself) but no longer chains; `RunCoordinator.start_research(document_id, sources, subjects=None, *, draft_after=False) -> RunRow` and `RunCoordinator.start_prd(document_id, sources) -> RunRow` with `_then_draft` / `_then_describe` moved into the coordinator (each reads `self.runner` for its next step).

- [ ] **Step 1: Failing tests:** the existing chain tests now call `coordinator.start_prd` / `coordinator.start_research` (they fail: no such method); plus `test_a_swap_during_research_starts_the_draft_on_the_new_runner` (two runners over the same store with engines that record their calls).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement**; the API create and research routes call the coordinator.
- [ ] **Step 4: Run** the research, describe, draft and API tests; expect PASS.
- [ ] **Step 5: Gate and commit** (`refactor: the research chains live in the RunCoordinator`).

### Task 3: The review chains, the fix loop, the fix-accept and decisions chains

**Files:**
- Modify: `runner.py` (`start_review` and its routing to `_build_then_review`, `_consistency_then`, `_execute_then_review`, `_review_then_fix`; `review_after_fix`; `_run_fix`, `_run_next_review`; the `service.on_decisions_pending(self._decisions_left)` registration), `fix_loop.py` (its `fix` and `review` hooks come from the coordinator), `coordinator.py`, `documents.py` (review route; the suggestion-accept route that calls `review_after_fix`)
- Test: the tests of these chains today (grep `start_review`, `review_after_fix`, `FixLoop`, `on_decisions_pending` in packages/meridian-core/tests and apps/meridian-api/tests), moved to the coordinator

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces: `DraftRunner.prepare_review(self, document_id) -> PreparedReview` (frozen dataclass: `run: RunRow`, `kind: Literal["builder", "consistency", "executor", "review-fix", "review"]`, `sources` — whatever today's `start_review` computes before it schedules); `DraftRunner.run_fix_step(document_id, findings) -> RunRow | None` and `DraftRunner.run_next_review(document_id) -> RunRow | None` (today's `_run_fix` / `_run_next_review`, public steps); `RunCoordinator.start_review(document_id) -> RunRow`, `RunCoordinator.review_after_fix(suggestion_id) -> RunRow | None`; the coordinator registers `service.on_decisions_pending` and calls the current runner's decisions step; the chain functions moved unchanged into the coordinator; `FixLoop(service, fix=..., review=...)` built by the coordinator with hooks that call `self.runner` at each call.

- [ ] **Step 1: Failing tests:** the existing chain tests now call the coordinator; plus `test_a_swap_during_a_review_fix_loop_runs_the_next_round_on_the_new_runner`, `test_review_after_fix_starts_on_the_current_runner`, `test_the_decisions_callback_uses_the_current_runner`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the review, plan, consistency, builder, executor, decisions and API tests; expect PASS.
- [ ] **Step 5: Gate and commit** (`refactor: the review chains live in the RunCoordinator`).

### Task 4: The architecture test and the docs

**Files:**
- Create: `packages/meridian-core/tests/architecture/test_chains_in_coordinator.py`
- Modify: a component doc for the coordinator (`docs/components/run-coordinator.md`, short: what it owns, the swap, the known issue of in-memory handoffs), `docs/RUNBOOK.md` if it names the runner's shutdown, `CHANGELOG.md`

**Interfaces:**
- Consumes: Tasks 1–3.

- [ ] **Step 1: Write the test:** a checker function parses Python source with `ast` and reports (a) a function whose name starts with `_then_` or contains `_then_`, (b) a `start_*` method of the runner that awaits another `start_*` method, (c) a call to `runner.start_prd`, `runner.start_research` or `runner.start_review` in `apps/meridian-api/src/meridian/adapters/api/documents.py` (it must call the coordinator). One test runs it on `runner.py`, the step modules (`review.py`, `research_run.py`, `verbs.py`, `revise.py`, `fix_loop.py`) and `documents.py` and expects no report; a second test runs it on an inline fixture source (a class with a `_then_draft` method, and a route calling `deps.runner.start_review`) and expects both reports.
- [ ] **Step 2: Run** both tests; expect PASS (the fixture test proves the checker fails on a chain).
- [ ] **Step 3: Docs.**
- [ ] **Step 4: Gate and commit** (`test: chains live only in the RunCoordinator; docs`).

### Task 5 (after PR #136 is on `main`): the `rule` chain

**Files:**
- Rebase the branch on `main`; modify `runner.py` (#136's `_then_rule`, the chaining part of `start_research_check`, `start_research_step`, `choose_research`), `coordinator.py`, `documents.py` (#136's choice route and the child start)
- Test: #136's `test_research_modes.py`, moved to the coordinator

**Interfaces:**
- Produces: `RunCoordinator.start_research_step(document_id) -> RunRow | None`, `RunCoordinator.choose_research(...)` (same signature as the runner's), the `rule` chain in the coordinator; when the check ends it reads `self.runner`'s research mode: `rule` → the research (as today), `assisted` or `ask` → nothing.

- [ ] **Step 1: Failing tests:** #136's tests through the coordinator; plus `test_a_swap_to_assisted_during_a_rule_check_starts_no_research`.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `test_research_modes.py`, the research tests, the API tests and the architecture test; expect PASS.
- [ ] **Step 5: Gate and commit** (`refactor: the rule chain lives in the RunCoordinator`).
