# The work queue

Status: draft for the owner's approval, 2026-12-06. Part 1 of MERIDIAN-118 (the end step before
development); the integration plan and the review of all plans are later specs, in that order.

## Why

The plans of a project are written one component at a time. Before development starts, the owner
needs one list: which work orders can start now, which can run at the same time, and which wait and
why. Today the owner must work this out by hand from many plans. PR #140 computes the dependencies
between components and between work orders; the queue turns them into an order.

Owner decisions (MERIDIAN-118, 2026-12-01): code puts the work orders of all plans in one order from
the computed dependencies; it marks the work orders that can run at the same time (no dependency and
no shared module); the owner can reorder by hand, and code refuses a move that puts a work order
before one that it needs; the order is stored in the queue, not in the plans, so a plan stays
ratified.

Owner decisions (2026-12-06):
- The queue is built on the plans that exist (B), not only when every plan is ratified.
- It is built only when the owner presses a button, with the consequences shown first (which
  components are not in it). It never changes by itself; a newly ratified plan enters at the next
  build.
- A rebuild keeps the owner's manual order where it is still valid, places the new work orders by
  the rules, and returns an impossible manual move to its computed place, with a note.
- Approach 1: a stored queue.

Example (the trial project, as if its three plans were ratified): the Converter adapter's 9 work
orders form 5 waves; the 13 work orders of the Authoring service wait for a low-level TDD of the
store and the document model; 7 work orders of the Draft runner wait for those; one Draft runner
work order waits for a flow that builds `CON-PRI-05.render_markdown`.

## Goals

1. A button "Build the work queue" on the Plans page builds the queue of one TDD from its ratified
   plans, after a confirmation that names the components not in it and why.
2. The queue holds each work order of those plans either in a **wave** or in **Waiting** with its
   reason.
3. The owner moves a work order one wave earlier or later; code refuses a move that breaks a need.
4. "Rebuild the work queue" applies the rebuild rule above.
5. The page says when the queue is out of date (a plan in it changed, or a component not in it got a
   ratified plan).

## Non-goals

- The integration plan and the review of all plans (later specs of MERIDIAN-118).
- Tickets, "blocked by" links, running a work order, a "done" state of a work order.
- A project record (the queue belongs to a TDD, as the map of #140 does).
- A history of builds and moves (only the current queue is kept).

## Anti-goals

- The queue changes without the button, or a move that breaks a need is accepted.
- A model takes part: the queue is code only (no agent budget).
- A plan is changed by the queue: plans stay ratified.

## Approaches (owner chose 1, 2026-12-06)

1. **A stored queue (chosen).** New tables hold the current queue of a TDD: each work order's wave,
   its place in the wave, whether the owner moved it, or its waiting reason, and the plan revision it
   came from. The build writes them; a move changes them; a read adds only the out-of-date notices.
2. The queue as a document (a new document type with revisions). Rejected: items, reviews and
   Ratify that a queue does not need.
3. No stored order, only the owner's moves as rules. Rejected: the order would change when a plan
   changes, without the button.

## The design

**What enters the queue.** For each component of the TDD: its plan's latest **ratified** revision.
A component with no low-level TDD, with no plan, or whose plan is not ratified is not in the queue;
the build result lists it with its reason (`no low-level TDD`, `no plan`, `the plan is not
ratified`).

**The needs of a work order** are those of #140: its `depends_on` in its own plan, and the work
orders of other components that build what it calls (`work_order_needs`, with the direction rule
for events), computed at the build from the TDD, the low-level TDDs and the queued plans.
**They are stored with the queue** (my call after the builder check): a later change of the TDD or
of a low-level TDD (a new provider, a new call) must not change the Needs column or the move checks
without the button. The out-of-date notice covers those documents too.

**Waiting.** A work order waits when one of its needs cannot be met in the queue: a need on a
component that is not in the queue; a gap (`no flow builds …`, `no work order builds …`, `provider
not known …`); or a need on a work order that waits. Its reason is the first cause, so the page can
group "13 work orders of the Authoring service wait for a low-level TDD of Meridian store and
Document model" and "7 work orders of the Draft runner wait for work orders of the Authoring service
that are waiting".

**Waves.** Each work order that does not wait gets a wave: 1 + the highest wave of its needs (1 with
no need). Then, inside one wave, two work orders of the same component that build the same module or
data entity (a `MOD-` or `ENT-` id in `builds`; found by the low-level TDD's Internal Structure and
Data Model sections, by shape) cannot run at the same time: the later one in the plan's order moves
one wave down, and its dependents move with it; repeat until no wave has such a pair. Inside a wave,
the order is the plan order of the TDD's components, then the plan's own order.

**A cycle.** The checks of #140 refuse a new cycle at save, but older data can hold one. A build
that finds a cycle is refused with the cycle's text (`Cycle: A → B → A. Fix it in the TDD.`) and
changes nothing.

**Moves.** "Earlier" moves a work order one wave up; "Later" one wave down (from the last wave it
makes a new wave). Code refuses a move that puts the work order in the same wave as, or before, a
work order that it needs, or in the same wave as, or after, a work order that needs it. The refusal
names the work order in the way: "WO-PRI4-01 must come first" or "WO-PRI4-05 needs it". It also
refuses a move into a wave that holds a work order of the same component that builds the same
module or data entity (my call: the label "can run at the same time" must stay true): "WO-PRI4-06
builds MOD-PRI4-03 too". The rebuild's "still allowed" uses the same three rules.
A computed wave is the earliest wave a work order can have, so "Earlier" is useful only after a
"Later". A moved work order is marked
"moved by you". A waiting work order cannot be moved.

**Rebuild.** The build computes the queue again from the ratified plans. A work order that was moved
by hand keeps its wave when the move is still allowed by the rule above; else it takes its computed
wave, and the result notes it ("WO-PRI4-09 went back to wave 2: WO-PRI4-01 is now in wave 2"). New
work orders take their computed waves; work orders that left the plans leave the queue.

**Out of date.** A read compares the revisions stored at the build (each queued plan, each
low-level TDD and the TDD) with the latest ratified ones. A notice says which document changed
after the build, and which component got a ratified plan since; the queue itself does not
change.

**Storage** (migration `0031-work-queue`): `work_queue` (`tdd_id` primary key, `built_at`,
`built_by`, the revisions it was built from: the TDD's and each low-level TDD's, as JSON);
`work_queue_entry` (`tdd_id`, `plan_id`, `plan_revision_id`, `work_order` id, `component`, `wave`
(null when waiting), `rank` in the wave, `moved` boolean, `waiting` reason text (null in a wave),
`needs` (the work orders it needs, as JSON), `modules` (the `MOD-`/`ENT-` ids it builds, as
JSON)).
One queue per TDD; a build replaces the entries of its TDD in one transaction.

**API** (`meridian-api`):
- `GET /documents/{tdd_id}/queue` → the queue (built at, by, the plans in it, the components not in
  it with their reasons, the waves with their entries and needs, the waiting groups, the out-of-date
  notices) or 404 `No work queue yet`; 400 for a document that is not a TDD.
- `POST /documents/{tdd_id}/queue` → builds or rebuilds; returns the queue and the rebuild notes;
  400 with the cycle text.
- `POST /documents/{tdd_id}/queue/move` with `{work_order, plan_id, direction: "earlier" | "later"}`
  → the queue; 400 with the refusal text.

**The page** (the Plans page, a new section "Work queue" after "Before the work can start", before
the plans list; mockups `2026-12-06-work-queue/queue-built.png` and `queue-confirm.png`, designed
with impeccable in the house look):
- no queue: "No work queue yet. The queue puts the work orders of the ratified plans in one order.
  It changes only when you build it again." and the button "Build the work queue";
- the confirmation in the page (not a modal): "Build the work queue now?", "N of M components have
  a ratified plan. These are not in the queue:" with each and its reason, "Work orders that need them
  will show as waiting. Build again when their plans are ratified.", "Build anyway" and "Cancel".
  With every component ratified, the confirmation says so and still asks;
- a built queue: a line "Built <when> from N ratified plans: … Not in the queue: …"; the out-of-date
  notice when there is one; the button "Rebuild the work queue" (the same confirmation);
- "Can start, in waves": a table with a header row for each wave ("Wave 2 · 2 work orders, can run
  at the same time"), and a row for each work order: its title and id, its component, its needs, and
  "Earlier" / "Later" (off when the move is refused, with the reason as the button's title and its
  accessible description);
- "Waiting (N)": one line per group, with the work order ids and a link to the document that fixes
  it (the TDD to start a low-level TDD, the low-level TDD for a gap);
- the rebuild notes, after a rebuild, in a status line;
- on a phone, the table stacks per work order with its labels, as the other tables do.

**The docs at the end:** RUNBOOK (the queue), `plan.md` (MERIDIAN-118 part 1 built), DESIGN.md
(the queue table), the CHANGELOG.

## Tests (each through the real path)

- The wave rule, on a fixture built in the test that has the shape of the trial Converter plan
  (its 9 work orders and their `depends_on`): waves 1: 01; 2: 02, 09; 3: 04, 06, 10; 4: 03, 05;
  5: 07. A shared module moves the later work order one wave down **with its dependents**.
- Moves: a move into a wave with a same-component work order that builds the same module is
  refused with its text.
- Waiting: a need on a component not in the queue, a gap, and a need on a waiting work order each
  give the right first cause; the trial example groups as above.
- A cycle refuses the build and changes nothing.
- Moves: an allowed earlier and later move; a refused move names the work order in the way; "Later"
  from the last wave makes a new wave; a waiting work order cannot move.
- Rebuild: a valid manual move stays; an impossible one goes back with its note; a new plan's work
  orders enter; a removed work order leaves.
- Out of date: a plan ratified again after the build, and a component that got a ratified plan,
  each give their notice; the queue does not change by itself.
- API: the three routes, 404 before a build, 400 for a non-TDD, 400 texts.
- The page: the lib functions for the groups and the move rules (vitest); screenshots at 1440 px and
  390 px.

## Left to the builder

- The JSON shapes.
- The module and names of the pure functions (next to `dependencies.py`, or in it).
- The exact layout within the house look and the mockups.
