# Low-level TDD, slice 2 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a low-level TDD, the operator clicks "Draft the design". One agent run reads the source code and the high-level TDD, and gives one suggestion that fills every section of the low-level TDD except the Parent TDD link. The operator accepts or rejects it.

**Architecture:**
- Decision 6: every run on a document in the `design` stream reads the sources (today: only a type with the section `current-architecture`). The source prompt text and the tool-limit finding stop assuming that section when the type does not have it.
- The new verb `low-level-design` is a revise run with a fixed note (`prompts/low-level-design.md`), the same pattern as the high-level `design` verb (`DraftRunner._start_verb` → `_start_revise` → `run_revise`). System sections are already refused by the schema and `changes.py`, so no section allow-list is needed.
- The API gets `POST /documents/{document_id}/low-level-design` and the flag `can_low_level_design`; the page gets a "Draft the design" button for it.

**Tech Stack:** as slice 1 (uv workspace, FastAPI, Next.js, Postgres + yoyo, Tradewind with Claude for the live test).

**Spec:** `docs/components/low-level-tdd.md` §3, owner decision 6, "Slices" item 2, "Left to the builder", "Built in slice 1". The facts about the code are in the survey (controller's scratchpad, `lltdd-slice2-survey.md`); each task repeats what it needs.

Branch `feat/lltdd-slice-2` from `main` (ebc46b2).

## Global Constraints

- **Sources (decision 6):** `DraftRunner._sources_for` gives the sources to every document whose `stream == "design"` (`tdd` and `low-level-tdd`), and to no other. The `DESCRIBE_SECTION` comment and the `_Sources`/`_sources_for`/`run_revise` docstrings say so.
- **Source prompt text:** for a type that has the section `current-architecture` (`tdd`), the prompt text is byte-for-byte what it is today. For a type without it, the prompt has no sentence about the Current Architecture section:
  - with sources: the tools paragraph, `$sources`, `$skipped`, and the tool-limit paragraph of `sources.md`, without its evidence paragraph;
  - without sources: the first paragraph of `no-sources.md` and `$skipped`, without "Do not add or change entries of the Current Architecture section …";
  - a review run: no `review-sources.md` text.
  Split the Current Architecture sentences into their own prompt files; prompts stay only in Markdown files.
- **Tool-limit finding:** for a type with `current-architecture`, `_TOOL_LIMIT_ITEM` is unchanged. For any other type: the same item, anchored on the type's first section with `role: gate` (the low-level TDD's `open-questions`), with the note, verbatim: `The tool limit was reached before the agent read all the files it asked for. Run it again, or add the missing parts by hand.`
- **The parent label** (`_parent_markdown`): index 0 unchanged; index 1 unchanged (`## The {TYPE}, the parent's parent`); index 2 and above: `## The {TYPE}, the parent's grandparent`. Example, a low-level TDD's prompt: the TDD, then `## The FRD, the parent's parent`, then `## The PRD, the parent's grandparent`.
- **The verb:** `low-level-design`; migration `0012-low-level-design.py` (`__depends__ = {"0011-low-level-tdd"}`), the verb CHECK recreated as `0010-decisions.py` does (rollback `NOT VALID`).
- **When it is offered:** `can_low_level_design(service-or-declaration, doc_type) -> bool` is true when the document's type designs one item of its parent (the type's system section has a ref into the parent — the per-item rule of slice 1, `AuthoringService.item_section`), the document has a revision, and no run is working. It can run again on a document that has content (design §3). `start_low_level_design(document_id)` refuses any other type with `ValueError("Only a document that designs one item of its parent can draft this design")`.
- **One suggestion:** the run's output must hold exactly one suggestion. Otherwise `ChecksFailed` with code `low-level-design-one` and message, verbatim: `A low-level-design run makes exactly one suggestion`. The agent gets a repair turn as for any check.
- **The note** `prompts/low-level-design.md` (STE, imperative, short lines, no `$`), rules it must state:
  1. Design the component that the Parent TDD link names (`component`). The parent document is the TDD.
  2. Make one suggestion. Do not change the Parent TDD link.
  3. Design Summary: one item; `realizes` names the REQs that the TDD's component item realizes; `follows` names each TDD Design Decisions item that binds this component, by its full id.
  4. Contracts (detail): one item for each TDD contract whose `parties` name this component; `contract` is the TDD contract's full id.
  5. Architecture Delta: one item for each TDD delta entry about this component, with `parent_entry` = that entry's full id, and `op`, `kind`, `subject`, `driven_by`, `verification` restated (they are required); add an entry without `parent_entry` for a change inside the component.
  6. Internal Structure, Data Model, Error Handling, NFR Conformance (the NFRs the TDD's NFR Conformance allocates to this component), Risks: fill them from the TDD and the code.
  7. A local choice that is not clear is a Design Decisions item with state `pending` and its alternatives; a fact that you do not have is an Open Questions item.
  8. When the component's `op` is `change`, read its code with the tools before you design it.
  9. When the document already has items, change them; do not add a second item for the same thing.
  It ends with one short example item (as `design.md` does).
- **Copy, verbatim:** button `Draft the design`; run status `low-level-design: ["drafting the design", "design draft"]`.
- **Rules that stay:** prompts only in Markdown files; live tests run only with `MERIDIAN_RUN_AGENT_LIVE=1`, by the owner, never in CI or by an agent; tests use a database whose name ends in `_test` and scratch schemas; the gate is `scripts/check.sh > log 2>&1 && git commit ...`, never piped or joined with `;`. Commit trailer exactly `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, whatever model you are.

## Rulings made while planning

- **"Offered" uses the per-item rule of slice 1**, not a type name and not "no choice section". A document that designs one item of its parent is what this verb is for. Cost if wrong: small.
- **The Current Architecture text is split, not rewritten.** The `tdd` prompts stay byte-identical, so the high-level slices' tests and behaviour do not move. Cost if wrong: none.
- **The tool-limit finding for other types goes on the gate section.** Every design type has one, and an advisory finding there is where the operator looks for open work. Cost if wrong: small.
- **"Exactly one suggestion" is a check for this verb only.** The other design verbs say it in their notes; changing them is out of scope. Cost if wrong: small.
- **The verb is not added to `_VERB_SECTIONS`.** Its scope is every agent section, which the schema already gives. Cost if wrong: none.
- **The live test uses haiku by default** (`MERIDIAN_LIVE_MODEL`, as the other live tests) and the 900 s cap of A6/A8. Cost if wrong: cost of one run.

## Review Focus

1. **A high-level TDD run after this change** (describe, options, design, review): its prompt and its tool-limit finding are exactly as before.
2. **A low-level TDD run that reaches the tool cap**: the run succeeds with the finding on Open Questions; it does not fail on `review-anchor-unresolved`.
3. **A low-level TDD with no configured source**: the prompt says the code cannot be read, and says nothing about Current Architecture.
4. **An agent output with two suggestions, or none**: a repair turn with the `low-level-design-one` finding; three bad turns fail the run, as for any check.
5. **"Draft the design" on a TDD, an FRD or a PRD** via the API: 400 with the refusal text; the page never shows the low-level button there.

---

### Task 1: The design stream reads the sources

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (`_sources_for`, `_TOOL_LIMIT_ITEM` use in `run_revise` and `run_review`, `_parent_markdown`, docstrings/comments), `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` (`sources_part` and the review sources part take whether the type has `current-architecture`), `prompts/sources.md`, `prompts/no-sources.md`, new prompt files for the split-out Current Architecture sentences
- Test: `packages/meridian-core/tests/integration/test_low_level_sources.py` (new; reuse the `sources(tmp_path)` fixture pattern of `tests/integration/test_describe_runner.py:59` and `ratified_tdd` of `tests/integration/test_low_level_start.py:27`), `tests/unit/test_prompts.py`

**Interfaces:**
- Produces: `_sources_for` by stream; `sources_part(..., current_architecture: bool)` (keep the existing keyword arguments); a helper `_tool_limit_item(doc_type: DocumentType) -> dict[str, object]` in the runner.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_low_level_revise_run_reads_the_sources`: with two sources, a revise run on a low-level TDD gets the three tools (`session.tools`), and its first prompt holds the sources part and no `Current Architecture`.
  - `test_a_low_level_review_run_reads_the_sources`: the same for a review run; no `review-sources.md` text.
  - `test_a_low_level_run_without_sources_names_no_current_architecture`: no sources configured → the prompt holds "you cannot read the code" and no `Current Architecture`.
  - `test_the_tool_limit_on_a_low_level_tdd_lands_on_open_questions`: a revise run whose fake session reports `tool_limit_reached` succeeds, and the stored finding is on `open-questions` with the verbatim note.
  - `test_the_tdd_prompts_are_unchanged`: `sources_part` and the no-sources and review parts for `tdd` equal the exact strings they give on `main` (paste the strings from `main` into the test).
  - `test_a_low_level_prompt_labels_the_prd_the_grandparent`: the low-level revise prompt holds `## The FRD, the parent's parent` and `## The PRD, the parent's grandparent`.
  - The existing `test_prd_and_frd_runs_get_no_tools` stays green.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_low_level_sources.py packages/meridian-core/tests/unit/test_prompts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** per Global Constraints ("Sources", "Source prompt text", "Tool-limit finding", "The parent label").
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core -q`. Expected: PASS.
- [ ] **Step 5: Commit** (`feat: every design-stream run reads the sources`).

### Task 2: The `low-level-design` verb, the API and the button

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0012-low-level-design.py`, `packages/meridian-core/src/meridian/application/assistants/prompts/low-level-design.md`, `packages/meridian-core/tests/integration/test_low_level_design_runner.py`, `apps/meridian-api/tests/test_low_level_design.py`
- Modify: `prompts/__init__.py` (`low_level_design_note()`), `runner.py` (`start_low_level_design`, its refusal, `can_low_level_design`, the one-suggestion check in `run_revise`), `apps/meridian-api/src/meridian/adapters/api/documents.py` (route, flag), `schemas.py` (`DocumentDetail.can_low_level_design: bool`), `apps/meridian-web/openapi.json` and `src/lib/generated/api.d.ts` (regenerate: `uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json`, then `pnpm --filter meridian-web gen:api`), `apps/meridian-web/src/app/documents/[id]/page.tsx` (the button, next to the high-level "Draft the design" ~l.559), `apps/meridian-web/src/lib/runStatus.ts` and its test, `apps/meridian-api/tests/test_documents.py` (`test_the_paths`)

**Interfaces:**
- Consumes: Task 1 (the run reads the sources); slice 1's `AuthoringService.item_section`, `start_child(..., item)`.
- Produces: `DraftRunner.start_low_level_design(document_id: UUID) -> RunRow`; `can_low_level_design(...) -> bool` (signature as the implementer needs, used by the API flag); route `POST /documents/{document_id}/low-level-design` → 202 `Started`; `low_level_design_note() -> str`.

- [ ] **Step 1: Write the failing tests:**
  - Core (`FakeEngine`, pattern `tests/integration/test_design_runner.py`): `test_the_note_is_fixed_text` (no `$`; it names `Parent TDD link`, `follows`, `parent_entry`, `pending`); `test_start_refuses_on_a_tdd` (the verbatim refusal); `test_a_run_fills_the_sections_in_one_suggestion` (fake output: one suggestion with a Design Summary item `follows: ["DD-ACME-01"]`, a `contract-details` item `contract: CON-ACME-01`, an `architecture-delta` item `parent_entry: DELTA-ACME-001` with the required fields → the run succeeds with one waiting suggestion; accepting it makes `unclaimed(tdd)` lose `CON-ACME-01` and `DELTA-ACME-001`); `test_two_suggestions_get_a_repair_turn` (first turn two suggestions, second turn one → succeeded; `session.prompts[1]` holds `A low-level-design run makes exactly one suggestion`); `test_zero_suggestions_get_a_repair_turn`; `test_a_change_to_the_parent_tdd_link_is_refused` (a change on `parent-tdd-link` fails schema/validation and gets a repair turn); `test_it_runs_again_on_a_designed_document`; `test_the_migration_accepts_the_verb` (pattern `test_design_runner.py` `test_the_migration_accepts_the_two_verbs`).
  - API (pattern `apps/meridian-api/tests/test_design.py:70-83`, low-level helper `test_low_level.py:16`): `test_the_route_starts_a_run` (202, `verb == "low-level-design"`, `can_low_level_design` False while running, True after); `test_the_route_on_a_tdd_is_400`; the TDD detail has `can_low_level_design is False`.
  - Web: `runStatus.test.ts` names the new verb.
- [ ] **Step 2: Run** the new core and API tests. Expected: FAIL.
- [ ] **Step 3: Implement** per Global Constraints ("The verb", "When it is offered", "One suggestion", "The note", "Copy"), then the route, flag, regenerated OpenAPI/TS, button and run status.
- [ ] **Step 4: Run** `scripts/check.sh > log 2>&1`. Expected: exit 0.
- [ ] **Step 5: Commit** (`feat: draft the design of a low-level TDD`).

### Task 3: The live test and the docs

**Files:**
- Create: `packages/meridian-core/tests/live/test_low_level_design_live.py`
- Modify: `docs/LIVE-TESTING.md` (row A10; the tick line; "now 0001–0010" → "now 0001–0012"; a B-part step is slice 3's, not here), `docs/RUNBOOK.md` (a "Low-level TDD (slice 2)" subsection: restart `meridian serve` for migration 0012; the button; the run reads the sources; the "Slice 1 has no agent run" sentence updated; the live-test list gets the new file), `CHANGELOG.md`, `docs/components/low-level-tdd.md` ("Built in slice 2": what was built, the planning rulings, issues found)

**Interfaces:**
- Consumes: Tasks 1–2.

- [ ] **Step 1: Write the live test** `test_a_low_level_design_run_designs_its_component` (guard and fixtures of `tests/live/conftest.py`; the source from `make_repo` in `tests/live/test_describe_live.py:55`; the ratified TDD built inline as `tests/live/test_decisions_live.py:61-85`, with component C1 `op: change` whose `existing` names `db.py`; `DraftRunner(..., sources={"shop": repo})`; `async with asyncio.timeout(900)`): the run is `succeeded` (assert with `done.reason`); after `accept_all`, the low-level TDD has a Design Summary item, at least one Internal Structure item, a `contract-details` item with `contract == "CON-ACME-01"`, and an `architecture-delta` item with `parent_entry == "DELTA-ACME-001"`; `parent-tdd-link.component` is unchanged.
- [ ] **Step 2: Verify the guard**: `uv run pytest packages/meridian-core/tests/live/test_low_level_design_live.py -q` without `MERIDIAN_RUN_AGENT_LIVE` → skipped. Do not run it live.
- [ ] **Step 3: Write the docs** in ASD-STE100 (row A10 in the form of A8/A9, with its 900 s cap).
- [ ] **Step 4: Run** `scripts/check.sh > log 2>&1`. Expected: exit 0.
- [ ] **Step 5: Commit** (`test: live test for the low-level design run, and the slice 2 docs`).
