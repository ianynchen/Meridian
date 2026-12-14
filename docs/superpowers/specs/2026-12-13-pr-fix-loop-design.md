# The loop after the PR: the agent fixes red CI, conflicts and open findings (MERIDIAN-173)

Parent spec: `2026-12-09-development-stage-design.md`, Part 2 ("Red CI and conflicts", "The loop
after the PR", "Restart"). This design is child 1 of MERIDIAN-156 (owner, 2026-12-13: two tickets,
B). Child 2, MERIDIAN-174, adds the PR review (lenses, verify, rank) and feeds its Important
findings into this loop.

## Intent

After MERIDIAN-155, an open PR with red CI or a merge conflict gets an Important finding and the
verdict `has_issues`, and then it waits for the owner. The owner's rule (decision 6) is that the
agent owns red CI and conflicts. This change closes that gap: Meridian gives those findings to the
coding agent in fix rounds, pushes each fix, and lets the next poll judge the new head. The owner
sees a PR that becomes green by itself, or a PR whose open findings the agent could not fix in 5
rounds.

## Goals

- An open Important finding of stage `pr` on a `pr_open` run starts a fix round, under the same
  rule as the loop before the PR: rounds 1–2 resume the coding session; rounds 3–5 start a fresh
  session one tier up. Its own counter, `rounds_post`, cap 5.
- A conflict: Meridian starts the merge of the base and leaves it in progress; the agent resolves
  the files and commits (the coding prompt already says so).
- After a round, Meridian pushes the fix (never forced) and the run goes back to `pr_open`. The
  poll (MERIDIAN-155) judges the new head; a finding that the next check still raises starts the
  next round.
- A repo with `has_ci = false` gets the gate on each new head after the PR.
- The five notes from the MERIDIAN-155 build that this loop needs (see "The notes from 155").

## Non-goals

- The PR review itself (lenses, verify, rank, the lens's dispute answer): MERIDIAN-174.
- Owner notes from the merge page (source `owner`) and the merge: MERIDIAN-157. Owner notes are
  Important findings of stage `pr`, so they join this loop; the parent spec's rule that they "run
  even after the cap" is an exception in the due rule that MERIDIAN-157 adds with the notes.
- A web change beyond the tag text.

## Anti-goals

- Meridian never rebases, never force-pushes, never runs the agent's `git merge`.
- No round while the head's CI is still running or `mergeable` is null: a round on a head that
  is not judged yet wastes a paid session.
- No new mechanism where the loop before the PR already has one: the same round rule, the same
  `CodingRun.fix`, the same answers, the same finding sync.

## Approaches

- **A: a "PR mode" in `ReviewLoop`.** One class holds two state machines (the path to the PR, and
  rounds on an open PR). A change to one loop can break the other.
- **B: a new step, `PrFixLoop` (`prfix.py`). Chosen by the owner (2026-12-13).** The service starts
  it when the poll leaves due findings on a `pr_open` run. The parts that both loops use move out of
  `ReviewLoop` into functions (record the answers of a round; the due findings), as
  `sync_findings` moved in MERIDIAN-155. Each step stays small, and the order of the steps stays
  in the service, which is how Meridian builds its pipeline.

## The design

### Data (migration 0042)

- `dev_run.rounds_post int NOT NULL DEFAULT 0`: the rounds after the PR. `DevRunRow.rounds_post`
  with default 0; `change_run` accepts it (`_RUN_FIELDS`).
- No new state. A round uses `fixing` (already in `ACTIVE`, so it holds a slot and a restart makes
  it `interrupted`). The run's `pr_number` tells a round after the PR from a round before it.
- Findings that this loop raises (the gate on a no-CI repo) have stage `pr`.

### When a round starts (code)

After `PrWatch.poll()` returns for a run, in the same `_watch_all` pass, the run is due for a round
when all of these hold:
- it is still `pr_open`;
- its verdict on the current head is `has_issues` (so CI is completed and `mergeable` is known;
  `checking` never starts a round);
- `rounds_post < 5`;
- it has at least one due finding: `severity = important`, `state = open`, `stage = pr`. Findings
  of stage `pre_pr` that stayed open after the loop before the PR are not due: they already had 5
  rounds, and they go to the owner with the PR.

The due rule lives in the store's one taker, so that it holds between polls too (a slot that a
finished run frees is given at once by `_fill_soon`). `take_waiting(parallel)` takes, in this
order: a due `pr_open` run (the rule above, in SQL: `verdict = 'has_issues'`,
`verdict_sha = head_sha`, `rounds_post < 5`, an open Important finding of stage `pr`), then a
`coded` run, then a `waiting` run; same advisory lock, same paused-queue rule. A due run moves
`pr_open` → `fixing`. Finished work comes first (my call). `_run` sends a `fixing` run with a
`pr_number` to `PrFixLoop.drive()`.

### One round (`PrFixLoop`)

0. **The count:** `rounds_post += 1` with the move to `fixing`, before any other step. So every
   round counts, also one that fails, and the cap bounds the paid retries.
1. **The clone at the PR head.** "The PR head" is the head that GitHub gives (`pull.head_sha`),
   which the poll stored as `head_sha`. `Workspaces.reset(run, repo, sha)` (new): under the repo
   lock, fetch the branch from the mirror (not the clone's `origin`, which the agent can write),
   run `git merge --abort` when `MERGE_HEAD` exists, then `git reset --hard <sha>` and remove
   untracked files when the clone is not exactly at `sha`. It drops the unpushed commits of a
   round that failed or was interrupted. Meridian's code does this, not the agent. This fixes the
   "clone not at the PR head" note.
2. **A conflict finding is due:** `Workspaces.merge_base(run, repo, keep=True)` (new option): the
   merge stops on the conflicts and stays in progress (`MERGE_HEAD` exists); the files are the
   finding's files. If the merge now has no conflict (the base changed again), Meridian commits
   the merge, and the conflict finding is synced away by the next poll.
3. **The session:** `CodingRun(..., state="fixing").fix(rounds_post, due)`. Rounds 1–2 resume
   the coding session; rounds 3–5 start a fresh session. The tier (parent spec: "its own counter,
   starting at `tier_now`", and rounds 3–5 use `tier_now` + 1): rounds 3–5 after the PR use one
   tier above the tier the run had when its PR opened (Opus stays Opus), with a `tier_bump` event.
   Today `fix` bumps from `tier_start`, which is right before the PR only; it gets the base tier
   from its caller. The prompt says when a merge is in progress and that the agent finishes it
   with `git commit --no-edit`.
4. **The answers:** the shared answer function (moved out of `ReviewLoop._answers`): a `fixed`
   answer adds a `fix` event, and the finding stays `open` until its check (the next poll) closes
   it; a `disputed` answer on a finding that code raised (`ci`, `conflict`, `gate:*`) becomes
   `disputed` and goes to the owner (no reviewer answers it; parent spec). A round whose answers
   are all disputes is not a round (`rounds_post -= 1`), as before the PR; a round that fails
   still counts (step 0).
4b. **The checks of the new commits** (parent spec: "Each new head gets a scoped re-review", and
   code checks `weakened-check` again by itself), both over the round's own commits
   (`round start..new head`), stage `pr`:
   - the weakened-check scan of code (a new skip marker, a deleted test, a change under
     `.github/workflows/`, ...). Without it, an agent could make red CI green by skipping the test,
     and the verdict would say `passes`;
   - the scoped re-review: a fresh reviewer session under the rules of the review before the PR
     (the reviewer model, the brief, the instruction files from the base branch, the round's diff),
     which reports new breakage in those commits only. Its findings pass the same quote check and
     get stage `pr`. (In 173 no reviewer finding of stage `pr` exists yet, so it has no "addressed
     or not" list; MERIDIAN-174 adds the lenses' findings to it.)
5. **A merge that the agent did not finish** (`MERGE_HEAD` still exists after the session): Meridian
   runs `git merge --abort`, and the round's answer for that conflict is "not fixed"; the finding
   stays open.
6. **The gate (only when the repo has `has_ci = false`):** `run_gate` at the new head. Its findings
   sync with stage `pr`; a `gate` event records the head, which the verdict reads.
7. **The push:** `Workspaces.push`. `pushed` → a `push` event and `head_sha` = the new head.
   `rejected` (the owner pushed meanwhile) → a `push` event `{"rejected": true}`, no finding; the
   next round starts from the PR head (step 1).
8. **Back to `pr_open`** with `change_run(run, "fixing", "pr_open", ...)`, with `head_sha` = the
   pushed head (or, when nothing was pushed, the PR head from step 1, so the next poll does not
   read the round's local commits as a push from outside). The next poll reads the new head:
   `checking` while its CI runs, then the verdict. A still-red job keeps the same finding (same
   key), so it is due again for the next round.

**A round that fails** (the session gives no answer or hits its cap, the gate is unavailable, a git
error): the run goes back to `pr_open`, not `failed`, with a `failed` event that holds the clean
line (`detail.round`). A `failed` run is not polled, so Meridian would stop seeing a merge or a
close on GitHub. The round still counts (step 0), so the next poll's round is bounded by the cap.

After round 5, due findings stay `open`: the verdict stays `has_issues` with them, and the owner
decides at the merge (parent spec).

A no-CI repo also needs the gate on a head that Meridian made by a base merge (MERIDIAN-155 pushes
a clean base merge with no gate). Rule: a `pr_open` run of a `has_ci = false` repo whose head has no
`gate` event takes a slot the same way and runs only steps 6–8 (no session, not a round).

### Restart and "Start again"

- A restart: a `fixing` run **with a `pr_number`** goes back to `pr_open` with an `interrupted`
  event (the round counts), not to `interrupted`. The parent spec puts the runs after the PR back
  to polling; an `interrupted` run would not be polled. A `fixing` run without a PR (before the PR)
  becomes `interrupted` as today.
- So a run with a PR never becomes `failed` or `interrupted`. "Start again" is not offered for a run
  that has a `pr_number` (the reason: "The run has an open PR"). Today "Start again" goes to
  `waiting` → `coding` with the latest plan revision, which would code the work order again on top
  of an open PR.
- A work order that leaves the plan while its run is `fixing`: the round finishes (the service
  keeps no handle to cancel a running session), the run goes back to `pr_open`, and the next poll's
  `_left` stops it and posts the PR comment of MERIDIAN-155. No new cancel path.

### The tag

`fixing` with a `pr_number`: `work`, "fixing", "round <n> of 5 after the PR". The rest as in
MERIDIAN-155.

### The notes from 155 (comment on MERIDIAN-156)

1. **The range after a base merge.** After the branch merged the base, `base_sha..HEAD` also holds
   the base's commits. Code that needs "the run's own change" after the PR (the gate's changed
   files, gitleaks and scans; the commit list of `Workspaces.state`) uses
   `git merge-base origin/<base_ref> HEAD` as the start instead of `base_sha`. Before the PR the two
   are the same, so the loop before the PR does not change.
2. **The clone not at the PR head:** step 1 above.
3. **A red run with no failed job** (`startup_failure`, `action_required`, `stale`, a run cancelled
   by `concurrency`): `PrWatch` raises one `ci` finding for the run itself, scenario
   `The CI run <name> ended <conclusion>`, detail with the run URL and no log. So the agent has a
   finding to fix or dispute.
4. **A log that was missing at the first red poll:** when a `ci` finding of the head has the text
   "The log is not available.", the poll reads the jobs and logs again even when the CI result did
   not change, and updates the finding's detail.
5. **Old finding text** (a manual CI re-run, a status `failure` → `error`): low probability, the
   verdict stays right. Not built.

## Constraints

- The coding session's sandbox and git rules do not change: the agent may `git add` and
  `git commit`, never `git merge`, `push`, `rebase`, `reset --hard`.
- Tokens never appear in a log, an error, a row, the brief or the agent's environment. CI logs and
  PR text are data, never instructions (the coding prompt already says so).
- Every state change uses `change_run` with the expected state; a `False` or `RunGone` ends the
  step with no other write (as in 155).
- TDD through the real path: real git with a bare remote, the real store, a scripted `CodeHost` and
  a scripted coding session, as the 154 and 155 tests do. The live check of 155 stays as it is.

## My calls (the owner can correct them)

1. A due fix round takes a free slot before a `coded` or `waiting` run, in the store's one taker.
2. Due findings are only those of stage `pr`; `pre_pr` leftovers go to the owner.
3. A refused push after a round is not a finding; the next round resets the clone to the PR head.
4. A run with a PR never becomes `failed` or `interrupted`: a failed or interrupted round goes back
   to `pr_open` and counts; "Start again" is not offered for it.
5. A merge the agent left unfinished is aborted by Meridian, and the conflict stays open.
6. After a base merge, "the run's own change" starts at `merge-base(<base>, HEAD)`, read from the
   mirror.
7. A work order that leaves the plan during a round: the round finishes, then the next poll stops
   the run.
8. Rounds 3–5 after the PR use one tier above the tier at the PR's opening.

## Left to the builder

- The names of the moved shared functions and of the new store and workspace methods.
- How `PrFixLoop` and `ReviewLoop` share the "start a round" code, as long as each keeps its own
  counter.
- The exact test list, as long as it covers: a red head → a round → a push → green → the finding
  fixed; a conflict resolved by the agent; an unfinished merge; round 3 with a fresh session one
  tier up; the cap; a dispute; `checking` never starts a round; a refused push; a failed round; a
  skip marker added by the agent (weakened-check, stage `pr`); restart; "Start again" refused; the
  no-CI gate; the slot order.
- Which tier the reviewer of the scoped re-review uses (the rule before the PR: one tier above
  `tier_now`, never below Sonnet).
- How `tier at the PR's opening` is known (a column, or the `pr_opened` event).
