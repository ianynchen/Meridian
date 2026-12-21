# Planned Systems and Modules (MERIDIAN-229) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A TDD names its system and the module of each component; a name that Systems does not hold becomes a planned system or a planned module at ratification, and waits for the person.

**Architecture:** Each responsibility has one component. `docmodel/placement.py` reads what a TDD says and checks it against a set of names. A new component `systems/planned.py` owns the planned entries: it makes them from a placement, it gives the names that a design can refer to, and it turns a module name into its repo. The authoring service tells a callback about a ratification; it does not know Systems. The ticket and development code keep `Placement.repo_of` as their one way to get a repo, so they do not change.

**Tech Stack:** Python 3.12, psycopg, yoyo migrations, FastAPI, Next.js 16, vitest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`, section "The Systems model (piece 1)", paragraphs "Module states", "A planned system or module", "The document declaration". Mockups: `docs/superpowers/specs/2026-12-20-systems-modules-decisions-mockups.html` (mockup 1 second row, mockup 2 last group).

**Not in this plan:** the stored choice of a module for a component of an old TDD (see Deviations 4); decisions of a planned module (MERIDIAN-221).

## Global Constraints

- **The componentized design is binding (owner, 2026-12-20).** One responsibility for each class and file. State stays behind the interface of its component: no caller reads the tables or the stored fields of another component. New behaviour goes into its own component, not into a class that has a different job. A reviewer rejects a task that breaks this.
- Layers: adapters → application → domain. In `application`: `development` > `tickets | assistants` > `authoring | systems` > … > `docmodel`. `authoring` and `systems` never import each other; the wiring (`apps/meridian-cli/src/meridian/adapters/cli/serve.py`) connects them. `lint-imports` (7 contracts) stays clean; mypy strict stays clean.
- A document keeps the declaration version that it was written with. The reader and the checks of the old form (v27, v28: `repo`, `repo_op`) keep their behaviour and their texts.
- A plan row is a module with `planned_by` set and `key` empty (`model.is_plan`). A scan never deletes, changes or adopts a plan row, and never copies its system note.
- No system gets a member and no module is confirmed without a person's act.
- A refusal is `ValueError` → HTTP 400; `NameTaken` → 409; `LookupError` → 404.
- Texts on the page and in refusals are in Simplified Technical English and are given verbatim in the tasks.
- Versions at the end: core `0.11.0`, API `0.5.0`, CLI `0.9.5`, web `0.11.0`. Newest migration: `0049-planned` (depends on `0048-modules`).
- Prompt files: frontmatter `version` +1, `updated`, `hash` = first 12 hex of sha256 of the body without the trailing newline.
- TDD: the failing test first, through the real path (store tests on the test database).

## Review Focus

1. A scan of a repo that holds a plan row: the row stays, is not matched by path, and scanned modules do not get its system note. → Task 1.
2. The same TDD is ratified again (an amendment): no second system, no second module. → Task 3.
3. Two components name the same new module: one row. The same new module with two different repos: Ratify refuses. → Tasks 2, 3.
4. A draft written under v28 moves to v29 at its next save: the gate says `module-missing` for each component; the save is not refused. → Task 2.
5. The Modules view has a group with no repo: the repo count of the view tabs does not count it. → Task 6.
6. A planned module whose repo is new: the ticket and the coding run say why they cannot start; after a repo with that name is added, they find it. → Task 3.

## File Structure

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/domain/docmodel/v29.yaml` | The declaration: `system_op`, `module`, `module_op`. |
| `…/application/docmodel/placement.py` (modify) | What a TDD says about where it is built (both forms), and its checks against `Registered`. |
| `…/application/systems/planned.py` (new) | `PlannedMixin`: planned entries from a placement, `registered()`, `with_repos()`, `confirm_system()`. Pure `plan_changes`. |
| `…/application/systems/model.py` (modify) | `is_plan`; `merge_modules` leaves plan rows out; `systems_text`. |
| `…/application/systems/modules.py` (modify) | Tags, acts and the view group of plan rows. |
| `…/application/systems/service.py` (modify) | `SystemsService(ReposMixin, ModulesMixin, PlannedMixin)`; overview of a planned system. `repo_names` is deleted. |
| `…/adapters/store/migrations/0049-planned.py`, `store.py`, `application/ports.py` | Columns, rows, store methods. |
| `…/application/authoring/service.py` (modify) | `use_systems(Registry)`, `on_ratified(callback)`. |
| `…/application/tickets/service.py` (modify) | `read` asks Systems for the placement with repos. |
| `apps/meridian-api/…/systems.py`, `schemas.py` | The new fields and `POST /systems/{id}/confirm`. |
| `apps/meridian-web/src/app/systems/…`, `src/lib/systems.ts` | Planned rows on the three views. |

---

### Task 1: Data for planned entries

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0049-planned.py`
- Modify: `application/ports.py` (rows, `SystemStore`), `adapters/store/store.py`, `application/systems/model.py`, `application/systems/repos.py`
- Test: `tests/integration/test_systems_migration.py`, `tests/integration/test_systems_store.py`, `tests/unit/test_systems_model.py`

**Interfaces — Produces:**
- `SystemRow.state: Literal["confirmed", "planned"]`, `SystemRow.planned_by: UUID | None`.
- `ModuleRow.repo_id: UUID | None`, `ModuleRow.planned_by: UUID | None`, `ModuleRow.planned_repo: str | None`; `ModuleState` gets `"planned"`.
- `model.is_plan(module: ModuleRow) -> bool`: `planned_by is not None and key is None`.
- `PlannedModule(name: str, repo_id: UUID | None, planned_repo: str)` in `ports.py`.
- Store: `record_plan(planned_by: UUID, new_system: str | None, system_name: str | None, modules: Sequence[PlannedModule]) -> None` (one transaction: makes the system with state `planned` when `new_system` is given and no system has the name; each module as `proposed`, `key` NULL, `path` `''`, kind NULL, `proposed_system_id` = the system named `system_name`); `confirm_system(system_id) -> SystemRow`; `attach_planned(repo_id: UUID, name: str) -> None`; `plan_rows() -> list[ModuleRow]` (the modules with no repo).
- `confirm_module`: a plan row becomes `planned`, another row `confirmed`; membership as today.
- `link_module`: the source can be `not_found` or `planned`; the rest as today.

**0049:** `system.state text NOT NULL DEFAULT 'confirmed' CHECK (state IN ('confirmed','planned'))`, `system.planned_by uuid NULL`; `module.repo_id` nullable; `module.planned_by uuid NULL`, `module.planned_repo text NULL`; the state check gets `planned`; the unique index `module_name` covers `confirmed`, `not_found`, `planned`. Rollback: delete the rows where `repo_id IS NULL`, then reverse each step.

- [ ] **Step 1: Failing tests**

```python
# test_systems_model.py
def test_a_scan_leaves_a_plan_row_alone():
    plan = module(key=None, path="", state="proposed", planned_by=DOC, proposed_system_id=SYS)
    changes = merge_modules([plan], [scanned(key=".", path="")])
    assert changes.insert == (scanned(key=".", path=""),)
    assert changes.update == () and changes.delete == () and changes.proposed_system_id is None

# test_systems_store.py
async def test_record_plan_is_idempotent(store): ...
    # twice the same call: one system "Shop" (state planned, planned_by DOC), one module "Checkout"
async def test_confirm_makes_a_plan_row_planned_and_a_member(store): ...
    # state == "planned"; members(shop.id) == [checkout.id]
async def test_a_planned_module_takes_the_scanned_module(store): ...
    # link_module(planned.id, proposed.id): key, path, scan facts of the scanned row; state "confirmed"
async def test_a_new_repo_takes_its_planned_modules(store): ...
    # attach_planned(repo.id, "shop"): repo_id set where repo_id IS NULL and planned_repo = "shop"
async def test_a_planned_name_is_unique(store): ...
    # confirm of a second plan row "Checkout" raises NameTaken
# test_systems_migration.py
async def test_0049_and_its_rollback(...): ...
```

- [ ] **Step 2: Run them; each fails** (`uv run pytest packages/meridian-core/tests/unit/test_systems_model.py packages/meridian-core/tests/integration/test_systems_store.py packages/meridian-core/tests/integration/test_systems_migration.py -q`).
- [ ] **Step 3: Write 0049, the rows, the store methods.** In `merge_modules`, the first line removes the rows where `is_plan` is true. `record_plan` skips a module when a row has its name and is `confirmed`, `not_found`, `planned`, or has `planned_by` set.
- [ ] **Step 4: `ReposMixin.add_repo` calls `self._store.attach_planned(repo.id, repo.name)` after the insert.** Test in `test_systems_service.py`: `test_add_repo_attaches_planned_modules`.
- [ ] **Step 5: Fix each place that reads `module.repo_id` as never empty** (mypy shows them). A module with no repo has no scan and no document.
- [ ] **Step 6: Run core tests, ruff, mypy, lint-imports; commit** `feat: store planned systems and modules (MERIDIAN-229)`.

---

### Task 2: Declaration v29, the placement reader and the Ratify checks

**Files:**
- Create: `domain/docmodel/v29.yaml` (copy of v28 with the changes below)
- Modify: `application/docmodel/placement.py`, `application/ports.py` (`SystemRepos` → `Registry`), `application/authoring/service.py` (the gate), `application/systems/planned.py` (create, with `registered` only), `application/systems/service.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`
- Test: `tests/unit/test_placement.py`, `tests/integration/test_tdd_placement_gate.py`

**v29:** Design Summary record gets `- {name: system_op, type: tag, values: [existing, new], required: false}`. A component gets `- {name: module, type: text, required: false}` and `- {name: module_op, type: tag, values: [existing, new], required: false}`; `repo` and `repo_op` stay (the repo of a new module). The low-level TDD's record (the one with `tdd`, `component`, `repo`) gets `- {name: module, type: text, required: false}`; the existing copy rule of `_first_content` fills it.

**Interfaces — Produces:**

```python
@dataclass(frozen=True)
class Component:
    id: str; name: str
    module: str | None; module_op: str | None
    repo: str | None; repo_op: str | None

@dataclass(frozen=True)
class Placement:
    system: str | None
    system_op: str | None
    components: list[Component]
    modules_form: bool          # True: the type has `module` (v29); False: the old form
    def repo_of(self, component: str) -> tuple[str, str | None, str | None]  # unchanged

@dataclass(frozen=True)
class Registered:               # the names that a design can refer to
    systems: frozenset[str]
    modules: frozenset[str]     # confirmed, planned, not found
    repos: frozenset[str]

def check_systems(declaration, content, registered: Registered) -> list[DocFinding]
```

- `ports.Registry = Callable[[], Awaitable[Registered]]`; `AuthoringService.use_systems(lookup: Registry)`.
- `PlannedMixin.registered() -> Registered`. `SystemsService.repo_names` is deleted; the wiring is `service.use_systems(systems.registered)`.

**Checks of the new form** (the old form keeps its codes and texts):

| Code | When | Message |
|---|---|---|
| `system-unknown` | `system_op` is not `new`, name not registered | `No system named {s} in Systems: add it in Systems, or mark it new` |
| `system-exists` | `new`, name registered | `{s} exists in Systems: mark it existing` |
| `module-missing` (completeness) | a component with no `module` | `Name the module of {name}` |
| `module-unknown` | `module_op` is not `new`, name not registered | `{name}: no module named {m} in Systems: confirm it in Systems, or mark it new` |
| `module-exists` | `new`, name registered | `{name}: a module named {m} exists in Systems: mark it existing` |
| `repo-missing` (completeness) | a new module with no `repo` | `Name the repo of {name}` |
| `repo-unknown` | new module, `repo_op` is not `new`, repo not registered | `{name}: no repo named {r} in Systems: add it in Systems or mark it new` |
| `repo-exists` | new module, `repo_op` `new`, repo registered | `{name}: a repo named {r} exists in Systems: mark it existing` |
| `module-repo-differs` | two components, the same new module, different `repo` | `{name}: the new module {m} has the repo {r} in {other}: use one repo` |

The repo of an existing module is not read. `describe_placement_checks` gives one line for each section of the form that the type has.

- [ ] **Step 1: Failing tests** in `test_placement.py`: one test for each row of the table (`test_<code>_…`), plus
  `test_the_old_form_keeps_its_findings` (a v28 content gives the v28 codes and texts),
  `test_two_components_can_share_a_new_module` (no finding),
  `test_a_v28_draft_under_v29_names_each_missing_module` (`module-missing` for each component; `check_document` only, no exception).
  In `test_tdd_placement_gate.py`: `test_ratify_accepts_a_new_system_and_a_new_module`, `test_ratify_refuses_an_unknown_module`.
- [ ] **Step 2: Run them; each fails.**
- [ ] **Step 3: Write v29, the reader and the checks.** The form is found by shape, as today: a section whose item has `module` and `module_op` is the new form.
- [ ] **Step 4: Change the port, the gate call and the wiring.** Update each TDD fixture of the current declaration that the gate reads (tests, `tests/live`, `evals`): each component gets `module` and `module_op`.
- [ ] **Step 5: Run core, API and CLI tests, ruff, mypy, lint-imports; commit** `feat: a TDD names the module of each component (MERIDIAN-229)`.

---

### Task 3: The planned component

**Files:**
- Modify: `application/systems/planned.py`, `application/systems/service.py`, `application/authoring/service.py` (`on_ratified`), `application/tickets/service.py` and `tickets/ports.py`, `serve.py`
- Test: `tests/unit/test_systems_planned.py` (new), `tests/integration/test_systems_planned.py` (new), `tests/unit/test_ticket_systems.py`, `tests/integration/test_tdd_placement_gate.py`

**Interfaces — Produces:**

```python
# planned.py
@dataclass(frozen=True)
class PlanChanges:
    new_system: str | None                 # a system to make, state planned
    modules: tuple[PlannedModule, ...]

def plan_changes(place: Placement, repos: Sequence[RepoRow]) -> PlanChanges   # pure

class PlannedMixin:
    async def plan(self, document_id: UUID, place: Placement) -> None
    async def confirm_system(self, system_id: UUID) -> SystemRow
    async def registered(self) -> Registered
    async def with_repos(self, place: Placement) -> Placement
```

- `plan`: nothing for the old form. Else `store.record_plan(document_id, changes.new_system, place.system, changes.modules)`.
- `plan_changes`: `new_system` is `place.system` when `system_op == "new"`; one `PlannedModule` for each different name with `module_op == "new"` and a `repo`: `repo_id` of the repo with that name, else None; `planned_repo` = the name.
- `with_repos`: for the new form, each component whose module name is a stored module (`confirmed`, `not_found`, `planned`, or a plan row) gets `repo` = the name of that module's repo and `repo_op` `existing`, or, with no repo yet, `planned_repo` and `new`. Another component is unchanged. The old form is returned as it is.
- `confirm_system`: a `planned` system becomes `confirmed`; another raises `ValueError("Only a planned system can be confirmed")`.
- `AuthoringService.on_ratified(tell: Callable[[UUID, Placement], Awaitable[None]])`: called after each stored ratification of a type that has a placement. An exception of `tell` is logged with `logger.exception`; the ratification stands. Wiring: `service.on_ratified(systems.plan)`.
- `TicketService.read`: `place = await self._systems.with_repos(await self._documents.ratified_placement(tdd_id))`. `ticket_target` and `component_repo` do not change.

- [ ] **Step 1: Failing unit tests** (`test_systems_planned.py`):

```python
def test_plan_changes_of_a_new_system_and_two_modules():
    place = Placement("Shop", "new", [
        comp("C1", module="Checkout", module_op="new", repo="shop", repo_op="new"),
        comp("C2", module="Checkout", module_op="new", repo="shop", repo_op="new"),
        comp("C3", module="Auth library", module_op="existing"),
    ], modules_form=True)
    assert plan_changes(place, []) == PlanChanges("Shop", (PlannedModule("Checkout", None, "shop"),))

def test_plan_changes_takes_an_existing_repo(): ...   # repo_id == the row's id
def test_the_old_form_plans_nothing(): ...           # PlanChanges(None, ())
```

- [ ] **Step 2: Failing integration tests** (`tests/integration/test_systems_planned.py`): `test_ratify_makes_the_planned_system_and_modules` (through `AuthoringService.ratify` with the wiring: system `Shop` planned, module `Checkout` proposed, plan row, noted for `Shop`); `test_a_second_ratification_adds_nothing`; `test_a_failed_plan_keeps_the_ratification`; `test_with_repos_gives_the_repo_of_each_module` (an existing module; a planned module with a new repo → `("Checkout", "shop", "new")`; after `add_repo(name="shop")` → `"existing"`). In `test_ticket_systems.py`: `test_a_planned_module_with_a_new_repo_gets_no_ticket` (`the repo shop of Checkout is new and not yet in Systems`).
- [ ] **Step 3: Run them; each fails.**
- [ ] **Step 4: Write `plan_changes`, the mixin methods, the callback and the wiring.**
- [ ] **Step 5: Run core and CLI tests, ruff, mypy, lint-imports; commit** `feat: a ratified TDD plans its new system and modules (MERIDIAN-229)`.

---

### Task 4: Texts and views in core; the prompt

**Files:**
- Modify: `application/systems/modules.py`, `service.py`, `model.py`, `assistants/prompts/systems.md`, `assistants/prompts/design.md` (the line about `repo` and `repo_op`)
- Test: `tests/unit/test_systems_module_texts.py`, `tests/unit/test_systems_model.py`, `tests/integration/test_systems_modules.py`, `tests/integration/test_systems_service.py`

**Interfaces — Produces:**
- `module_tag`: a proposed plan row → `Tag("you", "confirm the planned module", "A ratified TDD designs it.")`; state `planned` → `Tag("none", "planned", "No code yet. After a scan finds its code, link the two.")`.
- `module_acts`: a proposed plan row as `proposed`; `planned`: edit, link, retire.
- `kind_why` is unchanged (a planned module with no kind says `not known: scan the repo, or set it`).
- `RepoModules.repo: RepoRow | None`; `modules_view()` ends with one group with no repo when `store.plan_rows()` is not empty.
- `MemberView.repo: RepoRow | None`.
- `SystemOverview.planned_modules: tuple[str, ...]`: the names of the plan rows noted for the system and of its `planned` members. `_overview_tags` of a planned system starts with `Tag("you", "confirm the planned system")`.
- `systems_text`: a planned system is `<name> (planned): …`; a planned member is `<name> (planned, repo <r>)`, or `<name> (planned, new repo <r>)` with no repo yet; after the systems, `In no system: <member>, …` when a `confirmed` or `planned` module is in no system. Proposed rows are not in the text.

**`systems.md` body (version 3):**

```markdown
# The Systems

The systems in Meridian, one line for each system: its name, then its modules as
`<module name> (<kind>, repo <repo name>)`. A system or a module with the word `planned` has a
ratified design and no code yet. The line `In no system:` gives the modules that no system
has. After them come all repos, one line for each as `<repo name> (<URL>)`. A repo does not
belong to a system: any repo can hold the code of any system.

$systems

When you write the Design Summary, `system` names the system that this design changes, and
`system_op` says if it is in this list (`existing`) or not yet (`new`: propose a name). When
you write a component, `module` is the module of this list that holds the component's code,
and `module_op` says if it is in this list (`existing`) or not yet (`new`). For `op: change`,
it is the module that holds the existing code. A new module has a name that you propose and
that no module has, and it needs `repo`: the repo where its code is built, with
`repo_op: existing` for a repo of this list, or `repo_op: new` for a repo name that you propose
(lower-case letters, digits and `-`) and that no repo has. An existing module needs no `repo`.
Two components can have the same module. Ratify refuses a name that is marked `existing` and
is not in this list, and a name that is marked `new` and is in this list.
```

- [ ] **Step 1: Failing tests**: `test_the_tag_of_a_plan_row`, `test_the_tag_and_acts_of_a_planned_module`, `test_systems_text_marks_planned_and_lists_modules_in_no_system` (exact text), `test_modules_view_ends_with_the_group_with_no_repo`, `test_overview_of_a_planned_system` (tag first; `planned_modules == ("Catalog", "Checkout")`), and the prompt hash test that the repo has for each prompt file.
- [ ] **Step 2: Run; fail. Step 3: Write. Step 4: Run core tests, ruff, mypy; commit** `feat: planned entries in the Systems texts and views (MERIDIAN-229)`.

---

### Task 5: API

**Files:** `apps/meridian-api/src/meridian/adapters/api/systems.py`, `schemas.py`, `apps/meridian-web/openapi.json` and the generated client. Test: `apps/meridian-api/tests/test_systems_api.py`.

**Interfaces — Produces:**
- `DocRef {id: UUID, title: str}`.
- `SystemOut.state`, `SystemOut.planned_by: DocRef | None`; the overview item gets `planned_modules: list[str]`.
- `ModuleOut.repo_id: UUID | None`, `planned_repo: str | None`, `planned_by: DocRef | None`, `state` with `planned`.
- `GET /modules`: a group's `repo` can be `null`.
- `POST /systems/{id}/confirm` → the same reply as `PUT /systems/{id}`; 400 for a system that is not planned; 404.
- The adapter gets each title from the authoring service (`service.document(id)`); a document that does not exist gives `planned_by: null`. The systems service does not read documents.

- [ ] **Step 1: Failing tests**: `test_a_planned_system_and_its_confirm`, `test_confirm_of_a_confirmed_system_is_400`, `test_modules_has_a_group_with_no_repo` (`repo is None`, the row's `planned_by.title`), `test_link_a_planned_module`.
- [ ] **Step 2: Run; fail. Step 3: Write. Step 4:** `uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json`, then `pnpm gen:api`.
- [ ] **Step 5: Run API tests, ruff, mypy; commit** `feat: planned systems and modules in the API (MERIDIAN-229)`.

---

### Task 6: Web

**Files:** `apps/meridian-web/src/app/systems/page.tsx`, `[id]/page.tsx`, `[id]/Members.tsx`, `modules/ModuleTable.tsx`, `Views.tsx`, `src/lib/systems.ts`, and their tests. This task goes through the impeccable skill, and ends with a rendered check at 1280 px and 390 px.

- Systems list, a planned system: the name, the tag `planned`, the tag `confirm the planned system`, a button **Confirm**; the meta line `From the TDD <link>, ratified <d Mon>.` (`created_at` of the system) and, when it has them, ` N planned modules: a, b.` (`1 planned module: a.`).
- Each place that shows a system name shows `planned` after the name of a planned system (`sys-meta`).
- Modules view: the group with no repo has the header `No repo yet` and the note `planned by a design`; the repo cell says `<planned_repo> (new)`. A plan row shows `From the TDD <link>.` in place of the tag's reason. A `planned` module in a repo with proposed modules has the act **Link** (the existing form).
- `viewCounts`: the repo count leaves out the group with no repo.
- `lib/systems.ts`: `plannedLine(names: string[]): string`, and `viewCounts` changed.

- [ ] **Step 1: Failing tests**: `viewCounts` with a null group; `plannedLine([])`, `(["a"])`, `(["a","b"])`; `ModuleTable` renders the group with no repo and the TDD link; the list page renders the planned tags and calls `POST /systems/{id}/confirm`.
- [ ] **Step 2: Run; fail. Step 3: Write. Step 4:** `./scripts/check.sh web` exit 0. **Step 5:** the rendered check. **Step 6: commit** `feat: planned systems and modules on the Systems views (MERIDIAN-229)`.

---

### Task 7: Versions and documents

- [ ] Versions as in Global Constraints; the changelog and the architecture page that describe the Systems model get the state `planned`, the declaration v29 and the new component `planned.py`.
- [ ] The full gate: `env -u MERIDIAN_TEST_DSN ./scripts/check.sh` exit 0. Commit `chore: versions for MERIDIAN-229`.

---

## Deviations from the design, for the owner

1. **`system_op` and `module_op` are explicit marks** (`existing` or `new`), as `repo_op` is today. Without a mark, a wrong spelling of a system name makes a planned system. With the mark, Ratify refuses it. Example: `system: Meridan` with `system_op: existing` is refused.
2. **A module from a TDD is `proposed` until you confirm it; then it is `planned`.** The design has one state. Two states keep the rule that the page shows only what waits on you with the tag "confirm".
3. **You link a planned module to its scanned code** (the act Link). Meridian does not link by name. Example: the TDD plans `Checkout`; the scan finds `checkout-service`. Only you know that they are the same.
4. **The stored choice of a module for a component of an old TDD is not built here.** No code reads the module of a component before MERIDIAN-221 (the decisions of a module). I build it with its first reader. A ratified TDD of v27 or v28 stays valid and its work orders start as today.
5. **A TDD does not put an existing module into its system.** Example: the TDD of `Shop` uses the module `Auth library`. `Auth library` goes into `Shop` only when you add it.
6. **When the planning step fails after a ratification (a store error), the ratification stands** and the error is in the log. The planned entries are then missing until the TDD is ratified again. Probability low; I record it in MERIDIAN-230.

A note on a name: the low-level TDD has a section named Modules (the code parts of a component). The TDD field `module` is a module of Systems. The prompt says "the module of this list".
