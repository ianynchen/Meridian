# Planted bugs for Rust Implementation Plan (MERIDIAN-267)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** the planted-bugs step of the gate works on Rust files, with cargo-mutants.

**Architecture:** one new adapter, `development/cargomutants.py`, in the list of `planters.py`. It uses `run_each`
and `Bug` of MERIDIAN-266. No change of the common contract.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md`. **Starts after** the merge of MERIDIAN-266.

## Global Constraints

- cargo-mutants **27.1.0** (the current release on 2026-12-27; look it up again before the build). No local ports.
- An adapter only starts its tool and reads its report. It does not import `coding.py`.
- A report is data that the agent's tests could change: a wrong shape is `NotDone("report", ...)`, never an error.
- No CI test starts the real tool. The live test runs with `MERIDIAN_RUN_SANDBOX_LIVE=1`.
- TDD. Texts for the owner in Simplified Technical English.

## Facts, tested with the real tool on 2026-12-27

1. `--in-diff` needs paths relative to the workspace: `git diff --relative`. Else "No mutants to filter", exit 0, no report.
2. By default it tests in a copy, and a path dependency outside the workspace fails there. `--in-place` works. The clone
   is lent, so what it leaves goes away.
3. Without `--test-workspace true`, a test in another crate does not count.
4. Report `mutants.out/outcomes.json`: for each bug `file`, `function.span`, `span`, `replacement`, `genre`, and
   `summary` (`CaughtMutant`, `MissedMutant`, `Timeout`, `Unviable`). It has no "no test runs this line".
5. Exit codes: 0 all caught, 2 missed, 3 a timeout, 4 the tests or the build fail before a bug.
6. The book of the tool says: it does not understand conditional compilation, and reports functions for other platforms
   as missed. Confirmed on macOS with `#[cfg(target_os = "linux")]`.
7. The compiler can answer fact 6. Put `\n; compile_error!("<n>"); ` before the last `}` of each function with a missed
   bug, then one `cargo check --workspace --tests --keep-going --message-format=json`: each function that is part of the
   build gives its error, a function under `cfg(linux)`, `cfg(windows)` or a feature that is off gives none (0.5 s).
   An error in one crate stops the crates that depend on it: take the probes that answered out, and check again, until
   no new one answers.
8. In the real sandbox (macOS): the install with `cargo install` takes 22 s the first time and 0.2 s after that, because
   `CARGO_HOME` is in the cache of the run. The program is in `$CARGO_HOME/bin`, which is not on `PATH`. 13 bugs on a
   small crate ran in 5 s, with 5 false "missed" on the Linux function (fact 6).

## Review Focus

- `#[cfg(...)]` on a function, an `impl`, a `mod` and a whole file; a feature that is on by default.
- A repo with the workspace in a subfolder, and one with two workspaces: one that fails does not hide the other.
- A `.cargo/mutants.toml` of the repo cannot change our run (`--no-config`).
- The time limit in the middle: `outcomes.json` keeps the bugs that ran (test it; not yet known).
- `RUSTFLAGS` and `.cargo/config.toml` of the repo: the tool does not read the second.

### Task 1: The adapter

**Files:** Create `development/cargomutants.py`, `tests/unit/test_cargomutants.py`; modify `planters.py`,
`languages.py`, `RUNBOOK.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, the example toml, the core version (0.28.0), the live
test `test_planted_bugs_live.py`.

**Produces:** `class CargoMutants` with `language = "rust"`; `takes`: `.rs` files that `is_test` does not have;
`read_report(text, workspace) -> list[Bug]`.

- [ ] Install with `cargo install --locked --version 27.1.0 cargo-mutants` (fact 8). State the time in the RUNBOOK.
- [ ] One run for each workspace (`cargo locate-project --workspace`), through `run_each`.
- [ ] Command: `cargo mutants --no-config --in-place --in-diff <file in bench.out> --test-workspace true --output <folder in
  bench.out>`, one job.
- [ ] Results: `CaughtMutant` and `Timeout` caught, `MissedMutant` not caught, `Unviable` left out.
- [ ] `change`: from the replaced text and `replacement`, for example "`a + b`: `+` was changed to `-`".
- [ ] Exit 4: `baseline` when the tests are red, `tool` when the build fails, from the phase in the report.
- [ ] The probe of fact 7 for functions with a missed bug; a bug in code that is not built is left out, and the note
  names the file ("not part of the build on this system"). When the check itself cannot run, the missed bugs stay out
  and the note says so: no false finding.
- [ ] `languages.py`: `mutants::skip` and `mutants::exclude_re` that the agent adds are a silenced check, a finding.
- [ ] Live cases: tested code is caught, a weak test is not caught, a test in another crate counts, code for another
  platform gives nothing, a path dependency outside the workspace.
- [ ] Commit.

## Known limits (recorded, not built)

- A `#[cfg]` on one statement in a function that is built; `cfg` on a `const` initialiser (no function in the report).
- Doc tests count, because `cargo test` runs them.
