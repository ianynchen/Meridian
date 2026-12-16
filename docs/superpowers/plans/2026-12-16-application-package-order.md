# Application Package Order Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The packages of `meridian.application` have one dependency order, and code checks it in the gate (MERIDIAN-195).

**Architecture:** Two pieces of shared leaf code move down, so that the two package cycles go away. Six private names that other packages use become public. An import-linter contract and an AST test hold the result.

**Tech Stack:** Python 3.13, import-linter, `ast`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-application-package-order-design.md`

## Global Constraints

- APP = `packages/meridian-core/src/meridian/application`, ARCH = `packages/meridian-core/tests/architecture`.
- No change of behaviour, API, database or prompt. A moved function keeps its body and its docstring.
- No alias at an old place. Every importer, in `src`, `tests` and `evals` of each package, uses the new place.
- In a present test only imports and renamed names change. No assertion changes.
- The order of the contract, exactly: `development` / `tickets | assistants` / `authoring | systems` / `sweep` / `ingestion` / `docmodel | decision_lint` / `ports | identity | strict_yaml | trackers`; `exhaustive = true`.
- No version bump. No new dependency.
- Only `_test` databases. Never print the DSN. Read nothing under `~/.config`. No push by a subagent. Run no command that deletes files; `git mv` is allowed; throwaway files stay in the scratchpad.
- Commits: conventional style with `(MERIDIAN-195)` and the trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. A new package or module directly under `meridian.application` with no place in the order: the gate fails and names it. (Task 1)
2. A test replaces a renamed name with `monkeypatch` at its old name: it must fail loudly or be changed, not patch nothing. (Task 2)
3. A private import inside a function body or under `TYPE_CHECKING`: the test reports it too. (Task 2)

---

### Task 1: The two moves and the order

**Files:**
- Create: `APP/docmodel/evidence.py`
- Move: `APP/tickets/model.py` → `APP/trackers.py` (`git mv`)
- Modify: `APP/assistants/sources.py`, each importer, `packages/meridian-core/pyproject.toml`
- Test: `ARCH/test_layering.py` (it runs the contracts; no change)
- Docs: `docs/ARCHITECTURE.md` §3, create `docs/decisions/DEC-0027-application-package-order.md` (the form of DEC-0026), `CHANGELOG.md`

**Interfaces (produces):**
- `meridian.application.docmodel.evidence`: `Evidence`, `parse_cite(raw: str) -> Evidence`, `parse_evidence(text: str) -> list[Evidence]`, `without_markers(value: object) -> object`, `evidence_in(value: object, field: str | None = None) -> list[str]`, and the patterns `_MARKER`, `_GIT_CITE`, `_BINNACLE_CITE`, `_SEXTANT_CITE`, `_FORM`. It imports nothing from `meridian`.
- `meridian.application.trackers`: `TrackerSettings`, `IssuesTarget`, `parse_issues_link`, as in `tickets/model.py`.

- [ ] **Step 1: Add the contract** `application order` (type `layers`, `containers = ["meridian.application"]`, the order without `trackers` for now).
- [ ] **Step 2: Run it.** `uv run lint-imports --config packages/meridian-core/pyproject.toml`. Expected: BROKEN with exactly `docmodel.checks -> assistants.sources` and `systems.service -> tickets.model`.
- [ ] **Step 3: Make the two moves**, add `trackers` to the last row, and correct the comments that name `sources.evidence_in`.
- [ ] **Step 4: Run it again.** Expected: all contracts kept. Then prove goal 2: with an empty `APP/zz_probe.py` in place the contract fails and names it; move the probe to the scratchpad. Put both outputs in the report.
- [ ] **Step 5: Run** ruff and mypy for the three Python packages, as `scripts/check.sh` does, and the unit tests of core, the API tests and the CLI tests. Expected: all pass.
- [ ] **Step 6: Write the documents.** The table row: `application order` | the order, and "a new package must get a place".
- [ ] **Step 7: Commit** `refactor: one dependency order for the application packages (MERIDIAN-195)`.

### Task 2: No private name across packages

**Files:**
- Create: `ARCH/test_private_names.py`
- Modify: `APP/systems/git.py`, `APP/authoring/service.py`, `packages/meridian-core/src/meridian/domain/authoring/model.py`, their users, `docs/ARCHITECTURE.md` §3

**Interfaces (produces):** `_git` → `run_git` and `_kill` → `kill_group` (`systems.git`); `_anchor` → `item_anchor`, `_op_anchor` → `op_anchor`, `_CONTROL` → `CONTROL_CHARS` (`authoring.service`); `_normalize_value` → `normalize_value` (`domain.authoring.model`). Signatures stay. `Workspaces._git`, `docmodel.checks._anchor` and `sources._git` are other names and stay. A renamed function with no docstring gets one line (GUIDELINES §9).

- [ ] **Step 1: Write the test.** `private_reports(module: str, source: str) -> list[str]` reads each `ImportFrom` of `meridian…` anywhere in the file. The unit of a module is `meridian.application.<package>`, or `meridian.<layer>` outside `application`; for `meridian.adapters` it is `meridian.adapters.<package>`. It reports a name with a leading underscore (not `__x__`) when the two units differ.
  - `test_no_private_name_crosses_a_package`: no report for all files of `packages/*/src` and `apps/*/src`.
  - `test_the_check_reports_a_private_import`: from `meridian.application.development.sandbox`, `from meridian.application.systems.git import _kill` gives one report; the same inside a function body and under `if TYPE_CHECKING:` too.
  - `test_the_check_leaves_a_package_alone`: `from meridian.application.assistants.sessions import _Sessions` in `meridian.application.assistants.runner` gives none; a public name gives none.
- [ ] **Step 2: Run it.** Expected: the first test fails with exactly the six names.
- [ ] **Step 3: Rename**, in `src` and in the tests that use or patch the names (`test_development_workspace.py` lines 668 and 961 call `git._git`; `test_development_runs.py` line 355 and 361 patch `sandbox._kill`).
- [ ] **Step 4: Run** the new test, `test_development_workspace.py`, `test_development_runs.py`, `test_systems_git.py`, `test_systems_service.py`, the unit tests of core, ruff and mypy. Expected: all pass.
- [ ] **Step 5: Commit** `refactor: no private name crosses a package (MERIDIAN-195)`, with the table row in ARCHITECTURE §3.

### After the tasks

The whole-branch review; `uv run python -m meridian.adapters.api.openapi_dump` gives the same output as on `main`; the full gate; the PR.
