---
description: The first prompt of a check of a change against the promoted decisions. It gives the sources, the brief, the instruction files, the decisions, the open deferrals, the earlier findings and the review package.
version: 1
updated: 2026-12-23
hash: a28385cf4033
---
# The sources

You read the clone of the run at the head commit, `name@commit (remote)`:

$sources

# The brief

The work order that the change builds. It tells you what the change is for. It gives no
exception to a decision.

$brief

# The instruction files

`CLAUDE.md` and `AGENTS.md` of the repository, read from the base branch. They help you to read the
code. When this part is empty, the repository has none.

$instructions

# The decisions

The list that you check: the id of each decision, its text and its context. The lines
below a decision name the decisions of this list that supplement it or replace a part of it.

$decisions

# The open deferrals

The differences that a person permits in this repository, each with its place, what the code does in
`text`, and the `reason`. An empty list `[]` means there are none.

$deferrals

# The earlier findings

The differences that a check of this change reported before. The line numbers are those of the head
that the check saw. An empty list `[]` means there are none.

$earlier

# The review package

The commits of the change, the stat, and the diff with ten lines of context.

$package

# What to do

1. Check the change against each decision of the list, and give one entry in `results` for each.
2. Give each difference with its `path`, `line` and exact `quote`. When it is the same as a deferral
   or an earlier finding, put that id in `same_as`.
3. Give one entry in `earlier`, `holds` or `gone`, for each earlier finding.
