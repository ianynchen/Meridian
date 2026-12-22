# The integration plan

Status: draft for the owner's approval, 2026-12-06. Ticket MERIDIAN-131, a child of MERIDIAN-118.
It is blocked by MERIDIAN-130 (the work queue, built in PR #141) and it blocks MERIDIAN-132 (the
review of all plans together).

## Why

A component plan proves its component alone, or with the components that it calls. A test that
needs a component which calls this one is a system test, and it does not belong to the component
(plan §5.6). Today such a test lives only as an advisory finding on the TDD's key flow, and a
criterion in `proven_elsewhere` of a low-level TDD has no test anywhere. Nothing makes sure that
each key flow of the TDD runs end to end through the real components.

The integration plan is the place for these tests. It is written after the component plans, and
its work orders run after the component work orders that they wait for.

Example (the trial project, as if its 8 plans were ratified): the TDD has 8 key flows, from
`FLOW-PRI-01` "Start an import" to `FLOW-PRI-08` "Get the original file". The Converter adapter
puts `AC-PRI-005.3` ("the model provider returns only errors: the import shows failed, and no
draft is visible") in `proven_elsewhere`, because the converter proves no part of it alone. No
component tests it today. In the integration plan, scenario `SYS-PRI-04` tests it through the
API, the draft runner, the converter, the authoring service and the document model, and
integration work order `IWO-PRI-02` builds that test after `WO-PRI3-05` and `WO-PRI5-07`.

## Owner decisions

From MERIDIAN-118 and MERIDIAN-131:

- An agent writes the integration plan in its own run. The run starts only by a button that the
  owner presses; it never starts by itself.
- The button is on only when every component of the TDD has a ratified plan.
- It is a document of its own. The component plans stay ratified: the integration plan changes
  none of them.
- Code checks that each key flow of the TDD has an integration work order.

From the brainstorm of 2026-12-06:

- **B:** the integration plan holds written-out **System Scenarios**. Each one gives the key flows
  that it proves, the criteria that it covers, the components that it needs, its steps and the
  expected result. **Integration work orders** prove them.
- The agent names the **waits** of each integration work order. A blocking code check verifies
  that the waits, with what they need in turn, build each operation that the scenarios of the
  work order use. The work queue (MERIDIAN-130) places each integration work order after its
  waits.
- **Approach 1:** a new document type, `integration-plan`, under the TDD. It uses the machinery of
  a component plan: the agent run with its repair loop, the code checks, the review, the items,
  Ratify and the plan page.

## Goals

1. A section "Integration plan" on the Plans page, with the button "Write the integration plan".
   The button is off, with the reason, until every component has a ratified plan. A press shows a
   confirmation in the page first.
2. The run writes a short summary, the system scenarios and the integration work orders.
3. Code checks the plan (§ The checks). Each failed check goes back to the agent in the repair
   loop, and each one stops Ratify.
4. The review reads the plan with its own criteria. The owner answers its items and ratifies it,
   as for a component plan.
5. The work queue holds the integration work orders, in waves after their waits.
6. "Before the work can start" says that the integration plan is not written or not ratified,
   until it is ratified.

## Non-goals

- The execution of an integration work order, and the test code itself.
- A change of a component plan by the integration plan. A gap that the integration plan finds in
  a component (an operation that no work order builds) is a finding on that component's
  low-level TDD or plan, as today.
- The review of all plans together (MERIDIAN-132).
- A Clarifications section in the integration plan. Its questions go to the TDD as findings, as a
  component plan sent them to its low-level TDD before plan-clarifications.md. Add it when a trial
  shows the need.
- More than one integration plan for a TDD.

## Anti-goals

- The run starts without the button, or while a component has no ratified plan.
- A component plan changes, or loses its ratification, because of the integration plan.
- A model decides if a wait is enough. Code decides; the review only adds items.

## The document

Declaration **v26** adds the type `integration-plan` ("integration plan" on the page): parent
`tdd`, created from its parent, one for each TDD. Its title is "Integration plan". Its ids use the
TDD's prefix: `SYS-PRI-01`, `IWO-PRI-01`. No other type uses `SYS-` or `IWO-`.

Lane: it belongs: "the system tests of one TDD: one scenario for each key flow, and the work
orders that build them"; "which component work orders each system test waits for". It does not
belong: "a choice, a contract or a flow of the design" goes to the TDD; "a work order of a
component" goes to that component's plan.

| Section (id) | Content |
|---|---|
| Parent TDD link (`parent-tdd-link`) | The TDD. Filled by Meridian |
| Integration Summary (`integration-summary`) | One record, `role: gate`: `goal` (what the system can do when all integration work orders are done), `environment` (how the system runs for the tests: which components start, with which test data and which model provider), `checks` (the commands that run the system tests) |
| System Scenarios (`system-scenarios`) | A list, ids `SYS-{prefix}-NN` |
| Integration Work Orders (`integration-work-orders`) | A list, ids `IWO-{prefix}-NN` |

The section id is `integration-work-orders`, not `work-orders`, and the code finds it with its own
finder. So the code of a component plan (`work_order_section`, the queue's and #140's "first type
with a work-order section", check 7) never sees an integration plan, and needs no change.

A key flow is always a system test here, also when it crosses only two components (the web and
the API). The owner's rule "each key flow has an integration work order" decides it. A component
plan can also test a part of the same flow; that is not a duplicate, because the component test
runs that component alone or with the ones it calls, and the system test runs the whole flow.

| Field of a system scenario | Type | Content |
|---|---|---|
| `name` | text | A short name |
| `flows` | refs to `tdd.key-flows`, many, required, `covers` | The key flows that the scenario runs end to end. `covers`: each key flow is in one or more scenarios |
| `criteria` | refs to `frd.acceptance-criteria`, many | The acceptance criteria that the scenario proves |
| `components` | refs to `tdd.components`, many, required | The components that run, all real (no stand-in for a component in this list) |
| `given` | text, required | The start state |
| `steps` | text, required | What the test does, through the system's real entry (the web, the API or the CLI) |
| `expected` | text, required | The exact result that the test checks |

| Field of an integration work order | Type | Content |
|---|---|---|
| `title` | text, required | The title of its pull request |
| `goal` | text, required | What exists after it, in one or two sentences |
| `proof` | refs to `system-scenarios`, many, required, `covers` | The scenarios that it builds and that must pass after it. `covers`: each scenario is in one or more work orders |
| `waits` | text, many, required | The work orders of the component plans that must be merged first, by id (`WO-PRI4-02`). Text, because a document can refer only to its ancestors; code checks each id (I4) |
| `depends_on` | refs to `integration-work-orders`, many | The integration work orders that must be merged first |

With `covers` on `flows` and on `proof`, each key flow has a scenario, and each scenario has a
work order. So each key flow has an integration work order, as the owner asked, with no new code.

A work order id is unique in a project: a plan takes its prefix from its low-level TDD
(`PRI4`), and that prefix comes from the component (`COMP-PRI-04`). So a wait names a work order
with no plan id.

## The checks

Code decides if an integration plan can be ratified. Each check runs at the save of an owner's
edit (it refuses only a failure that the plan did not have before), in the repair loop of the run,
and at Ratify. The checks that read other documents read the latest **ratified** revision of each
low-level TDD and each component plan of the TDD.

| # | Check | How | New code? |
|---|---|---|---|
| I1 | Each key flow of the TDD is in `flows` of a scenario | `covers` on `flows` | No |
| I2 | Each scenario is in `proof` of a work order | `covers` on `proof` | No |
| I3 | Each id in `flows`, `criteria`, `components`, `proof` and `depends_on` exists | The reference check | No |
| I4 | Each wait is a work order of a ratified component plan of this TDD | New, `wait-unknown`: "IWO-PRI-01 waits for WO-PRI4-12, which is not a work order of a ratified plan of this TDD" | Yes, small |
| I5 | Each criterion in `proven_elsewhere` of a low-level TDD of this TDD is in `criteria` of a scenario | New, `criterion-not-proven`: "AC-PRI-005.3 (proven elsewhere by the Converter adapter) is in no system scenario" | Yes, small |
| I6 | **The waits are enough.** For each work order, take its waits and add, again and again, what they need: their `depends_on` in their own plan and their needs on other components (`work_order_needs` of #140). Each operation in `uses` of each flow of each scenario in `proof` must be built by a work order in that set | New, `wait-misses-operation`: "IWO-PRI-01 proves SYS-PRI-01, which uses CON-PRI-05.render_markdown; no work order in its waits, or in what they need, builds it". When no work order of any plan builds the operation, the text says so and names the provider's low-level TDD, as the queue's gap does | Yes |
| I7 | `depends_on` has no cycle | The cycle check of a component plan (check 5), made to work on this type too | Small |
| I8 | Each acceptance criterion of the FRD has a path to a work order: a system scenario names it, or a ratified plan of a component has a work order that proves a scenario of the component's ratified low-level TDD that names it (MERIDIAN-237, `trace.py`) | New, `criterion-no-path`: "AC-PRI-004.1 has no path to a work order: no ratified low-level TDD realizes REQ-PRI-004". A criterion that I5 reports gets no second finding | Yes |

"Built by a work order" is the rule of #140: the work order's `builds` holds a flow of the
provider's low-level TDD that implements the operation (for an event: that emits it). I6 takes the
operations as #140 takes them:

- An operation that an existing system provides (its contract has no `provider` and names that
  system in `others`, with no other component in `parties`) needs no work order. I6 skips it, as
  `operations_not_built` does.
- An operation whose provider is not known gives the text of #140's gap: "provider not known for
  CON-PRI-05; set `provider` in the TDD". The agent cannot fix it in this plan, so the run raises a
  finding on the TDD.

I4 to I6 read the **latest ratified** revisions, as the queue's build reads them
(`_queue_sources`), not the latest ones that `component_documents` gives.

I6 does not say that a wait is needed: an extra wait only makes the work order start later. The
review's `waits` criterion asks that question.

## The run

- The button "Write the integration plan" starts the child document if it does not exist, and
  then the plan run on it. It is refused unless the TDD's latest revision is ratified, the TDD's
  decisions are recorded, each component of the TDD has a plan whose latest revision is
  ratified, and the integration plan has no suggestion that waits on the owner. The refusal
  names each component that is not ready. (Amended at the final review, 2026-12-06: the
  decisions and the waiting suggestion were added, so the button and the run read one rule.)
- **The start rule is in `start_plan`**, for this type, not only in the new route. So the
  document page's "Write the plan" (`POST /documents/{id}/plan`) refuses the same way.
- The run is the plan run (verb `plan`, and its fix loop `plan-fix`), with the prompt note
  `integration-plan.md` in place of `plan.md`, chosen by the document's type. No new run verb.
  The parts of the plan run that are keyed by the verb today must take the type into account:
  the sections in the run's scope are Integration Summary, System Scenarios and Integration Work
  Orders (`_VERB_SECTIONS`, `_check_scope`); the repair loop gets I1 to I8 (`_plan_gaps` keeps only
  the coverage codes today, and `parts_for` gives nothing for a TDD's child); the fix loop, the
  parent-items prompt and the executor prompt get an integration-plan text where they name the
  low-level TDD.
- **No local question.** The integration plan has no Clarifications section. The run asks no
  owner question on the plan, and the plan-question parts (`plan-home`, the answers tail,
  `_plan_unrecorded`, `plan_waits`, the executor's `owner` pile) do not run for this type. A
  question or a gap is a finding on the TDD (`parent_item`), and the plan waits until it is closed.
- Its input, besides the TDD and the FRD that each run of a TDD's child reads: for each component,
  its `proven_elsewhere` entries, its integration scenarios that have `needs`, and its ratified
  plan's work orders (id, title, goal, `builds`, `depends_on`); and a table that code computes:
  for each operation that a key flow uses, the work orders that build it. With the table, the
  agent picks waits that I6 accepts.
- The prompt's rules: one scenario runs a key flow end to end through the real entry; a scenario
  that only one component needs is not a system test (that component's plan has it); each
  `proven_elsewhere` criterion is in a scenario; each work order waits for the fewest work orders
  that its scenarios need; one integration work order is one pull request.
- The repair loop gets each failed check of I1 to I8, as the plan run does for its coverage.
- A finding on the design goes to the TDD with `parent_item`, as a component plan's finding goes
  to its low-level TDD.
- When the run ends, the page shows the result line, as for a plan run.

## The review

The review run of a plan, with the criteria of the new type:

| Criterion | The question |
|---|---|
| `end-to-end` | Does each scenario run the whole of its flows, through the real entry and through each component in `components`, and not only a part of a flow that one component's plan already tests? Is `expected` a result that a test can check exactly? |
| `waits` | Does a work order wait for a work order that its scenarios do not need? That makes it start later. Does a scenario need a module or a data entity that no wait builds, which I6 cannot see? |
| `slice` | Is an integration work order one pull request? Does it build scenarios that have no part in common, so a reviewer could take one and reject the other? |
| `no-design` | Does the plan state a fact about the design that the TDD or a low-level TDD does not have, or one that disagrees with it? |

The rating pass, the explain session and the review-fix loop run as for a component plan. The
executor pass runs for each integration work order, with the TDD as its `parent` pile.

## The work queue

A build of the queue also reads the integration plan's latest **ratified** revision:

- Each integration work order is an entry. Its stored component is `integration` (not a `COMP-`
  id, so it cannot clash), and the page shows "Integration plan". Its needs are its `waits` and its
  `depends_on`. Its wave is 1 + the highest wave of its needs, by the same rule. It builds no
  module, so the module rule does not move it.
- It waits when a wait is waiting (the reason of today), or when a wait is not in the queue. For
  the second case `Waiting` gets a new kind, `wait-not-queued`, with the wait's id and its
  component, found by the id's prefix (`WO-PRI4-02` → the low-level TDD with prefix `PRI4`): "waits
  for WO-PRI4-02 of the Converter adapter, which is not in the queue (the plan is not ratified)" or
  "(the plan has no such work order now)".
- An integration plan that does not exist or is not ratified is in "Not in the queue", with its
  reason. The stored sources get the integration plan's revision, and the out-of-date notice
  covers it. A queue that was built before this change has no such key; a read takes it as "no
  integration plan at the build".
- Moves follow the same three rules.

## The pages

Designed with impeccable in the house look. Mockups: `2026-12-06-integration-plan/start.png`,
`plan.png`, `plan-phone.png` and `queue.png`.

**The Plans page.** A new section "Integration plan" after "Before the work can start" and before
"Work queue":

- A line under the heading: "The integration plan writes the system tests: one scenario for each
  key flow of the TDD, and the work orders that build them after the component work orders they
  wait for."
- Not every component has a ratified plan: "It can start when every component has a ratified plan.
  5 of 8 have one. Not yet:" with each component and its reason (`no low-level TDD`, `no plan`,
  `the plan is not ratified`). The button "Write the integration plan" is off, with "Off until
  all 8 plans are ratified." next to it as its accessible description.
- All ratified: the button is on. A press shows the confirmation in the page (not a modal), as
  the work queue's does: "Write the integration plan now?", "All 8 components have a ratified
  plan. An agent reads the TDD, the 8 low-level TDDs and the 8 plans, and writes the plan in one
  run. Code checks it, and a review reads it, as for a component plan.", "The run uses agent
  budget. A later change of a component plan can send the integration plan back to its
  checks.", and "Write it" / "Cancel".
- The plan exists: its link, its state tag, and "9 system scenarios · 4 work orders · 2 items wait
  on you". While the agent writes it, the line says "The agent is writing it"; while its
  suggestion waits, "A suggestion waits on you". Only when its Work Orders section is empty and
  nothing runs or waits (a run wrote nothing), the button shows again.
- "Before the work can start" gets one more line until the plan is ratified: "The integration
  plan is not written." or "The integration plan is not ratified.", with a link.

**The integration plan page.** The document page that exists, as for a component plan. One
addition: "Waits for" shows the waits grouped by component, the component's name first, each id a
link to its plan, and under them "and what these need, as the work queue shows". A key flow and a
component show their name first, then the id small and muted (DESIGN.md; `plan.png` leaves the
component's id out, and the page keeps it, owner 2026-12-07). A criterion that
came from `proven_elsewhere` shows "proven elsewhere by <component>" after its id; its link to the
FRD comes with MERIDIAN-132 (links to items in every document above). The crumb is
"Projects / <project> / Plans / integration plan".

**The work queue.** Integration work orders show in their waves with the component "Integration
plan", and in "Waiting" with their reason. The build line names the integration plan.

**The project page.** The Plans step is done only when every component plan and the integration
plan are ratified.

## What code changes

| Part | Change |
|---|---|
| Declaration | `v26.yaml`: the type, its sections, lane and review criteria |
| Child types | `AuthoringService.child_type` gives one type for each parent today. A TDD now has two child types: the per-component low-level TDD and the integration plan. `start_child` takes the type; the "one child" refusal counts only the children of that type; the title is "Integration plan", not the parent's title; `_STREAMS` gets the type (`design`); `insert_child` maps the new index's name to `ChildExists`, so a press at the same moment gives the refusal, not a 500 |
| Readers of a TDD's children | Two kinds, each with a test. **About components** (`component_documents`, `_queue_sources`, the `/components` route, the TDD page's components table, `projects.ts`): only the low-level TDDs. **About all children** (`_child_running`, the run lock; `_check_child`, the parent-change rule): the integration plan too. So the TDD cannot be ratified while the integration plan's run works, and a new TDD revision sends the integration plan back, as it does a low-level TDD |
| Checks | I4 to I6 in a new module next to `dependencies.py`; I7 made general. A finder of its own for the integration work orders (see § The document) |
| Runner | The prompt note `integration-plan.md`, the input above, the start rule in `start_plan`, the verb-keyed parts above. `_FIX_LOOP_TYPES` and `EXECUTOR_TYPES` get the type; the fix, parent-items and executor prompts get its text |
| Queue | `build_queue` reads the integration plan; the `wait-not-queued` kind; the stored sources' new key |
| Database | Migration `0032-integration-plan`: `integration-plan` in the document types, and a unique index on `parent_id` for that type |
| API | `POST /documents/{tdd_id}/integration-plan` starts it (makes it if needed, then the run); 400 with the refusal text. The `/components` reply gets the integration plan's id, state and counts. The document reply's `child_type` stays the per-component type. The regenerated `openapi.json` and `src/lib/generated/api.d.ts` |
| Web | The section on the Plans page, the line in "Before the work can start", the "Waits for" field, the queue's component name, the Plans step, the type name, the Plans crumb for the new type, the origin label of routed items from it, and the TDD page (no "Open the low-level TDD: Integration plan") |
| Tests of the declaration | `v26` in `PINS` of `test_declaration_freeze.py`, and `test_docmodel_v26.py` |
| Docs | RUNBOOK (the integration plan), `plan.md` (MERIDIAN-118: the integration plan is built; §5.6 "until the integration plan exists" is now true), DESIGN.md, the CHANGELOG, the version 0.5.0. Also the out-of-date status line in `docs/components/research.md` |

## Tests (each through the real path, test first)

- The declaration: a plan with no scenario for a key flow fails I1; a scenario in no work order
  fails I2.
- I4: a wait that is not a work order of a ratified plan, and one whose plan is not ratified.
- I5: a `proven_elsewhere` criterion in no scenario fails; in a scenario it passes.
- I6, on a fixture with the shape of the trial: a work order whose scenario uses
  `CON-PRI-05.render_markdown` and whose waits do not build it fails with the text; a wait that
  builds it through a `depends_on` or through a need on another component passes; an operation
  that no plan builds gives the "no work order of any plan" text.
- I7: a cycle of integration work orders fails.
- Child types: the start of an integration plan beside the low-level TDDs; a second start is
  refused; each reader of a TDD's children leaves the integration plan out.
- The start: refused while a component has no ratified plan, with the names, through the new
  route **and** through `POST /documents/{id}/plan`; allowed when all are ratified; the run gets
  the note `integration-plan.md` and the input table; a suggestion that writes System Scenarios is
  in the run's scope.
- I6 skips an operation that an existing system provides, and gives the "provider not known" text.
- The run lock and the parent-change rule: the TDD cannot be ratified while the integration
  plan's run works; a new TDD revision sends the integration plan back.
- The run's repair loop gets an I6 failure and the agent's next turn sees it.
- The queue: an integration work order is in the wave after its last wait; it waits when a wait is
  waiting; an integration plan that is not ratified is in "Not in the queue".
- The API: the start route, 400 texts, and the `/components` fields.
- The web: the lib functions for the section's state and the "Waits for" groups (vitest);
  screenshots at 1440 px and 390 px, checked against the mockups.
- One live run on a copy of the trial database, with the Claude subscription, outside CI: the
  number of repair turns, which checks failed at the first turn, and the cost.

## Known limits

- A component plan that is ratified again after the integration plan can break a wait (its work
  order is gone or changed). It shows at the integration plan's next Ratify, in a run, and in the
  work queue (the work order waits). It does not show on the integration plan's page before
  that. The same as MERIDIAN-127.
- I6 sees only the operations of the key flows. A scenario that needs a module or a data entity
  that no wait builds is for the review's `waits` criterion.
- The trial project has 3 plans, and only one is ratified. The live run needs the other plans
  written and ratified first, or a fixture project.

## Left to the builder

- The JSON shapes and the module names.
- How the verb-keyed parts of the plan run take the type into account, as long as the checks and
  the rules of each type run only on that type.
- The exact layout within the house look and the mockups.
