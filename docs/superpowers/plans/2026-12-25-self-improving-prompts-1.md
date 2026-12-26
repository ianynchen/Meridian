# Self-improving prompts, part 1 (MERIDIAN-259)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner presses "Evolve" in the header of the portal. Meridian writes, tests and compares new texts of its own review prompt, and the page says if one is better.

**Architecture:** A new application package `improvement`. A replay runs the normal review on a copy of a saved document in a scratch schema, with the prompt texts under test. The appraiser scores it. GEPA drives the learning through one adapter; a final check compares the best texts with the current ones. An improvement is a job in `meridian serve`; the database keeps its progress and result, and the portal shows them.

**Tech Stack:** Python 3.13, PostgreSQL, `gepa` 0.1.4, Tradewind.

**Spec:** `docs/superpowers/specs/2026-12-25-self-improving-prompts-design.md`

`C` = `packages/meridian-core/src/meridian`. `T` = `packages/meridian-core/tests`. `I` = `C/application/improvement`.

**What part 1 leaves out:** real documents, approve, refuse and go back, and the setting manual / automatic (MERIDIAN-260). An automatic start before the owner can approve would only cost. Part 1 never changes a prompt.

## Global Constraints

- Start, stop, progress and result are in the portal. There is no command.
- In part 1 only the button "Evolve" starts an improvement. One runs at a time.
- Ready means: at least `improve_after` reviews judged since the last improvement ended (state `ended`, not `failed` or `stopped`), one or more with a bad result, and none runs. The server checks it too, not only the button.
- A replay changes nothing in the schema of the owner's documents, and always drops its own schema.
- Only an answer that fails the review's checks scores 0. Every other failure gives no score.
- The appraiser is not told which text it judges. No improvement changes a prompt of the appraiser.
- `gepa` is imported in `I/learner.py` only. It is in the extra `agents`, `gepa==0.1.4`.
- One responsibility for each class and file; state stays inside its class.
- On the Settings page: `[agents] improve_after`, default 10, 1 to 1000, and `[agents] improve_rounds`, default 12, 1 to 50: the most new texts that one improvement tries. Fixed: 5 repeats for the best 3, 10 runs in the final check, 4 replays at a time.
- Clearly better: at least one third fewer bad findings on the check documents. The other limits: 25% longer text, 25% more findings, one defect of 15, 5% in the permutation test.
- No prompt has a word of a control document (`T/unit/test_prompt_domains.py`).
- An improvement and each replay report traces (LangFuse), metrics (Grafana) and logs (Loki) as a run does. Replays are marked, so they do not count as real reviews. Telemetry is at the edges; the logic knows nothing of it.
- Loose coupling: a part gets what it needs as an argument, by a small protocol or a callable.
- Only `_test` databases in tests. No real model in CI. Run no command that deletes. Read nothing under `~/.config`.

## Review Focus

1. A usage limit in the middle of the learning: the improvement ends as "failed" with that reason, and no text is called worse because of it (Tasks 2 and 5).
2. "Stop", or a stop of Meridian, during a replay: no scratch schema and no agent session stays, and the page says "stopped" (Tasks 2 and 7).
3. Two replays with different texts at the same time: each review gets its own text (Task 1).
4. A review with no findings: it has a score, and nothing divides by zero (Task 3).
5. No new text is better: the improvement says "no gain shown" and does not pay for a final check (Task 7).

---

### Task 1: The parts of the review prompt that may change

**Files:**
- Create: `C/application/assistants/prompts/review-find.md`, `review-worth.md`, `review-write.md`
- Modify: `review-system.md`, `prompts/__init__.py`
- Test: `T/unit/test_prompt_parts.py`; `T/unit/test_recorded_engine.py`, `T/unit/test_prompts.py`, `T/integration/test_session_prompts.py`, `test_review_runner.py` (the lists of files)

**Interfaces:**
- Produces: `REVIEW_PARTS: tuple[str, ...] = ("review-find.md", "review-worth.md", "review-write.md")`.
- Produces: `texts_under_test(texts: Mapping[str, str])`, a context manager on a `ContextVar`. Inside it, `_text(name)` gives `texts[name]` and records the hash of that text (sha256, first 12).
- Produces: `part_texts(names: Sequence[str]) -> dict[str, str]`: the current bodies.

| File | The text of `review-system.md`, section "What you review" |
|---|---|
| `review-find.md` | the paragraph "In a full review, read the whole document …" |
| `review-worth.md` | the paragraphs "Raise a finding only when …" and "Walk every quality area …" |
| `review-write.md` | "For each finding on a criterion:" to the end of the list "The classes:" |

Everything else of the prompt stays in `review-system.md`, with `$find`, `$worth` and `$write` in the three places. `review_system()` fills them.

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_text_of_the_review_prompt_did_not_change():
    assert hashlib.sha256(review_system().encode()).hexdigest()[:12] == "bdcc564c6564"

async def test_two_tasks_at_the_same_time_each_have_their_own_text():
    async def one(text):
        with texts_under_test({"review-find.md": text}):
            await asyncio.sleep(0)
            return text in review_system()
    assert await asyncio.gather(one("Alpha."), one("Beta.")) == [True, True]
    assert "Alpha." not in review_system()
```

  Also: `test_a_text_under_test_is_recorded_with_its_own_hash`; `test_a_text_with_a_dollar_sign_is_kept` (`"Costs $5 or ${x}."` comes out unchanged).
- [ ] **Step 2: Run them.** `uv run pytest packages/meridian-core/tests/unit/test_prompt_parts.py -q`. Expected: FAIL, `ImportError`.
- [ ] **Step 3: Implement.** Each new file has the frontmatter of the others, version 1; `review-system.md` gets version 11 and its new hash.
- [ ] **Step 4: Run** `T/unit` and the integration tests that name the prompt files. Expected: PASS.
- [ ] **Step 5: Commit** `refactor: the parts of the review prompt that may change are files of their own (MERIDIAN-259)`.

### Task 2: Replay one review

**Files:**
- Create: `I/__init__.py`, `I/cases.py`, `I/replay.py`, `I/control/*.json`, `C/adapters/store/scratch.py`
- Create: `packages/meridian-core/evals/make_control_cases.py` (writes the three files from the fixtures of the evals)
- Modify: `packages/meridian-core/pyproject.toml` (import-linter: `improvement` is the first row of "application order")
- Test: `T/integration/test_improvement_replay.py`, `T/unit/test_improvement_cases.py`

**Interfaces:**
- Produces, in `cases.py`:
  - `SavedDocument(doc_type: str, title: str, prefix: str, brief_problem: str | None, brief_proposal: str | None, content: Mapping[str, object])`
  - `ReviewCase(name: str, documents: tuple[SavedDocument, ...], defects: Mapping[str, str], use: Literal["learn", "check"])`. The top document is first; the last one is reviewed.
  - `control_cases() -> tuple[ReviewCase, ...]`
- Produces, in `replay.py`:
  - `ScratchStores` (Protocol): `open() -> AsyncContextManager[MeridianStoreLike]`, where the store has the ports that `AuthoringService` and `AppraisalStore` need.
  - `Replayed(service: AuthoringService, store, document_id: UUID, run: RunRow, refused: bool)`. `refused`: the answer failed the checks.
  - `ReplayFailed(Exception)`: the replay ended for a reason outside the prompt; the message is the reason of the run.
  - `ReviewReplay(stores, engine_for: Callable[[AgentSessionStore], AgentEngine], declaration, settings)` with `run(case: ReviewCase, texts: Mapping[str, str]) -> AsyncContextManager[Replayed]`. The schema lives as long as the block.
- Produces, in `scratch.py`: `ScratchSchemas(dsn: str)`, an implementation of `ScratchStores` with schemas `improve_<12 hex>`, and `drop_left() -> int`, which drops the schemas with exactly that name form.

Control cases: `import-prd` (variant `prd-import`, P1 to P4, learn), `import-frd` (variant `frd`, D2 to D7, with its ratified PRD, learn), `order-tracker` (D1 to D5, check). Task 9 adds the Shift Swap ones.

- [ ] **Step 1: Write the failing tests**, with a scripted engine as in `T/integration/test_review_runner.py`:
  - `test_a_replay_reviews_the_copy_with_the_texts_under_test`: the system prompt that the engine got holds the text under test; the run is a full review; the items are in the scratch store.
  - `test_the_schema_of_the_owner_is_unchanged`: the row counts of each table of the main test schema are equal before and after.
  - `test_the_schema_goes_away`: also when the block raises, and when the task is cancelled in the turn.
  - `test_an_answer_that_fails_the_checks_two_times_is_refused`: `refused is True`, no exception.
  - `test_a_lost_connection_is_not_the_fault_of_the_prompt`: a turn with `ok=False` and the reason "usage limit reached" on each attempt raises `ReplayFailed` with that reason.
  - `test_the_replay_has_no_sources_no_web_and_no_side_pass`: the options that the engine got.
  - `test_drop_left_drops_only_its_own_schemas`: a schema `improve_notes` stays.
  - `test_the_control_cases_hold_what_their_defects_say`: names, document types, 4 + 6 + 5 defects, the `use` of each.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Copy the documents as `load_prd` and `load_frd` in `evals/frd_fixture.py` do. A parent is ratified through the service. A new `DraftRunner` for each replay, because the runner keeps built prompts. `refused` is true only when the last entry of `run.usage["attempt_log"]` has the outcome `checks-failed`.
- [ ] **Step 4: Run** the two files and `T/architecture`. Write the time of one replay with the scripted engine in the report. Expected: PASS.
- [ ] **Step 5: Commit** `feat: replay a review on a copy of a saved document (MERIDIAN-259)`.

### Task 3: Score one replay

**Files:**
- Create: `I/score.py`, `I/defects.py`, `prompts/match-defects-system.md`, `prompts/match-defects.md`
- Modify: `C/application/assistants/actions/table.py` (`match-defects`, a session of the type `reviewer`), the lists of verbs in the tests, `apps/meridian-web/src/lib/settings.ts`, `docs/RUNBOOK.md`
- Test: `T/unit/test_improvement_score.py`, `T/integration/test_improvement_score.py`

**Interfaces:**
- Consumes: `Replayed`; `Appraiser.groups` and `Appraiser.judge` (not `appraise`: it logs a failure and does not raise it).
- Produces: `Fault(note: str, fault: str, reason: str)`, with `fault` one of `wrong-document`, `question-for-a-correction`, `wrong-person`, `no-options`, `nothing`, `not-asked`, `defect-not-found`, `refused`.
- Produces: `ReviewScore(value: float, items: int, useful: int, bad: int, not_asked: int, not_decided: int, defects_found: frozenset[str], faults: tuple[Fault, ...], cost_usd: float | None)`.
- Produces: `ReviewScorer(declaration, settings, engine_for).score(case: ReviewCase, replayed: Replayed) -> ReviewScore`. It raises `ReplayFailed` when the appraiser or the match fails two times.
- Produces: `DefectMatcher(engine, declaration).found(defects, notes) -> frozenset[str]`: one session; each finding can report several defects.

`value = 2 * useful / (2 * useful + bad + not_asked + defects not found)`; 1.0 when the denominator is 0; 0.0 when refused. `not_decided` is in no other count. The counts use the rules of `review_quality.py` (move the shared function there, do not copy it).

- [ ] **Step 1: Write the failing tests.** The table of values:

| useful | bad | not asked | defects not found | value |
|---|---|---|---|---|
| 7 | 4 | 2 | 0 | 0.7 |
| 0 | 0 | 0 | 0 | 1.0 |
| 0 | 0 | 0 | 5 | 0.0 |
| 5 | 0 | 0 | 0 | 1.0 |

  Also: `test_a_refused_answer_scores_zero_and_says_why`; `test_a_finding_on_the_parent_counts` (an FRD review with a `parent_item` finding); `test_one_finding_can_report_two_defects`; `test_an_appraiser_that_fails_two_times_gives_no_score`; `test_there_is_exactly_one_full_round` (else an assertion fails: no silent score of 1.0); `test_the_appraiser_does_not_get_the_text_under_test`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The match prompt gives the defects and all findings of the replay, those on the parent too, and asks for each finding the ids of the defects that it reports.
- [ ] **Step 4: Run** `T/unit`, the new integration file, and the web unit tests for the settings. Expected: PASS.
- [ ] **Step 5: Commit** `feat: score a replayed review (MERIDIAN-259)`.

### Task 4: An agent writes a new text

**Files:**
- Create: `I/proposer.py`, `prompts/improve-system.md`, `prompts/improve.md`
- Modify: `actions/table.py` (`improve`, a session of the type `editor`), and the same lists as in Task 3
- Test: `T/unit/test_improvement_proposer.py`

**Interfaces:**
- Consumes: `Fault`, `ReviewCase`.
- Produces: `PromptProposer(engine, originals: Mapping[str, str], cases: Sequence[ReviewCase]).propose(texts: Mapping[str, str], faults: Mapping[str, Sequence[Fault]]) -> dict[str, str]`. The keys of `faults` are the names of the cases. It raises `ProposalFailed` when the agent has no good answer after one repair.
- Produces: `text_problems(new, originals, cases) -> list[str]`.

The system prompt says: you improve the instructions of a reviewer; the current parts, what the judge counts (the text of `appraise-system.md`), and the faults of the last reviews are given; find the cause that the faults have in common and change the rule that causes it; keep a rule that works; write general rules, with no fact of the documents; an example uses the library product; do not tell the reviewer to say less only to have fewer faults.
The output has each part by name, and `why`: one sentence, for the owner.

`text_problems` refuses: a missing or empty part; all parts together more than 25% longer than the originals; an item id of a case (its prefix, as in `REQ-PRI-013`); the title of a case; a class or rating that the declaration does not have. The ids of the library examples (`FEAT-ACME-02`) pass.

- [ ] **Step 1: Write the failing tests:** one for each refusal, one for the ids that pass, `test_a_refused_text_gets_one_repair_with_the_problems`, `test_two_bad_answers_raise`, `test_a_turn_with_no_answer_raises_with_its_reason`, `test_the_current_text_passes` (`text_problems(part_texts(REVIEW_PARTS), …) == []`).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `T/unit`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: an agent writes a new text of a prompt from its faults (MERIDIAN-259)`.

### Task 5: Learn with GEPA

**Files:**
- Create: `I/learner.py`
- Modify: `packages/meridian-core/pyproject.toml` (extra `agents`), `uv.lock`; `T/architecture` gets a check that only `learner.py` imports `gepa`
- Test: `T/unit/test_improvement_learner.py`

**Interfaces:**
- Consumes: `Judge = Callable[[ReviewCase, Mapping[str, str]], Awaitable[ReviewScore]]` (replay and score of one case, made in Task 7), `PromptProposer`.
- Produces: `Tried(texts: dict[str, str], why: str, scores: dict[str, float])`, and `mean`, the average of `scores`.
- Produces: `PromptLearner(judge, proposer, cases, rounds: int).learn(texts: Mapping[str, str]) -> list[Tried]`: each text that GEPA kept, the start text first. A `ReplayFailed` of the judge or of the proposer's engine comes out of `learn`.

GEPA 0.1.4 facts, tested: `optimize(seed_candidate, trainset, adapter=…, module_selector="all", reflection_minibatch_size=len(cases), stop_callbacks=[MaxCandidateProposalsStopper(rounds), …], logger=…, skip_perfect_score=False)` needs no `reflection_lm` when the adapter has `propose_new_texts`; `MaxCandidateProposalsStopper` (`gepa.utils`) makes exactly the given number of proposals: 12 rounds with 2 cases are at most about 60 reviews. It is synchronous. It catches an exception of the proposer and goes on, and it reads the stop callbacks only between two iterations.

- [ ] **Step 1: Write the failing tests**, with stand-in functions, as in the spike:
  - `test_it_finds_the_better_text`: the judge gives 0.3 for each of three rules in the text; the last `Tried` has all three.
  - `test_a_usage_limit_stops_it`: the judge raises `ReplayFailed("usage limit")` in the third call; `learn` raises it; the judge is not called again.
  - `test_a_failed_proposal_is_only_a_lost_try`: `ProposalFailed` one time; the learning goes on.
  - `test_a_cancel_ends_the_thread`: cancel `learn` while the judge waits; the judge is cancelled, and no thread of the learner lives after 2 s.
  - `test_the_start_text_is_first`; `test_it_makes_at_most_the_given_rounds` (count the proposals, 1 and 3 rounds).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The adapter keeps the first fatal error, and the stop callback reads it. `learn` runs `gepa.optimize` in a thread; the adapter gives its coroutines to the loop with `run_coroutine_threadsafe`. On a cancel: set the stop, cancel the open futures, wait for the thread.
- [ ] **Step 4: Run** `T/unit` and `T/architecture`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: learn a better prompt with GEPA (MERIDIAN-259)`.

### Task 6: The final check

**Files:**
- Create: `I/final_check.py`
- Test: `T/unit/test_improvement_final_check.py`

**Interfaces:**
- Consumes: `ReviewScore`, `ReviewCase`.
- Produces: `Runs = Mapping[str, Sequence[ReviewScore]]`, by the name of the case.
- Produces: `Verdict(outcome: Literal["clearly-better", "smaller-gain", "no-gain-shown"], reasons: tuple[str, ...], fewer_bad: float, p_value: float)`.
- Produces: `verdict(old: Runs, new: Runs, cases: Sequence[ReviewCase]) -> Verdict` and `permutation_p(old, new, draws=10_000, seed=0) -> float`. Both are pure functions.

The five rules of the design, "4. Final check". `permutation_p` mixes the bad findings of old and new inside each case; the statistic is the sum over the cases of the difference of the averages; `p = (1 + draws at least as large) / (1 + draws)`. `reasons` has one sentence with the numbers for each rule that fails.

- [ ] **Step 1: Write the failing tests:** `test_half_the_bad_findings_is_clearly_better`; `test_a_quarter_fewer_is_a_smaller_gain`; `test_equal_runs_show_no_gain`; `test_a_lost_defect_refuses` (one defect fewer in each run); `test_half_a_defect_fewer_on_average_passes`; `test_a_text_that_says_less_is_refused` (fewer bad, lower score); `test_a_text_that_splits_findings_is_refused` (30% more findings); `test_a_gain_on_a_learning_document_does_not_count`; `test_no_bad_finding_before_shows_no_gain` (nothing divides by zero); `test_one_document_with_many_findings_does_not_decide_alone` for `permutation_p`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** with the standard library.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: the final check of a new prompt (MERIDIAN-259)`.

### Task 7: One improvement, as a job that the database records

**Files:**
- Create: `I/improver.py`, `I/improvements.py`, `C/adapters/store/migrations/0056-improvement.py`, a store file for the table beside that of the appraisals
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py`
- Test: `T/unit/test_improver.py`, `T/integration/test_improvements.py`, `apps/meridian-cli/tests/` (the serve test)

**Interfaces:**
- Consumes: all parts above.
- Produces: `Limits(rounds=12, repeats=5, runs=10, at_once=4)`; `PromptImprover(replay, scorer, proposer, cases, limits).improve(texts, progress) -> Verdict`. `progress` is an async callback that gets the `ImprovementReport` after each step: the step, the texts tried with their `why` and scores, all counts, the cost.
- Produces: the table `improvements`: id, prompt (`review`), state (`running`, `ended`, `failed`, `stopped`), rounds, started_by, started_at, ended_at, the start texts, the best texts, report (jsonb), outcome, error. A partial unique index permits one `running` row.
- Produces: `Readiness(ready: bool, reviews: int, needed: int, bad: int, running: RunningStep | None)`, and `Improvements(store, make_improver, settings)` with `readiness()`, `start(by: Actor) -> UUID` (`ImprovementRuns` when one runs, `NotReady` when not ready), `stop(id)`, `list() -> list[Improvement]`, `aclose()`. `make_improver` builds the engine for one improvement and closes it at the end, so a settings save does not wait for it.

The steps of `improve`: learn; the best three of what it tried, with the start text always in the comparison, get `repeats` more replays on the learning cases; the best average goes on; when that is the start text, the outcome is "no-gain-shown" with no final check; else the final check on all cases, both texts, and `verdict`.
A replay that raises `ReplayFailed` is repeated one time in each step, then the improvement fails.

- [ ] **Step 1: Write the failing tests.** `improver`, with stand-ins for replay and scorer: `test_the_whole_way_to_clearly_better`; `test_no_better_text_ends_with_no_final_check` (count the replays); `test_a_lucky_text_loses_in_the_repeats`; `test_one_failure_is_repeated_and_two_end_it`; `test_not_more_than_four_replays_at_a_time`; `test_the_report_of_a_failed_improvement_has_what_it_tried`. `improvements`, with a real database: `test_a_second_start_is_refused_while_one_runs`; `test_nine_of_ten_reviews_are_not_enough_and_ten_are`; `test_ten_reviews_with_no_bad_result_are_not_ready`; `test_a_failed_or_stopped_one_does_not_use_up_the_reviews`; `test_an_ended_one_starts_the_count_again`; `test_stop_records_stopped_and_drops_the_scratch_schema`; `test_aclose_records_stopped`; `test_a_row_that_a_crash_left_running_is_stopped_at_the_next_start`; `test_the_report_can_be_read_while_it_runs`; `test_an_error_text_has_no_dsn`. Serve: the start calls `drop_left`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The engine: as `_engine` in `serve.py`, and a `RecordedEngine` on each scratch store. `aclose` is on the stack of `prepare`, before the store closes. Its spans carry a mark, so the numbers of real reviews in Grafana stay correct.
- [ ] **Step 4: Run** the unit, integration and CLI tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: an improvement runs in serve and is recorded (MERIDIAN-259)`.

### Task 10: The score and the prompts in use, in Grafana (built after Task 7, before Task 8)

The owner, 2026-12-25: a graph of the evolution score in Grafana, and the version of the prompts that are in use.

**Files:**
- Create: `C/application/assistants/prompt_metrics.py`
- Modify: the telemetry module of `I` (Task 7), `apps/meridian-cli/src/meridian/adapters/cli/telemetry.py` or `serve.py` (wiring only), `grafana/meridian.json`, `docs/components/prompt-versions.md`, `docs/RUNBOOK.md`
- Test: a unit test for each metric with the in-memory reader that the repo uses; the tests of the dashboard file

**Interfaces:**
- Consumes: the telemetry module of Task 7, `ReviewScore`; the prompts module (`name`, `version`, `hash` of each file).
- Produces: the histogram `meridian.evaluation.score`, unit `1`, buckets 0.1 to 1.0 in steps of 0.1. One measurement for each scored replay. Attributes: `gen_ai.evaluation.name` = `review`, `meridian.improvement.step` (`learn`, `repeat`, `final`), `meridian.improvement.text` (`current` for the start text, `new` for each other one), `meridian.improvement.case`. No hash, no round and no id: each value would be a new series.
- Produces: the observable gauge `meridian.prompt.info`, value 1 for each prompt that is active in this process, with `gen_ai.prompt.name`, `meridian.prompt.version` and `meridian.prompt.hash`. It gets a callable that returns the active prompts, so MERIDIAN-260 can give it the stored versions. A text under test in a replay never shows here.
- Produces, on the dashboard: "Evolution score" (time series: the average score, one line for `current` and one for `new`), "Evolution score by document" (the same for each case), and "Prompts in use" (a table: name, version, hash). An empty range shows the usual "no data", not 0.

No standard name exists for these two metrics (OpenTelemetry GenAI has attributes for the evaluation and the prompt name, but no metric), so the names are Meridian's and the attributes are the standard ones where they exist.

- [ ] **Step 1: Write the failing tests:** `test_each_scored_replay_is_one_measurement`; `test_a_replay_with_no_score_is_not_measured`; `test_the_start_text_is_current_in_each_step`; `test_each_active_prompt_is_one_series`; `test_a_text_under_test_is_not_in_use`; `test_no_sdk_no_metric`; the queries of the three panels name metrics and labels that the code makes.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the unit, architecture and CLI tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: Grafana shows the evolution score and the prompts in use (MERIDIAN-259)`.

### Task 8: The button "Evolve", the page "Prompts" and the settings

**Files:**
- Create: `apps/meridian-api/src/meridian/adapters/api/prompts.py`, `apps/meridian-web/src/app/Evolve.tsx`, `apps/meridian-web/src/app/prompts/page.tsx`, `apps/meridian-web/src/lib/promptsApi.ts`, `docs/components/prompt-improvement.md`
- Modify: the API schemas and app, the generated client, `Nav.tsx`, `pagePattern.ts`; for the setting: `cli/config.py`, `cli/settings.py`, `api/settings.py`, `settings/page.tsx`; `docs/ARCHITECTURE.md`, `docs/RUNBOOK.md`, `docs/components/prompt-versions.md`, `CHANGELOG.md`
- Test: `apps/meridian-api/tests/test_prompts.py`, the config and settings tests of the CLI, `promptsApi` and `settings` tests of the web

**Interfaces:**
- Consumes: `Improvements` of Task 7.
- Produces: `GET /prompts/review/readiness` (`Readiness`, a cheap query, because each page asks for it); `GET /prompts/review` (the counts of the active version, the settings, the improvements, newest first, each with its report and the changed text); `POST /prompts/review/improvements` (201; 409 while one runs or when not ready, with the reason); `POST /prompts/review/improvements/{id}/stop` (204; 404 unknown; 409 not running).
- Produces: `SwitchesBody.improve_after: int` (1 to 1000) and `improve_rounds: int` (1 to 50), and the section "Prompt improvement" on the Settings page with "Start after" and "Rounds". MERIDIAN-260 adds "Start" (manual / automatic).

The button: `Evolve.tsx` in `Nav`, with the states and words of the table in "1. Start" of the design (the state "An offer waits" comes with MERIDIAN-260), in the tokens of `DESIGN.md`. An "off" button is `aria-disabled`, with the words beside it as its description. The panel closes with Escape and gives the focus back. `Evolve` reads the readiness when the page changes, when the window gets the focus, and each 10 s while one runs. When the read fails, the header shows no button and no error.

The page has no entry in the main navigation; the words beside the button open it. It shows the counts; while one runs, its step, the texts tried with their scores, and "Stop"; after it, the outcome in one sentence, the numbers of both texts, the changed text as a difference, and the reason. It polls while one runs, as the page of a work order does. In part 1 it says that a better text cannot be used yet.

- [ ] **Step 1: Write the failing tests:** the four routes with each status code above; `improve_rounds` 0, 51 and "many", and `improve_after` 0 and 1001, are refused with the key in the message; no key in the file gives 12 and 10; the words and the state of the button for each row of the table; a saved value is used by the next improvement and not by the one that runs; the page texts for running, no gain, smaller gain, clearly better, failed and stopped.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The page goes through the skill impeccable.
- [ ] **Step 4: Run** the API, CLI and web tests, then look at screenshots of the header in each state, wide and at 390 px, with the panel open, of the page in each of the states above, and of the Settings page. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the button Evolve and the page Prompts (MERIDIAN-259)`.

### Task 9: More check documents, and the first real improvement (the controller, with a real model)

One small PRD is a weak check. So Meridian writes two more check documents from the Shift Swap brief of `evals/draft_eval.py`: a PRD and its FRD. They have no list of defects; they count for bad findings, the score and the number of findings.

- [ ] **Step 1:** Make the two documents one time with the draft and the detail runs, take the first full text of each, and add them as `shift-swap-prd.json` and `shift-swap-frd.json` (`use: "check"`). Read both before the commit. Commit `test: two more check documents (MERIDIAN-259)`.
- [ ] **Step 2:** Measure the current prompt: `evals/improve_eval.py`, a developer check as the other evals, replays and scores each case 5 times on a `_test` database, Sonnet 5.6 as reviewer and Opus 5.6 as judge. Record: the time and the cost of one replay, the bad findings for each case, and how much the score changes between runs. Fewer than 4 bad findings in one run over the check documents: tell the owner before Step 3 that the check is weak.
- [ ] **Step 3:** After the final review and the gate: start Meridian on the `_test` database of the real run of MERIDIAN-256 (5 judged reviews), set "Start after" to 5, and press "Evolve" one time, with 12 rounds.
- [ ] **Step 4:** Read the new text and at least five of its reviews in full. Bring the owner the page, the verdict, the numbers, the changed text, and what I think is wrong with it. The new text goes into no file of the repository.
