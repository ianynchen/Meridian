# RunCoordinator: one place for every run chain

Status: approved by the owner, 2026-12-03.

## Why

Some runs start the next run by themselves: research then the PRD draft, research then
Describe, a builder pass then the review, the consistency pass then the review (or the fix of
stale blocks), the executor pass then the review then the review-fix loop, a plan's review then
the review-fix loop, and (PR #136) the research check then the research in `rule` mode. Today
each chain is written inside `DraftRunner` (`runner.py`: `_then_draft`, `_then_describe`,
`_build_then_review`, `_consistency_then`, `_execute_then_review`, `_review_then_fix`,
`_then_rule`; the loop itself in `fix_loop.py`, called with the runner's own methods). So a
step knows which step comes after it, against owner ruling 10 ("build every step as a component
so we have option to reshuffle the steps"; the order lives outside the steps).

The coming settings page (`docs/superpowers/specs/2026-12-02-settings-page-design.md`) swaps the
runner and the engine when the owner saves. The owner decided (2026-12-03) that the later steps
of a chain must use the new settings, and that one central place should own the chains and the
current settings: the **RunCoordinator** (name chosen by the owner).

## Goals

1. A `RunCoordinator` owns every chain. A step only starts its run and does its work; no step
   starts another step.
2. The coordinator holds the current runner (and through it the engine and the settings), and
   starts every next step of every chain through it. Swapping the current runner makes each
   later step use the new one; a run that already works finishes on the runner it started on.
3. The API (and every other caller that starts runs) goes through the coordinator, so a later
   swap reaches every request.
4. A shutdown waits for the runs of every runner the coordinator has held.
5. No change of behaviour: each chain does exactly what it does today, and a test pins each one.

## Non-goals

- No table of rules: the chains move as code (owner, 2026-12-03: "We don't need a table for
  settings. Will plan on reshuffle capabilities later").
- No settings page, no file writing, no reload from `meridian.toml` (the settings page builds on
  this).
- No change to the in-memory handoffs between steps (the builder result to its review, the stale
  blocks to the fix run, the fix loop's rounds).

## Anti-goals

- A chain never starts its next step on a runner that the coordinator no longer holds.
- The run lock is unchanged: each chain still takes the lock for its next run first, so no other
  run slips into the gap.
- No step is dropped or doubled by the move (the tests of today keep passing unchanged, except
  where they call a chain through the runner; those call the coordinator).

## Approaches

1. **Move the chains as they are (chosen by the owner, 2026-12-03).** The chain functions move
   out of `DraftRunner` into `RunCoordinator`, unchanged; the in-memory handoffs stay; each
   chain starts its next step through the coordinator's current runner. The order is in one
   place, as code; a table can come later in one file.
2. **A table driven by run-end events.** The most reshufflable form, and it survives a restart,
   but every in-memory handoff must first move into the run records: a much larger change.
3. **A mix (named rules, each a small function).** In between. Not chosen.

## The design

**The component.** `packages/meridian-core/src/meridian/application/assistants/coordinator.py`,
class `RunCoordinator`:
- `__init__(self, runner: DraftRunner)`: holds the current runner.
- `runner` (property): the current runner.
- `swap(self, runner: DraftRunner, close: Callable[[], Awaitable[None]]) -> None`: the new
  current runner, with the function that closes its engine; the old runner is kept until its
  runs end, then the coordinator closes its engine (my call: one owner of the engine's
  lifecycle; the settings page only calls `swap`).
- `async aclose(self) -> None`: waits for every held runner, then closes every engine it holds
  (it replaces the engine's `aclose` on `serve.py`'s exit stack, so no engine is closed twice
  or never).
- `async wait_idle(self) -> None`: waits until every held runner is idle (replaces the
  callers' `runner.wait_idle()`).
- The chain operations, one method for each entry point that today schedules a chain (named for
  what the caller asks, for example `start_prd`, `start_research`, `start_review`,
  `start_builder_pass`, `start_executor_pass`, `start_consistency`, and #136's
  `start_research_step` / `choose_research`): each starts the first run through the current
  runner and schedules the chain's work, whose next steps call `self.runner` (read at that
  moment, not captured at the start).
- Every other operation that starts a single run (draft, revise, options, design, lookup, …)
  is reached through the coordinator too: either a thin method or `coordinator.runner.<op>`
  read at the call, so a swap reaches it. The builder chooses one pattern and uses it
  everywhere.

**The runner after the move.** `DraftRunner` keeps the steps: the `start_*` methods that make a
run row (and its checks), the `run_*` methods that do a run's work, `_schedule` and
`wait_idle`. It loses the `_then_*` / `*_then_*` chain functions and the part of each `start_*`
that schedules a chain (that part moves to the coordinator's method of the same entry point).
`FixLoop` gets its `fix` and `review` steps from the coordinator (bound to the coordinator's
current runner at each call), not from the runner.

**Where the coordinator is built.** `serve.py` builds the runner as today, then the coordinator
around it; `AppDeps` holds the coordinator (it replaces `runner` there, or holds both with the
routes calling the coordinator: the builder chooses, and every route goes through the
coordinator). The CLI commands and the evals that start runs call the coordinator too.

**The swap (used by the settings page later).** `swap` changes `self._runner`. A chain whose
current step works on the old runner continues; its next step reads `self.runner` and so starts
on the new one. A run on the old runner is never moved.

**A setting that decides whether a next step runs** (my call, from the owner's "applies new
values to all subsequent tasks"): the chain reads it from the current runner when the step
ends, not when the chain starts. Today this is only #136's `rule` chain: when the check ends,
the coordinator reads `self.runner`'s `research_skip`; in `rule` it starts the research, in
`assisted` or `ask` it starts nothing (the dialog or the actions wait). With no swap, the
behaviour is today's.

**Known issue (low probability, recorded):** an in-memory handoff keeps the settings it was made
with. Example: a swap during a consistency pass; the fix run that follows gets the pass's
`_Sources`, read with the old source settings.

## Tests

- Each chain, through the coordinator, does what it does today (the existing chain tests move
  from `runner.<chain>` to the coordinator; where a chain has no test today, add one): research →
  draft (and the draft waits on a blocking question), research → Describe, builder → review,
  consistency → review, consistency with stale blocks → fix run, executor → review → fix loop,
  review → fix loop, and #136's check → research in `rule` mode.
- A swap in the middle of a chain: the step that works finishes on the old runner, and the next
  step starts on the new runner (two fake runners or two engines that record which one ran).
- `wait_idle` after a swap waits for the old runner's run.
- An architecture test: `runner.py` and the step modules do not start another step (for
  example, no `_then_` functions and no call from a `run_*` method to a `start_*` method of
  another verb); the chain functions live only in `coordinator.py`.

## Order of work

Owner, 2026-12-03: do not wait for a merge unless it is a must. So this is built now on a branch
from `main`, with the six chains that `main` has. When PR #136 is on `main`, the branch is
rebased and its seventh chain (`_then_rule`, `start_research_step`, `choose_research`) moves into
the coordinator in one follow-up commit, with its tests (including the read of `research_skip`
when the check ends). Then the settings page.

## Left to the builder

- The exact method names of the coordinator's entry points, following the runner's names.
- Whether `AppDeps` keeps a `runner` field (read from the coordinator) or only the coordinator.
- How the architecture test detects a chain inside a step (a name rule, an import rule, or an AST
  check), as long as it fails when a chain moves back into `runner.py`.
