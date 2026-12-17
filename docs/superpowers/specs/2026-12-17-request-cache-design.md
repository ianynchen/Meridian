# A local cache for each page request (MERIDIAN-128)

Parent: MERIDIAN-194. Approved by the owner on 2026-12-17.

The owner decided on 2026-12-17 (option A): `MeridianStore`, the Python class that reads and writes
the database, gets a local cache with a short life: one page request.

## Why

Measured on a test TDD with 3 components (small documents, local Postgres):

| Page | Queries | Different queries | Time | With this design |
|---|---|---|---|---|
| Plan | 127 | 41 | 48 ms | 8 ms |
| TDD | 79 | 30 | 30 ms | 6 ms |
| Components | 83 | 35 | 31 ms | 7 ms |
| Document list | 9 | 9 | 3.6 ms | 1.7 ms |

The last column is from a trial of sections 1 and 2. There are three causes:

1. Different functions of one page read the same document again.
2. Each read is its own transaction: a `BEGIN` and a `COMMIT` go with each query.
3. The document list sends one more query for each document (an N+1 query), to see if a run works.

## Goals

1. A page request never sends the same query to Meridian's tables twice.
2. Each added component adds a small, fixed number of queries. Each added document adds none to the
   document list.
3. A test fails when goal 1 or 2 is broken, also for a page that is added later.

## Non-goals

- No cache between requests. Each request reads fresh data.
- No change of a route, a response, the portal or the database.
- No batch query for all components of a page. After this change a component without a plan adds
  about 6 queries to the components page.
- The calculation of the needs between components: about 0.1 ms, so it stays.

## Design

### 1. The cache

A new small module, `application/request_cache.py`, holds the cache of the present request in a
`ContextVar`, so two requests at the same time never share one. It has:

- `request_cache()`: a context manager. It starts an empty cache, and empties and closes it at the
  end.
- `@cached_read`: the decorator for the read methods of `MeridianStore`. With an open cache, the key
  is the method and its arguments. With none, the method reads the database as today.

The API opens the cache for each `GET` request, in one middleware. Other requests (`POST`, `PUT`,
`DELETE`), the agent runs, the poll of the development stage and the CLI have no cache.

| Question | Answer |
|---|---|
| How long does an entry live? | Until the request ends. There is no timer. |
| What if the request writes? | Each write empties the cache. Today no `GET` route writes to these tables. |
| What if a `GET` starts a background task? | The cache is closed when the request ends, so the task reads the database. |
| What if two functions read the same thing at the same time? | Both can query. The result is correct. No page does this today. |

The same read gives the same result in one request, also when an agent saves during the request. Today
the parts of one page can show two versions.

### 2. Reads without a transaction

`@cached_read` methods use a new `_read()` in place of `_tx()`: a connection from the same pool in
autocommit mode. Postgres' default isolation level already gives each query its own view of the
data, so a method with two queries sees the same as today. Writes keep `_tx()`.

A read method with a row lock stays on `_tx()` and is not cached.

### 3. The document list

A new store method, `running_runs()`, gives the working run of each document that has one, in one
query. The list uses it. The response stays the same.

## The risk: shared data

Two functions of a page now get the same Python object. If one changes it, the other sees the change.
The rows are frozen dataclasses, but the content in them is a dictionary, which code can change.

- A method that returns a list gives a new list each time.
- A check in the API tests keeps a copy of each cached result and compares them at the end of each
  request. It fails with the name of the method when some code changed a result. All API tests run
  with this check.

## Proof

1. **No query twice.** A test calls every `GET` route of the API on a TDD with low-level TDDs, plans,
   a queue, tickets and a development run. It records each query with its values and fails when one
   occurs twice in a request. The test takes the list of routes from the application, so a new `GET`
   route with no case in the test fails it.
2. **Fixed growth.** The test measures the pages with 2, 3 and 4 components. The growth from 2 to 3 and
   from 3 to 4 must be equal, and at most 10 queries. A second document must add no query to the list.
   *Found in the build:* this is true with no plan and with a draft plan. With ratified plans or an
   integration plan, the components page and the integration plan page grow by 11 to 17 (MERIDIAN-211).
3. **Each read method is marked.** A test of the source: each public method of the store that only
   reads has `@cached_read`, and each method that writes does not have it.
4. **The responses do not change.** The present API tests pass with no change of an assertion.
5. **Fresh data.** A test reads a page, saves the document, reads the page again and sees the change. A
   second test writes during an open cache and reads the new value.

The tests count queries. They do not measure time, because time changes with the machine. The PR gives
the times before and after.

## Limits

- Binnacle reads its own tables through its own code. The cache does not cover it.
- The development page also asks the ticket system for the status of tickets. That has its own cache
  already.

## Documents

ARCHITECTURE (the API's reads, and the module in the package order) and the CHANGELOG. Patch version
bump for core and api.
