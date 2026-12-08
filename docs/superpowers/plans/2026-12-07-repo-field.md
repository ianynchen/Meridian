# Repo Names and the Repo Field Implementation Plan (MERIDIAN-144)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each repo in the Systems list has a short name; the TDD names its system and each component's repo (declaration v27); Ratify checks them against the Systems list; a low-level TDD shows its component's repo.

**Architecture:** A migration adds `system_repo.name`; the systems service, API and page carry it. Declaration v27 adds `system` to the TDD's Design Summary, `repo`/`repo_op` to TDD components and `repo` to the low-level TDD's parent link. Pure checks in a new `application/docmodel/placement.py` give the completeness findings; the Ratify gate adds the Systems-list reasons through a lookup given to `AuthoringService`. The design prompts get the Systems list.

**Tech Stack:** Python 3.14, psycopg, yoyo, FastAPI, Next.js 16 / React 19, vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-tickets-design.md` — section "Part 1 — repo names and the repo field (MERIDIAN-144)" (approved 2026-12-07).

## Global Constraints

- Repo name: `[a-z0-9][a-z0-9-]*`, unique in its system. Migration fill: the URL's last part without `.git` (`git@github.com:acme/orders.git` → `orders`), with `-2`, `-3` for a clash.
- v27 is a full copy of v26 with only these changes: TDD `design-summary` gets `{name: system, type: text, required: false}`; TDD `components` gets `{name: repo, type: text, required: false}` and `{name: repo_op, type: tag, values: [existing, new], required: false}` with the guidance sentence from the spec; low-level TDD `parent-tdd-link` gets `{name: repo, type: text, required: false}`.
- Generic code in `application/docmodel/*.py` names no document type and no section id (tests/architecture/test_docmodel_generators_are_generic.py): find sections by the field names `system`, `repo`, `repo_op`.
- Checks apply only to revisions under v27; a v26 revision keeps its v26 checks and is never refused for these fields.
- Finding texts, exact: `system-missing` "Name the system that this design changes"; `repo-missing` "Name the repo of <component name>"; `system-unknown` "No system named <name> in Systems"; `repo-unknown` "<component name>: no repo named <repo> in <system>; add it to the system or mark it new"; `repo-exists` "<component name>: <repo> exists in <system>; mark it existing".
- `system-missing` and `repo-missing` are completeness codes (the gate reads them; a save is not refused). The three Systems-list reasons are added in the Ratify gate only.
- Prompts with a changed body get a new `hash:` (tests/unit/test_prompts.py gives the value).
- UI: the Systems repo row shows the name first (plain), the URL under it (muted); mockup `docs/superpowers/specs/2026-12-07-tickets/system-names.png`; impeccable for the page change.
- Version: one minor step above main when finished (main is 0.7.0 today → 0.8.0).
- Tests against `_test` databases only (`scratchpad/withdb.sh`).

## Review Focus

1. A TDD saved under v27 for the first time with no system and no repos: the save succeeds; Ratify is refused with "Name the system that this design changes" and one "Name the repo of …" per component.
2. A repo renamed in Systems after a TDD named it: the TDD's Ratify gives "repo-unknown" for that component (no crash, no silent pass).
3. A low-level TDD made from a v26 TDD component (no `repo`): its parent link shows no repo, and nothing writes the parent's id into `repo` (the `_first_content` trap).
4. Two repos in one system whose URLs end the same (`acme/orders` and `other/orders`): the migration names them `orders` and `orders-2`.
5. No systems in Meridian at all: the design prompt says "No systems in Meridian yet: propose a system name and new repos", and the gate gives "No system named <name> in Systems".

Each line has its test in the task that owns the code (Tasks 1, 3, 4, 5).

---

### Task 1: Repo names — migration, store, service, API

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0035-repo-names.py` (`__depends__ = {"0034-systems"}`)
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (`RepoRow.name: str`; `SystemStore.add_repo`/`update_repo` take `name`), `adapters/store/store.py` (`_REPO_COLS`, `add_repo`, `update_repo`), `application/systems/model.py`, `application/systems/service.py` (`add_repo`, `update_repo`, the views carry `name`), `apps/meridian-api/src/meridian/adapters/api/systems.py` and `schemas.py` (`RepoIn.name: str | None`, `RepoOut.name: str`), `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts`
- Test: `packages/meridian-core/tests/integration/test_systems_store.py`, `test_systems_service.py`, `tests/unit/test_systems_model.py`, `apps/meridian-api/tests/test_systems_api.py`

**Interfaces:**
- Produces: `check_repo_name(name: str) -> str` and `name_from_url(url: str) -> str` in `systems/model.py` ("A repo name is lower-case letters, digits and -, and starts with a letter or digit"); `NameTaken` for a name already in the system ("A repo named <name> is already in <system>"); `SystemsService.repo_names(system_name: str) -> list[str] | None` (None when no system has that name) — Task 4 uses it.

- [ ] **Step 1: Write the failing tests**: migration fill on rows made before it (`git@github.com:acme/orders.git` → `orders`; `https://github.com/acme/orders` and `https://gitlab.com/other/orders.git` in one system → `orders`, `orders-2`) (Review Focus 4); `add_repo` without a name takes `name_from_url(url)`; a bad name and a taken name are refused with their texts; `update_repo` can change the name; `repo_names("Acme orders")` lists the names, `repo_names("nope")` is None; the API round-trips `name`.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement** (the migration: add the column, fill it in SQL or a Python step with the clash rule, then `NOT NULL` and `UNIQUE (system_id, name)`); regenerate the OpenAPI and `pnpm gen:api`.
- [ ] **Step 4: Run** the systems tests and the API tests; expect PASS.
- [ ] **Step 5: Commit** `feat(systems): repo names (MERIDIAN-144)`.

### Task 2: Repo names on the system page

**Files:**
- Modify: `apps/meridian-web/src/app/systems/[id]/RepoTable.tsx`, `SystemForm.tsx` (or the repo form), `src/lib/systems.ts`, `src/app/globals.css`, `apps/meridian-web/DESIGN.md` (the Repos table: name first, URL under it)
- Test: `apps/meridian-web/src/lib/systems.test.ts`

**Interfaces:**
- Consumes: `RepoOut.name`, `RepoIn.name` (Task 1).
- Produces: `proposedName(url: string): string` in `lib/systems.ts` (the same rule as `name_from_url`, for the form's placeholder).

- [ ] **Step 1: Write the failing vitest test** for `proposedName` (the four URL forms of Task 1's test).
- [ ] **Step 2: Run** `pnpm --filter meridian-web test`; expect FAIL.
- [ ] **Step 3: Implement** through impeccable (surface brief `apps/meridian-web/.impeccable/surfaces/src-app-systems-page-tsx.md`; craft floor before the first edit): the repo form gets "Name" (placeholder from `proposedName`, the hint "Short and stable: the TDD names the repo by it."); the table shows the name, the display URL under it (`system-names.png`); the Remove question names the repo by its name.
- [ ] **Step 4: Run** lint, typecheck, tests; screenshots of the real page (1440, 390) compared with `system-names.png`.
- [ ] **Step 5: Commit** `feat(web): repo names on the system page (MERIDIAN-144)`.

### Task 3: Declaration v27 and the low-level TDD's repo

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v27.yaml` (copy of v26 plus the Global Constraints' fields), `packages/meridian-core/tests/unit/test_docmodel_v27.py`
- Modify: `packages/meridian-core/tests/unit/test_declaration_freeze.py` (`PINS[27]`), `tests/unit/test_docmodel_v26.py` (pin `load_declaration(26)` where it asserts the version), `application/authoring/service.py` (`start_child`, `_first_content`)
- Test: `test_docmodel_v27.py`, `packages/meridian-core/tests/integration/test_low_level_start.py`

**Interfaces:**
- Produces: in v27, the field names `system` (TDD summary record), `repo`, `repo_op` (TDD components), `repo` (low-level parent link).

- [ ] **Step 1: Write the failing tests**: `test_v27_is_the_default`; `test_v27_differs_from_v26_only_by_the_placement_fields` (diff the two declarations' sections and fields; only the four fields differ, with their types and `repo_op` values `[existing, new]`); in `test_low_level_start.py`: a low-level TDD started from a v27 TDD component with `repo: orders` has `repo: orders` in its parent link; one started from a component without `repo` has no `repo` value and never the parent's id (Review Focus 3).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement**: the YAML; freeze its sha256 in `PINS`; in `start_child`, pass the found component's `repo` to the first content; change `_first_content` so a system section fills the ref field with the item, a field named like a field of the parent item (here `repo`) from that item, and only the remaining text field (`tdd`) with the parent id — by field name match against the parent item, not by section id.
- [ ] **Step 4: Run** the unit tests, `test_low_level_start.py`, `tests/architecture`; expect PASS.
- [ ] **Step 5: Commit** `feat(docmodel): v27 — the TDD's system, each component's repo, the low-level TDD's repo (MERIDIAN-144)`.

### Task 4: Ratify checks

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/placement.py`
- Modify: `application/docmodel/checks.py` (`COMPLETENESS_CODES` gets `system-missing`, `repo-missing`; `check_document` runs `check_placement`), `application/authoring/service.py` (`AuthoringService.__init__(..., system_repos: SystemRepos | None = None)` or a setter `use_systems(lookup)`; `_gate` adds the Systems-list reasons), `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (give the service the lookup from `SystemsService.repo_names`)
- Test: `packages/meridian-core/tests/unit/test_placement.py`, `packages/meridian-core/tests/integration/test_tdd_placement_gate.py`

**Interfaces:**
- Consumes: v27 field names (Task 3); `SystemsService.repo_names` (Task 1).
- Produces: `check_placement(declaration, content) -> list[DocFinding]` (the two completeness findings; empty when the document's type has no `system` field, i.e. under v26); `placement(declaration, content) -> Placement` (`system: str | None`, `components: list[tuple[item_id, name, repo | None, repo_op | None]]`) for the gate and for part 2; `SystemRepos = Callable[[str], Awaitable[list[str] | None]]` in `ports.py`.

- [ ] **Step 1: Write the failing tests**: unit — v27 content with no system and two components without repo gives `system-missing` and two `repo-missing` with the exact texts; v26 content gives none; integration through the real service and store — a v27 TDD saves without refusal (Review Focus 1), and `ratify` is refused with the first reason; with a lookup: unknown system → "No system named … in Systems" (and with no systems at all, Review Focus 5); `repo_op: existing` with a name not in the system → `repo-unknown` text; `repo_op: new` with a name that exists → `repo-exists` text; all names right → Ratify passes these checks; a repo renamed after the TDD named it → `repo-unknown` (Review Focus 2).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** (`placement.py` finds the section with a `system` field and the section whose items have a `repo` field; the gate reasons come after `_rests_on_no_fact`; a `repo` with no `repo_op` is treated as `existing`).
- [ ] **Step 4: Run** the new tests, `tests/architecture`, the authoring tests; expect PASS.
- [ ] **Step 5: Commit** `feat(tdd): Ratify checks the system and each component's repo (MERIDIAN-144)`.

### Task 5: The design prompts get the Systems list

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/design.md`, `design-details.md`, `revise.md` (the component part), `prompts/__init__.py` (`design_note(systems: str)` and the others that need it, as `describe_note` takes `sources`), `application/assistants/runner.py` (fill `$systems` from a lookup given to the runner), `apps/meridian-cli/.../serve.py` (give the runner the systems text source)
- Test: `packages/meridian-core/tests/unit/test_prompts.py`, `tests/integration/test_design_runner.py`

**Interfaces:**
- Consumes: `SystemsService` (list of systems with repo names and URLs).
- Produces: `systems_text(systems) -> str` ("<system>: <name> (<url>), …" one line per system; with none: "No systems in Meridian yet: propose a system name and new repos").

- [ ] **Step 1: Write the failing tests**: the prompt body holds the rule sentence (the v27 guidance) and the `$systems` part; `systems_text` for two systems and for none (Review Focus 5); a design run's prompt (FakeEngine) holds the system and repo names; the prompt hashes.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement**; bump each changed prompt's `hash:` and `version`.
- [ ] **Step 4: Run** the prompt and runner tests; expect PASS.
- [ ] **Step 5: Commit** `feat(prompts): the design runs see the Systems list (MERIDIAN-144)`.

### Task 6: Docs and version

**Files:**
- Modify: `docs/RUNBOOK.md` (repo names; the TDD's system and repos; the new Ratify reasons; a v26 TDD gets the fields at its next save, and adding them makes a new revision that sends its children to draft), `docs/components/high-level-tdd.md` and `low-level-tdd.md` (v27 fields), `docs/components/document-model-declaration.md` (v27), `docs/PROJECT.md`, `CHANGELOG.md` (0.8.0, Added), the version fields as the last release bumped them.

- [ ] **Step 1: Write the docs.**
- [ ] **Step 2: Bump the version** to one minor step above main.
- [ ] **Step 3: Run the gate** `scratchpad/withdb.sh bash scripts/check.sh`; expect green.
- [ ] **Step 4: Live check**: on a `_test` database with `meridian serve`, a system with two named repos; a v27 TDD whose Ratify gives the texts, then passes after the names are set; a low-level TDD made from it shows its repo. Record in the PR.
- [ ] **Step 5: Commit** `docs: repo names and the repo field (MERIDIAN-144); version`.
