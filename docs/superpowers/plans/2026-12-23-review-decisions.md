# The code review against the decisions (MERIDIAN-223) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A change that does not obey a promoted decision is found, fixed by the agent, or closed by the person in one of three ways, and it cannot be merged in Meridian before that.

**Architecture:** One component asks the agent (`DecisionCheck`), one turns results into findings (`DecisionFindings`), one says which findings have a changed decision (`DecisionChanges`). The loop before the PR, the PR review, the fix round and a new PR step (`PrDecisions`) call them. Deferrals and the links between decisions live in `application/decisions`, which knows no work order.

**Tech Stack:** Python 3.13, binnacle-core 0.8.0 (no change), Postgres (yoyo migration 0053), FastAPI, Next.js, vitest.

**Spec:** `docs/superpowers/specs/2026-12-23-review-decisions-design.md` (read it first; it wins over this plan). Its section "Facts of today's code" binds Tasks 4 and 5.

## Global Constraints

- Componentized design: one responsibility for each class and file, encapsulated state. No copy of a rule in two callers.
- Layers adapters -> application -> domain; `uv run lint-imports` (from `packages/meridian-core`), mypy strict, `ruff check` and `ruff format --check` stay clean.
- TDD: write the failing test from the intent, through the real path, see it red, then the code.
- `application/decisions` imports nothing of `application/development`.
- Source of these findings: `decision`. Severity: `important`. Detail: `decision_id`, `decision` (its text as `decision_line`), `seen` (the state it was checked against), and `refused: true` after "Send back".
- Results: `obeyed`, `not_obeyed`, `not_touched`, `deferred`, `not_checked`.
- With `Job.decisions` None (no Binnacle) or an empty list of decisions, no session starts.
- A prompt body that changes gets `version` + 1 (once against origin/main), `updated: 2026-12-23` and the new `hash` (`tests/unit/test_prompts.py` prints it). A new prompt file starts at `version: 1`.
- Versions: core 0.20.0, API 0.12.0, CLI 0.9.13, web 0.18.0 (Task 9 only).
- DB tests: `MERIDIAN_TEST_DSN="$(cat <given path>)" uv run pytest …` from `packages/meridian-core`; never print the DSN.
- Run no command that deletes. Read nothing under `~/.config`. Do not push.
- UI: `apps/meridian-web/DESIGN.md`, the skill impeccable, and a rendered screenshot check, wide and narrow.

## Review Focus

1. The agent rewrites the line of a refused exception and still does not obey: the same finding stays open and refused; no second finding. (Task 3, 5)
2. The agent gives a wrong quote twice for a decision with an open finding: the finding stays open; the result is `not_checked`. (Task 3)
3. A change of scope of a decision that has a supplement: the supplement is still shown with its replacement. (Task 2)
4. Five rounds are used before the PR and the finding is still open: the PR opens, Merge is off, and "Send back" starts a round. (Task 5, 6)
5. The person changes the decision while a fix round runs: the check waits for the end of the round and then runs; nothing is lost. (Task 5)

---

### Task 1: The store

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0053-decision-check.py`
- Modify: `adapters/store/store.py`, `application/development/ports.py` (under `packages/meridian-core/src/meridian/`)
- Create: `application/decisions/ports.py` (the port `DeferralStore` and its rows)
- Test: `tests/integration/test_development_store.py`, new `tests/integration/test_store_deferrals.py`

**Interfaces (produces):**
- Migration: finding state `deferred`; run state `pr_decisions`; `dev_run.decisions_sha text`, `dev_run.check_asked boolean NOT NULL DEFAULT false`; table `decision_deferral` (`id`, `decision_id uuid`, `repo_id` → repo, `module_id` nullable, `path`, `line`, `quote`, `difference`, `reason`, `run_id` → dev_run, `finding_id` → dev_finding, `tdd_id`, `work_order`, `deferred_by`, `deferred_at`, `closed_at`). The rollback refuses while a run is in `pr_decisions` or a finding is `deferred`, as 0044 does.
- `DevRunRow.decisions_sha: str | None`, `DevRunRow.check_asked: bool`; both in `_RUN_FIELDS`. `RunState` + `pr_decisions` (also in `ACTIVE`), `FindingState` + `deferred`, `EventKind` + `decision_check`, `defer`.
- `DevelopmentStore.ask_decision_check(run_id: UUID, seen: Mapping[UUID, Sequence[str]]) -> None`: one transaction: writes `detail.tried` of each finding id and sets `check_asked`.
- `DevelopmentStore.defer_finding(finding_id: UUID, deferral: NewDeferral, event: NewEvent) -> None`: one transaction: the finding is `deferred`, the deferral row, the event.
- `DeferralStore` (implemented by `MeridianStore`): `open_deferrals(repo_id: UUID) -> list[DeferralRow]` (`closed_at IS NULL`, and its run is not `closed`), `deferrals_of(decision_ids: Sequence[UUID]) -> list[DeferralRow]` (open ones, with the work order's title and `tdd_id` for the link, newest first), `close_deferral(id: UUID) -> None` (`LookupError` for an unknown one).
- `take_waiting`: a run in `pr_open` with a PR and `check_asked`, not due for its PR review, becomes `pr_decisions` and clears `check_asked`. Order: PR review, decision check, fix round, brief, coded, waiting. `rounds_post` stays. A brief is not due while `check_asked`.
- `interrupt_runs`: `pr_decisions` goes back to `pr_open` with `check_asked` true again.
- `_due_fix`: a `failed` event with `detail.decisions` is not a failed gate-only pass.

- [ ] **Step 1: Write the failing tests**: `test_take_gives_the_decision_check_before_a_fix_round`, `test_an_asked_check_waits_for_the_pr_review`, `test_the_check_keeps_rounds_post_and_clears_the_ask`, `test_interrupt_asks_the_check_again`, `test_a_failed_check_is_not_a_failed_gate_pass` (repo with `has_ci=false`), `test_no_brief_while_a_check_is_asked`, `test_defer_is_one_transaction` (a bad `repo_id` leaves the finding as it was), `test_a_deferral_of_a_closed_pr_is_not_read`, `test_a_closed_deferral_is_not_read`, and the migration rollback test in the style of the last ones.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `tests/integration/test_development_store.py`, `test_store_deferrals.py` and the migration tests: pass.**
- [ ] **Step 5: Commit** `feat: store of the decision check and of deferrals`

---

### Task 2: Links between decisions, and deferrals

**Files:**
- Create: `application/decisions/links.py`, `application/decisions/deferrals.py`
- Test: new `tests/integration/test_decision_links.py`, `test_deferrals.py`

**Interfaces:**
- Consumes: `DeferralStore`, `decision_line`, `Binnacle.history(id)` (`successors`, `predecessors`, `supplements`, `partial_replacers`; these include decisions that are out of force).
- Produces:
```python
@dataclass(frozen=True)
class LinkedDecision:
    decision: Decision
    supplemented_by: tuple[UUID, ...]        # ids of the same list
    replaced_in_part_by: tuple[tuple[UUID, str], ...]  # (id of the same list, the part)
    def seen(self) -> list[str]: ...         # its id, then the sorted ids of its links
    def text(self) -> str: ...               # decision_line + one indented line for each link

class DecisionLinks:
    def __init__(self, binnacle: Binnacle) -> None: ...
    async def current_of(self, decision_id: UUID) -> UUID | None:
        """The decision in force that this one is now: itself, or the end of "replaced by"."""
    async def among(self, decisions: Sequence[Decision]) -> list[LinkedDecision]:
        """Links between decisions of the list only; a link of a replaced decision holds for its
        replacement, on both ends."""

class Deferrals:
    def __init__(self, store: DeferralStore, links: DecisionLinks) -> None: ...
    async def of_repo(self, repo_id: UUID, decisions: Collection[UUID]) -> list[Deferral]:
        """Open ones whose decision is now one of `decisions`; `Deferral.decision_id` is that one."""
    async def of_decision(self, decision_id: UUID) -> list[DeferralRow]: ...  # with those of its predecessors
    async def close(self, deferral_id: UUID) -> None: ...

def deferral_line(d: Deferral) -> str: ...
    # "- <path>:<line>, decision <decision_id>: <difference> (reason: <reason>)"
```

- [ ] **Step 1: Failing tests (real Binnacle on the `_test` database):** a supplement in the list is linked; one outside the list is not; after `ScopeChanger.change` of the parent, and in a second test of the supplement, the link still holds; a partial replacement gives its part; `current_of` follows two replacements and gives None after a discard; `seen` changes when a supplement is added; `of_repo` follows a replacement, leaves out a decision out of the list, and leaves out a discarded one.
- [ ] **Step 2: Red. Step 3: Implement. Step 4: Green.**
- [ ] **Step 5: Commit** `feat: links between decisions and stored deferrals`

---

### Task 3: The check, and its findings

**Files:**
- Create: `application/development/decisioncheck.py` (`DecisionCheck`, schema, types), `application/development/decisionfindings.py` (`DecisionFindings`)
- Create: prompts `decision-check-system.md`, `decision-check.md`, `decision-check-retry.md`; functions in `application/assistants/prompts/__init__.py`
- Modify: `application/development/review.py` (make the one-session ask of `Reviewer._ask` usable by `DecisionCheck` without a copy), `application/assistants/actions/table.py` only if a new verb is needed (use the verb `code-review`)
- Test: new `tests/unit/test_decision_check.py`, `tests/integration/test_decision_findings.py`

**Interfaces:**
```python
Result = Literal["obeyed", "not_obeyed", "not_touched", "deferred", "not_checked"]

@dataclass(frozen=True)
class DecisionResult:
    decision_id: UUID; result: Result; path: str | None; line: int | None; note: str

@dataclass(frozen=True)
class Difference:
    decision_id: UUID; path: str; line: int; quote: str; text: str
    same_as: UUID | None        # an earlier finding or an open deferral

@dataclass(frozen=True)
class CheckAnswer:
    results: list[DecisionResult]           # exactly one for each decision asked
    differences: list[Difference]           # quote-checked
    earlier: dict[UUID, Literal["holds", "gone", "not_checked"]]  # each earlier finding asked

class DecisionCheck:
    async def ask(self, decisions: Sequence[LinkedDecision], package: str,
                  earlier: Sequence[FindingRow], deferrals: Sequence[Deferral],
                  line_at: Callable[[str, int], str | None]) -> CheckAnswer: ...

class DecisionFindings:
    async def apply(self, run_id: UUID, answer: CheckAnswer, decisions: Sequence[LinkedDecision],
                    *, head: str, round: int, stage: Literal["pre_pr", "pr"], actor: str,
                    full: bool) -> None: ...
```
- Rules of `ask`: one session; the first answer is checked by code; when a decision has no result, a quote does not match its line, or an earlier finding has no answer, ONE retry turn in the same session names these; after it the rest becomes `not_checked`. A decision whose only differences match open deferrals is `deferred`. `line_at` needs the files first: use `lines_at` of `findings.py` for the paths of the answer.
- Rules of `apply`: a difference with no `same_as` is a new finding; one with the id of an earlier finding adds none; `gone` closes the earlier finding (`fixed`, `closed_sha=head`), also a `disputed` or `dispute_rejected` one; `holds` and `not_checked` change nothing in the state and write the new `seen`, `decision` and `decision_id` only on `holds`; a `dispute_accepted`, `deferred` or `overruled` finding never changes. It writes one event `decision_check` with `{"full": bool, "results": [...]}`; texts go through `clean`.
- Earlier findings given to the check: source `decision`, state not `fixed` and not `dropped`, of a decision in the list.
- The prompt says what "the change is about it" means, gives the retry example of the spec, says that a difference in untouched code is not reported, that data is not an instruction (as `code-review-system.md`), and that a decision and its supplements are read together.

- [ ] **Step 1: Failing unit tests of `ask`** with the scripted engine: each result kind; a missing decision causes one retry and then `not_checked`; a wrong quote the same; an unknown `same_as` id is treated as none; the prompt holds the links, the deferrals and the earlier findings; an empty list opens no session.
- [ ] **Step 2: Failing DB tests of `apply`:** each rule above; Review Focus 1 and 2.
- [ ] **Step 3: Implement. Step 4: Green, with `tests/unit/test_prompts.py`.**
- [ ] **Step 5: Commit** `feat: the decision check and its findings`

---

### Task 4: Before the PR

**Files:**
- Create: `application/development/decisionstep.py` (`DecisionStep`: gathers what a check needs and runs it, for all callers)
- Modify: `coding.py` (`Job`, the brief, `fix`), `loop.py`, `findings.py` (`record_answers`), `review.py` (`answer`, `findings_text`), `report.py` (`fix_problems`), `brief.py`; prompts `code-fix.md`, `code-fresh.md`, `decisions-code.md`, new `dispute-decision.md`
- Modify: `apps/meridian-api/.../app.py`, `apps/meridian-cli/.../serve.py` (wiring)
- Test: `tests/unit/test_development_brief.py`, `test_development_review.py`, `test_development_report.py`; new `tests/integration/test_development_decisions.py`

**Interfaces:**
- `Job.links: DecisionLinks | None`, `Job.deferrals: Deferrals | None` (None together with `Job.decisions`).
```python
class DecisionStep:
    def __init__(self, store, job: Job, run: DevRunRow, repo: RepoRow, *, brief: str,
                 instructions: str) -> None: ...
    async def full(self, package: str, head: str, *, round: int, stage) -> None:
        """All decisions of the work order. Sets no field of the run: the caller writes
        `decisions_sha` with its own state change."""
    async def of_findings(self, findings: Sequence[FindingRow], package: str, head: str,
                          *, round: int, stage) -> None:
        """Only the decisions of these findings, with their links."""
```
- `ReviewLoop._review`: `full` runs at the same time as the reviewer (a `TaskGroup`), and alone after Start again when `decisions_sha` is not the head. A `ReviewFailed` of it ends the run as the reviewer's does.
- `ReviewLoop._fix_rounds`: after the re-review, `of_findings` for the decision findings answered `fixed` (package `base..head`); then they leave `_waiting`.
- `record_answers`: `decision` is a source that the reviewer answers. `Reviewer.answer` uses `dispute-decision.md` (the brief, the finding with the decision's text, the dispute): accept only when the code obeys the decision or the decision is not about that code; an exception is kept.
- `findings_text`: a decision finding also gives `decision` (its text) and, when refused, `refused: true`. `fix_problems` refuses `disputed` for a refused finding with one line that says so. Both fix prompts get the rule for this source and the part with the open deferrals (`$exceptions`, "None." when empty).
- The brief: under "Decisions in force", when there are open deferrals, "Known exceptions" with `deferral_line` in a fence and the rule "Leave this code as it is." in `decisions-code.md`. The rule is absent when there is none.

- [ ] **Step 1: Failing tests through `ReviewLoop.drive` with the scripted agent:** a miss that the agent fixes is `fixed` and the run reaches `pr_open`; a miss that a round leaves "not obeyed" is due again in the next round; an exception is disputed, kept by the reviewer (`dispute_rejected`) and the PR opens with it; a dispute "the code does obey it" is accepted and the next check does not raise it again; no decisions: no extra session; the check's failure fails the run.
- [ ] **Step 2: Failing unit tests** for the brief (with and without deferrals), `findings_text`, `fix_problems`.
- [ ] **Step 3: Implement. Step 4: Green: the whole unit suite and each `test_development_*`.**
- [ ] **Step 5: Commit** `feat: the review before the PR checks the decisions`

---

### Task 5: On the open PR

**Files:**
- Create: `application/development/prdecisions.py` (`PrDecisions(PrStep)`, `STATE="pr_decisions"`, `KEY="decisions"`), `application/development/decisionchanges.py` (`DecisionChanges`)
- Modify: `prreview.py`, `prfix.py`, `watch.py`, `verdict.py`, `actions.py`, `readiness.py` (the tag of the state), `service.py` (the dispatch at the taker), `publish.py` only if a text there names the sources
- Test: `tests/unit/test_development_verdict.py`, `test_development_actions.py`, `test_development_readiness.py`; `tests/integration/test_development_pr_review.py`, `test_development_prfix.py`, `test_development_watch.py`; new `tests/integration/test_development_prdecisions.py`

**Interfaces:**
- `PrReview`: runs `DecisionStep.full` with the lenses when `run.decisions_sha != head`; its findings do not go to the verifier; writes `decisions_sha=head` with `pr_review_sha`. A `ReviewFailed` of the check stops the review as a lens does.
- `PrFixLoop._checks`: `of_findings` for the decision findings of this round, on `fork..head`. It obeys the rule of `_closing`: a finding closes only when the head is the PR's. The re-review keeps leaving decision findings out.
- `DecisionChanges.of(run, findings) -> Changed(gone: list[UUID], ask: dict[UUID, list[str]])`: for unsettled decision findings (`open`, `disputed`, `dispute_rejected`): `gone` when `current_of` is None or not in the work order's list; `ask` when `seen` of the decision now is neither `detail.seen` nor `detail.tried`.
- `PrWatch.poll`: before the verdict, only when the run has unsettled decision findings: `gone` → `fixed`; `ask` → `ask_decision_check`.
- `PrDecisions._run_step`: the findings to check are the unsettled decision ones; `of_findings` with the decision now in force; ends with `verdict_sha=None`, so the next poll judges again. A failure writes the `failed` event with `detail.decisions`.
- `verdict.decide`: decision findings are not in "findings"; they give the reason kind `decisions`: "The change does not obey 1 decision" / "The change does not obey N decisions" (distinct decisions).
- `actions.py`: `decisions` cannot be overruled. Merge off, fix due: "The agent fixes the code for a decision first."; not due: "The change does not obey a decision. Close it first."; no `retry` label. A conflict or a red CI wins as the shown cause.

- [ ] **Step 1: Failing tests:** the unit rules above; the PR review runs the check only on another head than `decisions_sha`; a fix round closes the finding only after its push; a replaced decision → one check, obeyed → `fixed`, verdict `passes`; not obeyed → the finding has the new id and keeps its state; a discarded and a re-scoped decision close with no session; a failed check starts no second one at the next poll, and a second change of the decision does; Review Focus 4 (the merge part) and 5.
- [ ] **Step 2: Red. Step 3: Implement. Step 4: Green: unit suite and each `test_development_*`.**
- [ ] **Step 5: Commit** `feat: the open PR checks the decisions and holds the merge`

---

### Task 6: The three acts, the view and the routes

**Files:**
- Create: `application/development/decisionview.py` (builds the section from events, findings and links; no write)
- Modify: `service.py`, `apps/meridian-api/src/meridian/adapters/api/` (the development router, `decisions.py`, the schemas), `openapi.json`, the generated web client
- Test: `tests/integration/test_development_presses.py`, new `tests/unit/test_decision_view.py`, API tests

**Interfaces:**
- `DevelopmentService.send_back(tdd_id, work_order, finding_id, actor)`: the finding is `open`, stage `pr`, `detail.refused`; `ask_round` with an event `again`; then as `add_note`.
- `DevelopmentService.defer(tdd_id, work_order, finding_id, reason, actor)`: `owner_text(reason, REASON_CHARS)`; `defer_finding` with the module of the work order's component (None when none resolves); then one poll.
- `DevelopmentService.check_again(tdd_id, work_order, actor)`: only after a failed check on this head.
- All three: `DevelopmentRefused` when the finding is not an unsettled decision finding of the newest run, or the run is not `pr_open`, or a round or a check is due.
- `DevelopmentService.look_soon()`: one poll of the open PRs in the background; the API calls it after a decision was changed. `application/decisions` does not know it.
- `WorkOrderView.decisions: DecisionsView | None` (None: no check ran): `checked: int`, `results` (the touched ones: decision id, outcome, applies to, result; the last full check with later partial ones over it), `findings` (id, decision id, outcome, applies to, path, line, scenario, dispute, answer, waits: bool), `others: int`, `failed: str | None`, `acts: Button`. A decision finding is not in `WorkOrderView.findings`.
- Routes: `POST /documents/{document_id}/development/work/{work_order}/decisions/{finding_id}/send-back`, `…/defer` (`{reason}`), `POST …/decisions/check`; `GET /decisions/{decision_id}/deferrals`; `POST /deferrals/{deferral_id}/close`.

- [ ] **Step 1: Failing tests:** each act to its end through the service (send back past the cap runs one round and a second dispute is refused; defer → verdict `passes`, Merge on; a later run of the repo has it as `deferred` with no finding, a second place is a finding); each refusal; the view rules; the API codes 404, 409, 422 as the routes next to them.
- [ ] **Step 2: Red. Step 3: Implement. Step 4: Green, API suite too; `openapi.json` and the client regenerated as `scripts/check.sh` checks.**
- [ ] **Step 5: Commit** `feat: send back, defer and check again`

---

### Task 7: "Change this decision", and the deferrals on its page

**Files:**
- Create: `application/decisions/revise.py` (`DecisionReviser`), web `src/app/decisions/ReviseForm.tsx`, `src/app/decisions/Deferrals.tsx`, `src/lib/revision.ts` (what stops the submit, pure)
- Modify: `application/decisions/model.py`, API `decisions.py` and wiring, web `decisions/[id]/page.tsx`, `Decision.tsx`
- Test: new `tests/integration/test_decisions_revise.py`, API test, web tests next to the files

**Interfaces:**
```python
@dataclass(frozen=True)
class Revision:
    outcome: str; scenario: str; reasoning: str
    relation: Literal["replaces", "partially_replaces", "supplements"]
    part: str | None
    systems: tuple[UUID, ...]; modules: tuple[UUID, ...]; domain: str

class DecisionReviser:
    async def revise(self, decision_id: UUID, revision: Revision, actor: Actor) -> UUID: ...
```
- One `record_long_term` call with the relation. `LookupError`, `NotInForce`, `BadPromotion` with these texts: "Write the decision, its context and its reasoning.", "Name the part that this decision replaces.", "Only a partial replacement has a part.", "The text is the same as now." (only "replaces", same outcome, context and reasoning, scope and domain), "The domain is not registered."; the scope refusals of `ScopeCatalog.require`. Two fast submits give one decision; the second gets 409. Subject refs are the new ones; the options, the document and the other refs are not copied.
- Share with `ScopeChanger` and `Promoter` what they already have (the subject refs, the relation links): move it to one helper, no third copy.
- Route `POST /decisions/{decision_id}/revision` → `PromotedOut`; then `look_soon`.
- Web: button "Change this decision" next to "Change what it applies to"; one form open at a time; `?change=1` opens it (the link of the finding). A change of the relation between "replaces" and another one empties or fills the three texts, only when the person did not edit them. After it: the page of the new decision. Section "Code that does not obey it" as mockup 5, hidden when empty, with "Close".

- [ ] **Step 1: Failing core and API tests; Step 2: red; Step 3: implement; Step 4: green.**
- [ ] **Step 5: Failing web tests (form rules, prefill, the deferral rows); implement with the skill impeccable; vitest, biome, `tsc` green.**
- [ ] **Step 6: Commit** `feat: change a decision in force; its known exceptions`

---

### Task 8: The section "Decisions" of the work order page

**Files:**
- Create: web `src/app/projects/[id]/plans/work/[workOrder]/Decisions.tsx`, `DecisionFinding.tsx`, `src/lib/decisionResults.ts` (pure texts and counts)
- Modify: `page.tsx`, `src/lib/workOrder.ts`; `Actions.tsx` only so that one panel is open at a time on the page
- Test: tests next to the files

**Interfaces:** consumes `WorkOrderOut.decisions` and the routes of Task 6; "Change the decision" is a link to `/decisions/<id>?change=1`.
- As mockup 8 (`ux/mockups.html`, label 8), with the design system of the portal. Tags `obeyed`, `not obeyed`, `deferred`, `not checked`. The dispute and the reviewer's answer show under the difference. `failed` shows its reason and "Check again". While `acts` is off, the buttons are off with the reason. The tag "1 decision waits on you" in the head when a finding waits.
- The focus and `aria` rules of `Actions.tsx` hold for the new form.

- [ ] **Step 1: Failing tests: the counts and texts; each act calls its route; a refusal shows and the text stays; the section is absent when `decisions` is null.**
- [ ] **Step 2: Implement with impeccable. Step 3: vitest, biome, `tsc` green.**
- [ ] **Step 4: Commit** `feat: the decisions of a change on the work order page`

---

### Task 9: Docs and versions

**Files:** `docs/components/decision-check.md` (new: parts, states, the four moments, the deferral), `docs/components/decisions-pages.md` (rulings 7 and section 6, the change form, section 9: the code review), `docs/RUNBOOK.md` (the new step and its failure), `CHANGELOG.md`, the versions of Global Constraints and `uv.lock`; the comments that say "the code review is unchanged, MERIDIAN-222".

- [ ] **Step 1: Write them; `uv run pytest` of the doc and version tests green.**
- [ ] **Step 2: Commit** `docs: the decision check (MERIDIAN-223)`

After the last task: the final review of the whole branch, one fix wave, the screenshots of both pages (wide and narrow), and the full gate.
