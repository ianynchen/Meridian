# The work order page, read only — Implementation Plan (MERIDIAN-177)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only page for each work order's run, with a review brief and a guided walk that
one model turn writes for each head that waits on the owner.

**Architecture:** A new run state `pr_brief` works as `pr_review` does: the store's taker moves a
due `pr_open` run to it, a `PrBrief` step runs one reviewer turn and puts the run back in
`pr_open` with `brief`/`brief_sha`. A new service read `work_order` gathers the run, its findings
with their event history, the gate, the design calls and the brief into one view; one GET route
sends it; a new Next.js page renders it.

**Tech Stack:** Python 3.13, psycopg 3, yoyo migrations, FastAPI + pydantic, Next.js 16 / React,
vitest, pytest (real Postgres `_test` database), mypy.

**Spec:** `docs/superpowers/specs/2026-12-14-work-order-page-design.md` (parent:
`docs/superpowers/specs/2026-12-09-development-stage-design.md`, Part 3 "The page"). Mockups:
`docs/superpowers/specs/2026-12-09-development-stage/work-order.png`, `work-order-phone.png`.

## Global Constraints

- The new state is named `pr_brief`; columns `dev_run.brief jsonb NULL`, `dev_run.brief_sha text NULL`; migration `0044-dev-pr-brief.py`, `__depends__ = {"0043-dev-pr-review"}`; its rollback raises `'a run is in pr_brief: close or stop it first'` while a run is in `pr_brief`.
- `pr_brief` is in `ACTIVE` (it holds a slot). The brief needs no round: `rounds_post` never changes for it.
- Taker order: 0 PR review, 1 fix round or gate-only pass, 2 brief, 3 coded, 4 waiting.
- A brief is due when: `state = 'pr_open'`, `pr_number IS NOT NULL`, `verdict IN ('passes','has_issues')`, `verdict_sha = head_sha`, not due for a PR review, not due for a fix round or gate-only pass, `brief_sha IS DISTINCT FROM head_sha`, and no `failed` event on `head_sha` with `detail->>'brief'`.
- The gate-only clause of the taker gets `AND detail->>'brief' IS NULL`.
- `interrupt_runs` puts `pr_brief` back to `pr_open` (as `pr_review`).
- The tag of `pr_brief`: `Tag("work", "Writing the review brief", run.tier_now)`.
- The brief turn: the reviewer model of the run (`make_reviewer`), the DEC-0023 read tools at the head, the session verb `VERB` (`code-review`, so the code-review limits), system prompt `review-brief-system`, first prompt `review-brief`.
- The brief's stored shape: `{"sha", "overview", "tests", "security", "effort" (int 1–5), "effort_why", "walk": [{"path", "group", "sentence", "added", "removed"}]}`; every text cleaned with `clean(text, hide, limit=None, prose=True)` before it is stored.
- The walk check: each path of the diff once, in the model's order; an unknown path dropped; a changed file the model left out added at the end with `group = "Other files"`, `sentence = ""`.
- A failure: a `failed` event `{"brief": true, "reason": <cleaned line>}` on the head, then `pr_brief → pr_open`. The page shows `The review brief failed: <reason>`.
- The findings on the page: both stages; `dropped` not shown and not counted; open = `("open", "disputed", "dispute_rejected")` (`FOR_OWNER` in `publish.py`).
- Texts on the page with no brief: `The review brief is written when the PR waits on you.` (not due), `The review brief waits for a slot.` (due), and an older brief shows `for <old sha7>, the head is now <sha7>`.
- API route: `GET /documents/{document_id}/development/work/{work_order}`; an unknown work order → 404 through `LookupError`.
- Page route: `/projects/[id]/plans/work/[workOrder]?tdd=<tddId>`; it reads again every 60 s while the run's state is in `POLLED` or `brief_due` is true.
- The walk link of a file: `<pr_url>/files#diff-<sha256 hex of the path>` (GitHub's anchor), computed in the service.
- The page renders every text as text (no `dangerouslySetInnerHTML`).
- Every portal page change goes through the `impeccable` skill and a rendered screenshot check at desktop (1280) and phone (390) widths before "done".
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Type check: `uv run mypy --config-file packages/meridian-core/pyproject.toml packages/meridian-core/src`. The whole gate: `./scripts/check.sh`. Tests use only a `_test` database; never read `~/.config`.

## Review Focus

1. The owner pushes to the PR branch while the brief turn runs (the poll does not watch a `pr_brief` run, so the store's head changes only after the turn): the brief must carry the SHA it read, a new brief must be due once the poll writes the new head's verdict, and the page must say the brief is for an older head. → Task 3 test `test_an_owner_push_during_the_turn_keeps_the_old_sha`, Task 5 helper test `briefLine`.
2. A `has_issues` run at the round cap (5 of 5) with an Important finding open: the brief must be due (the owner decides), not wait for a fix round that never comes. → Task 1 test `test_a_brief_is_due_at_the_round_cap`.
3. A model walk that names a deleted file, a path twice, or a path outside the diff: the page must not show an invented file. → Task 2 test `test_check_walk_drops_unknown_and_repeated_paths`.
4. A work order with no run yet, or a run with no PR (coding, stopped): the page must still render the head and the sections that exist, with no error. → Task 4 test `test_a_run_with_no_pr_has_no_brief_and_no_walk`, Task 5 render check.
5. A finding text or an event detail that holds a path of the run folder or a token-like line: the API sends only cleaned text. → Task 3 test `test_the_stored_brief_is_cleaned`.

---

### Task 1: The state `pr_brief` in the store, the taker, the tag and the types

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0044-dev-pr-brief.py`
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py` (`RunState`, `ACTIVE`, `EventKind` gets `"brief"`, `DevRunRow` gets `brief: Json | None = None`, `brief_sha: str | None = None`; the `take_waiting` and `interrupt_runs` docstrings)
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py` (`_DEV_RUN`, `_RUN_FIELDS`, new `_due_fix(run)` and `_due_brief(run)`, `take_waiting`, `interrupt_runs`)
- Modify: `packages/meridian-core/src/meridian/application/development/readiness.py` (`tag`)
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`DevelopmentRunOut.state` Literal), `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (regenerate: `uv run python apps/meridian-api/src/meridian/adapters/api/openapi_dump.py` as the repo does it, then `npm run gen:api` in `apps/meridian-web`)
- Modify: `apps/meridian-web/src/lib/development.ts` (`POLLED` and `prHref` include `pr_brief`)
- Modify: `packages/meridian-core/tests/integration/test_development_service.py` (the autouse fixture `reviewed_prs` also sets `brief_sha`), `packages/meridian-core/pyproject.toml` and `pyproject.toml` (marker `unbriefed`)
- Modify: `docs/RUNBOOK.md` (the state table row and the restart line for `pr_brief`)
- Test: `packages/meridian-core/tests/integration/test_development_store.py`, `packages/meridian-core/tests/unit/test_development_readiness.py`, `apps/meridian-web/src/lib/development.test.ts`

**Interfaces:**
- Produces: `RunState` includes `"pr_brief"`; `ACTIVE` includes it; `EventKind` includes `"brief"`; `DevRunRow.brief: Json | None`, `DevRunRow.brief_sha: str | None`; `change_run(..., brief=..., brief_sha=...)` accepted; `take_waiting` returns a run in `pr_brief` when it is due; `_due_brief(run: str) -> str` (SQL text, alias in, as `_due_review`).

- [ ] **Step 1: Write the failing store tests** in `test_development_store.py`, by the file's own helpers (a run brought to `pr_open` with `verdict`, `verdict_sha = head_sha`):
  - `test_a_passing_head_is_due_for_its_brief`: `verdict="passes"`, `pr_review_sha` set → `take_waiting(2)` returns the run with `state == "pr_brief"` and `rounds_post` unchanged.
  - `test_a_brief_is_due_at_the_round_cap`: `verdict="has_issues"`, one open Important `pr` finding, `rounds_post = 5` → `pr_brief`.
  - `test_a_due_fix_round_comes_before_the_brief`: same with `rounds_post = 2` → `fixing`, `rounds_post == 3`.
  - `test_no_brief_while_checking_or_on_an_old_verdict`: `verdict="checking"` → None; `verdict="passes"` with `verdict_sha != head_sha` → None.
  - `test_no_brief_again_for_a_briefed_head`: `brief_sha = head_sha` → None.
  - `test_a_failed_brief_is_not_tried_again_on_its_head`: a `failed` event `{"brief": True, "reason": "x"}` on `head_sha` → None; a new head → due again.
  - `test_a_failed_brief_does_not_stop_the_gate_only_pass`: a repo with `has_ci = false`, `verdict="has_issues"` with no due finding and no `gate` event on the head, plus a failed brief event on the head → `take_waiting` returns `fixing` (the gate-only pass).
  - `test_the_review_comes_before_the_brief`: `pr_review_sha` NULL and `verdict="passes"` → `pr_review`.
  - `test_the_brief_holds_a_slot`: with `parallel = 1` and one run in `pr_brief`, a waiting run is not taken.
  - `test_a_stop_puts_pr_brief_back_to_pr_open`: `interrupt_runs("x")` → `pr_open`, an `interrupted` event, `stop_reason` unchanged.
  - `test_the_rollback_of_0044_is_refused_while_a_run_is_in_pr_brief` (as the 0043 test does it).

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest packages/meridian-core/tests/integration/test_development_store.py -k "brief" -v`
Expected: FAIL (`pr_brief` violates `dev_run_state_check`, unknown field `brief_sha`).

- [ ] **Step 3: Write migration 0044** as 0043 is written: `_OLD` = 0043's `_NEW`; add `'pr_brief'`; `ADD COLUMN brief jsonb, ADD COLUMN brief_sha text`; the rollback refuses with the exact text in Global Constraints, drops both columns, restores the check.

- [ ] **Step 4: Change `ports.py` and `store.py`.**
  - Factor the fix-round condition that is now inline in the `take_waiting` WHERE into `_due_fix(run: str) -> str`: `run.state = 'pr_open' AND run.pr_number IS NOT NULL AND run.verdict = 'has_issues' AND run.verdict_sha = run.head_sha AND (run.rounds_post < CAP AND _due_finding(run) OR NOT _due_finding(run) AND <has_ci = false> AND NOT EXISTS (<gate or failed gate-only event on the head>))`, with `AND detail->>'brief' IS NULL` added next to `detail->>'pr_review' IS NULL`. `CAP` goes in as a literal of the constant (the text is built once at import).
  - `_due_brief(run)`: the Global Constraints predicate, using `NOT _due_review(run) AND NOT _due_fix(run)`.
  - `take_waiting`: state `CASE` for `pr_open`: review → `pr_review`, brief → `pr_brief`, else `fixing`; the `rounds_post` increment also requires `NOT _due_brief('d')`; WHERE `... OR _due_fix('r') OR _due_review('r') OR _due_brief('r')`; ORDER `review 0, pr_open (fix) 1, brief 2, coded 3, else 4`.
  - `interrupt_runs`: `keep` adds `OR state = 'pr_brief'`.

- [ ] **Step 5: `readiness.tag`**: `pr_brief` → `Tag("work", "Writing the review brief", run.tier_now)`. Unit test `test_the_tag_of_pr_brief` in `test_development_readiness.py`.

- [ ] **Step 6: The fixture.** In `reviewed_prs`, when `fields` has `verdict_sha` and the test has no `@pytest.mark.unbriefed`, `fields.setdefault("brief_sha", fields["verdict_sha"])`. Register `unbriefed: the PR runs of the test keep brief_sha NULL` in both `pyproject.toml` marker lists, next to `unreviewed`.

- [ ] **Step 7: API Literal, OpenAPI, web.** Add `"pr_brief"` to `DevelopmentRunOut.state`; regenerate `openapi.json` and `api.d.ts`; add `pr_brief` to `POLLED` and to `prHref`'s states; a `development.test.ts` case that `polls` is true for a `pr_brief` row.

- [ ] **Step 8: RUNBOOK.** A row `| pr_brief | Meridian writes the review brief of the head that waits on you. The page shows "Writing the review brief · <tier>" | Nothing |` after `pr_review`; the restart line names `pr_brief` with `pr_review`.

- [ ] **Step 9: Run the tests and the type check**

Run: `uv run pytest packages/meridian-core/tests/integration/test_development_store.py packages/meridian-core/tests/integration/test_development_service.py packages/meridian-core/tests/integration/test_development_prfix.py packages/meridian-core/tests/integration/test_development_pr_review.py packages/meridian-core/tests/unit/test_development_readiness.py apps/meridian-api/tests/test_development_api.py -q && uv run mypy --config-file packages/meridian-core/pyproject.toml packages/meridian-core/src && (cd apps/meridian-web && npm test -- development)`
Expected: all pass, mypy clean.

- [ ] **Step 10: Commit** — `feat: the run state pr_brief — due rule, taker order, tag (MERIDIAN-177)`

---

### Task 2: The brief's pure parts, its prompts and `Reviewer.brief`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/prbrief.py` (pure part only in this task)
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` (`review_brief_system`, `review_brief_prompt`)
- Modify: `packages/meridian-core/src/meridian/application/development/review.py` (`BRIEF_SCHEMA`, `Reviewer.brief`)
- Test: `packages/meridian-core/tests/unit/test_development_prbrief.py`, `packages/meridian-core/tests/unit/test_development_review.py`

**Interfaces:**
- Produces (in `prbrief.py`):
  - `@dataclass(frozen=True) class WalkStep: path: str; group: str; sentence: str; added: int; removed: int`
  - `check_walk(raw: Sequence[Mapping[str, object]], stat: Mapping[str, tuple[int, int]]) -> list[WalkStep]` — `stat` is path → (added, removed), in diff order.
  - `history(finding: FindingRow, events: Sequence[DevEventRow]) -> list[DevEventRow]` — the events whose `detail["finding"] == str(finding.id)`, in `id` order (`finding`, `fix`, `dispute`, `dispute_answer`).
  - `brief_findings_text(findings: Sequence[FindingRow], events: Sequence[DevEventRow]) -> str` (not `review.findings_text`, which has no history) — each finding that is not `dropped`: severity, source, `path:line`, state, scenario, then one line per history event (`fix: <commit>`, `dispute: <evidence>`, `answer: kept|accepted — <reason>`).
  - `gate_text(events: Sequence[DevEventRow], head: str) -> str` — the detail of the last `gate` event (on `head`, else the last one, marked "on <sha7>"), as indented JSON; `"No gate ran."` when none.
  - `calls_text(report: object) -> str`, `tests_text(report: object) -> str` — from `report["calls"]` (one `- ` line each) and `report["tests"]` (`- <scenario>: <path>::<name>`); `"None."` when empty or missing.
- Produces (in prompts): `review_brief_system() -> str`; `review_brief_prompt(work_order: str, sources: str, package: str, findings: str, gate: str, calls: str, tests: str) -> str` (`Template(...).substitute` of `review-brief.md`).
- Produces (in `review.py`): `BRIEF_SCHEMA` = object with `overview`, `tests`, `security`, `effort_why` (strings), `effort` (`{"type": "integer", "minimum": 1, "maximum": 5}`), `walk` (list of objects `path`, `group`, `sentence`); `Reviewer.brief(self, work_order: str, package: str, findings: str, gate: str, calls: str, tests: str) -> dict[str, object]` — one `_ask(review_brief_system(), review_brief_prompt(work_order, self._sources, package, ...), BRIEF_SCHEMA)`.

- [ ] **Step 1: Write the failing unit tests**
  - `test_check_walk_keeps_the_model_order_and_the_stat_counts`: stat `{"a.py": (3, 1), "b.py": (10, 0)}`, raw `[b.py, a.py]` → `[WalkStep("b.py", g, s, 10, 0), WalkStep("a.py", g, s, 3, 1)]`.
  - `test_check_walk_drops_unknown_and_repeated_paths`: raw `[a.py, gone.py, a.py]` → one `a.py`; `gone.py` absent.
  - `test_check_walk_adds_left_out_files_at_the_end`: raw `[a.py]`, stat has `b.py` → last step `WalkStep("b.py", "Other files", "", 10, 0)`.
  - `test_history_is_the_events_of_the_finding_in_order` and `test_brief_findings_text_leaves_out_dropped_findings_and_gives_the_history` (a fix and a rejected dispute: the text holds `fix: ` and `answer: kept — `).
  - `test_gate_text_of_the_head_and_of_none`; `test_calls_and_tests_text_with_and_without_a_report`.
  - In `test_development_review.py`: `test_brief_asks_once_with_the_brief_prompts` (the scripted engine sees `review_brief_system()` as the system prompt, `BRIEF_SCHEMA` as the schema, and the verb `VERB`).

- [ ] **Step 2: Run them to see them fail** — `uv run pytest packages/meridian-core/tests/unit/test_development_prbrief.py packages/meridian-core/tests/unit/test_development_review.py -k brief -v` → FAIL (no module `prbrief`).

- [ ] **Step 3: Implement** the functions with the signatures above; prompts by the pattern of `pr_review_prompt`.

- [ ] **Step 4: Run them to see them pass**, plus `uv run pytest packages/meridian-core/tests/unit -q -k "prompt"` (the prompt hash check still passes; the `.md` files do not change).

- [ ] **Step 5: Commit** — `feat: the review brief's pure parts, prompts and Reviewer.brief (MERIDIAN-177)`

---

### Task 3: The `PrBrief` step, the diff counts and the service branch

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/prbrief.py` (class `PrBrief`)
- Modify: `packages/meridian-core/src/meridian/application/development/workspace.py` (`numstat`)
- Modify: `packages/meridian-core/src/meridian/application/development/service.py` (`_run` branch `pr_brief` → `_brief_pr`)
- Test: `packages/meridian-core/tests/integration/test_development_pr_brief.py` (new), `packages/meridian-core/tests/integration/test_development_workspace.py`

**Interfaces:**
- Consumes: Task 1 (`pr_brief`, `brief`, `brief_sha`, `"brief"` event kind), Task 2 (all of `prbrief.py`'s pure part, `Reviewer.brief`).
- Produces:
  - `Workspaces.numstat(self, run: DevRunRow, since: str, head: str) -> dict[str, tuple[int, int]]` — `git diff --numstat -z --no-renames --diff-filter=d since head`; a binary file (`-`) counts `(0, 0)`; diff order kept.
  - `class PrBrief: __init__(self, store, authoring, declaration, run: DevRunRow, repo: Callable[[], Awaitable[RepoRow]], job: Job)`; `async def drive(self) -> None` — the same contract as `PrReview.drive` (raises `RunGone`; every other end puts the run back in `pr_open`).

- [ ] **Step 1: Write the failing tests.** `test_development_pr_brief.py` builds its world as `test_development_pr_review.py` does (import its fixtures the same way; a scripted engine that answers the brief session by `BRIEF_SCHEMA`); the run comes to `pr_open` by the real path, gets `verdict="passes"`, `verdict_sha=head` (mark the module `pytest.mark.unbriefed`), then `take_waiting` gives `pr_brief`:
  - `test_the_brief_is_stored_with_its_sha_and_the_run_is_back_in_pr_open`: `run.brief["sha"] == head`, `run.brief_sha == head`, `run.brief["effort"] == 2`, a `brief` event on head, state `pr_open`, `rounds_post` unchanged.
  - `test_the_walk_is_checked_against_the_diff`: the script names a path not in the diff and leaves one out → the stored walk has no unknown path and ends with the left-out file in `"Other files"`, with its `added`/`removed` from `numstat`.
  - `test_the_prompt_has_the_findings_gate_calls_and_tests`: the first prompt of the session holds a finding's scenario, `fix: `, a gate step, a design call of the report and a test path.
  - `test_the_stored_brief_is_cleaned`: the script's `overview` holds the run folder's path → the stored text does not.
  - `test_a_failed_turn_records_failed_and_goes_back_to_pr_open`: the script gives no structured output → a `failed` event with `detail == {"brief": True, "reason": ...}` on head, state `pr_open`, `brief_sha` NULL; `take_waiting` does not give it again.
  - `test_an_owner_push_during_the_turn_keeps_the_old_sha`: the scripted turn pushes a commit to the PR branch of the remote → `brief_sha` is the old head; then `change_run` writes the new head with `verdict="passes"`, `verdict_sha=<new>` (as the poll does) → `take_waiting` gives `pr_brief` again.
  - `test_an_owner_push_before_the_turn_moves_the_head` (as `PrReview`: `reset` returns another tip → a `push {"outside": True}` event, `head_sha = tip`, no turn).
  - In `test_development_service.py` (marked `unbriefed`): `test_a_passing_run_gets_one_brief_per_head` — through `DevelopmentService`'s fill, the brief session runs once; a second fill starts nothing.
  - In `test_development_workspace.py`: `test_numstat_counts_lines_and_leaves_deleted_files_out`.

- [ ] **Step 2: Run them to see them fail** — `uv run pytest packages/meridian-core/tests/integration/test_development_pr_brief.py -v` → FAIL (no `PrBrief`).

- [ ] **Step 3: Implement `numstat`, `PrBrief` and `_brief_pr`.** `PrBrief` follows `PrReview`'s shape: `_Stop` lines, `_failed`, `_end` (`change_run(id, "pr_brief", "pr_open", event, **fields)`), `_clean`. The turn: `reset` to head (owner push → end as `PrReview` does); `CodingRun(..., state="pr_brief").read_brief()` gives `brief.text` (the work order); `fork`, `package(..., limit=prompt_chars)`, `numstat`; `findings`, `dev_events`; `make_reviewer(job, repo, run, head, brief=brief.text, instructions=await ws.instructions(run))`; `reviewer.brief(brief.text, package, brief_findings_text(...), gate_text(...), calls_text(run.report), tests_text(run.report))`; `ReviewFailed` → `_Stop("The brief gave no answer: <line>")`; store `brief={"sha": head, ..., "walk": [asdict(s) for s in check_walk(...)]}` (each text cleaned), `brief_sha=head`, event `NewEvent("meridian", "brief", head, {"effort": n})`. An owner push during the turn needs no code: the brief keeps the SHA it read, and the poll writes the new head after the turn. `service._run`: `elif run.state == "pr_brief": await self._brief_pr(run, job)`, written as `_review_pr`.

- [ ] **Step 4: Run them to see them pass**, plus `uv run pytest packages/meridian-core/tests/integration -q -k "development"` and mypy.

- [ ] **Step 5: Commit** — `feat: the review brief turn — PrBrief, numstat, the service branch (MERIDIAN-177)`

---

### Task 4: The work order view and its API route

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/service.py` (`WorkOrderView` and its parts; `async def work_order(self, tdd_id: UUID, work_order: str) -> WorkOrderView | None`)
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`WorkOrderOut` and its parts), `apps/meridian-api/src/meridian/adapters/api/development.py` (the GET route), `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts`
- Test: `packages/meridian-core/tests/integration/test_development_service.py`, `apps/meridian-api/tests/test_development_api.py`

**Interfaces:**
- Consumes: Task 1 (`brief`, `brief_sha`, `_due_brief` rule), Task 2 (`history`, `WalkStep`), `readiness.tag`, `publish.FOR_OWNER`.
- Produces (frozen dataclasses in `service.py`; `WorkOrderOut` mirrors them field for field):
  - `HistoryView(at: datetime, actor: str, kind: str, sha: str | None, text: str)` — `kind` is the event kind; `text` is `commit` / `evidence` / `"kept — <reason>"` or `"accepted — <reason>"` / `""` for `finding`.
  - `FindingView(id: UUID, stage: str, severity: Severity, source: str, state: FindingState, path: str | None, line: int | None, quote: str | None, scenario: str, open: bool, history: tuple[HistoryView, ...])`
  - `EventView(at: datetime, actor: str, kind: str, sha: str | None, detail: Mapping[str, object])`
  - `BriefView(sha: str, overview: str, tests: str, security: str, effort: int, effort_why: str, walk: tuple[WalkLink, ...])`, `WalkLink(path, group, sentence, added, removed, href: str | None)` — `href` from Global Constraints, None with no `pr_url`.
  - `WorkOrderView(run_id, plan_id, work_order, title, state, tag: Tag, repo: str, branch, pr_url, pr_number, head_sha, base_sha, ci: str | None, tier_start, tier_now, model_start: str | None, model_now: str | None, rounds_pre, rounds_post, cap: int, verdict, verdict_sha, verdict_reasons, brief: BriefView | None, brief_due: bool, brief_failed: str | None, findings: tuple[FindingView, ...], unchecked: Mapping[str, Sequence[str]], calls: tuple[str, ...], gate: Mapping[str, object] | None, gate_sha: str | None, events: tuple[EventView, ...])`.
  - Rules: the newest run of `work_order` among the TDD's runs (`created_at`); None when none (the route raises `LookupError(f"no run of {work_order}")`); findings without `dropped`, open first (open Important, open Nit, then the rest by `round`, `severity`); `brief_due` is the Python mirror of `_due_brief` from the run and its events (same conditions; `test_brief_due_matches_the_store` checks both on the same rows); `brief_failed` = the reason of a `failed` brief event on `head_sha`; `unchecked` = the last `review` event's `unchecked`; `gate` = the last `gate` event's detail; `ci` = the last `ci` event's `result` on head; `events` newest first; `model_*` = `job.settings.coder[tier]` (None with no job).
- Route: `@router.get("/work/{work_order}", summary="One work order's run: the page's read")` → `WorkOrderOut`.

- [ ] **Step 1: Write the failing tests.** Service (integration, real store): `test_the_view_of_a_briefed_run` (each section filled from rows the test writes: a finding with a fix and a rejected dispute → `history` kinds `["finding", "fix", "dispute", "dispute_answer"]`; a dropped finding absent; the brief's walk `href` is `<pr_url>/files#diff-<sha256>`), `test_a_run_with_no_pr_has_no_brief_and_no_walk`, `test_the_newest_run_of_the_work_order_is_shown`, `test_brief_due_matches_the_store`, `test_an_unknown_work_order_is_none`. API: `test_get_work_order_answers_the_view` (shape and a field from each section) and `test_get_work_order_404`.

- [ ] **Step 2: Run them to see them fail.**

- [ ] **Step 3: Implement** the view, the schemas (`from_attributes=True` as `DevelopmentOut`) and the route; regenerate `openapi.json` and `api.d.ts`.

- [ ] **Step 4: Run them to see them pass**, plus `uv run pytest apps/meridian-api/tests -q`, mypy, and `diff <(fresh dump) apps/meridian-web/openapi.json` is empty.

- [ ] **Step 5: Commit** — `feat: the work order view and GET /development/work/{work_order} (MERIDIAN-177)`

---

### Task 5: The work order page and the link from the Plans page

**Files:**
- Create: `apps/meridian-web/src/app/projects/[id]/plans/work/[workOrder]/page.tsx` (and section components next to it, as the builder splits them)
- Create: `apps/meridian-web/src/lib/workOrder.ts`, `apps/meridian-web/src/lib/workOrder.test.ts`
- Modify: `apps/meridian-web/src/app/projects/[id]/plans/Development.tsx` (the work order id links to the page with `?tdd=`)
- Modify: `apps/meridian-web/src/lib/generated/client.ts` only if the generated client needs the new call registered (follow how `getDocument` is exposed)

**Interfaces:**
- Consumes: Task 4's `WorkOrderOut` through the generated client; `development.ts` `POLLED`.
- Produces (pure, in `workOrder.ts`): `pollsWorkOrder(v: WorkOrder | null): boolean`; `briefLine(v: WorkOrder): string | null` (the three no-brief texts and the older-head line of Global Constraints; `The review brief failed: <reason>`); `tierLine(v: WorkOrder): string` (`"small → standard (haiku, then sonnet)"`; one tier → `"standard (sonnet)"`; model names omitted when null); `roundsLine(v: WorkOrder): string` (`"before the PR 2 of 5 · after it 5 of 5"`); `findingCounts(v: WorkOrder): { open: number; closed: number }`; `walkGroups(v: WorkOrder): { group: string; steps: WalkLink[] }[]` (consecutive steps of one group together, numbering continues across groups); `workOrderHref(projectId: string, tddId: string, workOrder: string): string`.

- [ ] **Step 1: Write the failing vitest tests** in `workOrder.test.ts`: one per helper, with the exact strings above, including `briefLine` for: not due, due, failed, brief for an older head (`for 4f10a2e, the head is now 9c2e41b`), current brief (null).

- [ ] **Step 2: Run them to see them fail** — `cd apps/meridian-web && npm test -- workOrder` → FAIL.

- [ ] **Step 3: Implement the helpers, then the page with the `impeccable` skill**, in the mockup's section order (head, Review brief, Guided walk, Findings with collapsed History — open for the first open finding — Closed findings collapsed, Pre-existing lines, Not checked, Design calls, Gate, Audit trail collapsed), the house look of the Plans page, the tag classes of `Development.tsx`, links with `target="_blank" rel="noreferrer"` for GitHub, text only. Reads `GET .../work/{workOrder}` on load and every 60 s while `pollsWorkOrder`. A 404 shows "No run of <workOrder>." with a link back to Plans.

- [ ] **Step 4: Run** `npm test && npm run typecheck && npm run lint` in `apps/meridian-web` → all pass.

- [ ] **Step 5: Rendered check.** Start the web app against a test API answer (a recorded `WorkOrderOut` with every section filled, and one with no PR), take screenshots at 1280 and 390 widths, compare with `work-order.png` and `work-order-phone.png`, fix what differs from the house look. Save the screenshots in the task report folder (not in the repo).

- [ ] **Step 6: Commit** — `feat: the work order page, read only (MERIDIAN-177)`

---

## After the tasks

- The whole gate: `./scripts/check.sh` → exit 0.
- Record "Make a ticket for a Pre-existing finding" as its own Plane ticket (design non-goal).
