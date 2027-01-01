---
description: The first prompt of a coding run. It gives the repository, the branch, the base, and the paths of the brief and the run report.
version: 7
updated: 2026-12-31
hash: 71ccad252280
---
# The run

- The repository: $repo
- The branch: `$branch`. You are on it. The current folder is its clone.
- The base branch: `$base`. The branch starts from `origin/$base`, and the pull request goes to
  it.
- The brief: `$brief_path`
- The run report: `$report_path`

The brief and the run report are outside the clone. Do not copy them into it.

# What to do

1. Read the brief in full. Then read the instruction files of the repository and the run
   report.
2. When the run report has a section from an earlier session, this is a new start of the same
   run. Read `git log --oneline origin/$base..HEAD` and continue from the commits that are
   there. When the brief gives the answer to a design gap, build to that answer. When it lists
   open findings, fix them too.
3. Build the work order test first: one test for each `proof` scenario. The test of a
   `rule` scenario generates its inputs: see "Test first" in the system prompt.
4. Verify: run the check command and the plan checks of the brief, and read your own diff.
5. Commit, and add to the run report after each commit.
6. Give your answer: `status`, `summary`, `calls`, `tests` (one entry for each `proof`
   scenario, with `scenario`, `path`, `name` and `command`), `changed_tests` (each earlier test that
   you changed, moved or removed, with `path`, `name` and `why`; also one entry for a file that was
   there before when you only added tests to it), `outside_problems` (each defect outside your task;
   it can be empty), `gap` when the status is `design_gap`, and `needs` when it is `needs_services`.
