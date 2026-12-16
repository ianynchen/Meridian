# One dependency order for the application packages (MERIDIAN-195)

Parent: MERIDIAN-194. Source: the architecture review of 2026-12-16. Approved by the owner on
2026-12-16. Changed on the same day after the owner's review: the goal is code that is easy to extend
and fast, proved by tests. Size limits are out (§5).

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

### 5. Not here: size limits, and the proof of extension and speed

An earlier version limited the lines of a file and the methods of a class. A short file can still be
hard to extend, so that check proves the wrong thing. The other tickets of MERIDIAN-194 prove
extension and speed, each with its own design: a made-up design action and a made-up ticket system
go through the real path with one new entry, and tests count the database queries of a page.

### 6. Documents

- `docs/ARCHITECTURE.md` §3: new rows in the table of contracts, for the order and the private names.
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
3. The present tests pass. Only their imports and the renamed names change; no assertion changes.
4. The OpenAPI output is the same before and after.
5. The full gate (`scripts/check.sh`) passes.

## Risk

An open branch that imports an old place gets an import error when it takes the new `main`. mypy and
the tests show it at once. No branch of the development stage is open now.
