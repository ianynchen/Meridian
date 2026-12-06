# Work Queue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A stored work queue per TDD, built by a button from the ratified plans: work orders in waves or waiting with a reason, moved by hand within the rules, rebuilt on request, with out-of-date notices.

**Architecture:** A pure module in `meridian-core` (`application/docmodel/queue.py`) builds the queue from the #140 dependency functions, checks moves, and applies the rebuild rule. Two new tables (migration 0031) hold the queue; `AuthoringService` gathers the latest ratified documents, calls the pure module, stores and reads the queue and computes the out-of-date notices. The API serves it with each move's refusal reason precomputed, so the web only renders.

**Tech Stack:** Python 3.13, psycopg, yoyo, FastAPI, pydantic; Next.js 16 / React 19, vitest; impeccable for the page.

**Spec:** `docs/superpowers/specs/2026-12-06-work-queue-design.md` (approved 2026-12-06; mockups in `docs/superpowers/specs/2026-12-06-work-queue/`)

## Global Constraints

- Code only; no model; no agent budget.
- The queue changes only on a build (button) or a move; never by itself. A read adds only notices.
- Input: each component's plan at its latest **ratified** revision; its low-level TDD and the TDD at their latest ratified revisions. A component whose plan is not ratified is not in the queue.
- Wave = 1 + the highest wave of its needs (1 with none). Needs = `depends_on` + the #140 `work_order_needs` (direction rule incl. events), stored with the queue.
- Same wave + same component + a shared `MOD-`/`ENT-` id in `builds` → the later one (plan order) moves down one wave **with its dependents**; repeat. In-wave order: the TDD's component order, then plan order.
- Waiting: a need on a component not in the queue, a gap (`no flow builds …`, `no work order builds …`, `provider not known …`), or a need on a waiting work order. The reason is the first cause.
- A cycle refuses the build with `Cycle: A → B → A. Fix it in the TDD.` and changes nothing.
- Moves: one wave; "later" from the last wave makes a new wave. Refused texts, verbatim: `<WO id> must come first` (a need in the same or a later wave), `<WO id> needs it` (a dependent in the same or an earlier wave), `<WO id> builds <MOD/ENT id> too` (a same-component work order with a shared module in the target wave). A waiting work order cannot move: `A waiting work order cannot move`.
- Rebuild: a moved work order keeps its wave if all three move rules still allow it, else takes its computed wave with the note `<WO id> went back to wave <n>: <reason>`. New work orders take computed waves; gone ones leave.
- Out of date: a stored revision (each queued plan, each low-level TDD, the TDD) differs from the latest ratified one, or a component not in the queue now has a ratified plan → a notice naming it.
- Page copy, verbatim: section `Work queue`; empty `No work queue yet. The queue puts the work orders of the ratified plans in one order. It changes only when you build it again.`; buttons `Build the work queue`, `Rebuild the work queue`, `Build anyway`, `Cancel`, `Earlier`, `Later`; confirmation `Build the work queue now?`, `<N> of <M> components have a ratified plan. These are not in the queue:`, `Work orders that need them will show as waiting. Build again when their plans are ratified.`; headings `Can start, in waves`, `Waiting (<N>)`; wave header `Wave <n>` + `<k> work order(s)` (+ `, can run at the same time` when k > 1); tag `moved by you`.
- House look (DESIGN.md); every page change through impeccable with screenshots at 1440x900 and 390x844 before it is called done. TS types generated (`pnpm gen:api`).
- No version bump in this plan.

## Review Focus

1. **Old data with a cycle** (pre-#140): the build is refused and the stored queue (if any) is unchanged. Test in Task 3.
2. **A queued plan drops to draft** (its parent changed): the queue stays, a notice names the plan, and a rebuild removes its work orders. Test in Task 3.
3. **A stale page moves a work order that is no longer in the queue** (rebuilt in another tab): 400 `<WO id> is not in the queue`. Test in Task 4.
4. **Two builds at once** (two tabs): one transaction each; the result is one whole queue, never a mix. Test in Task 2.
5. **A component whose low-level TDD is ratified but whose plan is a draft**: not in the queue with `the plan is not ratified`, and work orders that need it wait with `plan-not-ratified`. Test in Task 3.

---

### Task 1: The pure queue

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/queue.py`
- Test: `packages/meridian-core/tests/unit/test_work_queue.py`

**Interfaces:**
- Consumes: `dependencies.py` (`ComponentDocs`, `work_order_needs`, `Need`, `find_cycles`, `work_order_section`, the section-by-shape helpers).
- Produces:
  - `WoRef = tuple[str, str]` — (component id, work order id).
  - `@dataclass(frozen=True) class Waiting: kind: Literal["no-low-level", "no-plan", "plan-not-ratified", "gap", "waits-on"]; subject: str` (the component id for the first three, the gap text for `gap`, the `WoRef` joined `component/WO` for `waits-on`).
  - `@dataclass(frozen=True) class Entry: ref: WoRef; title: str; wave: int | None; rank: int; moved: bool; waiting: Waiting | None; needs: tuple[WoRef, ...]; modules: tuple[str, ...]`.
  - `class QueueCycle(Exception)` (message = the cycle text) and `class MoveRefused(Exception)` (message = the refusal text).
  - `def build_queue(declaration, tdd, parts: Sequence[ComponentDocs], status: Mapping[str, Literal["queued", "no-low-level", "no-plan", "plan-not-ratified"]], names: Mapping[str, str], previous: Sequence[Entry] = ()) -> tuple[list[Entry], list[str]]` — `parts` holds, per component, its low-level TDD and (for `queued` components only) its plan; returns entries and rebuild notes; raises `QueueCycle`.
  - `def refusal(entries: Sequence[Entry], ref: WoRef, direction: Literal["earlier", "later"]) -> str | None` — the refusal text, or None when allowed.
  - `def move(entries: Sequence[Entry], ref: WoRef, direction) -> list[Entry]` — raises `MoveRefused`; the moved entry gets `moved=True`; ranks renumbered in the touched waves.

- [ ] **Step 1: Write the failing tests** (fixtures built in the test, with the shape of the trial; see the spec's Tests):
  - `test_the_converter_plan_gives_its_five_waves`: 9 work orders with the trial `depends_on` → waves `{01:1, 02:2, 09:2, 04:3, 06:3, 10:3, 03:4, 05:4, 07:5}`.
  - `test_a_shared_module_moves_the_later_work_order_and_its_dependents`: 02 and 09 both build `MOD-X` → 09 goes to wave 3; a work order that needs 09 moves too.
  - `test_waiting_first_causes`: a need on a component with no low-level TDD → `Waiting("no-low-level", comp)`; a gap need → `Waiting("gap", "no flow builds CON-X.op")`; a need on that waiting work order → `Waiting("waits-on", "COMP-A/WO-A-01")`; a component with `plan-not-ratified` → that kind.
  - `test_a_cycle_refuses_the_build` → `QueueCycle` whose text starts `Cycle:` and names the components by `names`.
  - `test_moves_and_refusals`: later 09 (no dependent) → wave 3, `moved`; earlier 02 → `"WO-01 must come first"`; later 02 → `"WO-04 needs it"` (a dependent in wave 3); a move into a wave with a shared-module work order → `"WO-.. builds MOD-X too"`; later from the last wave → a new wave; a waiting work order → `"A waiting work order cannot move"`.
  - `test_rebuild_keeps_a_valid_move_and_returns_an_impossible_one`: previous with 09 moved to wave 4 (valid) stays at 4, `moved`; a previous move that a new need makes invalid returns to its computed wave with the note `"WO-.. went back to wave 2: …"`; a new work order enters at its computed wave; a removed one leaves.
- [ ] **Step 2: Run them to verify they fail** — `cd packages/meridian-core && uv run pytest tests/unit/test_work_queue.py -q` → FAIL (no module).
- [ ] **Step 3: Implement** `queue.py`. Module ids for the shared-module rule: the ids in a work order's `builds` that are items of the low-level TDD's Internal Structure or Data Model section (find those sections by shape: the plan's `builds` targets them; do not hard-code `MOD-`/`ENT-` prefixes beyond the test names).
- [ ] **Step 4: Run them to verify they pass**, then `uv run pytest tests/unit -q`.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): the work queue: waves, waiting, moves and the rebuild rule"`

---

### Task 2: Storage

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0031-work-queue.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (rows + `DocumentStore` methods), `packages/meridian-core/src/meridian/adapters/store/store.py`
- Test: `packages/meridian-core/tests/integration/test_work_queue_store.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class QueueEntryRow: plan_id: UUID; plan_revision_id: UUID; component: str; work_order: str; title: str; wave: int | None; rank: int; moved: bool; waiting: Json | None; needs: Json; modules: Json`.
  - `@dataclass(frozen=True) class QueueRow: tdd_id: UUID; built_at: datetime; built_by: str; sources: Json; entries: tuple[QueueEntryRow, ...]` (`sources`: `{"tdd": <revision id>, "low_level": {<component>: <revision id>}}`).
  - `DocumentStore.replace_queue(tdd_id: UUID, built_by: str, sources: Json, entries: Sequence[QueueEntryRow]) -> QueueRow` — one transaction: upsert the `work_queue` row (new `built_at`), delete and insert the entries.
  - `DocumentStore.queue(tdd_id: UUID) -> QueueRow | None`.
  - `DocumentStore.save_queue_entries(tdd_id: UUID, entries: Sequence[QueueEntryRow]) -> QueueRow` — replaces the entries only (a move), keeps `built_at`/`built_by`.
- Migration: `work_queue (tdd_id uuid primary key references document(id) on delete cascade, built_at timestamptz, built_by text, sources jsonb)`; `work_queue_entry (tdd_id uuid references work_queue(tdd_id) on delete cascade, plan_id uuid, plan_revision_id uuid, component text, work_order text, title text, wave int null, rank int, moved boolean, waiting jsonb null, needs jsonb, modules jsonb, primary key (tdd_id, plan_id, work_order))`, with a rollback; follow the style of the existing migrations.

- [ ] **Step 1: Write the failing tests** (real store, DB wrapper): `test_replace_then_read_the_queue`; `test_replace_again_replaces_every_entry` (no entry of the first build remains); `test_save_entries_keeps_built_at`; `test_two_builds_at_once_leave_one_whole_queue` (two concurrent `replace_queue` with different entry sets → the read equals one of them exactly); `test_the_queue_goes_with_its_tdd` (delete cascade, if the store deletes documents; else skip with a reason).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** the migration and the store methods.
- [ ] **Step 4: Run them to verify they pass**, then the migration tests of the package.
- [ ] **Step 5: Commit** — `git commit -m "feat(store): the work queue tables (migration 0031)"`

---

### Task 3: The service

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`
- Test: `packages/meridian-core/tests/integration/test_work_queue_service.py`

**Interfaces:**
- Consumes: Task 1 (`build_queue`, `refusal`, `move`, `Entry`, `Waiting`, `QueueCycle`, `MoveRefused`), Task 2 (store methods, rows), `latest_ratification`, `_ratified`, `children_of`.
- Produces:
  - `@dataclass(frozen=True) class QueueView: tdd_id: UUID; built_at: datetime; built_by: str; entries: tuple[Entry, ...]; plan_ids: Mapping[str, UUID]; status: Mapping[str, str]; names: Mapping[str, str]; notices: tuple[str, ...]; notes: tuple[str, ...]`.
  - `AuthoringService.build_queue(tdd_id: UUID, actor: Actor) -> QueueView` — `ValueError("not a TDD")` for another type; `QueueCycle` propagates; previous entries feed the rebuild rule.
  - `AuthoringService.queue_view(tdd_id: UUID) -> QueueView | None`.
  - `AuthoringService.move_queue_entry(tdd_id: UUID, plan_id: UUID, work_order: str, direction: str) -> QueueView` — `MoveRefused`, or `MoveRefused("<WO> is not in the queue")`.
  - Notice texts: `The <Component> plan changed after this build.`, `The <Component> low-level TDD changed after this build.`, `The TDD changed after this build.`, `<Component> has a ratified plan now.`

- [ ] **Step 1: Write the failing tests** (real store; a TDD with three components, ratified low-level TDDs and plans built as the other plan integration tests do): `test_build_queues_the_ratified_plans_and_lists_the_rest` (a draft plan's component has status `plan-not-ratified`; its needers wait); `test_a_cycle_in_old_data_refuses_and_keeps_the_queue` (Review Focus 1: a v24 TDD with a cycle; a stored queue stays unchanged); `test_a_plan_back_to_draft_gives_a_notice_and_rebuild_drops_it` (Review Focus 2); `test_a_component_that_got_a_ratified_plan_gives_a_notice`; `test_move_and_refusal_through_the_service`; `test_rebuild_keeps_a_valid_move`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** Gather per component: the low-level TDD (child of the TDD with the component's item) at its latest ratified revision, its plan (child of the low-level TDD) at its latest ratified revision; status from what exists. Store entries with `plan_revision_id` and `sources`.
- [ ] **Step 4: Run them to verify they pass**, then `uv run pytest -q` in `packages/meridian-core` with the DB wrapper.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): build, read and move the work queue of a TDD"`

---

### Task 4: The API

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py`, `apps/meridian-api/src/meridian/adapters/api/documents.py`; regenerate `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts`
- Test: `apps/meridian-api/tests/test_work_queue_api.py`, `tests/test_documents.py::test_the_paths`

**Interfaces:**
- Consumes: Task 3.
- Produces (pydantic):
  - `QueueEntryOut`: `plan_id: UUID`, `work_order: str`, `title: str`, `component: str`, `component_name: str`, `needs: list[str]` (work order ids, `COMP/WO` form only when another component), `moved: bool`, `earlier: str | None`, `later: str | None` (None = allowed; else the refusal text).
  - `WaveOut`: `wave: int`, `entries: list[QueueEntryOut]`.
  - `WaitingGroupOut`: `component: str`, `component_name: str`, `kind: str`, `subject: str`, `subject_name: str`, `document_id: UUID | None` (where to fix it), `work_orders: list[str]`.
  - `NotInQueueOut`: `component: str`, `name: str`, `reason: Literal["no-low-level", "no-plan", "plan-not-ratified"]`.
  - `QueueOut`: `built_at: datetime`, `built_by: str`, `plans: list[ComponentRefOut]`, `not_in_queue: list[NotInQueueOut]`, `waves: list[WaveOut]`, `waiting: list[WaitingGroupOut]`, `notices: list[str]`, `notes: list[str]`.
  - `MoveIn`: `plan_id: UUID`, `work_order: str`, `direction: Literal["earlier", "later"]`.
  - Routes: `GET /documents/{document_id}/queue` → `QueueOut` | 404 `No work queue yet` | 400 `not a TDD`; `POST /documents/{document_id}/queue` → `QueueOut` | 400 cycle text; `POST /documents/{document_id}/queue/move` (`MoveIn`) → `QueueOut` | 400 refusal text.
- Waiting groups: one group per (component, kind, subject); `document_id`: the TDD for `no-low-level`, the low-level TDD for `no-plan` and `gap`, the plan for `plan-not-ratified`, none for `waits-on`.

- [ ] **Step 1: Write the failing tests** (real store): `test_no_queue_is_a_404`; `test_build_then_get`; `test_a_cycle_is_a_400_with_its_text`; `test_move_and_its_refusal`; `test_a_stale_move_is_a_400` (Review Focus 3: `"<WO> is not in the queue"`); `test_a_prd_is_a_400`; each entry's `earlier`/`later` matches `refusal()`; add the three paths to `test_the_paths`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; regenerate `openapi.json` and `pnpm gen:api`.
- [ ] **Step 4: Run them to verify they pass**, with `tests/test_documents.py`.
- [ ] **Step 5: Commit** — `git commit -m "feat(api): build, read and move the work queue"`

---

### Task 5: The page

**Files:**
- Create: `apps/meridian-web/src/app/projects/[id]/plans/WorkQueue.tsx`, `apps/meridian-web/src/lib/workQueue.ts`, `apps/meridian-web/src/lib/workQueue.test.ts`
- Modify: `apps/meridian-web/src/app/projects/[id]/plans/page.tsx` (the section after "Before the work can start", per TDD), `apps/meridian-web/src/app/globals.css` (a `.work-queue` block)

**Interfaces:**
- Consumes: Task 4's generated types; the page's `/components` data (`problems`, component count) for the confirmation.
- Produces, in `workQueue.ts`: `waveHeader(w: WaveOut): string` (copy per Global Constraints), `waitingLine(g: WaitingGroupOut): string` (e.g. `13 work orders of the Authoring service wait for a low-level TDD of Meridian store` — groups of the same component and kind join their subjects: `… of Meridian store and Document model`), `confirmLines(components, notInQueue)` → the confirmation's lines, `woRange(ids: string[]): string` (reuse `workOrderRange` from `needs.ts` if it fits).

- [ ] **Step 1: Write the failing tests** for the four functions with the spec's texts (the mockup lines are the expected outputs).
- [ ] **Step 2: Run them to verify they fail** — `pnpm test`.
- [ ] **Step 3: Implement** to the mockups and the spec's "The page", with impeccable (extension of the Plans page; read its craft floor first). Buttons off with the refusal as `title` and `aria-describedby`; the confirmation in the page (not a modal); `role="status"` for notes, notices as in the mockup; phone layout stacks rows with labels.
- [ ] **Step 4: Verify**: `pnpm test && pnpm typecheck && pnpm lint`; impeccable shots of `/projects/<trial prd>/plans` at 1440x900 and 390x844 against a live API (built queue, empty state, confirmation, a refused move); fix what the render shows.
- [ ] **Step 5: Commit** — `git commit -m "feat(web): the work queue on the Plans page"`

---

### Task 6: The docs

**Files:**
- Modify: `docs/RUNBOOK.md` (the work queue: build, waves, waiting, moves, rebuild, notices), `docs/components/plan.md` (MERIDIAN-118 part 1 built; status), `apps/meridian-web/DESIGN.md` (the queue table and the in-page confirmation), `CHANGELOG.md` (`[Unreleased]`: Added)

- [ ] **Step 1: Write** each to the built state (each sentence true of the code).
- [ ] **Step 2: Gate** (controller) and **commit** — `git commit -m "docs: the work queue is built"`
