# Dependencies across components

Status: draft for the owner's approval, 2026-12-03.

## Why

A plan today is checked only against itself. A work order of one component can call an
operation that another component builds, and nothing tells the owner that it must wait for
that component's work order. When the work orders run (a later step), they must start in the
right order, and the owner cannot work that order out by hand from many plans. A cycle
between components (A calls B, B calls A) is a design fault that no check finds today.

`docs/components/plan.md` §5.4 designed this and put it after the first slice (owner decision
4, 2026-12-01). The first slice is built. Owner, 2026-12-03: build it now.

Example from the trial project (8 components, 3 plans): the Draft runner's work order
WO-PRI3-01 calls `CON-PRI-04.convert`, which the Converter adapter's WO-PRI4-01 builds, and
operations of the Authoring service, which WO-PRI5-01 to 04 build. The data also shows a real
gap: the Draft runner calls `CON-PRI-05.render_markdown`, and no flow of the Authoring
service implements it.

## Goals

1. **`provider` on a TDD contract:** the component that provides the contract. The other
   parties use it.
2. **A component cycle is a blocking finding on the TDD.** "Component A uses B" when A is a
   party of a contract that B provides. A cycle in that graph fails a code check of the TDD.
3. **A flow cycle across low-level TDDs is a blocking finding** on the low-level TDD whose
   save closes it: a flow of A calls an operation that a flow of B implements, and a chain of
   such calls leads back to a flow of A.
4. **The needs of each work order** are computed from the design: the work orders of other
   components that build what this work order calls, or "component B has no plan yet", "no
   low-level TDD yet", or a gap ("no flow of B implements X").
5. **A work-order cycle across plans is a blocking finding** on the plan whose save closes
   it.
5a. **An operation that a component provides needs a flow that builds it:** a blocking finding
   on that component's low-level TDD (owner, 2026-12-03).
6. **The build order of the components** (steps): a component with no need is in step 1; a
   component is one step after the last step it needs.
7. **The pages show it** (owner, 2026-12-03, designed with impeccable):
   - the plan page: a panel "What this plan needs from other components" and a "Needs" row
     in each work order;
   - a new Plans page for the project: a dependency map (owner's pick: layout B).
8. **The docs show what is built**, and the minor version goes up at the end (owner,
   2026-12-03).

## Non-goals

- A need never blocks anything (owner, 2026-12-03: "show only"). A plan can be ratified
  while a component it needs has no plan.
- Running work orders, tickets, the issue tracker, merged state of a work order.
- Stored dependencies or a project graph table (approach 1, below).
- Changes to plans that are already ratified: they are not checked again.

## Anti-goals

- A dependency that is wrong or out of date. Everything is computed from the documents at the
  time it is read or checked.
- A finding that a model decides. All of this is code (NFR-4).
- A map that becomes unreadable: the map must stay legible at 15 components.

## Approaches (owner chose 1, 2026-12-03)

1. **Compute when read, check at save (chosen).** The API computes needs, the order and the
   map from the documents each time a plan or the Plans page is read. The cycle checks run as
   code checks at save, as the other checks do. Nothing is stored, so nothing goes stale.
2. Store each plan's needs at save time. Rejected: a plan's needs go stale when another plan
   changes.
3. A project graph kept by a background job. Rejected: a table, a job and failure cases for
   4 to 10 components.

## The design

**Declaration v25** (a copy of v24 with these changes; ratified documents keep their version):
- TDD `contracts` item: `provider`, a ref to `components`, not required by the field. Guidance:
  "the one component that provides the contract: for an API or a schema, the party whose flows
  implement its operations; for an event, the component that emits it. The other parties use
  it. Leave it empty when the provider is an existing system named in `others`."
- Checks (my calls after the builder check, 2026-12-03):
  - `provider-missing`: a contract with two or more components in `parties` has no `provider`
    (a contract whose provider is an existing system has one component party and needs none);
  - `provider-not-party`: `provider` is not one of the item's `parties`.
- Events (owner, 2026-12-03): the provider of an event is the **emitter**. The emitter
  publishes and does not wait for a subscriber, so an event is the normal way to break a
  cycle. The flows model an event as today: the emitter's flow `calls` the event's operation,
  and a subscriber's flow `implements` it. So for an event the need runs the other way from an
  API (below).

**Who provides a contract.** The TDD's `provider` when it is set. For a TDD written before
v25: for an API or a schema, a party whose low-level TDD has a flow that `implements` an
operation of the contract; for an event, a party whose flow `calls` it; else, when the
contract has two parties and one of them is known to use it, the other one; else unknown.
An unknown provider shows as "provider not known: set it in the TDD" and gives no edge.

**The direction of a need.** For an operation of an API or a schema contract, the flow that
`calls` it needs the flow that `implements` it. For an operation of an event contract, the
flow that `implements` it (the handler) needs the flow that `calls` it (the emitter). Every
graph below uses this one rule.

**The graphs** (pure functions in `meridian-core`, no I/O):
- Component graph (from the TDD): an edge from each party that is not the provider to the
  provider. Cycle → `component-cycle` finding on the TDD, naming the components in order.
- Flow graph (from the low-level TDDs of one TDD): an edge from each flow to each flow that
  it needs (the rule above). A cycle that passes through a flow of the saved
  low-level TDD and a flow of another component → `flow-cycle` finding on the saved document.
- Work-order needs (from the plans): work order X of A builds flows; each flow that those
  flows need (the rule above) is in component B; each work order of B's plan whose `builds`
  has that flow is a need of X. When B has no low-level TDD, no plan, or no flow that builds
  the operation, the need says so. Needs on the same component are
  not shown (`depends_on` covers them).
- Work-order graph: `depends_on` edges and need edges across all plans of the TDD. A cycle
  through a work order of the saved plan → `work-order-cycle-across` finding on the plan.
- Steps: the longest path in the component graph from a component with no need (step 1).
  With a cycle, the components of the cycle get no step and show in the cycle row.

**A provided operation needs a flow** (owner, 2026-12-03). A new check on a low-level TDD,
`operation-not-built`: for each contract whose `provider` is this component, each operation
has a flow that builds it: a flow that `implements` it (API, schema) or that `calls` it
(event). Blocking. It reads only the TDD, which the checks already read. This catches the real
gap of the trial project: the Authoring service provides `CON-PRI-05.render_markdown`, and no
flow implements it. It runs only when the TDD has `provider` (v25); for an older TDD the gap
shows on the plan panel and on the Plans page.

**The scenario check becomes exact** (my call: `scenarios.py` has a `shortcut:` that waits for
this field). `scenario-system-test` counts a component as one that this component calls only
when it is the `provider` of the contract (or, for a TDD with no `provider`, as today). A
low-level TDD saved after this can get a finding it did not get before; that is the check
doing its job. `plan.md` §8's known limit on this goes.

**Which documents a check reads.** A cross-component check reads the latest saved revision of
each other low-level TDD and plan under the same TDD, whatever its state. The service passes
them to the checks next to the ancestors that the checks read today.

**API** (`meridian-api`):
- `GET /documents/{id}` of a plan gets `needs`: for each work order its needs; for the plan,
  the needed components with their work orders, the operations, the plan state, and "needed
  by" (the components whose work orders need this plan).
- `GET /documents/{tdd_id}/components`: each component of the TDD with its step, its low-level
  TDD and plan (id, state, work-order count, items that wait), its needs and "needed by" at
  component level, the edges, and the cycles.

**The plan page** (`/documents/{id}` for a plan; mockup `2026-12-03-component-dependencies/plan-page.png`):
- a panel near the top, "What this plan needs from other components": a table of component,
  its work orders (links), through which operations, and the state of its plan; a gap row
  ("no work order", with the reason); "Needed by" under the table;
- in each work order, one more row "Needs" with links to the needed work orders and the state
  of their plan;
- "Needs" in the "Go to" line; the crumb gets a "Plans" link, and the type shows as "plan", not
  "PLAN" (fixes the bug that `plan.md` §6 names).

**The Plans page** (`/projects/{id}/plans`; mockup `2026-12-03-component-dependencies/plans-page-map.png`, the owner's pick):
- the head: "Plans" with the crumb "Projects / <project>", and what waits on the owner at the
  right, as the other project pages;
- a lead line: "N components in S build steps. P plans: r ratified, d draft. An arrow goes from
  a component to the ones that need it.";
- the map: one column per step, a box per component with its name and one state tag (no
  low-level TDD, no plan, plan draft or plan ratified, and items that wait); an arrow from each
  component to each component that needs it, so the arrows run left to right with the build
  (my call after the builder check: the mockup the owner picked draws them so). The box links to the plan, or to the low-level TDD when there
  is no plan. Code lays it out (SVG from a pure function: columns are steps, rows keep the
  order of the TDD); not mermaid, whose layout cannot keep the step columns;
- a cycle shows first, as a red row with words ("Cycle: A → B → A. Fix it in the TDD.") and
  the arrows of the cycle in the `you` red; with no cycle, a line "No cycle between the
  components.";
- **Before the work can start** (owner, 2026-12-03), after the cycle row: each open problem,
  with a link to the document where it is fixed: a cycle; a component with no low-level TDD,
  or with no ratified plan; an operation that no flow builds; a contract whose provider is not
  known. With none: "Ready: every component has a ratified plan, there is no cycle, and
  nothing is missing." Running the work orders (a later step) uses this list as its gate;
- under the map, the plans list: plan, state, work orders, needs;
- at 15 or more components the map stays readable: it scrolls sideways inside its box; on a
  phone the map is replaced by the same data as a list grouped by step.
- The project page links to it: from the Plans step of the step line (#139) and from the Plan
  column's header.

**The docs** at the end: `plan.md` (status, §5.4 built), RUNBOOK (the checks, the two
pages), DESIGN.md (the map component), the CHANGELOG, and the surface brief of the project
pages.

**The version** at the end: meridian-core 0.4.0, meridian-cli 0.4.0, meridian-web 0.4.0,
meridian-api 0.3.0; the CHANGELOG's `[Unreleased]` becomes `[0.4.0] - <date>`.

## Tests (each through the real path)

- A TDD whose contracts form A → B → A fails with `component-cycle` naming both; without the
  cycle it passes; `provider` outside `parties` fails; a contract with two component parties
  and no `provider` fails; a contract with one component party and an existing system passes.
- `scenario-system-test` with a `provider`: a scenario that needs a second user of a contract
  (not its provider) now fails.
- A low-level TDD save that closes a flow cycle with a sibling fails with `flow-cycle`; the
  sibling's earlier save did not.
- Events: A emits event E and B handles it, and B calls an API of A: no cycle; B's handling
  work order needs A's emitting work order, not the reverse. The same with E as an API call
  from A to B is a cycle.
- `operation-not-built`: a provided API operation with no implementing flow fails; a provided
  event with no emitting flow fails; with both built it passes; a TDD with no `provider`
  gives no finding.
- The "Before the work can start" list of the trial project names the `render_markdown` gap,
  the components with no low-level TDD and the plans not ratified; a complete project shows
  the "Ready" line.
- The needs of the trial example: WO-PRI3-01 needs WO-PRI5-01 to 04 and WO-PRI4-01, WO-PRI4-03;
  a component with no plan gives "no plan yet"; an operation with no implementing flow gives
  the gap.
- A plan save that closes a work-order cycle across plans fails; a need never fails a check.
- Steps: store and model in step 1, Authoring service in step 2, Draft runner in step 3 (the
  trial example, with providers set).
- The old TDD (no `provider`): the provider inference gives the edges the trial example needs.
- The map layout function: each component in its step column; no two boxes overlap.
- The pages: the plan panel and the Needs rows render the computed data; the Plans page shows
  the cycle row first (vitest on the lib functions; screenshots for the pages).

## Known issues (recorded, not designed for)

- A change to a low-level TDD can make a work-order cycle across two plans with no plan save
  and no flow cycle (work order X of A builds a flow that calls B, and Y of B builds another
  flow that calls back into a flow that X builds). The cycle is reported at the next save of
  one of the two plans. Low probability: a cut like this is rare, and the map shows it.

## Order of work

On branch `feat/component-deps` from `main`. The link from the Plans step needs #139 on `main`;
if #139 is not merged when the pages are built, the link goes in after a rebase.

## Left to the builder

- The exact JSON shapes of `needs` and `/components`.
- The names of the pure functions and the module they live in.
- The SVG geometry of the map within the house look (DESIGN.md).
