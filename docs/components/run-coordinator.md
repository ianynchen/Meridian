# Component: the run coordinator (design, 2026-12-03)

Spec: `docs/superpowers/specs/2026-12-03-run-coordinator-design.md`.

## 1. What it owns

`RunCoordinator` (`application/assistants/coordinator.py`) owns every chain: a run that
starts the next run. It also owns the current runner and the swap of the runner when
the settings change.

The runner prepares runs and does their work. It starts no next run. The API routes that
start a chain call `deps.coordinator.<op>`. A route that starts a single run holds the
runner for the start: `async with deps.coordinator.use() as runner: run = await
runner.start_x(...)`. A route reads a setting with `deps.coordinator.runner.<name>`.

Chains it owns: the PRD start, the research start and its steps, the choice of research,
the review start, the review after a fix, the decisions callback, and the hooks of the
fix loop.

A test (`tests/architecture/test_chains_in_coordinator.py`) fails when a chain is
outside the coordinator.

## 2. The swap rule

The next step reads the current runner. A run in progress finishes on its own runner.
The old engine closes after its runs.

A runner is in use while a `use()` block holds it (a start prepares and schedules its
run; a chain's step works), and while a chain's first step works on it (the runner of the
entry that scheduled the chain). After a swap, the old engine closes when nothing uses
the old runner and its runs have ended. A chain's next step holds the new runner, so it
does not keep the old engine open.

Shutdown: a caller waits first with `wait_idle`, as `serve.py` does (a timeout cancels
the chains and the runs together); `aclose` then closes each engine once.

The caller of `swap` is the settings save in `serve.py`
(`apps/meridian-cli/src/meridian/adapters/cli/serve.py`): it builds the new runner from the
saved file and swaps it in.

Example: the owner changes the model while a review runs. That review ends on the old
runner. The fix run that follows starts on the new runner.

## 3. Read a deciding setting when the step ends

A step reads a setting that decides what happens next (for example the research skip
mode) when the step ends, not when the chain starts.

## 4. Known issue

An in-memory handoff keeps the settings it was made with. Example: a swap during a
consistency pass; the fix run that follows gets the pass's sources, read with the old
source settings. The probability is low. Record it; fix it when it shows in real use.
