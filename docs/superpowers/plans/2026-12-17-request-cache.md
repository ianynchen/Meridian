# A Local Cache for Each Page Request: Implementation Plan (MERIDIAN-128)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A page request never sends the same query twice, and its reads open no transaction.

**Architecture:** A `ContextVar` holds the cache of the present request (`application/request_cache.py`). One API middleware opens it for each `GET`. The read methods of `MeridianStore` have the decorator `@cached_read` and use an autocommit connection; each write empties the cache.

**Tech Stack:** Python 3.13, psycopg 3 and psycopg_pool, FastAPI/Starlette, pytest on a real Postgres, import-linter.

**Spec:** `docs/superpowers/specs/2026-12-17-request-cache-design.md` (approved by the owner on 2026-12-17).

Paths: `C` = `packages/meridian-core/src/meridian`, `T` = `packages/meridian-core/tests`, `A` = `apps/meridian-api`.

## Global Constraints

- No change of a route, a response, the portal or the database. No migration. No cache between requests.
- Only `GET` requests of the API have a cache. `POST`, `PUT`, `DELETE`, the agent runs, the poll of the development stage and the CLI have none.
- `application/request_cache.py` imports only the standard library, and has its place in the lowest row of the import contract "application order".
- No assertion of a present test changes.
- The tests count queries, never time.
- Gate: `./scripts/check.sh` with `MERIDIAN_TEST_DSN` unset. Never hide its exit code.
- Tests use only databases whose name ends in `_test`. Run no command that deletes files. Read nothing under `~/.config`. Never print a DSN.
- Commits: Conventional Commits, `(MERIDIAN-128)` in the subject, trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **The owner saves, and the page reads again:** the next `GET` shows the change (Task 2).
2. **An agent run that a `POST` starts lives longer than the request:** it never reads from a cache (Task 1: a closed cache; Task 2: a `POST` opens none).
3. **A read that fails** (no document, the database refuses): the error is not cached, and the connection goes back to the pool in its usual mode (Task 1).
4. **Two requests at the same time:** neither sees the cache of the other (Task 1).
5. **A caller that sorts or extends a returned list:** the next caller gets the original (Task 1).

---

### Task 1: The cache and the reads of the store

**Files:**
- Create: `C/application/request_cache.py`, `T/unit/test_request_cache.py`, `T/architecture/test_store_read_marks.py`, `T/integration/test_store_reads.py`
- Modify: `C/adapters/store/store.py` (`_tx`, the new `_read`, each read method), `packages/meridian-core/pyproject.toml` (the import contract)

**Interfaces — Produces:**

```python
# application/request_cache.py
class RequestCache:
    """The results of the reads of one request."""
    def get(self, key: Hashable) -> object: ...        # MISSING when absent or closed
    def put(self, key: Hashable, value: object) -> None: ...  # nothing when closed
    def clear(self) -> None: ...
    def close(self) -> None: ...                       # empties it; it stays empty

@contextmanager
def request_cache() -> Iterator[RequestCache]: ...     # opens `RequestCache()`, closes it at the end

def forget_reads() -> None: ...                        # empties the open cache, if there is one

def cached_read[**P, R](method: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]: ...

# MeridianStore
@asynccontextmanager
async def _read(self) -> AsyncIterator[Conn]: ...      # a pooled connection in autocommit mode
```

- [ ] **Step 1: Write the failing unit tests** `T/unit/test_request_cache.py`, with a small class that counts its calls:
  - with no open cache, two equal calls run the method twice;
  - in `request_cache()`, two equal calls run it once; another argument, another method or another object runs it again; a keyword call and a positional call of the same arguments may run twice, but give the same result;
  - an argument that is a list (`last_scans([id1, id2])`) works, and an equal list hits;
  - a `None` result is cached; an exception is not cached, and the next call runs the method;
  - a list result and a dict result are a new object on each call, also on the first: `first.append(x)` does not change the second;
  - `forget_reads()` empties it; with no open cache it does nothing;
  - two `asyncio` tasks, each with its own `request_cache()`, do not share; a task that was started inside the block and reads after its end runs the method.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/unit/test_request_cache.py -q`. Expected: FAIL, no module.
- [ ] **Step 3: Implement the module.** The key is the object's `id`, the method's `__qualname__` and the arguments, with a list as a tuple. A copy is `list(x)` or `dict(x)`; every other result is given as it is.
- [ ] **Step 4: Write the failing integration tests** `T/integration/test_store_reads.py` on `meridian_store`:
  - during a read, the connection is in autocommit mode: a spy on `psycopg.AsyncCursor.execute` records `cursor.connection.autocommit`, True for `get_document` and False for `create_document`;
  - after a read, and after a read that raises, a connection from `store.pool` has `autocommit` False and is idle;
  - in `request_cache()`: `latest_revision`, then `save_revision`, then `latest_revision` gives the new revision;
  - in `request_cache()`: a write that raises also empties the cache.
- [ ] **Step 5: Write the failing source test** `T/architecture/test_store_read_marks.py`. An AST walk over `MeridianStore`. For each public `async` method, its text is its source and the source of each private method and module function that it calls (recursive):
  - the text has a writing word (`INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `FOR UPDATE`, `FOR SHARE`) in a string → it uses `_tx`, and has no `@cached_read`;
  - no writing word → it uses `_read`, and has `@cached_read`;
  - the exceptions are `apply_migrations`, `aclose` and `lock_development`, each with its reason.

  Examples in the test: a class text with a read on `_tx`, a write on `_read`, a write through a helper, and a read with no decorator. Each is reported.
- [ ] **Step 6: Implement in the store.** `_tx` calls `forget_reads()` when it ends, also after an error. `_read` sets autocommit, gives the connection, and sets it back in a `finally`. Change each method that the source test names. A private helper that takes `conn` stays as it is.
- [ ] **Step 7: Run** the three test files, all core tests, mypy as in `scripts/check.sh`, `lint-imports`. Expected: pass.
- [ ] **Step 8: Commit** `perf: a request cache for the store's reads, and reads without a transaction (MERIDIAN-128)`

### Task 2: The API opens the cache, and the document list

**Files:**
- Modify: `A/src/meridian/adapters/api/app.py` (the middleware), `A/src/meridian/adapters/api/documents.py` (`list_documents`), `C/adapters/store/store.py` (`running_runs`), `C/application/ports.py` (the port of the store), `C/application/authoring/service.py` (`running_runs`), `A/tests/conftest.py`
- Create: `A/tests/test_request_cache_api.py`

**Interfaces:**
- Consumes: `request_cache`, `RequestCache`, `cached_read`.
- Produces: `MeridianStore.running_runs() -> list[RunRow]` and `AuthoringService.running_runs() -> list[RunRow]`: for each document, its newest run when that run's state is `running`.

- [ ] **Step 1: Write the failing tests** in `test_request_cache_api.py`:
  - a `GET` runs with an open cache, and a `POST` and a `PUT` with none (read the `ContextVar` in a spy on a store method);
  - `GET /documents/{id}`, then an operator save through the API, then `GET` again shows the new text;
  - the cache is closed after a `GET` that gives 404 and after one that raises (500);
  - the list: two documents, one with a working run → `running_run` as before; a document whose newest run is ended but with an older row `running` gives None, as today.
- [ ] **Step 2: The check of shared data** in `conftest.py`, an `autouse` fixture. It replaces `RequestCache` by a subclass: `put` also keeps `copy.deepcopy(value)`; `close` and `clear` compare each entry with its copy and note the method's name of each difference. The fixture fails at the end of the test: `a page changed the cached result of latest_revision`. One test of the check itself: a read result changed on purpose is noted.
- [ ] **Step 3: Run** the tests. Expected: the new ones FAIL.
- [ ] **Step 4: Implement.** The middleware opens the cache when `request.method == "GET"`. Put it outside the middleware `_unexpected`, so an error also closes the cache. `running_runs` is one query (`DISTINCT ON (document_id) … ORDER BY document_id, started_at DESC, id`, then the state).
- [ ] **Step 5: Run** all API tests, the store and authoring tests of core, mypy, `lint-imports`. When the check names a method, change the caller so that it makes its own copy; do not copy in the cache. Report each such place.
- [ ] **Step 6: Commit** `perf: each page request has a local cache, and the list one query for the runs (MERIDIAN-128)`

### Task 3: The proofs and the documents

**Files:**
- Create: `A/tests/test_page_queries.py`
- Modify: `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the versions of core and api (patch; then `uv lock`, and `openapi.json` with the generated types)
- Modify when a page fails the test: the function that sends the query again

- [ ] **Step 1: The recorder.** A context manager that replaces `psycopg.AsyncCursor.execute` and records the text and the values of each query on Meridian's schema. `BEGIN` and `COMMIT` do not go through it.
- [ ] **Step 2: No query twice.** One setup, made with the helpers of the present API tests: a TDD with low-level TDDs and plans, a ratified queue, made tickets, a development run with a finding, a system with a repo and a scanned document, and a settings file. The cases are a table: the path of the route → the URL. The test first compares the table's keys with each `GET` `APIRoute` of `make_app(deps)`; a missing or an extra one fails with its path. Then, for each case: the status is 200, and no query occurs twice. `/health` and `/settings` send none.
- [ ] **Step 3: Fixed growth.** With 2, 3 and 4 low-level TDDs of one TDD: the number of queries of `/documents/{tdd}`, `/documents/{low-level TDD}`, `/documents/{tdd}/components` and `/documents/{tdd}/queue`. For each page, the growth 2 → 3 equals the growth 3 → 4, and is at most 10. The same for a component that also has a plan. `GET /documents` with 2 and with 5 documents sends the same number of queries.
- [ ] **Step 4: Run.** When a page sends a query twice, find the two callers, correct it at its cause, and name it in the report. When the growth is above 10, report it (NEEDS_CONTEXT) with the queries.
- [ ] **Step 5: Prove that the tests can fail.** Take `@cached_read` off `latest_revision`: step 2 fails. Put the old list code back: the list part of step 3 fails. Undo both, and write the outputs in the report.
- [ ] **Step 6: The times, for the PR.** Measure each page of the spec's table before (`git stash` is not permitted: use a worktree of `origin/main` that the controller gives) and after, 30 requests each, on the same setup. Write them in the report, not in a test.
- [ ] **Step 7: The documents.** ARCHITECTURE: the module in the application order, the cache and its life, reads without a transaction, and the rule "a new read method has `@cached_read`". CHANGELOG under `[Unreleased]`.
- [ ] **Step 8: Run** all API tests, the architecture tests, ruff, mypy, `lint-imports`.
- [ ] **Step 9: Commit** `test: no page sends a query twice, and its queries grow by a fixed number (MERIDIAN-128)`

### After Task 3

The final review of the whole branch, one fix wave, the full gate, and the PR.
