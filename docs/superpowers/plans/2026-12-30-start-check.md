# Start Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After each wave, Meridian starts the app of each changed repo on the present `main`, and a red start holds the next wave.

**Architecture:** A repo gets an optional start command next to its check command. A pure module decides from the rows which repos are due and why a wave waits. The development service makes the check rows in its present step, runs one at a time in the sandbox of the base check, and gives the reason to `start_reason`, the Plans page and the Projects page.

**Tech Stack:** Python 3, pytest, PostgreSQL (`_test` database), `srt`, Docker Compose, Next.js, Meridian prompt files.

**Spec:** `docs/superpowers/specs/2026-12-30-start-check-design.md`

## Global Constraints

- Test first: see each new test fail for the right reason before the code.
- One responsibility per file. `startcheck.py` is pure: no store, no clock, no I/O.
- A repo with no start command: nothing in Meridian changes for it.
- With the barrier closed (the middle of a wave) no repo is due, and no reason, button or project step changes.
- One start check at a time in one Meridian, the oldest first. It takes no slot of the coding runs.
- Docker and local ports only through `Job.access(id)`; containers go through `Job.clean(id)`; the folder through `Workspaces.remove(id)`: also after an error and a cancel.
- No output or reason leaves the sandbox code without `clean` / `clean_output`.
- No limit of our own: the time limit is that of the verb `code`.
- Texts, exact: `Meridian starts shop on main first`; `shop does not start on main (abc1234)`; `Docker and local services in runs is off (Settings).`; Projects page `Repair main: shop does not start`. The branch name is that of the repo.
- Prompt files that change: new `version`, `updated: 2026-12-30`, `hash` = first 12 characters of the sha256 of the body without trailing newlines.
- English in prompts, docs, pages and messages is ASD-STE100. Web work goes through impeccable.
- Versions: Core 0.41.0, API 0.21.0, web 0.28.0, with `uv.lock`; CLI 0.18.2 only when its code changes.
- Only `_test` databases. Read and list nothing under `~/.config`. Run no command that deletes files. Start each test run through the given `run.sh`.

## Review Focus

- A work order added to a wave that already has merges: it starts as today, and nothing blocks. (Task 2, Task 3)
- "Check again" is pressed, then Meridian restarts: the check runs again, and the next wave does not start on a red `main`. (Task 3)
- The start command ends, but its server lives on in the background: the next check finds the port free. (Task 7)
- A start command that never ends (`npm start`): red at the time limit, with its output. (Task 2)
- The owner clears the start command, or removes the repo, while its check is red: the hold ends, and the pages load. (Task 2, Task 3)

---

### Task 1: The start command and the check rows in the store

**Files:** create migration `0060-start-check.py`; modify `application/ports.py` (`RepoRow`, `SystemStore.confirm_check`), `application/development/ports.py`, `adapters/store/store.py`, `application/systems/repos.py` (`confirm_check`). Tests: `test_systems_store.py`, `test_systems_service.py`, `test_development_store.py`, the migration tests.

**Interfaces, produces:**
- `RepoRow.start_command: str | None = None`, `RepoRow.start_confirmed_at: datetime | None = None`.
- `confirm_check(repo_id: UUID, command: str, has_ci: bool, start_command: str | None = None) -> RepoRow` in the store and the service. Blank becomes None. More than one line: `ValueError("Give the start command in one line")`. `start_confirmed_at` changes only when `start_command` changes; None with no command.
- In `development/ports.py`: `StartState = Literal["waiting", "running", "passed", "red", "skipped", "interrupted"]` and
  `StartCheckRow(id, tdd_id, repo_id, state, sha, reason, output, actor, skipped_by, created_at, started_at, ended_at)`.
- `DevelopmentStore`: `start_checks(tdd_id) -> list[StartCheckRow]` (oldest first); `add_start_check(tdd_id, repo_id, actor) -> StartCheckRow | None` (None when that TDD and repo has a `waiting` or `running` one: a partial unique index); `take_start_check() -> StartCheckRow | None` (the oldest `waiting` of a TDD that is not paused becomes `running`, None while one is `running`); `end_start_check(id, state, *, sha, reason, output) -> None`; `skip_start_check(id, actor) -> bool` (only from `red`). `interrupt_runs` also makes each `running` check `interrupted`, in the same transaction; its count stays that of the runs.
- `update_repo` with a new URL clears both start fields.

- [ ] **Step 1:** failing tests: each method above with its edge named in brackets; two takes at once give one row; a second confirm with the same start command keeps `start_confirmed_at`; the migration goes up and down.
- [ ] **Step 2:** run them, see them fail. **Step 3:** build. **Step 4:** green, with `mypy` and the store tests. **Step 5:** commit `feat: the start command of a repo and its checks in the store (MERIDIAN-293)`.

### Task 2: The rule, and one start check in the sandbox

**Files:** create `development/startcheck.py`, `development/startrun.py`; modify `development/basecheck.py`, `development/workspace.py` (a `Clone` protocol with `id`, `base_ref`, `base_sha`, `branch` in place of `DevRunRow` where only these are read). Tests: create `tests/unit/test_startcheck.py`, `tests/integration/test_startrun.py`; the present base check tests stay green with no change.

**Interfaces, consumes:** Task 1 rows. **Produces:**

```python
# startcheck.py, pure
@dataclass(frozen=True)
class RepoStart:
    """`check`: the last row of the TDD and repo, None when it was never made. `due`: Meridian makes a new one."""
    repo: RepoRow
    check: StartCheckRow | None
    due: bool

def barrier_open(orders: Sequence[Order], lowest: int | None) -> bool
def repo_starts(repos: Sequence[RepoRow], runs: Sequence[DevRunRow], checks: Sequence[StartCheckRow], *, open: bool) -> tuple[RepoStart, ...]
def wait_reason(starts: Sequence[RepoStart]) -> str | None   # a Step when a check is red

# basecheck.py
async def in_clone(clone: Clone, command: str, workspaces, settings, *, hide, cap, access, keep_output: bool = False) -> tuple[int | None, str]
# the exit code (None: the time limit) and the cleaned last 40 lines; base_check uses it and keeps its texts

# startrun.py
@dataclass(frozen=True)
class StartResult:
    state: Literal["passed", "red"]
    sha: str | None
    reason: str | None
    output: str
async def run_start(check: StartCheckRow, repo: RepoRow, job: Job) -> StartResult
```

`barrier_open`: `lowest is None`, or no order of wave `lowest` has a run. `repo_starts` gives each repo with a start command and a check or a due merge. Due only with `open`: the last check is `interrupted`, or a `merged` run of the repo has `ended_at` after both `start_confirmed_at` and the `created_at` of the last check. `wait_reason`: only with an open barrier (the caller gives `starts` of an open one): a red check first, then due, waiting or running.

`run_start` makes the clone with `Workspaces.prepare` (branch `meridian/start-<first 8 of the id>`), runs the command, and always ends with `job.clean(id)` and `workspaces.remove(id)`. Any `GitError`, `OSError` or `GateUnavailable` is `red` with its first clean line. Reasons: `exit 7`; `it did not end in 60 minutes`; and, when the command had no local ports, the sentence on the switch after it. After a red check with Docker: the last 40 lines of `docker compose -p <project> logs --no-color --tail 40`, from a new `LocalServices.logs(run_id) -> str` that never raises, cleaned, after the output.

- [ ] **Step 1:** failing unit table for `repo_starts` and `wait_reason`: no command; merged before and after the confirmation; merged before and after the last check; passed, skipped, red, waiting, running, interrupted; the barrier closed; the repo is gone; two repos, one red and one running → the red one.
- [ ] **Step 2:** failing integration tests with a fake `srt` as in `test_development_base_check.py`: green gives `passed` and the sha of the present `main`; exit 7 gives `red` and the output; the time limit keeps the output; a clone error is `red`; the folder is gone and `clean` was called in each case, also after a cancel.
- [ ] **Step 3:** build. **Step 4:** green, with the base check, workspace and local services tests. **Step 5:** commit `feat: the rule and the run of a start check (MERIDIAN-293)`.

### Task 3: The service holds the next wave

**Files:** modify `development/service.py`, `development/readiness.py` (`start_reason(..., starts: str | None = None)`: after `OUT_OF_DATE`, before the wave reasons), `development/standing.py` (`Standing.starts: tuple[StartView, ...] = ()`); create `development/start_metrics.py` as `planted_metrics.py` is made. Tests: create `tests/integration/test_start_checks.py`; extend `test_development_readiness.py`.

**Interfaces, produces:**

```python
@dataclass(frozen=True)
class StartView:
    repo_id: UUID
    repo: str
    state: Literal["due"] | StartState
    text: str            # the line of the Plans page
    check_id: UUID | None
    output: str
    ended_at: datetime | None
DevelopmentView.starts: tuple[StartView, ...]
async def check_start_again(self, tdd_id: UUID, check_id: UUID, actor: Actor) -> None
async def skip_start(self, tdd_id: UUID, check_id: UUID, actor: Actor) -> None
```

- `_read` also reads the checks and gives `RepoStart`s; the repos are those of the merged runs that Systems still has. `_why` passes `wait_reason`.
- `_step` makes a row for each due repo **before** its return for "no wave holds", then fills the check slot (`take_start_check`, one task, `_working` counts it so that `refusal` holds the switches). At the end of a check: `_advance_soon(tdd_id)` and the next waiting one.
- `check_start_again`: only for the last check of the repo, when it is `red`; else `DevelopmentRefused` with `The start check is <state>`. `skip_start`: the same rule. A paused TDD refuses `check_start_again` with `PAUSED`; it accepts `skip_start`.
- `start()`: the folders and containers of checks that a hard stop left go away (`_clean_left` gets their ids too).
- Lines: `shop starts on main (abc1234)`; `Meridian starts shop on main`; `shop does not start on main (abc1234): exit 1`; `shop: continued without the start check`.
- One trace (`start check`), one log line, counter `meridian.start_checks` by `meridian.result` and histogram `meridian.start_checks.duration`. No repo name in a metric.

- [ ] **Step 1:** failing tests on the real store and the fake `srt`: wave 1 merges, the check passes, wave 2 starts with no press; red holds wave 2, also for a press; "Check again" green starts wave 2; "Continue" starts wave 2; the last wave gets a check; two repos run one after the other; a work order added to a wave with merges starts with no check; paused makes none; a restart in the middle of "Check again" runs it again; no start command: the present tests stay green with no change; the start command cleared while red ends the hold.
- [ ] **Step 2:** see them fail. **Step 3:** build. **Step 4:** green, with all `test_development_*` integration files. **Step 5:** commit `feat: a red start check holds the next wave (MERIDIAN-293)`.

### Task 4: The Projects page

**Files:** modify `projects/progress.py`, `projects/ready.py`. Tests: `test_projects_progress.py`, `test_projects_overview.py`.

- `_state`: not `done` while a `Standing.starts` entry is `due`, `waiting`, `running`, `interrupted` or `red`.
- `ready`: after `paused`, a red one gives the step `Repair main: shop does not start` with the `tdd_id`; one that is due, waits or runs gives None.
- `_why_not`: `shop does not start on main` for red, `the start check of shop is not complete` for the others.
- `_where` must not fail when each order is complete and the state is `in_progress` because of a check.

- [ ] **Step 1:** failing cases, in the style of `CASES`: red after the last wave; running after the last wave; skipped → done; red between two waves; a dependent project gets the reason. **Step 2:** fail. **Step 3:** build. **Step 4:** green. **Step 5:** commit `feat: the Projects page shows an app that does not start (MERIDIAN-293)`.

### Task 5: The agent proposes the start command

**Files:** modify `systems/check_files.py`, `systems/repos.py`, `assistants/check_propose.py`, `prompts/check-propose.md`, `prompts/check-propose-system.md`. Tests: `test_check_files.py`, `test_check_propose.py`, `test_systems_service.py`.

- `check_files` also reads `compose.yaml`, `compose.yml`, `docker-compose.yaml`, `docker-compose.yml` and `Dockerfile` at the root.
- The schema gets the required string `start_command` (empty: no file shows how to start an app). The one-line rule and its repair turn hold for both commands; the message names the wrong one.
- `_due` is also true when the stored proposal has no `start_command` and no `error`.
- `CheckView.start_other: bool`: the last scan proposes a start command and it differs from the present one. A missing start command never changes the state or the tag of the check.
- Prompt: the start command starts the app, waits until it answers, and ends by itself with 0. It uses the Compose file when there is one (`docker compose up --build --wait`, then a `curl -fsS` when a file shows a URL); else the start script of a file, in the background, and `curl` with retries. It never uses a secret, never deploys, and is empty for a library and for an iPhone, Android or Mac app. `unsure` names a needed key and says that the switch "Docker and local services in runs" must be on. Two examples: a Compose app, a library.
- Correct the sentence in the prompt that the gate can never start Docker only where it is about the check command; the check command keeps its rules.

- [ ] **Step 1:** failing tests for each line. **Step 2:** fail. **Step 3:** build, with the prompt hash check. **Step 4:** green. **Step 5:** commit `feat: the scan proposes a start command (MERIDIAN-293)`.

### Task 6: API and web

**Files:** API `schemas.py`, `systems.py`, `development.py` with tests; `openapi.json` and `generated/api.d.ts` by the present script; web `systems/repos/CheckForm.tsx`, `lib/systems.ts`, `projects/[id]/plans/Development.tsx` (a new component file `StartChecks.tsx` beside it), `lib/development.ts`; `DESIGN.md`.

- `CheckIn.start_command: str | None = None`; `RepoOut.start_command`, `RepoOut.check.start_other`; `DevelopmentOut.starts: list[StartCheckOut]` with the fields of `StartView`.
- `POST /documents/{document_id}/development/start-checks/{check_id}/again` and `.../skip`, both give `DevelopmentOut`; a refusal answers as the present presses do.
- The form: a second field "Start command (optional)", hint "One line that starts the app, waits until it answers, and ends. Meridian runs it on main after each wave.", with its own "The last scan proposes" and "Use it".
- Plans page: one line for each entry of `starts`, below the start button. Red: the output in a disclosure, "Check again" and "Continue without the check". The second asks first, in the page: "The next wave starts on a main that does not start." `polls` is also true while an entry is `due`, `waiting` or `running`.

- [ ] **Step 1:** load the impeccable skill. Failing API and `node --test` tests: the fields, the two presses and their refusals, the lines, `polls`. **Step 2:** fail. **Step 3:** build. **Step 4:** green, `check.sh web`, and screenshots of each state at 390 and 1280 pixels, light and dark, looked at and corrected. **Step 5:** commit `feat: the start check on the pages (MERIDIAN-293)`.

### Task 7: Live tests, documents, versions

**Files:** create `tests/live/test_start_check_live.py`; modify `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the version files.

- `MERIDIAN_RUN_SANDBOX_LIVE=1`, real `srt` and Docker, local only: a small Python HTTP app. Without Docker, started in the background: green, and a second check right after it is green too (the port is free). With Compose: green, and no container, network, process or folder stays. With Compose and an app that stops at start: red, and the output has the line of the app that says why. With the port in use by the test: red.
- `MERIDIAN_RUN_AGENT_LIVE=1`: one proposal on a repo with a Compose file gives a start command that is green in the case above.
- RUNBOOK: the start command, how to write one that ends by itself, the switch, what to do with a red check, the limits of the spec ("Recorded"). Each sentence true for the code.

- [ ] **Step 1:** write the live tests, run them, correct what they find with a failing test first. **Step 2:** documents and versions. **Step 3:** commit `docs: the start check (MERIDIAN-293)`.

After the tasks: the final review of the whole branch, one fix wave, a scoped re-review, the full gate, then the pull request.
