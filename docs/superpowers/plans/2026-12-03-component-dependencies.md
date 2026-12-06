# Dependencies Across Components Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Meridian computes which work orders depend on work orders of other components, blocks cycles at the document that closes them, and shows the needs on the plan page and a new Plans page (a dependency map).

**Architecture:** One pure module in `meridian-core` (`application/docmodel/dependencies.py`) holds the graphs: who provides a contract, the direction of a need, the component, flow and work-order graphs, cycles, needs and steps. Code checks call it at save and in the gate; the service passes each component's latest low-level TDD and plan next to the ancestors. The API computes the needs and the map on read (nothing is stored). The web renders the plan-page panel and the Plans page map (SVG laid out by a pure TS function).

**Tech Stack:** Python 3.13, pydantic, FastAPI, the declaration YAML; Next.js 16 / React 19, vitest; impeccable for the pages.

**Spec:** `docs/superpowers/specs/2026-12-03-component-dependencies-design.md` (approved 2026-12-03; mockups in `docs/superpowers/specs/2026-12-03-component-dependencies/`)

## Global Constraints

- Code decides every finding; no model (NFR-4). A need never blocks anything (owner: "show only"); cycles and an operation that no flow builds block.
- Nothing is stored: needs, steps and the map are computed when read; checks read the documents at save.
- The direction of a need, the one rule every graph uses: for an operation of an API or a schema contract, the flow that `calls` it needs the flow that `implements` it; for an operation of an event contract, the flow that `implements` it (the handler) needs the flow that `calls` it (the emitter).
- The provider of an event is the emitter. `provider` may be empty only when the contract has one component in `parties` (an existing system in `others` provides it).
- Finding codes, verbatim: `provider-missing`, `provider-not-party`, `component-cycle`, `operation-not-built`, `flow-cycle`, `work-order-cycle-across`.
- A ratified document is never checked again; a TDD with no `provider` (written before v25) gets no `provider-*`, `component-cycle` or `operation-not-built` finding, and the provider is inferred for the needs and the map (spec, "Who provides a contract").
- Cross-component checks read the latest saved revision of each other low-level TDD and plan under the same TDD, whatever its state.
- Need gap words, verbatim: `no low-level TDD`, `no plan`, `no flow builds <contract id>.<operation>`; an unknown provider: `provider not known: set it in the TDD`.
- Page copy, verbatim: plan panel heading `What this plan needs from other components`; work-order row label `Needs`; Plans page lead `N components in S build steps. P plans: r ratified, d draft. An arrow goes from a component to the ones that need it.`; cycle row `Cycle: A → B → A. Fix it in the TDD.`; no cycle `No cycle between the components.`; readiness heading `Before the work can start`; ready line `Ready: every component has a ratified plan, there is no cycle, and nothing is missing.`
- The map: one column per step, a box per component, arrows from a component to the components that need it (left to right), cycle arrows in the `you` red; SVG from a pure function, not mermaid; scrolls sideways when wide; on a phone, a list grouped by step.
- House look: DESIGN.md rules (sentence case, state colour only with words, the hatch for not built, no blurred shadow). Every page change goes through impeccable and a rendered screenshot at 1440 px and 390 px before it is called done.
- Types of the web tier are generated (`pnpm gen:api`), never hand-written.
- Versions at the end: meridian-core 0.4.0, meridian-cli 0.4.0, meridian-web 0.4.0, meridian-api 0.3.0; CHANGELOG `[Unreleased]` → `[0.4.0] - 2026-12-03`.

## Review Focus

1. **A TDD with no `provider` (every TDD before v25, including the trial's).** The needs and the map must still work through the inference, and no new blocking finding may appear on such a document. Tests in Task 2 and Task 3.
2. **A component in a cycle.** It gets no step; the map must still draw it (in the cycle row and as a box) and not crash on a missing step. Tests in Task 2 and Task 6.
3. **A work order that builds a flow which several work orders of the provider build** (one flow split over WO-PRI4-01 and WO-PRI4-03): the need names each of them. Test in Task 2.
4. **A plan whose parent low-level TDD was removed or has no component link**: the service skips it; no crash in checks or in the API. Test in Task 3.
5. **The map at 15 components and 6 steps**: no two boxes overlap, the box stays inside the SVG width. Test in Task 6.

---

### Task 1: Declaration v25 and the TDD checks

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v25.yaml` (a copy of `v24.yaml` with the change below)
- Create: `packages/meridian-core/src/meridian/application/docmodel/dependencies.py`
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (`check_document` calls `check_components`; the check description gains the lines of `describe_dependency_checks`)
- Modify: `packages/meridian-core/tests/unit/test_declaration_freeze.py` (pin v24's sha; v25 unpinned until merge, as the file's rule says)
- Test: `packages/meridian-core/tests/unit/test_docmodel_v25.py`, `packages/meridian-core/tests/unit/test_dependency_checks.py`

**Interfaces:**
- Produces, in `dependencies.py`:
  - `Edge = tuple[str, str]` — (needer, needed), component ids.
  - `def providers(declaration: Declaration, tdd: Mapping[str, Sequence[object]], parts: Sequence[ComponentDocs] = ()) -> dict[str, str | None]` — contract id → provider component id, or None when unknown. Task 1 implements the TDD field only; Task 2 adds the inference from `parts`.
  - `def component_edges(declaration, tdd, parts=()) -> set[Edge]` — for each contract with a known provider, an edge from each other component party to the provider.
  - `def find_cycles(edges: Iterable[tuple[T, T]]) -> list[tuple[T, ...]]` — each simple cycle once, rotated to start at its smallest member, sorted.
  - `def check_components(declaration: Declaration, content: DocumentContent) -> list[DocFinding]` — on a type whose sections have a contracts item with `provider` (found by shape: an item with ref fields `parties` and `provider`): `provider-missing`, `provider-not-party`, `component-cycle` (section: the contracts section; message names the components in cycle order, e.g. `COMP-A → COMP-B → COMP-A`).
  - `def describe_dependency_checks(doc_type: DocumentType) -> list[str]`.
  - `@dataclass(frozen=True) class ComponentDocs: component: str; low_level: Mapping[str, Sequence[object]] | None; plan: Mapping[str, Sequence[object]] | None` (defined here, used from Task 2 on).

- [ ] **Step 1: Write the failing tests.** `test_docmodel_v25.py`: `test_v25_is_the_default` (`load_declaration().version == 25`); `test_v25_differs_from_v24_only_by_provider` (dump both, drop `version`, drop the TDD contracts item's `provider` field from v25 and the changed guidance text, assert equal; follow the shape of `test_docmodel_v24.py`); the field is `{name: provider, type: ref, to: components, required: false}`. `test_dependency_checks.py`, with a TDD content built in the test (components COMP-A, COMP-B, COMP-C; contracts with `parties` and `provider`):
  - `test_a_contract_with_two_component_parties_needs_a_provider` → one `provider-missing` naming the contract;
  - `test_a_contract_with_one_component_party_needs_none` → no finding;
  - `test_the_provider_must_be_a_party` → `provider-not-party`;
  - `test_a_component_cycle_is_a_finding` (A uses B's contract, B uses A's) → one `component-cycle` whose message contains `COMP-A → COMP-B → COMP-A`;
  - `test_no_cycle_no_finding` (A → B, B → C);
  - `test_a_tdd_without_provider_fields_gets_no_finding` (contracts written without `provider`, as before v25, with two parties) → `check_components` gives no `component-cycle` and no `provider-*`. Note: `provider-missing` is only raised when the document's declaration version has the field; check by the declaration passed in (`load_declaration(24)` → `[]`).
  - `test_find_cycles_rotates_and_dedups`: `find_cycles({("b","a"),("a","b"),("c","c")}) == [("a","b"),("c",)]`.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd packages/meridian-core && uv run pytest tests/unit/test_docmodel_v25.py tests/unit/test_dependency_checks.py -q`
Expected: FAIL (no v25, no module)

- [ ] **Step 3: Implement.** Copy `v24.yaml` to `v25.yaml`; set its version; add the `provider` field after `parties` in the TDD `contracts` item; change the contracts guidance by appending the spec's sentence: "`provider` is the one component that provides the contract: for an API or a schema, the party whose flows implement its operations; for an event, the component that emits it. The other parties use it. Leave it empty when the provider is an existing system named in `others`." Add the v24 sha to `PINS` (compute with `shasum -a 256`). Write `dependencies.py` and wire `check_components` into `check_document` and its description lines where `describe_work_order_checks` is used.

- [ ] **Step 4: Run the tests to verify they pass**, then the core unit suite.

Run: `cd packages/meridian-core && uv run pytest tests/unit -q`
Expected: PASS (fix snapshot tests that assert the default version or a generated prompt text only where they assert "the latest version"; never weaken an assertion)

- [ ] **Step 5: Commit** — `git add` the files above; `git commit -m "feat(core): declaration v25 gives a contract its provider; a component cycle fails the TDD"`

---

### Task 2: The graphs: providers, flows, needs, steps

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/dependencies.py`
- Test: `packages/meridian-core/tests/unit/test_dependencies.py`

**Interfaces:**
- Consumes: Task 1's `ComponentDocs`, `providers`, `component_edges`, `find_cycles`.
- Produces:
  - `providers(...)` with the inference for a contract with no `provider`: API/schema → a party whose `low_level` has a flow that `implements` an operation of the contract; event → a party whose flow `calls` it; else, with two component parties and one of them known to use the contract (its flow calls an API/schema operation or implements an event operation), the other; else None.
  - `FlowRef = tuple[str, str]` — (component id, flow id).
  - `def flow_edges(declaration, tdd, parts) -> set[tuple[FlowRef, FlowRef]]` — needer flow → needed flow, by the direction rule.
  - `@dataclass(frozen=True) class Need: component: str; work_orders: tuple[str, ...]; operations: tuple[str, ...]; gap: str | None` (gap one of the Global Constraints words, else None).
  - `def work_order_needs(declaration, tdd, parts, component: str) -> dict[str, tuple[Need, ...]]` — work order id → its needs on other components, grouped by (component, gap), sorted by component then work order.
  - `def needed_by(declaration, tdd, parts, component: str) -> tuple[str, ...]` — the components with a work order (or, with no plan, a flow) that needs this component.
  - `def steps(components: Sequence[str], edges: Iterable[Edge]) -> dict[str, int]` — step 1 for a component with no need; else 1 + the highest step it needs; no entry for a component in a cycle or one that needs a component in a cycle.
  - `def operations_not_built(declaration, tdd, low_level, component: str) -> list[str]` — `<contract>.<operation>` of each contract that `component` provides (TDD field only) with no flow that builds it (implements for API/schema, calls for event).

- [ ] **Step 1: Write the failing tests** (synthetic documents built in the test; name them as the trial example so a reader can follow):
  - `test_a_work_order_needs_the_work_orders_that_build_what_it_calls`: Draft runner WO-R1 builds LF-R2 that calls `CON-04.convert`; Converter's LF-C1 implements it and is built by WO-C1 and WO-C3 → `work_order_needs(..., "COMP-R")["WO-R1"] == (Need("COMP-C", ("WO-C1", "WO-C3"), ("CON-04.convert",), None),)`.
  - `test_needs_say_no_plan_and_no_low_level_tdd_and_the_gap`: a call to a provider with a low-level TDD and no plan → gap `no plan`; to a provider with no low-level TDD → `no low-level TDD`; to an operation no flow of the provider builds → `no flow builds CON-05.render_markdown`.
  - `test_needs_on_the_own_component_are_not_listed`.
  - `test_an_event_handler_needs_the_emitter`: A's flow calls `CON-E.closed` (kind event, provider A); B's flow implements it → B's work order needs A's; A's does not need B's.
  - `test_an_event_breaks_a_cycle`: A emits E handled by B, B calls an API of A → `find_cycles(component_edges(...)) == []`; the same with E as an API → one cycle.
  - `test_the_provider_is_inferred_for_a_tdd_without_the_field`: API contract with parties A, B and B's flow implements it → provider B; event contract, A's flow calls it → provider A; two parties, A's flow calls the API, B has no low-level TDD → provider B; three parties and no flow → None.
  - `test_steps`: edges A→S, A→M (A needs S and M), R→A, R→C → `steps(...) == {"S":1,"M":1,"C":1,"A":2,"R":3}`; with a cycle X↔Y and Z→X → no entry for X, Y, Z.
  - `test_operations_not_built`: provider COMP-A of an API with operations `read` and `write`, a flow implements `read` → `["CON-A.write"]`; for an event provided by A, a flow that calls it builds it.
  - `test_needed_by`: Converter is needed by Draft runner.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd packages/meridian-core && uv run pytest tests/unit/test_dependencies.py -q`
Expected: FAIL (names not defined)

- [ ] **Step 3: Implement** in `dependencies.py`. Find sections by shape, as `work_orders.py` and `scenarios.py` do: the TDD components and contracts sections, the low-level flows section (items with `implements` and records `steps` with `calls`), the plan's work-order section (`work_order_section`). A contract's kind is its `kind` field; an operation ref is `<contract id>.<operation name>`.

- [ ] **Step 4: Run the tests to verify they pass** — same command, plus `uv run pytest tests/unit -q`.

- [ ] **Step 5: Commit** — `git commit -m "feat(core): the needs of each work order across components, the build steps"`

---

### Task 3: The checks across components, and their wiring

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/dependencies.py`
- Modify: `packages/meridian-core/src/meridian/application/docmodel/scenarios.py` (exact with `provider`; remove its `shortcut:` comment)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (`check_against_parent` calls `check_provided_operations`)
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`component_documents`, `_parts_for`, `_checks` and the gate pass `parts`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/revise.py:1759` (the repair check gets `parts`)
- Test: `packages/meridian-core/tests/unit/test_dependency_checks.py`, `packages/meridian-core/tests/unit/test_scenario_checks.py`, `packages/meridian-core/tests/integration/test_component_dependencies.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces:
  - `def check_provided_operations(declaration, content, ancestors: Mapping[str, StoredContent]) -> list[DocFinding]` — on a low-level TDD whose TDD ancestor has `provider`: one `operation-not-built` per operation of `operations_not_built` (section: the flows section; message `<op> is provided by this component, and no flow builds it`).
  - `def check_across_components(declaration, content, ancestors, parts: Sequence[ComponentDocs]) -> list[DocFinding]` — `flow-cycle` on a low-level TDD (a cycle in `flow_edges` through a flow of this document and a flow of another component); `work-order-cycle-across` on a plan (a cycle through a work order of this plan in the graph of `depends_on` plus need edges). `parts` holds the other components; the caller's own document is `content`.
  - `AuthoringService.component_documents(tdd_id: UUID) -> list[ComponentDocs]` — for each child low-level TDD of the TDD: its component (its child item), the latest revision's structured content, and its plan child's latest structured content (None when absent). Skips a child with no component link.
  - `AuthoringService._parts_for(doc: DocumentRow) -> list[ComponentDocs]` — for a low-level TDD or a plan: `component_documents` of its TDD without the document itself; `[]` for other types.

- [ ] **Step 1: Write the failing tests.**
  - unit `test_operation_not_built_is_a_finding_on_the_provider`; `test_no_finding_without_provider_in_the_tdd`.
  - unit `test_a_flow_cycle_closed_by_this_save_is_a_finding` (this LLT's flow calls B, B's flow calls back into this flow) and `test_a_flow_cycle_without_this_document_is_none`.
  - unit `test_a_work_order_cycle_across_plans_is_a_finding_on_the_plan`; `test_a_need_alone_is_never_a_finding` (a need on a component with no plan → no finding).
  - scenarios: `test_a_scenario_that_needs_a_second_user_fails_with_provider` (with `provider` set to C, a scenario of A that needs B, a second user of the contract → `scenario-system-test`); the existing tests still pass for a TDD without `provider`.
  - integration (real store, `MERIDIAN_TEST_DSN`; follow `tests/integration/test_*plan*` for creating a TDD, child low-level TDDs and plans): `test_a_low_level_save_that_closes_a_flow_cycle_is_refused` (the second save raises `ChecksFailed` with `flow-cycle`; the first sibling saved without it); `test_the_gate_names_operation_not_built`; `test_component_documents_skips_a_child_with_no_component`.

- [ ] **Step 2: Run them to verify they fail**

Run: `cd packages/meridian-core && uv run pytest tests/unit/test_dependency_checks.py tests/unit/test_scenario_checks.py -q` and the integration file with the DB wrapper.
Expected: FAIL

- [ ] **Step 3: Implement.** `_checks(content, ancestors, parts=())` adds `check_across_components`; the gate (`gate()`, the block that already adds `check_against_parent`) adds it too; `revise.py`'s repair check gets `parts` from a new public `AuthoringService.parts_for(document_id: UUID) -> list[ComponentDocs]`. The child-conflict path (`service.py` near "Under the rules that the child was saved with") stays without `parts`.

- [ ] **Step 4: Run the tests to verify they pass**, then `uv run pytest -q` in `packages/meridian-core` with the DB wrapper.

- [ ] **Step 5: Commit** — `git commit -m "feat(core): cycles across components and a provided operation with no flow block the document that closes them"`

---

### Task 4: The API: plan needs and the components of a TDD

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py`, `apps/meridian-api/src/meridian/adapters/api/documents.py`
- Modify: `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (regenerated)
- Test: `apps/meridian-api/tests/test_component_dependencies_api.py`, `apps/meridian-api/tests/test_documents.py::test_the_paths`

**Interfaces:**
- Consumes: Tasks 2–3 (`work_order_needs`, `needed_by`, `component_edges`, `find_cycles`, `steps`, `operations_not_built`, `providers`, `AuthoringService.component_documents`).
- Produces (pydantic, in `schemas.py`):
  - `NeedOut`: `component: str`, `component_name: str`, `work_orders: list[str]`, `operations: list[str]`, `gap: str | None`, `plan_id: UUID | None`, `plan_state: str | None`.
  - `PlanNeedsOut`: `work_orders: dict[str, list[NeedOut]]`, `components: list[NeedOut]` (the plan-level summary: per needed component, all work orders and operations, plus gap rows), `needed_by: list[ComponentRefOut]`.
  - `ComponentRefOut`: `id: str`, `name: str`, `plan_id: UUID | None`, `plan_state: str | None`.
  - `DocumentDetail.needs: PlanNeedsOut | None` (set for a plan only).
  - `ComponentOut`: `id`, `name`, `step: int | None`, `low_level_id: UUID | None`, `low_level_state: str | None`, `plan_id: UUID | None`, `plan_state: str | None`, `work_order_count: int`, `waiting: int` (items that wait on the owner in its low-level TDD and plan), `needs: list[str]`, `needed_by: list[str]`.
  - `ProblemOut`: `kind: Literal["cycle", "no-low-level", "no-plan", "plan-not-ratified", "not-built", "provider-unknown"]`, `text: str`, `document_id: UUID | None` (where to fix it).
  - `ComponentsOut`: `components: list[ComponentOut]` (TDD order), `edges: list[list[str]]` (needer, needed), `cycles: list[list[str]]`, `problems: list[ProblemOut]`.
  - Route `GET /documents/{document_id}/components` → `ComponentsOut`; 404 for no document, 400 `not a TDD` for another type.

- [ ] **Step 1: Write the failing tests** (real store, as the other API tests): a TDD with three components, two low-level TDDs and one plan: `test_components_gives_steps_edges_and_problems` (steps as computed; the component with no low-level TDD gives a `no-low-level` problem with the TDD's id; the low-level TDD with no plan gives `no-plan`); `test_components_of_a_cycle_are_listed_first_in_problems`; `test_a_plan_detail_has_its_needs` (`needs.work_orders["WO-…"]` names the other component's work order; `needed_by` lists the needer); `test_a_document_that_is_not_a_plan_has_no_needs`; `test_components_of_a_prd_is_a_400`. Add `/documents/{document_id}/components` to `test_the_paths`.

- [ ] **Step 2: Run them to verify they fail** — `cd apps/meridian-api && <withdb> uv run pytest tests/test_component_dependencies_api.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement**; regenerate `openapi.json` (`uv run python -m meridian.adapters.api.openapi_dump > ../meridian-web/openapi.json`) and `pnpm gen:api`. The problems' texts are the Global Constraints words; a cycle's text is `Cycle: A → B → A. Fix it in the TDD.` with component names.

- [ ] **Step 4: Run the tests to verify they pass**, with `tests/test_documents.py`.

- [ ] **Step 5: Commit** — `git commit -m "feat(api): a plan's needs and the components of a TDD, computed on read"`

---

### Task 5: The plan page

**Files:**
- Create: `apps/meridian-web/src/app/documents/[id]/PlanNeeds.tsx`, `apps/meridian-web/src/lib/needs.ts`, `apps/meridian-web/src/lib/needs.test.ts`
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx` (the panel near the top for a plan; the `Needs` row in each work order; `Needs` in the "Go to" line), `apps/meridian-web/src/app/documents/ProjectCrumb.tsx` (a `Plans` link for a plan), `apps/meridian-web/src/lib/readable.ts` (`typeName`)

**Interfaces:**
- Consumes: Task 4's `DocumentDetail.needs` (generated types).
- Produces, in `needs.ts`: `workOrderRange(ids: string[]): string` (`["WO-PRI5-01","WO-PRI5-02","WO-PRI5-03","WO-PRI5-04"]` → `"WO-PRI5-01 to 04"`; non-consecutive → comma list), `needLine(n: NeedOut): string` (gap rows read the gap words).

- [ ] **Step 1: Write the failing tests** in `needs.test.ts` (`workOrderRange` consecutive, gaps, one item; `needLine` for a gap) and in `readable.test.ts`: `typeName("plan") === "plan"`, `typeName("low-level-tdd") === "low-level TDD"`, `typeName("prd") === "PRD"`.
- [ ] **Step 2: Run them to verify they fail** — `cd apps/meridian-web && pnpm test`.
- [ ] **Step 3: Implement** to the mockup `plan-page.png`, with impeccable (the house panel, table, tags; DESIGN.md). `typeName` upper-cases only the acronyms `prd`, `frd`, `tdd`.
- [ ] **Step 4: Verify**: `pnpm test && pnpm typecheck && pnpm lint`; then `impeccable shot` of a plan page (trial DB `meridian_t7plan_test` on port 8003) at 1440x900 and 390x844 and fix what the render shows.
- [ ] **Step 5: Commit** — `git commit -m "feat(web): the plan page shows what each work order needs from other components"`

---

### Task 6: The Plans page

**Files:**
- Create: `apps/meridian-web/src/app/projects/[id]/plans/page.tsx`, `apps/meridian-web/src/lib/depmap.ts`, `apps/meridian-web/src/lib/depmap.test.ts`
- Modify: `apps/meridian-web/src/app/projects/[id]/page.tsx` (the Plans step's link and the Plan column header link to `/projects/{id}/plans`), `apps/meridian-web/src/app/globals.css` (a `.depmap` block)

**Interfaces:**
- Consumes: Task 4's `ComponentsOut`.
- Produces, in `depmap.ts`: `type Box = { id: string; x: number; y: number; w: number; h: number }`, `type Arrow = { from: string; to: string; d: string; cycle: boolean }`, `layout(components: {id: string; step: number | null}[], edges: [string, string][], cycles: string[][]): { boxes: Box[]; arrows: Arrow[]; width: number; height: number }` — one column per step (a component with no step goes in a last column marked by the page), rows keep the given order; an arrow from the needed box to the needer box; `cycle` true for an edge of a cycle.

- [ ] **Step 1: Write the failing tests** in `depmap.test.ts`: each box's column equals its step; no two boxes overlap for 15 components in 6 steps; every box is inside `width`/`height`; an edge of a cycle has `cycle: true`; a component with `step: null` still gets a box.
- [ ] **Step 2: Run them to verify they fail** — `pnpm test`.
- [ ] **Step 3: Implement** the page to the mockup `plans-page-map.png` and the spec's "The Plans page" (head, lead, cycle row first, the map, `Before the work can start`, the plans list, the phone list), with impeccable. A project with several TDDs shows one map per TDD under its title.
- [ ] **Step 4: Verify**: `pnpm test && pnpm typecheck && pnpm lint`; `impeccable shot` of `/projects/<trial prd>/plans` at 1440x900, 1024x768 and 390x844; fix what the render shows.
- [ ] **Step 5: Commit** — `git commit -m "feat(web): the Plans page of a project: a dependency map in build steps"`

---

### Task 7: The docs and the version

**Files:**
- Modify: `docs/components/plan.md` (status; §5.4 built; §8 the scenario-check limit goes), `docs/RUNBOOK.md` (the new checks and the two pages), `apps/meridian-web/DESIGN.md` (the dependency map component), `apps/meridian-web/.impeccable/surfaces/src-app-projects-id-page-tsx.md` (the Plans page as a related target), `CHANGELOG.md`
- Modify: `packages/meridian-core/pyproject.toml` (0.4.0), `apps/meridian-cli/pyproject.toml` (0.4.0), `apps/meridian-web/package.json` (0.4.0), `apps/meridian-api/pyproject.toml` (0.3.0), `uv.lock`

- [ ] **Step 1: Write the docs** to the built state (each sentence true of the code).
- [ ] **Step 2: Bump the versions**; CHANGELOG `## [Unreleased]` → `## [0.4.0] - 2026-12-03` with a new empty `## [Unreleased]` above it; `uv lock`.
- [ ] **Step 3: Run the gate** (controller): `env -u MERIDIAN_TEST_DSN scripts/check.sh` and pre-commit, chained with the commit.
- [ ] **Step 4: Commit** — `git commit -m "docs: dependencies across components are built; release 0.4.0"`

## Known issues (from the spec)

- A low-level TDD change can create a work-order cycle across two plans with no plan save; it shows at the next save of one of the plans.
