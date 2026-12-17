# Shared Content Functions, More Reads, and the Research Service: Implementation Plan (MERIDIAN-212)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The research is a service in its own module that does not import `authoring/service.py`;
the content rules and the reads that it shares with the core have their own homes.

**Architecture:** `authoring/content.py` gets the content rules that need only the declaration, as
functions. `DocumentReads` gets the reads of one document's parents and of a TDD's documents.
`authoring/research.py` gets `ResearchService(reads, store, declaration)`. The core makes it and
gives it as the field `service.research`. This is a move of code: no rule changes.

**Tech Stack:** Python 3.13, pytest (async), psycopg store, import-linter, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-17-authoring-split-design.md`, "Part 1", "How a caller
gets a service" and "Proof" 1, 2, 3, 7.

## Global Constraints

- No change of behaviour, of a route, a response, a message, a prompt text or the database.
- A move of code: the body of a moved method changes only where it must (`self._declaration`
  becomes the parameter `declaration`; `self._document` becomes `self._reads.document`). No rule,
  no text of an error and no order of store calls changes.
- The constructor `AuthoringService(store, declaration)` does not change.
- The old methods go away: there is one way to call. No alias and no forwarding method stays on
  `AuthoringService`.
- `content.py`, `research.py` and `reads.py` do not import `authoring/service.py`.
- In tests only calls, constructions and patch targets change. No assertion changes.
- The default test run skips `tests/live` and `evals`: search them too, and check that they still
  import and collect (`pytest --collect-only`).
- The query tests of MERIDIAN-128 pass with no change of a limit.
- `mypy --strict` on `src`, `ruff check` and `lint-imports` are clean. Do not run `ruff format .`
  at the repository root.
- Versions and the CHANGELOG: the controller sets them before the PR. Do not change them.

## Review Focus

1. A test or a module that reaches a moved private name (`service._new_revision`,
   `service._ancestors`, a patch of `meridian.application.authoring.service.renormalized` or
   `.load_declaration`): it must follow the code to its new module. A patch that stays on the old
   module passes with no effect. Each task searches for these and its report lists them.
2. The first draft with a skipped research (`submit_draft` with `research_skip`): it must carry
   the same `skipped` claims. The present tests of the research skip cover it.
3. A subclass or a fake of `AuthoringService` in tests that overrides a moved method: the override
   has no effect after the move. Search for `class .*\(AuthoringService\)` in tests.
4. `DocumentReads` must still only read: the source test `tests/architecture/test_document_reads.py`
   passes with the new methods.
5. `DevelopmentDocuments` (`development/ports.py`) names `ancestors`: the name and the signature
   stay.

---

### Task 1: `content.py`, the content rules as functions

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/content.py`
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`
- Modify: `packages/meridian-core/pyproject.toml` (the contract "queue and reads are free of
  AuthoringService" gets `meridian.application.authoring.content`)
- Create: `packages/meridian-core/tests/unit/test_authoring_content.py`
- Modify: the tests that reach a moved name (for example
  `tests/integration/test_low_level_start.py:235`, `tests/integration/test_store_ratify.py`)

**Interfaces:**
- Produces, in `content.py` (public names; the first parameter is the declaration where the method
  used `self._declaration`; the other parameters and the result are those of the method today):

  | Today | New |
  |---|---|
  | `AuthoringService._new_revision` | `new_revision(declaration, ...)` |
  | `AuthoringService._current` | `current(declaration, ...)` |
  | `AuthoringService._checks` | `checks(declaration, ...)` |
  | `AuthoringService._new_failures` | `new_failures(declaration, ...)` |
  | `AuthoringService._item_threads` | `item_threads(declaration, ...)` |
  | `AuthoringService._amendment` | `amendment(declaration, ...)` |
  | `_item_ids` (module function) | `item_ids(ancestors)` |
  | `_require_plain` (module function) | `require_plain(text, what)` |

  A method that does not use the declaration gets no `declaration` parameter. A module function of
  `service.py` that only these functions use moves with them and stays private in `content.py`; one
  that the core also uses moves and becomes public.

- [ ] **Step 1: Write the failing test** `tests/unit/test_authoring_content.py`:
  `test_the_content_rules_need_only_a_declaration` calls `checks(load_declaration(), ...)` and
  `new_revision(load_declaration(), ...)` for a small PRD content with no store and no service, and
  asserts the type of the result (`list` of findings; a revision row with the given document id).
  `test_content_does_not_import_the_service` reads the source of `content.py` with `ast` and finds
  no import of `meridian.application.authoring.service`.
- [ ] **Step 2: Run it.** Expected: FAIL (no module `content`).
- [ ] **Step 3: Move the eight functions.** Change each call in `service.py`
  (`self._checks(...)` becomes `checks(self._declaration, ...)`). Remove the old methods.
- [ ] **Step 4: Change the tests that reach a moved name**, with the patch targets (Review Focus 1).
  For each patch of a name in `authoring.service`, find where the patched name is called after the
  move, and patch that module.
- [ ] **Step 5: Run the checks** in the foreground, one pytest process at a time: the new unit test;
  `mypy`, `ruff check`, `lint-imports` (8 or more contracts kept, 0 broken); `tests/unit`,
  `tests/architecture`; the integration files that name `ratify`, `suggest`, `amend`, `save`,
  `check_levels` or `low_level` in their file name; then the rest of `tests/integration` in groups.
- [ ] **Step 6: Commit:** `refactor: the content rules of authoring are functions (MERIDIAN-212)`.

### Task 2: The reads of parents and of a TDD's documents move to `DocumentReads`

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/reads.py`
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`,
  `authoring/queue.py` (its uses of `_document`)
- Modify: `packages/meridian-core/tests/architecture/test_document_reads.py` (only if it lists the
  methods by name)
- Modify: the tests that reach a moved name (for example `tests/integration/test_plan_start.py:110`)

**Interfaces:**
- Consumes: nothing of Task 1.
- Produces, on `DocumentReads`:

  | Today | New (on `DocumentReads`) |
  |---|---|
  | `DocumentReads._document(document_id)` | `document(document_id)` |
  | `AuthoringService.ancestors(document_id)` | `ancestors(document_id)` (same name) |
  | `AuthoringService._ancestors(doc)` | `ancestors_of(doc)` |
  | `AuthoringService._parent(doc)` | `parent_of(doc)` |
  | `AuthoringService._parent_ratification(doc)` | `parent_ratification(doc)` |
  | `AuthoringService._tdd_documents(tdd_id)` | `tdd_documents(tdd_id)` |
  | `AuthoringService._tdd_latest(tdd_id)` | `tdd_latest(tdd_id)` |

  `AuthoringService` inherits them, so `service.ancestors(...)` of every present caller works with
  no change.

- [ ] **Step 1: Write the failing test** in `tests/integration/test_document_reads_parents.py`:
  with `reads = DocumentReads(meridian_store)` and no `AuthoringService` for the read, for an FRD
  under a ratified PRD (build the documents with the present helpers), assert that
  `await reads.ancestors(frd_id)` equals `await service.ancestors(frd_id)` and has the PRD's type
  as a key, and that `(await reads.document(frd_id)).id == frd_id`. A second test:
  `reads.tdd_documents(tdd_id)` gives the TDD first.
- [ ] **Step 2: Run it.** Expected: FAIL (`DocumentReads` has no `ancestors`).
- [ ] **Step 3: Move the methods, rename `_document` to `document`** at each use in `reads.py`,
  `queue.py` and `service.py`. Remove the old methods.
- [ ] **Step 4: Change the tests that reach a moved name** (search for `_ancestors`, `_document(`,
  `_parent`, `_tdd_documents`, `_tdd_latest` in tests, live tests and evals).
- [ ] **Step 5: Run the checks** as in Task 1, Step 5, with `tests/architecture` first (the source
  test of the reads) and the query tests of MERIDIAN-128.
- [ ] **Step 6: Commit:** `refactor: the reads of parents and of a TDD's documents are in DocumentReads (MERIDIAN-212)`.

### Task 3: `ResearchService`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/authoring/research.py`
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`,
  `authoring/__init__.py` (the same exported names, now from `research.py`; add `ResearchService`)
- Modify: `packages/meridian-core/pyproject.toml` (the same contract gets
  `meridian.application.authoring.research`)
- Modify: the callers: `assistants/research_run.py`, `assistants/research_check.py`,
  `assistants/runner.py`, `apps/meridian-api/src/meridian/adapters/api/documents.py`, and any other
  that a search finds
- Create: `packages/meridian-core/tests/integration/test_research_service.py`
- Modify: the tests that call a research method (about 35 calls), for example
  `tests/integration/test_research_runner.py:510` (a patch of `service.store_research`)
- Modify: `docs/ARCHITECTURE.md` (the modules of `authoring`: `content`, `reads`, `research`)

**Interfaces:**
- Consumes: `new_revision`, `item_ids`, `require_plain` of Task 1; `document`, `ancestors_of` of
  Task 2.
- Produces:

  ```python
  # authoring/research.py
  class ResearchService:
      """The research of a document: its base, its claims, and the skip of it."""
      def __init__(
          self, reads: DocumentReads, store: DocumentStore, declaration: Declaration
      ) -> None: ...
      # with the signatures of today:
      # research_base, store_research, skip_research, skip_by_rule, creation_skip,
      # skip_reasons, research_check, check_skip

  def skipped_claims(
      declaration: Declaration,
      doc: DocumentRow,
      content: StoredContent,
      reason: str | Mapping[str, str],
      actor: Actor,
      known: frozenset[str],          # item_ids(ancestors), read by the caller
      used: <the result type of store.used_item_ids>,   # read by the caller
      by_owner: Collection[str] = (),
  ) -> tuple[StoredContent, list[str]]: ...
  ```

  `skipped_claims` is `_skipped` of today with its two reads (the ancestors' item ids, the used
  item ids) as parameters, so it reads no database. If `_skipped` reads something else, that read
  becomes a parameter in the same way.
  `ResearchCheck`, `RESEARCH_SECTION`, `research_refusal` and `only_research` move to `research.py`.
  `AuthoringService.__init__` makes `self.research = ResearchService(self, store, declaration)`
  (`self` is a `DocumentReads`). `submit_draft` calls `skipped_claims` after it reads the two
  values. The private helpers `_skip` and `_check_reason` move with the service.

- [ ] **Step 1: Write the failing test** `tests/integration/test_research_service.py`:
  `test_the_research_service_works_with_no_authoring_service`: make a PRD with the present helper,
  then `research = ResearchService(DocumentReads(meridian_store), meridian_store, load_declaration())`,
  call `await research.skip_research(prd_id, "not needed now", operator())`, and assert that the
  latest revision has one `skipped` claim for each research subject, each with the text
  `Skipped by the owner: not needed now`. `test_research_does_not_import_the_service`: as in Task 1
  for `research.py`. `test_the_core_has_no_research_method`: none of the eight names is an
  attribute of `AuthoringService`.
- [ ] **Step 2: Run it.** Expected: FAIL (no module `research`).
- [ ] **Step 3: Move the code; change the callers** in `src` (`service.skip_research(...)` becomes
  `service.research.skip_research(...)`). `_ResearchRuns` and `_ResearchChecks` keep their `service`
  parameter if they also use other methods of it; where a class uses only research methods, it
  takes `ResearchService` and the runner gives it `service.research`.
- [ ] **Step 4: Change the tests, live tests and evals** that call a research method or patch one.
- [ ] **Step 5: Run the checks** in the foreground, one pytest process at a time: the new test;
  `mypy` on core, CLI and API; `ruff check`; `lint-imports`; `pytest --collect-only` on `tests/live`
  and `evals`; the core suite in parts (unit, architecture, integration in groups), the API suite
  and the CLI suite.
- [ ] **Step 6: Commit:** `refactor: the research is its own service (MERIDIAN-212)`.
