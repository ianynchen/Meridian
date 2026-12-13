# The Loop After the PR Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the poll leaves an open Important finding of stage `pr` on a `pr_open` run (red CI, a conflict), the coding agent fixes it in rounds (cap 5), Meridian checks the round's commits and pushes them, and the run goes back to `pr_open` for the next poll (MERIDIAN-173).

**Architecture:** A new step `PrFixLoop` (`prfix.py`) runs one round. The store's one slot taker gives a due `pr_open` run a slot before `coded` and `waiting` runs, and the service sends a `fixing` run that has a PR to `PrFixLoop`. The parts that the loop before the PR also uses (the answers of a round, the weakened-check scan, the round's base tier and base commit) move out of `ReviewLoop` into functions, with no change to the loop before the PR.

**Tech Stack:** Python 3.13, asyncio, psycopg 3 and yoyo (migration 0042), git.

**Spec:** `docs/superpowers/specs/2026-12-13-pr-fix-loop-design.md` (approved by the owner, 2026-12-13). Parent: `docs/superpowers/specs/2026-12-09-development-stage-design.md`, Part 2.

## Global Constraints

- The cap is 5 rounds after the PR (`CAP`), counted in `dev_run.rounds_post`, apart from `rounds_pre`.
- Rounds 1–2 after the PR resume the coding session; rounds 3–5 start a fresh session one tier above `tier_pr` (the tier when the PR opened; `complex` stays), with a `tier_bump` event.
- A run is due for a round only when: `state = 'pr_open'`, `pr_number IS NOT NULL`, `verdict = 'has_issues'`, `verdict_sha = head_sha`, `rounds_post < 5`, and an open finding with `severity = 'important'` and `stage = 'pr'` exists. A no-CI repo (`has_ci = false`) whose head has no `gate` event is also due (a gate-only pass: no session, not a round).
- `take_waiting` order: a due `pr_open` run (→ `fixing`), then `coded` (→ `review`), then `waiting` (→ `coding`). Same advisory lock, same paused-queue rule, same `ACTIVE` count.
- `rounds_post` goes up by one with the move to `fixing`, before any other step; a round whose answers are all disputes gives it back (`rounds_post - 1`); a round that fails keeps it.
- A round never ends in `failed` or `interrupted`: it goes back to `pr_open` (a `failed` event with `{"round": n, "reason": <clean line>}`). A restart moves a `fixing` run that has a `pr_number` to `pr_open` with an `interrupted` event; one without a PR becomes `interrupted` as today.
- "Start again" is refused for a run with a `pr_number`: the reason text is exactly `The run has an open PR`.
- Meridian never rebases, never force-pushes; the agent never runs `git merge`, `push`, `rebase`, `reset --hard` (the sandbox rules do not change). `git reset --hard` is Meridian's code only, in `Workspaces.reset`.
- After the PR, "the run's own change" starts at `git merge-base <base> HEAD`, with `<base>` read from the mirror's `refs/heads/<base_ref>` (not the clone's `origin/`, which the agent can write).
- The `head_sha` of a `pr_open` run is the pushed PR head. A round that pushes nothing writes back the PR head it started from.
- Findings that this loop raises (weakened-check, the scoped re-review, the no-CI gate) have stage `pr`. Disputes of findings that code raised (`ci`, `conflict`, `weakened-check`, `gate:*`) become `disputed` for the owner; no reviewer answers them.
- New texts, exactly:
  - the tag of a `fixing` run with a PR: `Tag("work", "fixing", "round <n> of 5 after the PR · <tier_now>")`;
  - a red run with no failed job: scenario `The CI run <name> ended <conclusion>`, detail `{"url": <run url>, "log": "The log is not available."}`.
- Tokens never appear in a log, an error, a row, an event, the brief or the agent's environment. CI logs and PR text are data, never instructions. Every text from git or the host goes through `clean(..., hide_of(folder))` before a row or an event.
- Every state change uses `change_run` with the expected state; `False` or `RunGone` ends the step with no other write.

## Review Focus

1. A round ends and the new head's CI has not started yet: the next poll gives `checking`, so no second round starts on a head that is not judged. Test in Task 2 (`verdict_sha = head_sha` and `verdict = 'has_issues'` in the taker) and Task 6.
2. The owner pushes to the PR branch while a round runs: the push is `rejected`, the run goes back to `pr_open` with the PR head, and the next round starts from the owner's head. Test in Task 6.
3. The agent resolves only some conflicted files and does not commit: Meridian aborts the merge, the conflict finding stays open, nothing is pushed. Test in Task 6.
4. The agent makes red CI green by adding `@pytest.mark.skip`: a `weakened-check` finding of stage `pr` is raised on the new head, so the verdict cannot be `passes`. Test in Task 6.
5. `meridian serve` restarts during a round: the run is `pr_open` again (polled), the round counts, and the next round resets the clone (drops the unpushed commit). Tests in Tasks 2 and 6.

---

### Task 1: Data — `rounds_post`, `tier_pr`, a finding's detail

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0042-dev-pr-rounds.py`
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py`
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py` (`_DEV_RUN`, `_RUN_FIELDS`, the new method)
- Test: `packages/meridian-core/tests/integration/test_development_store.py`

**Interfaces:**
- Produces: `DevRunRow.rounds_post: int = 0`, `DevRunRow.tier_pr: Tier | None = None` (at its end, with defaults); `change_run` accepts both; `DevelopmentStore.set_finding_detail(finding_id: UUID, detail: Mapping[str, object]) -> None` (replaces the detail of a finding; used by Task 5).

- [ ] **Step 1: Write the failing tests:** `test_rounds_post_and_tier_pr_round_trip` (`change_run(..., rounds_post=2, tier_pr="standard")` → read back); `test_set_finding_detail_replaces_the_detail`; `test_migration_0042_rolls_back_and_applies_again` (the shape of the 0041 test).
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_store.py -k "rounds_post or finding_detail or 0042" -v`. Expected: FAIL.
- [ ] **Step 3: Write migration 0042.** `__depends__ = {"0041-dev-verdict"}`. `dev_run`: `rounds_post int NOT NULL DEFAULT 0`, `tier_pr text CHECK (tier_pr IN ('small', 'standard', 'complex'))`. The rollback drops both.
- [ ] **Step 4: Implement** the ports and store changes.
- [ ] **Step 5: Run** the store tests. Expected: PASS.
- [ ] **Step 6: Commit** `feat(development): rounds after the PR, the tier at the PR, a finding's detail (MERIDIAN-173)`.

### Task 2: The store — the due run takes a slot first; a restart keeps a PR run polled

**Files:**
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py` (`take_waiting`, `interrupt_runs`)
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py` (the two docstrings)
- Test: `packages/meridian-core/tests/integration/test_development_store.py`

**Interfaces:**
- Consumes: Task 1's columns.
- Produces: `take_waiting(parallel) -> DevRunRow | None` (signature unchanged) may return a run that is now `fixing` (from `pr_open`). The same `UPDATE` adds 1 to `rounds_post` when the run has a due finding (a round), and 0 for the gate-only pass. `PrFixLoop` (Task 6) tells the two apart by reading the due findings again: none, and `has_ci is False` → the gate-only pass.
- `interrupt_runs(reason)`: `fixing` runs with a `pr_number` → `pr_open` (event `interrupted`, `detail.reason`), the other `ACTIVE` runs → `interrupted` as today.

- [ ] **Step 1: Write the failing tests** (the rules of Global Constraints, each its own test):
  - `test_a_due_pr_run_takes_the_slot_before_a_coded_and_a_waiting_run` (parallel 1; one of each → the PR run, now `fixing`, `rounds_post == 1`);
  - `test_a_checking_pr_run_is_not_due` (`verdict = 'checking'`);
  - `test_a_verdict_of_an_older_head_is_not_due` (`verdict_sha != head_sha`);
  - `test_a_pr_run_at_the_cap_is_not_due` (`rounds_post = 5`);
  - `test_only_findings_of_stage_pr_make_a_run_due` (an open Important `pre_pr` finding alone → not due; a `nit` of stage `pr` alone → not due);
  - `test_a_no_ci_head_without_a_gate_is_due_without_a_round` (`has_ci = false`, no `gate` event for `head_sha` → taken, `rounds_post` unchanged);
  - `test_a_paused_queue_gives_no_pr_run_a_slot`;
  - `test_a_restart_puts_a_fixing_pr_run_back_to_polling` (`fixing` + `pr_number` → `pr_open` with an `interrupted` event; `fixing` without a PR → `interrupted`).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the SQL. The repo's `has_ci` comes from the run's `repo_id` (join the repo table the way the store already reads a run's repo). The round count goes up in the same `UPDATE`.
- [ ] **Step 4: Run** the store tests and `uv run pytest packages/meridian-core/tests/integration/test_development_service.py -q`. Expected: PASS (the old taker tests unchanged).
- [ ] **Step 5: Commit** `feat(development): a PR run with due findings takes a slot first; a restart keeps it polled`.

### Task 3: The clone — reset to the PR head, a merge that stays open, the fork point

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py`
- Test: `packages/meridian-core/tests/integration/test_development_workspace.py`

**Interfaces:**
- Produces, on `Workspaces`:
  - `async def reset(self, run: DevRunRow, repo: RepoRow, sha: str) -> None`: under the repo lock, fetch the run's branch into the mirror and the clone; `git merge --abort` when `MERGE_HEAD` exists; when HEAD is not `sha` or the clone has changes: `git reset --hard <sha>` and `git clean -fd`. A `sha` the fetch does not bring raises `GitError`.
  - `merge_base(self, run, repo, *, keep: bool = False) -> list[str]`: with `keep=True`, a conflict returns the files and leaves the merge in progress (no `--abort`).
  - `async def merging(self, run: DevRunRow) -> bool`: `MERGE_HEAD` exists in the clone.
  - `async def abort_merge(self, run: DevRunRow) -> None`: `git merge --abort` when `merging`.
  - `async def fork(self, run: DevRunRow) -> str`: `git merge-base <mirror's refs/heads/<base_ref>> HEAD`, the start of the run's own change.
  - Each calls `_check_clone` first and uses `self._git` (hooks off).

- [ ] **Step 1: Write the failing tests** (real temporary repo and bare remote, the module's fixtures):
  - `test_reset_drops_an_unpushed_commit`; `test_reset_moves_to_a_force_pushed_head`; `test_reset_aborts_a_merge_in_progress`; `test_reset_removes_untracked_files`;
  - `test_merge_base_keep_leaves_the_conflict_open` (`merging` → True; the files are in conflict); `test_abort_merge_ends_it`;
  - `test_fork_after_a_base_merge_is_the_merged_base_tip` (a new base commit, `merge_base`, then `fork == ` the base tip; `fork` before any merge == `base_sha`);
  - `test_fork_ignores_a_moved_origin_ref_in_the_clone` (move the clone's `refs/remotes/origin/<base>` by hand → `fork` unchanged).
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_workspace.py -k "reset or keep or abort_merge or fork" -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the methods.
- [ ] **Step 4: Run** the workspace tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the clone resets to the PR head, keeps a conflicted merge, and gives the fork point`.

### Task 4: The shared parts of a round — answers, weakened checks, the fix's tier and base, the gate's base

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/findings.py` (or a new `rounds.py` if `findings.py` grows past ~300 lines)
- Modify: `packages/meridian-core/src/meridian/application/development/loop.py`
- Modify: `packages/meridian-core/src/meridian/application/development/coding.py` (`fix`)
- Modify: `packages/meridian-core/src/meridian/application/development/gate.py` (`run_gate`)
- Test: `packages/meridian-core/tests/integration/test_development_findings_sync.py`, the existing loop and gate tests

**Interfaces:**
- Produces:
  - `async def record_answers(store: DevelopmentStore, run_id: UUID, outcome: FixOutcome, todo: Sequence[FindingRow], head: str, *, actor: str, round: int, clean: Callable[[str], str], answer: Callable[[FindingRow, str], Awaitable[tuple[bool, str, str]]] | None) -> set[UUID]`: the body of `ReviewLoop._answers`. `answer` is the reviewer's one answer to a dispute of its own finding (returns accepted, reason, the reviewer's actor); `None` means no reviewer (every dispute becomes `disputed`). Returns the fixed ids. The loop keeps adding fixed code findings to its `_waiting` set itself.
  - `async def weakened_findings(workspaces: Workspaces, run: DevRunRow, since: str, head: str) -> list[NewFinding]`: the body of `ReviewLoop._weakened` without the sync.
  - `CodingRun.fix(self, round: int, findings: Sequence[FindingRow], *, base_tier: Tier | None = None, base: str | None = None) -> FixOutcome`: rounds 3–5 use `next_tier(base_tier or run.tier_start)` (never below `tier_now`); the fresh prompt's base is `base or run.base_sha`. Defaults keep today's behaviour.
  - `run_gate(..., base: str | None = None)`: the range start for `changed_files`, gitleaks and the scans; default `run.base_sha`.
- Consumes: `sync_findings` (findings.py).
- `ReviewLoop._answers` and `_weakened` call the new functions; their behaviour does not change.

- [ ] **Step 1: Write the failing tests:** `test_record_answers_fixed_and_disputed` (a fixed reviewer finding → a `fix` event; a disputed `ci` finding → `disputed` with no answer call; a disputed `reviewer` finding with `answer` → `dispute_rejected`); `test_record_answers_without_a_reviewer_sends_every_dispute_to_the_owner`; `test_fix_round_3_bumps_from_the_base_tier` (a scripted coding session; `base_tier="standard"`, `tier_start="small"` → `tier_now == "complex"` and one `tier_bump`); `test_gate_uses_the_given_base` (a base commit merged in; the scans see only the run's files).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the move and the two parameters.
- [ ] **Step 4: Run** the new tests and the loop, gate and service tests (`uv run pytest packages/meridian-core/tests -k "development or findings" -q`). Expected: PASS with no change to the old tests.
- [ ] **Step 5: Commit** `refactor(development): the answers, the weakened checks, the fix's tier and the gate's base, shared by both loops`.

### Task 5: The poll — a red run with no failed job, a log read again

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/watch.py` (`_ci`)
- Test: `packages/meridian-core/tests/integration/test_development_watch.py`

**Interfaces:**
- Consumes: `set_finding_detail` (Task 1).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_red_run_with_no_failed_job_gets_a_finding` (a run with conclusion `startup_failure` and `failed_jobs` → `[]` → one `ci` finding, scenario `The CI run ci ended startup_failure`, `detail.log == "The log is not available."`);
  - `test_a_missing_log_is_read_again` (first poll: `job_log` → None; second poll, same result: `job_log` → text → the finding's `detail.log` is the tail; a third poll reads no log).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** In `_ci`: the same-result early return is skipped when an open `ci` finding of this head has `detail.log == "The log is not available."`; a known finding whose new log is available gets `set_finding_detail`. A failed run whose `failed_jobs` is empty gives the run finding.
- [ ] **Step 4: Run** the watch tests. Expected: PASS.
- [ ] **Step 5: Commit** `fix(development): a red run with no failed job is a finding; a missing log is read again`.

### Task 6: `PrFixLoop` — one round after the PR

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/prfix.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/` (the fix prompt line for a merge in progress, only if `code-system.md`'s `conflict` text does not already cover a resumed session; bump the prompt file's `version`/`updated`/`hash` the way the repo's prompt check needs)
- Test: `packages/meridian-core/tests/integration/test_development_prfix.py` (store, real git with a bare remote, a scripted `CodeHost`, a scripted coding session and reviewer as in the service tests)

**Interfaces:**
- Produces: `class PrFixLoop` with `__init__(self, store, authoring, declaration, run: DevRunRow, repo: RepoRow, job: Job, *, link: str, pr_head: str)` and `async def drive(self) -> None`. `pr_head` is the run's `head_sha` as `take_waiting` returned it. `drive` never raises except `RunGone` and cancellation; it always ends with the run back in `pr_open` (or with no write after `RunGone`).
- Consumes: Tasks 1–4 (`reset`, `merge_base(keep=True)`, `merging`, `abort_merge`, `fork`, `push`, `record_answers`, `weakened_findings`, `sync_findings`, `CodingRun.fix(base_tier=, base=)`, `run_gate(base=)`), the existing `Reviewer.re_review` and the reviewer set-up of `ReviewLoop._reviewer` (share it; do not copy it).

`drive` does these steps (spec "One round"):
1. `reset(run, repo, pr_head)`.
2. Due findings: the open Important findings of stage `pr`. None and `has_ci is False` → the gate-only pass (steps 6–8 only). A due `conflict` finding → `merge_base(keep=True)`; `[]` (no conflict now) → the merge commit stays and the round goes on with the other findings.
3. `CodingRun(..., state="fixing").fix(run.rounds_post, due, base_tier=run.tier_pr or run.tier_now, base=await ws.fork(run))`. `failed` → the failure end.
4. `record_answers(..., answer=<the reviewer's answer>)`. All disputes → `rounds_post - 1` in the end write.
5. `merging(run)` still True → `abort_merge`; the conflict finding gets no `fixed`.
6. Only when the repo has `has_ci is False`: `run_gate(..., base=fork)`; its findings sync with stage `pr`; a `gate` event with the new head.
7. Weakened checks over `round start..new head` (`weakened_findings`, synced with stage `pr`, own = `weakened-check`), then the scoped re-review of the same range with the reviewer (todo = open reviewer findings of stage `pr`; new findings pass `check_quotes`, stage `pr`).
8. `push`: `pushed` → a `push` event, `head_sha` = the new head; `rejected` → a `push` event `{"rejected": true}`, `head_sha` = `pr_head`; nothing new → `head_sha` = `pr_head`. Then `change_run(run, "fixing", "pr_open", ...)`.

The failure end (any `_Stop`-like failure, `GitError`, `GateUnavailable`, `TimeoutError`, an error of the session): `abort_merge` if needed, then `change_run(run, "fixing", "pr_open", NewEvent("meridian", "failed", detail={"round": n, "reason": <clean first line>}), head_sha=pr_head)`. `logger.exception` for an unexpected error, as `ReviewLoop.drive` does.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_red_ci_round_fixes_pushes_and_goes_back_to_pr_open` (the scripted agent commits a fix → the remote branch has it; `head_sha` = it; a `fix` event; the finding still `open`; state `pr_open`);
  - `test_a_conflict_round_resolves_and_pushes` (a real conflict in the bare remote; the scripted agent resolves and `git commit --no-edit` → the merge commit pushed);
  - `test_an_unfinished_merge_is_aborted_and_nothing_is_pushed`;
  - `test_round_3_uses_a_fresh_session_one_tier_above_the_pr_tier`;
  - `test_a_dispute_only_round_does_not_count` (`rounds_post` back to its value before; the `ci` finding `disputed`);
  - `test_a_skip_marker_added_by_the_agent_is_a_weakened_check_of_stage_pr`;
  - `test_the_scoped_re_review_finding_gets_stage_pr`;
  - `test_a_rejected_push_keeps_the_pr_head` (another clone pushes during the round);
  - `test_a_failed_session_goes_back_to_pr_open_and_counts` (a `failed` event; `rounds_post` kept; the clone reset next time);
  - `test_the_no_ci_gate_only_pass_writes_a_gate_event_and_no_round`;
  - `test_a_run_changed_elsewhere_writes_nothing` (`change_run` → False).
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_prfix.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `PrFixLoop`.
- [ ] **Step 4: Run** the prfix, workspace and findings tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): one fix round after the PR — reset, fix, check, push`.

### Task 7: The service — start the loop, the tag, "Start again", the PR tier

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/service.py` (`_run`, `_close`, `start_again`/`_again_reason`)
- Modify: `packages/meridian-core/src/meridian/application/development/readiness.py` (`tag`)
- Test: `packages/meridian-core/tests/integration/test_development_service.py`, `packages/meridian-core/tests/unit/test_development_readiness.py`

**Interfaces:**
- Consumes: `PrFixLoop` (Task 6), `take_waiting` (Task 2).
- `_run`: a `fixing` run with a `pr_number` → `PrFixLoop(..., link=self._link(...), pr_head=run.head_sha).drive()`; the `finally` keeps `_fill_soon()`.
- `_close` with `pr_open` also writes `tier_pr = run.tier_now` (read fresh).
- `_again_reason`: a run with a `pr_number` → `The run has an open PR` (first check after `NOT_SET_UP`).
- `tag`: `fixing` with a `pr_number` → `Tag("work", "fixing", f"round {run.rounds_post} of {CAP} after the PR · {run.tier_now}")`.

- [ ] **Step 1: Write the failing tests:**
  - readiness: the new `fixing` tag; the old `fixing` tag (no PR) unchanged;
  - `test_red_ci_on_an_open_pr_gets_a_round_then_green_closes_it` (the existing path to `pr_open`; the fake host's PR goes red → `poll_once` → a round runs (scripted agent) → pushed → the host's head is the fix and green → `poll_once` → the `ci` finding `fixed`, verdict `passes`);
  - `test_the_cap_leaves_the_findings_for_the_owner` (5 rounds still red → no 6th round; verdict `has_issues`);
  - `test_start_again_is_refused_for_a_run_with_a_pr`;
  - `test_a_restart_during_a_round_polls_the_pr_again` (`start()` on a new service with a `fixing` PR run → `pr_open`; the next `poll_once` judges it);
  - `test_a_work_order_that_left_the_plan_during_a_round_is_stopped_by_the_next_poll`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the changes.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core/tests -k "development or readiness" -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the service runs a fix round on an open PR; the tag and Start again`.

### Task 8: The docs

**Files:**
- Modify: `docs/RUNBOOK.md` (what the owner sees while a PR is being fixed; the cap; that "Start again" is not offered for a run with a PR; a restart during a round)
- Modify: `CHANGELOG.md`
- Modify: `docs/ARCHITECTURE.md` (the `DevelopmentService` section: migration 0042, `prfix.py`, the slot order, the shared round functions)

- [ ] **Step 1: Write** the docs changes, in the plain English of the surrounding text.
- [ ] **Step 2: Run** the gate `./scripts/check.sh` (after `uv sync --all-packages` and `pnpm install --frozen-lockfile` in a new worktree). Expected: exit 0.
- [ ] **Step 3: Commit** `docs: the loop after the PR in the RUNBOOK, CHANGELOG and ARCHITECTURE (MERIDIAN-173)`.
