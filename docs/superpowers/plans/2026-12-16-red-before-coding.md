# The Check Command Before Coding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Meridian runs the repo's check command on the base commit before a coding session opens, and stops the run when it is red (MERIDIAN-184).

**Architecture:** A new component `basecheck.py` runs the command in the run's clone with the sandbox of the gate (`sandbox.shell`) inside `Workspaces.scratch`. `CodingRun.drive` calls it once, when no session of the run started yet (`base_sha` is None). The result lives in the run's events under one key, `base_check`: `passed`, `skipped` or `failed`. The row, the brief and the page read it from there.

**Tech Stack:** Python 3 (asyncio, dataclasses), git, `srt`, pytest, Postgres for the store tests, FastAPI; Next.js for the pages.

**Spec:** `docs/superpowers/specs/2026-12-16-red-before-coding-design.md`

## Global Constraints

- DEV = `packages/meridian-core/src/meridian/application/development`, TESTS = `packages/meridian-core/tests`, API = `apps/meridian-api/src/meridian/adapters/api`, PLANS = `apps/meridian-web/src/app/projects/[id]/plans`.
- Exact texts:
  - `The check command is red on <base_ref> (<sha7>) before any change: ` + the command in backticks + `, exit <code>`
  - `The check command did not end in <duration> on <base_ref> (<sha7>)`
  - the line under "coding" with no session: `the check command runs on <base_ref> first`
  - the second button: `Start without the check`
  - its refusal on another run: `The run did not stop on the check command`
- The output is the last 40 lines, cleaned as the gate cleans its output (`sandbox.shell(lines=40)`). No local path and no credential in the line or the output.
- The time limit is `time_cap_seconds` of the verb `code`, with its own clock: the session keeps its full time.
- Only the repo's check command runs, never the checks of the plan. A blank check command: no step.
- The gate does not change. No migration. No new run state.
- Test first: write the test, run it, see it fail for the stated reason, then write the code. Put the red output in the report.
- Only `_test` databases. Never print the DSN. Read nothing under `~/.config`. No push by a subagent. Run no command that deletes files; throwaway files stay in the scratchpad.
- Commits: conventional style with `(MERIDIAN-184)` and the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. The check command changes a tracked file (a lock file) or leaves a new file: the session starts on a clean base commit, and the report check does not blame the agent. (Task 2)
2. Meridian stops while the check runs, `main` moves, and the owner presses "Start again": the clone goes to the new `main`, with no file of the stopped check. (Task 1)
3. The failing command prints a path of the run folder or of the owner's home: the line, the event and the page do not show it. (Task 2)
4. A run failed on the check, was started again, and then failed for another reason: the button "Start without the check" is gone. (Task 3)
5. The queue is paused or out of date: the second button is off with the same reason as "Start again". (Task 3)

---

### Task 1: A clone with no session goes to the new base

**Files:**
- Modify: `DEV/workspace.py` (`prepare`)
- Test: `TESTS/integration/test_development_workspace.py`

**Interfaces (produces):** `Workspaces.prepare(run, repo) -> str` keeps its signature. For a folder that exists:
- `run.base_sha` is set: as today (check the clone, repair a marker, keep commits and uncommitted work), and it returns `run.base_sha`.
- `run.base_sha` is None (no session ever opened, so no work of an agent is there): after the check and the repair, it fetches the base branch (`_bring`, under the repo's lock), puts the run's branch on the new head of the base branch (the sha from the mirror, as the first clone does), and leaves a clean tree. Files that git ignores stay. It returns that sha.

The old fallback to the merge base in `prepare` goes away.

- [ ] **Step 1: Write the failing tests** (real git):
  - `test_start_again_with_no_session_goes_to_the_new_base`: prepare; commit in `origin`; leave in the clone a changed `a.txt`, an untracked `x.txt` and an ignored `node_modules/y` (with a `.gitignore` in the first commit of `origin`). Prepare again: the returned sha and the clone's HEAD are the new commit, the branch is `meridian/w1`, `state(...).dirty == ()`, `x.txt` is gone, `node_modules/y` is there.
  - `test_start_again_after_a_stop_in_the_check_goes_to_the_new_base`: enter `scratch(run, base, [], wait=…)` with `__aenter__` only (a hard stop), change `a.txt`, commit in `origin`, prepare with new `Workspaces`: HEAD is the new commit, the tree is clean, no marker.
  - `test_start_again_keeps_the_commits` (exists): its second `prepare` now gets `replace(run, base_sha=base)`, as the service gives it after a session; the other assertions stay.
- [ ] **Step 2: Run them.** `uv run pytest TESTS/integration/test_development_workspace.py -k start_again -q`. Expected: the two new tests fail, because the returned sha is the old commit.
- [ ] **Step 3: Change `prepare`.**
- [ ] **Step 4: Run the whole file.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: a run with no session starts again on the new base (MERIDIAN-184)`.

### Task 2: The step, and the stop

**Files:**
- Create: `DEV/basecheck.py`
- Modify: `DEV/coding.py` (`Outcome`, `drive`, `_duration`), `DEV/service.py` (`_settle`), `DEV/readiness.py` (`tag`), `DEV/sandbox.py`
- Test: create `TESTS/integration/test_development_base_check.py`; modify `TESTS/unit/test_development_readiness.py`

**Interfaces:**
- Consumes: `Workspaces.prepare` of Task 1; `sandbox.shell`, `sandbox.exe`, `sandbox.clean_output`; `Workspaces.scratch(run, head, [], wait=deadline)`, `srt_settings`, `uses_gradle` (it needs the run with its `base_sha` filled).
- Produces:
  - `basecheck.RedBase(reason: str, output: str)`, a frozen dataclass; `output` is `""` after the time limit.
  - `async def base_check(run: DevRunRow, command: str, workspaces: Workspaces, settings: DevelopmentSettings, *, hide: Sequence[str], cap: float | None) -> RedBase | None`: None when the command exits 0. `cap` None means no limit (`NO_CAP` as in `loop.py`; move it to `sandbox.py` if the import needs it). A missing `srt` raises `GateUnavailable`, as in the gate.
  - `_duration` moves from `coding.py` to `sandbox.py` as `duration(seconds)`, used by both.
  - `Outcome.red_base: RedBase | None = None`. `drive` returns `Outcome("failed", reason, None, red_base=…)` and opens no session.
  - `CodingRun.base_check: Literal["passed", "skipped"] | None`, None when the step did not run in this start. The `started` event of the session gets `detail["base_check"]` when it is not None.
  - The `failed` event of `_settle`: `{"reason": …, "base_check": "failed", "output": …}` for a red base; as today for each other failure.
  - `tag`: a `coding` run with `base_sha` None gives `Tag("work", "coding", "the check command runs on main first")` (with its `base_ref`).

The step runs in `drive` after `prepare`, only when the run had no `base_sha` at its start and the check command is not blank.

- [ ] **Step 1: Write the failing service tests** in the new file. It takes the fixtures of `test_development_service.py`, as `test_development_presses.py` does. The fake `srt` runs each command for real (`shift 2; exec "$@"`), each repo of `remotes` gets a committed `check.sh`, and the confirmed command is `sh check.sh`.
  - `test_a_red_base_stops_the_run_before_a_session`: `check.sh` prints 50 numbered lines, then the path of its clone and `/Users/bob/x`, and exits 1. After the wave: `engine.sessions == []`; the state is `failed`; `run.error` is the exact text with `main`, the 7-character sha and `exit 1`; `run.base_sha is None`; the last event is `failed` with `base_check == "failed"`; its `output` has 40 lines and holds neither `/Users/bob` nor the run folder; the slot is free (a second work order of the wave is not blocked).
  - `test_a_green_base_opens_the_session_on_a_clean_clone`: `check.sh` appends to the tracked `README.md`, writes `left.txt` and `ignored/dep`, exits 0. At the first turn of the session: `git status --porcelain` is empty, HEAD is the base commit, `ignored/dep` is there. The `started` event of the session has `base_check == "passed"`. The run goes on to `pr_open`.
  - `test_a_repaired_base_is_checked_again`: red; then a commit on the remote's `main` makes it green; `start_again`: the session opens, and `run.base_sha` is the new commit.
  - `test_a_run_with_a_session_is_not_checked_again`: the first session fails (no valid report); `check.sh` counts its runs in a file outside the clone; `start_again`: the count of runs before a session stays 1.
  - `test_the_check_has_its_own_time_limit`: `Limits(time_cap_seconds=2.0, …)` and `check.sh` sleeps 30 s: `failed` with `The check command did not end in 2 seconds on main (<sha7>)`, output `""`, and the clone is clean.
  - `test_no_check_command_no_step` and `test_no_srt_fails_before_the_coding` (no `srt` on `PATH`: the error names `srt`, and no session opened).
- [ ] **Step 2: Write the failing unit test** for `tag`: `base_sha` None gives the line with `main`; with a `base_sha`, the lines of today. Correct the old `coding` cases to have a `base_sha`.
- [ ] **Step 3: Run both files.** Expected: the red-base test fails because a session opened.
- [ ] **Step 4: Write `basecheck.py`, then the changes in `coding.py`, `service.py` and `readiness.py`.**
- [ ] **Step 5: Run** the two files and `TESTS/integration/test_development_service.py`, `test_development_gate.py`, `test_development_presses.py`. Expected: all pass. An old test may change only where it read the tag of a run with no session; say which in the report.
- [ ] **Step 6: Commit** `feat: the check command runs on the base before the coding (MERIDIAN-184)`.

### Task 3: "Start without the check", and the brief

**Files:**
- Modify: `DEV/service.py` (`start_again`, `_row`, `OrderView`), `DEV/coding.py` (`drive`, `read_brief`), `DEV/brief.py` (`brief`, `brief_parts`, `_checks`), `API/development.py`, `API/schemas.py`, `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (both generated, see `scripts/check.sh`)
- Test: `TESTS/integration/test_development_base_check.py`, `TESTS/unit/test_development_brief.py`, `apps/meridian-api/tests/test_development_api.py`

**Interfaces:**
- Consumes: the event key `base_check` and `CodingRun.base_check` of Task 2.
- Produces:
  - `DevelopmentService.start_again(run_id, actor, *, skip_check: bool = False)`. With `skip_check`, a run whose last `failed` event has no `base_check` is refused with `The run did not stop on the check command`. The `again` event gets `{"base_check": "skipped"}`.
  - `drive` skips the step when the newest `again` event has `base_check == "skipped"`; `CodingRun.base_check` is then `"skipped"`. A later plain "Start again" of a run that still has no session does the step again.
  - `OrderView.skip_check: bool`: the run is `failed` and its newest `failed` event has `base_check == "failed"`. The button's on/off and reason are those of `again`.
  - `POST …/runs/{run_id}/again` takes an optional body `AgainIn {skip_check: bool = False}`; no body works as today. `DevelopmentRunOut.skip_check: bool`.
  - `brief` and `brief_parts` get `base_check: Literal["passed", "skipped"] | None = None`. `_checks` adds one line directly after the line of the check command:
    - `passed`: `It passed on the base commit before you started. A failure now comes from your change.`
    - `skipped`: `The owner started this work order without a green check on the base commit. It must be green at the end of your work.`
    - None, or no check command: no line.
  - `drive` of a run that already had a session (its step does not run) takes the value from the newest `started` event that has `base_check`.

- [ ] **Step 1: Write the failing tests.**
  - `test_start_without_the_check_opens_the_session`: red base, then `start_again(skip_check=True)`: the session opens, `brief.md` has the `skipped` line, the `again` event has the actor and `base_check == "skipped"`, and `run.base_sha` is the present head of `main`.
  - `test_the_gate_still_needs_a_green_check`: after it, `check.sh` is still red and the agent does not repair it: the gate raises `gate:check`.
  - `test_skip_is_refused_on_another_failure` (the exact text), and the same run's row has `skip_check is False`.
  - `test_the_button_goes_after_another_failure`: red base, then skip, then the session fails: the row has `skip_check is False`.
  - `test_the_button_is_off_with_the_reason_of_start_again`: red base and a paused queue: `skip_check is True`, `again.on is False`, `again.why == "Development is paused"`, and the press is refused with it.
  - `test_the_brief_says_that_the_check_passed`, also after a session that failed and "Start again".
  - Unit: the three forms of `_checks`.
  - API: `again` with no body still gives 409 for a run that waits; with `{"skip_check": true}` on a run that failed for another reason, 409 with the exact text.
- [ ] **Step 2: Run them.** Expected: they fail, because `skip_check` is unknown.
- [ ] **Step 3: Write the code; generate the API types.**
- [ ] **Step 4: Run** the new file, the API tests and the brief's tests. Expected: all pass.
- [ ] **Step 5: Commit** `feat: start a work order without the check on the base (MERIDIAN-184)`.

### Task 4: The pages, the RUNBOOK and the live test

**Files:**
- Modify: `PLANS/Development.tsx` (`again`, `DevCell`), `PLANS/WorkQueue.tsx` (`onAgain`), `PLANS/work/[workOrder]/page.tsx` (`Head`), `apps/meridian-web/src/lib/workOrder.ts`, `docs/RUNBOOK.md`, `docs/superpowers/specs/2026-12-09-development-stage-design.md` (one line in "The flow of one work order")
- Create: `TESTS/live/test_base_check_live.py`
- Test: `apps/meridian-web/src/lib/workOrder.test.ts`

**Interfaces:**
- Consumes: `DevelopmentRunOut.skip_check`, the body `{skip_check}`, and the `failed` event's `detail.base_check` and `detail.output`.
- Produces: `baseCheckOutput(v: WorkOrder): string | null`: for a `failed` work order, the `output` of its newest `failed` event when `base_check` is `failed` and the output is not blank; else null.

The row: after "Start again", the second small button `Start without the check` with the work order id for screen readers, shown only with `skip_check`, off when `again` is off, and described by the same reason. The work order page: under the facts, the heading `The output of the check command` and the text in the `<pre>` form that the page uses for the run of a proof, with a scroll inside the block on a phone width.

Use the `impeccable` skill for the two page changes. Make screenshots of the row and the page (light, dark, 390 px wide) and look at them.

- [ ] **Step 1: Write the failing test** of `baseCheckOutput`: a red base; a later failure with no `base_check` (events are newest first); a run that is not `failed`; a blank output.
- [ ] **Step 2: Run it** (`pnpm test` in `apps/meridian-web`). Expected: the helper does not exist.
- [ ] **Step 3: Write the helper and the two page changes; type check, lint, tests.**
- [ ] **Step 4: Screenshots.** Put the paths in the report.
- [ ] **Step 5: RUNBOOK.** A section "The check command before the coding (MERIDIAN-184)": when it runs, the two lines, the two buttons with the two cases of the second one, the time limit, the known limits of the spec. Correct the row `failed` of the state table and the text of "Start again" (a run with no session gets the new base).
- [ ] **Step 6: The live test.** Real `srt`, real git, the real store, the fake engine (no model is called): a small Python repo with one red test and `python3 -m unittest` as its command: no session opens and the output names the test. Then the test is repaired on `main`, "Start again": the session opens. It follows the gate of the other live tests (`MERIDIAN_RUN_AGENT_LIVE`). Do not run it; the controller runs it.
- [ ] **Step 7: Commit** `feat: the pages show a red check before the coding (MERIDIAN-184)`.

## After the tasks

The controller runs the full gate and the live test, then the final review of the whole branch, one fix wave, and the PR.
