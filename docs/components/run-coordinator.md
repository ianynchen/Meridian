# Component: the run coordinator (design, 2026-12-03)

Spec: `docs/superpowers/specs/2026-12-03-run-coordinator-design.md`.

## 1. What it owns

`RunCoordinator` (`application/assistants/coordinator.py`) owns every chain: a run that
starts the next run. It also owns the current runner and the swap of the runner when
the settings change.

The runner prepares runs and does their work. It starts no next run. The API routes that
start a chain call `deps.coordinator.<op>`. Other routes use `deps.coordinator.runner.<op>`.

Chains it owns: the PRD start, the research start and its steps, the choice of research,
the review start, the review after a fix, the decisions callback, and the hooks of the
fix loop.

A test (`tests/architecture/test_chains_in_coordinator.py`) fails when a chain is
outside the coordinator.

## 2. The swap rule

The next step reads the current runner. A run in progress finishes on its own runner.
The old engine closes after its runs.

Example: the owner changes the model while a review runs. That review ends on the old
runner. The fix run that follows starts on the new runner.

## 3. Read a deciding setting when the step ends

A step reads a setting that decides what happens next (for example the research skip
mode) when the step ends, not when the chain starts.

## 4. Known issue

An in-memory handoff keeps the settings it was made with. A swap in the short gap while
a start prepares its first run is not yet covered. The probability is low. Record it;
fix it when it shows in real use.
