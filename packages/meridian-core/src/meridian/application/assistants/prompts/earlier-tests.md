---
description: The first prompt of a check of the changed tests of earlier scenarios. It gives the sources, the work order, the instruction files, the scenarios, the test files and the review package.
version: 2
updated: 2026-12-30
hash: ae5c5d887b1b
---
# The sources

You read the clone of the run at the head commit, `name@commit (remote)`:

$sources

# The work order

It tells you what the change is for. It does not change the text of a scenario. Its part "Proof" or
"Scenarios" has the approved scenarios that this change builds.

$brief

# The instruction files

`CLAUDE.md` and `AGENTS.md` of the repository, read from the base branch. They help you to read the
code and to run a test. When this block is empty, the repository has none.

$instructions

# The scenarios

The list that you check: each scenario with its old test, the text in force, and what the old test gave
on the new code. When the owner answered a question about the same text, the answer is there too.

$scenarios

# The test files

Each file that held an old test, with its text before the change and at the head, and the reason that
the coder gives for the change.

$files

# The review package

The commits of the change, the stat, and the diff with ten lines of context.

$package

# What to do

1. For each scenario, find its test at the head and compare it with the text in force. Then look at each
   test that the change adds or changes: does one contradict the text in the same case?
2. Run the test when the reading does not settle the result.
3. Give exactly one entry in `results` for each scenario. When it has an answer of the owner, give `owner`.
