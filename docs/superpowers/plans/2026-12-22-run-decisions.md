# What a run reads (MERIDIAN-222) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each document run and the coding run get the promoted decisions of their modules and systems plus the not-pinned ones, all of them, selected in one component.

**Architecture:** A new component `RunDecisions` is the only place that answers "which decisions does this run read". It finds the module and system ids with `DocumentScopes` and reads with the existing `DecisionSweep.promoted_for`. The review, the research, the authoring prompts and the coding brief take their lines from it. `DecisionSweep.context()` goes.

**Tech Stack:** Python 3.13, binnacle-core 0.8.0 (no change), pytest with the `_test` Postgres. No web change, no migration, no document model change.

**Spec:** `docs/superpowers/specs/2026-12-22-run-decisions-design.md` (read it first; it wins over this plan).

## Global Constraints

- Componentized design: one responsibility for each class and file, encapsulated state. `RunDecisions` selects; the prompt functions only format; a runner only asks and adds the part.
- Layers adapters -> application -> domain; `uv run lint-imports` (from `packages/meridian-core`) stays clean; mypy strict stays clean.
- TDD: write the failing test first, run it red, then the code.
- The line of one decision in every prompt, exact: `- <decision_id>: <outcome> (context: <scenario>)`.
- Only promoted decisions in force (`long_term`, `current`). A discarded or replaced decision is in no list.
- "Not pinned" is Meridian's rule (`application/subjects.py` `is_subject`): no system and no module subject. Do not use Binnacle's `relevant(subject=…)`.
- The code review run does not change (MERIDIAN-223). No new scope kind, no audience property (MERIDIAN-239).
- A prompt body that changes gets `version` + 1, `updated: 2026-12-22` and the new `hash` (the test `tests/unit/test_prompts.py` prints it). A new prompt file starts at `version: 1`.
- Versions: core 0.19.0, API 0.11.1, CLI 0.9.12; web stays. One CHANGELOG entry under "Added".
- DB tests: `MERIDIAN_TEST_DSN="$(cat <given path>)" uv run pytest …` from `packages/meridian-core`; never print the DSN. Before the report, run `tests/unit`, `tests/integration` and the whole API suite (`apps/meridian-api`): a change of a prompt or of a shared fixture breaks tests far from the edit.
- Run no command that deletes. Read nothing under `~/.config`.

## Review Focus

1. A low-level TDD whose module is in two systems: the run gets the decisions of both systems (today only the parent TDD's system).
2. A PRD or FRD with no ratified TDD below it: the run gets the not-pinned decisions and no error.
3. A document with no scope (a TDD whose system and modules do not resolve): the run gets the not-pinned decisions, not an empty prompt part and not an exception.
4. No sweep configured (no Binnacle): each run starts as today; the authoring prompt and the brief have no decisions part.
5. More than 50 promoted decisions of one module: all are in the list (the old limit must not come back through a single-page read).

---

### Task 1: `RunDecisions`, and the review and the research read from it

**Files:**
- Create: `packages/meridian-core/src/meridian/application/decisions/for_run.py`
- Modify: `packages/meridian-core/src/meridian/application/decisions/scopes.py` (new method)
- Modify: `packages/meridian-core/src/meridian/application/systems/planned.py` (new method next to `system_names_of`)
- Modify: `packages/meridian-core/src/meridian/application/sweep.py` (remove `context`, add `provisional`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/review.py` (`_decisions_part`, `_DecisionsPart`), `research_run.py` (`_decision_lines`), `runner.py` (constructor wiring of the two), `prompts/review-decisions.md`
- Modify: `apps/meridian-api/src/meridian/adapters/api/app.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (build `RunDecisions` where `DocumentScopes` and `DecisionSweep` are built; pass it to the runner)
- Test: `packages/meridian-core/tests/integration/test_run_decisions.py` (new); update `test_sweep_binnacle.py::test_context`, `test_sweep_domains.py::test_context_reads_all_domains`, `test_review_decisions.py`, `test_prd_frd_decisions.py`, `test_research_runner.py`, `test_decisions_discard.py` (it uses `context()[0]`)

**Interfaces:**
- Produces:
  - `PlannedMixin.system_ids_of(module_ids: Sequence[UUID]) -> frozenset[UUID]`: the ids of the systems that list one of the modules (from `SystemStore.systems_of_modules`).
  - `DocumentScopes.of_component(tdd_id: UUID, component: str) -> DocumentScope | None`: the scope of one component of a ratified TDD (the existing `_scope(design, only=component)`).
  - `DecisionSweep.provisional() -> list[Decision]`: today's second half of `context()` (newest 50, `short_term`). `context()` is removed.
  - In `for_run.py`:
    ```python
    def decision_line(d: Decision) -> str: ...   # the exact line of Global Constraints, no "- " change

    class RunDecisions:
        def __init__(self, scopes: DocumentScopes, designs: AwaitingDesign,
                     systems: SystemsService, sweep: DecisionSweep) -> None: ...
        async def for_document(self, document_id: UUID) -> list[Decision]: ...
        async def for_work_order(self, tdd_id: UUID, component: str) -> list[Decision]: ...
    ```
    Both return `sweep.promoted_for(ids)`, newest first. `ids` = the scope's `ids()` plus `system_ids_of` its modules. `for_document`: the scope is `scopes.of(document_id)`; when that is None and `designs.design_of(document_id)` gives a TDD, the scope of that TDD; else no ids (so only the not-pinned decisions).
- Consumes: `DocumentScopes.of`, `AwaitingDesign.design_of`, `DecisionSweep.promoted_for` (all exist).

- [ ] **Step 1: Write the failing tests** in `test_run_decisions.py`, with the fixtures `world`, `scopes`, `systems`, `design`, `service` (import them as `test_decisions_discard.py` does). `world.long_term(outcome, (kind, id))` records a promoted decision. Tests, one behaviour each:
  - `test_a_low_level_tdd_gets_its_module_its_systems_and_the_not_pinned`: decisions on module Api, on module Store, on system Shop, on a second system that also lists Api, and one not pinned; `for_document(<low-level TDD of Api>)` returns Api, Shop, the second system and the not-pinned one, and not Store.
  - `test_a_tdd_gets_its_system_and_the_modules_of_its_components`.
  - `test_a_work_order_gets_the_module_of_its_component`: `for_work_order(world.design.tdd, <component of Api>)` equals the low-level result.
  - `test_a_prd_with_no_design_gets_only_the_not_pinned` and `test_a_prd_gets_the_scope_of_its_ratified_tdd`.
  - `test_more_than_fifty_decisions_of_a_module_are_all_read`: record 51 on Api; all 51 ids are in the result.
  - `test_a_discarded_decision_is_not_read`: use `Discarder(world.store).discard(...)`.
  - In `test_review_decisions.py`: the TDD review prompt has the line of a decision of its module and has no line of a decision of another module; the provisional list is unchanged.
- [ ] **Step 2: Run them; expect FAIL** (`ModuleNotFoundError: …decisions.for_run`).
- [ ] **Step 3: Implement** the interfaces above. In `review.py`, `_decisions_part` takes the document id (not the stream alone), reads `promoted` from `RunDecisions.for_document` and `provisional` from `sweep.provisional()`, and formats with `decision_line`. In `research_run.py`, `_decision_lines` reads `for_document(doc.id)` then `provisional()`. Both keep their text for "no Binnacle". In `review-decisions.md` replace the first sentence with: `Binnacle holds the decisions that apply to this document. Check the document against them.`
- [ ] **Step 4: Update the old tests** of `context()` to `provisional()` / `RunDecisions`; delete no test of behaviour that still exists.
- [ ] **Step 5: Run** the focused files, then `tests/unit`, `tests/integration`, the API suite, `uv run mypy src`, `uv run ruff check`, `uv run lint-imports`. Expected: all pass.
- [ ] **Step 6: Commit** `feat(decisions): a run reads the decisions of its modules and systems (MERIDIAN-222)`.

### Task 2: the authoring prompts and the coding brief get the list

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/prompts/decisions-apply.md`
- Modify: `prompts/__init__.py` (new function), `assistants/revise.py` (the `tail` of `first_prompt`), `assistants/verbs.py` (`run_prd_draft` `first_prompt`), `assistants/runner.py` (pass `RunDecisions` to the two)
- Modify: `packages/meridian-core/src/meridian/application/development/brief.py` (`brief_parts`), `development/coding.py` (`read_brief`), and the place that builds the coding run in `app.py` / `serve.py`
- Modify: `docs/components/research.md` (§10 line on "newest 50"), `high-level-tdd.md` ("reads the newest 50 of the domain"), `low-level-tdd.md` (§4), `domains.md` (line 52), `decisions-pages.md` (one new short section "What a run reads" that names `RunDecisions` and the table of the spec), `CHANGELOG.md`, the three version files, `uv.lock`
- Test: `tests/unit/test_prompts.py` (the new function), `tests/integration/test_run_decisions.py` (prompt of a revise run), the existing brief tests (find them with `grep -rn "brief_parts\|render_brief" tests`)

**Interfaces:**
- Consumes: `RunDecisions.for_document`, `RunDecisions.for_work_order`, `decision_line` (Task 1).
- Produces:
  - `decisions_apply_part(lines: str) -> str` in `prompts/__init__.py`, from `decisions-apply.md`. Body, exact:
    ```
    Decisions in force that apply to this work:
    $decisions

    The work must obey each decision. If it cannot obey one, say which decision and why; do not ignore it.
    ```
    An empty `lines` gives `$decisions` = `No promoted decision applies.`
  - `brief_parts(..., decisions: Sequence[str] = ())`: a part with the heading `Decisions in force` as the last part of the brief; its body is the three text blocks of `decisions_apply_part` without the first line (the lines, then the rule). No part when `decisions` is empty and no `RunDecisions` is configured; with a configured `RunDecisions` and no decision, the part says `No promoted decision applies.`

- [ ] **Step 1: Write the failing tests:**
  - unit: `decisions_apply_part("- a: b (context: c)")` contains the line and the rule sentence; `decisions_apply_part("")` contains `No promoted decision applies.`
  - integration: the first prompt of a revise run on the TDD (use the session fixture that `test_review_decisions.py` uses to read `session.prompts[0]`) contains the line of a decision of the TDD's system and `The work must obey each decision.`; the first prompt of a revise run on a plan (not a deciding type) does not contain `Decisions in force`.
  - integration: with no `RunDecisions` (None), the first prompt has no `Decisions in force`.
  - brief: `brief_parts(..., decisions=["- a: b (context: c)"])` gives the heading `Decisions in force` with the line; the default gives no such heading.
- [ ] **Step 2: Run them; expect FAIL.**
- [ ] **Step 3: Implement.** In `revise.py`, add the part to `tail` after `systems_part`, only when a `RunDecisions` is given and `is_deciding(doc_type)` (the rule that the review uses). In `run_prd_draft`, add it after `prd_draft_prompt(...)` under the same condition. In `coding.py` `read_brief`, call `for_work_order(run.tdd_id, run.component)` when a `RunDecisions` is given and pass the lines to `brief_parts`.
- [ ] **Step 4: Prompt hash:** run `uv run pytest tests/unit/test_prompts.py -q`; set the `hash` that it prints for each changed or new prompt file.
- [ ] **Step 5: Docs, CHANGELOG, versions** (Global Constraints), `uv lock`.
- [ ] **Step 6: Run** `tests/unit`, `tests/integration`, the API suite, the CLI suite, mypy, ruff, lint-imports. Expected: all pass.
- [ ] **Step 7: Commit** `feat(runs): the authoring prompts and the coding brief get the decisions in force (MERIDIAN-222)`.

---

## Addition (owner, 2026-12-22): Tasks 3 to 5

Spec: the section "Addition" at the end of the design. The Global Constraints above apply. The code review run still does not change. Versions stay (0.19.0 / 0.11.1 / 0.9.12); extend the CHANGELOG entry of MERIDIAN-222, plus one entry under "Fixed" for Task 3.

### Task 3: a conflict with a promoted decision holds Ratify

**Files:**
- Modify: `application/assistants/passes.py` (`_quote_rule`), `application/assistants/review.py` (`_Review`, `_decisions_part`, `_QuoteTask`), `prompts/review-decisions.md`, `prompts/review-system.md` (the paragraph on `quote_other`)
- Test: `tests/integration/test_review_quotes.py` or `test_review_decisions.py`, `test_rating_pass.py`

**Interfaces:**
- `_quote_rule(items, texts, far, rules, false_claims=(), decisions: Sequence[str] = ())`: a text of `decisions` can hold only the second quote of a `conflict`; the first quote must be in the document (or, for a `parent_item` item, in the document or an ancestor). A decision never holds both quotes and never holds the quote of another class.
- `_Review` keeps the texts of the promoted and of the provisional decisions that its prompt showed (outcome and scenario of each), set where the prompt part is built. The runner object keeps no state of a run.

- [ ] **Step 1: Failing tests**, through a real review run with a fake engine:
  - a blocking `conflict` with `quote` from the TDD and `quote_other` from a promoted decision's outcome is stored `blocking`, its note has no "(quote not found)", and the gate of the document has the reason "1 blocking item open";
  - the same with the two quotes in the other order;
  - a `conflict` with both quotes from a decision is stored `advisory`;
  - a `missing` finding whose `quote` is only in a decision is stored `advisory`;
  - a `conflict` that quotes a promoted decision is not given to the rating pass; one that quotes a provisional decision is.
- [ ] **Step 2: Run; expect FAIL** (stored `advisory`).
- [ ] **Step 3: Implement.** In `review-decisions.md` add: "In a finding of class `conflict` with a decision, `quote` is the exact words of the document and `quote_other` is the exact words of the decision." In `review-system.md`, "from this document or from the parent" becomes "from this document, from the parent, or from a decision that the prompt gives". Version and hash of both.
- [ ] **Step 4: Run** the suites of the Global Constraints. **Step 5: Commit** `fix(review): a conflict with a promoted decision holds Ratify (MERIDIAN-222)`.

### Task 4: planning reads the decisions

**Files:**
- Modify: `application/decisions/scopes.py` (`of_latest`), `application/assistants/decisions_part.py`, `revise.py`, `verbs.py`, `review.py` (`_DecisionsPart`), `system_review.py`, `runner.py` (wiring), `prompts/__init__.py` (`system_review_prompt`), `prompts/system-review.md`, `plan.md`, `plan-fix.md`, `plan-parent-items.md`, `integration-plan.md`; `docs/components/decisions-pages.md` §9 and `docs/components/plan.md`
- Test: `tests/integration/test_run_decisions.py`, `test_system_review_runner.py`

**Interfaces:**
- `DocumentScopes.of_latest(document_id)`: a plan has the scope of its low-level TDD, an integration plan the scope of its TDD (the parent's `of_latest`). `of` does not change.
- `decisions_in_force(decisions, document_id)`: the `doc_type` parameter and the `is_deciding` condition go. The review's `_DecisionsPart` loses the condition too. `is_deciding` stays for its other callers.
- The lines "What this review cannot check" (`NOT_CHECKED`) stay for a TDD and a low-level TDD only.
- `_SystemReviewRuns` gets `RunDecisions | None`; its prompt gets the promoted decisions of the TDD (`decision_line`), counted in the size rule. With no `RunDecisions` the prompt says that no decision store is configured.

- [ ] **Step 1: Failing tests:**
  - `for_document(<plan of C1>)` equals `for_document(<low-level TDD of C1>)` and has no decision of Store; `for_document(<integration plan>)` equals `for_document(<TDD>)`;
  - the first prompt of a plan run, of a plan-fix run and of a plan review has the line of a decision of the module and not the line of another module's decision (this replaces `test_the_part_is_left_out_for_a_type_that_does_not_decide`);
  - the first prompt of an integration plan run has the line of a decision of the system;
  - a plan review's prompt has no "What this review cannot check";
  - a plan review's `conflict` with `parent_item`, `quote` from the low-level TDD and `quote_other` from a promoted decision is stored `blocking` on the low-level TDD, and the plan's gate names it;
  - the prompt of the review of all plans has the line of a decision of the system; with no `RunDecisions` it starts and says so.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** The prompt texts: where `plan.md`, `plan-parent-items.md` and `integration-plan.md` define a fault of the design, add "an item that does not obey a decision in force"; in `plan-fix.md` rule 4 add the same case; in `system-review.md` add the fourth kind "**An item that does not obey a decision in force.**", rated `blocking`, whose `note` names the decision id, and a section "The decisions in force" with `$decisions`. Version and hash of each.
- [ ] **Step 4: Docs, suites, commit** `feat(runs): the planning runs read the decisions in force (MERIDIAN-222)`.

### Task 5: the coding run stops when it cannot obey a decision

**Files:**
- Create: `prompts/decisions-code.md` (the rule of the brief)
- Modify: `prompts/__init__.py`, `application/development/brief.py`, `prompts/code-system.md` ("Design gaps"), `docs/components/decisions-pages.md` §9
- Test: the unit brief tests, `tests/integration/test_development_service.py`, `test_development_pr_review.py`

**Interfaces:** the part "Decisions in force" of the brief ends with this rule, not with the sentence of the authoring prompts, and only when at least one decision applies:

```
The work must obey each decision. When you can do what the work order asks and obey each decision, do both and continue. When you cannot do both, do not choose: commit the finished work, then stop with the status `design_gap`. In the gap, give the id of the decision and why the work cannot obey it. When the part "Answers" has the owner's answer about a decision, follow the answer.
```

`code-system.md`, "Design gaps": add this case as a third point that stops the run. `decisions-apply.md` stays for the authoring prompts.

- [ ] **Step 1: Failing tests:** the brief with a decision has the rule outside the fence; the brief with `[]` has "No promoted decision applies." and no `design_gap` rule in that part; a coding run whose report is `design_gap` with a decision id in `gap` stops, and the item on the low-level TDD has that id; the prompt of the review brief (`prbrief.py`) and of the dispute reviewer (`prfix.py`) have no "Decisions in force".
- [ ] **Step 2: Run; expect FAIL** (the last two and the stop can pass at once: they pin behaviour that exists).
- [ ] **Step 3: Implement. Step 4: Suites, commit** `feat(development): a coding run stops when it cannot obey a decision (MERIDIAN-222)`.
