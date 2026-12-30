# One-Repo Integration Work Orders Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An agent builds an integration work order when the components of its scenarios are in one repo, also when the system has more repos.

**Architecture:** `QueueRead` carries the components of each integration work order, read from the ratified integration plan. `integration_repo` decides per order. An order that is built by hand no longer holds the later waves. The integration plan run gets the repo of each component, and pure code checks three rules in its repair loop.

**Tech Stack:** Python 3, pytest, PostgreSQL (`_test` database), Meridian prompt files.

**Spec:** `docs/superpowers/specs/2026-12-30-one-repo-integration-orders-design.md`

## Global Constraints

- Test first: see each new test fail for the right reason before the code.
- No migration, no new document field, no new declaration version.
- One responsibility per file; pure rules in `application/docmodel` and `application/development/readiness.py`; services only read and pass data.
- Reason text, exact: `its components are in more than one repo (mobile, shop)`: repo names sorted, joined with `, `. The page shows it after `built by hand: `.
- Ratify checks none of the three planner rules.
- A prompt file that changes gets a new `version`, `updated: 2026-12-30`, and `hash` = first 12 characters of the sha256 of the body without trailing newlines.
- English in prompts, docs and messages is ASD-STE100.
- Only `_test` databases. Read and list nothing under `~/.config`. Run no command that deletes files. Start each test run through the given `run.sh`.

## Review Focus

- A component that the order does not need has no repo: the order still starts. (Task 1)
- An order with an open run whose components move to a second repo: its wave still waits for that run. (Task 2)
- An integration plan of an older declaration, or an order that the ratified plan no longer has: the page loads, and the order gives a reason. (Task 1)
- A component whose repo is not known at planning time: no finding, and no crash. (Task 3)
- A Meridian without the new wiring (tests, tools): a plan run works as before, with no repo rule. (Task 3)

---

### Task 1: The repo of each integration work order

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/integration_repos.py`
- Modify: `application/tickets/service.py` (`QueueRead`, `TicketService.read`), `application/development/readiness.py` (`integration_repo`, docstring of `Order`), `application/development/standing.py` (`queue_orders`)
- Test: create `tests/unit/test_docmodel_integration_repos.py`; modify `tests/unit/test_development_readiness.py`, `tests/unit/test_development_queue_orders.py`, `tests/integration/test_development_service.py`, `tests/integration/test_integration_runs.py`

**Interfaces:**
- Produces: `order_components(declaration: Declaration, plan: Content) -> dict[str, tuple[str, ...]]`: each integration work order id -> the component ids of the scenarios in its `proof`, no repeats, in the order of the plan. Sections found by shape (`integration_work_order_section`, `system_scenarios_id`).
- Produces: `integration_repo(components: Sequence[str], place: Placement, repos: Sequence[RepoRow]) -> RepoRow | str`
- Produces: `QueueRead.components: Mapping[str, Sequence[str]]`, default empty. It replaces `QueueRead.system_repos`, which goes away with its read; delete `repos_of` too when nothing else calls it.

- [ ] **Step 1: Write the failing unit tests.**
  - `order_components`: IWO-1 proves SYS-1 (C1, C2) and SYS-2 (C2, C3) -> `{"IWO-1": ("C1", "C2", "C3")}`; a proof id that the plan does not have is skipped.
  - `test_integration_repo`, new table, `placed(...)` gives C1, C2, … :

```python
(("C1", "C2"), placed("api", "api", "shop"), [API, SHOP], API),
(("C1", "C2"), placed("api", "api", None), [API], API),  # C3 is not needed
(("C1", "C2"), placed("shop", "api"), [API, SHOP], "its components are in more than one repo (api, shop)"),
(("C1", "C2"), placed("api", "new"), [API], "The repo new of Part2 is not in Systems"),
(("C1", "C2"), placed("api", None), [API], "Part2 names no repo"),
((), placed("api"), [API], "its scenarios name no component"),
```

  - `queue_orders`: one read with two integration entries, one in `api` and one in `api` + `shop`: the first has `repo == API`, the second the text.
- [ ] **Step 2: Run them; they fail** (no module `integration_repos`, wrong signature).
- [ ] **Step 3: Implement.** `TicketService.read` reads the ratified revision of the queued integration plan (`queue.plan_ids.get(INTEGRATION)`, `ratified_revision`) with the declaration of that revision (`load_declaration`), and gives `components`. No queued integration plan, or no ratified revision: empty.
- [ ] **Step 4: Write the failing integration test** in `test_integration_runs.py`: a system with two repos, an integration work order whose components are in `api`, and a second one that spans both. "Start wave N" starts a run of the first with the `repo_id` of `api`; the second shows `Tag("none", "not built yet", "built by hand: its components are in more than one repo (api, web)")` with the repo names of the fixture. Correct the old text in `test_development_service.py`.
- [ ] **Step 5: Run the four test files; they pass.** Run `ruff`, `mypy`, `lint-imports`.
- [ ] **Step 6: Commit** `feat: an integration work order has the repo of its components (MERIDIAN-299)`

### Task 2: An order that is built by hand does not hold the later waves

**Files:**
- Modify: `application/development/readiness.py` (`lowest_wave`, `start_reason`), `application/development/service.py` (`_fresh`), `application/projects/ready.py`
- Test: `tests/unit/test_development_readiness.py`, `tests/unit/test_projects_progress.py`, `tests/integration/test_development_service.py`

**Interfaces:**
- Consumes: `by_hand(order: Order) -> bool` (as today).
- Produces: `holds(order: Order) -> bool`: the wave waits for this order: it is not complete, and it is not an order built by hand with no run.

- [ ] **Step 1: Write the failing unit tests.**

```python
assert lowest_wave([iwo(wave=1, repo=HAND), order("WO-2", 2)]) == 2
assert lowest_wave([iwo(wave=1, repo=HAND, run=run("pr_open")), order("WO-2", 2)]) == 1
assert reason([iwo(wave=1, repo=HAND), order("WO-2", 2)], wave=2) is None
assert reason([iwo(repo=HAND)]) == "Each work order that an agent can build is complete"
assert reason([order(run=run("merged"))]) == "Each wave is complete"
```

  In `test_projects_progress.py`, "integration-by-hand" gets `StartButton(None, False, "Each work order that an agent can build is complete")`
  and still gives `step("Build WO-INT-01 by hand", wo="WO-INT-01")`. A new case: the same order in wave 3 and a component order in wave 4
  that can start gives `step("Start wave 4")`.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement.** `ready.py`: with no wave to start, an open order in a wave that is built by hand is the next step, before an order in no wave. `lowest_wave` and the stop rule of `_fresh` use `holds`. With no lowest wave: the new text when an order in a wave is not complete, else the old text. Delete the branch "has no work order that an agent can build": `lowest_wave` no longer gives such a wave.
- [ ] **Step 4: Write an integration test:** wave 1 merged, wave 2 has only an order built by hand with an open ticket, wave 3 has a component order whose ticket is done and one that is not. The view gives `start.wave == 3`, and the done one reads as done (this proves `_fresh`).
- [ ] **Step 5: Run these files, `test_development_standing.py` and `test_projects_overview.py`; they pass.** Run `ruff`, `mypy`, `lint-imports`.
- [ ] **Step 6: Commit** `feat: an order built by hand does not hold the later waves (MERIDIAN-299)`

### Task 3: The planner keeps one-repo tests apart

**Files:**
- Modify: `application/docmodel/integration_repos.py`, `application/systems/planned.py`, `application/assistants/actions/base.py`, `application/assistants/actions/plans.py`, `application/assistants/runner.py`, `application/assistants/revise.py`, `application/assistants/prompts/__init__.py`, `application/assistants/prompts/integration-plan.md`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`
- Test: `tests/unit/test_docmodel_integration_repos.py`, `tests/integration/test_integration_plan_runner.py`, a `with_repos`-style test beside the present ones of `planned.py`, the wiring test of `serve`

**Interfaces:**
- Produces: `check_repos(declaration: Declaration, plan: DocumentContent, repos: Mapping[str, str]) -> list[DocFinding]`: `repos` is component id -> repo name, only the known ones. Codes: `integration-order-mixes-repos`, `integration-order-needs-other-repos`, `integration-checks-more-repos`.
- Produces: `PlannedMixin.component_repos(design: Ratified | None) -> dict[str, str]`: through `with_repos`; a component with a `why` or no repo is left out; `{}` for None.
- Produces: the optional argument `component_repos: Callable[[UUID], Awaitable[Mapping[str, str]]] | None = None` (TDD id) of the runner, wired as `systems_text` is, and a field of the same name on `StartContext` and `RunContext`. None gives no repo input and no finding.

- [ ] **Step 1: Write the failing unit tests of `check_repos`** with `repos = {"C1": "shop", "C2": "shop", "C3": "mobile"}`:
  - an order that proves a scenario in C1+C2 and one in C1+C3 -> `integration-order-mixes-repos`, message `IWO-1 proves scenarios in one repo and scenarios in more repos (SYS-1: shop; SYS-2: mobile, shop): make a work order for each kind`;
  - an order that proves one scenario in `shop` only and one in `mobile` only -> the same code;
  - a one-repo order that depends on an order that spans repos -> `integration-order-needs-other-repos`; the opposite direction, and a dependency between one-repo orders -> no finding;
  - `checks: ["make test"]` -> `integration-checks-more-repos`; `checks: ["not given"]` -> none; all components in one repo with `make test` -> none;
  - a scenario with a component that is not in `repos` -> it is left out of the first two rules.
- [ ] **Step 2: Run them; they fail. Implement `check_repos`. They pass.**
- [ ] **Step 3: Write the failing runner tests** (fake engine): with `component_repos` given, a first answer that mixes goes back with the finding text, and the corrected second answer is stored; the first prompt has the repo of each component; without `component_repos`, the mixed answer is stored. Also a plan-fix run that makes a mixed order gets the finding.
- [ ] **Step 4: Implement.** `_gaps` adds `check_repos` for an integration plan. `_integration_input` gives each component the key `repo` (the name, or `not known`). The prompt gets, in "The rules", the text below, and in step 5 for `checks`: `When the components are in more than one repo, write "not given": Meridian runs these commands in the clone of one repo.`

```markdown
9. **Keep the tests of one repo apart.** The input gives the `repo` of each component. When the
   components of a scenario are all in one repo, an agent builds its test there. When they are in
   more than one repo, a person builds it. So put in one work order only scenarios of the same one
   repo, or only scenarios that need more than one repo. Example: Orders and Billing are in `shop`,
   and the app is in `mobile`. "An order gives a bill" and "the app shows the bill" are two work
   orders. A work order of one repo does not name in `depends_on` a work order that needs more repos.
```

- [ ] **Step 5: Wire it in `serve.py`** next to `systems_text`: the ratified design of the TDD, then `component_repos` of the systems service.
- [ ] **Step 6: Run the test files, the prompt hash check, `ruff`, `mypy`, `lint-imports`; all pass.**
- [ ] **Step 7: Commit** `feat: the integration plan keeps one-repo tests apart (MERIDIAN-299)`

### Task 4: Live test, documents and versions

**Files:**
- Create: `packages/meridian-core/tests/live/test_integration_plan_live.py`
- Modify: `docs/RUNBOOK.md` ("Integration runs", and the line on "with one repo"), `docs/ARCHITECTURE.md` ("An integration run"), `docs/PROJECT.md`, `README.md` line 32 (it says "Not built yet"), section 1 of the MERIDIAN-158 design (one line that points to the new design), `CHANGELOG.md`, the versions (Core 0.40.0, CLI 0.18.1), `uv.lock`

- [ ] **Step 1: Write the live test** in the form of `test_low_level_design_live.py`: a TDD with Orders and Billing in `shop` and the app in `mobile`, one key flow for each kind. A real agent writes the integration plan. Assert: `check_repos` gives nothing on the stored plan; one order or more has all its components in `shop`; `checks` is "not given". Give the number of attempts in the output.
- [ ] **Step 2: Run it one time; it passes.** Local only: the marker of the other live tests keeps it out of CI.
- [ ] **Step 3: Change the documents.** Each statement is what the code does now; `git grep "more than one repo"` finds no old rule outside old designs and old CHANGELOG entries.
- [ ] **Step 4: Run the full gate. Commit** `docs: one-repo integration work orders (MERIDIAN-299)`
