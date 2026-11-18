# Low-level TDD, slice 1 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a ratified high-level TDD, the operator starts one low-level TDD for each component (a button on each COMP item) and writes it by hand. A low-level TDD goes draft only when a high-level item it cites changes (DEC-0022 ruling 2). The high-level TDD page lists the items that no low-level TDD takes.

**Architecture:**
- Declaration v10 adds the type `low-level-tdd` (parent `tdd`) and one new field key, `claims`, that marks the cite fields that take a parent item (the unclaimed list reads it, so the code names no section).
- A parent can have many children: `children_of` replaces `child_of` everywhere. A child type whose system section has a ref into the parent is started **per item**; the item id goes into the new `document.component` column, unique for each (`parent_id`, `component`).
- Every revision stores `item_hashes` (item id → normalized hash) and `cites` (the ids its dotted refs into the parent name), computed in Python at the one place a `NewRevision` is built. The `document_state` view uses them for `low-level-tdd`: the state stays derived and in one place.
- The API gives a document's children, the item section a child is started from, and the unclaimed items. The web page puts a "Start the low-level TDD" button on each COMP block.

**Tech Stack:** as the high-level TDD slices: uv workspace (meridian-core, meridian-api, meridian-cli), FastAPI, Next.js (Biome, Vitest, `pnpm gen:api`), Postgres with yoyo migrations.

**Spec:** `docs/components/low-level-tdd.md` §1, §2, §5, §6, "Interface changes", "Slices" item 1, owner decisions 1–13. `docs/decisions/DEC-0022-*.md`, `DEC-0016-*.md`. The facts about the code are in the survey (controller's scratchpad, `lltdd-slice1-survey.md`); each task below repeats what it needs.

Branch `feat/lltdd-slice-1` from `main` (3c4362b).

## Global Constraints

- **Declaration v10** is a full copy of `v9.yaml` with `version: 10`, the `tdd` lane line "one component's internals: structure, data model, error handling" changed to `goes_to: low-level-tdd`, one more forced rating, the new type below, and nothing else. v10 is the default (the highest file).
- **The type `low-level-tdd`** (copy exactly; guidance strings may be reworded in STE, the ids, fields and keys may not):

```yaml
  low-level-tdd:
    title: Low-Level Technical Design Document
    parent: tdd
    created_from: parent
    lane:
      belongs:
        - "one component's internals: modules, data model, error handling"
        - "the detail of the contracts this component provides or uses"
        - "the decisions that bind only this component"
      does_not_belong:
        - {what: "the component cut and the contracts between components", goes_to: tdd}
        - {what: "per-ticket steps and file hints", goes_to: work-order}
    sections:
      - id: parent-tdd-link
        title: Parent TDD link
        part: structured
        required: true
        populated_by: system
        guidance: "The TDD and the component this document designs. Filled in by Meridian."
        holds: record
        item:
          fields:
            - {name: tdd, type: text, required: true}
            - {name: component, type: ref, to: tdd.components, required: true, claims: true}
      - id: design-summary
        title: Design Summary
        part: structured
        required: true
        guidance: "What this component does in this design, the requirements it realizes, and the high-level decisions it follows."
        holds: record
        item:
          fields:
            - {name: summary, type: text, required: true}
            - {name: realizes, type: ref, to: frd.functional-requirements, many: true, required: false}
            - {name: follows, type: ref, to: tdd.design-decisions, many: true, required: false}
      - id: internal-structure
        title: Internal Structure
        part: structured
        required: false
        guidance: "The modules inside the component, what each does, and what each depends on."
        holds: list
        item:
          fields:
            - {name: module, type: text, required: true}
            - {name: responsibility, type: text, required: true}
            - {name: depends_on, type: text, required: false}
      - id: contract-details
        title: Contracts (detail)
        part: structured
        required: false
        guidance: "The detail of each contract this component provides or uses: fields, errors, versions."
        holds: list
        item:
          fields:
            - {name: contract, type: ref, to: tdd.contracts, required: true, claims: true}
            - {name: detail, type: text, required: true}
      - id: data-model
        title: Data Model
        part: structured
        required: false
        guidance: "The data the component owns: entities, their fields, constraints and state changes."
        holds: list
        item:
          fields:
            - {name: entity, type: text, required: true}
            - {name: fields, type: text, required: true}
            - {name: constraints, type: text, required: false}
            - {name: changes, type: text, required: false}
      - id: error-handling
        title: Error Handling
        part: structured
        required: false
        guidance: "How the component fails and recovers, and what it does when a dependency fails."
        holds: list
        item:
          fields:
            - {name: failure, type: text, required: true}
            - {name: handling, type: text, required: true}
      - id: design-decisions        # the v9 tdd section, with this guidance
        guidance: "Decisions that bind only this component. Give the question, the alternatives with why each was rejected, the choice and the rationale."
      - id: nfr-conformance
        title: NFR Conformance
        part: structured
        required: false
        guidance: "How this component meets each NFR that the TDD allocated to it."
        holds: list
        item:
          fields:
            - {name: nfr, type: ref, to: [prd.nfrs, frd.feature-nfrs], required: true}
            - {name: how, type: text, required: true}
      - risks                       # the v9 tdd section, as is
      - open-questions              # the v9 tdd section, as is
      - id: architecture-delta      # the v9 tdd section, with these changes:
        required: false             # a component can take no delta entry
        guidance: "Each change this component makes to the architecture. Take up a TDD entry with parent_entry; an entry without it is a change inside the component."
        # fields: parent_entry first: {name: parent_entry, type: ref, to: tdd.architecture-delta, required: false, claims: true}
        # then the v9 fields, except: {name: contract, type: ref, to: tdd.contracts, required: false, claims: true}
```
  No field of this type has `covers: true`.
- **The new forced rating:** `{kind: question, document_type: low-level-tdd, section: open-questions, field: class, equals: ARCH-DETERMINING, rating: blocking}`.
- **`claims`** (a new `Field` key, default `false`): only on a `ref` field whose every target is `<the type's parent>.<section>`; else the declaration does not load (`"'claims' needs every target in the parent"`).
- **Cites** of a revision: every value of every `ref` field whose every target is dotted into the type's parent (`claims` or not). For `low-level-tdd`: `component`, `follows`, `contract` (both sections) and `parent_entry`.
- **Item hash:** `sha256` of `json.dumps(item, sort_keys=True, separators=(",", ":"))` where `item` is the item's entry in `canonical_form(content, rules)` without `block_id` (and without `authored_by`, which `canonical_form` already drops), with `rules` the normalization of the revision's own `declaration_version`. `item_hashes` maps each item id to its hash; items with no `id` are left out.
- **The state of a `low-level-tdd`** (DEC-0022 ruling 2; DEC-0016 rules (b) and (c) do not apply): `ratified` when its latest ratification covers its latest revision, and for each cite id of that revision, the hash in the high-level revision that the ratification pins equals the hash in the high-level TDD's latest revision (a missing hash on either side is a change). Every other type keeps the 0006 rule unchanged.
- **Start, per item:** `start_child(parent_id, operator, item=None)`. A child type is **per-item** when its system section has a `ref` field into the parent; `item` is then required and must be an item id in the parent's latest revision, in that field's target section. Revision 1: `tdd` = the parent's id, `component` = `item`. Title = the item's `name` (first field) value. `document.component` = `item`. Every other child type: `item` must be `None`.
- **Copy, verbatim:**
  - Button: `Start the low-level TDD`
  - Unclaimed line: `Not taken by a low-level TDD: ` followed by the ids joined with `, `
  - Start refusals (`ValueError`): `"{item} is not an item of the {PARENT}'s {section title}"`; `"Start the {CHILD} needs an item of the {PARENT}'s {section title}"`; `"Only a child started from an item takes an item"`. `{PARENT}`/`{CHILD}` are `doc_type.upper()` as today.
- **Names:** migration `0011-low-level-tdd.py` (`__depends__ = {"0010-decisions"}`); index `document_one_per_component` on `document (parent_id, component) WHERE component IS NOT NULL`; columns `document.component text NULL`, `revision.item_hashes jsonb NOT NULL DEFAULT '{}'`, `revision.cites jsonb NOT NULL DEFAULT '[]'`; `_STREAMS["low-level-tdd"] = "design"`.
- **Rules that stay:** prompts only in Markdown files; tests use a database whose name ends in `_test` and scratch schemas (the existing fixtures); no new name of a type or section id as a string constant in `core/application/docmodel/*.py` (`test_docmodel_generators_are_generic`); the gate is `scripts/check.sh`, chained with `&&` before each commit (`scripts/check.sh > log 2>&1 && git commit ...`), never piped or joined with `;`. Commit trailer exactly `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, whatever model you are.

## Rulings made while planning

- **`ref-self` applies only to same-document refs.** A dotted ref points into another document, so it cannot point at its own item; today a low-level `DELTA-ACME-001` with `parent_entry: DELTA-ACME-001` is refused. Cost if wrong: none.
- **`claims` is a declaration key, not code.** It says which cites take a parent item (COMP, CON, DELTA) and which do not (`follows` → DD), as decision 11 needs. It replaces the design's "coverage over siblings". Cost if wrong: small (rename).
- **`child_of` is removed** from the store, the port, the service and the runner; every caller uses `children_of` (decision 8). The FRD and TDD one-child rules stay in their indexes and in "`children_of(...)` is not empty". Cost if wrong: none.
- **The view keys on `doc_type = 'low-level-tdd'`.** DEC-0022 ruling 2 is for this pair only. Cost if wrong: small.
- **At a high-level Ratify, `_check_child` runs only on a low-level TDD that went draft from ratified** (its latest ratification covers its latest revision, and its state is now `draft`). Every other child type keeps "every child". The design put this limit in slice 3; it is here because `children_of` would otherwise give every low-level TDD a review request at each high-level Ratify. Cost if wrong: small.
- **Decisions on a low-level TDD work from slice 1.** Design Decisions has `settle`, so the existing generic sweep runs at Ratify. Slice 3 adds its live test. Cost if wrong: none.
- **`realizes` is optional** in the low-level Design Summary: an infrastructure component can realize no REQ. Cost if wrong: none.
- **The service messages keep `doc_type.upper()`** ("The LOW-LEVEL-TDD has a run working"). Cost if wrong: copy only.

## Review Focus

1. **A high-level TDD ratified before migration 0011**: a low-level TDD started and ratified after the migration must show `ratified` (the backfill gives the old revisions their hashes).
2. **A cited item removed from the high-level TDD** (not only changed): the low-level TDD goes draft.
3. **A second component's Start while the first low-level TDD exists** works; a second Start of the same component refuses; an FRD still has only one TDD.
4. **A whitespace-only edit of a cited item** keeps the low-level TDD ratified; an edit of an item it does not cite keeps it ratified, also while the high-level TDD is draft.
5. **A per-item Start with a wrong item** (an id from another section, or no item): refused with the copy above, and no document is made.

---

### Task 1: Declaration v10 and the `claims` key

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v10.yaml`, `packages/meridian-core/tests/unit/test_docmodel_v10.py`
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`Field.claims`, its rule), `packages/meridian-core/src/meridian/application/docmodel/checks.py` (`ref-self` only when the ref is not dotted, ~l.565 and ~l.595), `tests/unit/test_declaration_freeze.py` (`PINS[10]`), `tests/unit/test_docmodel_v9.py` (`load_declaration(9)`, as `test_docmodel_v8.py:40` did), `tests/unit/test_docmodel_v4.py:11` (add 10), `docs/components/document-model-declaration.md` (l.27, l.239 "up to `v10.yaml`"; a v10 bullet after the v9 one)

**Interfaces:**
- Produces: `Field.claims: bool = False`; `load_declaration()` returns v10; `Declaration.document_type("low-level-tdd")`.

- [ ] **Step 1: Write the failing tests** in `test_docmodel_v10.py`:
  - `test_v10_is_the_default`: `load_declaration().version == 10`.
  - `test_v10_differs_from_v9_only_by_the_low_level_tdd`: the `model_dump()` of v10 equals v9's except `version`, the `tdd` lane `goes_to` change, the new forced rating and the new type (pattern: `test_docmodel_v9.py:44`).
  - `test_the_low_level_tdd_sections`: section ids in order `parent-tdd-link, design-summary, internal-structure, contract-details, data-model, error-handling, design-decisions, nfr-conformance, risks, open-questions, architecture-delta`; parent `tdd`; no field has `covers`; the `claims` fields are exactly `parent-tdd-link.component`, `contract-details.contract`, `architecture-delta.parent_entry`, `architecture-delta.contract`.
  - `test_claims_needs_the_parent`: a declaration copy where `claims: true` is on `nfr` (targets `prd.nfrs`) fails to load with `'claims' needs every target in the parent`.
  - `test_a_dotted_ref_may_equal_the_item_id`: a low-level content whose `architecture-delta` item `DELTA-ACME-001` has `parent_entry: DELTA-ACME-001` gives no `ref-self` finding from `check_document`.
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/unit/test_docmodel_v10.py -q`. Expected: FAIL (no v10).
- [ ] **Step 3: Implement** `v10.yaml` (Global Constraints), `Field.claims` with its rule in the model validator, and the `ref-self` change. Fix the three version tests and add `PINS[10]`.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core/tests/unit -q`. Expected: PASS. Then the full core suite, which loads the default declaration in 68 tests: `uv run pytest packages/meridian-core -q` PASS. API test `apps/meridian-api/tests/test_tdd_slice1.py:68` (`child_type is None`) now fails; Task 2 changes it — note it in the report, do not change it here.
- [ ] **Step 5: Commit** (`feat: declaration v10 with the low-level TDD type`).

### Task 2: Many children and Start per item

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0011-low-level-tdd.py` (this task: the `doc_type` CHECK, the `component` column, the index; Task 3 adds its revision steps to the same file), `packages/meridian-core/tests/integration/test_low_level_start.py`
- Modify: `application/ports.py` (`NewDocument.component: str | None = None`, `DocumentRow.component: str | None`, port `children_of` replaces `child_of`), `adapters/store/store.py` (`_DOCUMENT` adds `d.component`; `_insert_document` writes it; `children_of`; `insert_child` maps `document_one_per_component` to `ChildExists` too), `application/authoring/service.py` (`_STREAMS`, `_first_content`, `start_child`, `children_of`, `submit_extraction` l.714, `gate` l.1181, `ratify` l.1326 and l.1389 — every child), `application/assistants/runner.py:582`, every test that calls `child_of` (survey: `test_frd.py:152`, `test_extract_runner.py:46,66,96`, `test_store_extraction.py:89,125,129`, `test_tdd_start.py:40`, `tests/live/test_extract_live.py:60`)

**Interfaces:**
- Consumes: Task 1's v10.
- Produces:
  - `MeridianStore.children_of(parent_id: UUID) -> list[DocumentRow]` (order `created_at, id`); the port the same.
  - `AuthoringService.children_of(document_id: UUID) -> list[DocumentRow]`.
  - `AuthoringService.start_child(parent_id: UUID, operator: Actor, item: str | None = None) -> DocumentRow`.
  - `AuthoringService.item_section(child: DocumentType) -> Section | None`: the parent section a per-item child type is started from (the target of its system ref field), else `None`.
  - `_child_running(children: Sequence[DocumentRow]) -> str | None`: the first child with a run, same message.
  - Migration: `doc_type` CHECK `('prd','frd','tdd','low-level-tdd','work_order')` named `document_doc_type_check` (drop and add, as 0002); `ALTER TABLE document ADD COLUMN component text`; index `document_one_per_component`.

- [ ] **Step 1: Write the failing tests** in `test_low_level_start.py` (build the chain with `test_tdd_ratify.chain` + `complete_tdd`, then `add` a second component `COMP-ACME-02` (name "Store") and ratify):
  - `test_start_one_component`: `start_child(tdd, op, "COMP-ACME-01")` → `doc_type == "low-level-tdd"`, `component == "COMP-ACME-01"`, `title == "Api"`, `stream == "design"`; revision 1's `parent-tdd-link` item has `tdd == str(tdd_id)` and `component == "COMP-ACME-01"`; `check_document` on it gives no `ref-malformed`.
  - `test_start_two_components`: both start; `children_of(tdd)` has two rows, in start order.
  - `test_start_the_same_component_twice_refuses`: `ChildExists`.
  - `test_start_a_wrong_item_refuses`: `"CON-ACME-01"` → `ValueError("CON-ACME-01 is not an item of the TDD's New & Changed Components")`; `item=None` → `ValueError("Start the LOW-LEVEL-TDD needs an item of the TDD's New & Changed Components")`; `children_of(tdd) == []` after both.
  - `test_an_frd_child_takes_no_item`: `start_child(frd, op, "X")` → `ValueError("Only a child started from an item takes an item")`; a second TDD start on the FRD still raises `ChildExists`.
  - `test_start_on_a_draft_tdd_refuses`: after one more save of the TDD → the existing "needs the TDD's latest revision ratified" `ValueError`.
  - `test_the_gate_sees_a_run_on_any_child`: with two low-level TDDs and a run started on the second (insert a running `agent_run` row as `test_tdd_start.py` does), the high-level gate's first reason is `The LOW-LEVEL-TDD has a run working; wait for it to finish`.
  - `test_migration_0011_rolls_back_and_applies_again` (pattern `test_store_parent_state.py:104`).
- [ ] **Step 2: Run** `uv run pytest packages/meridian-core/tests/integration/test_low_level_start.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the migration, the store and port, then the service: `_first_content` writes `item` into a system field that is a ref into the parent and the parent's id into every other system field; `start_child` refuses per the Global Constraints, checks `ChildExists` for a non-per-item child with `children_of(...)` not empty, and for a per-item child lets the index refuse. Replace every `child_of` caller.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core -q` and `uv run pytest apps -q`. Expected: PASS except `apps/meridian-api/tests/test_tdd_slice1.py:68` and the API detail, which Task 4 changes (list them in the report).
- [ ] **Step 5: Commit** (`feat: many children, and Start a low-level TDD per component`).

### Task 3: Item hashes, cites and the state

**Files:**
- Modify: `domain/authoring/model.py` (`item_hashes`), `application/docmodel/` (a new function `cite_ids`; put it in the module that holds `parent_covers`-style helpers, or `checks.py`), `application/ports.py` (`NewRevision.item_hashes: Mapping[str, str]`, `NewRevision.cites: Sequence[str]`), `adapters/store/store.py` (`_write_revision` writes both), `application/authoring/service.py` (one private helper builds every `NewRevision` with both values, used at the five sites: save ~l.492, `accept_suggestion` ~l.570, `submit_extraction` ~l.765, `start_child` ~l.832, `add_item` ~l.943; `ratify`: the `_check_child` limit), migration `0011-low-level-tdd.py` (the revision columns, a Python backfill step, the view)
- Create: `packages/meridian-core/tests/unit/test_item_hashes.py`, `packages/meridian-core/tests/integration/test_low_level_state.py`

**Interfaces:**
- Consumes: Task 2's `start_child(..., item)` and `children_of`.
- Produces:
  - `item_hashes(stored: StoredContent, rules: Normalization) -> dict[str, str]` (domain).
  - `cite_ids(declaration: Declaration, doc_type: DocumentType, content: StoredContent) -> list[str]` (sorted, unique; `[]` for a type with no parent).
  - The `document_state` view with the low-level branch; the store reads `state` as today.

- [ ] **Step 1: Write the failing unit tests** in `test_item_hashes.py`:
  - `test_whitespace_keeps_the_hash`: an item `description: "a  b"` and the same with `"a b"` → same hash.
  - `test_block_id_is_not_hashed`: the same item with two block ids → same hash.
  - `test_a_text_change_changes_the_hash`.
  - `test_items_without_id_are_left_out`: a `risks` item (no id) is not in the map.
  - `test_cites_of_a_low_level_tdd`: content with `component: COMP-ACME-01`, `follows: [DD-ACME-01]`, a `contract-details` item `CON-ACME-01`, a delta item with `parent_entry: DELTA-ACME-001` and `contract: CON-ACME-01`, `realizes: [REQ-ACME-001]` → `["COMP-ACME-01", "CON-ACME-01", "DD-ACME-01", "DELTA-ACME-001"]` (no REQ: its target is the grandparent).
- [ ] **Step 2: Write the failing integration tests** in `test_low_level_state.py`. Setup: a ratified TDD with components C1 `COMP-ACME-01`, C2 `COMP-ACME-02`, C3 `COMP-ACME-03` and contract K1 `CON-ACME-01`; low-level TDDs for C1 and C2 cite K1 (a `contract-details` row), C3 does not; each low-level TDD is completed (Design Summary) and ratified.
  - `test_a_changed_contract_makes_only_its_citers_draft`: edit K1's `description` and save the TDD → C1, C2 `draft`; C3 `ratified`.
  - `test_ratify_again_keeps_the_others_ratified`: after that, ratify the TDD → C3 still `ratified` (DEC-0016 rule (b) does not apply).
  - `test_whitespace_edit_keeps_ratified`: change only spaces in K1 → all three `ratified`.
  - `test_removed_cited_item_makes_draft`: delete K1 → C1, C2 `draft`.
  - `test_uncited_change_while_parent_draft`: edit a risk of the TDD (not cited) → all `ratified`, while the TDD is `draft`.
  - `test_only_affected_children_get_parent_changed`: after `test_a_changed_contract...` and a TDD ratify, C1 and C2 each have one new open `parent_changed` review request; C3 none.
  - `test_an_frd_child_keeps_dec_0016`: a TDD (child of the FRD) goes `draft` at any FRD save (existing behaviour, one assertion).
  - `test_backfill_fills_old_revisions`: set `item_hashes = '{}'`, `cites = '[]'` on every revision of the scratch schema, run the 0011 backfill step, then each row equals what the save path stored before (Review Focus 1).
- [ ] **Step 3: Run** both test files. Expected: FAIL.
- [ ] **Step 4: Implement**:
  - `item_hashes` and `cite_ids` (Global Constraints), the `NewRevision` fields, the helper at the five sites, `_write_revision`.
  - Migration steps: `ALTER TABLE revision ADD COLUMN item_hashes jsonb NOT NULL DEFAULT '{}'`, `... cites jsonb NOT NULL DEFAULT '[]'`; a Python step `step(backfill, None)` that, with the sync psycopg connection yoyo passes, reads each revision with its document's `doc_type`, loads `load_declaration(declaration_version)` and writes both values with the same two functions (the only Python step in the migrations; say so in its docstring); then `CREATE OR REPLACE VIEW document_state` = the 0006 view plus the low-level branch (Global Constraints). The pinned high-level revision is `(SELECT revision_id FROM ratification WHERE id = lrat.parent_ratification_id)`. Rollback restores the 0006 view and drops the columns.
  - `ratify`: for a `low-level-tdd` child, call `_check_child` only when its latest ratification covers its latest revision and its state is `draft` after the new ratification.
- [ ] **Step 5: Run** `uv run pytest packages/meridian-core -q`. Expected: PASS.
- [ ] **Step 6: Commit** (`feat: a low-level TDD goes draft only when a cited item changes`).

### Task 4: The unclaimed list, the API, the web page and the docs

**Files:**
- Modify: `application/authoring/service.py` (`unclaimed`), `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`ChildOut`; `DocumentDetail`: `children`, `child_item_section`, `can_start_items`, `unclaimed`; remove `child_id`; `StartChildIn`), `documents.py` (`get_document` ~l.375-390; `start_child` route body), `apps/meridian-web/openapi.json` (regenerate), `apps/meridian-web/src/lib/generated/api.d.ts` (`pnpm --filter meridian-web gen:api`), `apps/meridian-web/src/app/documents/[id]/page.tsx` (child links ~l.512, Start ~l.599, per-block button next to "Draft details" ~l.704, unclaimed line after the coverage block ~l.822), the API tests that read `child_id` or `child_type` (`test_tdd_slice1.py:68`), `test_documents.py` `test_the_paths` if a path changes (it does not: the body is optional), `docs/RUNBOOK.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md` (l.179 CHECK, the `document` and `revision` DDL, the index list, the `document_state` comment), `docs/components/low-level-tdd.md` (a "Built in slice 1" section: what was built, the rulings above, and any issue found)
- Create: `apps/meridian-api/tests/test_low_level.py`, `apps/meridian-web/src/lib/children.ts` and `children.test.ts`

**Interfaces:**
- Consumes: Tasks 2–3.
- Produces:
  - `AuthoringService.unclaimed(document_id: UUID) -> list[str]`: the ids of the latest revision's items in each parent section that a child type's `claims` field targets, minus every id named by a `claims` field in the latest revision of any child; in section order, then item order. `[]` for a type whose child type has no `claims` field.
  - `ChildOut(id: UUID, title: str, state: str, item: str | None)`; `DocumentDetail.children: list[ChildOut]`, `child_item_section: str | None`, `can_start_items: bool` (ratified, idle, per-item child type), `unclaimed: list[str]`; `can_start_child` is `False` for a per-item child type; `StartChildIn(item: str)` as an optional body of `POST /documents/{document_id}/child`.
  - `startableItems(blocks, children): Set<string>` and `childFor(label, children)` in `children.ts`.

- [ ] **Step 1: Write the failing tests:**
  - `test_low_level.py`: on a ratified TDD with `COMP-ACME-01`, `CON-ACME-01`, `DELTA-ACME-001`: detail has `child_item_section == "components"`, `can_start_items`, `can_start_child is False`, `children == []`, `unclaimed == ["COMP-ACME-01", "CON-ACME-01", "DELTA-ACME-001"]`; `POST .../child` with `{"item": "COMP-ACME-01"}` → 201; then `children[0].item == "COMP-ACME-01"` and `unclaimed == ["CON-ACME-01", "DELTA-ACME-001"]`; after the low-level TDD adds a `contract-details` row for `CON-ACME-01`, `unclaimed == ["DELTA-ACME-001"]`; the same POST again → 400; a POST with no body → 400 with the "needs an item" message.
  - `test_tdd_slice1.py:68` becomes `tdd["child_type"] == "low-level-tdd"` and `tdd["children"] == []`.
  - `children.test.ts`: `startableItems` gives the COMP labels with no child; `childFor` finds a child by item.
- [ ] **Step 2: Run** `uv run pytest apps/meridian-api/tests/test_low_level.py -q` and `pnpm --filter meridian-web test`. Expected: FAIL.
- [ ] **Step 3: Implement** `unclaimed`, the schemas and route, regenerate `openapi.json` (`uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json`) and `api.d.ts`, then the page: "Open the {TYPE}" links from `children` (one link per child, its title); on each block of `child_item_section`, `Start the low-level TDD` when `can_start_items` and no child has that item, else a link to that child; the unclaimed line when the list is not empty.
- [ ] **Step 4: Write the docs**: RUNBOOK section "Low-level TDD (slice 1)" in the house form ("After you pull this change, restart `meridian serve`. The start applies migration 0011 ..."), the CHANGELOG entry, the ARCHITECTURE lines, and "Built in slice 1" in `low-level-tdd.md`.
- [ ] **Step 5: Run** `scripts/check.sh > log 2>&1`. Expected: exit 0.
- [ ] **Step 6: Commit** (`feat: the low-level TDD on the page, and the unclaimed list`).
