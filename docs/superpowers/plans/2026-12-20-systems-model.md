# The Systems model (MERIDIAN-219) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A repo is independent of any system, a scan gives each repo its modules (service or library), a person confirms them, and a system is a list of modules that a person chooses.

**Architecture:** One migration renames `system_repo` to `repo`, drops its `system_id`, and adds the tables `module` and `system_module`. The scan reads `<results>/metadata.json` of each module that Sextant analysed and the store merges those facts into the `module` rows in the transaction that finishes the scan; the merge rule is one pure function. `SystemsService` keeps every rule and page text; the API and the web map its views. The Systems part of the portal gets three views: Systems, Modules, Repos.

**Tech Stack:** Python 3.13, psycopg, yoyo migrations, FastAPI, Next.js 16, vitest, biome.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`, section "The Systems model (piece 1)". Mockups 1, 2 and 3 of `2026-12-20-systems-modules-decisions-mockups.html`. Portal rules: `apps/meridian-web/DESIGN.md`.

**Not in this plan** (ticket MERIDIAN-229, after this one): the new document declaration version (the TDD's `system` as a choice, a component's `module`), planned systems and planned modules from a ratified TDD, and the module of a component of an old TDD. So this plan has no state `planned`, and a TDD keeps its fields `system` and `repo`.

## Global Constraints

- A module is a `service` when the sum of its inbound endpoint counts is greater than 0, else a `library`.
- A kind that a person set is never overwritten by a scan.
- No module becomes `confirmed` and no system gets a member without a person's act. The migration makes `proposed` modules only.
- Only a `confirmed` or `not_found` module can be in a system. A `retired` module is in no system.
- A repo name is unique among all repos. A system name is unique. A module name is unique among the modules in the states `confirmed` and `not_found`.
- Opening a page starts no scan. A scan stays a manual act; one scan runs at a time.
- No secret and no local path is stored or shown. Text from scanned code is never rendered as HTML.
- `SystemsService` holds every rule and each text of a page. The API maps; the web selects and joins.
- Layers: adapters → application → domain; `./scripts/check.sh` must pass (ruff, mypy strict, import-linter, tests, web lint, typecheck, vitest, build).
- TDD: write the failing test first, see it fail, then the code.
- Web pages: sentence case; a state colour always has words; name before id; the id small, muted, monospace; no panel in a panel; one solid control in a page head; prose at most 52ch.
- A kind is plain text on a page, not a state tag.

## Review Focus

1. Two systems each have a repo named `api` before the migration: after it the repos are `api` and `api-2`, and nothing is lost. (Task 1)
2. A scan returns no module for a repo that has confirmed modules: each becomes `not_found`; none is deleted and none leaves its system. (Task 2)
3. A person set the kind `service` on a module; a later scan finds no inbound endpoint: the kind stays `service`, and the view shows the scan's value next to it. (Tasks 2, 4)
4. A person confirms a proposed module whose name another confirmed module has: the act is refused with "A module named <name> exists: give this one another name". (Task 4)
5. A person removes a repo while one of its modules is in a system: refused with "Remove its modules from <system names> first". (Task 3)
6. A person confirms a migrated module whose noted system was deleted in between: the module is confirmed and is in no system. (Task 4)

---

## File Structure

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/adapters/store/migrations/0048-modules.py` (new) | The schema change and the move of the stored data. |
| `packages/meridian-core/src/meridian/application/ports.py` | `RepoRow` without `system_id`; `ModuleRow`, `ScannedModule`; the changed `SystemStore`. |
| `packages/meridian-core/src/meridian/application/systems/model.py` | Pure rules: `scan_kind`, `merge_modules`, the changed `need_scan` and `systems_text`. |
| `packages/meridian-core/src/meridian/application/systems/scan.py` | The scan returns `ScannedModule`s. |
| `packages/meridian-core/src/meridian/application/systems/service.py` | Systems and their members; the consumers' lookups. |
| `packages/meridian-core/src/meridian/application/systems/repos.py` (new) | `ReposMixin`: repos, their views, the Scan button and the scan queue (moved out of `service.py`, which is 615 lines today). |
| `packages/meridian-core/src/meridian/application/systems/modules.py` (new) | `ModulesMixin`: the acts on a module and the Modules view. |
| `packages/meridian-core/src/meridian/adapters/store/store.py` | The SQL of the changed port. |
| `apps/meridian-api/src/meridian/adapters/api/systems.py`, `schemas.py` | The routes and their shapes. |
| `apps/meridian-web/src/app/systems/…` | The three views, one system, one document. |
| `apps/meridian-web/src/lib/systems.ts` | The words that the pages join. |

`class SystemsService(ReposMixin, ModulesMixin)` keeps one object for the API, the CLI and the tickets service.

---

### Task 1: The schema and the stored data

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0048-modules.py` (`__depends__ = {"0047-no-verb-list"}`)
- Test: `packages/meridian-core/tests/integration/test_systems_migration.py` (new)

**Interfaces:**
- Produces (tables after the migration):
  - `repo`: the columns of `system_repo` without `system_id` and `position`; `UNIQUE (name)`. No unique index on `url` (two rows can hold one URL after the migration; the service refuses a new duplicate, Task 3).
  - `module (id uuid PK, repo_id uuid NOT NULL REFERENCES repo ON DELETE CASCADE, name text NOT NULL CHECK (name <> ''), key text, path text NOT NULL DEFAULT '', kind text CHECK (kind IN ('service','library')), kind_source text CHECK (kind_source IN ('scan','person')), scan_kind text CHECK (scan_kind IN ('service','library')), inbound jsonb, state text NOT NULL CHECK (state IN ('proposed','confirmed','not_found','retired','ignored')), proposed_system_id uuid REFERENCES system ON DELETE SET NULL, seen_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (repo_id, key))`
  - `CREATE UNIQUE INDEX module_name ON module (name) WHERE state IN ('confirmed','not_found')`
  - `system_module (system_id uuid REFERENCES system ON DELETE CASCADE, module_id uuid REFERENCES module ON DELETE CASCADE, PRIMARY KEY (system_id, module_id))`
  - `repo_scan.facts boolean NOT NULL DEFAULT false` (true: the scan kept module facts)
  - `repo_document.module_id uuid REFERENCES module ON DELETE SET NULL`

- [ ] **Step 1: Write the failing tests.** Use the pattern of the existing migration tests of this package (find one with `grep -rl "apply_migrations\|yoyo" packages/meridian-core/tests`): bring a schema to `0047-no-verb-list`, insert rows, apply `0048-modules`, then read.

```python
async def test_repos_lose_their_system_and_keep_their_rows(...):
    # before: system A with repo "api" (2 documents "api", "apps/web" from a succeeded scan),
    #         system B with repo "api" and no scan
    # after:
    assert sorted(names_of("repo")) == ["api", "api-2"]          # A's first: by system.created_at
    assert count("repo_scan") == before_scans and count("repo_document") == before_documents

async def test_each_scanned_document_becomes_a_proposed_module(...):
    rows = modules_of(repo_a)
    assert {(m.name, m.key, m.path, m.state, m.proposed_system_id) for m in rows} == {
        ("api", ".", "", "proposed", system_a),
        ("apps/web", "apps/web", "apps/web", "proposed", system_a),
    }
    assert all(m.kind is None for m in rows)
    assert document_module_ids(repo_a) == {m.id for m in rows}

async def test_a_repo_with_no_scan_gets_one_proposed_module(...):
    assert [(m.name, m.key, m.path, m.state, m.proposed_system_id) for m in modules_of(repo_b)] == [
        ("api-2", None, "", "proposed", system_b)
    ]

async def test_no_system_has_a_member_and_old_scans_hold_no_facts(...):
    assert count("system_module") == 0
    assert facts_of_every_scan() == {False}
```

- [ ] **Step 2: Run them.** `cd packages/meridian-core && uv run pytest tests/integration/test_systems_migration.py -q` → FAIL (no migration `0048-modules`).

- [ ] **Step 3: Write the migration.** One `step` with the reverse SQL, as the earlier migrations. Order: add `module`, `system_module`, the two columns; fill `module` from `repo_document` of each repo (name = the document name; key = `'.'` when the name equals the repo name, else the name; path = `''` for key `'.'`, else the key) and one row with a NULL key for each repo with no document; set `repo_document.module_id`; rename duplicate repo names with `-2`, `-3` (the SQL shape of `0035-repo-names.py`, ordered by `system.created_at`, then `position`); drop the two `UNIQUE (system_id, …)` constraints, `system_id` and `position`; rename the table to `repo`; add `UNIQUE (name)`.

- [ ] **Step 4: Run them.** Same command → 4 passed.

- [ ] **Step 5: Commit.** `git commit -m "feat(store): repos without a system, modules and system members (MERIDIAN-219)"`

---

### Task 2: A scan keeps the facts of each module

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/ports.py`, `application/systems/model.py`, `application/systems/scan.py`, `adapters/store/store.py`
- Test: `tests/unit/test_systems_model.py`, `tests/integration/test_systems_scan.py`, `tests/integration/test_systems_store.py`

**Interfaces:**
- Produces, in `ports.py`:

```python
ModuleKind = Literal["service", "library"]
ModuleState = Literal["proposed", "confirmed", "not_found", "retired", "ignored"]

@dataclass(frozen=True)
class ScannedModule:
    key: str                  # the module's `dir` in Sextant's modules.json; "." for the repo root
    name: str                 # the repo name for ".", else the key
    path: str                 # "" for ".", else the key
    inbound: dict[str, int]   # metadata.json: endpoints.inbound, protocol → count
    markdown: str

@dataclass(frozen=True)
class ModuleRow:
    id: UUID
    repo_id: UUID
    name: str
    key: str | None
    path: str
    kind: ModuleKind | None
    kind_source: Literal["scan", "person"] | None
    scan_kind: ModuleKind | None
    inbound: dict[str, int] | None
    state: ModuleState
    proposed_system_id: UUID | None
    seen_at: datetime | None
```

  `RepoRow` loses `system_id` and `position`. `ScanRow` gets `facts: bool = False`.
- Produces, in `model.py`:

```python
def scan_kind(inbound: Mapping[str, int]) -> ModuleKind: ...

@dataclass(frozen=True)
class ModuleChanges:
    update: tuple[tuple[UUID, ScannedModule, ModuleState], ...]  # the stored row, its facts, its new state
    insert: tuple[ScannedModule, ...]                             # new rows, state "proposed"
    not_found: tuple[UUID, ...]                                   # confirmed rows that the scan did not return
    delete: tuple[UUID, ...]                                      # proposed rows that the scan did not return

def merge_modules(stored: Sequence[ModuleRow], scanned: Sequence[ScannedModule]) -> ModuleChanges: ...
```

- Changes, in `ports.py` `SystemStore`: `finish_scan(scan_id, commit, sextant_version, enrich, install_error, modules: list[ScannedModule]) -> None` (the parameter `modules: int` and `documents` go; the row's `modules` count is `len(modules)`, and `facts` is true).
- `scan.py`: `ScanOutcome.modules: list[ScannedModule]`; the field `documents` goes.

- [ ] **Step 1: Write the failing unit tests** in `tests/unit/test_systems_model.py`:

```python
def test_a_module_with_an_inbound_endpoint_is_a_service():
    assert scan_kind({"rest": 41}) == "service"
    assert scan_kind({"rest": 0, "grpc": 2}) == "service"

def test_a_module_with_no_inbound_endpoint_is_a_library():
    assert scan_kind({}) == "library"
    assert scan_kind({"rest": 0}) == "library"

def test_a_new_key_is_inserted_and_a_stored_key_is_updated():
    kept = module(key="apps/api", state="confirmed")
    changes = merge_modules([kept], [scanned("apps/api"), scanned("apps/cli")])
    assert [(i, s.key, state) for i, s, state in changes.update] == [(kept.id, "apps/api", "confirmed")]
    assert [s.key for s in changes.insert] == ["apps/cli"]
    assert changes.not_found == () and changes.delete == ()

def test_a_confirmed_module_that_the_scan_did_not_return_is_not_found():
    gone = module(key="apps/old", state="confirmed")
    assert merge_modules([gone], []).not_found == (gone.id,)

def test_a_proposed_module_that_the_scan_did_not_return_is_deleted():
    gone = module(key="apps/old", state="proposed")
    assert merge_modules([gone], []).delete == (gone.id,)

def test_a_not_found_module_that_comes_back_is_confirmed():
    back = module(key="apps/api", state="not_found")
    assert merge_modules([back], [scanned("apps/api")]).update[0][2] == "confirmed"

def test_ignored_and_retired_modules_keep_their_state():
    rows = [module(key="a", state="ignored"), module(key="b", state="retired")]
    changes = merge_modules(rows, [scanned("a")])
    assert changes.update[0][2] == "ignored"
    assert changes.not_found == () and changes.delete == ()   # the retired "b" is left alone

def test_a_module_added_by_hand_takes_the_scanned_module_of_its_path():
    by_hand = module(key=None, path="apps/web", state="confirmed")
    changes = merge_modules([by_hand], [scanned("apps/web")])
    assert changes.update[0][0] == by_hand.id and changes.insert == ()

def test_a_module_added_by_hand_is_never_not_found():
    by_hand = module(key=None, path="apps/web", state="confirmed")
    assert merge_modules([by_hand], []).not_found == ()
```

  And, in the same file, for `need_scan`:

```python
def test_a_scan_from_before_modules_needs_a_new_scan():
    ok = scan(state="succeeded", commit="a" * 40, facts=False)
    assert need_scan(ok, ok, "a" * 40, None) == Need("the last scan kept no module facts")
```

- [ ] **Step 2: Run them.** `uv run pytest tests/unit/test_systems_model.py -q` → FAIL (`scan_kind` not defined).

- [ ] **Step 3: Implement `scan_kind`, `ModuleChanges`, `merge_modules` and the new `need_scan` rule** in `model.py`. The new rule comes after "the last scan failed" and before "main moved". A scanned module matches a stored row by key; a stored row with no key matches by path.

- [ ] **Step 4: Run them.** → all pass.

- [ ] **Step 5: Write the failing scan test** in `tests/integration/test_systems_scan.py`, with the fake Sextant command that the file already uses: make it write `metadata.json` with `{"endpoints": {"inbound": {"rest": 3}, "outbound": {}}}` into the results folder of one module and with empty `inbound` into the other.

```python
    assert [(m.key, m.name, m.path, m.inbound) for m in outcome.modules] == [
        (".", "orders", "", {"rest": 3}),          # the repo is one module
    ]
    # and, for a repo with modules.json rows "apps/api" and "libs/core":
    assert [(m.key, m.path, m.inbound) for m in outcome.modules] == [
        ("apps/api", "apps/api", {"rest": 3}), ("libs/core", "libs/core", {}),
    ]

async def test_a_results_folder_with_no_metadata_file_gives_no_inbound_endpoint(...):
    assert outcome.modules[0].inbound == {}
```

- [ ] **Step 6: Run it** → FAIL. **Implement** in `scan.py`: `_modules` also returns the key (`row["dir"]`, `"."` for the root alone); `_scan` reads `<results>/metadata.json` (`endpoints.inbound`; a missing or unreadable file gives `{}`) and builds `ScannedModule`s. **Run** → pass.

- [ ] **Step 7: Write the failing store tests** in `tests/integration/test_systems_store.py`:

```python
async def test_finish_scan_stores_the_modules_and_their_documents(store, repo, scan):
    await store.finish_scan(scan.id, "c" * 40, "0.3.0", None, None,
        [ScannedModule("apps/api", "apps/api", "apps/api", {"rest": 2}, "# api")])
    [m] = await store.modules([repo.id])
    assert (m.key, m.state, m.kind, m.kind_source, m.scan_kind, m.inbound) == (
        "apps/api", "proposed", "service", "scan", "service", {"rest": 2})
    [doc] = await store.documents([repo.id])
    assert doc.module_id == m.id
    assert (await store.last_scans([repo.id]))[repo.id][0].facts is True

async def test_a_second_scan_keeps_a_kind_that_a_person_set(store, repo, ...):
    # the module is confirmed with kind "service", kind_source "person"; the scan finds inbound {}
    assert (m.kind, m.kind_source, m.scan_kind) == ("service", "person", "library")

async def test_a_scan_with_no_module_marks_confirmed_modules_not_found(store, repo, ...):
    assert [m.state for m in await store.modules([repo.id])] == ["not_found"]
    assert await store.members(system.id) == [m.id]     # it stays in its system
```

- [ ] **Step 8: Run them** → FAIL. **Implement** in `store.py`: `modules(repo_ids: list[UUID]) -> list[ModuleRow]` (ordered by repo, then name), and `finish_scan` applies `merge_modules` inside its transaction (an updated row takes `inbound`, `scan_kind`, `seen_at = now()`, the new state, and `kind = scan_kind`, `kind_source = 'scan'` unless `kind_source = 'person'`), then replaces the repo's documents with one for each scanned module, with its `module_id`. `DocumentInfo` gets `module_id: UUID | None`. Rename the table in every SQL string of the file (`system_repo` → `repo`), also in the development query at line 173 (`EXISTS (SELECT 1 FROM {s}.system_repo WHERE id = run.repo_id AND has_ci = false)`). `dev_run.repo_id` keeps its reference: the rename keeps the foreign key. **Run** → pass.

- [ ] **Step 9: Commit.** `git commit -m "feat(systems): a scan keeps each module's key, path and inbound endpoints (MERIDIAN-219)"`

---

### Task 3: Repos are independent of systems

**Files:**
- Create: `packages/meridian-core/src/meridian/application/systems/repos.py`
- Modify: `application/systems/service.py`, `application/ports.py`, `adapters/store/store.py`
- Test: `tests/integration/test_systems_service.py`, `tests/integration/test_systems_store.py`

**Interfaces:**
- Changes, `SystemStore`: `add_repo(url, branch, issues_url, name) -> RepoRow`; `repos() -> list[RepoRow]` (all, by name); `repo(repo_id) -> RepoRow | None`; `remove_repo(repo_id)`; `delete_system(system_id)` no longer raises `ScanActive`. `NameTaken` for a name or a URL that another repo has.
- Produces, `repos.py`, `class ReposMixin` (the state it needs is set in `SystemsService.__init__`):

```python
@dataclass(frozen=True)
class ReposView:
    repos: tuple[RepoView, ...]
    sextant_version: str | None
    scan_button: ScanButton

async def add_repo(self, url: str, branch: str, issues_url: str | None, name: str | None = None) -> RepoRow
async def update_repo(self, repo_id: UUID, url: str, branch: str, issues_url: str | None, name: str | None = None) -> RepoRow
async def remove_repo(self, repo_id: UUID) -> None
async def confirm_check(self, repo_id: UUID, command: str, has_ci: bool) -> RepoRow
async def document(self, repo_id: UUID, doc_id: UUID) -> tuple[RepoRow, DocumentText]
async def repos_view(self) -> ReposView
async def start_scan(self) -> list[RepoRow]          # each repo that needs a scan
```

  `RepoView`, `Tag`, `CheckView`, `ScanButton`, `ScanRefused`, `Proposer` move to `repos.py` and stay importable from `service.py` (`development` imports `Tag` from there).
- Texts that change: `_taken` gives "The repo <url> is already in Systems" and "A repo named <name> exists"; `_running_text` gives "A scan of <repo name> is running" (the first active repo).

- [ ] **Step 1: Write the failing service tests** (change the existing tests of repos to the new signatures, and add):

```python
async def test_a_repo_is_added_with_no_system(service):
    repo = await service.add_repo("https://github.com/acme/orders", "main", None)
    assert repo.name == "orders"
    assert [v.repo.name for v in (await service.repos_view()).repos] == ["orders"]

async def test_a_second_repo_with_the_same_url_is_refused(service):
    with pytest.raises(NameTaken, match="The repo https://github.com/acme/orders is already in Systems"):
        await service.add_repo("https://github.com/acme/orders", "main", None, "orders-2")

async def test_a_second_repo_with_the_same_name_is_refused(service):
    with pytest.raises(NameTaken, match="A repo named orders exists"): ...

async def test_a_repo_whose_module_is_in_a_system_is_not_removed(service, ...):
    with pytest.raises(ValueError, match="Remove its modules from Portolan, Shop first"):
        await service.remove_repo(repo.id)

async def test_scan_takes_every_repo_that_needs_one(service, ...):
    assert [r.name for r in await service.start_scan()] == ["billing", "orders"]

async def test_a_system_is_deleted_while_a_scan_runs(service, ...):
    await service.delete_system(system.id)      # a scan belongs to a repo, not to a system
```

- [ ] **Step 2: Run them.** `uv run pytest tests/integration/test_systems_service.py -q` → FAIL.

- [ ] **Step 3: Implement.** Move the repo, view, button and queue code of `service.py` into `ReposMixin` with the new signatures; the store SQL without `system_id`; `remove_repo` reads `store.systems_of_modules` of the repo's modules first (Task 4 produces it; in this task write it in the store: `systems_of_modules(module_ids: list[UUID]) -> dict[UUID, list[SystemRow]]`).

- [ ] **Step 4: Run** the systems tests of the package → pass.

- [ ] **Step 5: Commit.** `git commit -m "refactor(systems): a repo belongs to no system (MERIDIAN-219)"`

---

### Task 4: Modules: the acts of a person and the view

**Files:**
- Create: `packages/meridian-core/src/meridian/application/systems/modules.py`
- Modify: `application/ports.py`, `adapters/store/store.py`, `application/systems/service.py`
- Test: `tests/integration/test_systems_modules.py` (new)

**Interfaces:**
- Produces, `SystemStore`: `module(module_id) -> ModuleRow | None`; `insert_module(repo_id, name, path, kind) -> ModuleRow` (key NULL, `kind_source = 'person'`, state `confirmed`); `update_module(module_id, *, name: str, kind: ModuleKind | None, kind_source: Literal["scan","person"] | None, state: ModuleState) -> ModuleRow`; `link_module(module_id, to_module_id) -> ModuleRow`; `add_members(system_id, module_ids)`; `remove_member(system_id, module_id)`; `remove_from_all(module_id)`; `members(system_id) -> list[UUID]`. `NameTaken` when the partial unique index refuses a name.
- Produces, `modules.py`, `class ModulesMixin`:

```python
@dataclass(frozen=True)
class ModuleView:
    module: ModuleRow
    kind_why: str                      # the muted line under the kind
    tag: Tag
    systems: tuple[SystemRow, ...]
    acts: tuple[Literal["edit", "confirm", "ignore", "link", "retire"], ...]

@dataclass(frozen=True)
class RepoModules:
    repo: RepoRow
    last_ok: ScanRow | None
    modules: tuple[ModuleView, ...]    # no "ignored" and no "retired" module

async def modules_view(self) -> tuple[RepoModules, ...]
async def confirm_module(self, module_id: UUID, name: str | None = None) -> ModuleRow
async def ignore_module(self, module_id: UUID) -> None
async def add_module(self, repo_id: UUID, name: str, path: str, kind: ModuleKind) -> ModuleRow
async def update_module(self, module_id: UUID, name: str, kind: ModuleKind | None) -> ModuleRow
async def link_module(self, module_id: UUID, to_module_id: UUID) -> ModuleRow
async def retire_module(self, module_id: UUID) -> None
```

- Exact texts:

| Case | `tag` | `kind_why` |
|---|---|---|
| proposed | `you` "confirm the module", why "The scan found it on <d Mon>." (a migrated row with no `seen_at`: "From the documents of an earlier scan.") | see below |
| confirmed, key set | `ok` "found in the last scan" | |
| confirmed, no key | `none` "not scanned" | |
| not_found | `you` "not found in the last scan", why "Link it to a module, or retire it." | |

  `kind_why`: `kind_source == "scan"` → "from the scan: <n> inbound endpoints (<PROTOCOLS, upper case, by name>)" or "from the scan: no inbound endpoint" (one endpoint: "1 inbound endpoint"); `kind_source == "person"` and `scan_kind` differs → "set by you; the scan says <scan_kind>"; `person` otherwise → "set by you"; `kind is None` → "not known: scan the repo, or set it".

- Rules: `confirm_module` accepts state `proposed` only; the module then goes into `proposed_system_id` when that system exists, and the note is cleared. `ignore_module`: `proposed` only → `ignored`. `update_module`: `kind` given → `kind_source = "person"`; `kind` None → `kind = scan_kind`, `kind_source = "scan"` (refused with "The scan gave no kind for this module: choose one" when `scan_kind` is None). `link_module`: the module is `not_found`, the target is `proposed` and of the same repo; the module takes the target's key, path, inbound, scan_kind and seen_at, becomes `confirmed`, and the target row is deleted. `retire_module`: `confirmed` or `not_found` → `retired`, and it leaves every system. `add_module`: the path has no leading `/` and no `..` segment; a path that another module of the repo has is refused with "A module at <path> exists in <repo name>".

- [ ] **Step 1: Write the failing tests** in `tests/integration/test_systems_modules.py`:

```python
async def test_confirm_puts_a_migrated_module_into_its_noted_system(service, store, ...):
    row = await service.confirm_module(module.id)
    assert row.state == "confirmed" and row.proposed_system_id is None
    assert await store.members(system.id) == [module.id]

async def test_confirm_with_a_deleted_noted_system_confirms_into_no_system(...):
    await service.delete_system(system.id)
    assert (await service.confirm_module(module.id)).state == "confirmed"

async def test_confirm_with_a_taken_name_is_refused(...):
    with pytest.raises(NameTaken, match="A module named core exists: give this one another name"):
        await service.confirm_module(second.id)
    assert (await service.confirm_module(second.id, "billing-core")).name == "billing-core"

async def test_an_ignored_module_is_not_proposed_by_the_next_scan(...):
    await service.ignore_module(module.id)
    # a second scan returns the same key
    assert [v.module.key for r in await service.modules_view() for v in r.modules] == []

async def test_a_kind_set_by_a_person_shows_the_scan_value(...):
    await service.update_module(module.id, module.name, "service")     # the scan said library
    [view] = (await service.modules_view())[0].modules
    assert (view.module.kind, view.kind_why) == ("service", "set by you; the scan says library")

async def test_the_kind_line_of_a_scanned_service(...):
    assert view.kind_why == "from the scan: 41 inbound endpoints (REST)"

async def test_a_module_added_by_hand(...):
    row = await service.add_module(repo.id, "Meridian web", "apps/meridian-web", "service")
    assert (row.key, row.state, row.kind_source) == (None, "confirmed", "person")
    assert view.tag == Tag("none", "not scanned") and view.acts == ("edit", "retire")

async def test_a_path_that_leaves_the_repo_is_refused(...):
    with pytest.raises(ValueError, match="A path stays inside the repo"):
        await service.add_module(repo.id, "x", "../other", "library")

async def test_link_gives_a_renamed_module_its_new_key(...):
    row = await service.link_module(old.id, found.id)
    assert (row.id, row.key, row.state) == (old.id, "apps/new-name", "confirmed")
    assert await store.module(found.id) is None
    assert await store.members(system.id) == [old.id]

async def test_retire_takes_the_module_out_of_every_system(...):
    await service.retire_module(module.id)
    assert await store.members(system.id) == []
    assert [v for r in await service.modules_view() for v in r.modules] == []
```

- [ ] **Step 2: Run them.** `uv run pytest tests/integration/test_systems_modules.py -q` → FAIL.

- [ ] **Step 3: Implement** the store methods and `ModulesMixin`; `SystemsService` inherits it.

- [ ] **Step 4: Run** → pass.

- [ ] **Step 5: Commit.** `git commit -m "feat(systems): a person confirms, adds, links and retires modules (MERIDIAN-219)"`

---

### Task 5: A system is a list of modules, and the lookups of the other services

**Files:**
- Modify: `application/systems/service.py`, `application/systems/model.py`, `application/docmodel/placement.py` (the two messages only), `application/tickets/service.py` (no change expected; its tests prove it)
- Test: `tests/integration/test_systems_service.py`, `tests/unit/test_systems_model.py`, the existing tests of `placement` and of tickets

**Interfaces:**
- Produces, `SystemsService`:

```python
@dataclass(frozen=True)
class MemberView:
    module: ModuleRow
    repo: RepoRow
    also_in: tuple[SystemRow, ...]

@dataclass(frozen=True)
class SystemOverview:
    system: SystemRow
    members: tuple[MemberView, ...]
    tags: tuple[Tag, ...]

@dataclass(frozen=True)
class SystemDetail:
    system: SystemRow
    members: tuple[MemberView, ...]
    addable: tuple[tuple[ModuleRow, RepoRow], ...]   # confirmed or not_found, not in this system

async def add_modules(self, system_id: UUID, module_ids: Sequence[UUID]) -> None
async def remove_module(self, system_id: UUID, module_id: UUID) -> None
```

  `add_modules` refuses a module that is not `confirmed` or `not_found`: "Confirm <name> first".
- Overview tags: no member → `none` "no modules"; n members `not_found` → `you` "<n> module not found in the last scan" / "<n> modules not found in the last scan"; else `ok` "current".
- The lookups keep their signatures and now ignore membership, because a repo name is unique among all repos:
  - `system_named(name) -> tuple[SystemRow, list[RepoRow]] | None`: the system and **all** repos.
  - `repo_names(system_name) -> list[str] | None`: all repo names when the system exists.
  - `systems_text()`: see the test.
- `placement.py`: `repo-unknown` says "<component>: no repo named <repo> in Systems: add it in Systems or mark it new".

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_systems_text_of_a_tdd_run():
    assert systems_text(
        [("Portolan", ["Binnacle (service, repo binnacle)", "Meridian core (library, repo meridian)"]),
         ("Shop", [])],
        [("binnacle", "https://github.com/acme/binnacle"), ("meridian", "https://github.com/acme/meridian")],
    ) == (
        "Systems:\n"
        "Portolan: Binnacle (service, repo binnacle), Meridian core (library, repo meridian)\n"
        "Shop: no modules\n"
        "Repos:\n"
        "binnacle (https://github.com/acme/binnacle)\n"
        "meridian (https://github.com/acme/meridian)"
    )

def test_the_systems_text_with_nothing_registered():
    assert systems_text([], []) == "No systems in Meridian yet: propose a system name and new repos"

async def test_a_module_can_be_in_two_systems(service, ...):
    await service.add_modules(portolan.id, [auth.id]); await service.add_modules(shop.id, [auth.id])
    [member] = (await service.system_detail(shop.id)).members
    assert [s.name for s in member.also_in] == ["Portolan"]

async def test_a_proposed_module_cannot_join_a_system(service, ...):
    with pytest.raises(ValueError, match="Confirm apps/cli first"): ...

async def test_the_addable_modules_are_the_confirmed_ones_outside_the_system(service, ...): ...

async def test_the_overview_counts_modules_that_the_last_scan_did_not_find(service, ...):
    assert overview.tags == (Tag("you", "1 module not found in the last scan"),)

async def test_a_tdd_names_a_repo_of_any_system(service, ...):
    assert await service.repo_names("Shop") == ["binnacle", "meridian"]
```

- [ ] **Step 2: Run them** → FAIL. **Step 3: Implement.** `systems_text(systems: Sequence[tuple[str, Sequence[str]]], repos: Sequence[tuple[str, str]]) -> str`; the service builds the member texts as "<name> (<kind or 'kind not known'>, repo <repo name>)". **Step 4: Run** the systems, placement and tickets tests → pass (fix the placement message assertions).

- [ ] **Step 5: Commit.** `git commit -m "feat(systems): a system is a list of modules (MERIDIAN-219)"`

---

### Task 6: The API

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/systems.py`, `schemas.py`; `apps/meridian-web/openapi.json` and `src/lib/generated/api.d.ts` (generated)
- Test: `apps/meridian-api/tests/test_systems_api.py`

**Interfaces:**
- Produces (each maps one service call; a refusal keeps today's status mapping: `LookupError` 404, `ValueError` 422, `NameTaken` and `ScanActive` and `ScanRefused` 409):

| Route | Service call | Reply |
|---|---|---|
| `GET /systems` | `systems_overview` | `list[SystemOverviewOut]` |
| `POST /systems`, `PUT /systems/{id}`, `DELETE /systems/{id}` | as today | as today |
| `GET /systems/{id}` | `system_detail` | `SystemDetailOut {system, members: MemberOut[], addable: AddableOut[]}` |
| `POST /systems/{id}/modules` body `{module_ids}` | `add_modules` | 204 |
| `DELETE /systems/{id}/modules/{module_id}` | `remove_module` | 204 |
| `GET /repos` | `repos_view` | `ReposOut {repos: RepoOut[], sextant_version, scan_button}` |
| `POST /repos`, `PUT /repos/{id}`, `DELETE /repos/{id}`, `PUT /repos/{id}/check` | the repo acts | as today's repo routes |
| `POST /repos/scan` | `start_scan` | 202, the repo names |
| `GET /repos/{id}/documents/{doc_id}` | `document` | today's document reply without `system` |
| `GET /modules` | `modules_view` | `list[RepoModulesOut]` |
| `POST /modules` body `{repo_id, name, path, kind}` | `add_module` | 201 `ModuleOut` |
| `PUT /modules/{id}` body `{name, kind: "service" \| "library" \| null}` | `update_module` | `ModuleOut` |
| `POST /modules/{id}/confirm` body `{name?: string}` | `confirm_module` | `ModuleOut` |
| `POST /modules/{id}/ignore`, `POST /modules/{id}/retire` | | 204 |
| `POST /modules/{id}/link` body `{to}` | `link_module` | `ModuleOut` |

  `ModuleViewOut = {module: ModuleOut, kind_why, tag: TagOut, systems: {id, name}[], acts: string[]}`; `ModuleOut` has `id, repo_id, name, key, path, kind, kind_source, state`. `MemberOut = {module: ModuleOut, repo: {id, name}, also_in: {id, name}[]}`.

- [ ] **Step 1: Write the failing tests**: one test for each new route with the service's fake or the test store that the file uses, each asserting the status and one field; and

```python
def test_the_old_repo_routes_under_a_system_are_gone(client):
    assert client.post(f"/systems/{system_id}/repos", json={...}).status_code == 404
```

- [ ] **Step 2: Run** `cd apps/meridian-api && uv run pytest tests/test_systems_api.py -q` → FAIL. **Step 3: Implement** the routes and schemas. **Step 4: Run** → pass.
- [ ] **Step 5: Regenerate** the web's API types the way the repo does it (`uv sync --all-packages --reinstall-package meridian-api`, then `python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json`, then the web's generate script in `package.json`).
- [ ] **Step 6: Commit.** `git commit -m "feat(api): routes for repos, modules and system members (MERIDIAN-219)"`

---

### Task 7: The web: view links and the Repos view

**Files:**
- Create: `apps/meridian-web/src/app/systems/Views.tsx`, `src/app/systems/repos/page.tsx`, `src/app/systems/repos/[repoId]/documents/[docId]/page.tsx`
- Move: `src/app/systems/[id]/RepoTable.tsx`, `CheckForm.tsx`, `ScanConfirm.tsx`, `Ask.tsx` → `src/app/systems/repos/` (`Ask.tsx` → `src/app/systems/Ask.tsx`, the other views use it); delete `src/app/systems/[id]/documents/`
- Modify: `src/app/globals.css`, `src/lib/systems.ts`, `src/lib/systems.test.ts`
- Test: `src/app/systems/Views.test.ts` (new, `renderToStaticMarkup`), `src/lib/systems.test.ts`

**Interfaces:**
- Produces: `Views({current, counts}: {current: "systems" | "modules" | "repos"; counts: {systems: number; modules: number; repos: number} | null})`: a `<ul className="views">` with three links (`/systems`, `/systems/modules`, `/systems/repos`), each "<Name> <count>" with the count in a `span.count`; the current link has `aria-current="page"`. Later tasks use it.
- CSS, copied from the mockup file's `<style>` block: `.views`, `.views a`, `.views a:hover`, `.views a[aria-current="page"]`, `.views .count`.
- The Repos page: head "Systems" with the Scan button as the one solid control and its reason; `Views`; the lead "Each repo is registered one time. Sextant scans it and finds its modules."; the scan confirmation, the status line and the repos table of today's system page (the table loses nothing; the repo's row links its documents at `/systems/repos/<repo id>/documents/<doc id>`); "Add a repo". The remove question: "Remove <name>?" with "Its modules and their documents are deleted too."
- The document page: today's page with the crumb "Systems / Repos / <repo name>".

- [ ] **Step 1: Write the failing tests.**

```ts
it("marks the current view and shows each count", () => {
  const html = renderToStaticMarkup(Views({ current: "modules", counts: { systems: 2, modules: 9, repos: 4 } }));
  expect(html).toContain('<a aria-current="page" href="/systems/modules">Modules <span class="count">9</span></a>');
  expect(html).toContain('<a href="/systems/repos">Repos <span class="count">4</span></a>');
});
it("shows no count while the counts load", () => {
  expect(renderToStaticMarkup(Views({ current: "systems", counts: null }))).not.toContain("count");
});
```

- [ ] **Step 2: Run** `pnpm --filter meridian-web test` → FAIL. **Step 3: Implement** `Views`, the CSS and the two pages (move the code of `systems/[id]/page.tsx` that reads, scans and edits repos; the calls go to `/repos…`). **Step 4: Run** `./scripts/check.sh web` → exit 0.
- [ ] **Step 5: Commit.** `git commit -m "feat(web): the Repos view of Systems (MERIDIAN-219)"`

---

### Task 8: The web: the Modules view

**Files:**
- Create: `apps/meridian-web/src/app/systems/modules/page.tsx`, `src/app/systems/modules/ModuleTable.tsx`, `src/app/systems/modules/ModuleTable.test.ts`
- Modify: `src/lib/systems.ts`, `src/lib/systems.test.ts`, `src/app/globals.css`

**Interfaces:**
- Consumes: `Views` (Task 7), `SystemForm` and `Ask` (existing), `GET /modules` and the module acts (Task 6).
- Produces: `ModuleTable({groups, busy, onAct})`: mockup 2. One table with the class `queue-waves` and the head Module, Kind, In systems, State and an empty column. Each repo is a `tr.wave` row: the repo name, then in the `span` its display URL and "scanned <d Mon, HH:MM> at `<7 characters>`" ("never scanned" when it has no scan). A module row: the name in the `th`, its key after it in `span.id` when the key is set and differs from the name, its path under it (muted, 0.8125rem); the kind as plain text with `kind_why` under it, and the `moved` tag "set by you" after the kind when `kind_source` is `person`; the system names; the tag with its reason under it; one `button.small` for each act, in the order of `acts`, with the module name in hidden text.
- Button texts: `edit` "Edit", `confirm` "Confirm", `ignore` "Not a module", `link` "Link", `retire` "Retire".
- The page: head "Systems" with the `you` tag "<n> modules wait on you" (n: modules with a `you` tag; no tag at 0); `Views`; the lead "A module is a part of one repo. It is a service when other deployed software can call it, and a library when not. The scan finds modules; you confirm them."; the table; "Add a module". Forms open in the page, one at a time (the portal's rule):
  - Confirm: `SystemForm` "Confirm <name>" with the field Name (the proposed name) and, when the module has a noted system, the line "It goes into <system name>."
  - Edit: Name, Kind (a select: service, library, and "as the scan says (<scan_kind>)" when the scan gave one).
  - Add a module: Repo (select), Name, Path ("The folder of the module in the repo. Leave it empty when the repo is the module."), Kind.
  - Link: `Ask` "Link <name> to a module that the scan found" with a select of the proposed modules of the same repo; off with "The last scan proposes no module in <repo>." when there is none.
  - Retire: `Ask` "Retire <name>?" with "It leaves every system. Its decisions stay readable."
  - Not a module: no question; the row goes.
- Empty: "No modules yet. Add a repo and scan it, or add a module by hand."

- [ ] **Step 1: Write the failing tests** in `ModuleTable.test.ts` (`renderToStaticMarkup`), one for each of: the repo header row with its scan line; a kind with `kind_why` and no `tag` class in the Kind cell; "set by you" as `tag moved`; a `not_found` row with the buttons "Link" and "Retire" in that order; the key hidden when it equals the name.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `./scripts/check.sh web` → exit 0.
- [ ] **Step 5: Commit.** `git commit -m "feat(web): the Modules view of Systems (MERIDIAN-219)"`

---

### Task 9: The web: the systems list and one system; the documents of the change

**Files:**
- Modify: `apps/meridian-web/src/app/systems/page.tsx`, `src/app/systems/[id]/page.tsx`, `src/lib/systems.ts`, `src/lib/systems.test.ts`, `src/app/page.tsx` (the Systems line), `apps/meridian-web/DESIGN.md`, `apps/meridian-web/.impeccable/surfaces/src-app-systems-page-tsx.md`, `PRODUCT.md`, `CHANGELOG.md`, the versions
- Create: `apps/meridian-web/src/app/systems/[id]/Members.tsx`, `Members.test.ts`

**Interfaces:**
- Consumes: `Views`, `SystemForm`, `Ask`, `GET /systems`, `GET /systems/{id}`, the member routes.
- The list (mockup 1): head "Systems" + "Add a system"; `Views`; the lead "A system is a list of modules that you choose."; each row: the name as the link, its tags, then one muted line from `metaLine(overview)`: "<n> modules in <m> repos: <names, comma>" (1 module: "1 module in 1 repo: <name>"; none: "No modules yet").
- One system (mockup 3): crumb "Systems"; head with the name and "Add modules" as the one solid control (off with the reason "Every confirmed module is in <name>." when `addable` is empty); the facts line (Issues, Edit, Delete); the form "Add modules to <name>" (a check box for each addable module with its repo name in `span.id`; the hint "Only confirmed modules that are not in <name>. A module can be in more than one system."; the act "Add <n> module(s)", off at 0); the section Modules: a table with Module (a link to `/systems/modules#module-<id>`, the key in `span.id`), Kind, Repo, Also in, and "Remove" (`button.small`, hidden text with the name). Remove asks in the page: "Remove <module> from <system>?" with no second line. Delete asks "Delete <name>?" with "Its modules stay in Systems."
- `page.tsx` (landing), the Systems line: "Each system is a list of modules. Sextant scans each repo and finds its modules."; the `nb` tag goes.
- `DESIGN.md`: the section "Systems" describes the three views, the view links as a component ("View links: a line of links under a page head; the current view has weight 600 and a 2px `ink` line"), and the module table; `PRODUCT.md`: the sentence on the Systems pages.
- Versions: core, API and web get a minor bump (the routes and the store change), the CLI a patch bump if its code changes; `uv.lock` by hand; `CHANGELOG.md` under Changed and Added.

- [ ] **Step 1: Write the failing tests**: `metaLine` for 0, 1 and 6 modules; `Members` renders the "Also in" names and the Remove button's hidden text.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `./scripts/check.sh web` → exit 0.
- [ ] **Step 5: Render check.** Start the API and the web against a `_test` database with two repos, one scan and one system; open `/systems`, `/systems/modules`, `/systems/repos`, `/systems/<id>` at 1280px and at 390px; compare each with its mockup; take a screenshot of each for the PR.
- [ ] **Step 6: Run the full gate.** `open -ga OrbStack; env -u MERIDIAN_TEST_DSN ./scripts/check.sh` → exit 0.
- [ ] **Step 7: Commit.** `git commit -m "feat(web): systems as lists of modules (MERIDIAN-219)"`

---

## Deviations from the design, for the owner

1. **A module added by hand takes the scanned module of the same path automatically.** The design says "the page proposes to link the two". The same path in the same repo is the same module, so a question adds a step and no information.
2. **`planned` is in MERIDIAN-229**, with the document declaration change. Mockup 1's second row and mockup 2's last group are not built here.
3. **Two rows can hold one repo URL after the migration**, if a URL was in two systems before. The service refuses a new duplicate. Merging two such rows (their scans, documents and development runs) is not built.
