# Integration work orders in one repo of a larger system

Status: approved by the owner, 2026-12-30. Ticket MERIDIAN-299. It changes section 1 of
`2026-12-29-integration-work-orders-design.md` (MERIDIAN-158).

## Why

An agent builds an integration work order only when the whole system has one repo. That is too strict. Example: the system Shop has
the repos `shop` (Orders and Billing) and `mobile` (the app). A test that needs only Orders and Billing needs only `shop`, but today
the page says "built by hand: the system has more than one repo".

The owner, 2026-12-30: a missing system test that spans repos is accepted. A test that needs one repo must be supported.

The integration tests of one component (`IS-…`) are not part of this work: component work orders already build them, in each repo.

## Approaches

| | How | Result |
|---|---|---|
| **1. Decide for each work order, from the components of its scenarios (chosen by the owner)** | Meridian reads the plan and Systems when it reads the queue | Follows a change in Systems at once; no new field, no migration |
| 2. Decide for each scenario | An agent builds the one-repo scenarios of a mixed work order, a person the others | One work order has two builders and two pull requests; "done" is not clear |
| 3. The planner writes the repo in the work order | A new field in the document type | The field is wrong after a change in Systems |

## Design

### 1. Which orders an agent builds

The components of an integration work order are the `components` of the scenarios in its `proof`.

- All are in the same repo: the order has that repo, and "Start wave N" starts it as today.
- They are in more than one repo: "built by hand: its components are in more than one repo (mobile, shop)".
- One has no repo: the existing text of that reason. A component that the order does not need does not count.

The number of repos of the system does not count any more.

### 2. An order that is built by hand does not hold the next waves

Today a wave is complete only when each of its orders is complete, also those that are built by hand. So a test that nobody writes
stops each later wave. From now on, orders that are built by hand do not count for this rule. The Projects page still says
"Build IWO-… by hand".

### 3. The planner keeps the two kinds apart

The integration plan run gets the repo of each component as input, and three rules. Code checks them in the repair loop of the run, so
a plan that breaks one goes back to the agent:

- The scenarios of one work order are all in the same one repo, or each of them spans repos. Never mixed.
- A one-repo work order does not depend on a work order that spans repos.
- When the components of the TDD are in more than one repo, `checks` of the Integration Summary is "not given". The gate runs these
  commands in the clone of one repo, and a command for another repo fails there. The gate still runs the check command of the repo and
  each new test.

A component whose repo is not known yet is left out of the checks. Ratify does not check these rules: the repos in Systems can change
later, and section 1 then decides.

## Not in this work

- System tests that span repos.
- A new plan for a TDD that has a ratified integration plan. A mixed order in it stays "built by hand". Its `checks` can hold a
  command for another repo: that check then fails in the gate, and the finding names the command. The owner corrects the plan.

## Tests

- Unit: the repo of an order (one repo in a larger system, two repos, a needed component with no repo, another component with no repo);
  the next wave starts while an order that is built by hand is open; each planner rule, broken and kept.
- Integration, real database: a system with two repos and two integration work orders. "Start wave N" starts the one-repo order in the
  right repo, and the other order shows its reason.
- One live plan run with a real agent, on a TDD with two repos. Local only, not in CI.
