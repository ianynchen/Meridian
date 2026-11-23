# Review Quality — Slice 1: Eval Fixtures and Baseline — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure today's review and drafting on the real ratified FRD a7ec1152, so that slices 2 and 3 can show improvement in numbers.

**Architecture:** A fixture file holds the real PRD (ratified revision 15) and FRD (revision 37) as stored content. A loader puts them into a fresh `_test` schema with the PRD ratified. `review_eval.py` gets two FRD modes: `frd` (the FRD as ratified, plus one planted conflict) and `frd-clean` (all seven defects fixed). `draft_eval.py` gets an `frd` arm: extract and details from the real PRD, then a judge counts the AC problems. No product code changes.

**Tech Stack:** Python 3.13, `uv`, psycopg, Meridian `AuthoringService`/`DraftRunner`, Tradewind engine on the owner's Claude subscription.

**Spec:** `docs/components/review-quality.md` (§6 and §7 slice 1).

## Global Constraints

- Evals stay out of CI and out of the gate. `pytest` collects only `tests/`. The new integration test in Task 1 calls no model.
- Evals use only the `_test` database (`MERIDIAN_TEST_DSN`, checked by `dsn_guard.require_test_dsn`). Never the owner's DSN.
- Do not read `~/.config/meridian/meridian.toml` or `~/.config/tradewind/live-tests.env`.
- The fixture is already exported: `packages/meridian-core/evals/fixtures/prd-import.json`, keys `prd` and `frd`, each with `id, doc_type, title, prefix, brief_problem, brief_proposal, seq, content`. Do not re-export it.
- Match the style of `evals/review_eval.py` and `evals/draft_eval.py` (module docstring, `one_run`, `summary`, `main`, JSON report).
- Gate before commit, chained: `scripts/check.sh > /tmp/gate.log 2>&1 && git commit …` (never `;`, never a pipe).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. The clean variant must pass `check_document` with no findings, or the review sees a broken document and its noise count means nothing. Task 1 tests it.
2. The loader must rewrite the FRD's `parent-prd-link.prd` to the new PRD id; else the review reads no parent. Task 1 tests it.
3. A judge that skips a finding raises `KeyError` in `judge` today; the FRD mode must keep that behaviour (a skipped finding is an error, not a silent 0).
4. Patches must name items by id and fail loudly when an id is missing (the fixture could be re-exported later). Task 1 tests a missing id.
5. The `frd` draft arm must not leave a run running when one feature's details fail: record the error for that run and go on, as `main` does with `return_exceptions=True`.

---

### Task 1: Fixture loader and the two FRD variants

**Files:**
- Create: `packages/meridian-core/evals/frd_fixture.py`
- Create: `packages/meridian-core/tests/integration/test_eval_fixture.py`
- Uses (exists): `packages/meridian-core/evals/fixtures/prd-import.json`

**Interfaces:**
- Produces:
  - `FIXTURE: dict[str, Any]`, the parsed JSON.
  - `FRD_DEFECTS: dict[str, str]`, the seven defects below, keys `D1`…`D7`.
  - `frd_content(variant: Literal["frd", "frd-clean"]) -> dict[str, Any]`: a deep copy of `FIXTURE["frd"]["content"]` with the variant's patches applied.
  - `async def load_prd(service: AuthoringService, store: MeridianStore) -> UUID`: creates the PRD with the fixture's title, prefix and brief, stores `FIXTURE["prd"]["content"]` as revision 1, completes its review requests and ratifies revision 1.
  - `async def load_frd(service, store, prd_id: UUID, variant) -> UUID`: inserts the FRD as the PRD's child, revision 1 = `frd_content(variant)` with `parent-prd-link[0]["prd"] = str(prd_id)`.
- Store path (verified by a spike on 2026-11-23): `service._new_revision(uuid4(), doc_id, doc_type, None, StoredContent.model_validate(content), operator())`, then `store.save_revision(rev, None, [])` for the PRD and `store.insert_child(NewDocument(..., stream="requirements", parent_id=prd_id), rev)` for the FRD. `NewDocument` is in `meridian.application.ports`. Complete review requests as `tests/integration/test_frd.py::reviewed` does. Add the comment `# shortcut: an eval loads stored content through the service's private revision builder; add a public import seam if a product feature needs one.`

**The defects (exact text for `FRD_DEFECTS`):**
- `D1`: "No limit on the size or page count of the uploaded file: a very large PDF has no defined behaviour (AC-PRI-003.4 gives only a time per 30 pages)."
- `D2`: "The operator cannot cancel an import that is running, and nothing says what happens then."
- `D3`: "AC-PRI-008.2 restates the PRD goal metric of GOAL-PRI-002 (85% over at least 20 PRDs) as an acceptance criterion; it cannot be checked on one input."
- `D4`: "The 85% placement target is stated twice, in AC-PRI-008.2 and in NFR-PRI-000.2."
- `D5`: "NFR-PRI-000.3 needs a manual audit of at least 20 PRDs against their source files; it has no cheap or recorded measure."
- `D6`: "REQ-PRI-013 and AC-PRI-013.3 to AC-PRI-013.5 give the rule for choosing the nearest section, a design detail that belongs in the TDD."
- `D7`: "AC-PRI-018.1 says a Word (.docx) file is accepted, but REQ-PRI-018 refuses every file that is not Markdown or PDF."

**Patches.** A helper `_item(content, section, item_id) -> dict` returns the item and raises `KeyError(f"{section} {item_id}")` when it is missing. New items get `block_id=mint_block_id()` (from `meridian.domain.authoring.model`) and `authored_by="operator:eval"`.

- `frd` (the FRD as ratified; D1–D6 are real, D7 is planted): AC-PRI-018.1 `criterion` becomes `{"shape": "behavioural", "given": "the operator chose Import and has a Word (.docx) file", "when": "the operator uploads the file", "then": "Meridian accepts the file and starts the import"}`.
- `frd-clean` (all seven fixed; AC-PRI-018.1 unchanged):
  - D1: add `REQ-PRI-020` (feature `FEAT-PRI-01`): "Meridian refuses a file larger than 20 MB, or a PDF of more than 300 pages, at upload, before the import starts, and tells the operator the limit." Add `AC-PRI-020.1` behavioural: given "the operator chose Import and has a PDF of 301 pages", when "the operator uploads the file", then "Meridian refuses the file before the import starts, tells the operator the limit, and creates no PRD".
  - D2: add `REQ-PRI-021` (feature `FEAT-PRI-01`): "The operator can cancel a running import. Meridian then stops the run and keeps no partial PRD and no copy of the file." Add `AC-PRI-021.1` behavioural: given "an import is running", when "the operator cancels it", then "the run stops, no PRD exists, and Meridian keeps no copy of the file".
  - D3 and D4: delete AC-PRI-008.2. Set NFR-PRI-000.2 `target` to "At least 85% of the blocks of an imported draft stay in the section where the import placed them, measured as the share of blocks that the operator does not move to another section while reviewing the draft (GOAL-PRI-002)." Add `REQ-PRI-022` (feature `FEAT-PRI-02`): "Meridian records each block that the operator moves to another section while reviewing an imported draft." Add `AC-PRI-022.1` behavioural: given "an imported draft under review", when "the operator moves a block to another section", then "Meridian records the move with the block and both sections".
  - D5: set NFR-PRI-000.3 `target` to "On 100% of imports, every source paragraph and table row is quoted by a draft block or a review item; Meridian lists the ones that are not, on each import (GOAL-PRI-003)."
  - D6: set REQ-PRI-013 `statement` to "For each source passage that the agent places in no section, Meridian raises one advisory review item on the nearest section of the draft. The item quotes the passage." Delete AC-PRI-013.3, AC-PRI-013.4 and AC-PRI-013.5.

- [ ] **Step 1: Write the failing tests** in `test_eval_fixture.py`. Put `evals/` on `sys.path` as `evals/common.py` puts `tests/` there. Use the `meridian_store` fixture.
  - `test_the_prd_loads_ratified`: after `load_prd`, `await service.latest_ratified(prd_id) is True`.
  - `test_each_variant_loads_with_its_parent_link`: for `frd` and `frd-clean`, `load_frd` returns an id whose latest revision has `structured["parent-prd-link"][0]["prd"] == str(prd_id)`. Use a fresh PRD for each variant (one FRD per PRD, DEC-0021).
  - `test_each_variant_passes_the_document_checks`: `check_document(load_declaration(), StoredContent.model_validate(frd_content(v))) == []` for both variants (`check_document` is in `meridian.application.docmodel.checks`). Rewrite the parent link before the check if the check needs it.
  - `test_the_planted_conflict_is_only_in_frd`: AC-PRI-018.1 `then` contains "accepts" in `frd`, and not in `frd-clean`.
  - `test_the_clean_variant_drops_the_metric_ac_and_the_nearest_section_rule`: no AC-PRI-008.2, AC-PRI-013.3, .4 or .5 in `frd-clean`; REQ-PRI-020, 021 and 022 exist with one AC each.
  - `test_a_missing_item_id_fails_loudly`: `_item(content, "acceptance-criteria", "AC-PRI-999.9")` raises `KeyError`.
- [ ] **Step 2: Run them; expect import errors.** `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run pytest packages/meridian-core/tests/integration/test_eval_fixture.py -v`
- [ ] **Step 3: Implement `frd_fixture.py`** with the interfaces and patches above.
- [ ] **Step 4: Run the tests; expect PASS.** Same command. If `check_document` reports findings on a variant, fix the patch, not the test.
- [ ] **Step 5: Gate and commit**, with the spec and the fixture: `git add docs/components/review-quality.md docs/superpowers/plans/2026-11-23-review-quality-eval.md packages/meridian-core/evals/fixtures/prd-import.json packages/meridian-core/evals/frd_fixture.py packages/meridian-core/tests/integration/test_eval_fixture.py && scripts/check.sh > /tmp/gate.log 2>&1 && git commit -m "evals: FRD fixture from the ratified PRD-import FRD, with planted and clean variants"`

### Task 2: FRD modes of the review eval

**Files:**
- Modify: `packages/meridian-core/evals/review_eval.py` (`one_run`, `main`, `__main__`, the docstring)
- Modify: `packages/meridian-core/evals/README.md` (the E1 row)

**Interfaces:**
- Consumes: `load_prd`, `load_frd`, `FRD_DEFECTS` from Task 1; `judge`, `summary` as they are.
- Produces: usage `review_eval.py RUNS OUT.json [clean|frd|frd-clean]`. No argument and `clean` behave exactly as today.

- [ ] **Step 1: Add `async def one_frd_run(engine, variant) -> dict[str, Any]`.** It loads the PRD and the FRD variant into `fresh_store()`, runs one review (`runner.run_review(await service.start_run(frd_id, "review", latest.id))`, assert `succeeded`), takes the `finding` items, and judges them with `FRD_DEFECTS` for `frd` and `{}` for `frd-clean`. Round 1 only: return `{"round1": graded, "round2": []}`, so `summary` works unchanged.
- [ ] **Step 2: Route the mode** in `main` and `__main__`: the third argument is one of `clean`, `frd`, `frd-clean`, or absent. An unknown value exits with the usage line.
- [ ] **Step 3: Smoke-check without a model:** `uv run python -c "import sys; sys.path.insert(0,'packages/meridian-core/evals'); import review_eval"` imports with no error. Do not run the eval itself; the controller runs it in Task 4.
- [ ] **Step 4: README.** Add to the E1 row: "`frd` reviews the ratified PRD-import FRD (six real defects and one planted conflict); `frd-clean` reviews it with all seven fixed. Both are round 1 only."
- [ ] **Step 5: Gate and commit:** `git add packages/meridian-core/evals/review_eval.py packages/meridian-core/evals/README.md && scripts/check.sh > /tmp/gate.log 2>&1 && git commit -m "evals: review eval on the real FRD (frd, frd-clean)"`

### Task 3: FRD arm of the draft eval

**Files:**
- Modify: `packages/meridian-core/evals/draft_eval.py` (new arm, docstring)
- Modify: `packages/meridian-core/evals/README.md` (the E2 row)

**Interfaces:**
- Consumes: `load_prd` from Task 1; `DraftRunner.run_extract(run, operator)`, `DraftRunner.run_revise(run, note)`, `details_note(feature_id)` from `meridian.application.assistants.prompts`; `accept_all` from `tests/integration/test_frd.py`.
- Produces: usage `draft_eval.py frd RUNS OUT.json`. The other arms do not change.

- [ ] **Step 1: Add `async def one_frd_run(engine) -> dict[str, Any]`:**
  1. Load the PRD only (`load_prd`).
  2. Extract: `runner.run_extract(await service.start_run(prd_id, "extract", base.id), operator())`, where `base` is the PRD's latest revision; assert `succeeded`; the FRD is `(await service.children_of(prd_id))[0]`.
  3. `accept_all` on the FRD.
  4. For each feature id in the FRD's `features` section, in order: `run_revise(await service.start_run(frd_id, "detail", latest.id), details_note(feature_id))`, assert `succeeded`, then `accept_all`.
  5. Judge the final FRD text (`document_text`) together with the PRD's goals and NFRs (ids and text) with `FRD_JUDGE_SYSTEM` and `FRD_JUDGE_SCHEMA` below.
- [ ] **Step 2: Judge.** `FRD_JUDGE_SYSTEM` = "You grade the acceptance criteria and coverage of an FRD. You get the FRD and the goals and NFRs of its PRD. Be strict." `FRD_JUDGE_SCHEMA` properties, all required:
  - `metric_acs`: array of AC ids that restate a PRD goal metric or a PRD NFR target.
  - `slow_acs`: array of AC ids that one person cannot check on one input, or a small fixed set, within a few minutes.
  - `scenarios`: object with keys `size_limit`, `cancel`, `concurrent_imports`, each `{"enum": ["covered", "asked", "absent"]}`; `asked` means an Open Questions entry asks it.
  - `ac_count`: integer.
- [ ] **Step 3: Summary for the arm:** `{"ac_count", "metric_acs": len, "slow_acs": len, "scenarios"}`, or `{"error": …}` as `summary` does.
- [ ] **Step 4: Smoke-check the import** as in Task 2 Step 3. Do not run the eval.
- [ ] **Step 5: README.** Add the `frd` arm to the E2 row: "`frd` extracts the FRD of the ratified PRD-import PRD, drafts each feature's details and accepts every suggestion; a judge counts the ACs that restate a PRD metric, the ACs that are slow to check, and whether size limit, cancel and concurrent imports are covered, asked or absent."
- [ ] **Step 6: Gate and commit:** `git add packages/meridian-core/evals/draft_eval.py packages/meridian-core/evals/README.md && scripts/check.sh > /tmp/gate.log 2>&1 && git commit -m "evals: FRD arm of the draft eval"`

### Task 4: Baseline (controller, not a subagent)

Runs on the owner's subscription, by hand, from the worktree root.

- [ ] **Step 1:** `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run python packages/meridian-core/evals/review_eval.py 3 <scratch>/e1-frd.json frd`
- [ ] **Step 2:** the same with `frd-clean` → `<scratch>/e1-frd-clean.json`.
- [ ] **Step 3:** `… draft_eval.py frd 3 <scratch>/e2-frd.json`
- [ ] **Step 4:** Put the baseline in `evals/README.md` under a new heading "Baseline (2026-11-23, before review-quality slice 2)": for `frd`, the mean defects found of 7 and which ones; for `frd-clean`, the mean findings and noise; for the `frd` draft arm, the means of `metric_acs`, `slow_acs` and the scenario counts. Gate, commit, push, open the PR with these numbers in the body.
