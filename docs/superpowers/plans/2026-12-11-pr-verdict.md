# The Verdict Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** While a run's PR is open, Meridian reads the PR, its CI and its commit statuses every poll. It merges the base into a branch that is behind or in conflict, and raises findings for red CI and conflicts. It computes the verdict (`checking`, `passes`, `has_issues`) by code and writes it as the commit status `meridian/review` and as one PR comment that it edits. A PR merged or closed on GitHub ends the run (MERIDIAN-155).

**Architecture:** The service's existing 60 s poll also watches each `pr_open` run. `watch.py` (`PrWatch`) does one poll of one run, in a fixed order: the PR state, a head pushed from outside, the base merge, CI, then the verdict. `verdict.py` holds the pure parts: the CI result, the verdict and its reasons, the status text and the comment text. The GitHub calls go through the `CodeHost` port (`GitHubPulls`). The clone work (fetch a head from outside, merge the base) goes in `Workspaces`. The run stays `pr_open`. The verdict is three columns, which code computes again on each poll, and it writes them only when they change.

**Tech Stack:** Python 3.13, asyncio, psycopg 3 and yoyo (migration 0041), httpx (GitHub REST 2022-11-28: pulls, Actions runs, jobs and logs, commit statuses, issue comments), git.

**Spec:** `docs/superpowers/specs/2026-12-09-development-stage-design.md`, Part 2: "Polling", "Red CI and conflicts" and "The verdict". Also "The flow of one work order" (`closed`, a run that leaves the plan), "Data" (`verdict`, `verdict_sha`, `verdict_reasons`, `merged_by`, `merged_at`), "Restart" (`pr_open` goes back to polling) and the "Tests" items for the verdict. Ticket MERIDIAN-155. It also covers two items from the MERIDIAN-155 Plane comment: a `pr_open` run whose work order leaves the plan, and `add_findings` with stage `pr`. The other two items (a lens's dispute prompt; the post-PR loop) belong to MERIDIAN-156.

## Global Constraints

- The poll interval is the service's `poll_seconds` (60 s). A poll of one run never fails another run or the queue poll: each run's poll is in its own `try`, and an error is logged with one line.
- The poll reads: the PR (`GET /repos/{o}/{r}/pulls/{n}`: `state`, `merged`, `merged_by.login`, `merged_at`, `head.sha`, `mergeable`, `mergeable_state`), the Actions runs of the head (`GET /repos/{o}/{r}/actions/runs?head_sha=<sha>&per_page=100`) and the commit statuses of the head (`GET /repos/{o}/{r}/commits/<sha>/statuses?per_page=100`, newest first, so the first entry of each `context` is its state). Never the check-runs API.
- `mergeable: null`: GitHub has not computed it yet. The poll does no merge, and the verdict is `checking`.
- A head that Meridian did not push is recorded (a `push` event with `"outside": true`). Meridian fetches it into the run's clone and fast-forwards the clone when it can.
- `mergeable_state` `dirty` or `behind`: Meridian merges `origin/<base>` into the branch in the run's clone. A conflict → `git merge --abort`, and an Important finding (source `conflict`, stage `pr`) that names the conflicted files. No conflict → Meridian pushes the merge commit, never forced. **Meridian never rebases or force-pushes.**
- A failed Actions run on the head → for each failed job (`GET /repos/{o}/{r}/actions/runs/<id>/jobs?filter=latest`), an Important finding (source `ci`, stage `pr`). The finding's `detail` holds the job URL and the log tail. The log tail is at most **80 lines** and **6000 characters**, cleaned with `clean(..., hide_of(folder))`. The log comes from `GET /repos/{o}/{r}/actions/jobs/<id>/logs`, which answers 302. Meridian reads `Location` and gets it **without** the `Authorization` header. A log that is gone (404 or 410) gives the text "The log is not available."
- A commit status of another context in `failure` or `error` is also red CI: an Important finding (source `ci`) with no log. Meridian's own context `meridian/review` is never read as CI.
- The CI result: `running` when no Actions run exists for the head yet, when a run is not `completed`, or when a status is `pending`. `green` when every run's conclusion is `success`, `neutral` or `skipped` and every other context is `success`. Else `red`.
- The verdict (code), on each poll:
  - `checking` while the CI result is `running` or `mergeable` is null;
  - else `passes` when all of these hold, or `has_issues` with every reason that fails:
    - CI: green; or, for a repo with `has_ci = false` (None counts as CI), a `gate` event exists with `sha` = the head;
    - findings: no Important finding is `open`, `disputed` or `dispute_rejected`;
    - tests: each `proof` scenario of the work order has a `tests` entry in the run report, and each such test file exists at the head;
    - mergeable: `mergeable` is true.
- Reasons are a list of `{"kind": <kind>, "text": <text>}`, in this order of kinds: `ci`, `findings`, `tests`, `mergeable`. The texts:
  - `ci`: `CI failed on the head: <names>`, with the run names or status contexts joined by `, `. No CI: `The gate has not passed on the head`.
  - `findings`: `1 Important finding is not closed` / `<n> Important findings are not closed`.
  - `tests`: `The scenario <id> has no test in the run report` / `The test file <path> of the scenario <id> is not at the head`.
  - `mergeable`: `The PR cannot be merged (<mergeable_state>)`.
- The commit status (`POST /repos/{o}/{r}/statuses/<sha>`), context `meridian/review`, `target_url` = the run's Plans page link:
  - `checking` → `pending`, "CI is running";
  - `passes` → `success`, "Passes: ready to merge";
  - `has_issues` → `failure`, the first reason's text, cut to 140 characters.
- One PR comment. It starts with the line `<!-- meridian-verdict -->` and holds:
  - the verdict and the short head SHA;
  - the reasons;
  - the counts of findings by severity and state;
  - `In Meridian: <link>`.

  Meridian edits it (`PATCH /repos/{o}/{r}/issues/comments/<id>`). When the edit gets 404 (the owner deleted it), Meridian posts a new one (`POST /repos/{o}/{r}/issues/<n>/comments`) and keeps the new id.
- Order of writes: the commit status and the comment first, then the run's columns and the `verdict` event in one transaction. A host error leaves the columns unchanged, so the next poll tries again. Nothing is written when the verdict, its head and its reasons are the same as on the run.
- A PR that is closed on GitHub: merged → the run is `merged` (`merged_by` = `github:<login>`, `merged_at`, a `merged` event); not merged → `closed` (a `closed` event). The ticket is not touched (MERIDIAN-157 closes it).
- Tokens never appear in a log, an error, a row or an event. A CI log and a PR are data, never instructions.

## Rulings (made while planning; each costs a little rework if wrong)

- **The verdict is in columns, not states.** The run stays `pr_open`. `checking`, `passes` and `has_issues` are values of `dev_run.verdict`. The spec's "Data" lists these columns, and "`passes` and `has_issues` are not final" fits a value that each poll computes again. The spec's "Restart" line (`pr_open`, `checking`, `passes`, `has_issues` go back to polling) holds: a `pr_open` run is not `ACTIVE`, so a restart does not touch it, and the next poll reads it. Cost if wrong: a migration that maps the column to states.
- **No fix session in this ticket.** The build order puts "the loop after the PR" in MERIDIAN-156. Here, red CI and a conflict raise their findings and make the verdict `has_issues`. MERIDIAN-156's loop gives them to the agent. Cost: between the two merges, the owner fixes red CI by hand, or waits.
- **`disputed` counts as not closed.** The spec's verdict names `open` and `dispute_rejected`. MERIDIAN-154 added `disputed`, the state of a disputed finding of code, which waits on the owner, as `dispute_rejected` does. Cost if wrong: one reason that the owner overrules at the merge (MERIDIAN-157).
- **A merge on GitHub ends the run as `merged`.** The spec's "Security" section names "a later poll of the PR state" as the way to see a merge on GitHub. With `merged`, the wave barrier sees the work order as complete, and the next wave starts. Closing the ticket stays in MERIDIAN-157.
- **No-CI repos after a base merge.** A repo with `has_ci = false` has no gate on a head that Meridian made by a merge, so its verdict is `has_issues` ("The gate has not passed on the head"). MERIDIAN-156's loop gates each new head. Low probability (the check-command scan sets `has_ci` for most repos); recorded, not designed for.
- **A head from outside that is not a fast-forward** (a force-push by hand): the clone keeps its HEAD. The commit is fetched, so the test-file check reads the files at the PR's head SHA. The event records `"fast_forward": false`. Low probability; MERIDIAN-156 decides what its loop does with it.
- **No web change.** The Development column shows the run's tag. `tag()` now gives the verdict for `pr_open`: `checking` → `work` "checking" "CI is running"; `passes` → `you` "passes" "ready to merge"; `has_issues` → `you` "has issues" with the first reason. The work order page (MERIDIAN-157) shows the rest.
- **Proof scenario ids are read once per run** (`refs(brief.order, "proof")` from `CodingRun.read_brief()`), and kept in the service for the next polls. The plan revision of a `pr_open` run does not change.

## Review Focus

1. The first poll after a push: GitHub has no Actions run for the new head yet. The verdict is `checking`, never `passes`. Test in Task 5.
2. `mergeable` is null right after a push. No merge is tried, and the verdict is `checking`. Tests in Tasks 5 and 6.
3. A failed job whose log has expired (410) or is huge. The finding is still raised, with "The log is not available." or with the last 80 lines. Tests in Tasks 2 and 6.
4. The owner deletes Meridian's PR comment. The next verdict change posts a new comment and keeps its id. Tests in Tasks 2 and 6.
5. A host error (a 502 or a timeout) on one run's poll. The other runs are still polled, and nothing of that run is written. The next poll writes the verdict. Test in Task 7.

---

### Task 1: Data — the verdict columns, the new event kinds, findings with stage `pr`

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0041-dev-verdict.py`
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py`
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py` (`_DEV_RUN`, `_RUN_FIELDS`, the JSON fields of `change_run`, `add_findings`)
- Test: `packages/meridian-core/tests/integration/test_development_store.py`

**Interfaces:**
- Produces, in `ports.py`:
  - `Verdict = Literal["checking", "passes", "has_issues"]`
  - `EventKind` adds `"ci"`, `"verdict"`, `"merged"`, `"closed"`
  - `DevRunRow` adds, at its end, with defaults: `verdict: Verdict | None = None`, `verdict_sha: str | None = None`, `verdict_reasons: list[dict[str, str]] = field(default_factory=list)`, `verdict_comment_id: int | None = None`, `merged_by: str | None = None`, `merged_at: datetime | None = None`
  - `DevelopmentStore.add_findings(..., stage: Literal["pre_pr", "pr"] = "pre_pr")`
  - `change_run` accepts the six new columns. `verdict_reasons` is written as JSON, as `report` is.

- [ ] **Step 1: Write the failing tests** in `test_development_store.py`:
  - `test_the_verdict_columns_round_trip`: `change_run(run, "pr_open", "pr_open", NewEvent("meridian", "verdict", "abc", {...}), verdict="has_issues", verdict_sha="abc", verdict_reasons=[{"kind": "ci", "text": "CI failed on the head: test"}], verdict_comment_id=99)` → True; `dev_run()` returns those values; the last event's kind is `verdict`.
  - `test_merged_columns`: `change_run(run, "pr_open", "merged", NewEvent("meridian", "merged"), merged_by="github:octo", merged_at=<aware datetime>)` → `dev_run().merged_by == "github:octo"`.
  - `test_add_findings_with_stage_pr`: `add_findings(run, [NewFinding("ci", "important", "The CI job test failed")], round=0, sha="abc", actor="meridian", stage="pr")` → `findings()[0].stage == "pr"`; without `stage` → `"pre_pr"`.
  - `test_migration_0041_rolls_back_and_applies_again`: the same shape as `test_migration_0040_rolls_back_and_applies_again`.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_store.py -k "verdict or merged or stage_pr or 0041" -v`. Expected: FAIL (no such column).
- [ ] **Step 3: Write migration 0041.** `__depends__ = {"0040-dev-review"}`. Add to `dev_run`: `verdict text CHECK (verdict IN ('checking', 'passes', 'has_issues'))`, `verdict_sha text`, `verdict_reasons jsonb NOT NULL DEFAULT '[]'`, `verdict_comment_id bigint`, `merged_by text`, `merged_at timestamptz`. The rollback drops the six columns. No state change, so the rollback refuses nothing.
- [ ] **Step 4: Implement** the `ports.py` and `store.py` changes above.
- [ ] **Step 5: Run** the store tests and `uv run pytest packages/meridian-core/tests -k development -q`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(development): verdict columns, ci/verdict/merged/closed events, findings with stage pr (MERIDIAN-155)`.

### Task 2: The GitHub host — PR state, CI, statuses, comments

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py` (`CodeHost` and its types)
- Modify: `packages/meridian-core/src/meridian/adapters/integrations/github_pulls.py`
- Test: `packages/meridian-core/tests/unit/test_github_pulls.py`

**Interfaces:**
- Produces, in `ports.py`:
  - `@dataclass(frozen=True) class PullState`: `state: Literal["open", "closed"]`, `merged: bool`, `merged_by: str | None`, `merged_at: datetime | None`, `head_sha: str`, `mergeable: bool | None`, `mergeable_state: str`
  - `@dataclass(frozen=True) class CiRun`: `id: int`, `name: str`, `status: str`, `conclusion: str | None`, `url: str`
  - `@dataclass(frozen=True) class CiJob`: `id: int`, `name: str`, `url: str`
  - `CodeHost` adds:
    - `async def pull(self, owner: str, repo: str, number: int) -> PullState`
    - `async def ci_runs(self, owner: str, repo: str, sha: str) -> list[CiRun]`
    - `async def failed_jobs(self, owner: str, repo: str, run_id: int) -> list[CiJob]` (jobs whose `conclusion` is `failure`, `timed_out` or `cancelled`)
    - `async def job_log(self, owner: str, repo: str, job_id: int) -> str | None` (None: 404 or 410)
    - `async def statuses(self, owner: str, repo: str, sha: str) -> dict[str, str]` (context → its newest state)
    - `async def set_status(self, owner: str, repo: str, sha: str, *, state: str, description: str, target_url: str) -> None`
    - `async def add_comment(self, owner: str, repo: str, number: int, body: str) -> int` (the comment id)
    - `async def edit_comment(self, owner: str, repo: str, comment_id: int, body: str) -> bool` (False on 404)

- [ ] **Step 1: Write the failing tests** (same `_host` helper, with bodies shaped as GitHub's documented responses):
  - `test_pull_reads_state_head_and_mergeable`: a body with `mergeable: null`, `mergeable_state: "unknown"` → `PullState(..., mergeable=None, mergeable_state="unknown")`; a merged body → `merged=True`, `merged_by="octo"`, `merged_at` an aware datetime.
  - `test_ci_runs_asks_by_head_sha`: the params are `{"head_sha": "abc", "per_page": "100"}`; two `workflow_runs` → two `CiRun`.
  - `test_failed_jobs_keeps_only_failed_ones`: jobs with conclusions `success`, `failure`, `timed_out`, `cancelled`, `skipped` → three jobs; the params include `filter=latest`.
  - `test_job_log_follows_the_redirect_without_the_token`: the logs route answers 302 with `Location: https://logs.example/blob`. The second request goes to that URL and has **no** `Authorization` header. The text comes back.
  - `test_job_log_gone_is_none`: 410 → None; 404 → None.
  - `test_statuses_keep_the_newest_state_of_each_context`: `[{"context": "ci/x", "state": "success"}, {"context": "ci/x", "state": "pending"}, {"context": "meridian/review", "state": "failure"}]` → `{"ci/x": "success", "meridian/review": "failure"}` (the first entry of each context wins).
  - `test_set_status_posts_the_fields`: the JSON body is `{"state": "failure", "description": "...", "target_url": "...", "context": "meridian/review"}`.
  - `test_add_and_edit_comment`: POST returns `{"id": 5}` → 5; PATCH 200 → True; PATCH 404 → False.
  - `test_errors_never_show_the_token`: a 500 on `pull` raises an error whose text does not contain `TOKEN`.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/unit/test_github_pulls.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the types and the methods. `job_log` sends the logs request with `follow_redirects=False`. It reads `Location` and gets that URL with a plain `GET` and no headers. Not through `_call`: the token must not reach another host. `edit_comment` catches the 404 itself; `with_retry` raises on any other error. Update the fake `Host` in `tests/integration/test_development_service.py`, so that it still meets `CodeHost` (the new methods can raise `NotImplementedError` until Task 7).
- [ ] **Step 4: Run** the tests, and `uv run mypy` through `./scripts/check.sh python` (or the mypy line of it). Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the GitHub host reads PR state, CI runs, job logs and statuses, and writes statuses and comments`.

### Task 3: The clone — a head from outside, the base merge, a file at a ref

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py`
- Test: `packages/meridian-core/tests/integration/test_development_workspace.py`

**Interfaces:**
- Produces, on `Workspaces`:
  - `async def follow(self, run: DevRunRow, repo: RepoRow, sha: str) -> bool`: under the repo's lock, it fetches `refs/heads/<branch>` from `repo.url` into the mirror, then into the clone, so `sha` is in the clone. It fast-forwards the clone's branch to `sha` when HEAD is an ancestor of `sha` and the clone has no uncommitted files. True when HEAD is `sha` at the end. A `sha` that the fetch does not bring raises `GitError`.
  - `async def merge_base(self, run: DevRunRow, repo: RepoRow) -> list[str]`: under the repo's lock, it fetches `refs/heads/<base_ref>` from `repo.url` into the mirror and into the clone's `origin/<base_ref>`. Then it runs `git merge --no-edit -m "Merge origin/<base> into <branch>" origin/<base>`. It returns `[]` when the merge commit is made or the branch is already up to date. On a conflict, it returns the sorted conflicted paths (`git diff --name-only --diff-filter=U`), after `git merge --abort`.
  - `has_file(self, run, path, ref: str = "HEAD")`: the same check, at `ref`.
  - Each method calls `_check_clone` first and uses `self._git` (hooks off, no git search).

- [ ] **Step 1: Write the failing tests** with the real temporary repo and a bare remote (the module's existing fixtures):
  - `test_follow_fast_forwards_to_a_head_pushed_by_hand`: push a commit to the remote branch from another clone; `follow` → True and `head(run)` is that commit.
  - `test_follow_keeps_head_on_a_rewrite_but_fetches_the_commit`: force-push a rewritten branch to the remote; `follow` → False; `head(run)` is unchanged; `has_file(run, "new.txt", ref=<rewritten sha>)` → True.
  - `test_merge_base_makes_a_merge_commit`: a new commit on the remote's base, on another file; `merge_base` → `[]`; the clone's HEAD has two parents; `push(run, repo)` → `"pushed"`.
  - `test_merge_base_up_to_date_is_empty`: no new base commit → `[]`, and HEAD is unchanged.
  - `test_merge_base_on_a_conflict_names_the_files_and_aborts`: the same line changed on both sides → `["app.py"]`; `state(run).dirty == ()`; HEAD is unchanged.
  - `test_merge_base_runs_no_hook`: a `.git/hooks/pre-merge-commit` script in the clone that writes a file → no file after `merge_base` (the clone check refuses a changed config, so put the hook in the default hooks folder).
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_workspace.py -k "follow or merge_base or has_file" -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the three methods.
- [ ] **Step 4: Run** the workspace tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the clone follows a head pushed by hand and merges the base`.

### Task 4: Findings of code — one sync for the loop and the poll

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/findings.py`
- Modify: `packages/meridian-core/src/meridian/application/development/loop.py` (`_key`, `_keyed` and the body of `_sync` move out)
- Test: `packages/meridian-core/tests/integration/test_development_findings_sync.py` (new; it needs the store)

**Interfaces:**
- Produces, in `findings.py`:
  - `def finding_key(f: NewFinding | FindingRow) -> tuple[object, ...]` (the old `_key`)
  - `async def sync_findings(store: DevelopmentStore, run_id: UUID, found: Sequence[NewFinding], own: Callable[[str], bool], *, head: str, round: int, stage: Literal["pre_pr", "pr"], actor: str = "meridian") -> tuple[list[NewFinding], set[UUID]]`: the same rule as `ReviewLoop._sync`. An open finding whose key the check no longer gives becomes `fixed` with `closed_sha=head`. A known one (`open` or `disputed`) is not added again. It returns the new findings and the ids of the rows it read, which the loop removes from `_waiting`.
- Consumes: `add_findings(..., stage=)` from Task 1.
- `ReviewLoop._sync` keeps its signature and calls `sync_findings(..., stage="pre_pr")`.

- [ ] **Step 1: Write the failing tests**:
  - `test_sync_adds_new_and_keeps_known`: two calls with the same `ci` finding → one row.
  - `test_sync_fixes_what_is_gone`: the second call with `[]` → the row is `fixed`, `closed_sha` = the head.
  - `test_sync_keeps_two_equal_lines`: two equal findings in one call → two rows (the count in the key).
  - `test_sync_writes_the_stage`: `stage="pr"` → the rows have stage `pr`.
  - `test_sync_leaves_other_sources`: an open `weakened-check` row is not touched by a sync with `own=lambda s: s == "ci"`.
- [ ] **Step 2: Run** them. Expected: FAIL (no `sync_findings`).
- [ ] **Step 3: Implement** the move. `loop.py` imports `finding_key` and `sync_findings`, and the old `_key`/`_keyed` names are gone.
- [ ] **Step 4: Run** the new tests and the loop's tests (`uv run pytest packages/meridian-core/tests -k "fix_loop or development_service or findings" -q`). Expected: PASS, with no change to the old tests.
- [ ] **Step 5: Commit** `refactor(development): one sync of findings of code for the loop and the poll`.

### Task 5: The verdict — pure code

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/verdict.py`
- Test: `packages/meridian-core/tests/unit/test_development_verdict.py`

**Interfaces:**
- Produces:
  - `OWN_STATUS = "meridian/review"`, `MARK = "<!-- meridian-verdict -->"`, `LOG_LINES = 80`, `LOG_CHARS = 6000`
  - `@dataclass(frozen=True) class Ci`: `result: Literal["running", "green", "red"]`, `failed: tuple[str, ...]` (run names and contexts)
  - `def ci_of(runs: Sequence[CiRun], statuses: Mapping[str, str]) -> Ci` (it leaves out `OWN_STATUS`)
  - `@dataclass(frozen=True) class Decision`: `value: Verdict`, `reasons: list[dict[str, str]]`
  - `def decide(*, ci: Ci | None, gate_passed: bool, findings: Sequence[FindingRow], proof: Sequence[str], tests: Sequence[Mapping[str, object]], present: Collection[str], mergeable: bool | None, mergeable_state: str) -> Decision`. `ci=None` means `has_ci = false`; `present` = the test paths that are files at the head.
  - `def status_of(d: Decision) -> tuple[str, str]`: (state, description ≤ 140 characters)
  - `def comment_of(d: Decision, *, sha: str, findings: Sequence[FindingRow], link: str) -> str`
  - `def log_tail(text: str) -> str`: the last `LOG_LINES` lines, then the last `LOG_CHARS` characters
- Consumes: `CiRun` (Task 2), `FindingRow`, `Verdict` (Task 1).

- [ ] **Step 1: Write the failing tests**, one per rule, with the exact texts of Global Constraints:
  - `ci_of`: no run → `running`; a run `in_progress` → `running`; a `pending` status → `running`; runs `success`, `neutral`, `skipped` and a `success` context → `green`; a run `failure` named "test" → `red`, `failed == ("test",)`; a context `ci/ext` in `error` → `red`, `failed` has `"ci/ext"`; `meridian/review` in `failure` alone → `green`.
  - `decide`: green, no findings, each scenario with a present test, mergeable → `passes` and `[]`; `running` → `checking`; `mergeable=None` → `checking`; red → the `ci` reason; `ci=None, gate_passed=False` → "The gate has not passed on the head"; one `open` Important → "1 Important finding is not closed"; two (one `disputed`, one `dispute_rejected`) → "2 Important findings are not closed"; an `open` Nit or a `fixed` Important → no reason; a scenario with no entry → its `tests` text; an entry whose file is not in `present` → the other `tests` text; `mergeable=False, mergeable_state="dirty"` → "The PR cannot be merged (dirty)"; all four at once → four reasons in the order `ci`, `findings`, `tests`, `mergeable`.
  - `status_of`: the three pairs; a reason of 200 characters → a description of 140.
  - `comment_of`: the first line is `MARK`; it holds "has issues" (with a space), the 7-character SHA, each reason, `important open 1`, and `In Meridian: <link>`.
  - `log_tail`: 100 lines → the last 80; one line of 10 000 characters → 6000.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/unit/test_development_verdict.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the module. In the comment, show the verdict as `passes`, `has issues` or `checking`. Show the counts as `<severity> <state> <n>` lines, sorted.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the verdict, its reasons, the status and the PR comment, by code`.

### Task 6: The watch — one poll of one open PR

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/watch.py`
- Test: `packages/meridian-core/tests/integration/test_development_watch.py` (store, real git with a bare remote, a fake `CodeHost`)

**Interfaces:**
- Produces: `class PrWatch` with `__init__(self, store: DevelopmentStore, host: CodeHost, workspaces: Workspaces, run: DevRunRow, repo: RepoRow, *, proof: Sequence[str], link: str)` and `async def poll(self) -> None`.
- Consumes: Tasks 1–5 (`PullState`, `CiRun`, `CiJob`, `follow`, `merge_base`, `has_file(ref=)`, `push`, `sync_findings`, `ci_of`, `decide`, `status_of`, `comment_of`, `log_tail`, `repo_path`).

`poll` does these steps in this order. Each state change uses `change_run(run.id, "pr_open", ...)`; when it returns False, the poll ends with no other write:
1. `host.pull(...)`. A closed PR → `merged` or `closed` (Global Constraints), and the end.
2. `pull.head_sha != run.head_sha` → `follow`, then `change_run(..., "pr_open", NewEvent("meridian", "push", sha, {"outside": True, "fast_forward": <bool>}), head_sha=sha)`.
3. `mergeable_state` in (`dirty`, `behind`) and `mergeable` is not None → `merge_base`. A conflict → `sync_findings` with source `conflict` (scenario `The branch conflicts with <base> in: <files>`, `detail={"files": [...]}`, stage `pr`, round 0). No conflict → `push`; `"pushed"` → a `push` event with the new head and `head_sha` set, then the end (the new head has no CI yet). `"rejected"` → the end (the next poll reads the new head). Otherwise (mergeable) → `sync_findings([], own=source == "conflict")`.
4. `repo.has_ci is not False` (None, not known, counts as CI) → `ci_runs`, `statuses`, then `ci_of`. `red` → for each failed run, `failed_jobs`, `job_log`, `log_tail`, then one finding per job: source `ci`, scenario `The CI job <run name> / <job name> failed`, `detail={"url": ..., "log": <tail or "The log is not available.">}`. For each red context: scenario `The status <context> is <state>`. Then `sync_findings(own=source == "ci", stage="pr")`. `green` → `sync_findings([], own=ci)`. `running` → no sync. When the CI result or its failed names differ from the last `ci` event of this head, add a `ci` event `{"result": ..., "failed": [...]}`.
5. `decide(...)`:
   - `gate_passed`: a `gate` event with `sha` = the head;
   - `tests`: `run.report["tests"]`;
   - `present`: the entries' paths for which `has_file(run, path, ref=head)` holds.
6. When the decision's value, the head or the reasons differ from `run.verdict`, `run.verdict_sha` or `run.verdict_reasons`, do these steps:
   - call `set_status`;
   - write the comment: `edit_comment` when `verdict_comment_id` is set (False → `add_comment`), else `add_comment`;
   - write `change_run(..., "pr_open", NewEvent("meridian", "verdict", head, {"verdict": ..., "reasons": ...}), verdict=..., verdict_sha=head, verdict_reasons=..., verdict_comment_id=<id>)`.

- [ ] **Step 1: Write the failing tests** (a `pr_open` run made through the store, with a clone from Task 3's fixtures; the fake host records each call and returns scripted states):
  - `test_a_green_head_passes_and_writes_status_and_comment_once`: two polls → one `set_status("success", "Passes: ready to merge")`, one `add_comment`, one `verdict` event; the run's `verdict` is `passes`.
  - `test_no_ci_run_yet_is_checking`: `ci_runs` → `[]` → `verdict == "checking"`, the status is `pending`.
  - `test_mergeable_null_waits`: `mergeable=None, mergeable_state="unknown"` → no `merge_base` call (spy), `checking`.
  - `test_red_ci_raises_one_finding_per_failed_job_with_its_log_tail`: two failed jobs; one log is None → two `ci` findings of stage `pr`; one has "The log is not available."; `has_issues` with "CI failed on the head: test"; a second poll with the same state adds no finding and no event.
  - `test_green_after_red_fixes_the_ci_findings`: red, then a new head that is green → the `ci` findings are `fixed` with `closed_sha` = the new head.
  - `test_behind_merges_the_base_and_pushes`: `mergeable_state="behind"` → the remote branch has the merge commit; a `push` event; `head_sha` is the merge commit.
  - `test_dirty_with_a_conflict_raises_a_conflict_finding`: a real conflict in the bare remote → one `conflict` finding that names the file; the clone is clean; nothing pushed.
  - `test_a_head_pushed_by_hand_is_followed`: the fake PR's head is a commit pushed to the remote by another clone → a `push` event with `"outside": true, "fast_forward": true`; `head_sha` is that commit.
  - `test_a_deleted_comment_is_posted_again`: `edit_comment` → False → `add_comment` is called, and the new id is stored.
  - `test_a_merged_pr_ends_the_run`: `state="closed", merged=True, merged_by="octo"` → the run is `merged`, `merged_by == "github:octo"`, with a `merged` event. A closed PR that is not merged → `closed`.
  - `test_a_missing_test_file_is_a_reason`: the report's test path is not at the head → `has_issues` with "The test file <path> of the scenario <id> is not at the head".
  - `test_a_host_error_writes_nothing`: `set_status` raises → the run's verdict columns are unchanged and no `verdict` event exists.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_development_watch.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `PrWatch`. The `owner, name` pair comes from `repo_path(repo.url)`. Clean every text from the host and from git with `clean(..., hide_of(workspaces.folder(run.id)))` before it reaches a finding or an event.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): one poll of an open PR — state, head, base merge, CI, verdict`.

### Task 7: The service — the poll watches each open PR; the run's end and its tag

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/service.py`
- Modify: `packages/meridian-core/src/meridian/application/development/readiness.py` (`tag`)
- Test: `packages/meridian-core/tests/integration/test_development_service.py` (the fake `Host` gets the Task 2 methods with scripted answers)
- Test: `packages/meridian-core/tests/unit/test_development_readiness.py`

**Interfaces:**
- Consumes: `PrWatch` (Task 6).
- Changes in `service.py`:
  - `poll_once`, after the queue steps and before `_fill`, calls `_watch_all()`. For each started queue, it reads the tickets once. Then for each run in `pr_open`, it builds a `PrWatch` and calls `poll()`, with each run in its own `try` (the error is logged with `first_line`).
  - `self._proofs: dict[UUID, list[str]]`: the proof ids of a run, read once with `CodingRun(...).read_brief()`.
  - `_close` also writes `head_sha=end.opened.sha` with `pr_open`.
  - `_left` also stops a `pr_open` run whose work order left the plan (`stopped`, `LEFT`). It also posts the PR comment "Meridian stopped this run: the work order left the plan. Close this PR." through the run's host. A comment error is logged; the stop stays.
- `tag()` for `pr_open`, by `run.verdict`:
  - None or `checking` → `Tag("work", "checking", "CI is running")`;
  - `passes` → `Tag("you", "passes", "ready to merge")`;
  - `has_issues` → `Tag("you", "has issues", <the first reason's text>)`.

- [ ] **Step 1: Write the failing tests**:
  - readiness: the three `pr_open` tags above.
  - `test_the_poll_gives_an_open_pr_its_verdict`: a run goes to `pr_open` (the existing path), then the fake host's PR is green and mergeable; `await dev.poll_once()` → the run's `verdict` is `passes`, the host has one `meridian/review` status, and the view's tag is `you` "passes".
  - `test_a_pr_merged_on_github_starts_the_next_wave`: wave 1's run is `pr_open`; the fake PR is merged → after `poll_once`, the run is `merged` and wave 2's work order has a `waiting` run.
  - `test_a_pr_open_run_whose_work_order_left_the_plan_stops_with_a_comment`: the plan's next revision drops the work order → `stopped` with `LEFT`, and the host has the comment.
  - `test_an_error_on_one_pr_does_not_stop_the_others`: two `pr_open` runs; the host's `pull` raises for the first → the second gets its verdict.
  - `test_after_a_restart_an_open_pr_is_polled_again`: a new service on the same store (`start()`), then `poll_once()` → the `pr_open` run is not `interrupted` and gets its verdict.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the changes.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core/tests -k "development or readiness" -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(development): the poll gives each open PR its verdict; a merge or close on GitHub ends the run`.

### Task 8: The docs and the live check

**Files:**
- Modify: `docs/RUNBOOK.md` (the GitHub token: the permissions that the poll now uses: Actions read, Commit statuses read/write, Pull requests read/write; and what the owner sees on the PR)
- Modify: `CHANGELOG.md`
- Modify: `docs/ARCHITECTURE.md` (the `DevelopmentService` section: migration 0041, the poll of open PRs, `watch.py` and `verdict.py`)
- Create: `packages/meridian-core/tests/live/test_pr_verdict_live.py`

The live check runs only when the owner sets `MERIDIAN_LIVE_GITHUB_REPO` (`owner/name`, a private test repo with one CI workflow on `pull_request`) and `MERIDIAN_LIVE_GITHUB_TOKEN` (a fine-grained token on that repo with the spec's permissions). Otherwise it is skipped, and it is never in CI.

It uses the real `GitHubPulls`. It does these steps:
1. It pushes a branch with a passing commit, opens a PR and polls `PrWatch` until the verdict is not `checking`. It asserts `passes`, the commit status and one comment.
2. It pushes a commit that fails the CI and polls again. It asserts `has_issues`, a `ci` finding with a log tail, and the edited comment (same id).
3. It closes the PR and deletes the branch.

It prints no token and no event detail with unfiltered text.

- [ ] **Step 1: Write** the docs changes and the live test.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/live/test_pr_verdict_live.py -v` with no env. Expected: SKIPPED.
- [ ] **Step 3: Run** the gate `./scripts/check.sh` (after `uv sync --all-packages` and `pnpm install --frozen-lockfile` in a new worktree). Expected: exit 0.
- [ ] **Step 4: Commit** `docs: the verdict in the RUNBOOK and CHANGELOG; the live check of the verdict (MERIDIAN-155)`.
