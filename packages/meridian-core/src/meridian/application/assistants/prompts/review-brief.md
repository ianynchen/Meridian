---
description: The first prompt of a review-brief turn. It gives the work order, the review package, the findings with their outcomes, the gate, the design calls and the tests.
version: 1
updated: 2026-12-09
hash: 5d230762d2ee
---
# The work order

The work order that the pull request builds: its goal, `builds`, `keeps` and `proof`
scenarios.

$work_order

# The sources

You read the clone of the run at the head commit, `name@commit (remote)`:

$sources

# The review package

The commits of the pull request, `git diff --stat`, and `git diff -U10` from the base commit,
at the head that the verdict is for.

$package

# The findings

Each finding with its `severity`, `source`, `path:line`, `scenario`, its state, and its history:
each fix commit, each dispute and each answer.

$findings

# The gate

The result of each gate step: the check command, the checks of the plan, the secret scan, the
dependency audit and the static scan.

$gate

# The design calls

The calls that the coding agent made inside the component, one line each.

$calls

# The tests

Each `proof` scenario, and the path and the name of the test that the run report gives for it.

$tests

# What to do

Write the review brief. Give `overview`, `tests`, `security`, `effort`, `effort_why`, and
`walk`, with each changed file once, in reading order.
