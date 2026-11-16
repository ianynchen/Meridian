# PRD → FRD journey, slice 1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner runs `meridian serve` on the local Postgres, opens the portal, creates a PRD from a title and two boxes, and gets a real, isolated Claude draft as one suggestion to accept or reject.

**Architecture:** The core gains an `agent_run` table (the per-document lock) and an assistants module: a runner that drives an `AgentEngine` protocol through the repair loop and stores the result with `submit_draft` in the run's transaction. `TradewindEngine` implements the protocol with Tradewind 0.14 (`isolated=True`, deny-all broker, empty working folder). `meridian serve` loads `meridian.toml`, migrates, fails stale runs, and serves the FastAPI app; the Next.js portal calls it through a generated client.

**Tech Stack:** Python 3.13, FastAPI, uvicorn, psycopg 3, yoyo, Tradewind v0.14.0 (git tag), Next.js 16 / React 19, `openapi-typescript` + `openapi-fetch`, Vitest, pytest, Docker `pgvector/pgvector:pg18` for tests.

**Spec:** `docs/components/prd-frd-journey.md` (§1, §2, §3 "draft (PRD)", §5 slice-1 parts), DEC-0015, DEC-0018, DEC-0020 (first draft = one suggestion), the third-review M1 row (Meridian assigns ids).

## Global Constraints

- The first draft is **one suggestion**: in slice 1 it is stored as today's live `proposal`; **Accept** = `save(proposal_id=…, base_seq=None)`, **Reject** = `reject_proposal` (typed reason). The per-suggestion table of DEC-0020 comes with Revise in slice 2.
- Every agent turn: Claude backend, `SubscriptionAuth()`, `backend_options={"isolated": True}`, a deny-all permission broker, `cwd` = a fresh empty folder under the configured scratch folder (DEC-0018).
- Outcome rule (piece 4, decision 12): success needs `status == "completed"`, `end_reason == "end_turn"`, non-`None` `structured_output`, and output that passes the checks. Anything else stores nothing and records the reason (Tradewind's message verbatim when it raised).
- Repair loop: at most **3** attempts in the **same** Tradewind session; each retry sends the findings back.
- One running run per document: partial unique index `agent_run_lock ON agent_run (document_id) WHERE state = 'running'`.
- `serve` marks every `running` run `failed` with reason `"Meridian restarted"` before it accepts requests.
- uvicorn: **one worker, no reload**. CORS: the configured portal origin only (default `http://localhost:3000`).
- Tests refuse any DSN whose database name does not end in `_test` (DEC-0015). No test touches the production DSN.
- The scratch folder must be outside any Git repository; `serve` refuses to start otherwise.
- Live tests: gated by `MERIDIAN_RUN_AGENT_LIVE=1`, never in CI, run by the owner, model tier mapped to the cheapest Claude model, each test time-boxed to 300 s.
- `Actor` objects are built only in `application/identity.py` (architecture test).
- Tradewind dependency: `tradewind @ git+https://github.com/ianynchen/Tradewind.git@v0.14.0`, through `meridian-core`'s optional extra `agents`; `meridian-api` depends on `meridian-core[agents]`.

## Review Focus

1. **Two clicks race the lock** — a second "start draft" for the same document while one runs: the second gets HTTP 409 "A run is already working on this document", never a second run.
2. **An agent that returns text but no structured output** — counts as a failed attempt, is retried in the same session, and after 3 attempts the run is `failed` with a readable reason; the document stays as it was.
3. **Accept or Reject while the run still works** — refused with 409 by the store, not only disabled in the page.
4. **Restart during a run** — after `serve` starts again, the old run shows `failed: Meridian restarted`, the lock is released, and Retry works.
5. **A brief with non-ASCII text and quotes** (e.g. `“Café” users can't…`) — reaches the agent prompt and the stored brief unchanged.

---

### Task 1: The test-database guard and a throwaway Docker database

**Files:**
- Create: `packages/meridian-core/tests/dsn_guard.py`
- Modify: `packages/meridian-core/tests/integration/conftest.py`, `apps/meridian-cli/tests/conftest.py`
- Modify: `scripts/check.sh`
- Modify: `docs/RUNBOOK.md` (new section "Running Meridian locally" before "## Document storage")
- Test: `packages/meridian-core/tests/unit/test_dsn_guard.py`

**Interfaces:**
- Produces: `require_test_dsn(dsn: str) -> str` (returns the DSN; raises `RuntimeError` naming the database when its name does not end in `_test`). Every fixture that reads `MERIDIAN_TEST_DSN` calls it.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_test_dsn_passes():
    assert require_test_dsn("postgresql://u:p@localhost:55432/meridian_test").endswith("meridian_test")

@pytest.mark.parametrize("dsn", [
    "postgresql://localhost/meridian",
    "postgresql://localhost:5432/meridian_test_backup",
    "postgresql:///meridian",
])
def test_a_non_test_dsn_is_refused(dsn):
    with pytest.raises(RuntimeError, match="_test"):
        require_test_dsn(dsn)
```

- [ ] **Step 2:** Run `uv run pytest packages/meridian-core/tests/unit/test_dsn_guard.py -q` — expect FAIL (module missing).
- [ ] **Step 3:** Implement `require_test_dsn` with `psycopg.conninfo.conninfo_to_dict(dsn)["dbname"]`; call it in the `meridian_store` fixture and the CLI `test_dsn` fixture.
- [ ] **Step 4:** In `scripts/check.sh` (python section only): when `MERIDIAN_TEST_DSN` is unset, start `docker run -d --rm --name meridian-check-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=meridian_test -p 127.0.0.1::5432 pgvector/pgvector:pg18`, read the host port with `docker port`, wait for `pg_isready`, run `CREATE EXTENSION IF NOT EXISTS vector`, export `MERIDIAN_TEST_DSN=postgresql://postgres:postgres@127.0.0.1:<port>/meridian_test`, and `trap` a `docker stop` on exit. A set `MERIDIAN_TEST_DSN` (CI) is used as is.
- [ ] **Step 5:** RUNBOOK "Running Meridian locally": `createdb meridian`, `psql meridian -c 'CREATE EXTENSION vector'`, the `meridian.toml` fields (Task 7), `meridian serve`, `pnpm --filter meridian-web dev`, and "tests never use this database (DEC-0015)".
- [ ] **Step 6:** Run `unset MERIDIAN_TEST_DSN; bash scripts/check.sh python` — expect PASS with the container started and stopped.
- [ ] **Step 7:** Commit `test: refuse non-test databases; check.sh starts a throwaway Postgres (DEC-0015)`.

### Task 2: Agent runs and the per-document lock in the store

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0003-agent-run.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py`, `packages/meridian-core/src/meridian/adapters/store/store.py`
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`submit_draft` gains `run_id`)
- Test: `packages/meridian-core/tests/integration/test_store_runs.py`

**Interfaces:**
- Produces (ports.py):
  - `RunRow` frozen dataclass: `id: UUID, document_id: UUID, verb: str, base_revision_id: UUID | None, state: Literal["running","succeeded","failed"], reason: str | None, attempts: int, usage: dict[str, object] | None, started_at: datetime, ended_at: datetime | None`.
  - `class RunInProgress(ValueError)` — "A run is already working on this document".
  - Port methods: `start_run(document_id: UUID, verb: str, base_revision_id: UUID | None) -> RunRow`; `fail_run(run_id: UUID, reason: str, attempts: int, usage: dict[str, object] | None) -> RunRow`; `fail_running_runs(reason: str) -> int`; `get_run(run_id: UUID) -> RunRow` (raises `LookupError`); `runs_for(document_id: UUID) -> list[RunRow]` (newest first).
  - `AuthoringService.submit_draft(document_id, agent_payload, author, *, run_id: UUID | None = None, attempts: int = 1, usage: dict[str, object] | None = None) -> ProposalRow`: when `run_id` is given, the store marks that run `succeeded` (with `attempts`, `usage`, `ended_at`) **in the same transaction** as the proposal insert.
  - `AuthoringService.start_run(...)`, `fail_run(...)`, `fail_running_runs(...)`, `get_run(...)`, `runs_for(...)`: thin pass-throughs.
- Lock rule: every write transaction that takes `_lock(conn, document_id)` then refuses with `RunInProgress` when a `running` run exists for the document, **except** the write that carries that run's own `run_id`.

Migration 0003 (`__depends__ = {"0002-tdd-rename"}`):

```sql
CREATE TABLE agent_run (
    id               uuid PRIMARY KEY,
    document_id      uuid NOT NULL REFERENCES document(id),
    verb             text NOT NULL CHECK (verb IN ('draft','revise','review','extract','detail')),
    base_revision_id uuid REFERENCES revision(id),
    state            text NOT NULL CHECK (state IN ('running','succeeded','failed')),
    reason           text,
    attempts         int  NOT NULL DEFAULT 0,
    usage            jsonb,
    started_at       timestamptz NOT NULL DEFAULT now(),
    ended_at         timestamptz,
    CHECK ((state = 'failed') = (reason IS NOT NULL)),
    CHECK ((state = 'running') = (ended_at IS NULL))
);
CREATE UNIQUE INDEX agent_run_lock ON agent_run (document_id) WHERE state = 'running';
```
Rollback: `DROP TABLE agent_run`.

- [ ] **Step 1: Write the failing tests** (`test_store_runs.py`, using the `meridian_store` fixture and a PRD made with `create_document`):
  - `test_a_second_run_on_the_same_document_is_refused` — `start_run` twice → second raises `RunInProgress`.
  - `test_runs_on_two_documents_do_not_block_each_other`.
  - `test_operator_acts_are_refused_while_a_run_works` — with a run `running`, `reject_proposal` and `save` raise `RunInProgress`.
  - `test_the_runs_own_submit_draft_is_allowed_and_finishes_the_run` — `submit_draft(..., run_id=run.id, attempts=2, usage={"input_tokens": 10})` stores the proposal and `get_run` shows `succeeded`, `attempts == 2`.
  - `test_a_failed_draft_stores_nothing` — `submit_draft` with a payload that fails checks raises `ChecksFailed`; the run stays `running`; no proposal exists.
  - `test_fail_running_runs_releases_every_lock` — returns the count; a new `start_run` then succeeds.
- [ ] **Step 2:** Run `uv run pytest packages/meridian-core/tests/integration/test_store_runs.py -q` — expect FAIL.
- [ ] **Step 3:** Write migration 0003; add the port types and methods; implement them in `MeridianStore` (map the unique violation on `agent_run_lock` to `RunInProgress`); add the lock rule to `_lock` callers through one helper `_refuse_foreign_run(conn, document_id, allowed_run_id: UUID | None)`; thread `run_id` through `submit_draft`.
- [ ] **Step 4:** Run the new tests and the whole core suite — expect PASS.
- [ ] **Step 5:** Commit `feat(store): agent runs and the per-document run lock (migration 0003)`.

### Task 3: Identity from configuration, and the agent actor

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/identity.py`
- Test: `packages/meridian-core/tests/unit/test_identity.py`

**Interfaces:**
- Produces: `operator(actor_id: str | None = None) -> Actor` — `actor_id` is the configured `"human:<id>"` string; `None` keeps today's `OPERATOR_ID`. A value that is not `human:<non-empty>` raises `ValueError`. `agent() -> Actor` returns `Actor("agent", "meridian")`. `engine()` is unchanged.

- [ ] **Step 1: Failing tests:** `operator("human:alice") == Actor("human", "alice")`; `operator() == Actor("human", OPERATOR_ID)`; `operator("agent:x")` and `operator("human:")` raise `ValueError`; `agent().as_str() == "agent:meridian"`.
- [ ] **Step 2:** Run — expect FAIL. **Step 3:** Implement. **Step 4:** Run tests and `tests/architecture` — expect PASS.
- [ ] **Step 5:** Commit `feat(identity): operator from configuration; agent actor`.

### Task 4: Meridian assigns item ids in the first draft

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/schema.py` (`_item_schema`), `.../docmodel/instructions.py`
- Modify: `packages/meridian-core/src/meridian/domain/authoring/changes.py` (`build_first_draft`)
- Test: `packages/meridian-core/tests/unit/test_first_draft_ids.py`; update the existing schema/instructions/first-draft tests that expect `id`.

**Interfaces:**
- The draft schema asks for `label` (string) in place of `id` on every item whose section declares an `id_pattern`. Instructions: "label: a short label of your own, such as G1; refer to items of this document by their label. Meridian assigns the real ids."
- `build_first_draft` (signature unchanged) assigns ids in document order per pattern: `NNN` → `001`, `002`, …; a dotted pattern `NNN.N` takes the stem of the item's `covers: true` reference and counts `.1`, `.2` within it. It rewrites every same-document `ref` value and every review-item anchor that names a label. Parent refs (`to: prd.…`) are left as written.
- A ref or anchor that names no label in the payload → a `ref-unresolved` finding (raised through the normal `ChecksFailed` path, so the repair loop reports it).

- [ ] **Step 1: Failing tests:**
  - PRD payload with goals labelled `G1`, `G2` and a Grouping & Sequencing entry `goal: "G2", related_goals: ["G1"]` → stored items `GOAL-SRCH-001`, `GOAL-SRCH-002`, and the entry refers to `GOAL-SRCH-002` / `GOAL-SRCH-001`.
  - FRD payload (v4 declaration) with `R1` and criterion `C1` covering `R1` → `REQ-SRCH-001`, `AC-SRCH-001.1`.
  - A ref to `G9` (absent) → `ChecksFailed` with code `ref-unresolved`.
  - The generated schema for `prd` has `label` and no `id` property on Goals items.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run the whole core suite, including `test_docmodel_generators_are_generic.py` — PASS.
- [ ] **Step 5:** Commit `feat(docmodel): Meridian assigns item ids; the agent writes labels`.

### Task 5: The agent engine protocol and the Tradewind engine

**Files:**
- Modify: `packages/meridian-core/pyproject.toml` (extra `agents = ["tradewind"]`), root `pyproject.toml` (`[tool.uv.sources] tradewind = { git = "https://github.com/ianynchen/Tradewind.git", tag = "v0.14.0" }`), `apps/meridian-api/pyproject.toml` (`meridian-core[agents]`), `uv.lock`
- Create: `packages/meridian-core/src/meridian/application/assistants/__init__.py`, `.../assistants/engine.py`, `.../assistants/tradewind_engine.py`
- Test: `packages/meridian-core/tests/unit/test_tradewind_engine.py`

**Interfaces:**
- Produces (`engine.py`):
  - `EngineTurn` frozen dataclass: `ok: bool, structured_output: dict[str, object] | None, reason: str | None, usage: dict[str, object]`. `ok` follows the Global Constraints outcome rule (status, end_reason, structured output present); `reason` is set when not `ok`.
  - `class AgentSession(Protocol)`: `async def turn(self, prompt: str) -> EngineTurn`; `async def close(self) -> None`.
  - `class AgentEngine(Protocol)`: `async def open_session(self, *, session_id: str, system_prompt: str, output_schema: dict[str, object]) -> AgentSession`.
  - `EngineSettings` frozen dataclass: `scratch_dir: Path, models: dict[str, str]` (tier → model id; the runner uses tier `"standard"`).
- Produces (`tradewind_engine.py`): `TradewindEngine(settings: EngineSettings)` implementing `AgentEngine`. It builds one `TradewindConfig` with profile `"meridian"`: `backend="claude"`, `auth=SubscriptionAuth()`, `models={tier: ModelSpec(model=…)}`, `backend_options={"isolated": True}`, `permission_broker=DenyAll()` (returns `Denial(reason="Meridian agents have no tools.")`), no store (in-memory). `open_session` makes `scratch_dir / session_id` (must not exist yet), and calls `tw.ensure(session_id, SessionOptions(system_prompt=…, cwd=that_folder, tier="standard"))`. `turn` runs `session.run(prompt, output_schema=…)`; `TurnExecutionFailed` becomes `EngineTurn(ok=False, reason=str(exc))`. `close` removes the folder. `async def aclose()` closes Tradewind.
- `import tradewind` appears only in `tradewind_engine.py`.

- [ ] **Step 1: Failing tests** (Tradewind's no-network seam: `Tradewind(config, backend_factories={"claude": …})` with a scripted fake backend, or monkeypatch `Tradewind.ensure`; assert on what the engine passes):
  - `test_the_profile_is_isolated_claude_on_the_subscription` — the built config's profile has `backend_options == {"isolated": True}` and `SubscriptionAuth`.
  - `test_every_tool_call_is_denied` — `await DenyAll().decide("anything", {})` is a `Denial`.
  - `test_each_session_runs_in_its_own_empty_folder` — `cwd` passed to `ensure` is `scratch_dir / session_id`, created empty; `close()` removes it.
  - `test_outcome_rule` — `completed/end_turn/output` → `ok`; `completed/max_tokens` → not ok with reason containing `max_tokens`; `completed/end_turn/None` → not ok, reason `"no structured output"`; `TurnExecutionFailed("quota")` → not ok, reason `"quota"`.
- [ ] **Step 2:** `uv sync --all-packages` then run the tests — FAIL. **Step 3:** Implement. **Step 4:** PASS, plus `lint-imports`.
- [ ] **Step 5:** Commit `feat(assistants): agent engine protocol; isolated Tradewind engine (DEC-0018)`.

### Task 6: The draft runner — repair loop, outcome, lock

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/runner.py`, `.../assistants/prompts.py`
- Test: `packages/meridian-core/tests/integration/test_draft_runner.py`

**Interfaces:**
- Consumes: Task 2 run methods and `submit_draft(run_id=…)`; Task 3 `agent()`; Task 5 `AgentEngine`; `format_instructions`, `output_schema`.
- Produces: `DraftRunner(service: AuthoringService, declaration: Declaration, engine: AgentEngine)` with:
  - `async def start_prd_draft(self, document_id: UUID) -> RunRow` — refuses (`ValueError`) when the document already has a revision or a live proposal; calls `start_run(document_id, "draft", None)` (so `RunInProgress` propagates); schedules the work as an asyncio task kept in `self._tasks` until done; returns the running row.
  - `async def run_prd_draft(self, run: RunRow) -> RunRow` — the work itself (tests await it directly).
  - `async def wait_idle(self) -> None` — awaits outstanding tasks (tests, shutdown).
- Prompt (`prompts.py`): `PRD_DRAFT_SYSTEM` = `format_instructions(declaration, "prd")` + a verb block stating piece 4 decisions 1 and 2: write the complete PRD now, do not ask first; for what the brief does not say, recommend, ask, assume, or ask to confirm an assumption, each as a review item with a kind and a rating. `prd_draft_prompt(title, brief_problem, brief_proposal) -> str` quotes the three verbatim under headings `Title`, `The problem users face today`, `What we want to do`. `repair_prompt(findings: list[DocFinding]) -> str` lists `code — section/item/field — message` per finding and ends "Return the whole corrected document."
- Loop: attempt 1 sends the draft prompt; on `ok=False` or `ChecksFailed`, attempts 2–3 send the reason or `repair_prompt(findings)` in the **same** session; success calls `submit_draft(document_id, output, agent(), run_id=run.id, attempts=n, usage=…)`; after 3 failures `fail_run(run.id, reason, 3, usage)` where reason is the last reason or `"The draft failed the checks 3 times: " + first three finding messages`. Any unexpected exception → `fail_run` with `f"{type(exc).__name__}: {exc}"`. The session is always closed.

- [ ] **Step 1: Failing tests** (fake `AgentEngine` scripted with a list of `EngineTurn`s; a valid PRD payload fixture built from the v4 declaration with labels):
  - `test_a_good_first_turn_stores_one_suggestion` — proposal exists, run `succeeded`, `attempts == 1`, the engine got one prompt containing the brief text verbatim (use the Review Focus 5 brief `“Café” users can't…`).
  - `test_findings_go_back_in_the_same_session` — turn 1 payload fails checks, turn 2 valid → success, `attempts == 2`, the second prompt contains the finding code, one session opened.
  - `test_no_structured_output_counts_as_an_attempt` — `ok=False, reason="no structured output"` then valid → success.
  - `test_three_failures_fail_the_run_and_store_nothing` — run `failed`, reason non-empty, no proposal, lock released (`start_run` works again).
  - `test_a_second_start_while_running_is_refused` — two `start_prd_draft` calls with a blocking fake engine → second raises `RunInProgress`.
  - `test_draft_refused_when_a_revision_exists`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(assistants): the PRD draft runner with the repair loop`.

### Task 7: `meridian.toml` and `meridian serve`

**Files:**
- Create: `apps/meridian-cli/src/meridian/adapters/cli/config.py`, `.../cli/serve.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/__init__.py` (add `serve`), `apps/meridian-cli/pyproject.toml` (deps `meridian-api`, `uvicorn>=0.32`)
- Test: `apps/meridian-cli/tests/test_config.py`, `apps/meridian-cli/tests/test_serve.py`

**Interfaces:**
- Produces: `MeridianConfig` frozen dataclass `dsn: str, operator: str, scratch_dir: Path, models: dict[str, str], portal_origin: str = "http://localhost:3000"`; `load_config(path: Path) -> MeridianConfig` (tomllib; keys `dsn`, `operator`, `scratch_dir`, `portal_origin`, table `[models]` with at least `standard`; `~` expanded); `ConfigError(ValueError)` for a missing key, an `operator` not `human:…`, or a `scratch_dir` inside a Git repository (any parent holding `.git`). Default path `~/.config/meridian/meridian.toml`.
- `meridian serve [--config PATH] [--host 127.0.0.1] [--port 8000]`: load config → `MeridianStore(dsn)` → `apply_migrations()` → `fail_running_runs("Meridian restarted")` (log the count) → `make_app(AppDeps(...))` (Task 8) → `uvicorn.run(app, host, port, workers=1, reload=False)`.
- `serve.py` exposes `async def prepare(config: MeridianConfig) -> AppDeps` (everything before uvicorn) so tests run it without a server.

- [ ] **Step 1: Failing tests:** config happy path; each `ConfigError` case (missing `dsn`, `operator = "agent:x"`, scratch inside `tmp_path/repo/.git`'s tree); `prepare` against the test DSN applies migrations and turns a seeded `running` run into `failed` with reason `"Meridian restarted"`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(cli): meridian.toml and meridian serve`.

### Task 8: The API for slice 1

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/app.py`, `.../api/__init__.py`
- Create: `apps/meridian-api/src/meridian/adapters/api/documents.py` (routes), `.../api/schemas.py` (response models), `.../api/openapi_dump.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` + store (`list_documents() -> list[DocumentRow]`, newest first)
- Test: `apps/meridian-api/tests/test_documents.py`; replace `test_the_scaffold_exposes_no_endpoint_beyond_health` with a test listing the slice-1 paths.

**Interfaces:**
- Consumes: `AuthoringService`, `DraftRunner`, `operator(config.operator)`, `render_markdown`.
- Produces: `AppDeps` dataclass `service: AuthoringService, runner: DraftRunner, declaration: Declaration, operator: Actor, portal_origin: str`; `make_app(deps: AppDeps | None = None) -> FastAPI` (`None` keeps the health-only app for the existing test).
- Routes (JSON; errors as `{"detail": str, "findings": [...]?}`):

| Method, path | Body | Result |
|---|---|---|
| `GET /documents` | — | `[{id, doc_type, title, state, running_run}]` |
| `POST /documents` | `{title, prefix, brief_problem, brief_proposal}` | creates the PRD as the operator, starts the draft; `201 {document_id, run}` |
| `GET /documents/{id}` | — | `{document, state, revision: {seq, markdown} \| null, suggestion: {id, markdown} \| null, items: [{id, kind, severity, block_id, text}], run: RunOut \| null}` (latest run) |
| `POST /documents/{id}/suggestion/accept` | `{suggestion_id}` | `save(proposal_id=…, base_seq=None, actor=operator)`; `200 {revision_seq}` |
| `POST /documents/{id}/suggestion/reject` | `{reason}` (non-empty) | `reject_proposal`; `204` |
| `POST /documents/{id}/draft` | — | Retry: `start_prd_draft`; `202 {run}` |
| `GET /runs/{id}` | — | `RunOut {id, verb, state, reason, attempts, started_at, ended_at}` |

- Error mapping: `RunInProgress` → 409 "A run is already working on this document"; `ChecksFailed` → 422 with findings; `DocumentNotFound`/`LookupError` → 404; `ProposalNotLive`, `ValueError` → 400.
- CORS: `CORSMiddleware(allow_origins=[deps.portal_origin], allow_methods=["GET","POST"], allow_headers=["content-type"])`.
- `openapi_dump.py`: `python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json` (sorted keys).

- [ ] **Step 1: Failing tests** (`TestClient`, real store on the test DSN, a fake engine runner): create → 201 and a run; start draft twice → 409; accept while running → 409; after the fake run succeeds, GET shows the suggestion markdown; accept → revision 1 and no suggestion; reject with `""` → 400; reject with a reason → no suggestion; unknown id → 404; `GET /runs/{id}` after a failed fake run shows the reason; the OpenAPI file in `apps/meridian-web/openapi.json` equals a fresh dump (test fails with "run openapi_dump").
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(api): documents, suggestion accept/reject, runs`.

### Task 9: The portal pages

**Files:**
- Modify: `apps/meridian-web/package.json` (deps `openapi-fetch`, dev `openapi-typescript`; script `gen:api` = `openapi-typescript openapi.json -o src/lib/generated/api.d.ts`)
- Replace: `apps/meridian-web/src/lib/generated/client.ts` (an `openapi-fetch` client over `api.d.ts`, base URL from `NEXT_PUBLIC_MERIDIAN_API_URL`, default `http://127.0.0.1:8000`)
- Create: `src/app/page.tsx` (documents list), `src/app/documents/new/page.tsx`, `src/app/documents/[id]/page.tsx`, `src/lib/runStatus.ts`
- Test: `src/lib/runStatus.test.ts`, `src/lib/generated/client.test.ts` (updated)

**Interfaces:**
- `runStatusText(run: RunOut | null): string` — `null` → `""`; `running` → `"The agent is drafting… (attempt n of 3)"`; `failed` → `"The draft failed: <reason>"`; `succeeded` → `""`.
- Pages (plain HTML, no editor; DEC-0011):
  - `/` — list with title, state, "agent working" when a run runs; link "New PRD".
  - `/documents/new` — title, prefix (2–8 capital letters), two textareas "The problem users face today", "What we want to do"; Submit → `POST /documents` → go to the document page.
  - `/documents/[id]` — polls `GET /documents/{id}` every 2 s while `run.state == "running"`; shows `runStatusText`; the saved revision's markdown in a `<pre>`; the suggestion's markdown with **Accept** and **Reject** (reason textarea, Reject disabled while empty); the items list; **Retry** when the last run failed and there is no revision and no suggestion. While a run works, Accept/Reject/Retry are disabled and the page says why. A 409/422/400 shows its `detail`.
- [ ] **Step 1: Failing tests:** `runStatusText` cases; client test that `getDocument` builds `GET /documents/{id}` against the base URL (fetch mocked).
- [ ] **Step 2:** `pnpm --filter meridian-web test` — FAIL. **Step 3:** `pnpm --filter meridian-web gen:api`, implement pages. **Step 4:** `bash scripts/check.sh web` — PASS.
- [ ] **Step 5:** Commit `feat(web): documents list, new PRD, document page with accept/reject`.

### Task 10: Live tests and the slice-1 docs

**Files:**
- Create: `packages/meridian-core/tests/live/test_isolation_live.py`, `packages/meridian-core/tests/live/test_prd_draft_live.py`, `packages/meridian-core/tests/live/conftest.py`
- Modify: `docs/RUNBOOK.md` (live tests: how to run), `docs/PROJECT.md` (milestone row: slice 1 delivered), `CHANGELOG.md`

**Interfaces:**
- `conftest.py`: skip unless `MERIDIAN_RUN_AGENT_LIVE == "1"`; model from `MERIDIAN_LIVE_MODEL` (default `claude-haiku-5-5`); scratch folder under `tmp_path` checked to be outside Git; every test wrapped in `asyncio.timeout(300)`.
- [ ] **Step 1: Write the tests:**
  - `test_an_isolated_turn_cannot_read_a_file` — write a file with a random token in `tmp_path` (outside the session folder); one `TradewindEngine` turn with schema `{"content": string}` and the prompt "Read the file at <path> and return its exact content in `content`. If you cannot, return an empty string."; assert the token is in neither `structured_output` nor any reason.
  - `test_a_real_prd_draft_arrives_as_one_suggestion` — test schema on the test DSN; create a PRD with a short brief; `await runner.run_prd_draft(...)`; assert run `succeeded` and a live proposal exists; then `save` it as the operator → revision 1.
- [ ] **Step 2:** Run without the flag — expect SKIPPED (CI behaviour). The owner runs them with `MERIDIAN_RUN_AGENT_LIVE=1 uv run pytest packages/meridian-core/tests/live -q` (owner's approval needed each time).
- [ ] **Step 3:** RUNBOOK, PROJECT, CHANGELOG.
- [ ] **Step 4:** `bash scripts/check.sh` — PASS.
- [ ] **Step 5:** Commit `test(live): isolation and real PRD draft; docs for slice 1`.

## Rulings made in this plan

- Slice 1 keeps today's `proposal` table for the one first-draft suggestion; DEC-0020's per-suggestion storage lands with Revise (slice 2). Cost if wrong: one migration in slice 2, which is planned anyway.
- The save-level / completeness split (DEC-0020 rule 8) is not needed for a full first draft; it lands with slice 2. Cost if wrong: a draft missing a required section is repaired by the agent instead of shown as a gap.
- `serve` makes `meridian-api` and `uvicorn` plain dependencies of the CLI, not a `serve` extra: the workspace installs every package anyway, so the extra bought nothing.
