# Agents build the integration work orders: Implementation Plan (MERIDIAN-158, plan 2 of 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** in a system with one repo, an agent writes the system tests, Meridian proves them, and a second agent corrects the code that they
find wrong.

**Architecture:** the existing run, loop, gate and pages stay. A pure part `integration.py` has the rules (which agent, which files, which
problems). `scenariostep.py` runs the tests and the breaks and knows no agent. `CodingRun`, `ReviewLoop` and `PrFixLoop` ask these two parts.

**Tech stack:** Python 3.13, psycopg, yoyo; Next.js, Vitest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-29-integration-work-orders-design.md`. Read it with your task.

`A/` = `packages/meridian-core/src/meridian/application/`, `D/` = `A/development/`, `ST/` = `.../meridian/adapters/store/`,
`P/` = `A/assistants/prompts/`, `CT/` = `packages/meridian-core/tests/`, `W/` = `apps/meridian-web/src/`.

## Pull request

One pull request, tasks 1 to 8, from `main`. Tasks 1 to 4 do not need plan 1 and are built while plan 1 waits for its merge. The branch
takes `main` after that merge, before task 5. Only a whole flow is merged: a half flow would start runs that cannot end.

## Global constraints

- An integration run is a run whose component is `INTEGRATION` (`A/docmodel/queue.py`). Only `D/integration.py` compares this name for a run.
- For a component work order nothing changes: the same prompts, sessions, findings, gate and texts. The existing tests stay unchanged.
- The test agent never changes product code. The correction agent never changes a protected file. Code checks both.
- No new run state. The cap of 5 rounds is for both agents together. Rounds 1 and 2 resume a session; from round 3 a new session, one tier up.
- The sources of the new findings: `gate:scenario-test` and `gate:scenario-break`. Both are Important.
- Texts for the owner in Simplified Technical English. Each portal change goes through impeccable, with a screenshot check.
- New files stay under 300 lines. Tests first, against a real Postgres (only `_test` databases). Start each test run through `$S/run.sh`.
  Create nothing outside the scratchpad. Run no command that deletes.

## Review focus

- "Start again" after each end: design gap, dispute, failure in round 3, `needs_services`, a hard stop of Meridian during a break. No earlier
  correction is lost, and no session starts without work.
- An owner answers "the test is right": the red test is open again, goes to the correction agent, and cannot be disputed a second time.
- A correction agent that changes a protected test and then reports success: nothing of it is pushed, and the clone is as before the round.
- Two scenarios in one test file, one red and one green: only the red one is a finding, and the breaks wait.
- A base merge after the pull request that changes a protected file: this is not a change by the correction agent.

---

### Task 1: The start rules

**Files:** modify `D/standing.py` (`queue_orders`), `D/readiness.py` (`Order`, `to_start`, `start_reason`, `tag`, new `integration_repo`),
`D/service.py` (`_tag`), `A/projects/ready.py`, `D/coding.py` (`work_orders`), `A/docmodel/integration.py`; tests
`CT/unit/test_development_readiness.py`, `test_development_queue_orders.py`, the unit tests of `ready.py`,
`CT/integration/test_development_service.py`.

**Produces:**

```python
def integration_repo(place: Placement, repos: Sequence[RepoRow]) -> RepoRow | str
def any_work_order_section(doc_type: DocumentType) -> Section | None   # docmodel/integration.py: component or integration
```

`integration_repo`: the repo when `repos` has exactly one row and each component of `place` resolves to it with `component_repo`. More than
one row: "the system has more than one repo". A component without a repo: the text of `component_repo`. `Order.repo` of an integration order
is this result. `to_start` leaves out an integration order whose `repo` is a text, and `start_reason` ignores it. The tag of such an order
is "not built yet" with the line "built by hand: <text>". `work_orders()` uses `any_work_order_section`.

- [ ] **Tests first:** one repo: the order is in `to_start`, needs its ticket and the check command as the others; two repos: not in
  `to_start`, the reason does not block the wave, tag and "Build IWO-… by hand" as now; a component whose repo is new: its text; a poll
  does not stop an integration run as "left the plan", and does when the plan lost the work order; a wave with only integration orders
  starts.
- [ ] Implement, green, static checks, commit `feat: integration work orders of a system with one repo can start (MERIDIAN-158)`.

### Task 2: The rules of an integration run

**Files:** create `D/integration.py`; modify `D/languages.py` (package manifests), `D/ports.py` (`DevRunRow`), `ST/store.py`; create the next
migration in `ST/migrations/`; test `CT/unit/test_integration_run.py`, `CT/integration/test_development_store.py`.

**Produces:**

```python
Taker = Literal["tester", "corrector"]
@dataclass(frozen=True)
class Break:
    scenario: str; path: str; old: str; new: str; why: str
@dataclass(frozen=True)
class IntegrationRecord:       # dev_run.integration jsonb, null for a component run and before the first accepted report
    protected: tuple[str, ...]
    corrector_session: str | None = None
def is_integration(run: DevRunRow) -> bool
def product_code(path: str) -> bool      # a known language, and not is_test, is_config or a package manifest
def protected_of(paths: Sequence[str]) -> tuple[str, ...]     # without configs, package manifests and lock files
def taker(f: FindingRow, protected: Collection[str], code_changed: bool) -> Taker
def next_taker(findings: Sequence[FindingRow], protected, code_changed) -> tuple[Taker, list[FindingRow]]    # tester first
def tester_problems(report, changed: Sequence[str], text_of: Mapping[str, str | None], proof: Sequence[str]) -> list[str]
def protected_problems(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]     # path -> blob id
```

`taker`: `detail["taker"]` when it is there (a handed-over finding); else the table of part 5 of the spec.

- [ ] **Tests first:** each row of the table; an `owner` note with and without changed code; a handed-over finding; `Package.swift`,
  `vitest.config.ts`, `uv.lock` and `tests/data/orders.json`; a report with a break for no scenario, two breaks for one, `old` not in the
  file, `old` two times, `new` equal to `old`, a `path` that is a test; product code changed; a protected file changed, deleted, moved;
  the record survives a store round trip, and is null for an old run.
- [ ] Implement, green, static checks, commit `feat: the rules of an integration run (MERIDIAN-158)`.

### Task 3: The scenario step

**Files:** create `D/scenariostep.py`; modify `D/gate.py` (its sandbox becomes one context manager that both callers use), `D/ports.py`;
test `CT/integration/test_scenario_step.py`.

**Produces:**

```python
SCENARIO_TEST, SCENARIO_BREAK = "gate:scenario-test", "gate:scenario-break"
@dataclass(frozen=True)
class ScenarioTest(ProofTest):
    services: Literal["none", "local", "docker"]
@dataclass(frozen=True)
class ScenarioResult:
    findings: list[NewFinding]; note: str; outputs: Mapping[str, str]      # scenario -> the end of the output with its break
class ServicesMissing(Exception)      # str is the text of `services_reason`
async def scenario_step(run, workspaces, tests, breaks, *, head, access, call, deadline) -> ScenarioResult
# gate.py
@asynccontextmanager
async def run_sandbox(run, workspaces, settings, access, deadline) -> AsyncIterator[Call]
run_gate(..., scenarios: Scenarios | None = None)      # given: the scenario step in place of `red_proof`
```

The break is written into the clone inside `workspaces.lent(run, head)`. Its path passes the checks of `scratch` (no link, inside the
clone). One command that proves two scenarios runs once on the head and once for each break. The limits are those of `redproof.py`.

- [ ] **Tests first**, in a real clone with a small two-module package: all green and each break red gives no finding, with the output of each
  break; a red test gives one `gate:scenario-test` with its scenario and output, and no break runs; a break that stays green gives
  `gate:scenario-break` with the exact text of the spec; `old` gone gives `gate:scenario-break` "give a new break"; a break that makes
  the test wait ends at its own limit and counts as red; `services="docker"` without Docker raises before a command runs; after success,
  error and cancel the clone is at the head and clean; `run_gate` without `scenarios` gives the same result as before.
- [ ] Implement, green, static checks, commit `feat: Meridian runs the system scenarios and their breaks (MERIDIAN-158)`.

### Task 4: The brief and the prompts

**Files:** modify `D/brief.py`, `D/coding.py` (`read_brief`), `A/decisions/for_run.py` (`for_work_order`), `P/__init__.py`; create
`P/integration-test-system.md`, `P/integration-test.md`, `P/integration-test-fix.md`, `P/integration-correct.md`; test
`CT/unit/test_development_brief.py`, `CT/unit/test_prompts*.py`, `CT/integration/test_development_service.py`.

**Produces:** `read_brief` works for both plan types. `integration_test_system()`, `integration_test_prompt(...)`,
`integration_test_fix_prompt(...)`, `integration_correct_prompt(...)` in `P/__init__.py`. The correction agent keeps the system prompt `code-system.md`.

The brief of an integration run: "Work order", "Scenarios" (in full, from the plan), "Key flows", "Criteria", "Integration Summary", "Rules
of the run", "Checks" (from `integration-summary`), "Answers", its own open findings, "Decisions in force". `for_work_order` with the
component `integration` gives the decisions of the whole TDD. `record/` also gets `low-level-tdd-<component id>.md` for each component of the
scenarios. For a review (`decisions=False`), one more part "Questions for the review" has the three questions of part 7 of the spec.

- [ ] **Tests first:** the brief of a plan with two scenarios has each of the parts and no "Not found"; the checks come from the summary; the
  decisions of two components are both in it; the record has two low-level TDDs; the review form has the three questions, the coder's form
  has not; the brief of a component work order is equal to the one of before.
- [ ] Write the prompts from parts 3, 5 and 6 of the spec, each rule with an example. The test agent's prompt says that a red test is a good
  result, and that it is told so because it did not write the code. The correction prompt lists the protected files by path.
- [ ] Green, static checks, commit `feat: the brief and the prompts of an integration run (MERIDIAN-158)`.

### Task 5: The test agent's session

**Files:** modify `D/coding.py` (`drive`, `_code`, `_open_code`, `_problems`), `D/report.py`; test
`CT/integration/test_integration_runs.py` (new, with the scripted engine of `test_development_service.py`).

**Consumes:** tasks 2 and 4, `needs_services` of plan 1. **Produces:** `TESTER_SCHEMA` = `SCHEMA` with `services` in each test and with `breaks`.
At an accepted report, `dev_run.integration` has the protected files.

On "Start again": a session only when there is no record yet, when the newest stop has an answer of the owner, or when an open finding has the
taker `tester`. Else `drive` returns `coded` with the stored report. "The commits of this session" start at the head before the session.

- [ ] **Tests first:** a good session: the report, the protected files and the breaks are stored, state `coded`; product code in a commit goes
  back as a problem, and an earlier correction on the branch does not; a red test in the report is accepted; "Start again" with a record and
  no work opens no session; with an owner's answer it opens one, and the brief has the answer; a failed session leaves no record.
- [ ] Implement, green, static checks, commit `feat: an agent that did not write the code writes the system tests (MERIDIAN-158)`.

### Task 6: The loop before the pull request

**Files:** modify `D/loop.py` (`_steps`, `_fix_rounds`, `_after_round`, `_gate`, `LoopOutcome`), `D/coding.py` (`fix`), `D/report.py`,
`D/findings.py` (`record_answers`), `D/service.py` (`_close`, `_raise_gap`), `D/workspace.py` (blob ids of paths); test
`CT/integration/test_integration_runs.py`.

**Produces:**

```python
CodingRun.fix(..., taker: Taker | None = None)       # None: as today
INTEGRATION_FIX_SCHEMA                                # FIX_SCHEMA with the action "other_agent" and `breaks`
FixOutcome.breaks: tuple[Break, ...] = ()
LoopOutcome.state: Literal["pr_open", "failed", "stopped"]; LoopOutcome.gap: dict[str, str] | None
```

- The scenario step runs first in `_steps`, before the review, and after each round. In the gate it runs when the head is not the one of its
  last green result.
- A round takes the findings of `next_taker`. The session is `run.session_id` for the tester and `record.corrector_session` for the
  corrector; no session yet, or round 3 and later: a new one with the brief.
- `other_agent` sets `detail["taker"]` and `detail["handed_over"]`; the finding stays open. A second hand-over of one finding is a problem
  that goes back to the agent. A round with only hand-overs or disputes does not count, as today.
- After the corrector, `protected_problems` compares with the start of the round. Still different after the last attempt: the clone goes
  back to that head and the run fails with "The correction agent changed the protected file <path>". `Workspaces.reset` does not fit: it
  reads the branch from the remote, which has none before the pull request. Add `put_back(run, sha)` for the clone only.
- A disputed `gate:scenario-test` ends the loop as `stopped`. `_raise_gap` raises a blocking question on the TDD, with the scenario, what the
  test expects, what the code does, and the evidence. On "Start again" these findings close; a test that is red again gives a new finding with
  the owner's answer and `detail["refused"]`, which the existing check does not let an agent dispute.
- `ServicesMissing` ends the run as `failed` with its text.

- [ ] **Tests first:** green at once: no correction session, review, gate, pull request; red, corrected, green, with the test file untouched;
  a break not found: the tester's session is resumed, and the corrector has none; both kinds open: the tester first; a changed protected
  file: put back, nothing pushed; a hand-over in both directions, and a second one refused; a dispute: `stopped`, one open question, the
  answer, "Start again", still red, the second dispute refused; round 3: a new session one tier up; the cap with a red scenario: a pull
  request with the finding in its text; the switch off between the session and the step: `failed` with the switch text; a hard stop during a
  break: the next start has a clean clone; a component run opens the same sessions with the same prompts as before.
- [ ] Implement, green, static checks, commit `feat: a second agent corrects what a system test finds (MERIDIAN-158)`.

### Task 7: After the pull request, and its text

**Files:** modify `D/prfix.py`, `D/publish.py` (`pr_body`), `D/watch.py` or `D/verdict.py` only when the proof ids come from the parent document;
test `CT/integration/test_development_prfix.py`, `test_development_publish.py`, `test_integration_runs.py`.

- A round takes the findings of one agent; the others stay open for the next round. The scenario step runs before the push, with and without
  CI. Protected files are compared after the base merge. A dispute stays `disputed` on the page and does not stop the run.
- `pr_body` has the part "Defects that the system tests found": for each fixed `gate:scenario-test`, the scenario and the commit. No part when
  there is none.

- [ ] **Tests first:** an owner's note after a green run without corrections goes to the tester, else to the corrector; a repo with CI: a round
  that breaks a scenario gives a finding before the push; a merge that changes a protected file is no problem; a correction that changes it
  fails the round; the part of the text with one defect, and without; the verdict finds the tests of the system scenarios.
- [ ] Implement, green, static checks, commit `feat: integration runs after the pull request (MERIDIAN-158)`.

### Task 8: The pages, the runbook and the live run

**Files:** modify `D/readiness.py` (`tag`), `W/` only where a text or a new field shows, `docs/RUNBOOK.md`, version numbers; create
`CT/live/test_integration_run_live.py`; test the unit tests of `tag` and the web tests of the work order page.

- The lines under the tag: "the test agent", "the scenarios run", "corrects the code · round 1 of 5", "corrects the test · round 1 of 5".
  The work order page shows the breaks with their result in the report part.
- **Live test** (`MERIDIAN_RUN_AGENT_LIVE=1`): a small Python repo with the modules `orders` and `billing`. Orders gives dollars, Billing reads
  cents, and each module's own tests are green. One integration work order goes from start to an open pull request on the fake code host. Check:
  the test uses both real modules, Billing or Orders is corrected by another session, the test file has only commits of the test agent, the
  break was found, and no container is left.

- [ ] **Tests first** for the texts. Implement with impeccable, and check a rendered screenshot in the light and the dark theme.
- [ ] Run the live test. A failure is a defect to correct before the pull request, or a limit to report.
- [ ] Green, static checks, commit `feat: the pages and the runbook for integration runs (MERIDIAN-158)`.

## At the end

Whole-branch review on the most capable model, full gate with the live tests, pull request, then MERIDIAN-158 to Done after the merge.
