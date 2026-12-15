# The work order actions — Implementation Plan (MERIDIAN-178, with 172 and 182)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner merges, closes, or sends back a pull request from the work order page, and the
same steps follow each end of a PR wherever it happens.

**Architecture:** A press changes GitHub, then runs the poll's one end step (`PrEnd`: ticket, run
folder, state). One `asyncio.Lock` in `DevelopmentService` keeps the taker, the poll of a PR and the
presses apart. A pure module `actions.py` decides which buttons are on; a column `dev_run.asked`
gives one fix round past the cap. Four POST routes and the page's action row sit on top.

**Tech Stack:** Python 3.13, psycopg 3, yoyo migrations, httpx, FastAPI + pydantic, Next.js 16 /
React, vitest, pytest (real Postgres `_test` database), mypy.

**Spec:** `docs/superpowers/specs/2026-12-15-work-order-actions-design.md` (parent:
`2026-12-09-development-stage-design.md`, Part 3). Mockups: `docs/superpowers/specs/2026-12-09-development-stage/work-order-confirm.png`, `work-order-confirm-phone.png`.

## Global Constraints

- The end step's order: ticket, then `Workspaces.remove(run.id)`, then the state change with its event. The state is last.
- Ticket texts, exact: merged `Merged in <PR url>`; closed `The PR was closed without a merge: <PR url>. Reason: <reason>. Close this ticket when the work is merged in another PR.`, with the `Reason: <reason>. ` sentence left out when there is no reason. A merged PR's ticket that already reads `done` gets no comment and no change. A closed PR never changes the ticket's state.
- Complete a ticket: GitHub `{"state": "closed", "state_reason": "completed"}`; Plane the first state of group `completed` by `sequence`.
- A ticket error never stops the end: `ticket_error` in the detail of the `merged` or `closed` event, cleaned as in `publish.py`.
- The merge call: `PUT /repos/{o}/{r}/pulls/{n}/merge` with `{"sha": <sha>, "merge_method": "squash"}`. No other method.
- Refusal texts, exact: moved head (and GitHub's 409) `The PR changed after you opened this page. Read it again.`; issues without `overrule` `The PR has issues now. Read the page again.`; 405 and 422: GitHub's own `message`.
- Button reasons, exact: `Meridian checks this head now.`; `The agent works on this PR now.`; `The work order left the plan.`; `The agent resolves the conflict first.` / `The agent did not resolve the conflict. Resolve it first.`; `The agent fixes the CI first.` / `The agent did not fix the CI. Fix it first.`; `The agent fixes the checks first.` / `The agent did not fix the checks. Fix them first.`
- Retry labels, exact: `Resolve the conflict`, `Fix the CI`, `Fix the checks`. A conflict comes before CI.
- Overrulable verdict reason kinds: `findings`, `tests`, `review`. Never `ci`, never `mergeable`.
- A note: source `owner`, severity `important`, stage `pr`, 1 to 4000 characters after trimming. A close reason: 1 to 1000 characters after trimming.
- Migration `0045-dev-asked.py`, `__depends__ = {"0044-dev-pr-brief"}`: `dev_run.asked boolean NOT NULL DEFAULT false`.
- The fresh read of a merge press: `mergeable` null → read again every 2 s, at most 5 times. A normal poll reads once.
- A refusal is `DevelopmentRefused` (409). A `TrackerError` of a press becomes one. No text holds the token or a path of the run folder.
- The page renders each text as text (no `dangerouslySetInnerHTML`).
- Every portal page change goes through the `impeccable` skill and a rendered screenshot check at 1280 px and 390 px before "done".
- Test first: write the test, run it, see it fail for the stated reason, then write the code. Put the red output in the report.
- Run **both** type checks: `uv run mypy --config-file packages/meridian-core/pyproject.toml packages/meridian-core/src` and `uv run mypy --config-file apps/meridian-api/pyproject.toml apps/meridian-api/src`. The whole gate: `./scripts/check.sh`.
- Tests use only a `_test` database (`MERIDIAN_TEST_DSN`). Never read `~/.config`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. GitHub merges the PR, but the answer is lost (a timeout): the owner must see "merged", not an error. → Task 4 `test_a_lost_merge_answer_is_a_merge`.
2. The owner opens the page, the agent pushes a new head, the owner presses Merge: nothing merges. → Task 4 `test_a_moved_head_is_refused`.
3. The owner merges on GitHub while `meridian serve` is stopped: at the next start the ticket closes, the folder goes and the next wave starts. → Task 2 `test_a_merge_seen_at_the_first_poll_starts_the_next_wave`.
4. The tracker is down at the merge: the run is `merged`, and the page tells the owner to close the ticket by hand. → Task 2 `test_a_ticket_error_is_kept_in_the_event`, Task 5 `ticketErrorLine`.
5. The owner types a long note and the press is refused: the text stays in the box. → Task 5 `test: a refused note keeps its text`.

---

### Task 1: The calls to GitHub and to the trackers

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/development/ports.py` (`MergeRefused`, `CodeHost.merge_pull`, `CodeHost.close_pull`)
- Modify: `packages/meridian-core/src/meridian/adapters/integrations/github_pulls.py`, `github.py`, `plane.py`
- Modify: `packages/meridian-core/src/meridian/application/tickets/ports.py` (`IssueTracker.complete`), `application/tickets/service.py` (`pr_merged`, `pr_closed`, `changed_since`)
- Test: `packages/meridian-core/tests/unit/test_github_pulls.py`, `test_github_adapter.py`, `test_plane_adapter.py`, `tests/integration/test_ticket_service.py`

**Interfaces:**
- Produces:
  - `class MergeRefused(RuntimeError)` with `moved: bool` (True for 409); `str()` is GitHub's `message`.
  - `CodeHost.merge_pull(self, owner: str, repo: str, number: int, *, sha: str) -> None`, raises `MergeRefused` (405, 409, 422) or `TrackerError`.
  - `CodeHost.close_pull(self, owner: str, repo: str, number: int) -> None`.
  - `IssueTracker.complete(self, handle: TicketHandle, text: str) -> None`: comment `text`, then the finished state.
  - `TicketService.pr_merged(self, row: TicketLinkRow, url: str) -> None`; `TicketService.pr_closed(self, row: TicketLinkRow, url: str, reason: str | None) -> None`.
  - `TicketService.changed_since(self, plan_id: UUID, work_order: str, revision_id: UUID) -> int | None`: the `seq` of the plan's latest ratified revision when the work order's own item differs there (`_bare(_item(...))`, as `_changed`), else None; None also when the item is gone from that revision.

- [ ] **Step 1: Write the failing adapter tests.**
  - `test_merge_pull_puts_the_sha_and_squash`: a 200 `{"merged": true, "sha": "m"}` → returns None; the body is exactly `{"sha": "abc", "merge_method": "squash"}`.
  - `test_a_refused_merge_gives_githubs_message` (parametrized 405, 409, 422): `{"message": "Required status check \"ci\" is expected."}` → `MergeRefused` with that text; `.moved` is True only for 409; the token in a message is masked as `***`.
  - `test_a_lost_merge_answer_is_a_tracker_error`: an `httpx.ReadTimeout` → `TrackerError`.
  - `test_close_pull_patches_the_state`: `PATCH …/pulls/7` with `{"state": "closed"}`.
  - GitHub tracker `test_complete_comments_then_closes_as_completed`; Plane `test_complete_sets_the_first_completed_state` (two `completed` states, the lower `sequence` wins) and `test_complete_with_no_completed_state_is_a_tracker_error` ("The Plane project has no state in the completed group").
- [ ] **Step 2: Write the failing ticket service tests** with the file's fake tracker: `pr_merged` on a started ticket → `complete` with `Merged in <url>`; on a `done` ticket → no write; `pr_closed` with and without a reason → one comment with the exact text, no state change; `changed_since` → None when only the tier differs, the revision number when the goal differs, None when the latest is the same revision.
- [ ] **Step 3: Run them.** `uv run pytest packages/meridian-core/tests/unit/test_github_pulls.py packages/meridian-core/tests/unit/test_github_adapter.py packages/meridian-core/tests/unit/test_plane_adapter.py packages/meridian-core/tests/integration/test_ticket_service.py -q` → FAIL: the names do not exist.
- [ ] **Step 4: Implement.** `merge_pull` goes through `_call(..., allow=(405, 409, 422))` and masks the token itself on that path. `_changed` of the ticket run uses the same comparison helper as `changed_since` (one copy). Give every fake that implements `CodeHost` or `IssueTracker` the new methods where mypy or a test needs them.
- [ ] **Step 5: Run the same tests (PASS), both type checks, commit** `feat: merge and close a pull request, complete a ticket (MERIDIAN-178)`.

### Task 2: One end step for each PR, and one lock

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/prend.py`
- Modify: `application/development/watch.py` (`PrWatch` takes `end: PrEnd`; its `_end` goes), `application/development/service.py`, `application/development/readiness.py` (the `closed` tag), `packages/meridian-core/tests/live/test_pr_verdict_live.py` (the new argument)
- Test: create `packages/meridian-core/tests/integration/test_development_prend.py`; modify `test_development_watch.py`, `test_development_service.py`, `tests/unit/test_development_readiness.py`

**Interfaces:**
- Consumes: `TicketService.pr_merged`, `pr_closed`.
- Produces:
  - `class PrEnd: def __init__(self, store: DevelopmentStore, workspaces: Workspaces, tickets: TicketService, run: DevRunRow, ticket: TicketLinkRow | None) -> None` and `async def end(self, pull: PullState) -> None`. It expects `run.state` (`pr_open` or `stopped`) in its `change_run`. The reason of a close is `detail["reason"]` of the run's last `close` event.
  - `EventKind` gets `"merge"` and `"close"`.
  - `PrWatch(..., proof=, link=, end: PrEnd)`.
  - In `DevelopmentService`: `self._prs = asyncio.Lock()`; `_watch(run, read, job)` runs with the lock held by its caller; `async def _advance(self, tdd_id: UUID) -> None` steps the queue of one TDD, then fills the slots.
  - `_ticket(read, run)` falls back to the newest made link of (`plan_id`, `work_order`) when the work order is not in the queue.

- [ ] **Step 1: Write the failing `PrEnd` tests** (real store, a real folder under `tmp_path`, a recording ticket fake):
  - `test_a_merge_closes_the_ticket_removes_the_folder_and_ends_the_run`: `pr_merged` called once with the run's `pr_url`; the folder is gone; state `merged`, `merged_by == "github:octo"`, `merged_at`, one `merged` event with the head SHA.
  - `test_a_close_comments_with_the_reason_of_the_last_close_event` and `test_a_close_on_github_has_no_reason`: state `closed`, the folder gone.
  - `test_a_ticket_error_is_kept_in_the_event`: `pr_merged` raises `TrackerError("Plane said 500: x")` → still `merged`, `detail["ticket_error"]` holds the text, the folder gone.
  - `test_a_run_with_no_ticket_ends`.
  - `test_a_stop_before_the_state_change_is_run_again`: the first `change_run` raises; a second `end` with a new `PrEnd` → `merged`, no error from the missing folder.
  - `test_a_stopped_run_ends_too` (state `stopped`).
- [ ] **Step 2: Write the failing service tests** in `test_development_service.py`:
  - `test_a_merge_seen_at_the_first_poll_starts_the_next_wave`: wave 1's only run is `pr_open`; GitHub says merged; **one** `poll_once()` → the run `merged`, its ticket completed, wave 2's run exists.
  - `test_a_paused_queue_starts_nothing_after_a_merge`: the ticket and the folder are done, no new run.
  - `test_a_stopped_run_with_a_pr_is_read_only_for_its_end`: PR open → only `pull` was called (no `ci_runs`, `set_status`, `add_comment`); PR closed → `closed`.
  - `test_the_taker_waits_for_the_lock`: hold `dev._prs`, start a `_fill`, assert that a due run is still `pr_open`; release → it is taken.
  - `test_a_run_that_ended_while_the_poll_waited_is_not_ended_twice`: the runs are read, then the run is made `closed` before the lock is free → no second ticket comment.
  - readiness: the tag of a `closed` run is `Tag("none", "closed", "the wave waits for its ticket")`; of a `closed` run with a done ticket `Tag("ok", "done outside Meridian")` (as today).
- [ ] **Step 3: Run them** → FAIL (no module `prend`; wave 2 starts only at the second poll).
- [ ] **Step 4: Implement.** `poll_once`: `_left` and the watch of the PRs first, then the waves, so one poll goes from a merge to the next wave (split `_step` as needed; the failure of one TDD or one PR still stops no other). The lock is held for each `take_waiting` call, for each `_watch` (the run is read again inside it; skip it when it is not `pr_open` or `stopped` now) and for each state change of `_left`. Never hold it over an agent session.
- [ ] **Step 5: Run the development tests** `uv run pytest packages/meridian-core/tests -q -k "development"` (PASS), both type checks, commit `feat: one end step for a merged or closed PR (MERIDIAN-178, MERIDIAN-172)`.

### Task 3: A conflict or red CI always has a way out, and the asked round

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0045-dev-asked.py`
- Modify: `application/development/verdict.py` (`decide`, `counted`), `findings.py` (`sync_findings`), `watch.py` (`_sync`), `ports.py` (`DevRunRow.asked: bool = False`, `fix_due`, `ask_round`, the `take_waiting` docstring), `adapters/store/store.py` (`_DEV_RUN`, `_RUN_FIELDS`, `_due_fix`, `take_waiting`), `prfix.py`, `coding.py` (the cap in the two prompts)
- Test: `tests/unit/test_development_verdict.py`, `tests/integration/test_development_findings_sync.py`, `test_development_watch.py`, `test_development_store.py`, `test_development_prfix.py`

**Interfaces:**
- Produces:
  - `counted(f: FindingRow) -> bool` in `verdict.py`: Important and `open`, `disputed` or `dispute_rejected`; `decide` uses it.
  - `sync_findings(..., settled: bool = False)`: with it, a `disputed` finding that the check no longer gives is `fixed` too. `PrWatch._sync` passes True (sources `ci` and `conflict`).
  - `DevelopmentStore.fix_due(self, run_id: UUID) -> bool` (as `brief_due`, over `_due_fix`).
  - `DevelopmentStore.ask_round(self, run_id: UUID, event: NewEvent | None) -> None`: `asked = true` in any state, with the event in the same transaction.
  - The taker: a `pr_open` run with `has_issues` on its head is due also when it is `asked`. The same UPDATE sets `asked = false` when it makes the run `fixing`, and adds 1 to `rounds_post` when a finding is due (under the cap, or asked).

- [ ] **Step 1: Write the failing pure tests.**
  - `test_a_conflict_does_not_wait_for_ci`: `decide(ci=ci_of([], {}), mergeable=False, mergeable_state="dirty", …reviewed)` → `has_issues`, reasons `[{"kind": "mergeable", "text": "The PR cannot be merged (dirty)"}]`. Today: `checking`. Also: `mergeable=None` with no CI run stays `checking`.
  - `test_a_settled_check_closes_its_disputed_finding` and `test_without_settled_a_disputed_finding_stays`.
- [ ] **Step 2: Write the failing store tests** (the file's helpers; `verdict="has_issues"`, `verdict_sha = head_sha`, reviewed):
  - `test_an_asked_run_at_the_cap_gets_one_round`: `rounds_post=5`, one open Important `pr` finding, `ask_round` → `take_waiting` gives `fixing`, `rounds_post == 6`, `asked` False; back in `pr_open` with the verdict on the head: no second round.
  - `test_an_asked_run_with_no_finding_is_taken_once_and_counts_no_round` (a no-CI repo whose gate pass already failed on the head: the gate-only pass runs again).
  - `test_a_note_during_a_round_is_due_after_it`: `ask_round` on a `fixing` run; after `pr_open` with `has_issues` on the head → due.
  - `test_an_asked_run_that_passes_is_not_taken`; `test_an_asked_run_is_due_for_its_round_before_its_brief`; `test_fix_due_is_the_takers_rule`.
- [ ] **Step 3: Write the failing poll and round tests.**
  - watch: `test_a_conflicted_head_with_no_ci_run_gets_has_issues` (dirty, `runs = []`, real conflicting commits → a `conflict` finding, the verdict `has_issues`); `test_a_job_green_after_a_re_run_closes_its_disputed_finding` → the next verdict is `passes`.
  - prfix: `test_the_re_review_closes_an_owner_note`: an open finding of source `owner` with no path; the scripted re-review says `addressed` → `fixed`, and the prompt held its text. `test_a_disputed_note_goes_to_the_owner`: state `disputed`, no reviewer session for the answer. `test_a_round_past_the_cap_says_6_of_6` in the agent's prompt. `test_a_head_the_owner_moved_asks_again`: the round that ends with no session (the owner pushed) sets `asked = True`.
- [ ] **Step 4: Run them** `uv run pytest packages/meridian-core/tests -q -k "development"` → the new ones FAIL for the stated reasons; keep the output.
- [ ] **Step 5: Implement.** In `decide` only the wait changes: wait when `mergeable is None`, or when CI runs and the PR can merge. `_checks` of `PrFixLoop` takes findings whose source starts with `reviewer` or is `owner`. The prompts get `max(CAP, round)` as the cap.
- [ ] **Step 6: Run the development tests and the migration tests (PASS), both type checks, commit** `fix: a conflict or red CI always gets a round when asked (MERIDIAN-178, MERIDIAN-182)`.

### Task 4: The presses in the service

**Files:**
- Create: `packages/meridian-core/src/meridian/application/development/actions.py`
- Modify: `application/development/service.py`, `watch.py` (`poll(self, *, settle: bool = False)`, `SETTLE_TRIES = 5`, `SETTLE_SECONDS = 2.0`), `prbrief.py` (`history`, `history_text`)
- Test: create `packages/meridian-core/tests/unit/test_development_actions.py`, `packages/meridian-core/tests/integration/test_development_presses.py` (import the fixtures of `test_development_service.py` as its neighbours do); modify `test_development_watch.py`

**Interfaces:**
- Consumes: everything that Tasks 1 to 3 produce.
- Produces:
  - `actions.py`: `Button(on: bool, why: str | None)` (moved here from `service.py`, which imports it); `@dataclass(frozen=True) class Actions: merge: Button | None; note: Button | None; close: Button | None; retry: str | None` (the label); `def actions(run: DevRunRow, *, fix_due: bool, has_ci: bool | None) -> Actions`.
  - `DevelopmentService.merge(self, tdd_id: UUID, work_order: str, *, sha: str, overrule: bool, actor: Actor) -> None`, `add_note(self, tdd_id, work_order, text: str, actor) -> None`, `retry(self, tdd_id, work_order, actor) -> None`, `close_pr(self, tdd_id, work_order, reason: str, actor) -> None`. An unknown work order → `LookupError`; a blank or too long text → `ValueError`; off → `DevelopmentRefused`.
  - `WorkOrderView` gets `actions: Actions`, `ticket_number: str | None`, `ticket_url: str | None`, `ticket_error: str | None`, `changed: int | None` (None for a `merged` or `closed` run).

- [ ] **Step 1: Write the failing table test** `test_the_button_table`, one parametrized case for each row of the spec's table "When a button is off" and for each text of the Global Constraints: `passes`; `has_issues` with each overrulable kind alone; `ci` and `mergeable`, each with `fix_due` True (the "first" text, `retry is None`) and False (the "did not" text, the label); both kinds → the conflict text and label; `has_ci=False` with a `ci` reason → "the checks"; `checking`; a verdict for an older head; `fixing` with a PR, `pr_review`, `pr_brief`; `stopped` with a PR; `fixing` with no PR, `merged`, `closed` → each button None.
- [ ] **Step 2: Write the failing merge tests** (the fake `Host` gets a scripted `merge_pull`, which marks the PR merged on success):
  - `test_a_passing_pr_merges`: the host got the shown SHA; the run is `merged`; the ticket is completed; an owner `merge` event `{"overruled": [], "reasons": []}`; the next wave's run exists after `wait_idle()`.
  - `test_a_moved_head_is_refused` (the head moved on GitHub after the page's read) and GitHub's own 409: the exact text, no `merge` event, no overruled finding, the ticket untouched.
  - `test_ci_red_since_the_page_was_read_is_refused` with the CI text.
  - `test_issues_without_overrule_are_refused`; `test_an_overruled_merge_records_the_findings`: each `counted` finding is `overruled`, the event holds their ids and the reason texts, and the history of such a finding ends with the `merge` event, text `overruled at the merge`.
  - `test_githubs_refusal_is_shown_and_changes_nothing` (405).
  - `test_a_lost_merge_answer_is_a_merge`: `merge_pull` raises `TrackerError`, the PR reads merged → `merged`, no refusal. `test_a_lost_answer_with_the_pr_open_is_refused`.
  - `test_a_pr_merged_on_github_before_the_press_ends_as_merged`: no `merge_pull` call, no refusal.
  - `test_mergeable_null_is_read_again` (watch level, `SETTLE_SECONDS` patched to 0): null twice, then true → `passes`; null always → 6 reads, `checking`; a normal poll reads once.
  - `test_the_taker_cannot_take_the_run_during_a_merge`: `has_issues` with a due round, `merge_pull` waits on an event, a `_fill` starts → the run is never `fixing`.
- [ ] **Step 3: Write the failing note, retry and close tests.**
  - `test_a_note_on_a_passing_pr_starts_a_round`: after `wait_idle()` one open `owner` finding with the text, the verdict `has_issues`, a `fixing` session that got the text in its prompt.
  - `test_a_note_while_the_agent_works_waits_for_the_next_round`; `test_a_blank_note_is_refused` (`ValueError`).
  - `test_retry_opens_the_disputed_findings_and_asks`: `conflict`, `ci` and `gate:…` `disputed` → `open`; a `disputed` finding of source `owner` stays; an owner `again` event on the head. `test_retry_is_refused_when_it_is_not_offered`.
  - `test_close_comments_closes_and_ends`: the PR comment `Closed in Meridian: <reason>`, then `close_pull`, the owner's `close` event, the run `closed`, the ticket comment with the reason, no new run. `test_close_of_a_merged_pr_ends_as_merged`. `test_a_stopped_run_can_be_closed`. `test_a_refused_close_changes_nothing` (`TrackerError` → `DevelopmentRefused`, no event).
  - view: `test_the_view_holds_the_ticket_its_error_and_the_changed_plan`.
- [ ] **Step 4: Run them** → FAIL (no module `actions`).
- [ ] **Step 5: Implement.** Each press holds `_prs` from its first read of the run to its last write; `_advance` (after a merge or a close) and the poll after a note run in the background through `_spawn`, after the lock is free. `merge`: `poll(settle=True)`, read the run, the checks of the spec in its order, `merge_pull`, the `merge` event and the overruled rows, then `PrEnd.end` with the PR read again. After GitHub merged, an error is logged and never raised.
- [ ] **Step 6: Run the development tests (PASS), both type checks, commit** `feat: merge, note, retry and close from Meridian (MERIDIAN-178)`.

### Task 5: The routes and the page

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/development.py`, `schemas.py`; regenerate `apps/meridian-web/openapi.json` and `src/lib/generated/api.d.ts` as the repo does it
- Create: `apps/meridian-web/src/app/projects/[id]/plans/work/[workOrder]/Actions.tsx`
- Modify: `page.tsx` beside it, `apps/meridian-web/src/lib/workOrder.ts`, `src/app/globals.css`
- Test: `apps/meridian-api/tests/test_development_api.py`, `apps/meridian-web/src/lib/workOrder.test.ts`

**Interfaces:**
- Consumes: the four service methods and the `WorkOrderView` fields of Task 4.
- Produces: `POST /documents/{document_id}/development/work/{work_order}/merge` (`MergeIn {sha: str, overrule: bool = False}`), `/note` (`NoteIn {text: str}`), `/retry` (no body), `/close` (`CloseIn {reason: str}`), each → `WorkOrderOut`. Check that no new schema name repeats one that exists (two classes of one name break the generated types).

- [ ] **Step 1: Write the failing API tests:** each route calls its method with the operator as the actor and answers the new view; `DevelopmentRefused` → 409 with the text in `detail`; a blank note → 400; an unknown work order → 404; the GET holds `actions`, `ticket_number`, `ticket_url`, `ticket_error` and `changed`.
- [ ] **Step 2: Write the failing helper tests** in `workOrder.test.ts`:
  - `mergeQuestion(v)` → null for `passes`; for 2 counted findings as the only reason `{title: "Merge with 2 open Important findings?", reasons, body}`; for 1 `"Merge with 1 open Important finding?"`; with a `tests` or `review` reason `"Merge with these issues?"`. `body` = `Meridian records this as overruled by you, then merges head 9c2e41b of PR #57 with a squash and closes ticket #42. The next wave starts when this wave is complete.`, without ` and closes ticket #42` when there is no ticket. A ticket number that is not a plain number ("BILL-7") gets no `#`.
  - `ticketErrorLine(v)` → merged `The ticket was not closed: <error>. Close it by hand.`; closed `The ticket did not get the comment: <error>. Close the ticket when the work is merged in another PR.`; null without an error.
  - `changedLine(v)` → `The work order changed (plan revision 4).`
  - `pollsWorkOrder` → true in each state but `merged` and `closed`.
  - `press(call, text)` (the state step of a form): a refusal keeps the text and gives the message; a success clears it and gives the new view. Test name: `a refused note keeps its text`.
- [ ] **Step 3: Run them** `uv run pytest apps/meridian-api/tests/test_development_api.py -q` and `npm test` in `apps/meridian-web` → FAIL.
- [ ] **Step 4: Implement the routes, the types and the helpers** (PASS).
- [ ] **Step 5: Build the page with the `impeccable` skill,** from the two mockups: "Merge" at the right of the head (`button.solid` when it is on), disabled with its reason beside it, tied with `aria-describedby`; the question panel under the facts; then the row: the retry button (when there is one), "Add a note", "Close the PR". The note and close forms open in place, one panel at a time: a labelled `textarea` ("What must change?" with the line "The agent fixes this in the same PR."; "Why do you close it?" with the line "The ticket stays open. Close it when the work is merged in another PR: the next wave waits for it."), the submit buttons "Add the note" and "Close the PR", and "Cancel". Focus goes to the panel when it opens and back to its button on Cancel. While a press goes, its buttons are off and say what goes ("Merging…"). A refusal is a `role="alert"` line at the panel. `changedLine` and `ticketErrorLine` are lines under the head.
- [ ] **Step 6: Render and look** at 1280 px and 390 px with stub data: `passes`, the question, a conflict with its retry button, the open note form, a refusal, `merged` with a ticket error. Compare with the mockups; no sideways scroll at 390 px. Save the screenshots in the task's report folder.
- [ ] **Step 7: Run** `npm test`, `npm run build`, the API tests and both type checks (PASS), commit `feat: the actions on the work order page (MERIDIAN-178)`.

### Task 6: The live proof and the documents

**Files:**
- Modify: `packages/meridian-core/tests/live/test_pr_verdict_live.py`, `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `docs/superpowers/specs/2026-12-09-development-stage-design.md`

- [ ] **Step 1: Extend the live test** (it is skipped without its two variables; CI never runs it): PR A merges through `GitHubPulls.merge_pull` with its head SHA in place of the test's own REST call; before that, a merge with the SHA of PR A's first commit (PR A gets two) → `MergeRefused` with `moved`. PR B (`FAIL` on its head) is closed through `close_pull`, and `PrWatch` ends it as `closed`. Do not run it: the controller does.
- [ ] **Step 2: RUNBOOK.** "The PR and its verdict": how to merge from the page, what can be overruled and what cannot, the note, the retry button, the close, and the rule "close the ticket only when the work is merged". The states table (`pr_open`, `merged`, `closed`). "Merged or closed on GitHub": the same steps run. "Where the clones are": the folder goes when the run is merged or closed. The live test's text. Remove each line that says you merge on GitHub only, or that Meridian never deletes a run folder.
- [ ] **Step 3: ARCHITECTURE:** the end step, the lock, `actions.py`, `asked`. **Parent spec:** "(merge, or close and start again)" → "(merge, add a note, or close)"; remove "a merge on GitHub without a closed ticket is not seen (…)" from the known issues.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core/tests/live/test_pr_verdict_live.py -q` (skipped, no error) and `./scripts/check.sh` (exit 0), commit `docs: merge, note and close from the work order page (MERIDIAN-178)`.

## After the tasks (the controller)

The final whole-branch review on Opus, one fix wave, the gate, then the live test on `ianynchen/meridian-live-test` (the owner allows merges there), then the PR.
