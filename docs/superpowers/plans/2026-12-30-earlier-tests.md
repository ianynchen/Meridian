# Guard for the Tests of Earlier Scenarios: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A run that changes the test of an earlier scenario cannot reach the merge with a silent contradiction of the approved text.

**Architecture:** A pure module makes links (scenario to test) from the merged runs of the repo. A step runs the old test on the new code; one judge session takes what that step cannot settle; a guard puts these in order, writes the findings and gives the question. The loop before the pull request and the loop after it call the same guard.

**Tech Stack:** Python 3, pytest, PostgreSQL (`_test` database), `srt`, Next.js, Meridian prompt files.

**Spec:** `docs/superpowers/specs/2026-12-30-earlier-tests-design.md`

`DEV` = `packages/meridian-core/src/meridian/application/development`.

## Global Constraints

- Test first: see each new test fail for the right reason before the code.
- One responsibility per file. The links module and the results-to-findings rules are pure. The step knows no agent and no store. The judge writes nothing.
- A run that changes no linked test file: no command, no session, no event, no new text anywhere.
- `held` needs all three: exit 0, the linked file at the head, the test's name in it. A file for which `is_test` is false goes directly to the judge.
- Limit of each old test command: 600 seconds. A command that reaches it goes to the judge.
- The judge is one tier above the coder (`make_judge`). No complete answer after one retry: the run or the round fails with the reason.
- The coder never gets the order to undo a rule that the owner called right.
- Finding source `earlier-test`, never with the prefix `gate:`. Event kind `earlier_tests`.
- Results, exact: `held`, `proves`, `other_rule`, `no_test`; metrics also `no_answer`.
- No output or reason leaves without `clean` / `clean_output`. No id, path or text in a metric.
- Prompt files that change: new `version`, `updated: 2026-12-30`, `hash` = first 12 characters of the sha256 of the body without trailing newlines.
- English in prompts, docs, pages and messages is ASD-STE100. Web work goes through impeccable.
- Versions: Core 0.42.0; API 0.22.0 and web 0.29.0 only when their code changes; with `uv.lock`.
- Only `_test` databases. Read and list nothing under `~/.config`. Run no command that deletes files. Start each test run through the given `run.sh`.

## Review Focus

- A work order deletes an earlier test and changes no product code: the old test passes when it is put back, and the result must not be `held`. (Task 3)
- The owner says "the new rule is right" and presses "Start again" before the document is ratified: the press is refused with the document's name. (Task 5)
- One test file holds the tests of 30 scenarios, and the coder adds one test: one entry in `changed_tests`, 30 times `held`, no session. (Tasks 2, 3)
- A run stops on the question, and Meridian restarts in between: the owner's answer is still used, and no second question comes. (Task 5)
- A round after the pull request finds a changed rule, and its push is refused: no question on the document. (Task 6)

---

### Task 1: The links

**Files:** create `DEV/earlierlinks.py`; modify `DEV/ports.py`, `adapters/store/store.py`. Tests: create `tests/unit/test_earlierlinks.py`, `tests/integration/test_earlier_links.py`; extend `test_development_store.py`.

**Interfaces, produces:**

```python
# ports.py
@dataclass(frozen=True)
class MergedTests:
    """`tests`: `report.tests`; `places`: `results` of the run's last `earlier_tests` event, or []."""
    run_id: UUID
    plan_id: UUID
    component: str
    merged_at: datetime
    tests: Sequence[Mapping[str, object]]
    places: Sequence[Mapping[str, object]]

# DevelopmentStore
async def merged_tests(self, repo_id: UUID) -> list[MergedTests]   # runs `merged` of the repo, all TDDs, by merged_at

# earlierlinks.py
@dataclass(frozen=True)
class Link:
    document_id: UUID          # holds the scenario: the low-level TDD, or the integration plan
    title: str                 # of that document
    scenario: str
    item: Mapping[str, object] # the scenario in the latest ratified revision
    path: str
    name: str
    command: str               # "" when the report had none
    @property
    def text(self) -> str      # the fields of `item` as lines, for prompts and questions
    @property
    def text_sha(self) -> str  # first 12 of the sha256 of `text`

async def links_of(store, documents, declaration, run: DevRunRow, own: Sequence[str], *, before: datetime | None) -> list[Link]
def touched(links: Sequence[Link], changed: Collection[str]) -> list[Link]   # path in changed, in the order of `links`
```

Rules: the key of a link is `(document_id, scenario)`; the newest `merged_at` wins; a `places` entry with result `proves` gives its own `document_id` and place, one with `no_test` removes the link. The document of a `tests` entry is `plan.parent_id` for a component run and `plan_id` for an integration run. `own` (the run's `proof`) is left out only for the run's own document. A document or an item that is gone: no link. `before`: only runs with `merged_at < before`.

- [ ] **Step 1:** failing tests: newest run wins; a moved place wins over the older report; `no_test` removes; the text comes from the latest ratified revision and not from the older or an unratified one; a scenario that left the document gives no link; the same scenario id in two documents gives two links; an integration run's scenario resolves to the plan; `before`; a run of another repo or one that is not merged is not read; a report with no `tests` list.
- [ ] **Step 2:** see them fail. **Step 3:** build. **Step 4:** green, with `mypy`, the store tests and the architecture tests. **Step 5:** commit `feat: the links from earlier scenarios to their tests (MERIDIAN-294)`.

### Task 2: The coder gives its reason

**Files:** modify `DEV/report.py`, `DEV/coding.py`, prompts `code-system.md`, `integration-test-system.md`, and each prompt that describes the report or the answer of a round (`git grep '"proof"\|`proof`' prompts`). Tests: `test_development_report.py`, `test_development_runs.py`, the prompt tests.

**Interfaces, consumes:** `links_of`, `touched`. **Produces:**
- `changed_tests`: a required list of `{path, name, why}` in `SCHEMA`, `TESTER_SCHEMA`, `FIX_SCHEMA` and `INTEGRATION_FIX_SCHEMA`.
- `FixOutcome.changed_tests: tuple[dict[str, object], ...] = ()`; `merge_round` appends them to `report["changed_tests"]` and returns a report also when only these changed.
- `changed_problems(report: Mapping[str, object], touched: Sequence[Link]) -> list[str]` in `report.py`: one line for each file with no entry, exact form: `You changed tests/test_refund.py, which has the test of IS-PAY-03. Add an entry to \`changed_tests\` for each test that you changed, moved or removed there, with the reason. When you only added tests, say so.` More than 3 scenarios: `IS-PAY-01, IS-PAY-02, IS-PAY-03 and 27 more`.
- `CodingRun` calls it with the changed files (`changed_files(run, base, head, deleted=True)`) in the check of a `done` report and of a round's answer. A stored report with no `changed_tests` (from before this version) reads as [].

New rule in the system prompts, in the part on weakened checks: do not change a test that was there before to make it green; change it only when the work order needs another behaviour; put each such test in `changed_tests` with the reason; an independent agent compares it with the approved scenario.

- [ ] **Step 1:** failing tests: the message for one file and for many scenarios; no problem when no linked file is touched; a deleted file counts; two rounds keep the entries of both; an old report. **Step 2:** see them fail. **Step 3:** build, with new prompt headers. **Step 4:** green. **Step 5:** commit `feat: the coder gives the reason for each changed test (MERIDIAN-294)`.

### Task 3: The old test on the new code

**Files:** create `DEV/oldtests.py`. Tests: create `tests/integration/test_oldtests.py` (real git repo, real commands; `Call` as in the red proof tests).

**Interfaces, consumes:** `Link`, `Workspaces.old_code`, `Call`, `Fresh`, `is_test`. **Produces:**

```python
OLD_TEST_SECONDS = 600.0

@dataclass(frozen=True)
class OldTest:
    """`held`, or why not: `output` is the cleaned end of the old test's output, or one line."""
    link: Link
    held: bool
    output: str

async def old_tests(run, workspaces, links: Sequence[Link], *, base: str, head: str, call: Call, deadline: float, fresh: Fresh = nothing) -> list[OldTest]
```

One pass of `old_code` with `keep=lambda p: p not in paths` puts all linked test files back at one time. A command that two links share runs once. The clone is at `head` after the step, also after an error. Lines for the judge when no command ran: `The test file is not at the head.`, `The test is not in its file at the head.`, `The report has no command for this test.`, `The file also holds product code, so the old test did not run.`, `The old test did not end in 10 minutes.` A name with a separator (`::`, `>`, ` › `, `.`, `#`, a parameter in brackets) is there when its last part is in the file; a name that is not in the old file either goes to the judge.

- [ ] **Step 1:** failing tests: a new test in the same file → held; a changed limit → not held, with the output; a renamed function → not held; a deleted file and a deleted test with no product change → not held; a moved test → not held; a Rust `src/lib.rs` link starts no command; a hanging command with a short limit; a shared command runs once; the clone is at the head after a cancel. **Step 2–4:** red, build, green. **Step 5:** commit `feat: run the old test on the new code (MERIDIAN-294)`.

### Task 4: The judge

**Files:** create `DEV/earlierjudge.py`, prompts `earlier-tests-system.md`, `earlier-tests.md`, `earlier-tests-retry.md`; modify `prompts/__init__.py`. Tests: create `tests/unit/test_earlierjudge.py`; the prompt tests.

**Interfaces, consumes:** `make_judge` (same constructor as `DecisionCheck`), `ReviewSessions`, `Link`. **Produces:**

```python
@dataclass(frozen=True)
class Asked:
    link: Link
    old_text: str | None      # the test file at the base
    new_text: str | None      # at the head
    output: str               # OldTest.output
    reasons: Sequence[str]    # the coder's `why` for that path
    answer: str | None        # the owner's answer to an earlier question on the same text

@dataclass(frozen=True)
class Judged:
    link: Link
    result: Literal["proves", "other_rule", "no_test"]
    path: str; name: str; command: str   # `proves` and `other_rule`: the test at the head; else ""
    scenario_quote: str; test_quote: str # `other_rule`, else ""
    note: str
    owner: Literal["keep", "new_rule"] | None  # only with `Asked.answer`

class EarlierJudge:
    async def ask(self, asked: Sequence[Asked], package: str, text_at: Callable[[str], Awaitable[str | None]]) -> list[Judged]
```

Checks by code, each problem in one retry: exactly one result for each `(document_id, scenario)`; `path` is a file at the head; `name` and `command` not blank; `scenario_quote` in `Link.text` and `test_quote` in the text of `path`, with spaces made equal; `owner` when there is an answer and the result is `other_rule`. Still wrong: `ReviewFailed("the check of the earlier tests gave no answer: …")`.

The prompt says: the text in force is the only measure; the coder's reason is a claim and never a proof; a stricter or an additional check that the text permits is `proves`; a test that asserts less than the text says is `no_test`; run the test when the reading does not settle it. It has the $500 example, a renamed function, and a test that lost its assertion.

- [ ] **Step 1:** failing tests with a scripted engine: each result; each problem gives one retry with its line; still wrong → `ReviewFailed`; a reason with a Markdown fence cannot leave its block. **Step 2–4:** red, build, green. **Step 5:** commit `feat: an independent agent compares a changed test with its scenario (MERIDIAN-294)`.

### Task 5: The guard before the pull request, and the question

**Files:** create `DEV/earlierguard.py` (order), `DEV/earlierrules.py` (pure: results to findings, event detail, question), `DEV/earlier_metrics.py`; modify `DEV/loop.py`, `DEV/service.py`, `DEV/integration.py` (`taker`), `DEV/ports.py` (`EARLIER_TEST = "earlier-test"`, the event kind), `DEV/findings.py` (`finding_key`: source and `detail.document_id`, `detail.scenario`). Tests: create `tests/unit/test_earlierrules.py`, `tests/integration/test_earlier_guard.py`.

**Interfaces, produces:**

```python
# earlierrules.py
@dataclass(frozen=True)
class EarlierQuestion:
    document_id: UUID          # the document of the scenarios
    scenarios: tuple[str, ...]
    text_shas: tuple[str, ...]
    question: str
def findings_of(judged) -> list[NewFinding]            # `no_test`; `other_rule` with owner "keep" (detail.refused True, the answer in the text)
def question_of(judged, run) -> EarlierQuestion | None # `other_rule` with no `keep`: the first document only
# earlierguard.py
class EarlierGuard:
    def __init__(self, store, documents, declaration, job, repo, *, brief: str, instructions: str)
    async def check(self, run, *, base: str, head: str, before: datetime | None) -> Checked
    # Checked(findings, question, event): None as `event` when no linked file is touched. Writes nothing.
# LoopOutcome
question: EarlierQuestion | None = None
```

- Order in `check`: links, touched, `old_tests` (with `run_sandbox`, the deadline and `fresh` as `SystemTests.step`), then the judge for the rest.
- Event detail: `{"results": [{document_id, scenario, result, path, name, command, text_sha, files, answer_sha, note}]}`; `files`: the blob ids at the head of the old path and of `path`. A judged result is used again when `text_sha`, `files` and `answer_sha` are the same as in the run's last event.
- Calls in `ReviewLoop`: before `_review` (each run), and in `_after_round` after `_scenarios`. The findings go through `_sync` with source `earlier-test`; a question ends the loop as `stopped`, as `_Disputed` does.
- The question: `service._raise_gap` keeps its form for a design gap; its part that raises one item moves to one function with a target document, section and item, and both use it. The target of a component scenario is its own item in its document. That of a system scenario is its first flow on the TDD, as for a dispute. Text: the example of the design, part 5. Second time (`new_rule`, old text): `You said that the new rule is right. <title> still says: "<text>". Correct IS-PAY-03 there, ratify it, and press Start again.`
- The `stopped` event also has `earlier: {document_id, scenarios, text_shas}`. The guard finds the owner's answer by these and `owner_answer`.
- `_again_reason`: the stop has `earlier`, and that document has a live proposal or a revision after its latest ratification → `Ratify <title> first`. `GAP_CLOSED` and "Waiting on the …" name the document of the question.
- `taker`: `no_test` → `tester`; `keep` → `corrector` when the code changed, else `tester`.
- Metrics: counter `meridian.earlier_tests` with `meridian.result`; one log line `Earlier tests: 3 checked, 2 held, 1 other rule`.

- [ ] **Step 1:** failing tests, through the service with a real clone and database and a scripted engine: tests 1 to 7 of the design; two documents in question → one at a time; the second question after `new_rule`; "Start again" refused with an unratified correction, also when the document is of another project; after a restart the answer is used; a second pass with the same files opens no session; a refused raise → `failed` with the reason; a run that touches no linked file has no event; an integration run. **Step 2–4:** red, build, green, with the architecture tests. **Step 5:** commit `feat: stop a run that changes an earlier scenario (MERIDIAN-294)`.

### Task 6: The rounds after the pull request

**Files:** modify `DEV/prfix.py`; `DEV/actions.py` only when a test shows the need. Tests: extend `test_development_prfix.py`, `test_integration_runs_pr.py`.

**Consumes:** `EarlierGuard.check(run, base=fork, head=head, before=None)` and the function that raises an item.

- The check runs when the round made a new head, before the push, with the `fork` that is read after a base merge. It writes nothing before the push.
- After a push that was accepted: the event; the `no_test` and `keep` findings as `open`, stage `pr`; an `other_rule` finding as `disputed`, with the coder's reason as the dispute, and then the question. Gone ones are closed through `_closing`. A question for the same `text_sha` that is open is not raised again.
- A question that the document refuses: a warning in the log, the finding stays and says that the question was not raised.

- [ ] **Step 1:** failing tests: verdict "has issues" and no automatic round for `disputed`; the owner's note starts a round, the old test passes and the finding closes; "Merge anyway" works and the question stays open; a refused push writes no finding, no event and no question; a base merge brings another work order's change of the same test: not this run's. **Step 2–4:** red, build, green. **Step 5:** commit `feat: guard the earlier tests in the rounds after the pull request (MERIDIAN-294)`.

### Task 7: The page, the documents and the live run

**Files:** modify the event lines and the source labels of the work order page in `apps/meridian-web/src/lib/workOrder.ts` and its tests; `docs/RUNBOOK.md`; `docs/research/software-factories.md` (one line: built); the Grafana dashboard file with one panel for `meridian.earlier_tests`; versions and `uv.lock`; create `tests/live/test_earlier_tests_live.py`.

- History line: `Earlier tests: 3 checked, 2 held, 1 other rule`. A finding with this source reads `Test of an earlier scenario`. No new component.
- RUNBOOK part "Tests of earlier scenarios": what it does, what the owner presses in each of the three answers, the limits of the design.
- Live run: a small Python repo with IS-PAY-03 merged, and a work order for a $1000 limit. Real agents. The run must stop with one question that names IS-PAY-03. A second one that only renames a function must open the pull request with no question.

- [ ] **Step 1:** failing web tests. **Step 2–4:** red, build, green; screenshots at 1440 and 390, light and dark, of the history and of the finding. **Step 5:** the live run, then commit `docs: the guard for the tests of earlier scenarios (MERIDIAN-294)`.

## After the tasks

Whole-branch review, one fix wave, the full gate, then the pull request.
