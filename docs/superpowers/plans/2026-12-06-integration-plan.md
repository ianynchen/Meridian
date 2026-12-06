# Integration Plan Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new document type `integration-plan` under the TDD: an agent run (by a button, only when every component plan is ratified) writes System Scenarios and Integration Work Orders; code checks that each key flow and each `proven_elsewhere` criterion is proven and that each work order's waits build what its scenarios use; the work queue places the integration work orders after their waits.

**Architecture:** Declaration v26 adds the type; migration 0032 allows it and keeps one per TDD. `AuthoringService` learns that a TDD has two child types and splits its readers of a TDD's children into "components only" and "all children". A pure module `application/docmodel/integration.py` holds the checks I4 to I7, wired into save, Ratify and the plan run's repair loop. The plan run (verb `plan`) takes the type with its own prompt note and input; the queue reads the ratified integration plan. The web adds a section on the Plans page and small changes elsewhere.

**Tech Stack:** Python 3.13, psycopg, yoyo, FastAPI, pydantic; Next.js 16 / React 19, vitest; impeccable for the pages.

**Spec:** `docs/superpowers/specs/2026-12-06-integration-plan-design.md` (approved 2026-12-06; mockups in `docs/superpowers/specs/2026-12-06-integration-plan/`)

## Global Constraints

- Type id `integration-plan`; the page name "integration plan"; the document title `Integration plan`; parent `tdd`, `created_from: parent`; one per TDD.
- Section ids, verbatim: `parent-tdd-link` (system, record `tdd`), `integration-summary` (`role: gate`, record: `goal`, `environment`, `checks` many), `system-scenarios` (ids `SYS-{prefix}-NN`), `integration-work-orders` (ids `IWO-{prefix}-NN`).
- Scenario fields: `name` text req; `flows` ref `tdd.key-flows` many req `covers: true`; `criteria` ref `frd.acceptance-criteria` many; `components` ref `tdd.components` many req; `given`, `steps`, `expected` text req. Never a field named `needs` (it would trigger `scenario-system-test`).
- Integration work order fields: `title`, `goal` text req; `proof` ref `system-scenarios` many req `covers: true`; `waits` text many req; `depends_on` ref `integration-work-orders` many.
- Review criteria ids: `end-to-end`, `waits`, `slice`, `no-design` (questions from the spec's table, verbatim).
- The component-plan code (`work_order_section`, check 7, #140's and the queue's "first type with a work-order section") must never see an integration plan; the integration work orders have their own finder.
- Check codes and texts, verbatim (placeholders in `<>`):
  - `wait-unknown`: `<IWO> waits for <WO>, which is not a work order of a ratified plan of this TDD`
  - `criterion-not-proven`: `<AC> (proven elsewhere by the <component name>) is in no system scenario`
  - `wait-misses-operation`: `<IWO> proves <SYS>, which uses <op>; no work order in its waits, or in what they need, builds it`; when no work order of any ratified plan builds it: `<IWO> proves <SYS>, which uses <op>; no work order of any plan builds it: see the low-level TDD of the <component name>`; when the provider is not known: `<IWO> proves <SYS>, which uses <op>; provider not known for <contract id>: set it in the TDD`
  - `integration-work-order-cycle`: `<path>: each work order depends on the next one, so no order of the work exists`
- I4 to I6 read the latest **ratified** revisions of the low-level TDDs and the component plans (as `_queue_sources` does). An operation of a contract with no provider and no component in `parties` (an existing system) needs no work order.
- The start rule (`start_plan` for this type, and the new route): the TDD's latest revision ratified, and each component of the TDD has a plan whose latest revision is ratified. Refusal text: `The integration plan needs a ratified plan of each component. Not ready: <name>: <reason>; …` with the reasons `no low-level TDD`, `no plan`, `the plan is not ratified`.
- No owner question on this type: no Clarifications section; `plan-home`, the answers tail, `_plan_unrecorded`, `plan_waits` and the executor's `owner` pile do not run for it. Findings on the design go to the TDD with `parent_item`.
- Queue: the stored component of an integration entry is `integration`; the page shows `Integration plan`. New `Waiting` kind `wait-not-queued`, text `waits for <WO> of the <component name>, which is not in the queue (the plan is not ratified)` or `(the plan has no such work order now)`.
- Page copy, verbatim from the spec's "The pages" (section heading `Integration plan`, the line under it, `It can start when every component has a ratified plan. <n> of <m> have one. Not yet:`, `Write the integration plan`, `Off until all <m> plans are ratified.`, `Write the integration plan now?`, the two confirmation paragraphs, `Write it`, `Cancel`, `<k> system scenarios · <j> work orders · <i> items wait on you`, `The integration plan is not written.`, `The integration plan is not ratified.`, `and what these need, as the work queue shows`, `proven elsewhere by <component name>`).
- Tests first, through the real path. DB tests use `_test` databases only (the controller's `withdb.sh`). Read nothing under `~/.config`.
- House look (DESIGN.md); every page change through impeccable with screenshots at 1440x900 and 390x844. TS types generated (`pnpm gen:api`).
- Version 0.5.0 (meridian-core, meridian-cli, meridian-web) in the last task only.

## Review Focus

1. **A TDD with low-level TDDs gets its integration plan, and nothing else changes**: the components table, `/components`, the queue and the project page still list exactly the components (no row "Integration plan"). Test in Task 2.
2. **A wait that is built only through another component's need** (the wait's work order needs a work order of a third component that builds the operation): I6 passes. Test in Task 3.
3. **A component plan ratified again after the integration plan, without the wait's work order**: the integration plan's Ratify is refused with `wait-unknown`; the queue shows the integration work order waiting with `wait-not-queued`. Tests in Tasks 4 and 7.
4. **The document page's "Write the plan" on an integration plan while a component plan is a draft**: refused with the start-rule text. Test in Task 5.
5. **A new TDD revision while the integration plan exists**: the integration plan goes back as a low-level TDD does, and the TDD cannot be ratified while the integration plan's run works. Test in Task 2.

---

### Task 1: Declaration v26 and migration 0032

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v26.yaml` (copy of v25 plus the type), `packages/meridian-core/src/meridian/adapters/store/migrations/0032-integration-plan.py`, `packages/meridian-core/tests/unit/test_docmodel_v26.py`
- Modify: `packages/meridian-core/tests/unit/test_declaration_freeze.py` (`PINS[26]`), `packages/meridian-core/tests/unit/test_docmodel_v25.py` (it asserts v25 is the default: make it load 25 explicitly), `packages/meridian-core/src/meridian/adapters/store/store.py` (`insert_child`: map the new index name to `ChildExists`)

**Interfaces:**
- Produces: `load_declaration()` returns version 26 with `document_type("integration-plan")`; constraint name `document_one_integration_plan` (unique index on `parent_id` where `doc_type = 'integration-plan'`).

- [ ] **Step 1: Write the failing tests** in `test_docmodel_v26.py`:
  - `test_v26_is_the_default` (`D.version == 26`).
  - `test_v26_differs_from_v25_only_by_the_integration_plan`: dump both, remove the type from v26 → equal.
  - `test_the_integration_plan_type`: parent `tdd`, `created_from == "parent"`, section ids in order as in Global Constraints, the id patterns, the field names/types/targets/`covers` per Global Constraints, the four review criteria ids.
  - `test_a_scenario_with_no_key_flow_and_a_scenario_in_no_work_order_fail`: `check_against_parent` (or `check_document`) on a content with a TDD of 2 key flows and 1 scenario → a coverage finding for the missing flow; a scenario in no `proof` → a coverage finding.
  - A migration test in the store's integration tests (pattern of 0026): an `integration-plan` row is accepted; a second one under the same TDD raises `ChildExists` through `insert_child`.
- [ ] **Step 2: Run them to verify they fail** — `cd packages/meridian-core && uv run pytest tests/unit/test_docmodel_v26.py -q` → FAIL.
- [ ] **Step 3: Implement** v26.yaml (lane and guidance texts from the spec's "The document"; review criteria from "The review"), migration 0032 (`__depends__ = {"0031-work-queue"}`; the doc-type CHECK as 0026 does, plus the partial unique index; rollback drops the index and restores the CHECK `NOT VALID`), the `PINS[26]` hash, the `insert_child` mapping.
- [ ] **Step 4: Run them to verify they pass**, then `uv run pytest tests/unit -q`.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): declaration v26: the integration plan type; migration 0032"`

---

### Task 2: Two child types of a TDD

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`child_type`, `start_child`, `_STREAMS`, `unclaimed`, `component_documents`, `_queue_sources`, `_parts_for`, the TDD readers at the lines that call `children_of(tdd_id)`), `packages/meridian-core/src/meridian/application/assistants/runner.py:1066` and `:1092` (check each), `apps/meridian-api/src/meridian/adapters/api/documents.py:532` and `:858`
- Test: `packages/meridian-core/tests/integration/test_integration_plan_start.py`

**Interfaces:**
- Produces:
  - `AuthoringService.child_types(doc_type: str) -> list[DocumentType]` — each declared type whose parent is `doc_type`, in declaration order.
  - `AuthoringService.child_type(doc_type: str) -> DocumentType | None` — unchanged meaning for callers: the per-item child type when there is one, else the only child type. (A TDD → `low-level-tdd`.)
  - `AuthoringService.start_child(parent_id, operator, item=None, *, child_type: str | None = None) -> DocumentRow` — `child_type` picks the type when the parent has more than one; the "one child" refusal counts only children of that type; the integration plan's title is `Integration plan`.
  - `AuthoringService.component_children(tdd_id: UUID) -> list[DocumentRow]` — the TDD's children with `doc_type == "low-level-tdd"`. Each "about components" reader uses it.
  - `AuthoringService.integration_plan_of(tdd_id: UUID) -> DocumentRow | None`.

- [ ] **Step 1: Write the failing tests** (integration, real store):
  - `test_a_tdd_with_low_level_tdds_starts_its_integration_plan`: ratified TDD with two low-level TDDs → `start_child(tdd, owner, child_type="integration-plan")` makes it, title `Integration plan`, prefix of the TDD, stream `design`; a second call raises `ChildExists`.
  - `test_the_components_readers_leave_the_integration_plan_out`: after the start, `component_documents`, `_queue_sources` (via `build_queue` of the queue service), `unclaimed` and the `/components` route list exactly the two components.
  - `test_the_run_lock_and_the_parent_change_rule_include_it`: while a run of the integration plan is `running`, the TDD's Ratify is refused as for a running low-level TDD run; a new TDD revision ratified sends the integration plan back as it does a low-level TDD (the existing `_check_child` behaviour).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** Go through every `children_of(` caller in the files above and put each in one of the two kinds of the spec's "What code changes" (components: only low-level TDDs; run lock and parent change: all children). Leave a one-line comment on each reader that says which kind it is only where the choice is not plain from the code.
- [ ] **Step 4: Run them to verify they pass**, then the integration suite of the files touched.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): a TDD has two child types: low-level TDDs and the integration plan"`

---

### Task 3: The checks (pure)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/integration.py`
- Test: `packages/meridian-core/tests/unit/test_integration_checks.py`

**Interfaces:**
- Consumes: `dependencies.py` (`ComponentDocs`, `providers`, `work_order_needs`, `find_cycles`, `_sides`/`_events`/`_items`/`_flows_section`/`_contracts_section` — make the ones needed public with the same behaviour, no renames of public names), `work_order_section`.
- Produces:
  - `integration_work_order_section(doc_type: DocumentType) -> Section | None` — the section whose item has the ref fields `proof` and `depends_on` and the field `waits`.
  - `INTEGRATION_CODES: frozenset[str]` = `{"wait-unknown", "criterion-not-proven", "wait-misses-operation", "integration-work-order-cycle"}`.
  - `check_integration(declaration: Declaration, content: DocumentContent, ancestors: Mapping[str, StoredContent], parts: Sequence[ComponentDocs], names: Mapping[str, str]) -> list[DocFinding]` — `[]` for any other type; `parts` are the ratified low-level TDDs and ratified plans; `names` component id → name.
  - `operation_builders(declaration, tdd: Content, parts) -> dict[str, tuple[str, ...]]` — each operation used by a key flow → the work orders (of any part's plan) that build it. The run's input table (Task 5) uses it.
  - `describe_integration_checks(doc_type: DocumentType) -> list[str]` — one line per check, for the run's note.

- [ ] **Step 1: Write the failing tests** on a fixture built in the test with the trial's shape (TDD with contracts `CON-PRI-04` (provider COMP-PRI-04, op `convert`), `CON-PRI-05` (provider COMP-PRI-05, ops `render_markdown`, `append_part`), `CON-PRI-09` (no provider, `others` set, no component party), key flows `FLOW-PRI-02` and `FLOW-PRI-03`; low-level TDDs with flows that implement those ops; plans whose work orders build them):
  - `test_a_wait_that_is_no_ratified_work_order` → `wait-unknown` with the text.
  - `test_a_proven_elsewhere_criterion_in_no_scenario` → `criterion-not-proven`, text names the component by name; in a scenario → no finding.
  - `test_waits_that_miss_an_operation` → `wait-misses-operation` naming `CON-PRI-05.render_markdown`.
  - `test_a_wait_that_builds_it_through_depends_on_or_another_components_need_passes` (Review Focus 2).
  - `test_an_operation_that_no_plan_builds` → the "no work order of any plan" text naming the provider.
  - `test_an_existing_system_operation_needs_no_work_order` (`CON-PRI-09`).
  - `test_an_unknown_provider` → the "provider not known" text.
  - `test_a_cycle_of_integration_work_orders` → `integration-work-order-cycle`.
  - `test_the_component_plan_finder_never_sees_an_integration_plan`: `work_order_section(decl.document_type("integration-plan")) is None` and `integration_work_order_section(decl.document_type("plan")) is None`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** I6, per integration work order: the set = its `waits`, closed under each work order's `depends_on` (own plan) and `work_order_needs(...).work_orders`; the operations = the `uses` of the key flows of each scenario in its `proof`; an operation is built when a work order in the set has in `builds` a flow of the provider's low-level TDD that builds it (`_sides(flow)[0]`). One finding per (work order, scenario, operation), in the order of the plan.
- [ ] **Step 4: Run them to verify they pass**, then `uv run pytest tests/unit -q`.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): the integration plan's checks: waits, proven-elsewhere criteria, cycles"`

---

### Task 4: The checks at save and Ratify

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`_checks`, the gate's reasons near `:2143`, `_parts_for` / a ratified reader for an integration plan), `packages/meridian-core/src/meridian/application/docmodel/checks.py` (the generated check description includes `describe_integration_checks`)
- Test: `packages/meridian-core/tests/integration/test_integration_plan_checks.py`

**Interfaces:**
- Consumes: Task 2's `component_children`, `integration_plan_of`; Task 3's `check_integration`, `INTEGRATION_CODES`.
- Produces: `AuthoringService.ratified_parts(tdd_id: UUID) -> tuple[list[ComponentDocs], dict[str, str]]` — each component's latest ratified low-level TDD and its plan only while ratified (the `_queue_sources` rule), and the component names.

- [ ] **Step 1: Write the failing tests:**
  - `test_an_owner_edit_that_adds_a_failure_is_refused`: an edit that adds a wait `WO-PRI4-99` is refused with the `wait-unknown` text; an edit that keeps an old failure is saved.
  - `test_ratify_is_refused_while_a_check_fails` (Review Focus 3): a component plan ratified again without the waited work order → the integration plan's gate lists `wait-unknown`.
  - `test_the_checks_read_ratified_revisions`: a component plan with a newer draft revision that drops a work order → no finding (the ratified one still has it).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** For an integration plan, `_checks` adds `check_integration(...)` with `ratified_parts`; the gate adds them as it adds `check_across_components`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Commit** — `git commit -m "feat(core): the integration plan's checks run at save and at Ratify"`

---

### Task 5: The run

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/prompts/integration-plan.md`
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` (`integration_plan_note(checks: str, table: str, components: str, items: str) -> str`), `packages/meridian-core/src/meridian/application/assistants/runner.py` (`start_plan`, `can_plan`), `packages/meridian-core/src/meridian/application/assistants/revise.py` (`_VERB_SECTIONS` by type, `_check_scope`, `_plan_gaps`, the plan-question parts per Global Constraints)
- Test: `packages/meridian-core/tests/integration/test_integration_plan_runner.py`

**Interfaces:**
- Consumes: Task 3's `operation_builders`, `describe_integration_checks`; Task 4's `ratified_parts`.
- Produces: `AssistantRunner.start_plan(document_id)` also starts an integration plan's run; `AssistantRunner.start_integration_plan(tdd_id: UUID, operator: Actor) -> RunRow` — makes the child if needed (Task 2's `start_child(..., child_type="integration-plan")`), then `start_plan` on it. Both raise `ValueError` with the start-rule text.

- [ ] **Step 1: Write the failing tests** (the fake model client of `test_plan_runner.py`):
  - `test_the_start_is_refused_until_each_plan_is_ratified` — through `start_integration_plan` **and** `start_plan` on an existing integration plan (Review Focus 4); the text names each component and its reason.
  - `test_the_run_gets_its_note_and_input`: the first prompt holds the note `integration-plan.md`, the `proven_elsewhere` entries of each component, each ratified plan's work orders (id, title, goal, `builds`, `depends_on`) and the `operation_builders` table.
  - `test_a_suggestion_that_writes_system_scenarios_is_in_scope`.
  - `test_the_repair_loop_gets_a_wait_misses_operation_finding`: the first answer misses an operation; the second prompt holds the finding's text; the second answer passes.
  - `test_no_owner_question_parts_run_for_the_type`: a run output with an owner question is turned into a finding on the TDD; `plan_waits` does not block a second run.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** The note's rules are the spec's "The run" bullets; the checks list is `describe_checks` + `describe_integration_checks`. The keyed parts of `revise.py` take the document type of the run; a component plan's behaviour stays as it is (its tests must still pass).
- [ ] **Step 4: Run them to verify they pass**, then `test_plan_runner.py`, `test_plan_start.py`, `test_plan_fix_loop.py`.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): the integration plan run"`

---

### Task 6: Review, fix loop and executor pass

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/review.py` (`EXECUTOR_TYPES`, the parent-items prompt choice near `:1345`), `packages/meridian-core/src/meridian/application/assistants/runner.py` (`_FIX_LOOP_TYPES`), the prompts `plan-fix.md`, `plan-parent-items.md`, `executor.md` (a text for the integration plan where they name the low-level TDD: by a template value, not a copy of each file)
- Test: `packages/meridian-core/tests/integration/test_integration_plan_review.py`

- [ ] **Step 1: Write the failing tests:**
  - `test_the_review_uses_the_four_criteria` (the review task list of the type).
  - `test_the_fix_loop_runs_on_a_blocking_finding` (as `test_plan_fix_loop.py` does for a plan).
  - `test_the_executor_pass_runs_for_each_integration_work_order_with_the_tdd_as_parent`: the prompt names the TDD, not a low-level TDD.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**, then `test_plan_executor.py` and `test_plan_fix_loop.py`.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): review, fix loop and executor pass for the integration plan"`

---

### Task 7: The work queue

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/queue.py` (`Waiting` kind `wait-not-queued`; `build_queue` takes the integration plan), `packages/meridian-core/src/meridian/application/authoring/service.py` (`_queue_sources`, the stored sources' key `integration_plan`, the out-of-date notice, a missing key read as "no integration plan at the build")
- Test: `packages/meridian-core/tests/unit/test_work_queue.py`, `packages/meridian-core/tests/integration/test_work_queue_store.py` (or the file where the queue's service tests are)

**Interfaces:**
- Produces: `build_queue(..., integration: Content | None = None)` — the ratified integration plan's structured content; its entries have `ref = ("integration", IWO id)`, `needs` = the waits (as `(component, WO)` refs, the component found by the id's prefix) and `depends_on`.

- [ ] **Step 1: Write the failing tests:**
  - `test_an_integration_work_order_comes_after_its_last_wait`.
  - `test_it_waits_when_a_wait_waits` (kind `waits-on`) and `test_it_waits_when_a_wait_is_not_in_the_queue` (kind `wait-not-queued`, both texts) (Review Focus 3).
  - `test_an_integration_plan_that_is_not_ratified_is_not_in_the_queue`.
  - `test_a_queue_built_before_this_change_reads`: stored sources with no `integration_plan` key → no error, no notice.
  - `test_the_integration_plan_ratified_after_the_build_gives_a_notice`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** Moves keep their three rules; an integration entry builds no module.
- [ ] **Step 4: Run them to verify they pass**, then `uv run pytest tests/unit/test_work_queue.py` and the queue's integration tests.
- [ ] **Step 5: Commit** — `git commit -m "feat(core): the work queue holds the integration work orders"`

---

### Task 8: The API

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py`, `apps/meridian-api/src/meridian/adapters/api/schemas.py`, the generated `openapi.json` and `apps/meridian-web/src/lib/generated/api.d.ts` (`pnpm gen:api`)
- Test: the API test file of the plan routes (`apps/meridian-api/tests/...`, the one that tests `POST /documents/{id}/plan`)

**Interfaces:**
- Produces:
  - `POST /documents/{tdd_id}/integration-plan` → 202 with the run (as the plan route returns); 400 with the start-rule text; 400 `not a TDD`.
  - `/documents/{tdd_id}/components` gets `integration_plan: {id, state, scenario_count, work_order_count, waiting_items} | null` and `integration_ready: {ready: bool, not_ready: [{component, name, reason}]}`; `problems` gets `The integration plan is not written.` or `The integration plan is not ratified.` (with `document_id` when it exists) until it is ratified.
  - The queue reply's entries for integration work orders: `component: "integration"`, `component_name: "Integration plan"`.
  - The document reply of an integration plan: `waits` grouped as `[{component, name, work_orders: [{id, plan_id}]}]` per work order, and for each scenario criterion that is in a `proven_elsewhere`, the component name.
- [ ] **Step 1: Write the failing tests** for each route and field above.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; then `pnpm gen:api` in `apps/meridian-web`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Commit** — `git commit -m "feat(api): start the integration plan; its state on /components and the queue"`

---

### Task 9: The pages

**Files:**
- Create: `apps/meridian-web/src/app/projects/[id]/plans/IntegrationPlan.tsx`, `apps/meridian-web/src/lib/integrationPlan.ts`, `apps/meridian-web/src/lib/integrationPlan.test.ts`
- Modify: `apps/meridian-web/src/app/projects/[id]/plans/page.tsx` (the section between "Before the work can start" and "Work queue"), `apps/meridian-web/src/app/projects/[id]/plans/WorkQueue.tsx` (the component name), `apps/meridian-web/src/app/documents/[id]/page.tsx` (the "Waits for" field; "proven elsewhere by"; the origin label of routed items; no "Open the low-level TDD" link for the integration plan), `apps/meridian-web/src/app/documents/ProjectCrumb.tsx` (the Plans crumb), `apps/meridian-web/src/lib/projects.ts` (the Plans step needs the integration plan ratified), `apps/meridian-web/src/lib/readable.ts` (`typeName("integration-plan") === "integration plan"`), `apps/meridian-web/src/app/globals.css`

**Interfaces:**
- Consumes: Task 8's generated types.
- Produces, in `integrationPlan.ts`: `sectionState(data: ComponentsOut): "blocked" | "ready" | "exists"`, `notYetLines(notReady): string[]` (`Meridian API: no plan`), `countsLine(plan): string`, `waitGroups(...)`.

- [ ] **Step 1: Write the failing tests** (vitest) for the four functions with the mockup texts, for `typeName`, and for the Plans step (`projects.test.ts`: all component plans ratified, integration plan a draft → the step is not done).
- [ ] **Step 2: Run them to verify they fail** — `pnpm test`.
- [ ] **Step 3: Implement** to the mockups and the spec's "The pages", with impeccable (read its craft floor first). The confirmation is in the page, not a modal; the off button has its reason as `aria-describedby`.
- [ ] **Step 4: Verify**: `pnpm test && pnpm typecheck && pnpm lint`; impeccable shots at 1440x900 and 390x844 of the Plans page (blocked state on the trial DB copy; the ready and exists states on a fixture project), the integration plan page and the queue; fix what the render shows.
- [ ] **Step 5: Commit** — `git commit -m "feat(web): the integration plan on the Plans page and its document page"`

---

### Task 10: The docs and the version

**Files:**
- Modify: `docs/RUNBOOK.md` (the integration plan: start, checks, review, queue), `docs/components/plan.md` (status: MERIDIAN-118's integration plan is built; §5.6 "Until the integration plan exists" now says what is true), `docs/components/research.md` (its out-of-date status line), `apps/meridian-web/DESIGN.md` (the section and the "Waits for" field), `CHANGELOG.md` (`[0.5.0]`: Added), the versions `0.4.0` → `0.5.0` in `packages/meridian-core/pyproject.toml`, `apps/meridian-cli/pyproject.toml`, `apps/meridian-web/package.json` (and `uv.lock` if it records them)

- [ ] **Step 1: Live run** (controller, outside CI, Claude subscription): on a `_test` database with a fixture project of 3 components whose plans are ratified, press "Write the integration plan" through the API. Record the repair turns, the checks that failed at the first turn, the cost and the time, for the PR text.
- [ ] **Step 2: Write** each doc to the built state (each sentence true of the code).
- [ ] **Step 3: Gate** (controller: `scripts/check.sh`) and **commit** — `git commit -m "docs: the integration plan is built; version 0.5.0"`
