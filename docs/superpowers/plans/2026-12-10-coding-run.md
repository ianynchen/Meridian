# Coding Run Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner presses "Start wave N" on the Plans page, and each work order of that wave gets a coding agent in its own clone, on the model of its tier. The agent commits only. The page shows each run.

**Architecture:** A new package `application/development/` with one part for each job: settings and readiness rules (pure), the workspace (git), the brief (pure), and `DevelopmentService`, which holds the state machine, the slots and the background tasks, as `TicketService` and `SystemsService` do. The engine gets one new parameter, `workspace`, that turns on the built-in tools of Tradewind 0.18.0. No step knows the next one: the service holds the order.

**Tech Stack:** Python, psycopg, yoyo, FastAPI, Tradewind 0.18.0, Next.js.

**Spec:** `docs/superpowers/specs/2026-12-09-development-stage-design.md`: "The flow of one work order", "Data", "Settings", "Part 1" up to "A design gap", "Restart", "The Plans page". Ticket MERIDIAN-153. The review, the gate, the push and the PR are MERIDIAN-154 and later.

## Global Constraints

- The agent commits only. It never pushes, merges, rebases, amends, resets with `--hard`, deletes a branch, checks out the base branch, changes git config or uses `gh`. Code refuses these, not only the prompt.
- The agent's session has no credential. Read deny list: `~/.config`, `~/.ssh`, `~/.claude`, `~/.codex`, `~/.aws`, `~/.docker`, `~/.npmrc`, `~/.pypirc`, `~/.netrc`, `~/.git-credentials`, `~/.zsh_history`, `~/.bash_history`, `~/.kube`, `~/.gnupg`, `~/.pgpass`, the folder of the bare clones, and each other run folder that exists when the session starts.
- The environment keeps only `PATH`, `HOME`, `USER` (without it Claude Code does not find its sign-in), `LANG`, `LC_*`, `TERM`, `TZ`, `TMPDIR`. Set on top: `GIT_TERMINAL_PROMPT=0`, and in the run folder `UV_CACHE_DIR`, `UV_TOOL_DIR`, `npm_config_cache`, `GRADLE_USER_HOME`, `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, and `MAVEN_OPTS=-Dmaven.repo.local=<run folder>/cache/m2`.
- Built-in tools only for the verb `code`: `Read`, `Edit`, `Write`, `Glob`, `Grep`, `Bash`. No web, no MCP server, no project settings.
- Each git command of Meridian runs with `-c core.hooksPath=/dev/null`.
- Limits: 2 runs at the same time (setting `parallel`); a coding session has 60 minutes and 400 tool calls (the shipped limits of the verb `code`).
- A wave is a barrier: a wave starts only when each work order of the earlier waves is merged or done.
- A refusal text, an error and an event `detail` hold no token, no `user:password@` and no local path outside the work folder.
- A restart never loses a commit: the clone and the branch stay.
- All page text is STE. Page work goes through impeccable, with rendered screenshots at desk and phone width. Tests use only `_test` databases. No test calls a live model; git tests use real temporary repos.

## Decisions (differences from the spec, or left open by it)

- **State `coded`.** The review comes in MERIDIAN-154. A run whose agent reports `done` gets the state `coded` ("waits for the review"). MERIDIAN-154 takes a `coded` run as its start. It holds no slot.
- **State `waiting`.** "Start wave" makes a row for each work order of the wave. A row with no free slot is `waiting`.
- **Bare clones** are `work_dir/repos/<repo name>-<first 8 of the repo id>.git`: a repo name is unique only in its system. Only the base branch is fetched, by URL, so a changed URL needs no repair.
- **The run's clone** uses `--no-hardlinks`: with hard links, a write by the agent to an object file would also change the bare clone.
- **The identity of the commits** is the owner's `git config user.name` and `user.email`, written to the clone's own config with `commit.gpgsign=false`: the agent cannot read `~/.config` or a signing key.
- **Workspace customizations.** Tradewind stops on a clone with `.mcp.json` or `.claude/settings.json` without a decision. The decision is `proceed` with the fingerprint of the scan: for a built-in session Tradewind always sets `setting_sources=[]` and `strict_mcp_config`, so the engine loads none of these files.
- **`[development]` is edited in `meridian.toml` only,** as `[sextant]` and `[[trackers]]` are. A save on the settings page keeps the table as it is.
- **The tables `dev_finding` and the PR columns** come with the tickets that write them.

## Review Focus

1. Meridian restarts while two runs are coding and one waits: the two become `interrupted`, the waiting one starts, and "Start again" continues on the same commits. Tasks 2 and 5.
2. The agent reports `done` with uncommitted files, on another branch, or with no commit. Task 5.
3. Two presses of "Start wave 1" at the same time, or in two tabs: one run for each work order. Tasks 2 and 5.
4. A commit message that holds the words "push" or "merge" is not refused; `git -C . push`, `git -c a=b push` and `cd x && git push` are. Task 1.
5. Closing the session never deletes the clone. Task 1.
6. A hook or a `core.fsmonitor` or `core.sshCommand` value that the agent wrote never runs in a git command of Meridian. The sandbox refuses a write to `.git/config` and `.git/hooks`; Meridian still passes its own values. Task 3.
7. A design gap: the run stops, one item is on the low-level TDD, and "Start again" turns on only when the item is closed. Task 5.

---

### Task 1: The settings and the engine

**Files:**
- Create: `application/development/__init__.py`, `application/development/settings.py`, `application/assistants/workspace.py`
- Modify: root `pyproject.toml` (Tradewind `v0.18.0`) and `uv.lock`, `application/assistants/engine.py`, `tradewind_engine.py`, `budget.py` (`SHIPPED_LIMITS["code"]`), `apps/meridian-cli/.../config.py` (`[development]`, `RUN_VERBS`, `VERB_TYPES["code"] = "coder"`), `docs/meridian.example.toml`, `apps/meridian-web/src/lib/settings.ts` (`verbInfo`)
- Test: `tests/unit/test_workspace_policy.py`, the engine tests, `apps/meridian-cli/tests/test_config.py`, `test_settings_file.py`

**Interfaces (produces):**

```python
# development/settings.py
Tier = Literal["small", "standard", "complex"]   # reuse the one of docmodel/queue.py
@dataclass(frozen=True)
class DevelopmentSettings:
    work_dir: Path                    # absolute; not inside a git repository
    coder: Mapping[Tier, str]         # each tier -> a profile name
    parallel: int = 2
    allowed_domains: tuple[str, ...] = DEFAULT_DOMAINS   # the six hosts of the spec

# engine.py
@dataclass(frozen=True)
class Workspace:
    """A session that works in a clone with the engine's own file and shell tools."""
    cwd: Path
    profile: str
    writable: tuple[Path, ...]
    deny_read: tuple[Path, ...]
    allowed_domains: tuple[str, ...]
    env: Mapping[str, str]            # never a secret: Tradewind stores it
    base_branch: str
# AgentEngine.open_session(..., workspace: Workspace | None = None)

# assistants/workspace.py (pure)
BUILTIN = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
ENV_ALLOW = ("PATH", "HOME", "USER", "LANG", "LC_*", "TERM", "TZ", "TMPDIR")
def git_rules(base_branch: str) -> list[Rule]     # Tradewind `shell` deny rules, recorded, each with its reason
```

`[development]` is optional: without it, development is not set up. Errors name the key: a `work_dir` inside a git repository, a tier with no profile, an unknown profile, a profile whose backend is not `claude` (built-in tools need it), `parallel` below 1, an unknown key. With a workspace, `open_session` uses its `cwd` and profile, the broker allows the six tools up to the cap of `code`, and `close` deletes neither the `cwd` nor another folder of the run. `workspace` with `tools` or `web` is a `ValueError`.

- [ ] **Step 1: Write the failing tests.** Rules: a table of commands with the expected outcome (Review Focus 4), also `git merge-base`, `git log --merges`, `git reset --hard`, `git reset HEAD x`, `git branch -D x`, `git branch --list`, `git checkout main`, `git checkout -- file`, `git switch main`, `git commit --amend`, `gh pr create`, `echo high`. Engine: the options built for a workspace (tools, writable, deny list, domains, env, rules, profile, cap), the `proceed` decision for a clone with `.mcp.json`, and that `close` keeps the clone. Config: each error, the defaults, and a settings save that keeps `[development]`.
- [ ] **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: an agent session can work in a clone (Tradewind 0.18.0)`

### Task 2: The store

**Files:**
- Create: `adapters/store/migrations/0039-development.py`, `application/development/ports.py`
- Modify: `adapters/store/store.py`
- Test: `tests/integration/test_development_store.py`

**Interfaces (produces):**

```python
RunState = Literal["waiting", "coding", "coded", "stopped", "failed", "interrupted", "merged", "closed"]
EventKind = Literal["started", "commit", "refused", "stopped", "failed", "interrupted", "again"]
# DevRunRow: id, tdd_id, plan_id, plan_revision_id, component, work_order, title, repo_id, branch, base_ref,
#   base_sha, head_sha, state, tier_start, tier_now, session_id, report (jsonb), gap_document_id,
#   gap_thread_id, stop_reason, error, created_at, started_at, ended_at
# DevEventRow: id, run_id, at, actor, kind, sha, detail (jsonb)
# DevQueueRow: tdd_id, started_from_wave, paused
class DevelopmentStore(Protocol):
    async def start_development(self, tdd_id, wave, runs: Sequence[NewRun]) -> list[DevRunRow]
        # one transaction: dev_queue (insert, or unpaused), and a `waiting` run for each work order with no
        # active run; a second call makes no second run
    async def dev_queue(self, tdd_id) -> DevQueueRow | None
    async def started_queues(self) -> list[DevQueueRow]
    async def set_paused(self, tdd_id, paused: bool) -> None
    async def dev_runs(self, tdd_id) -> list[DevRunRow]
    async def dev_run(self, run_id) -> DevRunRow | None
    async def take_waiting(self, parallel: int) -> DevRunRow | None
        # the oldest `waiting` run of a queue that is not paused -> `coding`, when fewer than `parallel`
        # runs are `coding`; one statement under a lock, so two callers never take one run or pass the limit
    async def change_run(self, run_id, expect: RunState, state: RunState, event: NewEvent, **fields) -> bool
        # the state and its event in one transaction; False when the state is not `expect`
    async def add_event(self, run_id, event: NewEvent) -> None
    async def dev_events(self, run_id) -> list[DevEventRow]
    async def interrupt_runs(self, reason: str) -> int      # `coding` -> `interrupted`, with an event each
```

A partial unique index on (`tdd_id`, `plan_id`, `work_order`) covers each state but `merged` and `closed`. `repo_id` has no foreign key that deletes a run: a removed repo keeps its runs. `dev_event` has no update and no delete method.

- [ ] **Step 1: Write the failing tests**: each method; two `start_development` calls at the same time; two `take_waiting` calls at the same time with one free slot; `change_run` with a wrong `expect`; `interrupt_runs`.
- [ ] **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: the store of the development runs`

### Task 3: The workspace

**Files:**
- Create: `application/development/workspace.py`
- Modify: `application/systems/git.py` only if its `_git` can be shared without a change for its callers
- Test: `tests/integration/test_development_workspace.py` (real git in `tmp_path`; no database)

**Interfaces (produces):**

```python
class Workspaces:
    def __init__(self, work_dir: Path) -> None
    def folder(self, run_id: UUID) -> RunFolder        # .root, .repo, .brief, .report, .env (the caches)
    async def prepare(self, run: DevRunRow, repo: RepoRow) -> str
        # fetch the base branch into the bare clone, clone to .repo, make the branch, set the identity;
        # returns base_sha. With an existing .repo it changes nothing and returns its base (Start again)
    async def state(self, run: DevRunRow) -> CloneState   # branch, head, commits since base (sha, subject), dirty paths
    async def has_file(self, run: DevRunRow, path: str) -> bool   # at the head, from git, never from the disk
    def deny_read(self, run_id: UUID) -> tuple[Path, ...]  # the bare clones and the other run folders now
    async def remove(self, run_id: UUID) -> None
```

One `asyncio.Lock` for each repo covers the fetch and the clone. A prepare that fails half-way removes its `.repo`, so the next start begins clean. A repo with no `user.name` in the owner's git config fails with "Set git user.name and user.email". Errors are `GitError` lines with local paths hidden.

- [ ] **Step 1: Write the failing tests**: prepare, then the branch, the base, the identity; two runs of one repo at the same time; Start again keeps the commits; a hook in `.git/hooks` and values in `.git/config` (`core.fsmonitor`, `core.hooksPath`) do not run in `state` (Review Focus 6); a fetch that fails; a new commit on the base branch is in the next run; `has_file` for `../x` is False.
- [ ] **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: the clones of the development runs`

### Task 4: The brief

**Files:**
- Create: `application/development/brief.py`
- Modify: `application/assistants/prompts/__init__.py` (`code_system`, `code_prompt`)
- Test: `tests/unit/test_development_brief.py`, `tests/unit/test_prompts.py`

**Interfaces (produces):** `def brief(declaration, work_order, plan, ancestors, *, base_branch, check_command, answers=()) -> str` (Markdown). Its parts are the list "The brief" of the spec, in that order: the work order without the tier fields; each `proof` scenario in full with the requirements and criteria that it cites, with their text; the items of the low-level TDD that `builds`, `follows` and `keeps` name in full, and one step more as the executor pass takes it (`passes.py`, `session_of`: share that selection, do not copy it); the plan's own Clarifications in `keeps`; the rules of the run; the base branch, the check command and the plan's `checks`; on a new start, the answer to the design gap. An id that a document no longer holds is named in a line "Not found: <id>", never dropped in silence.

- [ ] **Step 1: Write the failing tests** on a small plan with its ancestors: each part is there, nothing of another work order is there, `checks` "not given" gives no command, a missing id, a text with a code fence.
- [ ] **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: the brief of a coding run`

### Task 5: The service

**Files:**
- Create: `application/development/service.py`, `application/development/readiness.py` (pure)
- Test: `tests/unit/test_development_readiness.py`, `tests/integration/test_development_service.py` (a fake engine that writes commits in the real clone)

**Interfaces (produces):**

```python
class DevelopmentRefused(Exception): ...        # a press is off; the message is its reason
class DevelopmentService:
    async def view(self, tdd_id) -> DevelopmentView | None      # None: no queue
        # start: {wave, on, why}; paused; running, waiting, parallel; runs: for each work order its state tag
        # {kind, text}, the line under it, `again` {on, why}, the gap's document and item
    async def start_wave(self, tdd_id, wave: int, actor) -> None
    async def start_again(self, run_id, actor) -> None
    async def pause(self, tdd_id, actor) / resume(self, tdd_id, actor)
    def use_engine(self, engine: AgentEngine, settings: DevelopmentSettings | None, limits) -> None   # a settings save
    async def start(self) -> None        # at serve: interrupt `coding` runs, fill the slots, start the poll
    async def wait_idle(self) / aclose(self)
```

**Readiness** (the first reason wins): development is not set up in `meridian.toml`; no queue; the queue is out of date; the wave is not the lowest one that is not complete; a run of this wave goes; then for each component work order of the wave: the repo is not in the system; "Confirm the check command of <repo>"; "Use an SSH URL for <repo>"; "No GitHub token for <host>"; tickets not made for a work order that has a target. A work order is complete when its run is `merged` or its ticket reads `done`.

**A run:** take a slot; prepare the clone; write the brief; open the session (`code`, the profile of `tier_now`); one turn; then code checks the report: the branch is the run's, at least one commit since the base, no uncommitted file, one `tests` entry for each `proof` scenario with a path that exists at the head. Each problem goes back in a repair turn, up to `max_attempts` turns. Then `coded`, or `failed` with one line. `design_gap` raises one item that gates ratification on the low-level TDD (author `agent:coder`) and gives `stopped`. At the time cap or the tool cap: `failed` with that reason; the commits stay. Each new commit gets a `commit` event, and each refused command a `refused` event. After each end, the free slot is filled.

**The poll:** every 60 s, for each started queue that is not paused, read the status of the tickets of the lowest wave that is not complete; when the wave is complete, start the next one by the same rules (a reason that is not met shows on the page, it does not stop the poll). A run whose work order left the plan's latest ratified revision becomes `stopped` ("left the plan") when no session is active.

**Start again** (`stopped`, `failed`, `interrupted`): the same clone and branch, a new session, a brief from the current record, and the plan revision of the current queue entry.

- [ ] **Step 1: Write the failing tests**: each readiness reason; each state change above; the Review Focus points 1, 2, 3 and 7; the limit over two TDDs; pause with one run going and one waiting; a settings save during a run (the run keeps its engine); a poll that completes a wave; an engine that raises.
- [ ] **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: Meridian runs coding agents by waves`

### Task 6: The API and serve

**Files:**
- Create: `apps/meridian-api/.../development.py`
- Modify: `schemas.py`, the app (router, `DevelopmentRefused` → 409), `AppDeps`, `serve.py` (build, start, settings save, shutdown order), the generated web client
- Test: `apps/meridian-api/tests/test_development_api.py`, `apps/meridian-cli/tests/test_serve.py`

Routes under `/documents/{document_id}/development`: `GET`; `POST /start` {wave}; `POST /pause`; `POST /resume`; `POST /runs/{run_id}/again`. Each answers with the view. At shutdown, an active run is cancelled and becomes `interrupted`; it does not hold the stop for 60 minutes.

- [ ] **Step 1: Write the failing tests.** **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Commit** `feat: the development routes`

### Task 7: The Plans page

**Files:**
- Modify: `WorkQueue.tsx` (split out a `Development` part; the file is long), `globals.css`, `apps/meridian-web/DESIGN.md`
- Create: `apps/meridian-web/src/lib/development.ts` and its test

The mockups are `plans-development.png` and `plans-development-phone.png` of the spec. "Start wave N" asks in the page first, with the count for each tier ("2 small, 1 complex") and the line "An agent writes code in its own clone and commits. It cannot push." The column "Development" shows when a run exists. The page reads again every 3 s while a run is coding or waiting. The tier control is off from the start of a run ("The run has started"), and the API refuses it too (`set_queue_tier`). `coded` has the tag kind `work`, "coded", with the line "waits for the review".

- [ ] **Step 1: Write the failing tests** of the text functions. **Step 2:** Run them. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Render** with a stub API at 1280, 800 and 390 px: each state, the question, each "off" reason, a design gap. Check the focus, the keyboard and the contrast.
- [ ] **Step 5: Commit** `feat: the Plans page starts and shows the coding runs`

### Task 8: The documents and the live check

- [ ] **Step 1:** `docs/RUNBOOK.md` (set-up, each state, what to do, where the clones are), `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the spec where a decision above changes it.
- [ ] **Step 2: Live check, not in CI,** with the subscription, on a new local repo (a bare repo in a temp folder in the home folder, not under `/tmp`), a `_test` database and Haiku: one small work order from "Start wave" to `coded`; one with a missing contract fact, to `stopped`. Check in the clone: the commits, test first, no push. From a second session in the same workspace settings: a read of a fake secret in a denied folder is refused, `git push` is refused with its reason, and `security find-generic-password` without `-w` finds nothing. Delete the folder after it.
- [ ] **Step 3: Commit** `docs: the coding run`
