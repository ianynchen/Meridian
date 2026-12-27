# The plan stage, first slice

Status: the owner agreed to the design (2026-12-01). Built: the declaration and the code
checks, the plan run with its prompt, its API route and its button (§6), the review-fix
loop (§5.5), the executor pass (§5.3), and the web part: the plan page, the Plan column of
the project page, and the Plans step of the project's step line (2026-12-03). The
cross-component part of §5.4 is built (2026-12-06): `provider`, the checks, the needs, the
build steps and the Plans page. MERIDIAN-118 part 1, the work queue, is built (2026-12-06):
a stored, code-only order of the work orders of the ratified plans of one TDD, in waves, with
waiting reasons, moves by hand and a rebuild (spec:
`docs/superpowers/specs/2026-12-06-work-queue-design.md`; RUNBOOK "The work queue"). The
integration plan (part 2) is built (2026-12-06): the document type `integration-plan` (declaration
v26), the checks I1 to I8, the run, the review criteria, the work queue's entries and the Plans
page section (spec: `docs/superpowers/specs/2026-12-06-integration-plan-design.md`; RUNBOOK "The
integration plan"). Check I8 (MERIDIAN-237) finds each acceptance criterion with no path to a work order. Example: the FRD has REQ-PRI-004, and each of two low-level TDDs assumes that the other realizes it; the gate of the integration plan says `AC-PRI-004.1 has no path to a work order: no ratified low-level TDD realizes REQ-PRI-004`. The review of all plans (part 3, MERIDIAN-132; spec: `docs/superpowers/specs/2026-12-07-all-plans-review-design.md`) is built. The tickets part of the end step is built (2026-12-08, MERIDIAN-145, 0.9.0): "Make tickets" files each wave work order of the queue in Plane or GitHub (spec: `docs/superpowers/specs/2026-12-07-tickets-design.md`, Part 2; RUNBOOK "Tickets"). An independent review checked each
claim about the code of today against the code; §6 lists what must change.

Research and the owner's decisions: `docs/research/plan-formats.md`.

## 1. Why

A ratified low-level TDD says what one component is and how it works. A coding agent
cannot build all of it in one session, and a person cannot review all of it in one pull
request. The plan cuts the design into work orders: each one is one pull request, and
each one says how to know that it is done.

Owner decisions (2026-11-30): a work order is an item of a plan; one work order is one
pull request; a plan holds modules and no code. The build order is one thin slice from one
ratified low-level TDD to a merged pull request. This document is the first part of that
slice: the plan and its work orders. Tickets, systems and execution come after it.

The owner's experience from the trials: the prompt and the checks decide the quality.
§4 and §5 are the main parts of this document.

## 2. What the slice does

- A ratified low-level TDD gets a button **Start the plan**. It makes a `plan` document,
  the child of that low-level TDD.
- One agent run, the plan run, writes the whole plan as one suggestion: a short summary
  and a list of work orders.
- Code checks the plan (§5). A review run reads it with plan criteria, and one more
  session for each work order tests if a coding agent can build it (§5.3).
- The owner reads the work orders, comments, and ratifies the plan.
- The project page shows the plan of each component in its Plan column.

Not in this slice (tickets are built later: MERIDIAN-145): tickets and the issue tracker, the Systems list, the execution of a
work order, a learning step after the work, work orders that run at the same time, and
the dependencies between the work orders of different components (§5.4).

## 3. The plan document

A plan cites the design by id. It does not describe the design again. The low-level TDD
already has the flows (`LF-`), the contract details (`CD-`), the error handling (`EH-`),
the integration scenarios (`IS-`) with exact expected results, and the delta items
(`DELTA-`).

Declaration v17 adds the type `plan`: parent `low-level-tdd`, created from its parent.

| Section | Content |
|---|---|
| Parent link | The low-level TDD. Filled by Meridian |
| Plan summary | One record: `goal` (what the component can do when all work orders are done), `checks` (the commands that must pass in the repository after each work order). It has `role: gate`: code needs one gate section in each type, as the place of the tool-limit finding |
| Work orders | A list, ids `WO-{prefix}-NN` |

| Field of a work order | Type | Content |
|---|---|---|
| `title` | text | A short name. It becomes the title of the pull request |
| `goal` | text | What exists after this work order, in one or two sentences, in words that a reader outside the project understands |
| `builds` | refs, many | The modules (`MOD-`), data entities (`ENT-`), flows, contract details and delta items of the low-level TDD that this work order builds |
| `proof` | refs, many | The integration scenarios that must pass after this work order |
| `no_proof` | text | Why no scenario can pass after this work order. Only when `proof` is empty |
| `depends_on` | refs, many | The work orders that must be merged first |
| `follows` | refs, many | The Design Decisions of the low-level TDD that the work order must keep (a rule, a text, a limit) |
| `tier` | tag | `small`, `standard` or `complex`: how much the coding agent must still work out. It sets the model that starts the work order (v28) |
| `tier_reason` | text | One sentence for the owner: what decides the tier (v28) |

A plan has no Open Questions section and no Design Decisions section. A plan decides
nothing about the design. When the planner needs a fact that the low-level TDD does not
have, that is a finding on the low-level TDD. It goes there with `parent_item`. The
routing is general (it uses the document's parent), so it needs no new code. The item
becomes an open item on the low-level TDD. The low-level TDD keeps its state, and the
plan cannot be ratified while the item is open; a blocking routed item cannot be
deferred. The prompts of the plan (its run, its fix and its review) show the open items that the
plan raised there, and those that the owner rejected, deferred or overruled, with the owner's
reason. The plan raises such an item again only when the reason no longer holds for the current
text. The gate counts the open items only (MERIDIAN-222).

**After the first trial (2026-12-01): ids, not names.** The first plan of the Converter
adapter had the same contract detail and delta item in `builds` of 7 of its 8 work orders,
because the design holds six file formats in one contract detail. So `builds` did not show
the cut, the coverage check said little, and a work order could not cite the rules in
Internal Structure or the texts in Design Decisions. v18 gives each module (`MOD-`) and
each data entity (`ENT-`) an id. `builds` names them, with the `covers` rule: each module
and each entity is in a work order. `follows` names Design Decisions. The field `area` and
check 6 are gone. An item of a design that was saved before v18 gets its id at the next
save of that design; until then a plan cannot name it.

**The tier (v28, MERIDIAN-152).** The plan agent gives the tier; no code rule raises or lowers
it. The work queue copies it at the build. A component work order with no tier, or with a value
that is not a tier, is `standard` with no reason. An integration work order has no tier. The
owner can set another tier on a queue entry (`POST /documents/{tdd_id}/queue/tier`): a rebuild
keeps it while the work order is in the queue, and the plan's reason does not show beside it. A
choice that equals the plan's tier is no longer the owner's choice. The tier never changes a
wave, and a move never changes the tier. The executor pass (§5.3) does not see the tier, and a
change of only the tier makes no comment on a ticket.

## 4. The prompt

The plan run is a revise run with its own note, `plan.md`, as the low-level design run is
a revise run with the note `low-level-design.md`. It uses the same output shape, the same
repair loop and the same read tools. It has one phase and asks the owner nothing.

Each rule below comes from a problem that a trial showed. The table says which.

| # | Rule in the prompt | The problem it prevents |
|---|---|---|
| 1 | "You are the planner. You cannot ask anyone. A coding agent does each work order, and it cannot ask anyone." | The builder pass used these words and found real gaps. A planner that thinks it can ask leaves gaps open |
| 2 | "A plan adds no design. Do not decide a choice, a data shape, an error rule or a limit. When the low-level TDD does not say a thing that a work order needs, raise a finding on the low-level TDD with `parent_item`. Do not write the missing fact into the work order." | Trial 7: an agent made a choice with no word to the owner, and later documents were built on it |
| 3 | The cut rule as a test, with one good and one bad example (below) | A rule with no example was read in different ways in each run |
| 4 | The steps of the work, in order (below) | A design round that had no order asked the case before the class, and later answers cancelled earlier ones |
| 5 | "Write no code, no file path and no line number. Name a module by its id in `builds`." | Paths go stale, and a plan with code is a second design |
| 6 | "`goal` says what exists after the work order. Use the words of a reader outside the project. Put ids in `builds`, `proof` and `depends_on` only." | The owner could not read a line that was a list of ids (MERIDIAN-102, MERIDIAN-106) |
| 7 | "Do not return an empty plan. When the low-level TDD cannot be cut, raise the findings that say why." | 10 of 44 answer runs of trial 7 changed nothing and said nothing |
| 8 | "Make one suggestion. Put every work order in it." | The low-level design run has this rule, because a plan in parts cannot be checked |
| 9 | The list of the checks that code runs (§5.1), in the prompt: "Code runs these checks on your plan. Check each one before you answer." | A repair turn costs a full turn. A model that knows the check passes it at the first attempt more often |
| 10 | "Build each item in full. Do not make an item smaller. Do not write 'first version', 'simplified', 'for now' or 'later' in a goal. When one item is in two work orders, each goal says which part it builds." | Not from a trial. GSD, Compound Engineering and gstack have this rule, and GSD's checker always blocks on it. Our coverage check sees a dropped id, not a weakened item |
| 11 | Two tests for the size: split when a reviewer could reject one part and approve the other; join when neither part has a scenario that passes alone | Not from a trial. superpowers and GSD have these tests. We have no size number yet (§5.1) |
| 12 | A goal is a result, not an activity, with a bad example ("Implement the renew flow") | Not from a trial. GSD: a goal is "outcome-shaped, not task-shaped" |
| 13 | The part "Decisions in force" (`decisions-apply.md`) in the first prompt of a plan run, of its fix and of its review, with the decisions of the low-level TDD's scope. An item of the design that does not obey a decision is a fault: a finding on the low-level TDD with `parent_item` (MERIDIAN-222) | A plan that is built on a design that breaks a decision goes to a coding run |

Rules 10 to 12 come from the comparison, rule by rule, with the planner and plan-check
prompts of GSD, superpowers, gstack, Compound Engineering and Spec Kit (owner ruling,
2026-12-01: these are industry practice; we deviate only with a reason).
`docs/research/plan-formats.md` §8 has the comparison, and each rule that is not taken
yet. A rule is left out or done later only with a very good reason and the owner's consent
(second ruling, 2026-12-01). When a plan of a trial is bad, look there first.

**The cut rule in the prompt.**

> One work order is one pull request. A reviewer can approve it alone, and after it at
> least one scenario passes that did not pass before. A work order is a slice through the
> component, not a layer of it.
>
> Good: "The adapter converts a Markdown file: the convert flow for Markdown, the contract
> detail of convert, and the scenarios of a Markdown file." After it, a Markdown file
> converts.
>
> Bad: "All data classes of the adapter." No scenario passes after it. It is a layer.
> Put each data class in the work order of the first flow that uses it.

**The steps in the prompt.**

1. Read the low-level TDD and list its scenarios, flows, contract details and delta items.
2. Find the first slice: the smallest set of flows that makes one positive scenario pass
   from end to end. That is work order 1.
3. For each work order after it: add the flows and contract details that make the next
   group of scenarios pass. Put a negative scenario and a boundary scenario in the work
   order that builds the flow that they test. Put a `rule` scenario in the work order that
   builds the state or the total that it is about.
4. For each work order, write `depends_on`: the work orders that build what its scenarios
   need.
5. For each work order, write in `builds` the modules and data entities that it makes, and
   in `follows` the Design Decisions that it must keep.
6. Run the checks of §5.1 on your plan. Correct it. Then answer.

Code also checks three of these rules, so they do not depend on the model: rule 7 (an
empty output is a finding, as for a design round), rule 8 (more than one suggestion is a
finding) and "asks or writes" (an output with a question item and a suggestion is a
finding; [plan-clarifications.md](plan-clarifications.md) §8 replaced "asks nothing"). The
plan run can change only the Plan summary, the Clarifications and the Work orders (the
scope check of a verb).

The list of rule 9 is not written by hand. The declaration's check description
(`describe_checks`) already generates the list of checks for the prompt of each type. The
new checks join it, so the prompt and the code cannot differ.

The system prompt has the format instructions that the declaration generates, as for each
document type. The prompt file has a version and a hash, as each prompt file has
(`docs/components/prompt-versions.md`), so a run records which text made it.

**Words.** The prompt is written in ASD-STE100, as the other prompts are, and it tells the
agent to write `goal` and `title` in the same way (the shared `ste.md` rules).

## 5. The checks

Code decides if a plan can be ratified. A model's opinion raises items; it does not open
or close the gate.

### 5.1 Checks by code

Each failed check goes back to the agent in the repair loop of the plan run, and each one
stops Ratify. One point needs care: a coverage gap (checks 1 and 2) stops only Ratify
today, and the repair loop does not see it. The extraction run of an FRD has the same
need and runs the coverage check in its own submit. The plan run does the same, so the
agent gets "no work order builds flow LF-PRI4-03" in the same run.

On an owner's edit, a failed check refuses the save, and only for a failure that the plan
did not have before.

| # | Check | How | New code? |
|---|---|---|---|
| 1 | Each flow, contract detail and delta item of the low-level TDD is in `builds` of one or more work orders | The declaration's `covers` rule on the `builds` field. It works for a parent's sections and for more than one target (the TDD's `nfr-conformance.nfr` uses it so today) | No |
| 2 | Each integration scenario is in `proof` of one or more work orders | `covers` on the `proof` field | No |
| 3 | Each id in `builds`, `proof` and `depends_on` exists | The declaration's reference check | No |
| 4 | A work order has a `proof`, or a `no_proof` with text; not both | A new check: one of two fields | Yes, small |
| 5 | `depends_on` has no cycle, and no work order depends on itself | The self case is the `ref-self` finding that exists. The cycle is a new check: a walk of the dependency graph | Yes, small |
| 6 | (removed in v18) Each module and each data entity is in `builds` of one or more work orders | The `covers` rule of check 1, since v18 gives them ids | No |
| 7 | **The proof can pass when the work order is done.** For each scenario in `proof` of a work order, code finds what the scenario needs. Each need must be in `builds` of this work order, or of a work order that it depends on (directly or through others) | A new check. A scenario cites contract details and error items. An error item needs one flow that has an ending which `handles` it. A contract detail needs itself, and one flow that `implements` or `calls` one of its operations. The dependency walk of check 5 gives what is built | Yes |
| 8 | The plan is for the ratified revision of its parent | The parent-change rule that each child document has: a changed parent sends the plan back to draft | No |

Check 7 is the one that the other systems do not have. Meridian can have it because the
low-level TDD already has the links: a scenario names the error items and the contract
details that it tests, a flow ending names the error item that it handles, and a flow
names the operation that it implements. Example: scenario `IS-PRI4-07` cites the error
item "the file is too large", and the ending "too large" of flow `LF-PRI4-02` handles that
item. If the work order with that scenario in `proof` does not build `LF-PRI4-02`, and no
work order before it does, the scenario cannot pass after it. Code finds this with no
model.

The need is "one flow", not "each flow" (changed at the build, 2026-12-01). Two flows can
call the same operation, and a scenario tests one of them. With "each flow", the check
would refuse a correct plan, and the planner could only pass it with larger work orders.
So check 7 finds a proof that cannot pass; it does not show that a proof will pass.

A scenario does not name a flow directly, and its `contracts` and `errors` fields are not
required. So check 7 says nothing about a scenario that cites neither. The declaration
makes each contract detail and each error item appear in one or more scenarios, so the
hole is a single scenario, not a whole part of the design. The review's `order` criterion
covers it.

**The size of one work order** (owner decision 2026-12-01, v19). Two things are apart:

- The number of work orders in a plan has no limit. A component can be one microservice
  and need ten work orders or more.
- One work order builds at most 3 modules of Internal Structure (the `MOD-` ids in
  `builds`), or its `goal` says why it cannot be smaller. One work order is one session of
  a coding agent and one pull request. A reason is allowed because the first work order
  must build the frame of the component before one scenario can pass.

The plan prompt has the rule, and the review criterion `size` checks it as a blocking
question: is the work order over the limit, and if yes, is its reason true? A model
judges the reason, so this is a review question and not a code check. The number 3 is a
start value from the other systems (GSD: 2 to 3 tasks for a plan; gstack and Compound:
more than 8 files or 2 new classes stops the unit). In the second trial run, the first
work order of the Converter adapter had 5 modules, 3 data entities and 8 scenarios, and
nothing stopped it. The value changes when more plans give data.

### 5.2 Checks by a model: the review

The review run of a plan is the review run that exists, with the plan's criteria in the
declaration. The review reads the plan and its low-level TDD.

| Criterion | The question |
|---|---|
| `slice` | Read the fields, not only the title. After each work order alone, with the ones it depends on, can its `proof` pass? Is a work order a layer (only data classes, only tests, only set-up)? Is it too large (a reviewer could reject one part and approve the other) or too small (no scenario passes without another work order)? |
| `full` | Does a `goal` or a `no_proof` make an item of `builds` smaller than the low-level TDD writes it (a first version, a simplified case, a part left for later that no work order builds)? When one item is in two work orders, does each goal say its part, and do the parts make the whole? A reduced item is blocking. Is each goal a result, not an activity? |
| `whole` | Does a behaviour of the low-level TDD have no work order? Look at the parts with no ids: Internal Structure, Data Model, NFR Conformance, Risks |
| `no-design` | Does the plan state a fact about the design that the low-level TDD does not have, or one that disagrees with it? |
| `order` | Does a work order need something that only a later work order builds, which check 7 cannot see (a module, a data entity)? |

The rating pass and the explain session run as for each review. The completeness pass and
the owner brief do not run for a plan: a plan is short.

### 5.3 The executor pass

Built (2026-12-01). This check tests the hand-off before any code is written.

Meridian has this check one level up: the builder pass. On the first review of a low-level
TDD, a builder run takes the planner's role and lists each question that it would have to
guess. The review then sorts each question into a pile, and code checks the sort.

For a plan, the same mechanism runs for each work order, with the coding agent's role:
"You must build this work order. You cannot ask anyone. List each question that you would
have to guess."

- When the owner starts a review of a plan, a `builder` run comes first
  (`DraftRunner.run_executor`). It opens one session for each work order, all at the same
  time (`_Passes.executor_pass_on`, prompts `executor-system.md` and `executor.md`).
- A session gets what the coding agent will get: its work order, the plan summary, the work
  orders that it depends on (with what each built), and the design with the items that the
  work order names in full; each other item of the design is one outline line, and the
  session can read it with the read tool. It does not get the other work orders.
- A session that gives no list (two failed turns, or its time cap) does not stop the
  review: the run records that work order under `failed`.
- The review that follows sorts each question (prompt `review-executor.md`), and code checks
  the sort, as for a builder pass:
  - `answered`, with a quote that code finds in the documents: no item.
  - `asked`: an item of the plan asks the same thing already. The entry names the item,
    code checks that the plan has it, and no item is raised (MERIDIAN-121).
  - `agent-call`: any reasonable call gives a correct build, and nothing outside the work
    order depends on it. Code puts all calls of one review on one advisory item, the list
    "The agent's calls". When the owner accepts the list, code writes each call as a
    clarification and names it in `keeps` of its work order
    ([plan-clarifications.md](plan-clarifications.md) §8).
  - `owner`: no document answers it, and a wrong call can make the build wrong. It is a
    gap. Code raises a blocking question item on the work order, with the proposed call and
    the home of the answer. The owner's answer becomes a clarification
    ([plan-clarifications.md](plan-clarifications.md) §8). The plan cannot be ratified
    while the question is open, and the design is not opened.
  - `parent`: the design has a fault (two items that do not agree). The entry names the
    item of the low-level TDD (`parent_item`), and code raises a blocking finding on that
    item. The plan cannot be ratified while it is open.
- Then the review-fix loop runs (§5.5).

Two differences from the first design of this section, with the reasons:

- The pile `agent-call` stays. The first design had only `answered` and `parent`. Without
  `agent-call`, each small free choice of the coding agent (the name of a helper) would be a
  blocking finding on the design.
- The pass runs before a review that the owner starts, not before each review of the fix
  loop. One loop can have four reviews; a pass before each one would cost four sessions
  for each work order. After a fix, the owner's next Review runs the pass again.

Not built: the item "cite this block" for an `answered` question whose quote is in a block
that the work order does not name. The coding agent has the read tool over the whole
design, so the build does not depend on it.

Cost: one session for each work order, at each review that the owner starts.

### 5.4 Dependencies

Owner rulings (2026-11-30): a cycle of dependencies is checked at design time, not in the
plan. A thing that does not exist yet is a task of a plan, also when it is not code (a
table, a configuration key). Nothing that the design adds can be left out.

**Inside one plan.** The planner writes `depends_on`. Checks 5 and 7 hold it.

**Across components.** Nobody writes it. Code computes it from the design, so it cannot be
wrong or old. The plan of one component can be written before the plan of another exists,
and a document can refer only to its parents, so a work order cannot name a work order of
another plan.

How code computes it. The low-level TDDs already hold the data:

- a flow has `implements`: the operation that this component builds;
- a step of a flow has `calls`: the operation of another component that it uses.

1. Take work order X of component A. `builds` gives its flows.
2. Each step of those flows that has `calls` gives an operation, for example
   `CON-PRI-04.convert`.
3. Find the flow, in the low-level TDD of another component, whose `implements` is that
   operation. That gives component B and a flow of B.
4. In B's plan, find the work order Y whose `builds` has that flow.
5. X needs Y. When B has no plan yet, X needs "component B, no plan yet".

Trial 7 shows that the data is there: the Converter adapter implements `CON-PRI-04.convert`
and calls nothing; the Draft runner calls `CON-PRI-04.convert` and operations of
`CON-PRI-05`; Meridian web calls the operations of `CON-PRI-01` and `CON-PRI-02`, which the
Meridian API implements.

Use of the result:

- A work order can start when each work order that it needs is merged. On a ticket, that
  is a "blocked by" link.
- The same data gives the order of the components. A component that calls nothing comes
  first. This is why the Converter adapter is proposed as the first component.

**A cycle is a design fault, found at design time.** Two levels:

- *The TDD.* A contract names its `parties`, but not which party provides it. v25 adds
  `provider` to a contract. Then code builds the graph "component uses component" from the
  contracts of one TDD, and a cycle is a blocking finding on the TDD, before a low-level
  TDD exists. The owner settles it in the design (for example, one operation moves to
  another component).
- *The low-level TDDs.* A cycle that only the flows show (flow 1 of A calls B, and the
  flow of B that it reaches calls back into flow 1 of A) is a finding on the low-level TDD
  whose save closes the cycle.

A plan can then assume that the order exists. If the computation of the order still finds
a cycle between work orders, that is a fault of a plan's cut, and code reports it on the
plan that closes it.

**A thing that does not exist yet.** One component owns each thing. The TDD says so for
data (`owns_data` of a component). The owner's plan has the work order that makes it.
Another component reaches it through an operation of the owner, and the rule above then
gives the dependency. Example: two components need a table, and the store owns the data.
The table is a work order of the store's plan. The two components call store operations,
so their work orders need that work order.

Code can only check that a plan covers what the design lists. So the design must list each
thing that it adds:

- The Architecture Delta of a low-level TDD is that list: "each change this component makes
  to the architecture". Check 1 already makes each delta item a part of a work order.
- v17 adds two values to the `kind` of a delta item: `data` (a table, a column, a file
  format) and `configuration` (a key, its type, its default). A new table or a new
  configuration key is then a delta item with an id, and no plan can leave it out.
- A work order that only makes such a thing has no scenario that passes after it. It
  uses `no_proof`, with the reason and with what shows that it is done (for example "the
  migration runs on an empty database and on a copy of the trial database").

A low-level TDD that was ratified before v17 can lack these delta items. The executor pass
then asks "where does this table come from?", and that is a finding on the low-level TDD.

The two new delta kinds are in the first slice, because they change what a plan must
cover.

**As built (2026-12-06).** Nothing below is stored. The needs, the steps and the map are
computed when they are read (`application/docmodel/dependencies.py`). A need never blocks a
save or a Ratify; a cycle and an operation that no flow builds do.

- *`provider`.* A contract of a TDD has `provider` (declaration v25): the component that
  provides it. It can be empty only when the contract has one component in `parties`; an
  existing system in `others` then provides it. The provider of an event is the emitter.
  A TDD with no `provider` (written before v25) gets none of the new checks. For its needs
  and its map, code infers the provider from the flows: the one party with a flow that
  builds an operation of the contract; else, for two component parties of which one is known
  to use it, the other one. When code cannot infer it, the need says "provider not known:
  set it in the TDD".
- *The direction rule.* All graphs use one rule. For an operation of an API or a schema
  contract, the flow that `calls` it needs the flow that `implements` it. For an operation
  of an event contract, the flow that `implements` it (the handler) needs the flow that
  `calls` it (the emitter).
- *Checks of a TDD.* `provider-missing` (two or more components in `parties`, no
  `provider`), `provider-not-party` (the `provider` is not one of the `parties`),
  `component-cycle` (a component needs itself through the contracts of other components).
- *Checks of a low-level TDD.* `operation-not-built` (an operation of a contract that this
  component provides has no flow that builds it) and `flow-cycle` (a flow of this document
  needs itself through a flow of another component). `flow-cycle` reads the other
  low-level TDDs of the same TDD, in their latest saved revision, whatever its state;
  `operation-not-built` reads only the TDD.
- *Check of a plan.* `work-order-cycle-across` (a work order needs itself through a work
  order of another plan, by `depends_on` and the needs).
- *What each check refuses.* All six refuse Ratify. A save refuses only a failure that is
  new. A ratified document is never checked again.
- *The needs.* `GET /documents/{id}` of a plan has `needs`: for each work order, the work
  orders of other plans that it needs (all of them, when a flow is split over several work
  orders), the operations they go through, and the components that need this plan. A gap
  says why: `no low-level TDD`, `no plan`, `no flow builds <contract id>.<operation>`, `no
  work order builds <flow id>`. `GET /documents/{tdd_id}/components` gives each component
  with its plan, its needs, its build step, the cycles and what is open.
- *The steps.* A component with no need is in step 1; any other is one step after the last
  step that it needs. A component in a cycle has no step.
- *The pages.* The plan page has the panel "What this plan needs from other components" and
  the row "Needs" on each work order. The Plans page of a project
  (`/projects/{id}/plans`) shows the map in build steps, the cycle, and "Before the work can
  start".
- *`scenario-system-test`* (§5.6) is exact: a caller of a contract calls its `provider`,
  and calls its `parties` only when no `provider` is set. It uses the direction rule: the
  handler of an event (a flow that implements it) calls the emitter, its `provider`.

### 5.5 The review-fix loop

Owner rulings (2026-12-01): after the review agent is done, a fix process addresses the
blocking findings; it works as GSD's does, with no Accept by the owner for each fix, and
the owner reviews after the automatic loop; the plan only for now; the fix run starts by
itself; the loop is built from parts that can be used again and put in another order.

What the other systems do (`docs/research/plan-formats.md` §8): the writer fixes, not the
reviewer; the fix is the smallest change for the named findings (GSD: "Surgeon, not
architect"); a new check follows each fix; a cap stops the loop and gives it to the person
(GSD: 3 rounds, and a stop when the count of issues does not go down).

The loop, after a review of a plan that the owner started:

1. Count the open blocking items on the plan that are not questions (a question waits
   for the owner). None: the loop is done, and the owner reads
   the plan. (Meridian has two ratings; "critical and major" is `blocking`. An advisory
   item stays for the owner.)
2. A **fix run** (verb `plan-fix`, prompt `plan-fix.md`) gets those findings. It makes one
   suggestion with the smallest change, says in its `reason` what it did for each finding,
   and raises a missing fact as a finding on the low-level TDD. It has each check of a plan
   run (§4, §5.1). When each finding is wrong, it returns no suggestion.
3. **Meridian applies the suggestion** as the engine, with no Accept. This is an exception
   to DEC-0020 (the owner accepts each suggestion), by the owner's ruling, and only for the
   suggestion of a `plan-fix` run. The save-level checks apply as for an Accept.
4. A **review** reads the new revision. It closes each finding that the text now answers,
   and it can raise new ones.
5. Back to step 1. The loop stops when the count of blocking findings did not go down
   since the review before, after 3 fix rounds, when a fix run changed nothing, or when a
   run failed. The last run then says why in its result line, and the owner decides.

The owner still ratifies. Each revision that the loop saved is in the history, with the
engine as its author and the fix run's reason.

**Parts.** `assistants/fix_loop.py` has the loop. It names no verb and no document type:
it gets its two runs as functions (fix, review), and the runner says for which document
types it runs (`_FIX_LOOP_TYPES`, the plan only). Each step is one method: the blocking
findings, the stop rule (`stop_reason`, a pure function), the apply, the mark on a run.
`run` holds only the order and the stop rules. A later loop for another document type, or
with another order of steps, uses the same parts.

Known limits: the round count lives in the running loop, so a restart of the server ends
the loop, and the owner's next Review starts a new one with a new count. A fix run cannot
reply on a finding; its reasons are in the `reason` of its suggestion.

### 5.6 A scenario that needs other components

From the first trial (2026-12-01): 18 of the 30 scenarios of the Converter adapter also
need the web, the API, the draft runner or the store. The planner put them in a last work
order that nobody can finish, and raised a blocking finding on the design.

The rule (owner, 2026-12-01): a test goes into a work order when every part that it needs
exists after that work order. A missing part that this component calls is a dependency:
the work order waits. A missing part that calls this component means that the test is a
system test: it does not belong to this component.

In v18:

- A scenario has the field `needs`: the other components that must run for it.
- Code checks the low-level TDD (`scenario-system-test`, `docmodel/scenarios.py`): each
  component in `needs` is one that this component calls. It calls a component when a step
  of one of its flows calls an operation of a contract that has that component as a party.
  Only direct calls count: a test through three components is a system test.
- The design prompt tells the agent to keep the part that the component proves alone, and
  to raise the system test as an advisory finding on the TDD's key flow. The review
  criterion `alone` checks that a scenario names what it needs.

**A criterion that this component cannot prove** (second trial run, 2026-12-01). The rule
"each acceptance criterion of a realized FR has a scenario here" was too strict: several
components realize one FR together, and each proves some of its criteria. Example: the
Converter adapter helps to realize the FR "a failed import shows its reason", but the
criterion "the model provider returns only errors" has no converter part. v18: Design
Summary has `proven_elsewhere`, a list of entries with the criterion and the reason. A
criterion in it needs no scenario here (`covers_except` on the scenario's `requirements`).
The review criterion `alone` asks if each reason is true. The count for the whole project
(each criterion has a scenario in some component, or a system test) is a job of the check
over all designs (MERIDIAN-118).

The integration plan (MERIDIAN-118, built 2026-12-06) is that place: each key flow of the TDD
has a system scenario there, and an integration work order that builds it after the component
work orders it waits for. A component plan still keeps a finding on the TDD for a system test it
finds. The work queue reads `needs` to make a work order of one component wait on a work order
of another (RUNBOOK "The work queue"); an integration work order waits on the ids in its `waits`.

## 6. What code changes

The generators of the declaration name no document type, so the template, the output
schema, the format instructions and most checks come from the declaration file alone. But the type
cannot be added as data only: some code names the document types.

| Part | Change |
|---|---|
| Declaration | `v17.yaml`: the type `plan`, its sections, its review criteria, `plan` as the child type of `low-level-tdd`; the lane text `goes_to: work-order` becomes `plan`; the delta kinds `data` and `configuration` (§5.4) |
| Checks | Checks 4 to 7 of §5.1, with tests, and in the generated check description. The coverage check in the plan run's submit |
| Service | `plan` in the stream table (`design`). The system parent link of a plan: the low-level TDD |
| Runner | The run verb `plan`: a revise run with the note `plan.md`, its scope (Plan summary, Work orders), and the three rules that code checks (§4). The builder run for a plan and for each work order, and the `parent` pile (§5.3). The plan's routed items in its own prompts, as for a low-level TDD |
| Review | No change to the task list. The builder sort gets the `parent` pile. The completeness pass and the owner brief already leave out a plan |
| Configuration | `plan` in the run verbs of the configuration |
| Review-fix loop | §5.5: `assistants/fix_loop.py`, the verb `plan-fix` with its prompt and migration `0028-plan-fix-verb`, `AuthoringService.apply_fix`, the page's poll mark `fix_loop_pending` |
| Database | Two migrations, each makes one list longer: the document types (`plan`, migration `0026-plan`, built) and the run verbs (`plan`, with the plan run). No new table. The document state view needs no change |
| API | The plan starts with the route that starts each child document (it exists). One new route starts the plan run |
| Web | The two buttons on a document page. The Plan column of the project page shows the plan and its state; the stage line counts the plans. The type name shows as "plan", not "PLAN" |

## 7. Measure

On a copy of the trial-7 database, for one ratified low-level TDD:

1. The plan run: the number of work orders, the number of repair turns, and which checks
   of §5.1 failed at the first attempt. Target: the plan passes all code checks in at most
   2 turns.
2. The executor pass: the questions for each work order, and how many are real (the
   driver reads each one).
3. The owner reads the plan for 10 minutes. Target: the owner can say what each work order
   builds and in which order, and asks no "what does this mean" question.
4. Cost and time of the plan run and of one full review.

The real test of a plan is the execution of its first work order. That is the next part of
the slice.

## 8. Known limits

- Check 7 sees only what a scenario cites, and a scenario can cite nothing (§5.1). A need
  that is not a contract detail or an error item (a module, a data entity) is for the
  review's `order` criterion.
- A design that was ratified before v18 has no ids on its modules and data entities until
  its next save. A plan of such a design cannot name them, and the coverage rule has
  nothing to ask for them.
- The first save of a design under v18 gives each module and each entity its id, so each of
  these blocks shows as changed one time, and a waiting suggestion that reads one of them
  is out of date.
- A plan that was saved under v17 keeps its `area` values as unknown keys. Make such a plan
  again. (Only trial databases have one.)
- An old flow cycle can make a cycle of work orders that a plan run cannot break. The run
  repairs up to its cap, and its message does not say why.
- On the map of a hub component (more than 5 lanes in one row gap, or more than about 7 arrow
  ends on one side of a box) the arrows overlap.
- A change of a low-level TDD can make a cycle of work orders across two plans with no save of
  a plan. A save of the plan does not show it (a save refuses only a new cycle). It shows at
  the plan's Ratify (refused, with the reason on the page) and in a plan run.
- A TDD written before v25 has inferred providers. After its next save it has the
  v25 checks, so it must set `provider` on each contract with two or more components in
  `parties` before its next Ratify, or Ratify is refused.
- The plan has no place for a question. A planner that needs a choice raises it on the
  low-level TDD, and the plan waits until that item is closed. That is slow, and it is the
  purpose: the design is decided in the design.
- The owner must then change a ratified low-level TDD to close the item. That sends the
  low-level TDD to draft and its plan with it, by the parent-change rule.
- `checks` is a field of the plan summary in this slice. The plan run takes the commands
  from the documents or from the rule files of the repository (its README, `AGENTS.md`), and
  writes "not given" when none names one. It belongs to the system's configuration when
  the Systems list exists.
- A plan run that raises only findings on the low-level TDD writes no plan. The run then
  says so in its result line, and **Write the plan** shows again.

## 9. Owner decisions (2026-12-01)

**Changed on 2026-12-01 (built, see its §8):** clarifying questions at plan time are allowed.
The rules "the planner cannot ask anyone" (§4, rule 1) and "a plan decides nothing; each gap
is a finding on the low-level TDD" (§3) are replaced. The design is
[plan-clarifications.md](plan-clarifications.md).

The owner agreed to each proposal:

1. The first component is the Converter adapter. It is a feature that the owner uses for
   tests only. The code that a coding agent writes for its work orders goes into a
   throwaway worktree, not into Meridian.
2. The executor pass is the builder run made general, with the `parent` pile (§5.3).
3. A work order names a module by its name, with check 6. Changed after the first trial
   (2026-12-01, "Build the two now"): a module and a data entity have ids, and `builds`
   names them (§3).
4. A TDD contract gets a `provider` field, and code checks a cycle at the TDD (§5.4). After
   the first slice.
5. A delta item can have the kinds `data` and `configuration` (§5.4). In v17.
