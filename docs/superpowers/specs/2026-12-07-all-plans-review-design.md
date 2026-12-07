# The review of all plans

Status: draft for the owner's approval, 2026-12-07. Ticket MERIDIAN-132, a child of MERIDIAN-118.
It needs MERIDIAN-131 (the integration plan, merged in #142). Related: MERIDIAN-137 (a recorded
issue, not built).

## Why

Each component plan has its own review. That review reads the plan, its low-level TDD and the
TDD. It never reads another component. Code checks the structure between components: each
operation has a provider (#140), the waits of the integration plan build the operations that its
scenarios use, and no cycle exists (#142). Code cannot check meaning.

So nothing finds a problem that sits between two components. Example (the trial project): the TDD
gives `upload.size` with no unit. The Meridian API's low-level TDD refuses a file when `size` is
more than 50, as megabytes. The converter's low-level TDD defines `size_bytes`. Each document
passes its own review. The first system test fails, after the code is written.

The review of all plans reads each place where one component depends on another, and each system
scenario, before the work starts.

## Owner decisions

From MERIDIAN-118 (2026-12-01, 2026-12-06):

- An agent run, started by a button, only when every component has a ratified plan and the
  integration plan exists. It reviews the integration plan too.

From the brainstorm of 2026-12-07:

- **Each finding goes on the document that must change**, as an item. That document keeps its
  state (a ratified document stays ratified). The owner answers the item as any other item.
- **Approach A: the review holds the integration plan's Ratify.** The integration plan is ratified
  only after a review that read the current documents, with no blocking item of it open. So "the
  integration plan is ratified" means "the work can start". One gate, one meaning.
- **The review looks at dependencies, not at a plan against its own design.** Each plan's own
  review and `check_against_parent` already do that.
- **A conflict between two low-level TDDs is very unlikely**: the TDD owns each contract, only the
  provider's low-level TDD defines an operation's shapes, and a caller names them by reference
  (v26 `contract-details` guidance, review question `fits`). It is a recorded issue
  (MERIDIAN-137), not built. The review still sees both designs at each dependency, so it can
  raise such a conflict at no extra cost.
- **Links to items in every document above** (owner ruling on MERIDIAN-136): the first task of
  this ticket. A finding of this review, and a criterion id on the integration plan page, link to
  the document that holds the item.
- Each run reads all of it again. A narrow re-check is a later option.
- **The work queue does not wait** (owner, 2026-12-07, after the builder check). It builds on the
  plans that exist, as decided on 2026-12-06, and stays a stored queue (with the owner's moves).
  Meridian does not run work orders, so a hold on the build would stop only the list, not the
  work. Instead the Work queue section shows the readiness at its top, where the next work order
  is taken.

## Goals

- One button, "Review all plans", on the Plans page.
- Code builds the agent's input per dependency and per system scenario.
- The agent finds three kinds of problem:
  1. **A wrong use of another component's contract**: a caller's flow or contract detail that
     does not agree with the provider's contract detail (units, field names, error meanings,
     limits, the order of calls).
  2. **A dependency that the other side does not give, or gives too late**: a work order that
     needs a behaviour of another component which no work order of that component builds, or
     which it builds in a later wave.
  3. **A system scenario that expects a behaviour that no component's design promises.**
- Each finding is an item on the document that must change, with a link to it.
- The integration plan's Ratify waits for a current review and for its blocking items.
- The Work queue section says when the work is not ready to start.

## Non-goals

- A check of a plan against its own low-level TDD (its own review does it).
- A check that two components build the same logic: it is not on a dependency. Recorded under
  Known limits.
- A narrow re-check of only the changed documents.

## Anti-goals

- The agent decides no gate. It raises items; code counts them (NFR-4).
- No new document type. The review's output is items on the documents that exist.
- The run never starts by itself.

## The run

**Verb `system-review`**, shown as "Review of all plans". It is a run on the integration plan
(`agent_run.document_id` is the integration plan), with the agent type `reviewer` in the settings
(`VERB_TYPES`). It uses the reviewer's run settings.

**The start rule** (code; the button is off with the first reason that holds):

1. The parts of `integration_refusal` that come before the plan: the TDD's latest revision is
   ratified, its decisions are recorded, and each component has a plan whose latest revision is
   ratified.
2. Each low-level TDD's latest revision is ratified (no draft after its ratification). With rule
   1, the run reads the latest revision of every document, so each id that it cites is in the
   revision where its item is made.
3. The integration plan's latest revision has an item in Integration Work Orders.
4. No suggestion of the integration plan waits on the owner.
5. No run works on any document under the TDD (the TDD, a low-level TDD, a plan, the integration
   plan).
6. A review of all plans is not already current (see The gate). The button then says "Nothing
   changed since this review."

**What the run reads (`sources`).** At start, code records the latest revision of each document
that the run reads (the TDD, each low-level TDD, each plan, the integration plan), and the number
of dependencies and of system scenarios in its input. They go in a new column `agent_run.sources`
(jsonb: `{"documents": {document id: revision id}, "dependencies": n, "scenarios": m}`). The gate
compares the documents; the page shows the numbers.

**At the end, before it stores.** The run waits, within its time cap, until no other run works on
a document where it raises an item (a coordinator's `parent_changed` review can start while it
runs). Then, if a read document has a newer revision than its source, the run stores nothing and
ends failed with "A document changed while the review ran: review all plans again". Else it stores
all findings in one transaction.

**The input, built by code.** One prompt, `system-review.md`, with:

- **The dependencies.** For each pair "component A calls operation X, which component B builds"
  (from `work_order_needs` and `providers`, the same facts as the work queue), one block:
  - X in the TDD's contract: its input, its output and its errors;
  - B's contract details that name X, and B's flows that implement X;
  - A's contract details that name X, and A's flow steps that call X;
  - A's work orders that need X, B's work orders that build X, and the wave of each. The waves
    come from `docmodel.queue.build_queue` over the current plans, in memory (hand moves of a
    stored queue do not count).
  An event contract goes the other way (`_sides`): the emitter is B. A need with a gap (no known
  provider, or no work order builds X) gets no block: code already reports it on the Plans page
  ("Before the work can start").
- **Each plan's work orders in short**: id, title, goal and wave. The queue already orders each
  need that code sees, so a work order in the wrong wave means a need that code does not see: a
  work order whose goal needs a behaviour of another component that its `builds` do not reach.
  Only this list shows such a need to the agent (kind 2).
- **The system scenarios.** Each scenario of the integration plan, with its key flows, its
  components and its steps, and the operations that those flows use.
- **The earlier findings of this review**, open and closed, each with its reason, so that the
  agent does not raise a rejected finding again for the same text.
- A read tool (`read_items`) over every document under the TDD, for any other item.

When the input is larger than the prompt budget, code shortens the item text of the dependency
blocks to their outline lines first (as `fit_first` does), and the agent reads the rest with the
tool.

**The output.** A list of findings. Each finding has `item` (the full id of any item in a document
under the TDD, for example `CD-PRI4-02`), `rating` (a rating of the declaration), `class` (the
review's existing classes), `note` (what does not agree, naming both sides) and `call` (the change
that the agent proposes, or null). Code stores each as a `ReviewItem` of kind `finding`; a `call`
is added to the note as "Proposed change: …". No question goes to the owner: a gap is a finding
on the document that must give the fact.

**Checks on the output** (the repair turn, as for a review):

- `item` must be the id of one item in one document under the TDD. An unknown id, or an id that
  two documents hold, is `review-anchor-unresolved`, and the agent gets one repair turn.
- Each finding has a `note`.

The run ends with no suggestion. It writes items only.

## The findings

Code finds the document from the id (a new service method, the TDD's item homes: each item id of
the TDD, the low-level TDDs, the plans and the integration plan, mapped to its document and block).
Item ids carry the component's prefix, so an id is unique across these documents. The thread is
made on that document, at that item, as a review item is made:

- `origin_document_id` is the integration plan, except for an item on the integration plan
  itself (no origin).
- `anchor_meta` gets `{"raised_by": "system-review", "run": <run id>}`. No migration is needed for
  this.
- The home document keeps its state. A ratified low-level TDD stays ratified, with "1 item waits
  on you".

**On the home document's page** the item shows: "From the review of all plans (7 Dec, 14:21). It
holds the integration plan's Ratify until it is closed." The link goes to the integration plan's
Review of all plans part on the Plans page. The button "Reject: the parent is right, fix the
child" does not show on it: the service already refuses `fix_in_child` without `child_section`,
and the page uses `anchor_meta.raised_by` to hide the button.

**The owner's actions** are the ones that exist, with their effects that exist:

- change the document (a new revision, then a new ratification; the plans below get their
  `parent_changed` review), then accept the item;
- reject it with a reason. Unlike other items, a reject of a finding of this review opens **no**
  review request on the home document: that review reads only the home and the documents above
  it, so it would judge the reason without the other component. The next review of all plans gets
  the rejected finding with its reason, and raises it again only when its reject reason no longer
  holds for the current text. While nothing changes, the review stays current and the reject stands;
- not defer it when it is blocking: it has an origin, so `can_defer(..., routed=True)` refuses,
  as for any routed item. The refusal text today says "from a child document"; it becomes "from
  another document".

## The gate

Two new reasons in the integration plan's `_gate`:

1. **No current review.** The latest succeeded `system-review` run of the integration plan has
   `sources` equal to the current revisions (the same list as at start). Else:
   - with no review: "The plans are not reviewed together: review all plans";
   - with a review whose `sources` differ: "The <name> <type> changed after the review of all
     plans: review all plans again" (one line, the documents named; "and N more" after 3).
2. **Open blocking items raised on other documents.** `raised_on_parent` becomes
   `raised_elsewhere`: for an integration plan it looks at every document under the TDD and the
   TDD itself; for any other type it looks at the ancestors, as today. So an item on the TDD
   counts once. One line per home document, as today, with the document named: "The Converter
   adapter low-level TDD has 1 open item from this document". An item on the integration plan
   itself already counts as its own blocking item.

**The work queue** does not change: it builds on the plans that exist (MERIDIAN-130, 131). Its
section shows whether the work is ready (see The pages).

A change to any read document after the review makes it out of date, also a fix of one of its own
findings. Then the owner presses "Review all plans again". This is the cost of "each run reads all
of it again".

## Links to items in every document above (the first task)

Today the document page links an id only when the item is in the document itself or in its parent
(`idTargets` with `parent_passages`). The document reply gets one more field, `item_places`:
`{item id: {document_id, block_id}}` for each item of each ancestor's latest revision, nearest
ancestor first (the same walk as `ancestor_item_homes`, `_ancestor_latest`). `idTargets` uses it for an id that
is not in the document or its parent, as a link to `/documents/<id>#block-<block id>`.

Effect today: on the integration plan page, a criterion id such as `AC-PRI-005.3` links to the FRD
(MERIDIAN-136). On a plan, an id of the TDD links to the TDD.

The Plans page's list of findings does not need this field: its reply gives each finding's
document and block.

## The pages

Designed with impeccable in the house look. Mockups: `2026-12-07-all-plans-review/review.png`,
`review-phone.png` and `item.png`.

**The Plans page.** The section "Integration plan" gets a part "Review of all plans" after the
plan's line:

- A line: "An agent reads each place where one component depends on another: the contract in the
  TDD, the design of both components, and the work orders on both sides with their waves. It also
  reads each system scenario against the designs. Each finding goes on the document that must
  change."
- It cannot start: the first reason of the start rule, and the button "Review all plans" off with
  that reason as its accessible description.
- It can start: the button on. A press shows the confirmation in the page (not a modal): "Review
  all plans now?", "An agent reads the 12 dependencies between the 8 components and the 9 system
  scenarios, in one run. It writes each finding on the document that must change: a low-level TDD,
  a plan, the TDD or the integration plan. Those documents stay ratified.", "The run uses agent
  budget. The integration plan can be ratified only after a review that read the current plans,
  with no blocking finding open.", and "Review" / "Cancel".
- Running: "The agent is reviewing all plans."
- Done: "Reviewed 7 Dec, 14:21", a tag with words ("2 block Ratify", or "no finding open"), and
  "3 findings open · 12 dependencies and 9 scenarios read". Then the open findings grouped by
  document (name, type, state), each with its rating tag, its item id as a link to the item, and
  its note. The closed findings fold under "N closed findings", each with "fixed" (accepted) or
  "rejected" and its reason.
- Out of date: "Reviewed <time>" with the tag "out of date", the changed documents as links, "The
  integration plan can be ratified only after a new review.", and the button "Review all plans
  again".
- The last run failed: "The last review failed: <reason>." above the last succeeded review (or
  alone), and the button on.

"Before the work can start" gets the line "The plans are not reviewed together." (or "N blocking
findings of the review of all plans are open.", "1 blocking finding of the review of all plans is
open." for one), with a link to this part, until the integration plan is ratified.

**The Work queue section.** Until the integration plan's latest revision is ratified, a line at
the top of the section, before the waves, says why the work is not ready to start, with a link to
the cause. The first of these that holds:

- "Not ready to start: the integration plan is not written."
- "Not ready to start: the plans are not reviewed together." (or "… the review of all plans is
  out of date.")
- "Not ready to start: 2 blocking findings of the review of all plans are open."
- "Not ready to start: the integration plan is not ratified."

The build button and the moves do not change. The web computes the line from the `/components`
reply (`integration_plan`, `system_review`); the API adds nothing for it.

**The integration plan page.** Its Ratify part shows the new reasons in the existing reasons list,
as plain text.

**A home document's page.** The item as above.

## What code changes

- `v26.yaml`: nothing. The verb is not a document change.
- Migration 0033: the verb `system-review` in the `agent_run` verb check, and the column
  `agent_run.sources` (jsonb, null).
- Core:
  - `docmodel`: the dependency blocks (A, B, X, the details on both sides, the work orders and
    their waves) as a function over the TDD, the parts and the queue preview; found by shape, with
    no section id literals (`tests/architecture`).
  - `AuthoringService`: the TDD's item homes; `system_review_status(integration plan)` (current or
    not, with the changed documents); the two gate reasons; storing a review's findings as threads
    on their home documents in one transaction, with the run marked succeeded.
  - `DraftRunner.start_system_review` and its refusal (the start rule); the session's verb, the
    prompt `system-review.md`, the output schema, and its repair.
- API: `POST /documents/{tdd}/system-review`; `/components` gets `system_review` (state, time,
  counts, open and closed findings with document, block and note, the changed documents) and
  `system_review_ready` (ready, reason); the document reply gets `item_places`; an item gets
  `raised_by`.
- CLI: the verb in `RUN_VERBS` and `VERB_TYPES` (`config.py`).
- Web: the part on the Plans page; the item's origin line and hidden button; `idTargets` with
  `item_places`; the line in "Before the work can start"; the Work queue section's readiness
  line; the verb in `runStatus.ts` ("The agent
  is reviewing all plans") and in `settings.ts`.
- Version 0.6.0.

## Tests (each through the real path, test first)

- The start rule: each of the six reasons refuses, through the runner and through the API.
- The end: a document changed while the run worked: nothing is stored, and the run fails with its
  reason. A run on a home document at the end: the review waits, then stores.
- The Work queue section's readiness line (vitest): each of its four cases, and no line once the
  integration plan is ratified.
- A reject of a finding of this review opens no review request; the next run's prompt has it with
  its reason.
- The input: on the `design` fixture with 3 components, the prompt has one block for each
  dependency with both sides' details, the work orders and their waves; an event contract has
  its emitter as B.
- A finding on `CD-…` of another component's low-level TDD becomes an item there, with the origin
  and `raised_by`; that document stays ratified.
- An unknown id and an id that two documents hold each give one repair turn; a second failure
  fails the run.
- The gate: no review, then a review with a blocking item open, then the item rejected (and its
  review request completed), then a plan changed: each step gives its reason or none, through
  `gate` and through Ratify.
- `item_places`: an FRD criterion id links from the integration plan page; an id of the document
  itself and of its parent keep their links.
- Web (vitest): the part's states from the reply; the line in "Before the work can start"; the
  hidden button.
- One live run (Claude subscription, not in CI) on the local integration fixture
  (`meridian_integ_test`, 3 components), with a planted unit mismatch between a caller's flow and
  the provider's contract detail: the agent finds it.

## Known limits

- **Two components that build the same logic** (not on a dependency) are not found. Low
  probability of harm; recorded, not designed for.
- **Each fix needs a full new run.** A large system with many fixes spends more agent budget.
  A narrow re-check is the later option.
- **A conflict between two low-level TDDs** is found only here if it gets through their reviews
  (MERIDIAN-137, recorded).
- **The agent can miss a problem.** The review lowers the risk; it does not remove it. The system
  tests of the integration plan are the last check.

## Left to the builder

- The exact layout within the house look and the mockups.
- The words of the prompt, inside the three kinds of problem above.
- The prompt budget's numbers (the existing `prompt_chars`).
- The `class` values: the review's existing classes.
