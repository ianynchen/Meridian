# Low-Level TDD Slice 3 (decide first, plannable) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `low-level-design` run becomes decide-first rounds; the low-level TDD gets
Integration Scenarios, NFR `verification`, its own review criteria, web search, and a
no-Defer rule for blocking items, so a planner can write the plan from it with no question.

**Architecture:** Declaration v15 (a new YAML file) carries the new section, fields, ids and
criteria; one new `Field` key `covers_from` gives coverage relative to the Design Summary's
`realizes`. The runner reuses the `design` round path (round schema, `submit_round`,
`_EMPTY_ROUND`) for `low-level-design`. The service refuses Defer of a blocking low-level
item; the API and page follow.

**Tech Stack:** Python 3.13, pydantic, psycopg, pytest; FastAPI; Next.js (meridian-web).

**Spec:** `docs/components/low-level-tdd.md`, section "Slice 3: decide first, plannable
(design, 2026-11-25)". Background: `docs/components/tdd-decide-first.md` §2.

## Global Constraints

- A merged declaration file is never edited: v15 is a new file `v15.yaml`, pinned in
  `test_declaration_freeze.py`; the loader takes the highest file.
- Every prompt text is in ASD-STE100 style, as the existing prompts; no word from
  `tests/unit/test_prompt_domains.py`'s guard list; every prompt `.md` keeps its frontmatter
  and its `hash:` matches the body (the `prompt-hashes` hook and gate test).
- A question is not yes or no: 2 or 3 options with pros and cons, stakes with the cost to
  reverse, a recommendation with its reason and what it gives up.
- Every open local choice ends as a question (rated `blocking`) or on the agent's-calls list;
  the rounds write no `pending` Design Decision.
- No unit tests, file lists or function bodies in a low-level TDD; Integration Scenarios
  only.
- Live model runs and evals stay out of CI and out of `scripts/check.sh`.
- Gate before each commit: `scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files`.

## Review Focus

1. An FR that the Design Summary does not realize must give no `ref-uncovered`; an AC whose
   `requirement` is a realized FR must; an empty `realizes` gives none (Task 1 tests).
2. A round that raises a question item and also changes Internal Structure is refused with
   the round-scope finding; a round with no question may change every section (Task 2).
3. "Draft the design" on a low-level TDD whose Design Summary has an item is refused; the
   existing test `test_it_runs_again_on_a_designed_document` changes to expect the refusal
   (Task 2).
4. Defer of an advisory item on a low-level TDD still works, and Defer of a blocking item on
   a `tdd` still works; only blocking on `low-level-tdd` is refused (Task 4).
5. A v15 low-level TDD fixture with a contract detail and no scenario saves (draft), and its
   gate shows `ref-uncovered`; ratifying needs the scenario (Task 1, fixture helpers).

---

### Task 1: Declaration v15 and coverage relative to `realizes`

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v15.yaml` (copy of v14 with the changes below)
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`Field.covers_from`)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (`check_against_parent`: the relative coverage)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/instructions.py` (one line for `covers_from`, beside the `covers` line)
- Modify: the version plumbing that Task 2 of slice 3c touched for v14 (grep `v14` / `14` in `packages/meridian-core/src` and tests: the freeze test, the current-version constant if any)
- Test: `packages/meridian-core/tests/unit/test_docmodel_model.py`, `tests/unit/test_docmodel_checks.py`, `tests/unit/test_declaration_freeze.py`
- Modify (fixtures): the low-level test helpers that build or ratify a low-level TDD (`tests/integration/test_low_level_state.py` `design` fixture, `test_low_level_start.py`, `test_low_level_design_runner.py`, `test_low_level_sources.py`, API tests that ratify one): add one scenario per contract detail and error item, and `verification` on NFR items, so they still ratify.

**Interfaces:**
- Produces: `Field.covers_from: str | None = None` — `"<section>.<field>"` of the same
  document type. Valid only on a ref whose targets are all dotted (another type); the model
  refuses it elsewhere, and refuses it with `covers: true`.
- Produces: in `check_against_parent`, for a field with `covers_from`: the **required** ids
  are (a) the ids that field `covers_from` names in this document (all items), and (b) the
  ids of each item of a target section that has a ref field naming an id of (a). Each
  required id that no item's field names gives `ref-uncovered` (section = this section,
  message `no {section}.{field} names {id}`). Example: `realizes: [REQ-ACME-01]` makes
  REQ-ACME-01 and AC-ACME-01.1, AC-ACME-01.2 (their `requirement` is REQ-ACME-01) required;
  REQ-ACME-02 is not.
- Produces (v15 `low-level-tdd`):
  - `contract-details`: `id_pattern: "CD-{prefix}-NN"`; `error-handling`: `id_pattern: "EH-{prefix}-NN"`; `nfr-conformance`: `id_pattern: "NC-{prefix}-NN"`.
  - `nfr-conformance` gets `{name: verification, type: text, required: true}` after `how`;
    guidance: "How this component meets each NFR that the TDD allocated to it: the mechanism with exact values, and the check that shows the target (the method, the load or data size, the threshold)."
  - New section after `error-handling`: `id: integration-scenarios`, title "Integration
    Scenarios", `part: structured`, `required: true`, `holds: list`, `id_pattern:
    "IS-{prefix}-NN"`, guidance: "The integration test scenarios of this component with its
    real neighbours: for each realized FR a positive and a negative scenario, and a boundary
    scenario where a limit exists; each contract detail, each error and each pass/fail NFR
    covered. Not unit tests." Fields in order:
    - `{name: name, type: text, required: true}`
    - `{name: kind, type: tag, values: [positive, negative, boundary], required: true}`
    - `{name: given, type: text, required: true}`
    - `{name: input, type: text, required: true}`
    - `{name: expected, type: text, required: true}`
    - `{name: requirements, type: ref, to: [frd.functional-requirements, frd.acceptance-criteria], many: true, required: false, covers_from: design-summary.realizes}`
    - `{name: contracts, type: ref, to: contract-details, many: true, required: false, covers: true}`
    - `{name: errors, type: ref, to: error-handling, many: true, required: false, covers: true}`
    - `{name: nfrs, type: ref, to: nfr-conformance, many: true, required: false}`
  - `review_criteria` for `low-level-tdd`, in this order, with the questions verbatim from
    the spec §4 table: `plannable`, `fits`, `failure`, `meets`.

- [ ] **Step 1: Write the failing tests**
  - `test_covers_from_is_only_for_a_dotted_ref` (model): a text field, a local ref and a
    `covers: true` ref with `covers_from` each raise `ValueError`.
  - `test_coverage_follows_realizes` (checks): content with `realizes: [REQ-ACME-01]`, parent
    FRD with REQ-ACME-01, REQ-ACME-02, AC-ACME-01.1 (requirement REQ-ACME-01) and AC-ACME-02.1;
    no scenario → findings `ref-uncovered` for exactly REQ-ACME-01 and AC-ACME-01.1; a scenario
    naming both → none; `realizes: []` → none.
  - `test_v15_low_level_shape` (freeze or model test): v15 `low-level-tdd` section ids in
    order end with `... error-handling, integration-scenarios, design-decisions, ...`;
    criteria ids `["plannable", "fits", "failure", "meets"]`; `nfr-conformance` has
    `verification` required.
  - Extend `test_declaration_freeze.py` with v15 as the other versions are pinned.
- [ ] **Step 2:** Run `uv run pytest -q packages/meridian-core/tests/unit -k "covers_from or coverage_follows or v15 or freeze"` — expect FAIL.
- [ ] **Step 3:** Implement `Field.covers_from`, the relative coverage, the instruction line ("`requirements` must name each FR that the Design Summary realizes and each AC of those FRs"; generated from the key, not hard-coded per section), and `v15.yaml`.
- [ ] **Step 4:** Update the low-level fixtures (Files above). Run the gate; expect PASS.
- [ ] **Step 5:** Commit `feat: declaration v15: Integration Scenarios and low-level criteria`.

### Task 2: The `low-level-design` run becomes rounds

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py`
- Test: `packages/meridian-core/tests/integration/test_low_level_design_runner.py`

**Interfaces:**
- Consumes: v15 (Task 1).
- Produces:
  - `_ONE_SUGGESTION` message becomes "A low-level-design round makes at most one suggestion";
    the check is `len(suggestions) > 1`.
  - `_VERB_SECTIONS["low-level-round"] = ("design-decisions",)` — the scope of a round that asks.
  - In `run_revise` (the `submit` closure): for `low-level-design`, when any item has
    `kind == "question"`, call `self._check_scope(run.document_id, "low-level-round",
    suggestions)`. The round path (`answered`, `replies`, `_EMPTY_ROUND`, `submit_round`)
    runs for `run.verb in ("design", "low-level-design")`.
  - The prompt verb: `"design"` for both `design` and `low-level-design` (so the round
    schema `rounds=True` is used); `web = self._open_web(run.verb)` for both.
  - `start_low_level_design` refusal adds: a Design Summary item → the same text as
    `_design_refusal` ("Design Summary has an item; the design is drafted").
  - The review's web: `doc.doc_type in ("tdd", "low-level-tdd")`.

- [ ] **Step 1: Write the failing tests** (in the file's existing fake-engine style):
  - `test_a_round_with_only_questions_is_valid`: output with 0 suggestions and two question
    items on Design Decisions → the run succeeds; two open blocking items.
  - `test_an_asking_round_that_writes_the_design_is_refused`: one question item plus a
    suggestion changing `internal-structure` → repair turn with code `low-level-round-scope`.
  - `test_an_empty_low_level_round_is_repaired`: 0 suggestions, 0 items, no answered, no
    replies → repair turn with code `empty-round`.
  - `test_a_round_that_asks_nothing_writes_every_section`: one suggestion filling Design
    Summary, Internal Structure, Integration Scenarios → succeeds.
  - Change `test_it_runs_again_on_a_designed_document` to
    `test_start_refuses_a_designed_document`: Design Summary has an item → `ValueError`
    matching "has an item; the design is drafted".
  - Change `test_zero_suggestions_get_a_repair_turn` (zero is now valid with an item) to the
    empty-round test above; keep `test_two_suggestions_get_a_repair_turn` with the new message.
  - `test_low_level_rounds_and_review_get_open_web` (unit, like the existing `_open_web`
    tests in `test_design_runner.py`): with lookups on, a `low-level-design` run and a review
    of a `low-level-tdd` get `WebScope("open", "")`.
- [ ] **Step 2:** Run `uv run pytest -q packages/meridian-core/tests/integration/test_low_level_design_runner.py` — expect FAIL.
- [ ] **Step 3:** Implement the Produces list.
- [ ] **Step 4:** Gate; expect PASS.
- [ ] **Step 5:** Commit `feat: low-level-design runs as decide-first rounds`.

### Task 3: The round note and the live test

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/low-level-design.md` (body, `version: 2`, `updated`, `hash`)
- Test: `packages/meridian-core/tests/unit/test_prompts.py` (or `test_prompts_decide_first.py`, where the `design.md` round rules are tested)
- Modify: `packages/meridian-core/tests/live/test_low_level_design_live.py` and `docs/LIVE-TESTING.md` row A10

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: the note text. It must say, in STE, with an example from another domain than
  the PRD-import fixture:
  1. One run is one round; the `design.md` round steps (close, read replies, look up facts
     in the sources, the TDD and the web, ask the frontier, keep calls).
  2. The TDD's Design Decisions, contracts and chosen option are given; never ask them again.
  3. What a round walks: the component's COMP item, its contracts (`parties`), its delta
     entries, the TDD Design Decisions that bind it, each Cross-cutting Concerns area whose
     `components` names it, the extension seams of its `extensibility` entry, and the NFRs
     the TDD allocates to it.
  4. Every open local choice is a question (blocking, the question rules) or a call; a call
     has one clear answer and changes no FR, AC or NFR outcome. No `pending` decision.
  5. A round that asks changes only Design Decisions and Open Questions.
  6. When nothing is left to ask, raise the agent's-calls list; the round after the owner
     keeps it writes the whole design in one suggestion: every section except the Parent TDD
     link, the cites as today, Integration Scenarios as the declaration says, `verification`
     on each NFR entry.
  7. Keep today's rules: the delta entries with `parent_entry`, Contracts (detail) per
     contract, read the code of an `op: change` component.
- [ ] **Step 1:** Write failing prompt tests: the note names "agent's calls", "Integration
  Scenarios", "verification", "Design Decisions and Open Questions", and has no `pending`
  instruction ("with the state `pending`" is gone).
- [ ] **Step 2:** Run them — expect FAIL. **Step 3:** Rewrite the note; update `hash:`.
- [ ] **Step 4:** Update the live test (opt-in only): run rounds until Design Summary has
  an item or 4 rounds pass; between rounds, reply to each question with its recommended
  option and keep the calls list (`service` acts as the operator); assert the final document
  has Integration Scenarios and no `pending` Design Decision. Update LIVE-TESTING A10.
- [ ] **Step 5:** Gate; commit `feat: the low-level round note`.

### Task 4: No Defer for a blocking low-level item

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`defer_item`)
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`ItemOut.can_defer: bool`), `apps/meridian-api/src/meridian/adapters/api/documents.py` (the `ItemOut(` builder, ~line 129)
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx` (hide Defer when `!item.can_defer`), `apps/meridian-web/openapi.json` and `src/lib/generated/api.d.ts` (regenerate: `uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json`, then `pnpm --filter meridian-web gen:api`)
- Test: a service integration test (beside the existing defer tests; grep `defer_item`), `apps/meridian-api/tests/test_documents.py`, and the page's vitest file if it tests item actions

**Interfaces:**
- Produces: `def can_defer(doc_type: str, severity: str | None) -> bool` in the service
  module: False only for `doc_type == "low-level-tdd"` and `severity == "blocking"`.
  `defer_item` raises `ValueError("A blocking item of a low-level TDD is answered or rejected, not deferred")` when it is False. `ItemOut.can_defer` uses it.

- [ ] **Step 1:** Failing tests: blocking low-level → `ValueError` (message above), state
  unchanged; advisory low-level → deferred; blocking `tdd` → deferred; API: the item read
  gives `can_defer` false/true for those cases and `POST /items/{id}/defer` gives 400.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Regenerate the client; gate — PASS.
- [ ] **Step 5:** Commit `feat: a blocking low-level item cannot be deferred`.

### Task 5: Docs

**Files:** `CHANGELOG.md` (Unreleased, Added), `docs/components/low-level-tdd.md` (a "Built in
slice 3" section with the rulings made while building), `docs/RUNBOOK.md` (the low-level
flow: rounds, the calls list, the design round, no Defer for blocking items).

- [ ] **Step 1:** Update them. **Step 2:** Gate; commit `docs: low-level TDD slice 3`.

### Task 6: Trial drive, by hand (controller; not CI; cap 10 model runs)

- [ ] **Step 1:** On the trial instance (`~/.config/meridian/meridian-trial.toml`, its own DB,
  scratch and transcript deletion), rebuild drive 2's TDD from
  `~/meridian-backups/trial-docs-2026-11-25.json` under v15 (keep the v15 skeleton headers),
  run design-details (1 run), accept, review (1 run), settle the TDD items by reject with a
  reason, ratify.
- [ ] **Step 2:** Start the low-level TDD of ImportRunner; press "Draft the design" for each
  round; the controller answers as the owner (the drive-2 intent). Stop at the cap.
- [ ] **Step 3:** One review of the low-level TDD.
- [ ] **Step 4:** Planner check (one model run, inside the cap): a fresh agent reads only the
  low-level TDD and lists the questions it would need before writing a plan.
- [ ] **Step 5:** Record in `packages/meridian-core/evals/README.md`: rounds, questions,
  calls, scenarios by kind, uncovered items, review findings by criterion, owner answers,
  agent runs, the planner's questions (target 0), and `usage["prompts"]`. Commit.
