# The Review Before the PR Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `coded` run goes through a review, a fix loop, weakened-check findings and the gate, and Meridian then pushes the branch, opens the PR and links it on the ticket (MERIDIAN-154).

**Architecture:** The run's slot task now also takes `coded` runs. They go `review` ⇄ `fixing` (at most 5 rounds), then `gate`, then `pr_open`. Code-only parts sit in their own modules: `findings.py` (weakened checks, the quote check, merging), `gate.py` (the commands under `srt` and the scans) and `publish.py` (push, PR, ticket). Agent parts reuse the existing pieces: the reviewer is a read-tool session (DEC-0023 `SourceReads` over the run's clone at the head), and the fixer is the coding session (`CodingRun`), resumed or fresh. `loop.py` holds the order of the steps, and `service.py` holds the states.

**Tech Stack:** Python 3.13, asyncio, psycopg 3 and yoyo (migration 0040), Tradewind v0.19.0 sessions, httpx (GitHub REST 2022-11-28), git, `srt` (Anthropic sandbox-runtime), gitleaks, semgrep, pip-audit, npm, React (the Plans page).

**Spec:** `docs/superpowers/specs/2026-12-09-development-stage-design.md`. This plan covers: "The flow of one work order" (`review`, `gate`, `pr_open`), "Data" (`dev_finding`, the new `dev_run` columns), and "Part 1" from "The review before the PR" to "The GitHub token". It also covers the restart rules for `review`, `fixing` and `gate`, and the "Tests" items for weakened checks, the fix loop, least privilege at the gate, and the non-fast-forward push. Ticket MERIDIAN-154. Polling, CI and the verdict are MERIDIAN-155.

## Global Constraints

- Fix loop: a cap of **5** rounds (a constant, not a setting). Rounds 1–2 resume the coding session. Rounds 3–5 use a fresh session one tier up (`tier_now` + 1; Opus stays Opus), and each bump is a `tier_bump` event. Nits never start a round. After round 5, the open findings stay `open` and go with the PR.
- Reviewer model: one tier above `tier_now`, never below Sonnet. The profile is `[development.coder]` of `max(next(tier_now), "standard")`. So small→standard, standard→complex, complex→complex.
- A round is one fix session plus one scoped re-review. A dispute is not a round. A gate failure that goes into the loop counts as a round.
- The reviewer reads: the brief, the run report, `CLAUDE.md` and `AGENTS.md` **from the base branch** (`origin/<base>`), the findings that code raised (`$known`), and the package (commits, `git diff --stat`, `git diff -U10` from `base_sha`). It reads the run's clone at the head through DEC-0023's `list_files`, `read_file` and `search`.
- Each reviewer finding passes the code check: its path and line exist at the head, and its quote matches that line. Otherwise it is `dropped` and recorded.
- Weakened checks (source `weakened-check`, severity `important`), by code, on the diff from `base_sha`:
  - a new skip or xfail marker, `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`;
  - a deleted test function or file;
  - a lower `fail_under`, `--cov-fail-under` or coverage threshold, or a removed or relaxed lint rule. The places are the `[tool.ruff]`, `[tool.pytest.ini_options]`, `[tool.coverage]` and `[tool.mypy]` sections of `pyproject.toml`, and the files `ruff.toml`, `setup.cfg`, `tox.ini`, `.coveragerc`, `biome.json`, `.eslintrc*` and `tsconfig.json`. A dependency change is not a finding;
  - any change under `.github/workflows/`, or to `CLAUDE.md`/`AGENTS.md`.

  No reviewer answers a dispute of a code-raised finding: both go to the owner (state `disputed`).
- Gate, at the head:
  - inside `srt`, in the agent's sandbox profile (the same write folder, read deny list, network list and blanked environment): the repo's check command, then each plan `checks` command;
  - outside the sandbox, from Meridian's code, with no credentials, on files only:
    - `gitleaks` on the branch's commits;
    - the dependency audit: `uv` → `pip-audit`; npm → `npm audit --omit=dev`; any other repo → skipped, and the gate event says so;
    - `semgrep` with `p/default` and metrics off, on the changed files.

  A failure is an Important finding with source `gate:<tool>`.
- Push: Meridian's code fetches the run's branch into the mirror clone and pushes it with the SSH agent. It **never force-pushes**. A push that is not a fast-forward gets the Important finding "Commit on top; do not rewrite pushed commits".
- The PR: `POST /repos/{o}/{r}/pulls`, with base = the repo's branch. The body holds:
  - the work order's title and goal;
  - the `proof` scenarios and the criteria they cite;
  - the agent's design calls;
  - the pre-PR review summary and any open findings;
  - `In Meridian: <link>`;
  - `meridian-key: <run id>`.
- The ticket: the comment `PR: <url>`. On Plane, the state also moves to the first `started` state. A work order with no ticket skips these steps.
- Tokens never appear in a log, an error, a row, the brief or the agent's environment. Finding text is data. Paths of the run folder show as `.` (`clean(..., hide_of(folder))`).
- Prompts: `code-review-system`, `code-review`, `re-review`, `code-fix`, `code-fresh` and `dispute-answer` already exist and are hashed (`prompt hashes match their bodies`). Use them as they are. A prompt change bumps its `version` and its hash.

## Rulings (made while planning; each costs a little rework if wrong)

- **Push and PR are in this ticket.** The build order and MERIDIAN-154 say so. The line "The push comes with MERIDIAN-155" in the spec's "The clones" is an error from MERIDIAN-153. Task 10 corrects it.
- **A `coded` run takes a slot, as a `waiting` run does.** `take_waiting` takes `coded` runs first (`coded` → `review`), then `waiting` runs (`waiting` → `coding`). The slot count covers `coding`, `review`, `fixing` and `gate` (`ACTIVE`). This survives a restart, and it picks up the runs that MERIDIAN-153 left `coded`.
- **Start again after a review.** A run that has `reviewed_sha` set goes from `coding` to a scoped re-review of the commits since `reviewed_sha`, with its open findings, not to a new full review. Its `rounds_pre` count continues.
- **A `met: false` spec entry** with no finding at the same place becomes an Important finding (source `reviewer`). It has `path`/`line`/`quote` null and `scenario` = `<ref>: <note>`, and it skips the quote check.
- **Gate time:** the whole gate shares the `code` verb's time cap (60 min, owner-set). There is no new limit.
- **A missing gate tool** (`srt`, `gitleaks`, `semgrep`, or `pip-audit` for a uv repo) fails the run with "The gate needs <tool>: install it (see the RUNBOOK)". The agent cannot fix a missing tool.
- **Audit and scan results that are also at the base** get severity `pre_existing`. The tool runs at the base too. Only the new results are Important.
- **A gitleaks finding never stores the secret.** `quote` is null. `scenario` is `gitleaks <rule> in <file>:<line> (commit <sha7>)`.

## Review Focus

1. A huge diff (a regenerated lock file) is longer than the reviewer's prompt allows. The package is cut at `prompt_chars` with a line that says so; the reviewer reads the rest with its tools. Test in Task 3.
2. A reviewer quotes with different indentation or a trailing `\r`. The quote check compares `strip()`ped text, so the finding is kept. Test in Task 2.
3. A finding names a file deleted at the head, or a line past its end. It is `dropped` and the run goes on. Test in Task 2.
4. The output of a gate command contains the run folder path, or the sandbox proxy's `user:password@`. Both are cleaned before the text reaches a finding. Test in Task 7.
5. Start again pushes a branch that is already on the remote from an earlier attempt. A fast-forward is fine. A PR already open for the branch is reused, not opened twice. Tests in Task 8.

---

### Task 1: Data — `dev_finding`, the new run states and columns

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0040-dev-review.py`
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py`
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py` (`_RUN_FIELDS`, `_DEV_RUN`, `take_waiting`, `interrupt_runs`, new finding methods)
- Test: `packages/meridian-core/tests/integration/test_development_store.py`

**Interfaces:**
- Produces, in `ports.py`:
  - `RunState` gains `"review"`, `"fixing"`, `"gate"` and `"pr_open"`. `ACTIVE: frozenset[RunState] = {"coding", "review", "fixing", "gate"}`.
  - `EventKind` gains `"review"`, `"finding"`, `"fix"`, `"dispute"`, `"dispute_answer"`, `"gate"`, `"push"`, `"pr_opened"` and `"tier_bump"`.
  - `DevRunRow` gains `rounds_pre: int`, `reviewed_sha: str | None`, `pr_number: int | None`, `pr_url: str | None`.
  - `Severity = Literal["important", "nit", "pre_existing"]`.
  - `FindingState = Literal["open", "fixed", "disputed", "dispute_accepted", "dispute_rejected", "overruled", "dropped"]`.
  - `@dataclass(frozen=True) NewFinding`: `source: str`, `severity: Severity`, `scenario: str`, `why: str = ""`, `path: str | None = None`, `line: int | None = None`, `quote: str | None = None`, `detail: Mapping[str, object] = {}`. `detail` holds a ci log tail, conflict files, a gate output tail or a spec ref.
  - `@dataclass(frozen=True) FindingRow`: `id: UUID`, `run_id: UUID`, `stage: Literal["pre_pr", "pr"]`, `round: int`, plus every `NewFinding` field, plus `state: FindingState`, `raised_sha: str | None`, `closed_sha: str | None`, `dispute: str | None`, `answer: str | None`.
  - `DevelopmentStore` gains:
    - `add_findings(run_id: UUID, findings: Sequence[NewFinding], *, round: int, sha: str | None, actor: str) -> list[FindingRow]`. It inserts each finding with state `open` (stage `pre_pr`) and adds one `finding` event for each, in one transaction.
    - `findings(run_id: UUID) -> list[FindingRow]`, oldest first.
    - `set_finding(finding_id: UUID, state: FindingState, *, closed_sha: str | None = None, dispute: str | None = None, answer: str | None = None) -> None`.
  - `take_waiting(parallel)` keeps its signature. It takes the oldest `coded` run (→ `review`) before the oldest `waiting` run (→ `coding`), when fewer than `parallel` runs are in `ACTIVE`.
  - `interrupt_runs` moves every `ACTIVE` run to `interrupted`.
  - `change_run` accepts the fields `rounds_pre`, `reviewed_sha`, `pr_number`, `pr_url` and `tier_now`.

- [ ] **Step 1: Write the failing tests** in `test_development_store.py`:

```python
async def test_a_coded_run_takes_a_slot_before_a_waiting_one(store, queue) -> None:
    # (queue fixture: one started TDD with two runs; existing helpers make them)
    waiting, coded = await two_runs(store, queue)
    assert await store.change_run(coded.id, "waiting", "coded", NewEvent("meridian", "coded"))
    taken = await store.take_waiting(2)
    assert (taken.id, taken.state) == (coded.id, "review")
    assert (await store.take_waiting(2)).state == "coding"
    assert await store.take_waiting(2) is None  # both slots held: review + coding

async def test_each_active_state_holds_a_slot_and_is_interrupted(store, queue) -> None:
    for state in ("review", "fixing", "gate"):
        ...  # a run in `state` holds the only slot (parallel=1): take_waiting is None
    assert await store.interrupt_runs("Meridian stopped") == 3

async def test_findings_are_stored_with_one_event_each(store, queue) -> None:
    run = ...
    rows = await store.add_findings(
        run.id, [NewFinding("weakened-check", "important", "a skip", path="t.py", line=3,
                            quote="@pytest.mark.skip")], round=0, sha="abc", actor="meridian")
    assert [(r.state, r.stage, r.round, r.raised_sha) for r in rows] == [("open", "pre_pr", 0, "abc")]
    await store.set_finding(rows[0].id, "fixed", closed_sha="def")
    assert (await store.findings(run.id))[0].closed_sha == "def"
    assert [e.kind for e in await store.dev_events(run.id)][-1] == "finding"
```

- [ ] **Step 2: Run** `uv run --package meridian-core pytest -q packages/meridian-core/tests/integration/test_development_store.py -k "slot or active or findings"`. Expected: FAIL (an unknown state, or no method).

- [ ] **Step 3: Write migration `0040-dev-review`** (`__depends__ = {"0039-development"}`):
  - Drop the `dev_run` state CHECK and add it again with the four new states.
  - Add the columns `rounds_pre int NOT NULL DEFAULT 0`, `reviewed_sha text`, `pr_number int` and `pr_url text`.
  - `CREATE TABLE dev_finding` with these columns: `id uuid PK`, `run_id` (FK, cascade), `stage` (CHECK), `round int NOT NULL`, `source text NOT NULL`, `severity` (CHECK), `path`, `line int`, `quote`, `scenario text NOT NULL`, `why text NOT NULL DEFAULT ''`, `detail jsonb NOT NULL DEFAULT '{}'`, `state` (CHECK, the seven values), `raised_sha`, `closed_sha`, `dispute`, `answer`, `created_at timestamptz DEFAULT clock_timestamp()`. Add the index `(run_id, created_at, id)`.
  - Rollback: drop the table and the columns, and restore the old CHECK. The rollback is refused while rows are in the new states.

- [ ] **Step 4: Implement the store and port changes** from the Interfaces block. In `take_waiting`, keep one advisory lock. Inside it, pick in this order: `coded` first, then `waiting`, then `created_at`.

- [ ] **Step 5: Run** the tests from Step 2, then the whole store test file. Expected: PASS.

- [ ] **Step 6: Commit** `feat: dev_finding and the review states of a run (MERIDIAN-154)`.

---

### Task 2: Findings by code — weakened checks, the quote check, merging

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/findings.py`
- Test: `packages/meridian-core/tests/unit/test_development_findings.py`

**Interfaces:**
- Consumes: `NewFinding` (Task 1).
- Produces:
  - `CONFIG_FILES: tuple[str, ...]`: the config files of the weakened-check rule whose text code must read, at the base and at the head: `pyproject.toml`, `ruff.toml`, `setup.cfg`, `tox.ini`, `.coveragerc`, `biome.json`, `tsconfig.json`, and `.eslintrc*` by basename.
  - `weakened_checks(diff: str, text_at: Mapping[tuple[Literal["base", "head"], str], str]) -> list[NewFinding]`. `diff` is `git diff -U0 --no-color --no-ext-diff --no-renames <base> <head>`. `text_at` holds the full text of each `CONFIG_FILES` path in the diff, at each side where it exists. It lets code find the `pyproject.toml` section of a changed line.
  - `check_quotes(findings: Sequence[NewFinding], line_at: Callable[[str, int], str | None]) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]`. It returns (kept, dropped with the reason). `line_at(path, line)` is the line at the head, or None. A finding with `path is None` is kept as it is.
  - `merge_same(findings: Sequence[NewFinding]) -> list[NewFinding]`. It keeps the first finding for each `(path, line, source.split(":")[0])`. The `why` texts of the others are joined into it.

- [ ] **Step 1: Write the failing tests**, one for each pattern, plus the cases that are not findings:

```python
@pytest.mark.parametrize("added", [
    "@pytest.mark.skip(reason='x')", "@pytest.mark.xfail", "pytest.skip('x')",
    "x = f()  # noqa: E501", "y = g()  # type: ignore[attr]", "// eslint-disable-next-line",
    "// @ts-ignore", "it.skip('works', () => {})", "@unittest.skip('x')",
])
def test_a_new_silence_is_a_finding(added: str) -> None:
    [f] = weakened_checks(_diff("src/a.py", added=[(10, added)]), {})
    assert (f.source, f.severity, f.path, f.line, f.quote) == (
        "weakened-check", "important", "src/a.py", 10, added)

def test_a_deleted_test_function_and_file_are_findings() -> None: ...
def test_a_test_moved_in_the_same_diff_is_not_a_finding() -> None: ...  # removed and re-added by name
def test_a_lower_fail_under_is_a_finding() -> None: ...  # [tool.coverage.report] fail_under = 90 -> 80
def test_a_dependency_change_in_pyproject_is_not_a_finding() -> None: ...  # [project] dependencies
def test_any_change_under_workflows_or_to_claude_md_is_a_finding() -> None: ...  # incl. docs/AGENTS.md
def test_a_line_that_was_already_silenced_is_not_new() -> None: ...  # only `+` lines count

def test_the_quote_check_drops_a_wrong_path_line_or_quote() -> None:
    lines = {("a.py", 3): "    return x\r"}
    kept, dropped = check_quotes([
        NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return x"),  # kept: strip
        NewFinding("reviewer", "important", "s", path="gone.py", line=1, quote="x"),
        NewFinding("reviewer", "important", "s", path="a.py", line=99, quote="x"),
        NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return y"),
        NewFinding("reviewer", "important", "spec gap"),  # no path: kept
    ], lambda p, n: lines.get((p, n)))
    assert len(kept) == 2 and [r for _, r in dropped] == [
        "gone.py:1 is not a line at the head", "a.py:99 is not a line at the head",
        "the quote does not match a.py:3"]

def test_merge_same_keeps_one_per_place_and_source_class() -> None: ...
```

- [ ] **Step 2: Run** `uv run --package meridian-core pytest -q packages/meridian-core/tests/unit/test_development_findings.py`. Expected: FAIL (no module).

- [ ] **Step 3: Implement** `findings.py`:
  - Parse the diff by `diff --git` blocks. Take `deleted file mode` and the `+`/`-` lines with their new or old line numbers.
  - Test files: `test_*.py`, `*_test.py`, `*.test.(js|ts|tsx|jsx)`, `*.spec.(js|ts|tsx|jsx)`, or any path with a `tests/` or `__tests__/` part.
  - A deleted test function: a `-` line matching `^\s*(async\s+)?def (test_\w+)` or `^\s*(it|test)\((['"])(.+?)\2`, whose name has no `+` line in the same diff.
  - In a `CONFIG_FILES` file: any `+` or `-` line is a finding. In `pyproject.toml`, only a line inside a `[tool.ruff*]`, `[tool.pytest.ini_options]`, `[tool.coverage*]` or `[tool.mypy*]` section counts. Find the section from `text_at` (the head for `+` lines, the base for `-` lines). Each finding's `scenario` names the rule, for example `a new "# noqa" silences a check at src/a.py:10`.

- [ ] **Step 4: Run** the tests from Step 2. Expected: PASS.

- [ ] **Step 5: Commit** `feat: weakened checks and the quote check by code (MERIDIAN-154)`.

---

### Task 3: What the reviewer reads — the package, the instruction files, the lines at the head

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py`
- Test: `packages/meridian-core/tests/integration/test_development_workspace.py`

**Interfaces:**
- Produces, as `Workspaces` methods. Each one calls `_check_clone` first, and each git call goes through `self._git`:
  - `head(run: DevRunRow) -> str`.
  - `package(run: DevRunRow, since: str, head: str, *, limit: int) -> str`. It returns `git log --oneline since..head`, then `git diff --stat since head`, then `git diff -U10 --no-color --no-ext-diff since head`. Text past `limit` characters is cut, and this line is added: `The package is cut at <limit> characters: read the other files with the tools.`
  - `diff0(run: DevRunRow, since: str, head: str) -> str`: the `-U0` form for `weakened_checks`.
  - `text_at(run: DevRunRow, ref: str, path: str) -> str | None`: `git show <ref>:<path>`. It returns None when the path is not a file at `ref`.
  - `instructions(run: DevRunRow) -> str`. It reads `CLAUDE.md` and then `AGENTS.md` from `origin/<base_ref>`. Each file gets a `## <name>` heading. A missing file is left out, so the result can be `""`.
  - `changed_files(run: DevRunRow, since: str, head: str) -> list[str]`: the files that are added or changed, without the deleted ones.

- [ ] **Step 1: Write the failing tests** with the existing `origin`/`ws` fixtures:
  - `test_the_package_has_the_commits_the_stat_and_the_diff`: it asserts the commit subject, ` a.txt | ` and `@@`.
  - `test_a_long_package_is_cut_with_a_note`: `limit=200`. It asserts `len(text) < 400` and that the note line is present.
  - `test_the_instruction_files_come_from_the_base_branch`: `CLAUDE.md` is on main as `"base rules"`. The agent commits `"agent rules"` on the branch. Assert `"base rules" in` the result and `"agent rules" not in` it.
  - `test_text_at_a_missing_path_is_none`.

- [ ] **Step 2: Run** `uv run --package meridian-core pytest -q packages/meridian-core/tests/integration/test_development_workspace.py -k "package or instruction or text_at"`. Expected: FAIL.

- [ ] **Step 3: Implement** the methods.

- [ ] **Step 4: Run** the tests from Step 2. Expected: PASS.

- [ ] **Step 5: Commit** `feat: the review package and the instruction files of the base branch (MERIDIAN-154)`.

---

### Task 4: The engine — a reviewer session on a named profile

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/engine.py` (`AgentEngine.open_session`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/tradewind_engine.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/budget.py` (`SHIPPED_LIMITS`)
- Modify: `packages/meridian-core/src/meridian/application/development/settings.py`
- Test: `packages/meridian-core/tests/unit/test_tradewind_engine.py`, `packages/meridian-core/tests/unit/test_development_settings.py` (create when it does not exist)

**Interfaces:**
- Produces:
  - `AgentEngine.open_session(..., profile: str | None = None)`. When there is no workspace, `profile` replaces `profile_for(verb)`. `profile` together with a `workspace` is a `ValueError` (the workspace names its own profile).
  - `SHIPPED_LIMITS["code-review"] = Limits(tool_calls=150)`.
  - `TIERS: tuple[Tier, ...] = ("small", "standard", "complex")`.
  - `reviewer_tier(tier: Tier) -> Tier`: `max(next(tier), "standard")` in `TIERS` order, where `next("complex")` is `"complex"`.
  - `next_tier(tier: Tier) -> Tier`: one up; `complex` stays `complex`.

- [ ] **Step 1: Write the failing tests**:

```python
@pytest.mark.parametrize(("tier", "reviewer", "bumped"), [
    ("small", "standard", "standard"), ("standard", "complex", "complex"),
    ("complex", "complex", "complex")])
def test_the_reviewer_is_one_tier_up_never_below_sonnet(tier, reviewer, bumped) -> None:
    assert (reviewer_tier(tier), next_tier(tier)) == (reviewer, bumped)

async def test_a_session_on_a_named_profile(tmp_path) -> None:
    # as test_a_workspace_session_gets_the_tools...: fake Tradewind, verb "code-review",
    # profile "opus" -> options.profile == "opus"; with a workspace too -> ValueError
```

- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the changes from the Interfaces block.
- [ ] **Step 4: Run** them. Expected: PASS. Then run the whole `test_tradewind_engine.py`.
- [ ] **Step 5: Commit** `feat: a session on a named profile; the reviewer's tier (MERIDIAN-154)`.

---

### Task 5: The reviewer — review, scoped re-review, dispute answer

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/review.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` (prompt functions)
- Test: `packages/meridian-core/tests/unit/test_development_review.py`

**Interfaces:**
- Consumes:
  - `open_session(profile=…)` (Task 4);
  - `SourceReads` and `TOOL_SPECS` (`assistants/sources.py`), built over `{f"{repo.name}": (clone, head)}` with `read_chars` from `size_for(limits, "code-review", "read_chars", DEFAULT_READ_CHARS)`;
  - `NewFinding` and `FindingRow` (Task 1).
- Produces:
  - Prompt functions that substitute the existing prompt bodies, each by its `$` names:
    - `code_review_system()`;
    - `code_review_prompt(sources, brief, report, instructions, known, package)`;
    - `re_review_prompt(sources, brief, instructions, findings, fix_package, report)`;
    - `dispute_answer_prompt(lens, sources, instructions, finding, dispute)`;
    - `code_fix_prompt(round, cap, findings)`;
    - `code_fresh_prompt(attempts, round, cap, brief_path, report_path, base, findings)`.
  - `@dataclass(frozen=True) SpecEntry(ref: str, met: bool, where: str | None, note: str)`.
  - `@dataclass(frozen=True) Review(spec: list[SpecEntry], findings: list[NewFinding])`. Reviewer findings have source `"reviewer"`.
  - `@dataclass(frozen=True) ReReview(addressed: dict[UUID, str], not_addressed: dict[UUID, str], new: list[NewFinding])`. The values are the notes.
  - `class Reviewer`: `__init__(self, engine: AgentEngine, profile: str, reads: SourceReads, *, brief: str, instructions: str, limits: Limits)`. Its methods:
    - `async review(self, report: str, known: Sequence[FindingRow], package: str) -> Review`;
    - `async re_review(self, findings: Sequence[FindingRow], fix_package: str, report: str) -> ReReview`;
    - `async answer(self, finding: FindingRow, dispute: str) -> tuple[bool, str]`: (accepted, reason).

    Each call is one fresh session: `system_prompt=code_review_system()`, `verb="code-review"`, `tools` from `reads`, and its own output schema. A turn with no structured output is tried again up to `limits.max_attempts` times, with the existing retry prompt. After the last attempt it raises `ReviewFailed(reason)`.
  - `findings_text(findings: Sequence[FindingRow]) -> str`: the `$findings`/`$known` block. Each finding is a JSON object with `id`, `severity`, `source`, `path`, `line`, `quote` and `scenario`, plus `detail` for a `ci`, `conflict` or `gate:*` finding. An empty list is `[]`.
  - `spec_findings(review: Review) -> list[NewFinding]`: one `met: false` entry with no reviewer finding on its `where` gives one Important finding: source `"reviewer"`, `scenario=f"{ref}: {note}"`, `detail={"spec": ref}`.

- [ ] **Step 1: Write the failing tests** with a fake engine that returns scripted structured output and records `open_session` kwargs:
  - `test_a_review_session_reads_the_clone_with_the_reviewers_profile`: `profile == "opus"`, `verb == "code-review"`, the tool names are `list_files`, `read_file` and `search`, and the prompt contains the brief, the base-branch instructions and the package.
  - `test_the_review_output_becomes_spec_entries_and_findings`.
  - `test_an_unmet_spec_entry_without_a_finding_becomes_one`.
  - `test_a_re_review_sorts_each_id_and_ignores_an_unknown_id`.
  - `test_a_dispute_answer_is_accept_or_keep`.
  - `test_no_structured_output_after_the_attempts_raises`.
  - `test_each_prompt_function_fills_every_name` (no `$` left in the text).
- [ ] **Step 2: Run** `uv run --package meridian-core pytest -q packages/meridian-core/tests/unit/test_development_review.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the prompt functions and `review.py`. The output schemas follow the "output" sections of the prompts: `spec[]` and `findings[]`; `verdicts[]` (`id`, `verdict`, `note`) and `new[]`; `decision` and `reason`.
- [ ] **Step 4: Run** the tests from Step 2. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the reviewer of a change: review, re-review, dispute answer (MERIDIAN-154)`.

---

### Task 6: The fixer — fix rounds in the coding session

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/coding.py`
- Modify: `packages/meridian-core/src/meridian/application/development/report.py` (`FIX_SCHEMA`, `fix_problems`)
- Test: `packages/meridian-core/tests/integration/test_development_service.py` (the fake engine and the real git there), `packages/meridian-core/tests/unit/test_development_report.py`

**Interfaces:**
- Consumes: `code_fix_prompt` and `code_fresh_prompt` (Task 5); `next_tier` (Task 4); `FindingRow`.
- Produces:
  - `CodingRun.__init__(..., state: RunState = "coding")`. This is the state that `_record` expects in `change_run`. A fix round passes `"fixing"`.
  - `async CodingRun.fix(self, round: int, findings: Sequence[FindingRow]) -> FixOutcome`:
    - Rounds 1–2 open the session with `session_id=run.session_id` (resumed) on `coder[tier_now]`, with `code_fix_prompt(round, 5, findings_text(findings))`.
    - Rounds 3–5 first set `tier_now = next_tier(tier_now)` and a new `session_id`, through `change_run(..., "fixing", "fixing", NewEvent("meridian", "tier_bump", detail={"from": old, "to": new, "round": round}), tier_now=new, session_id=sid)`. Then they open a fresh session with `code_fresh_prompt(...)`. `attempts` = the number of earlier rounds plus 1.
    - Time cap, tool cap and attempts are those of the verb `code`.
  - `@dataclass(frozen=True) FixOutcome(answers: dict[UUID, tuple[Literal["fixed", "disputed"], str]], failed: str | None)`. The `str` is the commit or the evidence.
  - `fix_problems(answer, ids: set[str], commits: set[str], state: CloneState) -> list[str]`, where `commits` are the short and full SHAs since the round's start head. It returns repair lines for: an id missing or given twice, an unknown id, `fixed` with a commit that is not in `commits`, `disputed` with empty evidence, and uncommitted files (as `report_problems` does).

- [ ] **Step 1: Write the failing tests**:
  - Unit (`fix_problems`): each repair line on its own; a clean answer gives `[]`.
  - Integration, with the fake engine (extend `FakeEngine.open_session` to record `session_id` and to accept no `workspace` for reviewer sessions):
    - `test_rounds_one_and_two_resume_the_coding_session`: the `session_id` equals `run.session_id`, and the profile is unchanged.
    - `test_round_three_is_a_fresh_session_one_tier_up`: a new `session_id`, the profile of `next_tier`, and a `tier_bump` event.
    - `test_opus_stays_opus_at_round_three`: `tier_now == "complex"` before and after the round; the `tier_bump` event has `from == to`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** Generalize `_turns` to take the schema and the problem check as parameters. Do not copy it. `drive` keeps its behaviour.
- [ ] **Step 4: Run** the tests from Step 2, then the whole `test_development_service.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: fix rounds: resume, then a fresh session one tier up (MERIDIAN-154)`.

---

### Task 7: The gate — the checks under `srt`, the secret scan, the audit, semgrep

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/gate.py`
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py` (`srt_settings`)
- Test: `packages/meridian-core/tests/integration/test_development_gate.py`

**Interfaces:**
- Consumes: `RunFolder.env`, `HOME_DENY`, `Workspaces.deny_read`, `Workspaces.uses_gradle`, `changed_files` (Task 3), `clean`, `hide_of`, `usable_checks` (the plan's checks, as in `brief._checks`).
- Produces:
  - `class GateUnavailable(Exception)`. Its text is `The gate needs <tool>: install it (see the RUNBOOK)`.
  - `@dataclass(frozen=True) GateResult(findings: list[NewFinding], notes: list[str])`. `notes` holds lines such as `dependency audit: skipped (no uv.lock or package-lock.json)`.
  - `async run_gate(*, run: DevRunRow, folder: RunFolder, workspaces: Workspaces, settings: DevelopmentSettings, check_command: str, plan_checks: Sequence[str], head: str, deadline: float) -> GateResult`. `deadline` is a `loop.time()` value, from the `code` time cap.
  - `Workspaces.srt_settings(run: DevRunRow, *, allowed_domains: Sequence[str], local_binding: bool) -> Path`. It writes `<run>/srt-settings.json`: `filesystem.allowWrite = [run root]`, `filesystem.denyRead` = the session's deny list, `network.allowedDomains`, and `network.allowLocalBinding` only for a Gradle repo. The file is removed first and opened with `"x"`, so a link the agent planted is never followed.
  - The sandboxed command is `["srt", "--settings", str(path), "sh", "-c", f'. "{java_proxy}"; {command}']`. Its `cwd` is the clone. Its environment is the allowlisted variables of Meridian (as `ENV_ALLOW`) plus `folder.env`, and nothing else.
  - Outside the sandbox the commands get only `PATH`, `HOME`, `LANG` and `TMPDIR`:
    - `gitleaks git --no-banner --redact --report-format json --report-path <tmp> --log-opts "<base_sha>..<head>" <clone>`;
    - for a uv repo: `uv export --frozen --no-hashes --no-emit-project --format requirements-txt`, then `pip-audit --no-deps --disable-pip --format json -r <file>`;
    - for npm: `npm audit --omit=dev --json`;
    - `semgrep scan --config p/default --metrics off --json --quiet <changed files>`.

    The audit and semgrep also run at `base_sha` (in a `git worktree add --detach` of the base in the run folder, removed after). A result that is also at the base gets severity `pre_existing`.
  - Findings:
    - A failing check: source `gate:check`, `scenario = f"`{command}` failed (exit {code}):\n{tail}"`, where `tail` is the last 40 lines, cleaned. `path`, `line` and `quote` are null.
    - gitleaks: source `gate:gitleaks`, no quote (see Rulings).
    - pip-audit or npm: source `gate:audit`, `scenario = "<package> <version>: <advisory id> (fixed in <versions>)"`.
    - semgrep: source `gate:semgrep`, with `path`, `line` and `quote` from the head.
  - Cleaning: each output passes `clean(text, hide_of(folder), limit=None)`. It also replaces every `://<user>:<password>@` with `://<hidden>@`, which removes the proxy credential.

- [ ] **Step 1: Write the failing tests.** Real git, a real `sh` and real tools when installed. `pytest.importorskip`-style skips name the missing tool. A fake `srt` script on `PATH` records its argv and runs the rest, so the test of the argv and the settings always runs:
  - `test_the_check_runs_under_srt_with_the_agents_profile`: the argv starts with `srt --settings`. The settings JSON has `allowWrite == [run root]`, `~/.ssh` in `denyRead`, the run's `allowed_domains`, and no `allowLocalBinding` for a non-Gradle repo. The command's environment has no variable outside the allowlist plus `folder.env`; set `TW_SECRET=x` in the test process and assert it is absent.
  - `test_a_failing_check_is_an_important_finding_with_a_clean_tail`: the check prints the run root and `http://u:p4ss@127.0.0.1:1/`. The finding's scenario has `.` and `://<hidden>@`, and has neither the run root nor `p4ss`.
  - `test_a_plan_check_runs_after_the_check_command`.
  - `test_a_secret_in_a_branch_commit_is_a_finding_without_the_secret` (skips without gitleaks).
  - `test_a_missing_tool_raises_gate_unavailable` (an empty `PATH` dir for `srt`).
  - `test_a_repo_without_a_lock_file_notes_the_skipped_audit`.
- [ ] **Step 2: Run** `uv run --package meridian-core pytest -q packages/meridian-core/tests/integration/test_development_gate.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `gate.py` and `srt_settings`. Before you write the call, check the `srt` command-line form with `srt --help` (`npm install -g @anthropic-ai/sandbox-runtime`). When its flag names differ from the ones above, use the real ones and keep the same profile.
- [ ] **Step 4: Run** the tests from Step 2. Expected: PASS, with skips only for tools that are not installed.
- [ ] **Step 5: Commit** `feat: the gate: checks under srt, gitleaks, the audit and semgrep (MERIDIAN-154)`.

---

### Task 8: Push, the PR and the ticket steps

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/integrations/github_pulls.py`
- Create: `packages/meridian-core/src/meridian/application/development/publish.py`
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py` (`CodeHost`, `PullRequest`)
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py` (`push`)
- Modify: `packages/meridian-core/src/meridian/application/development/readiness.py` (`repo_path`)
- Modify: `packages/meridian-core/src/meridian/application/tickets/ports.py` (`IssueTracker.start`), `.../tickets/service.py` (`note_pr`), `adapters/integrations/plane.py`, `adapters/integrations/github.py`
- Test: `packages/meridian-core/tests/integration/test_development_publish.py`, `packages/meridian-core/tests/unit/test_github_pulls.py`, the tracker adapter tests

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) PullRequest(number: int, url: str)`.
  - `class CodeHost(Protocol)`:
    - `async find_pull(self, owner: str, repo: str, branch: str) -> PullRequest | None`: `GET /repos/{o}/{r}/pulls?head={o}:{branch}&state=open`;
    - `async open_pull(self, owner: str, repo: str, *, head: str, base: str, title: str, body: str) -> PullRequest`.
  - `GitHubPulls(settings: TrackerSettings, client: httpx.AsyncClient)` implements `CodeHost`. It uses the same headers and `with_retry` as `GitHubTracker`.
  - `repo_path(url: str) -> tuple[str, str]`: `git@github.com:o/r.git` or `ssh://git@github.com/o/r.git` gives `("o", "r")`.
  - `Workspaces.push(run: DevRunRow, repo: RepoRow) -> Literal["pushed", "rejected"]`. Under the repo's lock:
    1. `git fetch --no-tags <clone> +refs/heads/<branch>:refs/heads/<branch>` into the bare clone;
    2. `git push <repo.url> refs/heads/<branch>:refs/heads/<branch>`, with no `+` and no `--force`.

    A refusal whose text has `[rejected]`, `non-fast-forward` or `fetch first` gives `"rejected"`. Any other error raises `GitError`.
  - `IssueTracker.start(handle) -> None`. Plane: when the ticket's state group is `backlog` or `unstarted`, it moves to the first state of group `started` (by `sequence`). GitHub: nothing.
  - `TicketService.note_pr(row: TicketLinkRow, url: str) -> None`: `comment(handle, f"PR: {url}")`, then `start(handle)`.
  - `pr_body(*, order: Mapping[str, object], proof: str, report: Mapping[str, object], spec: Sequence[SpecEntry], open_findings: Sequence[FindingRow], link: str, run_id: UUID) -> str`. `proof` is the brief's proof part as text. It ends with `meridian-key: {run_id}`.
  - `async publish(...) -> PullRequest | NewFinding`. It pushes, finds or opens the PR, writes `push` and `pr_opened` events, and calls `note_pr` when the work order has a made ticket link. A ticket error is logged and becomes an event detail; it does not fail the run. A rejected push returns `NewFinding("gate:push", "important", "Commit on top; do not rewrite pushed commits")`.

- [ ] **Step 1: Write the failing tests**:
  - `test_github_pulls.py` with `httpx.MockTransport` (recorded response shapes):
    - `open_pull` posts `{"title", "head": branch, "base", "body"}` to `/repos/o/r/pulls` and reads `number` and `html_url`;
    - `find_pull` reads the first open PR, or None;
    - the token is never in an error text.
  - `test_development_publish.py`, with a real bare "remote" (a local path stands in for the SSH URL, as the workspace tests do):
    - `test_the_branch_is_pushed_and_never_forced`;
    - `test_a_rewritten_pushed_commit_is_refused_as_a_finding`: push, then amend in the clone and push again → `"rejected"` → the finding text is exactly `Commit on top; do not rewrite pushed commits`;
    - `test_a_branch_already_on_the_remote_fast_forwards`;
    - `test_an_open_pr_for_the_branch_is_reused`;
    - `test_the_pr_body_has_the_parts_and_the_key`;
    - `test_the_ticket_gets_the_pr_comment_and_moves_to_started` (a fake tracker);
    - `test_a_work_order_without_a_ticket_skips_the_ticket_steps`.
  - Plane adapter: `start` moves a `backlog` ticket to the first `started` state, and leaves a `completed` one alone.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** `hide=[repo.url]` on the push when the URL is a path, as `prepare` does.
- [ ] **Step 4: Run** the tests from Step 2. Expected: PASS.
- [ ] **Step 5: Commit** `feat: push, the PR and the ticket steps (MERIDIAN-154)`.

---

### Task 9: The loop and the states — from `coded` to `pr_open`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/loop.py`
- Modify: `packages/meridian-core/src/meridian/application/development/service.py`
- Modify: `packages/meridian-core/src/meridian/application/development/readiness.py` (`tag`)
- Modify: the composition root that builds `DevelopmentService` (`apps/meridian-cli/.../serve.py`, the API's app factory). It passes `hosts: Mapping[str, CodeHost]`, built from the `github` trackers with one `httpx.AsyncClient`.
- Test: `packages/meridian-core/tests/integration/test_development_service.py`

**Interfaces:**
- Consumes: everything from Tasks 1–8.
- Produces:
  - `CAP = 5` in `loop.py`.
  - `class ReviewLoop`: `__init__(self, store, authoring, declaration, tickets, hosts, run, repo, job)` and `async drive(self) -> LoopOutcome`. `LoopOutcome` is `Literal["pr_open", "failed"]` with a reason.
  - The order of the steps:
    1. `review`. Record code findings: `weakened_checks` on `base_sha..head`, for the ones that are not already open. If `reviewed_sha` is None, run a full `Reviewer.review`: `check_quotes` and then `merge_same` on its findings plus `spec_findings`; dropped findings are stored as `dropped` with the reason in `detail`. Else run `re_review` of `reviewed_sha..head` (see Rulings). Then set `reviewed_sha = head` and add a `review` event, whose detail holds the spec entry counts and `dropped`.
    2. While an `important` finding is `open` and `rounds_pre < CAP`: `review` → `fixing` with `rounds_pre + 1`, then `CodingRun(state="fixing").fix(round, open important findings)`.
       - For each answer: `fixed` gets a `fix` event and is judged by the re-review. `disputed` on a reviewer finding gets a `dispute` event, then `Reviewer.answer`: `dispute_accepted` or `dispute_rejected`, with a `dispute_answer` event. `disputed` on a code finding gets state `disputed`, with no answer.
       - Back to `review`: a scoped `re_review` of the round's commits with the reviewer findings answered `fixed`. `addressed` → `fixed`, with `closed_sha = head`. New findings are checked and added. Then `weakened_checks` runs again: a code finding that is gone is `fixed`.
    3. `gate` (`run_gate`). The gate findings are added. If any is Important and `rounds_pre < CAP`, go back to step 2 with them, then run the gate again. At the cap, continue.
    4. `publish`. A `gate:push` finding goes into step 2 like a gate failure. The run becomes `pr_open` with `pr_number`, `pr_url` and `ended_at`.
  - `ReviewFailed`, `GateUnavailable` and any other error give `failed` with a clean one-line reason, as `_code` does.
  - `DevelopmentService._run` dispatches by the state that `take_waiting` returned: `coding` → `_code` (as today); `review` → `ReviewLoop.drive`. A `coded` outcome releases the slot (`_fill_soon`), so the run is taken again as `review`.
  - `readiness.tag`:

    | State | Tag | Line under it |
    |---|---|---|
    | `review` | `Tag("work", "review", "round <rounds_pre> of 5")`; `"review"` alone at round 0 | |
    | `fixing` | `Tag("work", "fixing", "round <n> of 5 · <tier_now>")` | |
    | `gate` | `Tag("work", "gate", "the checks and the scans")` | |
    | `pr_open` | `Tag("work", "PR open", "#<pr_number>")` | |
    | `coded` | | "waits for a slot for the review" |

  - `OrderView` gains `pr_url: str | None`. `running` counts the `ACTIVE` states.
  - `brief(..., open_findings: Sequence[FindingRow] = ())`. On "Start again", `CodingRun._files` passes the run's `open` and `dispute_rejected` findings. The brief then gets the part `## The findings still open`, with `findings_text`. This is the spec's "on Start again: … the findings still open".

- [ ] **Step 1: Write the failing tests** in `test_development_service.py`. Extend `FakeEngine`:
  - a reviewer session (no `workspace`) returns scripted `review`, `re_review` and `answer` outputs by verb and prompt kind;
  - the coder's scripts commit in the real clone;
  - `hosts` is a fake `CodeHost`, and the remote is the test's bare repo.

  The tests, each through `start_wave` → `wait_idle`:
  - `test_a_clean_review_goes_through_the_gate_to_an_open_pr`: the events in order are `coded`, `review`, `gate`, `push` and `pr_opened`; the state is `pr_open`; the fake host got one `open_pull`.
  - `test_an_important_finding_starts_a_round_and_the_re_review_closes_it`.
  - `test_round_three_bumps_the_tier_and_the_cap_leaves_findings_open`: the reviewer keeps `not_addressed`; `rounds_pre == 5`; `tier_bump` once at round 3; the PR is still opened, and its body lists the open finding.
  - `test_a_dispute_is_answered_once_and_is_not_a_round`.
  - `test_a_weakened_check_is_raised_by_code_and_its_dispute_goes_to_the_owner`.
  - `test_a_failing_gate_check_goes_into_the_loop_as_a_round` (fake `srt` on `PATH`).
  - `test_a_nit_never_starts_a_round`.
  - `test_a_restart_interrupts_review_fixing_and_gate_runs`.
  - `test_start_again_after_a_review_re_reviews_the_new_commits` (`reviewed_sha` set; no second full review; the brief has "The findings still open" with the open finding's id).
  - `test_a_missing_gate_tool_fails_the_run_with_its_line`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** `loop.py`, the dispatch in `service.py`, `tag`, `OrderView.pr_url` and the composition-root wiring.
- [ ] **Step 4: Run** the tests from Step 2, then all of `packages/meridian-core/tests/integration/test_development_*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the review loop from coded to an open PR (MERIDIAN-154)`.

---

### Task 10: The page, the API and the docs

**Files:**
- Modify: `apps/meridian-api/.../development.py` (the view schema: `pr_url`), the generated client (`apps/meridian-web/src/lib/generated/`), `apps/meridian-web/src/lib/development.ts`, `apps/meridian-web/src/pages/plans/Development.tsx`
- Modify: `docs/RUNBOOK.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `docs/superpowers/specs/2026-12-09-development-stage-design.md` (the "The push comes with MERIDIAN-155" line)
- Test: the API route test of the view, `apps/meridian-web/src/lib/development.test.ts`

**Interfaces:**
- Consumes: `OrderView.pr_url` and the new tags (Task 9).

- [ ] **Step 1: Write the failing tests**:
  - API: the view has `pr_url` for a `pr_open` run.
  - Web unit tests:
    - the page polls while any run is in `coding`, `review`, `fixing`, `gate`, `coded` or `waiting`;
    - the elapsed time shows for `coding` and `fixing`;
    - a `pr_open` row links to its PR.
- [ ] **Step 2: Run** them (`uv run --package meridian-api pytest -q -k development`, `npm test --prefix apps/meridian-web -- development`). Expected: FAIL.
- [ ] **Step 3: Implement the page change with impeccable**, inside the house look. The Development column shows the new tags and, for `pr_open`, the PR number as a link (`target="_blank" rel="noreferrer"`). Render the page with a `pr_open` row and a `fixing` row, and check the screenshot before you call it done.
- [ ] **Step 4: Write the docs**:
  - RUNBOOK:
    - the states table gets `review`, `fixing`, `gate` and `pr_open`, each with what the owner does;
    - "Set up" gets the installs: `npm install -g @anthropic-ai/sandbox-runtime` (`srt`), `brew install gitleaks semgrep`, `uv tool install pip-audit`;
    - the fix loop and the gate get one short paragraph each;
    - "Known limits" gets: Start again re-reviews only the new commits.
  - ARCHITECTURE: the modules `findings`, `review`, `gate`, `publish` and `loop`.
  - CHANGELOG: an entry under "Added".
  - Spec: the line becomes "The push takes the same lock (MERIDIAN-154)."
- [ ] **Step 5: Run** the tests from Step 2, then `./scripts/check.sh`. Expected: exit 0.
- [ ] **Step 6: Commit** `feat: the Plans page shows the review states and the PR (MERIDIAN-154)`.

---

### Task 11: The live check (owner's machine, not CI)

**Files:**
- Create: `packages/meridian-core/tests/live/test_review_live.py`. It runs only with `MERIDIAN_RUN_AGENT_LIVE=1`, as the other live tests do.

- [ ] **Step 1: Write the live test.** It uses a local bare remote, the real Claude sessions (Haiku coder, Sonnet reviewer) and the real gate tools. A small Python repo has a check command and one work order with one `proof` scenario. Its first commit has a seeded `# noqa`.
  It asserts:
  - the `weakened-check` finding;
  - one fix round;
  - the gate under `srt` passes;
  - the branch is on the remote;
  - `open_pull` is called on a fake `CodeHost`. The real GitHub PR and the token permissions are MERIDIAN-155's live test, with the owner's test repo.
- [ ] **Step 2: Run** it with `MERIDIAN_RUN_AGENT_LIVE=1 MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run --package meridian-core pytest -q packages/meridian-core/tests/live/test_review_live.py`. Expected: PASS. Record the run's events in the PR body.
- [ ] **Step 3: Commit** `test: a live check of the review loop (MERIDIAN-154)`.
