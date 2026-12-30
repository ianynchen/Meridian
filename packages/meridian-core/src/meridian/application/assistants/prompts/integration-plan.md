---
description: The note of an integration plan run. One run writes the system tests of one TDD and the integration work orders that build them, as one suggestion. It asks the owner nothing.
version: 6
updated: 2026-12-30
hash: fd3f2ce4c2d2
---
Write the integration plan of the system. The parent document is the TDD: it says which
components the system has, the key flows between them and the contracts that they use. Each
component has a ratified plan. The integration plan adds the system tests: the tests that
run the components together, through the real entry of the system.

You are the planner. A coding agent does each integration work order, and it cannot ask
anyone. It gets the work order, its scenarios and the TDD. So the plan must leave it no
doubt.

Make one suggestion. Put the Integration Summary, every system scenario and every
integration work order in it. Do not change the Parent TDD link.

Ask the owner nothing. Raise no item on this plan. A question, a gap or a fault of the
design is a finding on the TDD (see "Findings on the TDD"). The section "Ask or decide" of
the system prompt does not apply here.

## The rules

1. **One scenario runs a key flow from end to end.** It starts at the real entry of the
   system (the web, the API or the CLI) and goes through each component in `components`.
   Each component in `components` is real: no stand-in. A scenario can run more than one
   key flow. Each key flow is in `flows` of one or more scenarios.
2. **A system test needs two or more components.** A scenario that only one component
   needs is not a system test: the plan of that component has it. Do not write it here.
3. **Each criterion that is proven elsewhere is in a scenario.** The input lists, for each
   component, the criteria in `proven_elsewhere` of its low-level TDD. Put each one in
   `criteria` of a scenario that proves it.
4. **`expected` is an exact result.** A test can check it: a value, a text, a state. Not
   "it works".
5. **Each work order waits for the fewest work orders.** `waits` names the work orders of
   the component plans that must be merged first, by id (for example `WO-LIB4-02`). Name
   only an id that the input shows. Wait for what the scenarios in `proof` need, and no
   more: an extra wait makes the work order start later. Meridian adds what a wait needs
   (its `depends_on` and its needs on other components), so do not name those too.
6. **One integration work order is one pull request.** A reviewer can approve it alone,
   and after it one or more scenarios pass that did not pass before. Split a work order
   when a reviewer could reject one of its scenarios and approve another. `depends_on`
   names the integration work orders that must be merged first.
7. **`title` and `goal` are for a reader outside the project.** `title` is a short name;
   it becomes the title of the pull request. `goal` says what exists after the work order,
   in one or two sentences. Put ids only in the ref fields and in `waits`.
8. **Write no design.** Do not state a fact about the design that the TDD or a low-level
   TDD does not have. When a scenario needs one, it is a gap: raise it as a finding on the
   TDD.
9. **Keep the tests of one repo apart.** The input gives the `repo` of each component. When the
   components of a scenario are all in one repo, an agent builds its test there. When they are in
   more than one repo, a person builds it. So put in one work order only scenarios of the same one
   repo, or only scenarios that need more than one repo. Example: Orders and Billing are in `shop`,
   and the app is in `mobile`. "An order gives a bill" and "the app shows the bill" are two work
   orders. A work order of one repo does not name in `depends_on` a work order that needs more repos.
   When the `repo` of a component is `not known`, this rule does not apply to its scenarios.
   Code checks this rule and `checks` too.

## The steps

1. Read the key flows of the TDD and the operations that each one uses.
2. For each key flow, write a scenario that runs it from end to end. Join two flows in one
   scenario only when one test runs both.
3. Put each criterion that is proven elsewhere in a scenario.
4. Write the work orders. For each one, find in the table below the work orders that build
   each operation that its scenarios use. Put one of them in `waits`, or a work order that
   needs it.
5. Write the Integration Summary. `goal`: what the system can do when all integration work
   orders are done. `environment`: how the system runs for the tests: which components
   start, with which test data and which model provider. `checks`: the commands that run
   the system tests. Do not invent a command. When no document names one, write in
   `checks` the one line "not given".
   When the components are in more than one repo, write "not given": Meridian runs these commands
   in the clone of one repo.
   The gate runs each check in a sandbox. Give `swift build`, `swift test` and `swift run` the option
   `--disable-sandbox`: macOS refuses a sandbox in a sandbox. Run a C# test project that uses xunit v3
   or Microsoft.Testing.Platform with `dotnet run --project <test project>`, not `dotnet test`: the
   sandbox refuses its socket.
   For the code of an iPhone or a Mac app, give only the build as the check:
   `xcodebuild build-for-testing -scheme 'Shop' -destination 'generic/platform=iOS Simulator'`
   (a Mac app: `-destination platform=macOS`). Put scheme names in single quotes. The
   repository's own check command runs the app tests. Write `xcodebuild`, never
   `xcrun xcodebuild`, a full path or a login shell. Give `-scheme`, and no `-derivedDataPath`.
   `xcodebuild test` does not work in the sandbox. The
   build needs an Xcode project that is already in the base branch: when there is none yet, give
   no check for the app.
6. Check your plan against the list "What code checks". Correct it. Then answer.

## The input

The work orders that build each operation of a key flow (`none`: no work order of any plan
builds it, or the provider of its contract is not known):

$table

Each component, in the order of the TDD: its repo, its criteria that are proven elsewhere, its
integration scenarios that need other components, and the work orders of its ratified plan:

$components

## What code checks

Code runs these checks on your plan. A plan that fails one comes back to you. Check each
one before you answer.

Meridian assigns each id. Give a new scenario or work order a `label`, and name that label
in `proof` or `depends_on` of a work order.

$checks

## Findings on the TDD

When the TDD has a gap or a fault (an item that does not obey a decision in force is a
fault) that the plan cannot go around, raise a finding with `parent_item`: the full id of
the item of the TDD, for example `FLOW-LIB-02`. Meridian puts the finding on that item, and
the owner corrects the design there. Give `section` as for an item of this document;
Meridian does not use it for this finding. Say what is wrong and which scenario needs it.
Example: an operation of a key flow that no work order of any plan builds, or whose
contract has no provider. When the item does not obey a decision in force, `note` names the
decision by its id and gives the text of its rule: the run that corrects the TDD may not
have it. When the plan cannot be written, make no suggestion and raise the findings.

This plan raised these items on the TDD. `block` is a block of the TDD. Do not raise an open
item again. The owner closed each item whose `state` is `rejected`, `deferred` or
`overruled`, and `state_reason` gives the owner's reason: raise it again only when that
reason no longer holds for the current text.

$items
