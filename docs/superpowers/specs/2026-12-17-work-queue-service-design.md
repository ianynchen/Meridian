# The Work Queue as Its Own Service: Design (MERIDIAN-197)

Parent: MERIDIAN-194. Approved by the owner on 2026-12-17. The owner chose approach A (three
parts) on 2026-12-17.

## Problem

`AuthoringService` has about 150 methods in one file of 4,700 lines. The work queue is in it.

- The development stage gets the full class and uses 7 of its methods. The ticket service gets the
  full class and uses 5.
- So a change in document editing can affect them, and a reader cannot see what they need.
- The queue and the document rules share some reads. For example, the queue and the review of all
  plans both ask which components the last ratified TDD has.

## Goals

1. The work queue does not know `AuthoringService`.
2. Development and tickets state the methods that they need, and do not import `AuthoringService`.
3. A test fails when goal 1 or 2 is broken.
4. MERIDIAN-199 (the split of the rest) can use the shared reads again.

## Non-goals

- No change of behaviour, of a route, a response, a message, the portal or the database.
- No split of the store or of its port `DocumentStore`.
- The assistants keep `AuthoringService`. That is part of MERIDIAN-199.

## Design

```
DocumentReads (authoring/reads.py)      reads only
   ^                    ^
WorkQueueService     AuthoringService
(authoring/queue.py) (authoring/service.py)
```

### 1. `DocumentReads`: the shared reads

A class with the store and no writing method. These methods move to it with no change of their rules:

| Group | Methods |
|---|---|
| One document | `document_view`, `latest_ratification`, `ratified_revision`, `ratified_placement`, `stored_revision` |
| The documents of a TDD | `component_children`, `integration_plan_of`, `ratified_parts`, `queue_preview` |
| Helpers of the queue and of the document rules | the check "not a TDD", the components of the ratified TDD, the sources of a queue |

`queue_preview` is in this class and not in the queue service. It reads no stored queue: it tells the
status of each component now. The assistants use it to see if all plans are ratified, so they do not
need the queue service.

**`AuthoringService` inherits from `DocumentReads`.** The assistants, the API and the tests call these
reads on `AuthoringService` in many places. With inheritance, none of these calls changes. The other
way, a field (`service.reads.stored_revision(...)`), changes all of them and gives no more separation:
a class that needs only reads takes `DocumentReads` in both cases.

### 2. `WorkQueueService`: the queue

It takes a `DocumentReads`, the store and the declaration.

| Today on `AuthoringService` | New |
|---|---|
| `build_queue(tdd_id, actor)` | `build(tdd_id, actor)` |
| `queue_view(tdd_id)` | `view(tdd_id)` |
| `move_queue_entry(...)` | `move(...)` |
| `set_queue_tier(...)` | `set_tier(...)` |

`QueueView` and the private helpers of the queue move with it. The old methods go away: there is one
way to call the queue. The API gets the service as `AppDeps.queue`. `serve` makes it one time.

### 3. Small interfaces for development and tickets

- `development/ports.py` gets the `Protocol` **`DevelopmentDocuments`**: `document_view`,
  `stored_revision`, `latest_ratification`, `ancestors`, `thread`, `thread_messages`, `raise_items`.
  `raise_items` is the only write.
- `tickets/ports.py` gets the `Protocol` **`TicketDocuments`**: `document_view`, `stored_revision`,
  `ratified_revision`, `ratified_placement`. The ticket service also takes the `WorkQueueService`,
  because it reads the stored queue.

`serve` gives them the same `AuthoringService` object as today. mypy checks that it has the methods.

Example: today a developer who changes `save` must look in development for a use of it. After this
change, the list of seven methods in `DevelopmentDocuments` is the answer.

## Proof

1. **The present tests pass.** Only the calls of the four queue methods and the construction of the
   services change in them. No assertion changes.
2. **The import rules.** Two contracts of import-linter: `authoring/queue.py` and `authoring/reads.py`
   do not import `authoring/service.py`; no module of `development` or `tickets` imports
   `authoring/service.py`. A test of the source also refuses the name `AuthoringService` in these
   modules, because the package `authoring` exports it.
3. **`DocumentReads` only reads.** A test of the source: the store methods that it calls all have
   `@cached_read` (the mark of a read, MERIDIAN-128).
4. **The queue works alone.** The tests of the queue service make it from `DocumentReads` and the
   store, with no `AuthoringService` for the queue.
5. **No more queries.** The query tests of MERIDIAN-128 pass with no change of a limit.

## Documents

ARCHITECTURE (the parts of `authoring`, the interfaces) and the CHANGELOG. Patch versions of core, CLI and
API.

## What this shows for MERIDIAN-199

The reads that more than one part needs have a home. The next parts of `AuthoringService` (for example
the suggestions or the research) can each take `DocumentReads` in the same way.
