# One dependency order for the application packages (MERIDIAN-195)

Parent: MERIDIAN-194. Source: the architecture review of 2026-12-16. Approved by the owner on
2026-12-16, with one addition: code must test loose coupling and high cohesion where it can (§5).

## Why

`adapters → application → domain` is checked by import-linter. Inside `meridian.application`
nothing checks the order of the packages, and two pairs import each other:

| Pair | The import that goes the wrong way |
|---|---|
| `docmodel` ↔ `assistants` | `docmodel/checks.py` imports `evidence_in` from `assistants/sources.py` |
| `systems` ↔ `tickets` | `systems/service.py` imports `TrackerSettings` and `parse_issues_link` from `tickets/model.py` |

Example of the cost: the document checks are plain rules on text, but to load them Python also
loads the module that runs Git for the agents.

Six private names are also imported from another package or layer. A person who changes `_kill` in
`systems/git.py` cannot know from its name that the sandbox of the development stage uses it.

## Goals

1. The packages of `meridian.application` have one order, and the gate fails on an import against it.
2. A new package in `meridian.application` fails the gate until it has a place in the order.
3. No module imports a private name from another package or layer, and a test checks this.
4. A file, class or function that is too large cannot grow, and a new one cannot appear without a
   decision that the reviewer sees.

## Non-goals

- No change of behaviour, API, database or prompt.
- Private names that modules of one package share, such as `sessions._Sessions` in `assistants`.
  The `runner chain` contract already holds their order.
- One Git runner in place of two (MERIDIAN-47). The two differ on purpose in some points: the one in
  `sources.py` sets `core.fsmonitor=false` and accepts exit code 1 of `git grep`.
- The other steps of MERIDIAN-194.

## Design

### 1. The two moves

- **`application/docmodel/evidence.py` (new)** gets the text form of an evidence cite from
  `assistants/sources.py`: `Evidence`, `parse_cite`, `parse_evidence`, `without_markers`,
  `evidence_in`, and the patterns that only they use. A cite is a part of the document's content, so
  its form belongs to the document model. `sources.py` keeps what reads Git: `SourceReads`,
  `check_evidence`, `remote_commit`, `normalize_remote`.
- **`application/trackers.py` (new)** is `tickets/model.py`, moved as it is (`TrackerSettings`,
  `IssuesTarget`, `parse_issues_link`). It describes the `[[trackers]]` settings and the issues link
  of a system or repo. Systems, tickets, the development stage and the adapters all use it.

Each importer, tests included, uses the new place. The old places keep no alias.

### 2. The names that become public

| Today | New name | Used by |
|---|---|---|
| `systems.git._git` | `run_git` | `development/workspace.py` |
| `systems.git._kill` | `kill_group` | `development/sandbox.py` |
| `authoring.service._anchor` | `item_anchor` | `assistants/review.py` |
| `authoring.service._op_anchor` | `op_anchor` | `assistants/revise.py` |
| `authoring.service._CONTROL` | `CONTROL_CHARS` | `assistants/passes.py` |
| `domain.authoring.model._normalize_value` | `normalize_value` | `assistants/landed.py` |

### 3. The order

A new import-linter contract, `application order`, in `packages/meridian-core/pyproject.toml`. A
package may import only from the rows below it. Packages in one row do not import each other.

```
development
tickets | assistants
authoring | systems
sweep
ingestion
docmodel | decision_lint
ports | identity | strict_yaml | trackers
```

The contract is `exhaustive`, which gives goal 2.

I ran this contract on `main` (`7ee1858e`), without `trackers`. It reported exactly the two imports
of the first table and no other.

### 4. The test for private names

`tests/architecture/test_private_names.py` reads the imports of `packages/*/src` and `apps/*/src`
with `ast`, as `test_chains_in_coordinator.py` does. It reports an import of a name with a leading
underscore from another package of `meridian.application`, or from another layer. It has one sample
that it must report and one that it must not.

### 5. The test for cohesion

Code cannot measure if a class has one responsibility. It can measure size, which is the sign that
the review used. `tests/architecture/test_size_limits.py` reads `packages/*/src` and `apps/*/src`
with `ast` (not the migrations) and holds these limits:

| What | Limit | Over it today |
|---|---|---|
| Lines of a file | 800 | 13 of 127 |
| Public methods of a class or port | 20 | 5 of 434 |
| Lines of a function, its inner functions included | 100 | 27 of 2,119 |

The limits are above almost all of today's code, so they stop only the real outliers. Each one that
is over its limit today is in a table in the test, with a ceiling: its present size, and for a file
the next multiple of 50, so that a small fix does not fail. The test fails when:

- something that is not in the table goes over a limit;
- something in the table goes over its ceiling;
- something in the table is gone or is back under the limit: its line must go.

A PR that must raise a ceiling changes the table, so the reviewer sees it and asks why. Each later
ticket of MERIDIAN-194 removes its lines from the table. That is how a split proves its result.

Not used: a computed cohesion score (LCOM). It groups methods by the attributes they share. All
methods of a service share `_store`, so `AuthoringService` would get a good score.

### 6. The checks of the later tickets

Each split adds the rule that keeps it, in its own PR:

| Ticket | The rule in code |
|---|---|
| 196 store | The four store modules do not import each other; each class satisfies its port |
| 197 queue | `development` and `tickets` do not import `authoring.service`, only the small interface |
| 198 API | The view code does not import `fastapi`; the routers do not import each other |
| 112 page | A size limit for the web code (Biome has a rule for long functions; check it there) |

### 7. Documents

- `docs/ARCHITECTURE.md` §3: new rows in the table of contracts, for the order, the private names and the size limits.
- `docs/decisions/DEC-0027-application-package-order.md`: the order and the reason
  (GUIDELINES §5.2).
- `CHANGELOG.md`: a line under "Changed".

No version bump: GUIDELINES §11 says that a refactoring does not bump.

## Options considered

- **Move the leaf code down (chosen).** It removes the cause, and only imports change.
- **Pass the functions in as arguments.** `docmodel` would get `evidence_in` from its caller. Every
  caller of the checks would change, for a pure text function.
- **Accept the two imports in the contract (`ignore_imports`).** No code moves, but the two cycles
  stay.

## Tests

1. The new contract fails before the moves and passes after them.
2. The private-names test reports the six names before the renames and none after them.
3. The size test reports a sample over each limit, a grown entry and an entry that is not needed
   any more; on the real code it passes.
4. The present tests pass. Only their imports and the renamed names change; no assertion changes.
5. The OpenAPI output is the same before and after.
6. The full gate (`scripts/check.sh`) passes.

## Risk

An open branch that imports an old place gets an import error when it takes the new `main`. mypy and
the tests show it at once. No branch of the development stage is open now.
