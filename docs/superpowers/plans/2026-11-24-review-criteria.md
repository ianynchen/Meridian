# Review Fitness — Slice 3b: Review Criteria (declaration v11) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The PRD, FRD and TDD reviews judge fitness against declared criteria, take the owner's input as given, and use the classes `weak`, `redundant` and `out-of-lane`; a PRD eval fixture measures it.

**Architecture:** Declaration v11 adds two data lists: `quality_areas` (top level) and `review_criteria` (on each document type). `instructions.py` gains one generator, `review_criteria_part`, which the review verb appends to its system prompt, as `format_instructions` is appended today. `review-system.md` gets the given-input rule, the finding rules and one line per class. The evals get a PRD fixture and a judge count for findings that question given input.

**Tech Stack:** Python 3.13, pydantic (declaration model), YAML, pytest, the evals.

**Spec:** `docs/components/review-fitness.md` §1, §3, §5, §6 step 2, §7; `docs/components/review-quality.md` §3 (the AC guidance and the FRD lane line).

## Global Constraints

- v11 is a new file `v11.yaml`, a copy of `v10.yaml` with only the changes in Task 1. `v10.yaml` never changes (`test_declaration_freeze.py`); v11 is pinned when it merges.
- New model fields default to `()` or `False`, so v1 to v10 still load (`extra="forbid"`).
- No TDD Cross-cutting Concerns section and no `cross-cutting` criterion (slice 3c).
- Generated text names no document type and no section that the type does not declare (the rule of `instructions.py`).
- Prompt examples never come from PRD import (the eval fixture); use the shift-swap or order-tracker domains already in the prompts.
- `_test` DB only. Never read `~/.config/meridian/meridian.toml` or `~/.config/tradewind/live-tests.env`.
- Gate before commit, chained: `scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit …`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Known flaky test: `test_lookup_runner.py::test_a_second_lookup_while_one_runs_is_refused` (and the normalize timing test); rerun the gate once if only one of them fails, and say so.

## Review Focus

1. A stored item with an old class still loads and shows; only new findings are checked against the v11 list.
2. The criteria part for a type with no `areas: true` criterion lists no areas (the FRD, and the TDD until slice 3c).
3. The given-input rule must not stop the review from raising a conflict between two of the owner's statements, or a requirement that cannot be built as stated (spec, "The rule").
4. A v10 document saved again is written under v11 (existing behaviour); its next review uses the v11 criteria. No migration.
5. The PRD clean variant must pass `check_document`, or its noise count means nothing.

---

### Task 1: Declaration v11 and the model

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v11.yaml`
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py`, `application/docmodel/loader.py` (default version, if it is a constant)
- Modify: `tests/unit/test_declaration_freeze.py` (pin v11), `docs/components/document-model-declaration.md` (one paragraph on v11)
- Test: `packages/meridian-core/tests/unit/test_docmodel_v11.py` (new); update tests that assert the default is v10 (grep `version == 10`, `test_v10_is_the_default`, and the CLI/API tests that v10's commit `aa8d88e` touched).

**Interfaces:**
- Produces: `QualityArea(id: str, title: str, question: str, types: tuple[str, ...])`; `ReviewCriterion(id: str, question: str, areas: bool = False)`; `Declaration.quality_areas: tuple[QualityArea, ...] = ()`; `DocumentType.review_criteria: tuple[ReviewCriterion, ...] = ()`. Validation: area ids unique; each `types` entry is a declared type id; criterion ids unique within a type.

**The v11 changes (and nothing else):**
- `version: 11`.
- `item_kinds.finding`: "A problem in the document: in its text, or in how well it does its job (FR-2.2)."
- `finding_classes: [ambiguous, conflict, missing, weak, redundant, out-of-lane]`.
- FRD `acceptance-criteria` guidance: append " Each one checks a direct outcome of its requirement, and is checked on one input, or a small fixed set, in a few minutes."
- FRD `lane.does_not_belong`: add `{what: "rules for how the product computes a result (algorithms, ranking, matching)", goes_to: tdd}`.
- `quality_areas`: the 12 rows of spec §3, verbatim (`id`, `title` = the id in words, e.g. "Data integrity", `question`, `types`).
- `review_criteria` on `prd`, `frd`, `tdd`: the criteria of spec §1, verbatim, ids as in the spec, without TDD `cross-cutting`. PRD `quality-areas` has `areas: true`. `low-level-tdd`: none.

- [ ] **Step 1: Failing tests** in `test_docmodel_v11.py`:
  - `test_v11_is_the_default`.
  - `test_v11_differs_from_v10_only_by_the_listed_changes`: dump both, pop the listed keys (version, the finding kind meaning, classes, the FRD AC guidance, the FRD lane line, `quality_areas`, every `review_criteria`), assert equal (follow `test_docmodel_v10.py`).
  - `test_the_quality_areas`: 12 ids in spec order; `[a.id for a in areas if "prd" in a.types] == ["security", "privacy", "availability", "performance", "usability", "cost"]`.
  - `test_the_criteria_ids`: PRD `["goals-fit", "scope", "quality-areas", "roles", "assumptions"]`; FRD `["delivers", "paths", "testable", "lane"]`; TDD `["options", "meets", "simplest", "component-cut", "failure", "fits"]`; only PRD `quality-areas` has `areas`.
  - `test_older_versions_still_load`: `load_declaration(n)` for 1..10 has `quality_areas == ()` and no criteria.
  - `test_an_area_naming_an_unknown_type_is_refused`, `test_a_duplicate_criterion_id_is_refused` (with `parse_declaration` on a modified copy).
- [ ] **Step 2: Run; expect FAIL.** `uv run pytest packages/meridian-core/tests/unit/test_docmodel_v11.py -v`
- [ ] **Step 3: Implement** the model fields and `v11.yaml`.
- [ ] **Step 4: Run** the new tests and `uv run pytest packages/meridian-core/tests/unit -q`; fix the tests that pin the default version.
- [ ] **Step 5: Gate and commit** (with this plan file): `git add -A packages docs apps && scripts/check.sh … && uvx pre-commit … && git commit -m "feat: declaration v11 with quality areas, review criteria and fitness classes"`

### Task 2: The criteria in the review prompt

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/instructions.py` (new `review_criteria_part`), `application/assistants/runner.py` (`_verb`, review branch), `application/assistants/prompts/review-system.md`
- Test: `tests/unit/test_docmodel_instructions.py`, `tests/unit/test_prompts.py`

**Interfaces:**
- Consumes: Task 1's model.
- Produces: `review_criteria_part(declaration: Declaration, type_id: str) -> str`: "" when the type has no criteria; else, in this order:
  - "Review criteria:" then one line per criterion, "- {id}: {question}"; under a criterion with `areas`, one indented line per area whose `types` include the type: "  - {id}: {question}".
  - When the type has sections with `role: context`: "Given in this document (never questioned): " + their titles joined by ", " + ".".
- In `_verb`, the review branch's system prompt becomes `format_instructions(..., reviewing=True) + "\n" + review_criteria_part(...) + "\n" + REVIEW_SYSTEM` (skip the part and its newline when it is "").

**`review-system.md`:** replace the first paragraph of "## What you review" ("Read the whole document … Give each finding its class.") with exactly:

```
Read the whole document, also the blocks that have no item yet. Judge it against each
review criterion, and raise a finding where it does not meet one. Also raise a finding
for text that can be read in two ways, or for two statements in conflict. Give each
finding its class.

The owner's input is given: judge what is built on it, never the input itself. Given
input is the parent document, the sections named as given, the chosen option and the
decided design decisions, and each choice that the owner stated in an item thread. Do
not raise a finding against given input. Two cases are still findings, because only the
owner can settle them: two of the owner's statements conflict, or a requirement cannot
be built as stated. Example: "Is the problem real?" is never a finding. "G2 emails
customers, but the problem is that clerks cannot see late orders" is a finding.

For each finding on a criterion:

- Start its note with the criterion id in brackets, for example "[testable]".
- State the real scenario and how probable it is. When it is not probable, rate it
  advisory.
- Say what a better version looks like.

The classes:

- ambiguous: the text can be read in two ways.
- conflict: two statements disagree, or the document and its parent disagree.
- missing: something that the document needs is not there.
- weak: the content is there, but it does not do its job.
- redundant: a duplicate, or text that restates the parent.
- out-of-lane: the content belongs in another type of document.
```

Keep the paragraph "Do not raise again an item that is already settled. …" and every later section unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_the_prd_criteria_part` (`test_docmodel_instructions.py`): starts with "Review criteria:\n- goals-fit:"; contains "  - security:" and "  - cost:" and no "  - observability:"; ends with "Given in this document (never questioned): Business Problem, Current State, Product Description." (use the titles the v11 PRD declares).
  - `test_the_frd_criteria_part_lists_no_areas`: no line starts with "  - ".
  - `test_a_type_without_criteria_has_no_part`: `review_criteria_part(D, "low-level-tdd") == ""`.
  - `test_the_review_system_prompt_has_the_given_input_rule` (`test_prompts.py`): `REVIEW_SYSTEM` contains "judge what is built on it, never the input itself", "only the owner can settle them", "[testable]", and the six class lines.
  - An integration assertion: the review verb's system prompt for an FRD contains "Review criteria:" and "- testable:" (extend an existing review-runner test that inspects the system prompt; grep `test_review_runner.py` for `system_prompt`).
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the unit tests and `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run pytest packages/meridian-core/tests/integration/test_review_runner.py -q`.
- [ ] **Step 5: Gate and commit:** "feat(review): the review judges each document against its declared criteria, and takes the owner's input as given"

### Task 3: The PRD eval fixture and the given-input count

**Files:**
- Modify: `packages/meridian-core/evals/frd_fixture.py` (PRD variants), `evals/review_eval.py` (modes `prd-import`, `prd-import-clean`; judge field), `evals/README.md` (E1 row)
- Test: `packages/meridian-core/tests/integration/test_eval_fixture.py`

**Interfaces:**
- Produces: `PRD_DEFECTS: dict[str, str]` (P1–P4 below); `prd_content(variant: Literal["prd-import", "prd-import-clean"]) -> dict[str, Any]`; `load_prd(service, store, content: dict[str, Any] | None = None) -> UUID` (None keeps today's behaviour: the PRD as ratified).
- `review_eval.py`: mode `prd-import` reviews `prd_content("prd-import")` (judged with `PRD_DEFECTS`); `prd-import-clean` reviews the clean variant (judged with `{}`). Round 1 only, as the FRD modes.
- Judge: `JUDGE_SCHEMA` gets a required boolean `questions_given` per finding; `JUDGE_SYSTEM` gets the sentence "Set `questions_given` to true when the finding questions given input: a context section of a PRD (Business Problem, Current State, Product Description), or the parent document of an FRD." `summary` adds `"questions_given": <count>`.

**The PRD defects (exact text):**
- `P1`: "GOAL-PRI-005 (share an imported PRD with customers by email) does not follow from the Business Problem, which is re-entering existing PRDs."
- `P2`: "NFR-PRI-005 names a reviewer, but Personas has only Operator."
- `P3`: "GOAL-PRI-002's success metric needs a manual audit of at least 20 PRDs; it has no cheap measure."
- `P4`: "The product receives uploaded files and sends their text to a model provider, but no NFR, non-goal or reason covers security or privacy."

**Patches** (use `_item`/`_add` style; new items get `mint_block_id()` and `authored_by="operator:eval"`):
- `prd-import` (P3 and P4 are real): add goal `GOAL-PRI-005`: outcome "An operator can send an imported PRD to the customers it describes by email.", success_metric "100% of imported PRDs can be sent by email in one step."; add NFR `NFR-PRI-005`: statement "A reviewer sees each imported draft soon after the upload.", target "Within 1 hour of the upload for 100% of imports."
- `prd-import-clean` (no added goal or NFR):
  - GOAL-PRI-002 `success_metric`: "On a stored reference set of at least 20 real-world PRDs in varied formats, at least 85% of source statements are placed in the correct section. An automated eval imports each PRD and a model judges each placement; the owner spot-checks 5 placements of each run."
  - Add NFR `NFR-PRI-006`: statement "An uploaded file is untrusted input.", target "A file that cannot be parsed fails its import with a reason, and no content of a file is run as code, on 100% of imports."
  - Add NFR `NFR-PRI-007`: statement "The text of an uploaded file goes only to the configured model provider.", target "No copy of the file or its text is kept after the import ends, on 100% of imports."

- [ ] **Step 1: Failing tests** in `test_eval_fixture.py`: both PRD variants pass `check_document`; `prd-import` has GOAL-PRI-005 and NFR-PRI-005; `prd-import-clean` has neither, has NFR-PRI-006 and NFR-PRI-007, and its GOAL-PRI-002 metric contains "automated eval"; `PRD_DEFECTS` keys are P1–P4; `load_prd` with no content still ratifies the fixture PRD (existing test).
- [ ] **Step 2: Run; expect FAIL.** `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run pytest packages/meridian-core/tests/integration/test_eval_fixture.py -v`
- [ ] **Step 3: Implement.** Smoke-check `import review_eval`. Do not run the evals.
- [ ] **Step 4: README** E1 row: the `prd-import` and `prd-import-clean` modes, and the `questions_given` count.
- [ ] **Step 5: Gate and commit:** "evals: PRD fixture with fitness defects; the judge counts findings that question given input"

### Task 4: Evals before and after (controller)

- [ ] **Before:** a temporary worktree at `origin/main` with this branch's `evals/frd_fixture.py`, `evals/review_eval.py` copied in. Run E1 `frd`, `frd-clean`, `prd-import`, `prd-import-clean` (3 runs each). Run only after the subscription's session limit has reset; stop and record when it is hit.
- [ ] **After:** the same four on this branch, plus E2 `frd` (3 runs).
- [ ] Record "After review-fitness slice 3b" in the README: defects found (FRD of 6, PRD of 4), noise, `questions_given`, and the E2 counts. Gate, commit, push, PR.

---

## Added 2026-11-24 (owner): tune the review, then the draft prompts, one PR

**Review tuning (done by the controller, commit 8d2dfed):** owner levers "material findings only" and "one finding per cause", plus the final review's Minors (missing content when a type has no criteria; wrapped lines; a test for `[quality-areas: privacy]`).

### Task 5: The draft prompts read the same criteria

**Files:**
- Modify: `application/docmodel/instructions.py` (`review_criteria_part` gets `drafting: bool = False`), `application/assistants/runner.py` (the `_draft`, `_extract` and `revise` system prompts), `application/assistants/prompts/prd-draft-system.md`
- Modify: `evals/draft_eval.py` (PRD judge fitness counts), `evals/README.md` (E2 row)
- Test: `tests/unit/test_docmodel_instructions.py`, `tests/unit/test_prompts.py`, a runner test that inspects the system prompt

**Interfaces:**
- `review_criteria_part(declaration, type_id, *, drafting: bool = False) -> str`. With `drafting=True`: the first line is "Before you finish, check your work against these criteria:" (in place of "Review criteria:"), and there is no "Given in this document …" line. Everything else is the same.
- The PRD draft system prompt becomes `format_instructions(decl, "prd") + "\n" + review_criteria_part(decl, "prd", drafting=True) + "\n" + PRD_DRAFT_SYSTEM`. The extract system prompt does the same with "frd". The `revise` verb (all types) puts `review_criteria_part(decl, doc_type, drafting=True)` between its format instructions and `REVISE_SYSTEM`. Skip the part and its newline when it is "".

**Exact texts in `prd-draft-system.md`:**
- Replace "Each success metric
is a number or a yes/no test that a person can check." with: "Each success metric
is a number or a yes/no test that the product records in use, an automated test, or a
count. It is not a manual audit."
- Add a new section after "## How to draft":

```
## Carry the brief

Carry every point of the brief into the PRD, keeping its meaning. The problem goes into
Business Problem, and the proposal into Product Description. Change the wording only to
fit the section. Do not drop a point. When a point fits no section, raise a question
item about it.
```

**PRD judge fitness counts (`draft_eval.py`):** add three required arrays to `JUDGE_SCHEMA`, and their counts to `grade`'s result and `summary`'s keys:
- `feature_goals`: "Goal ids whose outcome is a feature or a task, not an outcome for users."
- `manual_metrics`: "Goal ids whose success metric needs a manual audit, or a person's judgement over many cases."
- `uncovered_areas`: "Of security, privacy, availability, performance, usability and cost: each area that the product clearly touches and that no NFR, non-goal, constraint or stated reason covers."
Add to `JUDGE_SYSTEM`: " Also list the goals that are features, the metrics that need a manual audit, and the quality areas with no cover, as the schema says."

- [ ] **Step 1: Failing tests:** the drafting part starts with "Before you finish, check your work against these criteria:" and has no "Given in this document"; the PRD draft verb's system prompt contains "- goals-fit:" and "  - security:"; the revise verb's system prompt for an FRD contains "- testable:"; `PRD_DRAFT_SYSTEM` contains "It is not a manual audit." and "Do not drop a point." and no longer contains "a person can check".
- [ ] **Step 2: Run; expect FAIL.** **Step 3: Implement.** **Step 4: Run; expect PASS**, plus `test_review_runner.py`, `test_extract_runner.py`, `test_revise_runner.py` (MERIDIAN_TEST_DSN as usual). Smoke-check `import draft_eval`; do not run the evals.
- [ ] **Step 5: Gate and commit:** "feat(prompts): the PRD draft, extract and revise steps check their work against the declared criteria; the draft carries the whole brief"

### Task 6 (controller): evals for the whole PR

- Review evals after the tuning: E1 `frd`, `frd-clean`, `prd-import`, `prd-import-clean` (3 runs each), compared with "before" (main) and "3b before tuning".
- Draft evals: E2 `draft-first` (PRD, Shift Swap brief) and E2 `frd`, on `main` with this branch's `draft_eval.py` copied in, and on this branch.
- One PR for all the prompt work, with the tables.

### Task 7: The drive-to-Ratify eval (owner request: speed to ratification)

**Files:**
- Create: `packages/meridian-core/evals/drive_eval.py`
- Modify: `packages/meridian-core/evals/README.md` (a new E3 row)
- Test: none that calls a model; a unit test of the pure helpers only (see Step 1).

**Goal:** measure how many rounds, owner answers and agent runs a document needs from draft to an open Ratify gate, and its final quality, on the real service path.

**Usage:** `drive_eval.py prd|frd RUNS OUT.json`. Runs go in parallel with `asyncio.gather(..., return_exceptions=True)` and `RUN_CAP_SECONDS` each, as the other evals do. Each run has its own `fresh_store()`.

**The loop (the owner's real path, no shortcut):**
1. Start:
   - `prd`: create a PRD with `draft_eval`'s `TITLE`, `PROBLEM`, `PROPOSAL`; run the draft (`runner.run_prd_draft(await service.start_run(doc.id, "draft", None))`) and save it as `draft_eval.one_run` does.
   - `frd`: `load_prd` (the ratified fixture PRD); extract; `accept_all`; details for each feature with `accept_all` after each, as `draft_eval.one_frd_run` does.
2. Round (at most `MAX_ROUNDS = 6`):
   a. If no review request is open, request one the way the web page does (find the service method; the review run needs an open request). Run the review: `runner.run_review(await service.start_run(doc_id, "review", latest.id))`.
   b. `gate = await service.gate(doc_id)`. If `gate.can_ratify`: ratify (`service.ratify(doc_id, revision_seq=gate.revision_seq, actor=operator())`), record, stop.
   c. Open items: every item whose state is `open`. The simulated owner gets the document text, the intent, and the numbered open items, and returns for each item one decision: `{"n": int, "action": "answer" | "reject", "text": str}`. `answer` text comes only from the intent ("No preference: keep your proposal." when the intent is silent); `reject` gives a reason when the item asks for something the intent rules out or is not a real problem.
   d. Apply: `reject` → `service.reject_item(id, text, operator())`. `answer` → `service.reply(id, text, operator())`, then `runner.run_revise(await runner.start_answer(id) …)` the way `start_answer` builds the run (call the run synchronously as the other evals do), then `accept_all`. A failed answer run is counted and skipped, not fatal.
3. After the loop: judge the final document (`prd`: `draft_eval`'s `grade` against `INTENT`, with the fitness counts; `frd`: `draft_eval`'s FRD judge).

**Intent:** `prd` uses `draft_eval.INTENT`. `frd` uses the ratified FRD text of the fixture (`frd_content("frd-clean")` rendered with `render_markdown`) plus the PRD: "The owner's decisions are the ones in this ratified FRD."

**Owner prompt:** reuse `draft_eval`'s owner system text style; add "Reject an item only when the intent rules it out or it is not a real problem; give the reason in one sentence." Schema: `{"decisions": [{"n", "action", "text"}]}`, all required; a missing `n` is an error (as `judge` does with `KeyError`).

**Measures (per run):** `ratified` (bool), `rounds`, `answers`, `rejects`, `answer_runs_failed`, `agent_runs` (count the document's runs in the store), `wall_seconds`, `final_reasons` (the gate reasons when not ratified), and the final judge counts. `summary` prints them; `main` writes the JSON report like the other evals.

- [ ] **Step 1:** Unit test for the pure helpers only (e.g. turning owner decisions into actions, refusing a missing `n`), in `tests/unit/test_drive_eval_helpers.py` with `evals/` on `sys.path`. No model, no DB.
- [ ] **Step 2:** Implement. Smoke-check `import drive_eval`. Do not run the eval.
- [ ] **Step 3:** README: E3 row (`drive_eval.py prd|frd RUNS OUT.json`: rounds, answers, rejects, agent runs and wall time to an open Ratify gate, capped at 6 rounds, plus the final quality judge).
- [ ] **Step 4:** Gate and commit: "evals: drive a PRD or FRD to Ratify with a simulated owner, and measure the cost"

### Task 8: Improvements from the trial drives (owner, 2026-11-24)

Rollback point: tag `review-criteria-before-improvements` (5e03982).

**Files:** `domain/authoring/changes.py` (or where the first draft's review items are built), `application/assistants/prompts/revise-answer.md`, `application/assistants/prompts/revise-system.md`, `application/docmodel/instructions.py`; tests in `tests/unit/test_text_refs.py`, `tests/unit/test_prompts.py`, `tests/unit/test_docmodel_instructions.py`.

**Fix 6 — labels in review-item notes (code).** In a first draft (`build_first_draft` → `_assign_ids`), each review item's note text gets the same `NEW-<n>` rewrite as the document text, with the same label map; a `NEW-<n>` left in a note, or an id-shaped token that names no item, is a `ref-unresolved` finding, as for document text. If a change list's review items reach a place where that change list's label map is known, do the same there; if not, leave it and say so in the report (record only). Tests: a first-draft item note "NEW-2 ships with NEW-1" stores the real ids; a note "see NEW-9" with no `NEW-9` raises `LabelsInvalid`.

**Fix 1 — the answer step checks its change (`revise-answer.md`).** Add after "Use the owner's words where you can.":
```
Before you suggest, check the change against the parent document (its non-goals,
constraints and NFRs) and against the rest of this document. Write the owner's answer so
that it does not conflict with them. When it cannot be written without a conflict, make
no change for that part, and raise one finding of class `conflict` that quotes both
texts.
```
and change "Raise no new items, except the question item for each entry that you add to Open Questions." to "Raise no new items, except the question item for each entry that you add to Open Questions, and the conflict finding above."

**Fix 2 — depth when the owner leaves it to the agent (`revise-system.md`, "When the owner leaves it to you").** Add a bullet after the "A choice:" bullet:
```
- A quality area (security, privacy and the others): write the shortest cover at this
  document's level: the need, a non-goal, or a line that says the design decides it.
  Do not write a mechanism, such as how accounts work, retention periods or timeouts,
  unless this document's lane holds it.
```

**Fix 3 — fewer, non-blocking area questions in a draft (`instructions.py`, drafting mode, the line under an `areas` criterion).** Replace "For an area that the input does not cover, raise a question item. Do not write a target, rule or assumption that the owner did not give." with:
```
Ask only about the areas that the input clearly touches. Ask them together in one
question item, rated advisory, that lists each area and its question; add no Open
Questions entry for them. Do not write a target, rule or assumption that the owner did
not give.
```
Update the tests that pin the old line.

Gate before commit, chained; one commit per fix is fine. Do not run the evals.
