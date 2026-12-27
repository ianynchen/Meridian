# Test strength: planted bugs and rule scenarios (MERIDIAN-240)

Builds on the red proof (`2026-12-15-red-proof-design.md`, MERIDIAN-169). Parent spec:
`2026-12-09-development-stage-design.md`. Research: `docs/research/coding-and-review.md` §2.8 (100x),
§2.9 (pstack). Approved by the owner on 2026-12-26.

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
- The other languages in this PR. The owner wants them enabled (2026-12-26), so they come directly after it, with one
  ticket and one PR each, in the order Go (266), Rust
  (267), Java (268), Kotlin (269). Scala (270) is not needed yet (owner, 2026-12-26). The tools: `docs/research/coding-and-review.md`, "Tools that plant bugs, by
  language".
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
5. The command of StrykerJS may use local ports (`allowLocalBinding`). Not taken: no planted bugs for JavaScript and
   TypeScript.

## Part 1: planted bugs

### The step in the gate

It runs after the red proof and before the scans, in the clone, in `srt`.
Input: the clone at the head, the base commit, and the test entries of the proof scenarios.
Output: findings and one note.

1. **Is there something to do?** The changed files of `base..head` that are not test files (`is_test`),
   grouped by adapter. No such file: no step and no note.
2. **Are the checks green?** When a check command or a test of the red proof failed on the head, the
   step does not run: "Planted bugs: not done (the checks fail)". That finding comes first.
3. **Baseline.** The tests first run with no planted bug. Red: "not done (the tests fail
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
| Fetched with | `uvx`; the repo does not change | `npx`, also in a pnpm repo (tested); the repo does not change |
| Test runner | pytest | vitest or jest, at the repo's version |
| Changed lines | a filter on the tool's session (its documented interface) | `--mutate file:from-to` |
| Tests that run | see "Which Python tests run" | the tests that reach the line (`perTest`) |
| Bugs on one line | one | all, but one finding at most |
| Left out | type hints, decorators, `==` to `is`, log calls | text literals, log calls |
| Measured | about 3 s for each bug, one at a time | 125 bugs in 8 s |

- **Python, one at a time.** Copies of the clone could run at the same time, but an installed package
  points to the first clone, so a copy would test code with no bug in it.
- **Python, which bug on a line.** Comparisons and conditions first, then numbers and
  True/False, then the rest. The choice is the same in each gate.
- **Which Python tests run.** The test files that the run changed, those of the proof scenarios, and each test file
  that imports a changed module. The last group covers a refactor whose tests did not change: without it, each bug there
  would be a false finding. A file of the last group that is red in the baseline is left out, and the note says so. No test
  file at all: "not done (no test file for the changed code)".
- **How pytest starts.** As in the first command of a proof scenario that calls pytest: the red proof just ran it
  in this clone. Else `uv run pytest` with a `uv.lock`, else the `.venv` of the clone, else `python -m
  pytest`.
- **Another runner or language** gives "Planted bugs: not done for <files> (no tool for them)".

### What the sandbox needs (both tested on 2026-12-26)

- **StrykerJS opens a local port.** The sandbox refuses that. Only the command of StrykerJS gets
  `allowLocalBinding`, in a settings file of its own. Today only Gradle repos have it (owner ruling, MERIDIAN-168),
  because a command with it can reach each local port. The owner extended that ruling to this one
  command (decision 5). Effect: during this command, the tests that the agent wrote can reach the programs that listen on the
  same computer, for example a local database.
- **`uvx` cannot check certificates** in the sandbox with uv 0.14: "invalid peer certificate". The
  run's environment gets `SSL_CERT_FILE` with MERIDIAN-271, which also enables Go and Rust repos in a run.

### The finding

Source `gate:planted-bug`, severity Important, with the path, the line and the line's text as the quote:

> `refund.py:42`: `amount <= paid` was changed to `amount < paid`, and no test failed. Add or correct
> a test that fails with this change. If the change makes no difference that matters, dispute this and say why.

- **One finding for each line**, with all the changes on it that no test caught. It is known again by its source, file and
  line text: the present rule of `finding_key`. The reviewer judges the line with all its changes.
- **At most 7 findings for one file in the whole run** (Google's limit). The note gives the number of the rest.
- **Lines that no test runs** (only StrykerJS tells this) give one finding for the file, with the line
  numbers, not one for each line.
- **Closing.** Each gate runs the step again, and tries the lines of open findings first. A finding is `fixed` only
  when the step tried its line again and a test caught each change, or when the line is gone. Today the gate closes each
  finding that it does not give again. That is wrong here: with a step that was not done, or a line that the time limit or
  the limit of 7 left out, the finding was not tested. So the step also returns what it tried, and a finding
  outside of that keeps its state. If it was answered `fixed`, it starts no new round: it waits for the owner at
  the merge, with the text "not tried again: <reason>".

### A dispute

It goes to the reviewer, with the brief, the diff, the finding and the dispute, as for the red proof. The
reviewer accepts only in these cases:

- **No difference.** The code does the same with the change. Example: `len(x) != 0` to `len(x) > 0`.
- **A test catches it** that the step did not run. The dispute names it.
- **Not worth a test.** Only the words of a log line or of a message change, or it is a kind of code
  that this repo does not test (its instructions or its test setup show that). Example: the page
  components of `meridian-web`, whose tests cover only `src/lib`.

Accepted: closed. Rejected: it waits for the owner at the merge. A later gate raises neither again.

### What the owner sees

One note, next to the red proof: "Planted bugs: 71 of 74 caught. 3 findings."

**Telemetry** (no gate step has a metric today, so these are new, with the present OpenTelemetry setup):
- a counter of planted bugs, with the language and the result (caught, not caught, no test);
- a counter of steps, with the language and the result (done, not done and its reason);
- a histogram of the duration of the step;
- one log line for each step, and the same numbers in the event of the gate;
- one panel in the Grafana dashboard: caught and not caught over time.

No file name and no code go into a metric or a log.

### Settings

```toml
[development.planted_bugs]
severity = "important"       # "nit": shown, but no fix round and no block; "off": no step
max_minutes = 10             # for one gate, and at most half of the time that the gate has left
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
2. **When one is written.** For a realized acceptance criterion of the shape `invariant` ("always") whose inputs can vary,
   and where the component keeps a total, a limit or a state that many inputs can break. Not when two or three
   examples show the same. Example with no rule: "Meridian does not approve a PRD that an import creates" is `invariant`,
   but nothing varies. Code cannot tell these two apart, so this is a rule of the prompt and a question of the document's
   review (`review_criteria`), and not a check of code. The FRD does not change.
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
- In Python, a test that reaches the changed code only through another module does not run, so a finding can be false. The
  agent disputes it with the name of that test, and the reviewer accepts. In the measurement, the full suite caught
  no bug that the PR's own test files missed.
- A repo with CI runs no gate after the PR opens, so the last check is before it, as for the red proof.
- After an accepted "no test runs these lines", later lines of that file are not raised either.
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
- Closing: a finding stays when the next step is not done, and when the time limit leaves its line out.
- A refactor with no changed test file: the tests that import the module run, and no false finding comes.
- The document model v32 takes a `rule` scenario, and a v31 document stays valid.
- Telemetry: the numbers of a step, and no file name in them.
- Live, with the subscription and not in CI: one small work order with a `rule` scenario, end to end.

## Left to the builder

File and function names, the exact list of left-out changes in each tool's own terms, and the texts of the prompts.

## Changed while building

Where this list and the text above disagree, this list is right. The numbers are those of the build's record.

- **R9.** Cosmic Ray gets one session for each file and group of lines, not one filter on one session: the tool
  runs the bugs of a session in random order, and the lines of open findings must come first.
- **R10.** On a line with a comparison, the change of the edge (`<=` to `<`) comes first.
- **R14.** Only listed options of the proof command's `pytest` are kept, and each `--name=value` that does not
  choose tests or change the report. A repo that needs another flag gets "not done".
- **R16.** StrykerJS changes the files in the lent clone (`inPlace`), not in a copy: a copy does not find the
  `node_modules` of a workspace.
- **R17.** StrykerJS plants no bug in `*.config.*` files: no test reaches them.
- **R18.** When no test reaches any changed file of a JavaScript package, the note says "no test file for the changed
  code" and there is no finding, as for Python.
- **R19.** StrykerJS also plants no bug in `*.setup.*` and `*.stories.*` files.
- **R22.** The example with no rule in the prompt is "A loan that the night job creates has no hold", not the PRD
  example above: a test keeps the words of the evaluation cases out of the prompts.
- **R23.** The review criterion `plannable` says what an exact `expected` is for a `rule` scenario, and the PR
  review has the same rule as the code review.
- **R24.** The test of a rule has a fixed seed, no time limit for one input, a new state for each input, and takes a few
  seconds: a test with random inputs makes the gate and CI unstable.
- **R25.** Cosmic Ray plants no bug in the Python files of a folder named `migrations` (Django, Alembic): no test
  asserts on them, so they give only disputes. Not tested then: a data migration that is written by hand.
