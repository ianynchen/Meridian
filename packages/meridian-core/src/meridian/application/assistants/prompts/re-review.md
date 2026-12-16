---
description: The prompt of a scoped re-review after a fix round, before or after the pull request. A fresh reviewer judges each open reviewer finding and looks for new defects that the fix diff causes.
version: 3
updated: 2026-12-16
hash: 5232fcb3ebb8
---
# A scoped re-review

This is a re-review of a fix, not a full review. A review raised the findings below. The coder
then made a fix round. Your job is to give a verdict on each finding and to inspect the fix
diff, and nothing else. Outside the fix diff, raise only a defect that the fix diff causes (for
example a caller it breaks). Code checks the other findings.

A merge commit from the base brings changes of other pull requests. Judge only how the agent
resolved conflicts in it.

# The sources

You read the clone of the run at the new head, `name@commit (remote)`:

$sources

# The brief

The work order of the change, with its `proof` scenarios and the parts of the low-level TDD
that it names.

$brief

# The instruction files

`CLAUDE.md` and `AGENTS.md` of the repository, read from the base branch. When this part is
empty, the repository has none.

$instructions

# The open findings

The reviewer findings that were open before this round, each with its `id`, `severity`,
`path:line`, `quote` and `scenario`. The line numbers are those of the head that the last
review saw. A finding that a run proved also has `proven_by`: the `command` and its `files`, the
output `line` that showed the wrong result, and the `expected` result.

$findings

# The fix package

The commits of this round, and their diff from the head that the last review saw.

$fix_package

# The coder's report of this round

These are claims: check them against the fix diff. Check that the report names the tests that
cover each fix, with each command and its output.

$report

# What to do

1. For each finding with `proven_by`, run its `command` with its `files` at the new head, before the
   verdict. This is the one command that you do not write yourself: Meridian ran it in this sandbox
   before. When the fix changed a name or a path, change the command and the files in the same way.
2. For each finding, give `id`, `verdict` and `note`:
   - `addressed`: the defect of the scenario no longer exists at the new head. "Attempted" is
     not addressed: the specific defect must no longer exist. A finding of source `owner` is a
     request of the owner: it is `addressed` when the new head does what it asks.
   - `not_addressed`: the scenario still gives the wrong result, or the fix only moved it.
   - `note`: one line, with the `path:line` or the output line that shows it.
3. In `new`, give each new defect that the fix diff causes, with the same fields as a
   finding: `severity`, `path`, `line`, `quote`, `scenario`, `why` and `proof`. Give an empty
   list when the fix causes no defect.

Example: the finding says that `renew` raises `IndexError` when `holds` is empty. The fix adds
`if not holds: return refuse()` before line 45. That is `addressed` when the scenario now gives
the refusal that the brief asks for. When the fix catches the `IndexError` and returns `None`,
the caller gets `None` in place of a refusal: give `not_addressed`.
