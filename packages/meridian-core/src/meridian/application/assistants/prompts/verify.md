---
description: The first prompt of a verifier session. It gives the sources, the brief, the instruction files from the base branch, the review package, and the findings of the lenses with the facts that code checked.
version: 2
updated: 2026-12-16
hash: 20f1ddb8debb
---
# The sources

You read the clone of the run at the head commit, `name@commit (remote)`:

$sources

# The brief

The work order that the pull request builds, with its `proof` scenarios and the parts of the
low-level TDD that it names.

$brief

# The instruction files

`CLAUDE.md` and `AGENTS.md` of the repository, read from the base branch. When this part is
empty, the repository has none.

$instructions

# The review package

The commits of the pull request, `git diff --stat`, and `git diff -U10` from the base commit.

$package

# The findings

Each finding has its `id`, the `lens` that raised it, `severity`, `path`, `line`, `quote`,
`scenario` and `why`, and the fact `outside_hunks`. A finding that a run proved also has
`proven_by`.

$findings

# What to do

Verify each finding against the code at the head. Give one entry for each `id` and no other:
`id`, `decision`, `severity`, `reason` and `proof_wrong`. Then give `duplicates`.
