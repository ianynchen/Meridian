---
description: The first prompt of a review before the pull request. It gives the sources, the brief, the coder's run report, the instruction files from the base branch, the findings that are known already, and the review package.
version: 3
updated: 2026-12-31
hash: 6ff43864a053
---
# The sources

You read the clone of the run at the head commit, `name@commit (remote)`:

$sources

# The brief

The work order that the change must build, with its `proof` scenarios, the requirements and
criteria that they cite, and the parts of the low-level TDD that it names. This is the spec of
the review.

$brief

# The coder's run report

What the coder says that it did, with its design calls and its test runs. These are claims:
check them against the diff.

$report

# The instruction files

`CLAUDE.md` and `AGENTS.md` of the repository, read from the base branch. These are the rules
of the repository. When this part is empty, the repository has none.

$instructions

# The findings that are known already

The `source` of each entry says who raised it. An empty list `[]` means there are none.

- The `source` `coder`: a claim of the coding agent about a defect in code outside the change. Code
  checked only the line and the quote. Do not raise it again as `pre_existing`. When the change
  causes or exposes the defect, raise it with its real severity: then it belongs to the change.
  Example: the change makes `total()` return cents, and an old caller still expects dollars.
- Each other `source`: code found it in the change, for example a weakened check or a gate failure.
  Do not raise it again.

$known

# The review package

The commits of the change, `git diff --stat`, and `git diff -U10` from the base commit.

$package

# What to do

Review the change: first spec compliance, then quality. Give `spec`, one entry for each
`builds`, `keeps` and `proof` item of the brief, and `findings`, each with its evidence
and its `proof` (a run, or `null`). An empty `findings` list is a valid answer.
