# Test Strength Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Approved by the owner on 2026-12-26, with subagents.

**Goal:** The gate plants bugs on the changed lines and gives a finding for each one that no test catches, and a low-level TDD can state a rule that a test proves with generated inputs.

**Architecture:** A new step `planted_bugs` runs in the gate after the red proof, on the clone lent by `Workspaces`. It holds the rules, the limits and the findings; one adapter for each tool (Cosmic Ray, StrykerJS) only starts the tool and reads its report. The rule scenarios are a new version of the document model and changes of prompts.

**Tech Stack:** Python 3.13, asyncio, `srt`, Cosmic Ray 8.9.0 (by `uvx`), StrykerJS 10.2.0 (by `npx`), OpenTelemetry API, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-test-strength-design.md`

## Global Constraints

- Paths below without a root are in `packages/meridian-core/src/meridian/application/development/`. Tests are in `packages/meridian-core/tests/`.
- No new dependency of Meridian. Both tools are fetched at run time: `cosmic-ray==8.9.0`, `@stryker-mutator/core@10.2.0`, `@stryker-mutator/vitest-runner@10.2.0`, `@stryker-mutator/jest-runner@10.2.0`.
- Finding source `gate:planted-bug`. Defaults: severity `important`, 10 minutes, 100 bugs (Python), 7 findings for each file in the whole run.
- The step never raises for a problem of a tool or for its time limit: a note and no finding. Only a cancel and an error of git go up.
- The clone is at its head after each end, by `Workspaces._lent`.
- Only the command of StrykerJS gets `allowLocalBinding`.
- Each command of a tool runs in `srt` through `sandbox.shell`. A report file is data that the agent could change: open it with no link followed, at most 50 MB, and clean each text (`report.clean`) before it goes into a finding.
- No file name and no code in a metric or a log.
- The next adapters (Go 266, Rust 267, Java 268, Kotlin 269) come directly after this plan, one PR each. So nothing outside an adapter names a tool or a language, but the place that makes the list of adapters.
- One responsibility for each file: rules in `plantedbugs.py`, one file for each adapter, telemetry in its own file.
- Tests with the real tools are `live` tests: local only, never in CI. Only `_test` databases. Run no command that deletes files outside a test's own `tmp_path`.
- Each prompt that changes gets a new `version`, `updated` and `hash`, by the way that the repo has for it.
- Test first: see each new test fail before the code.

## Review Focus

1. A Next.js path with brackets, `src/app/documents/[id]/page.tsx`: the brackets are not a pattern, and the file is mutated. (Task 4)
2. A package in a folder of a larger repo, with a proof command `cd packages/x && uv run pytest tests/test_a.py`: pytest starts in the same way and finds the files. (Task 3)
3. A planted bug that makes a loop without end: it counts as caught after its own limit, and the step goes on. (Task 3)
4. A change with no code file (docs, a migration in SQL, only tests): no step and no note. A deleted file is never asked for. (Task 2)
5. An open finding whose line moved because the fix added lines above it: it is the same finding, and its line is tried first. (Task 2)

---

### Task 1: Settings

**Files:**
- Modify: `settings.py`; `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`_development`); `docs/meridian.example.toml`; `docs/RUNBOOK.md` (Set-up of `[development]`)
- Test: `apps/meridian-cli/tests/test_config.py`

**Interfaces (produces):**
```python
@dataclass(frozen=True)
class PlantedBugsSettings:
    severity: Literal["important", "nit", "off"] = "important"
    max_minutes: int = 10
    max_bugs: int = 100
    max_findings_per_file: int = 7
# DevelopmentSettings gets: planted_bugs: PlantedBugsSettings = PlantedBugsSettings()
```

- [ ] **Step 1: Failing tests.** No table gives the defaults. `[development.planted_bugs]` with `severity = "nit"`, `max_minutes = 3` gives these two and the other defaults. Each of these raises `ConfigError` whose text has `[development.planted_bugs]` and the key: an unknown key, `severity = "high"`, `max_bugs = 0`, `max_minutes = true`.
- [ ] **Step 2:** Run `python -m pytest -q apps/meridian-cli/tests/test_config.py`. Expected: the new tests fail.
- [ ] **Step 3:** Implement `_planted_bugs(raw: object) -> PlantedBugsSettings` in `config.py`, with the checks of `parallel` for each integer. Check that a save of the Settings page keeps the table (it keeps `[development]`): add a test when none covers a sub-table.
- [ ] **Step 4:** Run again: pass. Write the table with its four keys and their meaning in the RUNBOOK and the example file.
- [ ] **Step 5:** Commit `feat: settings of the planted bugs (MERIDIAN-240)`.

### Task 2: The step, the gate and the findings

**Files:**
- Create: `plantedbugs.py`
- Modify: `ports.py` (`PLANTED_BUG = "gate:planted-bug"`), `workspace.py`, `gate.py`, `findings.py` (`sync_findings`), `loop.py` (`_gate`, `_sync`), `prfix.py` (`_gate`)
- Test: `unit/test_planted_bugs.py`, `integration/test_development_gate.py`, `integration/test_development_findings_sync.py`, `integration/test_development_service.py`, `integration/test_development_prfix.py`, `integration/test_development_workspace.py`

**Interfaces:**
- Consumes: `PlantedBugsSettings` (Task 1).
- Produces, in `plantedbugs.py`:
```python
type Result = Literal["caught", "not_caught", "no_test"]

@dataclass(frozen=True)
class Bug:                       # one planted bug, as a tool reports it
    path: str                    # from the root of the clone
    line: int                    # 1-based, at the head
    before: str
    after: str
    result: Result

@dataclass(frozen=True)
class Target:                    # one changed code file; `lines` in the order to try
    path: str
    lines: tuple[int, ...]

@dataclass(frozen=True)
class Tried:                     # `complete` is False when the time or max_bugs cut it
    bugs: tuple[Bug, ...]
    complete: bool = True
    note: str = ""               # for example the test files that were left out

class NotDone(Exception): ...    # its text is the reason for the note

class Bench(Protocol):           # what an adapter may use
    repo: Path                   # the clone, at the head
    out: Path                    # a new folder in the run folder, for config and reports
    proof_commands: Sequence[str]
    proof_paths: Sequence[str]
    changed_tests: Sequence[str]
    max_bugs: int
    deadline: float              # loop.time()
    async def shell(self, command: str, until: float, *, local_ports: bool = False) -> tuple[int, str]: ...
    def read(self, name: str) -> str: ...   # a report in `out`; NotDone when absent, a link or > 50 MB

class Adapter(Protocol):
    language: str                # "python", "javascript"
    def takes(self, path: str) -> bool: ...
    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried: ...

@dataclass(frozen=True)
class Planted:
    findings: list[NewFinding]
    notes: list[str]
    untried: Mapping[UUID, str]  # open or rejected findings that this gate did not test, with the reason
    stats: list[Stats]           # one for each language: Task 6 reads it

@dataclass(frozen=True)
class Stats:
    language: str
    done: bool
    reason: str | None           # a fixed word: checks, baseline, no_tests, tool, report, time, runner
    caught: int
    not_caught: int
    no_test: int
    seconds: float
```
  `NotDone` therefore takes `(reason, text)`: the fixed word and the text of the note.
- `async def planted_bugs(run, workspaces, adapters, settings, *, base, head, tests, known: Sequence[FindingRow], checks_pass: bool, bench..., deadline) -> Planted`.
- `Workspaces.lent(run, head)`: a public context manager on `_lent(folder, head, [])`.
- `run_gate(..., known: Sequence[FindingRow] = (), adapters: Sequence[Adapter] = ())`; `GateResult.untried: Mapping[UUID, str]` (default empty), `GateResult.planted: list[Stats]` (default empty). Both loops pass the run's `gate:planted-bug` rows as `known`.
- `sync_findings(..., keep: Mapping[UUID, str] = {})`.

**Rules that the tests pin:**
1. Targets: added lines (`+`) of `diff0(base, head)`; no test file (`is_test`), no deleted file, no blank line. The lines whose text is the quote of an open known finding come first.
2. `severity == "off"`: nothing runs, no note. No target at all: no note. Targets that no adapter takes, only for code files of a known language (`.go .rs .java .kt .scala .rb .php .cs .swift .c .cc .cpp`): "Planted bugs: not done for <up to 3 files> (no tool for them)". Other files (Markdown, SQL, YAML) are not named.
3. `checks_pass` False: "Planted bugs: not done (the checks fail)", and no adapter runs. `gate.py` computes it: no finding with source `gate:check` or `gate:proof-command`.
4. The time: `min(now + 60 * max_minutes, now + (deadline - now) / 2)`, shared by the adapters, so the scans keep their time.
5. A finding: one for each line with `not_caught`. Text: `` `<before>` was changed to `<after>`, and no test failed. `` for each change, then "Add or correct a test that fails with this change. If the change makes no difference that matters, dispute this and say why." `path`, `line` and `quote` (the line at the head, stripped) are set.
6. `no_test` lines: one finding for each file, no quote. First line exactly "No test runs some changed lines of this file." (`finding_key` uses it), then "Lines: 12, 14-20." and the same last two sentences.
7. At most `max_findings_per_file`, counted with the `known` rows of the file in each state but `dropped`. A known one that comes again is always in `findings`. The note adds "<n> more not shown" for the rest.
8. `untried`: each known row in the state `open`, `disputed` or `dispute_rejected` whose line is still in the file and was not tried. A line that is gone counts as tried. Each known row, when the step is not done.
9. `sync_findings` leaves a row in `keep` in its state, writes "\nNot tried again: <reason>" at the end of its text (one time: a new reason replaces the old one), and does not put its id in the returned ids. So in `loop.py` it stays in `_waiting`, and starts no round.
10. Note when done: "Planted bugs: <caught> of <all> caught. <n> findings." With `complete` False: " The time limit or the limit of bugs stopped it." is added.

- [ ] **Step 1:** Write the unit tests of rules 1, 2, 4 to 8 and 10 with a fake `Adapter` that returns a list of `Bug`. Include Review Focus 4 and 5.
- [ ] **Step 2:** Run them: fail (no module). Implement `plantedbugs.py`. Run: pass. Commit.
- [ ] **Step 3:** Write the failing integration tests, on a real clone with a fake adapter: the clone is at its head after good, `NotDone`, a time limit, an exception of the adapter (a note, reason `tool`) and a cancel, when the adapter changed a file; the marker is there while the adapter runs; the gate with `gate:check` red does not run the adapter; `shell(local_ports=True)` gives a settings file with `allowLocalBinding: true`, and each other command one without it (the fake `srt` copies its settings file).
- [ ] **Step 4:** Implement `lent`, the bench and the call in `run_gate`. Run: pass. Commit.
- [ ] **Step 5:** Write the failing tests of rule 9 and of the loops: finding → fix round → next gate gives none → `fixed`; next gate `NotDone` → still open, no second round, the text has "Not tried again", and the verdict counts it; a rejected dispute that was not tried stays rejected; the same in `prfix` (its `closing` list does not hold it).
- [ ] **Step 6:** Implement. Run the three files: pass. Commit `feat: the gate has a step for planted bugs (MERIDIAN-240)`.

### Task 3: Cosmic Ray (Python)

**Files:**
- Create: `cosmicray.py`; `cosmic_ray_pick.py` (runs in the tool's own Python, never imported by Meridian: `cosmicray.py` copies its text into `bench.out`)
- Modify: `gate.py` or the place that makes the adapters
- Test: `unit/test_cosmicray.py`, `live/test_planted_bugs_live.py`

**Interfaces:** Consumes `Adapter`, `Bench`, `Target`, `Tried`, `Bug`, `NotDone`. Produces `class CosmicRay` (an `Adapter`, `language = "python"`, takes `*.py`).

**Rules that the tests pin:**
1. `uvx` needs `SSL_CERT_FILE` in the environment of a run: it is there with MERIDIAN-271 (merge main first). Change nothing for it here.
2. **Test files:** `changed_tests` and `proof_paths` that are `.py` (required), and each other test file of the head that imports a changed module (optional). The import is read with `ast` (`import a.b`, `from a.b import c` gives `a.b` and `a.b.c`); it matches a changed file when the dotted path of the file, or of its package for `__init__.py`, ends with that name. A relative import and a file that `ast` cannot read do not match. None at all: `NotDone("no_tests", "no test file for the changed code")`.
3. **pytest starts** with the text of the first proof command up to and with the word `pytest`. So `cd packages/x && uv run pytest tests/test_a.py` gives `cd packages/x && uv run pytest`. Else `uv run pytest` with a `uv.lock` at the root, else `.venv/bin/python -m pytest`, else `python -m pytest`. Test files are given as absolute paths, quoted, so that each start folder works. Options: `-q -x -p no:cacheprovider`, environment `PYTHONDONTWRITEBYTECODE=1`.
4. **Baseline** with `-rfE` and no `-x`: exit 0 goes on. Red only in optional files: they are left out, the note names how many, and the baseline runs once more. Else `NotDone("baseline", "the tests fail before a bug is planted")`.
5. **Tool:** `uvx --from cosmic-ray==8.9.0 cosmic-ray init|exec|dump`, the config and the session in `bench.out`, distributor `local`, `timeout` = 3 times the baseline's time + 10 s. The test command is `sh -c` with the text of rule 3. A test that reaches the timeout is `caught`.
6. **Pick** (`use_db`, `set_multiple_results` with `SKIPPED`): only the wanted lines, one for each line, at most `max_bugs`, in the order of `Target.lines`. Order on a line: comparisons, `and`/`or`/`not`, conditions; then numbers and True/False; then the rest; then the operator's name, so each gate picks the same. Left out: names that hold `BitOr`, `RemoveDecorator`, a comparison to or from `Is`/`IsNot`; lines that match `\b(log|logger|logging)\.\w+\(`.
7. `exec` stops at `bench.deadline`: the results so far count, `complete` is False. `dump` and the read of it get 60 s more. No result at all: `NotDone("time", "the time limit")`.
8. A tool that does not start (`init` fails): `NotDone("tool", "Cosmic Ray did not start")`; the last lines of its output go to the log only when they hold no code: log the exit code only.

- [ ] **Step 1:** Unit tests of rules 1 to 4, 6 (the pick on a list of `(operator, path, line)`: keep it a pure function in `cosmic_ray_pick.py`), and of the read of a dump (a real `dump` line of 8.9.0 as the test data). Run: fail.
- [ ] **Step 2:** Implement. Run: pass. Commit.
- [ ] **Step 3:** Live test, real `srt` and `uvx`, on a small repo that the test makes: `if amount <= paid` with a test only for `amount < paid` gives one finding with line and change; a second line that a test covers is caught; `while n > 0: n -= 1` with a bug that never ends is caught (Review Focus 3); a package in a sub-folder with the `cd` command (Review Focus 2); the clone's `git status` is empty after it.
- [ ] **Step 4:** Run the live test locally, read its output, put the times in the report. Commit `feat: planted bugs for Python with Cosmic Ray (MERIDIAN-240)`.

### Task 4: StrykerJS (JavaScript, TypeScript)

**Files:**
- Create: `strykerjs.py`
- Modify: the place that makes the adapters
- Test: `unit/test_strykerjs.py`, `live/test_planted_bugs_live.py`

**Interfaces:** Produces `class StrykerJs` (an `Adapter`, `language = "javascript"`, takes `.js .jsx .ts .tsx .mjs .cjs .mts .cts`, not `.d.ts` and not a config file by `findings.CONFIG_FILES`).

**Rules that the tests pin:**
1. **Package:** the nearest folder upward with a `package.json`; the targets are grouped by it, one run for each group. **Runner:** `vitest`, else `jest`, in `dependencies` or `devDependencies` of that package or of one above it. Its version is that of `node_modules/<runner>/package.json`, looked up from the package upward. No runner or no installed version: `NotDone("runner", "no vitest or jest")`. A link in `node_modules` is normal (pnpm): only the version text is read, and it must match `\d+\.\d+\.\d+[\w.+-]*`.
2. **Config** in `bench.out`: `testRunner`, `plugins` with that one runner, `reporters: ["json"]`, `jsonReporter.fileName` and `tempDirName` in `bench.out`, `coverageAnalysis: "perTest"`, `concurrency: 4`, `allowConsoleColors: false`, `mutator.excludedMutations: ["StringLiteral"]`, `mutate`: one `path:from-to` for each block of lines. The characters `[ ] { } ( ) * ? !` of a path are escaped, so `[id]` is a plain name (Review Focus 1).
3. **Command:** `cd <package> && npx --yes --package=@stryker-mutator/core@10.2.0 --package=@stryker-mutator/<runner>-runner@10.2.0 --package=<runner>@<version> stryker run <config>`, with `local_ports=True`. It is the only call with it.
4. **Report** (mutation testing report schema): `Killed`, `Timeout` → `caught`; `Survived` → `not_caught`; `NoCoverage` → `no_test`; `CompileError`, `RuntimeError`, `Ignored` are left out. `before` is the text at `location` in the report's `source`, `after` is `replacement`, each on one line and at most 120 characters. Paths become paths from the root of the clone. A bug whose line is not a wanted line, or matches `\b(console|logger|log)\.\w+\(`, is left out.
5. A red first run: `NotDone("baseline", …)`. The time limit: `NotDone("time", …)`, because the report comes only at the end. No report: `NotDone("tool", "StrykerJS did not start")`. A text that is no JSON of this form: `NotDone("report", "the report of StrykerJS cannot be read")`.

- [ ] **Step 1:** Unit tests of rules 1 to 5, with a small real report as the test data. Run: fail.
- [ ] **Step 2:** Implement. Run: pass. Commit.
- [ ] **Step 3:** Live test, real `srt` and `npx`: a vitest package with a file in a folder `[id]`, one caught bug, one bug that is not caught, one line that no test runs; a jest package with one bug that is not caught; a check that the clone's `git status` is empty.
- [ ] **Step 4:** Run it locally and put the times in the report. Commit `feat: planted bugs for JavaScript and TypeScript with StrykerJS (MERIDIAN-240)`.

### Task 5: Fix or dispute

**Files:**
- Create: `assistants/prompts/dispute-planted-bug.md`
- Modify: `assistants/prompts/__init__.py` (`dispute_planted_bug_prompt`, the same six parameters as `dispute_red_proof_prompt`), `review.py` (`answer`), `findings.py` (`record_answers`), `loop.py` and `prfix.py` (`_answers`: the package for this source too), `assistants/prompts/code-system.md` (the list of gate sources, near `gate:red-proof`)
- Test: `unit/test_development_review.py`, `integration/test_development_service.py`, `integration/test_development_prfix.py`

**Interfaces:** `ports.py` gets `JUDGED_BY_CHANGE = frozenset({RED_PROOF, PLANTED_BUG})`; each `== RED_PROOF` that decides who answers, or that builds the package, uses it.

The prompt follows `dispute-red-proof.md`: the finding is true, do not judge that; decide only if it needs a fix. `accept` in these cases, else `keep`:
- **No difference:** for no input that can reach the line does the code do something else. Name why.
- **A test catches it** that the step did not run. The dispute names it; run it only at the head, and read that it checks this line.
- **Not worth a test:** only the words of a log line or of a message change, or the repository does not test this kind of code (name the words of the instruction files or the test setup that show it).

With several changes in the finding, `accept` only when each one is such a case. "It is hard to test" is no reason. One example of each `accept` (`len(x) != 0` to `len(x) > 0`; a test in another file; a page component of a repo whose test setup covers only `src/lib`) and one of `keep` (`amount <= paid` to `amount < paid`: a payment of the exact amount changes).

`code-system.md`: "`gate:planted-bug`: Meridian changed this line and no test failed. Write a test that fails with that change, through the behaviour of the scenario. Do not change the code to make the finding go away, and do not test the text of a log. Dispute when the change makes no difference that matters, or when a test catches it: name the test."

- [ ] **Step 1:** Failing tests: the reviewer gets this prompt with the brief, the package, the finding and the dispute; accepted → `dispute_accepted`, and the next gate with the same bug adds nothing; rejected → `dispute_rejected`, counted at the merge, and starts no round.
- [ ] **Step 2:** Implement. Run the three files: pass. Commit `feat: a dispute of a planted bug goes to the reviewer (MERIDIAN-240)`.

### Task 6: Telemetry

**Files:**
- Create: `planted_metrics.py`
- Modify: `gate.py`'s callers `loop.py` and `prfix.py` (the event), `grafana/meridian.json`, the RUNBOOK's list of metrics
- Test: `unit/test_planted_metrics.py`, the present test of the dashboard file

**Interfaces:** `def planted_ended(stats: Sequence[Stats]) -> None`, with the shape of `run_metrics.py` (API only, `@cache`, an error never goes up):
- counter `meridian.planted_bugs`, unit `{bug}`, attributes `meridian.language`, `meridian.result` (`caught`, `not_caught`, `no_test`);
- counter `meridian.planted_bugs.steps`, unit `{step}`, attributes `meridian.language`, `meridian.result` (`done` or the reason word);
- histogram `meridian.planted_bugs.duration`, unit `s`, attribute `meridian.language`, the buckets of `run_metrics`;
- one `logger.info` line for each `Stats` with the same numbers.

The event `gate` gets `planted`: the list of `Stats` as dicts, only when the step ran.

- [ ] **Step 1:** Failing tests with the in-memory reader of the SDK, as the test of `run_metrics` does: the values and attributes of one `Stats`; no attribute holds a path; the event has the numbers.
- [ ] **Step 2:** Implement. Add one panel "Planted bugs: caught and not caught" (time series, by `meridian_result`) to the dashboard, in the way of the present panels. Run: pass. Commit `feat: metrics, log and a panel for the planted bugs (MERIDIAN-240)`.

### Task 7: Rule scenarios

**Files:**
- Create: `domain/docmodel/v32.yaml` (a copy of v31), `unit/test_docmodel_v32.py`
- Modify: `unit/test_declaration_freeze.py` (add 32), each test that expects the newest version 31; prompts `low-level-design.md`, `plan.md`, `code.md`, `code-system.md`, `code-review-system.md`; `docs/components/document-model-declaration.md`
- Test: `unit/test_low_level_phase.py`, `integration/test_low_level_design_runner.py`

**The model (v32, section `integration-scenarios` only):**
- `kind` values `[positive, negative, boundary, rule]`.
- `guidance` adds: "A `rule` scenario states what is always true: `given` is the state, `input` is what varies and its range, `expected` is what holds for each such input."
- the criterion `plannable` adds: "Does each realized `invariant` criterion whose inputs can vary, and each total, limit or state that many inputs can break, have a `rule` scenario? Raise nothing when two or three examples show the same."

**The prompts:**
- `low-level-design.md`, in the rule of Integration Scenarios: when to write a `rule` scenario and when not (spec, Part 2, point 2), with the refund example and the example with no rule ("Meridian does not approve a PRD that an import creates"). It does not take the place of the `positive` and `negative` scenarios.
- `plan.md`, step 3: a `rule` scenario goes in the work order that builds the state or the total that it is about.
- `code-system.md`, "Test first": the test of a `rule` scenario uses the usual library of the language for generated inputs (Hypothesis, fast-check, else the usual one). Add it to the development dependencies when it is missing. Generate the inputs that the scenario names, in its range. State the rule; do not repeat the calculation of the code. When a generated input finds a bug, also add that input as a normal test. `code.md`: one sentence that points to it.
- `code-review-system.md`, at `proof`: a `rule` scenario is met only when the test generates the inputs that the scenario names and asserts the rule; a test with fixed examples does not meet it, and a test that repeats the calculation of the code does not either.

- [ ] **Step 1:** Failing tests: v32 differs from v31 only in these places; a low-level TDD with a `rule` scenario is valid in v32 and refused in v31; a `rule` scenario alone does not satisfy the need for `positive` and `negative`; a plan can name it in `proof`; each prompt has its new rule.
- [ ] **Step 2:** Implement. Run: pass. Run the whole unit suite of the core: other tests can name version 31. Commit `feat: a low-level TDD can state a rule (MERIDIAN-240)`.

### Task 8: Documents, versions and the live run

**Files:**
- Modify: `CHANGELOG.md`, `docs/RUNBOOK.md` (the gate's tools: Node with `npx` for a JavaScript repo, `uv` for a Python repo; the notes "not done" with what to do for each), `docs/ARCHITECTURE.md`, the component page of the development stage, `docs/research/coding-and-review.md` ("Later" for the mutation check is now built), `packages/meridian-core/pyproject.toml` 0.26.0, `apps/meridian-cli/pyproject.toml` 0.14.0, and each file that pins them
- Test: `live/test_planted_bugs_live.py`

- [ ] **Step 1:** A live test with the subscription, not in CI: one small Python work order whose `proof` has a `rule` scenario, through the coding run and the gate of the loop. It passes when the test of the agent imports `hypothesis`, the red proof is good, and the event of the gate has the numbers of the planted bugs.
- [ ] **Step 2:** Run it and all live tests of Tasks 3 and 4. Put the output in the report.
- [ ] **Step 3:** Write the documents. Commit `docs: planted bugs and rule scenarios (MERIDIAN-240)`.
- [ ] **Step 4:** The full gate of the repository.
