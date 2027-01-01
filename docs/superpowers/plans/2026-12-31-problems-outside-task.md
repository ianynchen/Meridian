# Problems outside the task: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A real defect that an agent sees outside its task is on the work order page, where the owner presses "Make ticket" or "Drop" (MERIDIAN-296, MERIDIAN-181).

**Architecture:** The agent's problems become `pre_existing` findings of the run, as the reviewer's are. The owner's decision belongs to the problem (repo, file, line text) and is in one new table, which the page reads. `TicketService` keeps every rule about trackers; a new component keeps every rule about problems.

**Tech Stack:** Python 3, pytest, PostgreSQL (`_test` database), yoyo migrations, FastAPI, Next.js, Meridian prompt files, OpenTelemetry, Grafana JSON.

**Spec:** `docs/superpowers/specs/2026-12-31-problems-outside-task-design.md`

`DEV` = `packages/meridian-core/src/meridian/application/development`. `APP` = its parent. `T` = `packages/meridian-core/tests`.

## Global Constraints

- Test first: see each new test fail for the right reason before the code. Test through the real path (the loop, the service, the API), not only the pure function.
- One responsibility per file, as the table "Components" of the spec gives it. No rule about trackers outside `APP/tickets` and `adapters/integrations`.
- "Outside problem" means exactly: a finding with `severity == "pre_existing"`. One home for this test: `is_outside(f)` in `DEV/findings.py`.
- At most **3** problems with the source `coder` for each run. Name: `MOST_PROBLEMS: Final = 3`.
- A bad entry never gives a repair turn, never fails or stops the run.
- No agent corrects an outside problem. No ticket without the owner's press.
- Metric `meridian.outside_problems`, labels `meridian.result` (`reported`, `ticket`, `dropped`) and `meridian.source` (`coder`, `reviewer`, `gate`). No path, id or text in a metric or its log line.
- Prompt files: header `version` plus 1, `updated` = the date of the change, `hash` = first 12 characters of the sha256 of the body without trailing newlines.
- English in prompts, docs, pages and messages is ASD-STE100. Web work goes through impeccable and a look at the rendered page.
- Versions: Core 0.44.0, API 0.23.0, web 0.31.0, with `uv.lock`, `openapi.json` and `api.d.ts`.
- Only `_test` databases. Read and list nothing under `~/.config`. Run no command that deletes files. Start each test run through the given `run.sh`.

## Review Focus

- The owner presses "Make ticket" in two browser tabs at the same time: one ticket, and both pages show it. (Task 2)
- GitHub made the ticket but the reply was lost: the next press finds that ticket. (Task 2)
- A problem text has `@octocat`, `<!--` or a backtick: nobody is notified and no text is hidden, in a ticket and in a pull request. (Tasks 1, 2)
- "Start again" on a run that has outside problems: the agent does not get them, and the run still keeps at most 3. (Tasks 1, 3)
- The work order is merged and has left the queue: both buttons still work. (Task 4)

---

### Task 1: Outside problems stay out of the agent's work and the pull request

**Files:** modify `DEV/findings.py`, `DEV/coding.py` (`_left`), `DEV/publish.py`, `DEV/loop.py` (`_summary`), `DEV/verdict.py` (`comment_of`), `DEV/prbrief.py` (`brief_findings_text`), `DEV/report.py`. Tests: `T/unit/test_development_{findings,report,prbrief,verdict}.py`, `T/integration/test_development_{runs,publish,service}.py`.

**Interfaces, produces:**

```python
# DEV/findings.py
def is_outside(f: NewFinding | FindingRow) -> bool
# DEV/report.py, next to `clean`
def harmless(text: str) -> str
    """`text` with U+200B after each `@` and `<`: no tracker reads a mention or a tag in it. Not an HTML
    entity: the Plane adapter escapes the text again."""
```

- [ ] **Step 1: Failing tests.**
  - `harmless("ask @octocat <!-- x --> <b>")` has no `@o`, `<!` or `<b`, and is equal to the input when each U+200B is removed.
  - A run with an open `pre_existing` finding (source `reviewer`) and an open `important` one: after "Start again", `brief.md` contains the scenario of the second and not that of the first.
  - The same for an integration run with a `pre_existing` finding on a protected test file: `next_turn` does not give the round to the test agent because of it.
  - The pull request body, its "Findings:" count, the verdict comment and the prompt of the brief contain no trace of a `pre_existing` finding; an open `nit` is still in each.
  - The summary, a design call, a finding's scenario and the title of a pull request with `@octocat` are sent as `@\u200boctocat`.
- [ ] **Step 2: Run them; each fails** because the text is present.
- [ ] **Step 3: Implement.** Each consumer drops `is_outside` findings once, at the place where it gets the list. `publish._text` returns `harmless(clean(...))`; text inside backticks in `_finding` stays as it is today.
- [ ] **Step 4: The new tests and the changed test files pass.** Correct present tests only where they expect a pre-existing finding in the pull request; name each in the report.
- [ ] **Step 5: Commit** `fix: pre-existing findings are no work of the agent and no part of the pull request`.

### Task 2: The table, the key and the two presses

**Files:** create `adapters/store/migrations/0062-outside-problems.py`, `DEV/outsideproblems.py`, `DEV/outside_metrics.py`; modify `DEV/ports.py`, `adapters/store/store.py`, `APP/tickets/service.py`, `DEV/gate.py` (`audit`). Tests: create `T/unit/test_outsideproblems.py`, `T/unit/test_outside_metrics.py`, `T/integration/test_outside_problems.py`; extend the migration tests, `T/unit/test_tickets_model.py`, `T/integration/test_development_gate.py`.

**Interfaces, consumes:** `is_outside`, `harmless`. **Produces:**

```python
# migration 0062, rollback: DROP TABLE
# outside_problem(key text PRIMARY KEY, repo_id uuid NOT NULL, path text, quote text NOT NULL,
#   run_id uuid NOT NULL REFERENCES dev_run(id), finding_id uuid NOT NULL REFERENCES dev_finding(id),
#   state text NOT NULL CHECK (state IN ('pending','failed','ticket','dropped')),
#   target text, external_id text, number text, url text, error text,
#   actor text NOT NULL, decided_at timestamptz NOT NULL DEFAULT clock_timestamp())

# DEV/ports.py
ProblemState = Literal["pending", "failed", "ticket", "dropped"]
@dataclass(frozen=True)
class ProblemRow: ...                       # the columns above
class ProblemStore(Protocol):               # part of DevelopmentStore
    async def problems(self, keys: Collection[str]) -> dict[str, ProblemRow]: ...
    async def write_problem(self, row: ProblemRow, event: NewEvent | None) -> None: ...  # upsert and event, one transaction
# EventKind: + "problem_ticket", "problem_drop"

# APP/tickets/service.py
def repo_target(repo: RepoRow, system: SystemRow | None, trackers: Mapping[str, TrackerSettings]) -> IssuesTarget | str
#   the last part of `ticket_target`, which now calls it for a component
class TicketService:
    def problem_target(self, read: QueueRead | None, repo: RepoRow) -> IssuesTarget | str: ...
    async def ticket_for(self, target: IssuesTarget, key: str, ref: WorkOrderRef, body: TicketBody) -> TicketHandle: ...
#   `find`, then `create`; raises TrackerError

# DEV/outsideproblems.py
def problem_key(repo_id: UUID, f: NewFinding | FindingRow) -> str
def problem_body(f: FindingRow, *, key: str, title: str, link: str) -> TicketBody
@dataclass(frozen=True)
class Problem:
    findings: tuple[FindingRow, ...]        # the first one gives the text
    row: ProblemRow | None
class OutsideProblems:
    def __init__(self, store: ProblemStore, tickets: TicketService) -> None: ...
    async def of(self, run: DevRunRow, findings: Sequence[FindingRow]) -> list[Problem]: ...
    async def make_ticket(self, run: DevRunRow, f: FindingRow, target: IssuesTarget, *, link: str, actor: str) -> None: ...
    async def drop(self, run: DevRunRow, f: FindingRow, *, actor: str) -> None: ...

# DEV/outside_metrics.py
def outside_counted(result: Literal["reported", "ticket", "dropped"], source: str, n: int = 1) -> None
```

- [ ] **Step 1: Failing unit tests.**
  - `problem_key` is equal for two line numbers and for other spaces at the ends of the quote; it differs for another repo, file or line text. With no quote it uses the first line of the scenario. With `detail["problem"]` it uses only that text and the repo.
  - `audit` findings have `detail["problem"]` = `"lodash GHSA-35jh-r3h4-6jhm"`; two versions of the package give one key. The scenario text is as before.
  - `problem_body`: the title is `invoice.py: Tax is rounded before the sum.`, at most 120 characters; an audit finding has its first line as the title. The body has the problem, the effect, `billing/invoice.py:88`, the line text in backticks (a backtick in it becomes `'`), the raised commit, the work order title with its link, and the last line `meridian-key: <key>`. Agent text goes through `harmless`.
  - `repo_target`: the repo's link, else the system's, else `"no issues link for <repo>"`. All present tests of `ticket_target` pass with no change.
  - `outside_counted`: labels exactly as the constraint gives; `gate:semgrep` counts as `gate`; an error of the meter does not come out.
- [ ] **Step 2: Failing integration tests** with PostgreSQL and the fake tracker of `test_ticket_service.py`.
  - `of` joins two findings with one key in one `Problem`; leaves out `dropped` findings; leaves out an undecided problem whose findings are all `fixed`; leaves out a problem that has a `ticket` or `dropped` row of **another** run; keeps it for the run of the press.
  - `make_ticket`: the row is `pending` before `create` is called, then `ticket` with number and url; one event `problem_ticket`.
  - `create` raises: `failed` with the one-line text and no exception; the next press gives `ticket`.
  - A lost reply (the tracker has the ticket, the row is `pending`): the next press calls no second `create`.
  - Two `make_ticket` calls with `asyncio.gather`: one `create`.
  - `drop`, then `make_ticket`: `ticket`. `drop` on a problem with a ticket raises `DevelopmentRefused("This problem has a ticket.")`.
- [ ] **Step 3: Run; they fail** on missing names.
- [ ] **Step 4: Implement.** One `asyncio.Lock` in `OutsideProblems` for both presses; read the row again inside it. The key is the hex SHA-256 of the parts joined by `\n`.
- [ ] **Step 5: The tests pass. Commit** `feat: the owner's decision on a problem outside the task`.

### Task 3: The report of the agent

**Files:** create `DEV/outsidereport.py`; modify `DEV/report.py` (`_FIELDS`), `DEV/coding.py` (`_code`), `DEV/findings.py` (the count `reported`), `APP/assistants/prompts/code-system.md`, `integration-test-system.md`. Tests: create `T/unit/test_outsidereport.py`; extend `T/integration/test_development_runs.py`, `T/unit/test_development_report.py`, the prompt tests.

**Interfaces, consumes:** `problem_key`, `ProblemStore.problems`, `outside_counted`, `check_quotes`, `lines_at`, `parse_diff`, `add_reviewer_findings`. **Produces:**

```python
# DEV/report.py: _FIELDS["outside_problems"]: array of {path, line: integer, quote, problem, effect}; required, can be empty.
#   Not in FIX_SCHEMA or INTEGRATION_FIX_SCHEMA. No `maxItems`: code applies the maximum.
# DEV/outsidereport.py, pure
MOST_PROBLEMS: Final = 3
def take_problems(report: Mapping[str, object]) -> tuple[dict[str, object], list[NewFinding]]   # the report without the field
def added_lines(diff: str) -> set[tuple[str, int]]
def sort_problems(found: Sequence[NewFinding], *, line_at: Callable[[str, int], str | None], added: Collection[tuple[str, int]],
                  known: Collection[str], left: int, key: Callable[[NewFinding], str],
                  ) -> tuple[list[NewFinding], list[tuple[NewFinding, str]]]                      # kept, removed with the reason
```

- [ ] **Step 1: Failing unit tests.** `sort_problems` removes, each with its own reason: a line that does not exist; a quote that is not the line; a line in `added`; a key in `known`; the second of two equal keys; each one after `left`. The order of the agent stays. `take_problems` gives severity `pre_existing`, source `coder`, `problem` as scenario, `effect` as why, and ignores an entry with a blank `problem`.
- [ ] **Step 2: Failing integration tests** through `CodingRun` with the fake engine.
  - A `done` report with 5 good entries: 3 open findings, 2 `dropped`, the run is `coded`, and the stored report has no `outside_problems`.
  - A bad entry gives no second turn.
  - A second session of the same run after 2 kept entries keeps 1 more. An entry whose key the owner decided on another run is `dropped`.
  - A `design_gap` report and the report of the test agent of an integration run also store their entries.
  - The first review before the pull request gets the kept entries as known findings.
  - `reported` is counted one time for each kept entry, and for each new `pre_existing` finding of a reviewer and of the gate.
- [ ] **Step 3: Run; they fail.** **Step 4: Implement.** `_code` takes the entries out as soon as the report is accepted, and stores them before the outcome. The diff is `base_sha..head`. An error while they are stored is logged, and the run goes on.
- [ ] **Step 5: The prompt text**, the same in both files, a new part "Problems outside your task" after "Scope":

```markdown
## Problems outside your task

You can see a defect in code that your task does not change. Do not correct it. Report it in `outside_problems`:

- `path`, `line`, and `quote`: the exact text of that line.
- `problem`: one sentence with the wrong result. Example: "Tax is rounded for each line, before the sum."
- `effect`: one sentence about who or what it hurts. Example: "The total of a long invoice can be wrong by some cents."

Report only a defect for which you can name an input or a state and the wrong result. Do not report style, names, structure,
missing tests or a possible improvement. Do not search for problems, and do not spend tool calls on them. Give at most three, the
most serious first. An empty list is a good answer.
```

  Add `outside_problems` to the part "Your answer". Correct the version, date and hash.
- [ ] **Step 6: The tests pass. Commit** `feat: the coding agent reports problems outside its task`.

### Task 4: The service and the API

**Files:** modify `DEV/service.py`, `apps/meridian-api/src/meridian/adapters/api/development.py`, `schemas.py`, `apps/meridian-web/openapi.json`, `api.d.ts` (generated). Tests: `T/integration/test_development_presses.py`, `T/integration/test_development_service.py`, `apps/meridian-api/tests/test_development_api.py`.

**Interfaces, consumes:** `OutsideProblems`, `TicketService.problem_target`. **Produces:**

```python
@dataclass(frozen=True)
class ProblemView:
    id: UUID                    # of its first finding
    path: str | None
    line: int | None
    scenario: str
    why: str
    sources: tuple[str, ...]    # each one time, in the order of the findings
    proof: object
    proof_refused: object
    state: Literal["open", "ticket", "dropped"]    # pending and failed are "open"
    ticket_number: str | None
    ticket_url: str | None
    error: str | None           # of the last press that failed
# WorkOrderView: + problems: tuple[ProblemView, ...] ; + ticket_off: str | None (the reason; None: the button is on)
#   `findings` has no outside problem any more
# DevelopmentService: make_problem_ticket(tdd_id, work_order, finding_id, actor) ; drop_problem(tdd_id, work_order, finding_id, actor)
# POST /documents/{document_id}/…/work/{work_order}/problems/{finding_id}/ticket and /drop -> WorkOrderOut
```

- [ ] **Step 1: Failing tests.** Both routes return the page with the new state. A finding that is not of the newest run, or not an outside problem: 404. No target: 409 with the reason, and `ticket_off` has the same text. A failed tracker: 200, `state` "open" and `error` set. A merged run, a closed run and a run whose work order left the queue: both presses work. A ticket on work order A: the page of B does not have the problem. The verdict, the merge button and the start of the next work order are the same with and without outside problems.
- [ ] **Step 2: Run; they fail.** **Step 3: Implement.** The two methods only find the run, the repo and the finding, and call `OutsideProblems`; they do not hold `_prs`, as a tracker call can be slow. Generate `openapi.json` and `api.d.ts` with the script of the repo.
- [ ] **Step 4: The tests pass. Commit** `feat: the presses on a problem outside the task in the API`.

### Task 5: The page

**Files:** create `apps/meridian-web/src/app/projects/[id]/plans/work/[workOrder]/Problems.tsx`, `Problems.test.ts`; modify `page.tsx` (`Findings`), `src/lib/workOrder.ts`, `workOrder.test.ts`, the style file of `.wo-pre`.

**Consumes:** `problems`, `ticket_off` and the two routes. Use the present press helpers of `Actions.tsx` and `DecisionFinding.tsx`, with `useNextFocus`.

- [ ] **Step 1: Failing tests.** The title is `Problems outside this task (n)`, and n counts `state == "open"`. A row has `path:line`, the scenario, the effect and "Seen by the coding agent", "Seen by the reviewer" or "Seen by the checks" (two sources: "Seen by the coding agent and the reviewer"). A ticket row shows its number as a link and no button. Dropped rows are in a closed `details` "Dropped (n)" with only "Make ticket". `ticket_off` disables "Make ticket", and its reason is below the list and in `aria-describedby`. `error` is shown in its row with `role="alert"`. While a press goes, both buttons of the row are off. No problems: the part is not there.
- [ ] **Step 2: Run; they fail.** **Step 3: Implement through impeccable** (mode Operate, the present style). `findingCounts` and `Findings` lose their `pre_existing` filters, as the API does not send them.
- [ ] **Step 4: `check.sh web` passes, and screenshots** at 1280 and 390 px, light and dark, of: two open rows, a failed press, a ticket, "Dropped" open, and no issues link. **Commit** `feat: the list of problems outside the task on the work order page`.

### Task 6: Panel, documents, versions and the live run

**Files:** `grafana/meridian.json` (panel 70, beside or below 69), `T/unit/test_grafana_dashboard.py`, create `docs/components/outside-problems.md`, modify `docs/RUNBOOK.md` (3335, 3348 and the new buttons), `docs/ARCHITECTURE.md`, the version files, create `T/live/test_outside_problems_live.py`, `docs/LIVE-TESTING.md`.

- [ ] **Step 1:** The dashboard test expects panel 70 with `meridian.outside_problems` by result and source; it fails; add the panel.
- [ ] **Step 2: The live test.** A small Python repo. The task adds a function to a module. In that module, a function next to the place of the change has a real defect (it rounds each line before the sum), and there is long, ugly and correct code. The test accepts an empty list or an entry for the defective line; it fails on an entry for the ugly code, on a changed line of the defect, or on more than 3 entries. It prints which of the two good results came. Run it 3 times and give all results in the report.
- [ ] **Step 3:** Documents and versions as the constraints give. **Step 4: Commit** `docs: problems outside the task; Core 0.44.0, API 0.23.0, web 0.31.0`.

## Order

1 → 2 → 3 → 4 → 5. Task 6 step 1 and the documents can go with Task 5, as the files are different; the live run needs Task 3. Each task gets its own independent review, then the final review of the whole branch and the full gate.
