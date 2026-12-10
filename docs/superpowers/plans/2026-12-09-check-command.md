# Check Command Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a scan, an agent proposes the one command that runs a repo's checks; the owner edits and confirms it on the system's page.

**Architecture:** The scan reads a fixed list of files from the clone before it installs anything. A one-turn agent session (verb `check-propose`, no tools) turns them into a proposal, stored on the repo beside the owner's confirmed command. The scan's own result never depends on the proposal.

**Tech Stack:** Python, psycopg, yoyo, FastAPI, Next.js, the house `AgentEngine`.

**Spec:** `docs/superpowers/specs/2026-12-09-development-stage-design.md`, Part 1 "The check command" (PR #150, ticket MERIDIAN-151).

## Order and PR #150

The prompts `check-propose-system.md` and `check-propose.md` are in PR #150. Tasks 1 and 2 do not need them and start from `main` now. Task 3 starts when #150 is merged and this branch has `main` merged into it.

## Global Constraints

- Only the owner confirms a command. A new proposal never changes a confirmed command.
- A failed proposal never fails a scan.
- The proposal turn has no tools and no web. Its time cap is 300 s and it has at most 2 turns (one repair).
- The files come only from the clone: no symlink is followed, and each text is cut at 20,000 characters with the line `[cut: <n> characters more]`.
- Files read: `README*` at the root, `.github/workflows/*.yml` and `*.yaml`, `CLAUDE.md`, `AGENTS.md`, `Makefile`, `pyproject.toml`, `package.json`. All are at the root, except the workflows.
- All text on the page is STE. Text from a repo is never rendered as HTML. No local path reaches a stored text.
- Tests use only `_test` databases. Page work goes through impeccable, with rendered screenshots at desk and phone width.

## Deviations from the spec's data list

- `check_proposed` is `jsonb`, not `text`: the page must show where the command came from and what the owner must check. It holds `command`, `has_ci`, `why`, `unsure` and `files_hash`, or `error` and `files_hash`.
- `check_files` also lists each lock file at the root that exists (`uv.lock`, `poetry.lock`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`) with the text `[the file exists; its text is not given]`, never its content: the agent cannot see a lock file otherwise, and writes `uv sync` with no `--frozen`.
- The migration is `0037-check-command`; the development tables get the next number in MERIDIAN-153.

## Review Focus

1. A repo with a symlink `README.md -> ~/.ssh/id_ed25519`: the file is not read. Task 1.
2. The owner changes a repo's URL after they confirmed: the old command must not stay confirmed for another repo. Task 1.
3. A repo scanned before this feature, and a repo where the proposal failed: the owner can still type a command and confirm it. Tasks 1 and 2.
4. The owner confirmed `A` and a later scan proposes `B`: the page shows both, and `A` stays in force. Task 2.
5. Two scans with the same check files: the second uses no agent turn. Task 3.

---

### Task 1: The files, the store, the service and the API

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0037-check-command.py`, `packages/meridian-core/src/meridian/application/systems/check_files.py`
- Modify: `application/ports.py` (`RepoRow`, `SystemStore`), `adapters/store/store.py` (`_REPO_COLS`, two methods, `update_repo`), `application/systems/scan.py` (`ScanOutcome`), `application/systems/service.py`, `apps/meridian-api/src/meridian/adapters/api/schemas.py` and `systems.py`, then regenerate the web client as the repo does
- Test: `packages/meridian-core/tests/unit/test_check_files.py`, `tests/integration/test_systems_store.py`, `tests/integration/test_systems_service.py`, `apps/meridian-api/tests/test_systems_api.py`

**Interfaces (produces):**

```python
# check_files.py
MAX_CHARS = 20_000
def check_files(root: Path) -> tuple[tuple[str, str], ...]        # (relative path, text), sorted by path
def files_hash(files: Sequence[tuple[str, str]]) -> str           # sha256 hex

# ports.py: RepoRow gains, with defaults of None
check_command: str | None
check_proposed: dict[str, object] | None
has_ci: bool | None
check_confirmed_at: datetime | None

# SystemStore
async def propose_check(self, repo_id: UUID, proposed: dict[str, object]) -> None
async def confirm_check(self, repo_id: UUID, command: str, has_ci: bool) -> RepoRow

# ScanOutcome gains
check_files: tuple[tuple[str, str], ...] = ()

# service.py
type Proposer = Callable[[RepoRow, Sequence[tuple[str, str]]], Awaitable[dict[str, object]]]
def set_proposer(self, proposer: Proposer | None) -> None
async def confirm_check(self, system_id: UUID, repo_id: UUID, command: str, has_ci: bool) -> RepoRow
# RepoView gains
check: CheckView   # state: "confirmed" | "to confirm" | "not set"; tag: Tag; other: bool
```

`CheckView`: `confirmed` when `check_confirmed_at` is set (tag `ok`, "check command confirmed"); `to confirm` when only a proposal with a command exists (tag `you`, "confirm the check command"); else `not set` (tag `you`, "set the check command", with the proposal's error, or its first `unsure` line, as `why`). `other` is true when a confirmed command differs from the proposed one.

API: `PUT /systems/{system_id}/repos/{repo_id}/check`, body `{command: str, has_ci: bool}`, answer `RepoRowOut`. `RepoOut` gains the four fields and `check`.

- [ ] **Step 1: Write the failing tests**
  - `test_check_files_reads_the_listed_files_only`: a folder with each listed file, `src/README.md` and `setup.cfg` gives exactly the listed ones, sorted.
  - `test_check_files_follows_no_symlink`: a symlinked `README.md`, and a symlinked `.github` folder, both to outside, give nothing.
  - `test_check_files_cuts_a_long_file` and `test_check_files_reads_bad_utf8` (replacement characters, no error).
  - Store: the fields start as None; `propose_check` then `confirm_check` round-trip; `propose_check` after a confirm leaves `check_command`, `has_ci` and `check_confirmed_at`; `update_repo` with a new URL sets all four to NULL; with the same URL it keeps them.
  - Service: with a fake proposer, a scan stores its answer; a proposer that raises stores `{"error": <one line>, "files_hash": ...}` and the scan is `succeeded`; with no proposer, nothing is stored; `confirm_check` with an empty or two-line command raises `ValueError` ("Give the check command in one line"); `CheckView` for each state and for `other`.
  - API: confirm answers 200 and the detail shows it; an empty command 400; a repo of another system 404.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** `scan_repo` reads the files right after the clone, before `_install`, because an install can write files. The service stores the proposal after `finish_scan`.
- [ ] **Step 4:** Run the tests, then the repo's gate. Expected: PASS.
- [ ] **Step 5: Commit** `feat: a repo has a check command that the owner confirms`

### Task 2: The system's page

**Files:**
- Modify: `apps/meridian-web/src/app/systems/[id]/page.tsx`, `RepoTable.tsx`, `src/lib/systems.ts`, the styles that they use
- Test: `apps/meridian-web/src/lib/systems.test.ts`

**Interfaces:** Consumes the API of Task 1. Produces `checkLine(repo): { command: string | null; tag: Tag; other: string | null }` in `systems.ts`.

- [ ] **Step 1:** Load the impeccable skill and read `apps/meridian-web/.impeccable/surfaces/src-app-systems-page-tsx.md`.
- [ ] **Step 2: Write the failing tests** of `checkLine`: confirmed; to confirm; not set with an error; confirmed with another proposal.
- [ ] **Step 3: Build.** In the repo's cell: the command in the monospace face, with the tag. A "Check command" button beside "Edit" opens one in-page box with the house form: the command (filled with the confirmed one, else the proposed one), "This repo has CI on pull requests" (a checkbox), the `why` and `unsure` lines as plain text, and "Confirm". When `other` is true, the box also shows "The last scan proposes:" with that command and a "Use it" button that fills the field.
- [ ] **Step 4:** Run the web tests, the lint and the type check. Expected: PASS.
- [ ] **Step 5:** Render the four states at 1280 and 390 px, look at each screenshot, and fix what is wrong. Check keyboard focus: it goes back to the opener on Cancel and on Confirm.
- [ ] **Step 6: Commit** `feat: the system page shows and confirms the check command`

### Task 3: The proposal turn (after PR #150)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/check_propose.py`
- Modify: `application/assistants/prompts/__init__.py`, `application/systems/service.py`, `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`SESSION_VERBS`, and `VERB_TYPES`: `"check-propose": "researcher"`), `serve.py` (`build_runner`), `apps/meridian-web/src/lib/settings.ts` (`verbInfo`)
- Test: `packages/meridian-core/tests/unit/test_check_propose.py`, `tests/integration/test_systems_service.py`, `apps/meridian-cli/tests/test_serve.py`, `apps/meridian-web/src/lib/settings.test.ts`

**Interfaces:** Consumes `Proposer`, `files_hash`. Produces `class CheckProposer` with `__init__(self, engine: AgentEngine)` and `async def __call__(self, repo, files) -> dict[str, object]`; the output schema has `command` (string), `has_ci` (bool), `why` and `unsure` (lists of strings).

- [ ] **Step 1: Write the failing tests** with the house fake engine: the session has no tools, no web, verb `check-propose` and the system prompt with `ste.md` in front; the prompt holds each path and text; a two-line `command` gets one repair turn, and a second one raises; the time cap raises; the session is closed in each case. Service: with the same `files_hash` and no `error` in the stored proposal, the proposer is not called; after an `error`, it is. Serve: a settings save gives the service a proposer on the new engine.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement**, then run the tests and the gate. Expected: PASS.
- [ ] **Step 4: Live check, not in CI:** propose for the Meridian and Tradewind repos with the subscription, and compare each command with that repo's CI file. Put the two proposals in the report.
- [ ] **Step 5: Commit** `feat: the scan proposes the check command`
