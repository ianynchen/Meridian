# The Work Queue as Its Own Service: Implementation Plan (MERIDIAN-197)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The work queue is a service that does not know `AuthoringService`, and development and tickets state the methods that they need.

**Architecture:** `DocumentReads` holds the shared reads. `AuthoringService` inherits from it, and `WorkQueueService` takes one. Development and tickets take a `Protocol`. Code moves; its rules do not change.

**Tech Stack:** Python 3.13, FastAPI, pytest on a real Postgres, import-linter, mypy.

**Spec:** `docs/superpowers/specs/2026-12-17-work-queue-service-design.md` (approved by the owner on 2026-12-17).

Paths: `C` = `packages/meridian-core/src/meridian/application`, `T` = `packages/meridian-core/tests`, `A` = `apps/meridian-api`.

## Global Constraints

- No change of behaviour, of a route, a response, a message, the portal or the database.
- Code moves as it is: the same body, order of reads and errors. Only names of calls, imports and docstrings change.
- No assertion of a present test changes. Only the calls of the four queue methods and the construction of services change in tests.
- The old methods `build_queue`, `queue_view`, `move_queue_entry` and `set_queue_tier` go away; no alias stays.
- The assistants keep `AuthoringService`.
- Gate: `./scripts/check.sh` with `MERIDIAN_TEST_DSN` unset. Never hide its exit code.
- Tests use only databases whose name ends in `_test`. Run no command that deletes files. Read nothing under `~/.config`. Never print a DSN.
- Commits: Conventional Commits, `(MERIDIAN-197)` in the subject, trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **The owner opens the queue after a plan went back to draft:** the same notices and the same order as before (the present queue tests, Task 2).
2. **A second person rebuilds the queue between a read and a move:** "The queue was rebuilt. Reload the page." (present test, Task 2).
3. **An agent calls the build:** refused with the same text (present test, Task 2).
4. **An integration plan is checked:** it still reads `ratified_parts` (present tests, Task 1).
5. **A queue page request:** no query is sent twice and the count does not grow: one store object goes to `AuthoringService` and `WorkQueueService` (Task 2, the query tests of MERIDIAN-128).

---

### Task 1: `DocumentReads`

**Files:**
- Create: `C/authoring/reads.py`, `T/architecture/test_document_reads.py`
- Modify: `C/authoring/service.py`, `C/authoring/__init__.py`

**Interfaces — Produces** (in `reads.py`):

```python
@dataclass(frozen=True)
class DocumentView: ...          # moved from service.py

class DocumentReads:
    """The reads of documents that more than one service needs. It writes nothing."""
    def __init__(self, store: DocumentStore) -> None: ...

    async def document_view(self, document_id: UUID) -> DocumentView
    async def latest_ratification(self, document_id: UUID) -> RatificationRow | None
    async def ratified_revision(self, document_id: UUID) -> RevisionRow | None
    async def ratified_placement(self, tdd_id: UUID) -> Placement
    async def stored_revision(self, revision_id: UUID) -> StoredContent
    async def component_children(self, tdd_id: UUID) -> list[DocumentRow]
    async def integration_plan_of(self, tdd_id: UUID) -> DocumentRow | None
    async def ratified_parts(self, tdd_id: UUID) -> tuple[list[ComponentDocs], dict[str, str]]
    async def queue_preview(self, tdd_id: UUID) -> tuple[Mapping[str, Status], Mapping[str, str]]
    # for the services of this package:
    async def tdd(self, tdd_id: UUID) -> DocumentRow                      # was _tdd; "not a TDD"
    async def queue_sources(self, tdd_id: UUID) -> QueueSources           # was _queue_sources
    async def sourced_parts(self, sources: QueueSources) -> list[ComponentDocs]  # was _sourced_parts
    async def ratified_content(self, ratification: RatificationRow | None) -> StoredContent | None  # was _ratified
    async def _tdd_components(self, tdd_id: UUID) -> tuple[RatificationRow | None, dict[str, str]]
    async def _document(self, document_id: UUID) -> DocumentRow

class AuthoringService(DocumentReads): ...   # service.py; __init__(store, declaration) as today
```

`QueueSources` (was `_QueueSources`) and `_component_names` move to `reads.py` too.

- [ ] **Step 1: Write the failing source test** `test_document_reads.py`, an AST check like `test_store_read_marks.py`:
  - each `self._store.<name>` in `DocumentReads` is a method of `MeridianStore` with `@cached_read`; a report names the method of `DocumentReads` and the store method;
  - the class uses no other attribute of `self` that is not its own method or `_store`;
  - an example class text with `self._store.save_revision(...)` is reported;
  - the list of the calls that it finds in the real class is not empty.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/architecture/test_document_reads.py -q`. Expected: FAIL, no file `reads.py`.
- [ ] **Step 3: Move the code.** `AuthoringService.__init__` calls `super().__init__(store)`. The package `authoring` exports `DocumentReads`; `DocumentView` stays exported. Correct the docstrings that name `_queue_sources` or `_ratified`.
- [ ] **Step 4: Run** the architecture tests, all core tests, the API tests, mypy as in `scripts/check.sh`, `lint-imports`. Expected: pass with no change of a present test.
- [ ] **Step 5: Commit** `refactor: the shared document reads are one class (MERIDIAN-197)`

### Task 2: `WorkQueueService`

**Files:**
- Create: `C/authoring/queue.py`
- Modify: `C/authoring/service.py`, `C/authoring/__init__.py`, `C/identity.py`, `C/tickets/service.py`, `A/src/meridian/adapters/api/documents.py`, `A/src/meridian/adapters/api/openapi_dump.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`, `packages/meridian-core/pyproject.toml` (a contract)
- Modify (calls and construction only): `T/integration/test_work_queue_service.py`, `test_integration_plan_queue.py`, `test_integration_plan_start.py`, `test_ticket_service.py`, `test_made_up_system.py`, `test_development_service.py`, `test_development_prfix.py`, `T/live/test_tickets_live.py`, `T/integration/conftest.py`, and the API tests that make `AppDeps` or `TicketService`

**Interfaces:**
- Consumes: `DocumentReads` and `QueueSources` of Task 1.
- Produces:

```python
# authoring/queue.py
@dataclass(frozen=True)
class QueueView: ...             # moved from service.py

class WorkQueueService:
    """The work queue of a TDD: build it, read it, and change it by hand."""
    def __init__(self, reads: DocumentReads, store: DocumentStore, declaration: Declaration) -> None
    async def build(self, tdd_id: UUID, actor: Actor) -> QueueView
    async def view(self, tdd_id: UUID) -> QueueView | None
    async def move(self, tdd_id: UUID, plan_id: UUID, work_order: str, direction: str) -> QueueView
    async def set_tier(self, tdd_id: UUID, plan_id: UUID, work_order: str, tier: str) -> QueueView

# identity.py
def require_human(actor: Actor, act: str) -> None       # was _require_human in service.py

# TicketService.__init__(store, documents, queue: WorkQueueService, systems, ...)  the rest as today
# AppDeps: the new required field `queue: WorkQueueService` after `portal_origin`
```

- [ ] **Step 1: Write the failing test.** In `test_work_queue_service.py`, the fixture `queue` makes `WorkQueueService(DocumentReads(meridian_store), meridian_store, load_declaration())`. Change the calls in this file. Run it. Expected: FAIL, no `WorkQueueService`.
- [ ] **Step 2: Add the contract** to `pyproject.toml`: type `forbidden`, source modules `meridian.application.authoring.queue` and `meridian.application.authoring.reads`, forbidden module `meridian.application.authoring.service`. Prove that it fails with a temporary import, and undo it.
- [ ] **Step 3: Move the code** of the four methods and of `_stored_entry`, `_save_entries`, `_queue_view`, `_queue_entry`, `_queue_entry_row`. The service calls the shared reads on `self._reads`.
- [ ] **Step 4: Change the callers.** The API calls `deps.queue`. `serve` makes one `WorkQueueService(DocumentReads(store), store, declaration)` and gives it to `AppDeps` and to the ticket service. The core test fixtures get one shared fixture `queue`.
- [ ] **Step 5: Run** `rtk bypass grep -rnE "build_queue|queue_view|move_queue_entry|set_queue_tier" packages apps docs/ARCHITECTURE.md --include='*.py' --include='*.md'`. Expected: only the function `docmodel.queue.build_queue` and its uses.
- [ ] **Step 6: Run** all core, API and CLI tests, mypy, `lint-imports`. Compare `git diff` of the tests: no `assert` line has another expected value.
- [ ] **Step 7: Commit** `refactor: the work queue is its own service (MERIDIAN-197)`

### Task 3: The small interfaces and the documents

**Files:**
- Modify: `C/development/ports.py`, `C/development/{service,coding,prstep,loop,prfix,prreview}.py`, `C/tickets/ports.py`, `C/tickets/service.py`, `packages/meridian-core/pyproject.toml`
- Create: `T/architecture/test_document_interfaces.py`
- Modify: `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the patch versions of core, API and CLI (then `uv lock`, `openapi.json` and the generated types)

**Interfaces — Produces:**

```python
# development/ports.py
class DevelopmentDocuments(Protocol):
    """What the development stage needs of the documents. Only `raise_items` writes."""
    # document_view, stored_revision, latest_ratification, ancestors, thread, thread_messages, raise_items

# tickets/ports.py
class TicketDocuments(Protocol):
    """What the ticket service reads of the documents."""
    # document_view, stored_revision, ratified_revision, ratified_placement
```

The signatures are those of `DocumentReads` and `AuthoringService` today. The parameter `authoring` and the field `_authoring` become `documents` and `_documents`.

- [ ] **Step 1: Write the failing test** `test_document_interfaces.py`: an AST check that no module of `development` or `tickets` has the name `AuthoringService` in an import, an annotation or an attribute; that each `self._documents.<name>` in a package is a method of its `Protocol`, and that the `Protocol` has no method that the package does not call. Example texts prove that each rule reports.
- [ ] **Step 2: Run it.** Expected: FAIL with the six modules of development and the ticket service.
- [ ] **Step 3: Implement.** Add the second contract: source modules `meridian.application.development` and `meridian.application.tickets`, forbidden module `meridian.application.authoring.service`, `allow_indirect_imports = true`, because the package `authoring` imports it.
- [ ] **Step 4: The documents.** ARCHITECTURE: the three parts of `authoring`, the two interfaces, and where a new shared read goes. CHANGELOG under `[Unreleased]`. Versions.
- [ ] **Step 5: Run** all core, API and CLI tests, the web type check, ruff, mypy, `lint-imports`.
- [ ] **Step 6: Commit** `refactor: development and tickets state what they need of the documents (MERIDIAN-197)`

### After Task 3

The final review of the whole branch, one fix wave, the full gate, and the PR.
