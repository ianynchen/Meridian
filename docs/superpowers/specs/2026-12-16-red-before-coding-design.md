# The check command before coding (MERIDIAN-184)

Parent: MERIDIAN-149. Spec: `2026-12-09-development-stage-design.md`. Source of the idea: AutoByteus
("A failure the change did not cause") and superpowers (`using-git-worktrees`: run the tests first,
so that the work starts from a clean baseline).

It builds on MERIDIAN-170 (PR #164): it uses its `sandbox.shell` and `Workspaces.scratch`. Approved by
the owner on 2026-12-16.

## Why

The gate runs the repo's check command only after the change. Example: `pytest` is red on `main`
because of a date in a fixture. A work order changes other code. The gate gives an Important
finding, and the coding agent gets fix rounds for a failure that it did not cause. It can use all
five rounds, or change code outside its work order.

## Goals

1. No coding session starts on a base commit where the repo's check command is red, unless the owner
   says so.
2. The owner sees the command, the commit and the end of the output.
3. After the owner repairs `main`, "Start again" uses the new `main`.
4. A new repo, and a work order that repairs the red check, can still be built.

## Non-goals

- The checks of the plan. A plan can name a command that only passes after its work orders, so they
  can be red on the base by intent. They run only in the gate, as today.
- A base branch that turns red after the coding started, or a CI job that is red on the base branch
  too. This is MERIDIAN-191.
- A memory of green results. Each new run checks for itself (see "The cost").

## Approaches (owner, 2026-12-16)

- **A. Run the check command before coding, and stop when it is red (chosen).**
- **B.** After a gate failure, run the command on the old code too, and let the agent compare. It
  finds the cause only after the work is done, and the PR still cannot pass.
- **C.** Code compares the two outputs. It can hide a real failure: with `ruff check . && pytest`, an
  old `ruff` error stops the command before `pytest` runs.

## The flow

1. A run takes a slot and becomes `coding`. Meridian makes the clone at the head of the base branch.
2. When no session of the run has started yet (`base_sha` is empty), Meridian runs the repo's check
   command in the clone, in the same sandbox as the gate. With no check command, this step is skipped.
3. **Green:** the clone goes back to the base commit, and the session opens as today. Files that git
   ignores stay, so the agent finds the dependencies installed.
4. **Red:** no session opens. The run becomes `failed`, and the slot is free.
   - The line of the work order: "The check command is red on main (abc1234) before any change:
     `make check`, exit 1".
   - The `failed` event holds `base_check: failed` and the last 40 lines of the output, cleaned as the
     gate's output is. The work order page shows these lines under the tag, not only in the audit trail.
5. **No end in time:** the limit is the time cap of the verb `code`. The step has its own clock, so the
   session keeps its full time. The line: "The check command did not end in 30 minutes on main
   (abc1234)". It is a red result.
6. **No `srt`:** the run fails with the gate's present message, but now before the coding.

While the step runs, the line under "coding" says "the check command runs on main first".

A run that Meridian or the owner starts again after its first session does not do the step: its base
commit was checked, and its clone holds commits.

## Start again after a red check

- Today "Start again" keeps the clone of the first try, so it would check the old `main` again. For a
  run with no session, `prepare` now fetches the base branch and puts the clone on its head. No work is
  lost: without a session, the clone has no commit of an agent.
- **"Start without the check"** is a second button. It shows only on a run that failed on this step.
  It starts the run on the present `main` and skips the step once. The `again` event records it with
  the name of the person.
- Two real cases need the button:
  - a new repo: the owner sets `make check`, and the first work order makes the `Makefile`;
  - a work order whose purpose is to repair the red check.
- The gate does not change. After this button, the check command must still be green at the gate.

## What the agent reads

The brief says one more line under the check command:

- after a green step: "It passed on the base commit before you started. A failure now comes from your
  change."
- after "Start without the check": "The owner started this work order without a green check on the base
  commit. It must be green at the end of your work."

The facts come from the `started` event of the session (`base_check`: `passed` or `skipped`), so a
fresh session after a restart has the same line.

## The cost

One more run of the check command for each work order, before the coding. Example: with a check of 5
minutes and a wave of four work orders, each work order starts 5 minutes later. When `main` is red, each
work order of the wave that took a slot fails with the same line.

## Changes

| Place | Change |
|---|---|
| `basecheck.py` (new) | the step: the command, its limit, the line and the output |
| `coding.py` | the step in `CodingRun.drive`, between `prepare` and the brief |
| `workspace.py` | `prepare`: a clone of a run with no session goes to the new head of the base branch |
| `service.py`, API | `start_again` takes `skip_check`; the row and the work order view say that the step failed |
| `readiness.py` | the line under "coding" while no session is open |
| `brief.py` | the line under the check command |
| web | the button "Start without the check"; the output on the work order page |
| `RUNBOOK.md` | the step, the two buttons, what to do with a red `main` |

No migration.

## Tests

- Through the real path (real git, a fake `srt` and engine, as the present service tests):
  - a red command: no session opens, the run is `failed`, and the line and the output are there;
  - a green command that changes a tracked file and leaves an untracked file: the session starts on a
    clean base commit;
  - red, then a new commit on `main`, then "Start again": the step runs on the new commit, and the
    session has the new base;
  - red, then "Start without the check": the session opens, and the brief has its line;
  - a run with commits that is started again: the step does not run;
  - the time limit; a missing `srt`; no check command.
- The web: the button shows only for this failure, and a screenshot check of the row and the page.
- Live (not in CI): on a small repo with a red test, one run with the real `srt` stops before coding.

## Known limits

- A flaky check can stop a run. "Start again" runs it again.
- A check that needs something the sandbox does not have (example: Docker) is red here. It was also
  red in the gate before, after the coding; now the owner sees it before.
