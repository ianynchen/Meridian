# Test strength: planted bugs and rule scenarios (MERIDIAN-240)

Builds on the red proof (`2026-12-15-red-proof-design.md`, MERIDIAN-169). Parent spec:
`2026-12-09-development-stage-design.md`. Research: `docs/research/coding-and-review.md` §2.8 (100x),
§2.9 (pstack).

## Why

The red proof shows that a test checks something new. It does not show that the tests check enough.
Example from our own code (Tradewind PR #32): with the security floor of the built-in tools switched
off, no unit test failed. The PR had many tests, and CI was green.

Two known methods find this:

- **Planted bugs** (mutation testing). A tool makes one small change in the new code, for example `<`
  to `<=`, and runs the tests. When no test fails, the tests do not check that line.
- **Generated cases** (property-based testing). A test states a rule, for example "the refunds of an
  order are never more than its price", and a library tries it with many inputs.

## Goals

1. A changed line whose planted bug no test catches is a finding that the agent fixes or disputes.
2. A rule that is always true is written in the low-level TDD, and a test with generated inputs
   proves it.
3. The owner sees the result on the work order page and in the PR.
4. The limits and the severity can be relaxed with a setting.

## Non-goals

- A mutation score or a target percentage.
- A mutation tool of our own.
- Go, Rust and Java now: one ticket each, after this one, in that order. Kotlin and Scala: later, if
  needed.
- A check of code that the work order did not change.
- Live checks of the whole application, and model checkers.

## Anti-goals

- A gate that fails, or that runs without end, because of this step.
- Many findings about trivial changes, so that the agent writes tests that nobody needs.
- A clone that keeps a planted bug.

## Decisions of the owner (2026-12-26)

1. A planted bug that no test catches is an **Important** finding. The reviewer answers a dispute, as
   for the red proof. No score. Not taken: a report only; a required percentage.
2. The rule for generated cases is in the **design**, not chosen by the coding agent.
3. The gate runs the **standard tool of each language**: one common part, and one small adapter for each
   tool. Not taken: the agent plants the bugs; our own tool for all languages (Google's way: an own
   tool for ten languages).
4. "We can relax the constraints if we have to": see "Settings".

## Part 1: planted bugs

### The step in the gate

It runs after the red proof and before the scans, in the clone, in `srt`.
Input: the clone at the head, the base commit, and the test entries of the proof scenarios.
Output: findings and one note.

1. **Is there something to do?** The changed files of `base..head` that are not test files (`is_test`),
   grouped by adapter. No such file: no step and no note.
2. **Are the checks green?** When a check command or a test of the red proof failed on the head, the
   step does not run: "Planted bugs: not done (the checks fail)". That finding comes first.
3. **Baseline.** The tool first runs the tests with no planted bug. Red: "not done (the tests fail
   before a bug is planted)", with the last lines in the log. Without this check, each bug counts as
   caught. We made this error in the first measurement.
4. **Plant, on changed lines only**, and run the tests for each bug.
5. **Put the clone back on its head**, after each end of the step, with the marker file and the repair at
   the start of `serve` that the red proof uses (`Workspaces._lent`).

**The step never makes the gate fail.** A tool that cannot be fetched, a report that cannot be read, or
the time limit gives the note "not done (<reason>)" and no finding. For a time limit in Python, the
bugs that were tried count, and the note says so.

### The adapters

A common part has the choice of files and lines, the limits, the findings and the note. An adapter has
only: which files it takes, the commands to run, and how to read the report. Each adapter returns the same
list: path, line, the change, and `caught`, `not caught` or `no test runs it`.

| | Python | JavaScript, TypeScript |
|---|---|---|
| Tool | Cosmic Ray 8.9.0 | StrykerJS 10.2.0 |
| Fetched with | `uvx`; the repo does not change | `npx` or `pnpm dlx`, by the lock file; the repo does not change |
| Test runner | pytest | vitest or jest, at the repo's version |
| Changed lines | a filter on the tool's session (its documented interface) | `--mutate file:from-to` |
| Tests that run | the test files that the run changed, and those of the proof scenarios | the tests that reach the line (`perTest`) |
| Bugs on one line | one | all, but one finding at most |
| Left out | type hints, decorators, `==` to `is`, log calls | text literals, log calls |
| Measured | about 3 s for each bug, one at a time | 125 bugs in 8 s |

- **Python, one at a time.** Copies of the clone could run at the same time, but an installed package
  points to the first clone, so a copy would test code with no bug in it.
- **Python, which bug on a line.** Comparisons and conditions first, then numbers and
  True/False, then the rest. The choice is the same in each gate.
- **How pytest starts.** `uv run pytest` with a `uv.lock`, else the `.venv` of the clone, else `python -m
  pytest`.
- **Another runner or language** gives "Planted bugs: not done for <files> (no tool for them)".

### What the sandbox needs (both tested on 2026-12-26)

- **StrykerJS opens a local port.** The sandbox refuses that. Only the command of StrykerJS gets
  `allowLocalBinding`, in a settings file of its own. Today only Gradle repos have it (owner ruling, MERIDIAN-168),
  because a command with it can reach each local port. **This design extends that ruling to this one command.**
- **`uvx` cannot check certificates** in the sandbox with uv 0.14: "invalid peer certificate". The
  run's environment gets `SSL_CERT_FILE=/etc/ssl/cert.pem` when that file exists and the variable is not set.
  This also repairs a coding run that must download a Python package.

### The finding

Source `gate:planted-bug`, severity Important, with the path, the line and the line's text as the quote:

> `refund.py:42`: `amount <= paid` was changed to `amount < paid`, and no test failed. Add or correct
> a test that fails with this change. If the change makes no difference that matters, dispute this and say why.

- **Known again** by its source, file and line text: the present rule of `finding_key`.
- **At most 7 findings for one file in the whole run** (Google's limit). The note gives the number of the rest.
- **Lines that no test runs** (only StrykerJS tells this) give one finding for the file, with the line
  numbers, not one for each line.
- A test that catches the bug in a later gate closes the finding, as for each gate finding. Each gate
  runs the step again.

### A dispute

It goes to the reviewer, with the brief, the diff, the finding and the dispute, as for the red proof. The
reviewer accepts only in these cases:

- **No difference.** The code does the same with the change. Example: `len(x) != 0` to `len(x) > 0`.
- **Not worth a test.** Only the words of a log line or of a message change, or it is a kind of code
  that this repo does not test (its instructions or its test setup show that). Example: the page
  components of `meridian-web`, whose tests cover only `src/lib`.

Accepted: closed. Rejected: it waits for the owner at the merge. A later gate raises neither again.

### What the owner sees

One note, next to the red proof: "Planted bugs: 71 of 74 caught. 3 findings." The event of the gate gets
the numbers (planted, caught, not caught, no test, seconds), and the same metrics and log
as the other parts of a run get them.

### Settings

```toml
[development.planted_bugs]
severity = "important"       # "nit": shown, but no fix round and no block; "off": no step
max_minutes = 10             # for one gate, inside the gate's own time limit
max_bugs = 100               # Python; StrykerJS has only the time limit
max_findings_per_file = 7
```

All are optional, with these defaults. Where they come from: a large PR (394 changed source lines) gave
74 Python bugs, about 4 minutes at 3 s each.

## Part 2: rule scenarios

1. **The low-level TDD** (document model v32): an Integration Scenario gets a new kind, `rule`. `given` is the state,
   `input` is what varies and its range, `expected` is what is always true. Example: given "an order of any
   price", input "1 to 20 refunds of any amount", expected "the sum of the accepted refunds is never more than the
   price".
2. **When one is required.** A realized acceptance criterion of the shape `invariant` ("always") needs a
   `rule` scenario, unless it is in `proven_elsewhere`. Code checks this (`_design_2_missing`). The prompt also asks for one
   where the component keeps a total, a limit or a state that many inputs can break, and says not to write one
   when two or three examples show the same.
3. **The plan** names it in `proof`, as it does for each scenario. No new field.
4. **The coding agent** writes the test with the usual library of the language: Hypothesis (Python), fast-check
   (JavaScript, TypeScript), else the usual one of that language. It adds the library to the
   repo's development dependencies when it is missing. When a generated input finds a bug, the agent also adds that input
   as a normal test.
5. **The red proof** treats it as each other test. The code reviewer checks that the test varies the
   inputs that the scenario names, and that it states the rule and does not repeat the code.

Meridian loads none of these libraries. The repo's own test command runs them.

## Constraints

- Tradewind does not change.
- No database migration: a finding's source is text, and the gate's event is JSON.
- The report files come from a command in the sandbox: they are read as data that the agent could change, and texts are
  cleaned as the output of a check is.
- Existing documents stay on their version of the document model.
- One responsibility for each file: the common part, each adapter, and the step's place in the gate are separate.

## Known limits (recorded, not built)

- A test that the sandbox itself breaks makes the baseline red, so the step is not done. One Tradewind test
  does this.
- In Python, a test file that the run did not change does not run. In the measurement, the full suite caught
  no bug that the PR's own test files missed.
- One bug on a line can be caught while another on that line is not.

## Tests (through the real path, test first)

- The gate on a real clone, in `srt`, with the real tools (local only, not in CI): Python and TypeScript, each
  with a caught bug, a bug that is not caught, and a file that no adapter takes.
- With a small fake tool, in CI: red baseline, time limit, unreadable report, tool that cannot be fetched. Each gives
  its note, no finding, and a green gate.
- The clone is at its head after each end: good, error, time limit, cancel, and the marker of a hard stop.
- The loop: finding, fix round, closed; dispute accepted; dispute rejected; neither raised again; the eighth
  finding of a file is only counted.
- Only the command of StrykerJS gets local binding.
- Settings: `nit` starts no round; `off` runs nothing; an unknown key stops the start.
- The low-level TDD: an `invariant` criterion with no `rule` scenario is reported; one in `proven_elsewhere` is
  not.
- Live, with the subscription and not in CI: one small work order with a `rule` scenario, end to end.

## Left to the builder

File and function names, the exact list of left-out changes in each tool's own terms, and the texts of the prompts.
