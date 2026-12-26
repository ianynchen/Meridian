# Self-improving prompts, part 1 (MERIDIAN-259)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `meridian improve review` makes Meridian write, test and compare new texts of its own review prompt, and says if one is better.

**Architecture:** A new application package `improvement`. A replay runs the normal review on a copy of a saved document in a scratch schema, with the prompt texts under test. The appraiser scores it. GEPA drives the learning through one adapter; a final check compares the best texts with the current ones. The result goes to a folder; the database comes in part 2.

**Tech Stack:** Python 3.13, PostgreSQL, `gepa` 0.1.4, Tradewind.

**Spec:** `docs/superpowers/specs/2026-12-25-self-improving-prompts-design.md`

`C` = `packages/meridian-core/src/meridian`. `T` = `packages/meridian-core/tests`. `I` = `C/application/improvement`.

**What part 1 leaves out:** real documents (their fixed place in learning or check needs the database), approve and refuse, the page. The command never changes a prompt.

## Global Constraints

- The owner starts each improvement. Nothing starts one by itself.
- A replay changes nothing in the schema of the owner's documents, and always drops its own schema.
- Only an answer that fails the review's checks scores 0. Every other failure gives no score.
- The appraiser is not told which text it judges. No improvement changes a prompt of the appraiser.
- `gepa` is imported in `I/learner.py` only. It is in the extra `agents`, `gepa==0.1.4`.
- One responsibility for each class and file; state stays inside its class.
- The defaults, all options of the command: 60 reviews to learn, 5 repeats for the best 3, 10 runs in the final check, 4 replays at a time.
- Clearly better: at least one third fewer bad findings on the check documents. The other limits: 25% longer text, 25% more findings, one defect of 15, 5% in the permutation test.
- No prompt has a word of a control document (`T/unit/test_prompt_domains.py`).
- Only `_test` databases in tests. No real model in CI. Run no command that deletes. Read nothing under `~/.config`.

## Review Focus

1. A usage limit in the middle of the learning: the improvement ends as "failed" with that reason, and no text is called worse because of it (Tasks 2 and 5).
2. Ctrl-C during a replay: no scratch schema and no agent session stays (Tasks 2 and 7).
3. Two replays with different texts at the same time: each review gets its own text (Task 1).
4. A review with no findings: it has a score, and nothing divides by zero (Task 3).
5. No new text is better: the command says "no gain shown" and does not pay for a final check (Task 7).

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

Control cases: `import-prd` (variant `prd-import`, P1 to P4, learn), `import-frd` (variant `frd`, D2 to D7, with its ratified PRD, learn), `order-tracker` (D1 to D5, check). Task 8 adds the Shift Swap ones.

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
- Produces: `PromptLearner(judge, proposer, cases, reviews: int).learn(texts: Mapping[str, str]) -> list[Tried]`: each text that GEPA kept, the start text first. A `ReplayFailed` of the judge or of the proposer's engine comes out of `learn`.

GEPA 0.1.4 facts, tested: `optimize(seed_candidate, trainset, adapter=…, module_selector="all", reflection_minibatch_size=len(cases), max_metric_calls=reviews, stop_callbacks=[…], logger=…, skip_perfect_score=False)` needs no `reflection_lm` when the adapter has `propose_new_texts`; with 60 reviews and 2 cases it makes about 13 proposals. It is synchronous. It catches an exception of the proposer and goes on, and it reads the stop callbacks only between two iterations.

- [ ] **Step 1: Write the failing tests**, with stand-in functions, as in the spike:
  - `test_it_finds_the_better_text`: the judge gives 0.3 for each of three rules in the text; the last `Tried` has all three.
  - `test_a_usage_limit_stops_it`: the judge raises `ReplayFailed("usage limit")` in the third call; `learn` raises it; the judge is not called again.
  - `test_a_failed_proposal_is_only_a_lost_try`: `ProposalFailed` one time; the learning goes on.
  - `test_a_cancel_ends_the_thread`: cancel `learn` while the judge waits; the judge is cancelled, and no thread of the learner lives after 2 s.
  - `test_the_start_text_is_first`.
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

### Task 7: One improvement, started with a command

**Files:**
- Create: `I/improver.py`, `apps/meridian-cli/src/meridian/adapters/cli/improve.py`, `docs/components/prompt-improvement.md`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/__init__.py`, `docs/ARCHITECTURE.md`, `docs/RUNBOOK.md`, `docs/components/prompt-versions.md`, `CHANGELOG.md`
- Test: `T/unit/test_improver.py`, `apps/meridian-cli/tests/test_improve.py`

**Interfaces:**
- Consumes: all parts above.
- Produces: `Limits(learn=60, repeats=5, runs=10, at_once=4)`; `PromptImprover(replay, scorer, proposer, cases, limits, report: Path)` with `improve(texts) -> Verdict` and `measure(texts, runs: int) -> Runs`.
- Produces: `meridian improve review --out DIR [--config FILE] [--learn N] [--repeats N] [--runs N] [--at-once N] [--measure N]`. `--measure N` only reviews each case N times with the current text. Exit 0: it ended, with any outcome. Exit 2: it failed or could not start.

The steps of `improve`: learn; the best three of what it tried, with the start text always in the comparison, get `repeats` more replays on the learning cases; the best average goes on; when that is the start text, the outcome is "no-gain-shown" with no final check; else the final check on all cases, both texts, and `verdict`.
A replay that raises `ReplayFailed` is repeated one time in each step, then the improvement fails.
`report.json` is written after each step: the texts tried with their `why` and scores, all counts, the cost, the verdict or the error. `new/<part>.md` has the best text, and `changes.diff` the difference. DIR must be new or empty.

- [ ] **Step 1: Write the failing tests**, with stand-ins for replay and scorer: `test_the_whole_way_to_clearly_better`; `test_no_better_text_ends_with_no_final_check` (count the replays); `test_a_lucky_text_loses_in_the_repeats`; `test_one_failure_is_repeated_and_two_end_it`; `test_not_more_than_four_replays_at_a_time`; `test_the_report_of_a_failed_improvement_has_what_it_tried`. For the command: a folder with files is refused; the DSN is in no output; Ctrl-C drops the scratch schema and exits with 130; the command calls `drop_left` first.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The engine: as `_engine` in `serve.py`, one Tradewind engine, and a `RecordedEngine` on each scratch store. The command starts no telemetry.
- [ ] **Step 4: Run** the unit and CLI tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: meridian improve review (MERIDIAN-259)`.

### Task 8: More check documents, and the first real improvement (the controller, with a real model)

One small PRD is a weak check. So Meridian writes two more check documents from the Shift Swap brief of `evals/draft_eval.py`: a PRD and its FRD. They have no list of defects; they count for bad findings, the score and the number of findings.

- [ ] **Step 1:** Make the two documents one time with the draft and the detail runs, take the first full text of each, and add them as `shift-swap-prd.json` and `shift-swap-frd.json` (`use: "check"`). Read both before the commit. Commit `test: two more check documents (MERIDIAN-259)`.
- [ ] **Step 2:** `meridian improve review --measure 5` on a `_test` database, Sonnet 5.6 as reviewer and Opus 5.6 as judge. Record: the time and the cost of one replay, the bad findings for each case, and how much the score changes between runs. Fewer than 4 bad findings in one run over the check documents: tell the owner before Step 3 that the check is weak.
- [ ] **Step 3:** After the final review and the gate: `meridian improve review`, one time, with the defaults.
- [ ] **Step 4:** Read the new text and at least five of its reviews in full. Bring the owner the verdict, the numbers, the changed text, and what I think is wrong with it. The new text goes into no file of the repository.
