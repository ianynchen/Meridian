# Projects by system, dependencies and progress: Implementation Plan (MERIDIAN-277, MERIDIAN-276)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the Projects page shows all projects in groups by system, with their dependencies, what is done, in progress and where, not
started, and what the owner can do.

**Architecture:** a new package `application/projects` above `development`. `progress.py` is pure: facts in, progress out. `service.py`
collects the facts and owns the two new tables through a small port. `development` and `assistants` do not know about projects: they get
functions at start-up, as `systems_text` today. The portal shows what the API returns and calculates no progress.

**Tech stack:** Python 3.13, psycopg, yoyo, FastAPI, pydantic; Next.js, TypeScript, Vitest, Biome. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-28-projects-dashboard-design.md`. Read it with your task.

`A/` = `packages/meridian-core/src/meridian/application/`, `ST/` = `.../meridian/adapters/store/`, `API/` =
`apps/meridian-api/src/meridian/adapters/api/`, `W/` = `apps/meridian-web/src/`, `CT/` = `packages/meridian-core/tests/`.

## Global constraints

- A project = a root PRD and the documents below it. Its id is the PRD's id. It has one FRD, one TDD and one system at most.
- Order of the application packages (`packages/meridian-core/pyproject.toml`, contract "application order"): add `projects` as a row
  between `improvement` and `development`.
- The states: `done`, `stopped`, `in_progress`, `not_started`. The marks of a person: `done`, `stopped`.
- A dependency never blocks. A mark is refused while an agent works. Documents are never held back.
- No page waits for an issue tracker.
- One transaction for each act. Tests first, against a real Postgres (only `_test` databases). Files stay under 300 lines where they are new.
- Texts for the owner in Simplified Technical English. Each portal change goes through impeccable, with a screenshot check.
- Start each test run through `$S/run.sh`. Create nothing outside the scratchpad. Run no command that deletes.

## Review focus

- A project from before the change, with no row in `project`: it shows, it can get a system, a dependency and a mark.
- Two presses at the same time that together make a circle: one is refused.
- A marked project whose owner opens the Plans page and presses "Start wave", "Resume" or "Again": refused with "Open the project again first".
- A ratified TDD names a system that a person renamed or deleted in Systems: the chosen system is used, and if there is none, "Not known yet".
- One TDD whose content cannot be read, or a tracker that does not answer: the page answers at once, with the other projects complete.

---

### Task 1: The project record in the store

**Files:** create `ST/migrations/0058-projects.py`, `ST/projects.py`, `A/projects/__init__.py`, `A/projects/ports.py`; modify
`ST/store.py` (`create_document` only), `packages/meridian-core/pyproject.toml`; test `CT/integration/test_project_store.py`.

**Interfaces, produced:**

```python
Mark = Literal["done", "stopped"]
@dataclass(frozen=True)
class ProjectRow:      # a missing row reads as ProjectRow(id, None, None, None, None)
    id: UUID; system_id: UUID | None; mark: Mark | None; marked_by: str | None; marked_at: datetime | None
@dataclass(frozen=True)
class NewProject:      # at most one of the two
    system_id: UUID | None = None; new_system: str | None = None
class Circle(ValueError):
    path: tuple[UUID, ...]      # first and last are the same project
class ProjectStore(Protocol):
    async def create_project(self, prd: NewDocument, project: NewProject) -> DocumentRow
    async def projects(self) -> list[ProjectRow]
    async def dependencies(self) -> list[tuple[UUID, UUID]]          # (project, needs)
    async def set_system(self, project_id: UUID, system_id: UUID | None) -> None
    async def add_dependency(self, project_id: UUID, needs: UUID) -> None
    async def remove_dependency(self, project_id: UUID, needs: UUID) -> None
    async def set_mark(self, project_id: UUID, mark: Mark | None, by: str) -> None
```

`ST/projects.py` has `ProjectTable(store)`, as `ImprovementTable` in `ST/improvements.py`.

Tables: `project(document_id PK → document ON DELETE CASCADE, system_id → system ON DELETE SET NULL, mark, marked_by, marked_at,
CHECK the three mark columns are all null or all set)`; `project_dependency(project_id, needs_id, PK both, CHECK different, both → document
ON DELETE CASCADE)`. The same migration adds `done_at timestamptz` to `ticket_link` (for task 4). It has a rollback.

- [ ] **Tests first:** `create_project` writes the PRD, the row and the new system; a name that exists raises `NameTaken` and leaves no PRD;
  a system id that is not there leaves no PRD; the reads of a PRD with no row; `set_system`, `set_mark` and `add_dependency` on one;
  a deleted system gives `system_id None`; `A→B, B→C, C→A` raises `Circle` with path `(C, A, B, C)`; `A→A` raises `Circle`; two connections that
  add `A→B` and `B→A` at the same time end with exactly one row and one `Circle`; a second equal `add_dependency` changes nothing; a document
  that is no root PRD raises `LookupError`; the migration up, down and up on a database with documents.
- [ ] Run them: they fail with an import error.
- [ ] Implement. `add_dependency` takes `pg_advisory_xact_lock` for the schema's dependencies, reads all pairs, looks for a path from
  `needs` to `project_id`, then inserts. `create_project` uses `_insert_document` in the same transaction.
- [ ] Green, static checks, commit `feat: the project record and its dependencies (MERIDIAN-277)`.

### Task 2: The acts and the system of a project

**Files:** create `A/projects/service.py`, `A/projects/system.py`, `API/projects.py`; modify `API/app.py`, `API/documents.py` (`AppDeps`,
`create_document`), `API/schemas.py`, `A/authoring/service.py` (`create_document` takes the write as a parameter),
`apps/meridian-cli/.../serve.py`; tests `CT/integration/test_projects_service.py`, `apps/meridian-api/tests/test_projects_api.py`.

**Interfaces, produced:**

```python
@dataclass(frozen=True)
class ProjectSystem:
    id: UUID | None; name: str | None; source: Literal["tdd", "chosen", "none"]
class ProjectSystems:                        # system.py; the only place with the rule
    async def of(self, project_id: UUID) -> ProjectSystem
    async def name_for_document(self, document_id: UUID) -> str | None   # goes up to the root PRD
class ProjectsService:
    async def choose_system(self, project_id, system_id: UUID | None, actor: Actor) -> None
    async def depend(self, project_id, needs, actor) -> None
    async def release(self, project_id, needs, actor) -> None
    async def mark(self, project_id, mark: Mark, actor) -> None
    async def reopen(self, project_id, actor) -> None
class ProjectRefused(Exception)              # 409 in the API
```

API: `POST /documents` gets `system_id: UUID | None` and `new_system: str | None`; `PUT /projects/{id}/system {system_id}`;
`POST /projects/{id}/needs {project_id}`; `DELETE /projects/{id}/needs/{needs_id}`; `POST /projects/{id}/mark {mark}`; `POST /projects/{id}/reopen`.
Each answers 204.

- [ ] **Tests first.** The system: the ratified TDD's name wins over the chosen one; a name that is not in Systems falls back to the chosen
  one; then `none`. `choose_system` while the TDD decides: `ProjectRefused("The TDD names the system. Change it there.")`. A circle in the API: 409
  with the titles, "Refund page → Payment API → Refund page". Both `system_id` and `new_system`: 400. A blank or taken new name: 400 or
  409, and no PRD exists. An agent actor is refused in each act (`require_human`). `mark` with a running document run: "An agent works on this project".
- [ ] Red, implement, green, commit `feat: the system, the needs and the marks of a project (MERIDIAN-277)`.

The pause and the check of the coding runs in `mark` come in task 4. Until then `mark` checks only the document runs.

### Task 3: The agents get the system

**Files:** create `A/assistants/prompts/project-system.md`; modify `A/assistants/prompts/__init__.py` (`project_system_part(name: str) -> str`),
`A/assistants/research_run.py`, `research_check.py`, `verbs.py` (`run_prd_draft`), `revise.py`, `runner.py`, `serve.py`,
`prompts/prd-draft-system.md` (version 2); tests beside the existing prompt tests of each run, and `apps/meridian-cli/tests/test_serve.py`.

**Consumes:** `ProjectSystems.name_for_document`, given to `DraftRunner` as
`project_system: Callable[[UUID], Awaitable[str | None]] | None = None`.

- [ ] **Tests first:** with a system, the research, the research check, the PRD draft and each revise run on a TDD have the part with its
  name; with `None`, each prompt is byte for byte the one of today (the golden files do not change). A save of the settings keeps the function.
  The PRD system prompt says: "Name the system when it is given. Do not name services, modules or components: the TDD decides them."
  The part for a TDD says: "The owner chose this system. Name another one only with the reason in Design Decisions."
- [ ] Red, implement, green (also `check-prompts` for the hashes), commit `feat: the research, the PRD and the TDD know the project's system (MERIDIAN-277)`.

### Task 4: Development tells its state, and remembers a done ticket

**Files:** create `A/development/standing.py`; modify `A/development/service.py`, `A/development/ports.py`, `A/ports.py` (`TicketLinkRow.done_at`,
`TicketStore.ticket_done(dedupe_key)`), `ST/store.py`, `A/projects/service.py`; tests `CT/unit/test_development_standing.py`,
`CT/integration/test_development_standing.py`, `CT/integration/test_ticket_store.py`.

**Interfaces, produced:**

```python
@dataclass(frozen=True)
class OrderStanding:
    plan_id: UUID; component: str; work_order: str; title: str
    wave: int | None                  # None: it waits, and is in no wave
    repo: str | None; tag: Tag; complete: bool; active: bool
@dataclass(frozen=True)
class Standing:
    orders: tuple[OrderStanding, ...]  # every entry of the queue
    out_of_date: bool; paused: bool; start: StartButton
# DevelopmentService
async def standing(self, tdd_id: UUID) -> Standing | None    # None: no queue. Never calls a tracker
def refresh_tickets_soon(self, tdd_ids: Sequence[UUID]) -> None   # in the background; each ticket at most once in `poll_seconds`
async def halt(self, tdd_id: UUID) -> None                   # DevelopmentRefused while a run is ACTIVE; else paused, when a queue is started
def use_hold(self, hold: Callable[[UUID], Awaitable[str | None]]) -> None   # why a TDD must not start, or None
```

- [ ] **Tests first:** a ticket that was read as done stays done in a new `DevelopmentService` on the same store; `standing` with a tracker
  that never answers returns in the test's time limit and makes no call; an entry in no wave is there and not complete; `refresh_tickets_soon` reads all
  waves, also of a paused queue and of one that was never started, and two calls read each ticket once; a tracker error keeps the last state;
  `halt` against `take_waiting` at the same time: never a run in `ACTIVE` with a halted queue; with `use_hold` giving a reason, `start_wave`,
  `resume` and `start_again` are refused with it and the poll starts no wave. `ProjectsService.mark` now calls `halt` first and writes
  the mark after it; `reopen` does not resume.
- [ ] Red, implement, green. Keep one rule for "complete" and one for the tags: `standing` uses `complete` and `tag` of `readiness.py`.
  Commit `feat: the standing of a TDD's work orders, and tickets that stay done (MERIDIAN-276)`.

### Task 5: The progress, pure

**Files:** create `A/projects/progress.py`; test `CT/unit/test_projects_progress.py`.

**Interfaces, produced:**

```python
State = Literal["done", "stopped", "in_progress", "not_started"]
@dataclass(frozen=True)
class DocFact:  id: UUID; doc_type: str; title: str; state: Literal["draft", "ratified"]; component: str | None; has_text: bool; waiting: int; running: bool; parent_id: UUID | None
@dataclass(frozen=True)
class Facts:    documents: tuple[DocFact, ...]; components: tuple[tuple[str, str], ...] | None; standing: Standing | None; mark: Mark | None
@dataclass(frozen=True)
class Place:    text: str; document_id: UUID | None = None; tdd_id: UUID | None = None; work_order: str | None = None
@dataclass(frozen=True)
class Stage:    label: str; state: Literal["ok", "work", "none"]; text: str
@dataclass(frozen=True)
class Progress: state: State; stages: tuple[Stage, ...]; where: tuple[Place, ...]; more: int; waits: tuple[Place, ...]; waiting: int; ready: Place | None; agent_working: bool; orders_done: int; orders: int; not_complete: str | None
def progress(facts: Facts) -> Progress
```

`components`: the (id, name) pairs of the latest TDD; None when there is no TDD. `not_complete`: the reason for a dependent project, None when done.

**The rules, first match wins:**

1. State: the mark; else `not_started` when the PRD has no text and nothing runs; else `done` when each component has a ratified
   low-level TDD and a ratified plan, the integration plan is ratified, the queue is not out of date and each order is complete; else `in_progress`.
2. `where` without a queue: the first stage that is not complete, "TDD: draft", with its document. With one: "Work orders: 4 of 7 done", then
   at most three orders that are active or have a `you` tag, "WO-PAY-05 review, repo order-api"; `more` counts the rest.
3. `waiting` = the open items of all documents + the orders with a `you` tag. A marked project has 0, and no `ready`.
4. `ready`, only when nothing waits and no agent works: "Draft the PRD" (no text); "Ratify the <type>" for the first draft in chain order;
   "Start the <type>" for the first missing document, with the component's name; "Build the work queue"; "Build the work queue again" (out of
   date); "Resume the development" (paused); "Start wave N" (`start.on`); "Build WO-INT-01 by hand" (an integration order of the lowest wave);
   the reason of `start.why`.
5. `not_complete`: "stopped at 4 of 7 work orders" ("stopped" before a queue); "4 of 7 work orders are done"; else the text of `where[0]`
   in words, "the plan of Mobile is not ratified".

- [ ] **Tests first**, one table with an id for each case: each rule above; a project with only a PRD; a PRD whose research runs; a parent that
  went back to draft under finished work orders (not done); 7 of 7 complete with one component without a plan (not done, and the reason names it);
  an order in no wave counts in 7; only an integration order left without a ticket; two active orders and three that wait (three shown, `more` 2);
  each `ready` text; a mark over each state.
- [ ] Red, implement, green, commit `feat: the progress of a project (MERIDIAN-276)`.

### Task 6: All projects in one answer

**Files:** create `A/projects/overview.py`; modify `A/projects/ports.py`, `ST/projects.py`, `API/projects.py`, `API/schemas.py`,
`API/development.py` (the notes), `API/systems.py`, `serve.py`, `apps/meridian-web/openapi.json` and `W/lib/generated/` (generated); tests
`CT/integration/test_projects_overview.py`, `apps/meridian-api/tests/test_projects_api.py`, `apps/meridian-api/tests/test_page_queries.py`.

**Interfaces, produced:** `ProjectStore.facts()` reads, in a fixed number of queries, for all documents: the row, if it has text, its open threads
(severity, kind) with the declaration version of the latest revision, and for each TDD its latest and its last ratified content.

- `GET /projects → ProjectsOut {counts: {done, in_progress, not_started, stopped, waits, ready}, projects: [ProjectOut]}`
- `GET /projects/{id} → ProjectOut`
- `ProjectOut {id, title, state, system: {id, name, source}, stages, where, more, waits, waiting, ready, agent_working, orders_done, orders, needs: [{id, title, state, not_complete}], needed_by: [{id, title}], mark: {kind, by, at} | null, error: str | null}`,
  in the order of the page (spec, section 5).
- `DevelopmentOut` gets `needs: [{id, title, text}]`, while the wave can start: "Payment API" and "is not complete: 4 of 7 work orders are done." The page makes
  the title a link. The router asks `ProjectsService`.
- `SystemDetailOut` gets `projects: [{id, title, state}]`.

- [ ] **Tests first:** the groups and the order; the counts; a needed project that is stopped, "Payment API was stopped at 4 of 7 work orders.";
  a TDD with content that cannot be read gives `error: "progress not read"` for this project and all of the others; the same number of open
  items as the document page gives, for a document of an old declaration too; the number of queries is equal for 5 and for 50 projects without a queue; a
  project with a queue adds a fixed number; `GET /projects` starts `refresh_tickets_soon` and does not wait for it; 404 for an id that is no root PRD.
- [ ] Red, implement, green. At most four `standing` reads at the same time. Commit `feat: GET /projects, the progress of all projects (MERIDIAN-276)`.

### Task 7: The Projects page and the "New project" form

**Files:** modify `W/app/projects/page.tsx`, `W/app/projects/new/page.tsx`, `W/app/globals.css`; create `W/lib/progress.ts` (words, links and
groups only), `W/lib/progress.test.ts`, `W/app/projects/ProjectRow.tsx`.

- [ ] **Tests first** for `progress.ts`: `groups(projects)`, `hrefOf(place)`, `lead(counts)` ("5 projects: 1 done · 3 in progress · 1 not
  started", no part with 0), `shown(projects, filter)`.
- [ ] Implement with impeccable, in the present style: the groups with a link to the system, the state tags, the strip of seven stages from the API (only for a project in progress), `where`, "agent
  working", the two filters as buttons with `aria-pressed`, "depends on", an error for one project, and the empty list. The page reads again
  every 10 s while the tab is visible, and keeps the last answer when a read fails.
- [ ] The form: a field "System" with "Not known yet" (the default), the systems, and "New system…", which opens a name field.
  One choice only: the name field is on the page only while "New system…" is selected. Another choice removes it, and the form then sends no
  `new_system`. Test: type a new name, select an existing system, submit; the request has `system_id` and no `new_system`.
  First line of the form: "A project is one piece of work on a system. It has one PRD, which Meridian writes from this brief."
- [ ] Look at the rendered page: the one portal theme, 1440 and 390 wide, 0, 1 and 30 projects, one with an error. Commit
  `feat: the Projects page shows the progress of all projects (MERIDIAN-276)`.

### Task 8: The project page, the warning and the system page

**Files:** modify `W/app/projects/[id]/page.tsx`, `W/lib/projects.ts` (remove `stages`, `laterStages`, `componentCount` and what only they use),
`W/app/projects/[id]/plans/Development.tsx`, `W/app/systems/[id]/page.tsx`, `W/app/documents/[id]/page.tsx`; create
`W/app/projects/[id]/ProjectFacts.tsx` (System, Depends on, Needed by), `W/app/projects/[id]/ProjectMark.tsx`; tests in `W/lib/`.

- [ ] The stages and the state come from `GET /projects/{id}`. No text "not built yet" is left. The table of components shows the work orders done of
  each component.
- [ ] "System": a choice with Save, or the name and "The TDD names this system" with a link. "Depends on": Add (the other projects), Remove, and the
  server's refusal as text. "Mark as done" and "Stop the project" ask first, in the page, as "Start wave" does; "Open again".
- [ ] "Start wave" shows `needs` as warning lines above its buttons. The page of a system lists its projects. The page of a PRD shows its
  system beside the title, with a link to the project page.
- [ ] Rendered check as in task 7, and the keyboard: Tab, Enter and Escape in each box. Commit
  `feat: the project page: system, dependencies, done and stopped (MERIDIAN-277)`.

### Task 9: Documents, versions and the whole gate

- [ ] `docs/RUNBOOK.md`: a part "Projects" (the states, the marks, the warning, "ready to start", tickets that stay done). `README.md`: the stage table.
  `docs/ARCHITECTURE.md` §3: the new package. `CHANGELOG.md`. Versions: core, API, CLI and web, one minor step each from main.
- [ ] A walk through the real portal on a `_test` database: make two projects with a new system, make one depend on the other, refuse a circle, start a
  wave with the warning, mark one as done, open it again. Record what was seen.
- [ ] The full gate (static, unit, integration, API, CLI, web, live tests), then the review of the whole branch, then one PR to main.
