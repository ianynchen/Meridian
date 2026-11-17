# PRD → FRD journey, slice 3 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** From a ratified PRD, the owner presses Extract and gets one FRD with one suggested feature item per feature. The owner accepts, rejects, adds, splits and merges features, then asks for each feature's details (requirements, acceptance criteria, NFRs), sees goal coverage, and ratifies the FRD.

**Architecture:**
- Declaration v6 restructures the FRD: a Features section of `FEAT-` items that claim PRD goals and cite PRD blocks, and requirements and NFRs that name their feature.
- A new parent-aware check resolves the references into the PRD's latest ratified revision, and reports unclaimed goals at the completeness level.
- Extract is an agent run on the PRD. When it succeeds, one transaction creates the FRD, its revision 1 (only the Parent PRD link filled) and the feature suggestions.
- Draft details is a revise run with a fixed note.
- The API and the page add Extract, the FRD link, Draft details, Goal coverage, and an editor for shape fields (acceptance criteria).

**Tech Stack:** as slice 2 (Python 3.13, FastAPI, psycopg 3, yoyo, Tradewind v0.14.0, Next.js 16, openapi-fetch, Biome, Vitest).

**Spec:**
- `docs/components/prd-frd-journey.md`: §6 (all of it), §5 (the PRD page and FRD page bullets), §2 and §3 as they apply to the FRD.
- DEC-0021 (one FRD per PRD), DEC-0020 (suggestions; accept saves at once), DEC-0014 (split and merge rules).
- REQUIREMENTS FR-1.11, FR-1.13, FR-1.14 to FR-1.14f.
- Slice 4 (§7: the PRD save makes the FRD draft, `parent_changed`, `document_state` condition 3) is **not** in this plan.

## Global Constraints

- **Declarations:**
  - v1 to v5 are frozen (hash pins). Everything new goes in `v6.yaml` with `PINS[6]`.
  - Generators and checks stay generic: the test `tests/architecture/test_docmodel_generators_are_generic.py` forbids naming document types or sections in `application/docmodel/`.
  - The service, runner and API also find "the features section" generically: it is the section that has a field with a dotted `covers` ref (for example `features.goals`, which covers `prd.goals`).
- **Two check levels (DEC-0020 rule 8):**
  - Completeness level: the codes `section-missing` and `ref-uncovered`.
  - Save level: every other code.
  - A parent check runs at the same levels. For example, `ref-unresolved` into the PRD refuses a save, and `ref-uncovered` for an unclaimed goal refuses only Ratify.
- **The FRD reads the PRD's latest ratified revision:** the revision that the PRD's latest ratification covers. Every parent check, every agent prompt for the FRD, and the coverage read use that revision.
- **One FRD for each PRD.**
  - The database enforces this with a unique index.
  - The FRD's title and prefix equal the PRD's.
  - `created_from: extraction`.
  - Its Parent PRD link has one item, `prd`, which holds the PRD document id, and the block's author is `engine:meridian`.
- **Extract** is available only when the PRD's latest revision is ratified and the PRD has no FRD.
  - It runs on the PRD, with verb `extract`, and holds the PRD's run lock.
  - A failed run creates nothing.
  - When it succeeds, one transaction writes the FRD, revision 1 (saved by the operator who pressed Extract), one suggestion per feature, the gap report, and the run's end.
- **Gap report (FR-1.14d):**
  - one advisory `finding` of class `missing`, by `engine:meridian`, on the features section header;
  - its text, verbatim: `Extraction decomposed the PRD without knowledge of the current system: no architecture model and no recorded decisions were available (FR-1.14d).`
- **The extraction-wide check, with the repair loop:** together, the feature suggestions claim every goal in the PRD revision. A missing claim is a `ref-uncovered` finding that goes back to the agent.
- **Draft details** is a revise run with verb `detail`, and a note from `prompts/details.md` that names the feature id.
  - A detail suggestion is one requirement with its acceptance criteria.
  - Each feature NFR is its own suggestion.
- **Ids (owner rulings M1 and M2):**
  - Meridian assigns every id.
  - Features are `FEAT-{prefix}-NN`.
  - Feature NFRs are `NFR-{prefix}-NNN.N`. `NNN` is the number of the PRD NFR named in `tightens`, or `000` when `tightens` is empty.
  - `tightens` cannot change after the save (M-B). The stem rule enforces this, with this message: `{label} is numbered under {stem} but tightens names {value}; to change tightens, remove {label} and add a new one`.
- **FRD Ratify:**
  - Ratify pins the PRD's latest ratification (`parent_ratification_id`).
  - It refuses with `The PRD is not ratified` when the PRD has no ratification.
- **Rules from slice 2 that stay:**
  - One running run per document. A run's writes carry its `run_id` and end the run in the same transaction.
  - The repair loop has at most 3 attempts.
  - Every prompt is a Markdown file in `meridian/application/assistants/prompts/`, with no prompt text in Python.
  - Live tests are owner-run, behind `MERIDIAN_RUN_AGENT_LIVE=1`, and capped by `asyncio.timeout(300)`.
- **The gate** for this branch: `scripts/check.sh` (all packages). Run it before each commit and chain it with `&&`.

## Review Focus

1. **Extract pressed twice, or pressed again after it succeeded.** The second press is refused: 409 while the run works, and 400 after the FRD exists. Exactly one FRD exists.
2. **A feature whose goal id is not in the ratified PRD.** From the agent, the finding goes back for repair. From an operator edit, the save is refused with 422, and the message names the id.
3. **Accepting two feature suggestions, then two detail suggestions for different features.** The ids are `FEAT-…-01` and `FEAT-…-02`, and `REQ-…-001` and `REQ-…-002`. Each `AC-…-NNN.N` is under its own requirement.
4. **Editing an acceptance criterion on the page and saving it.** The shape round-trips: the saved item holds `{shape, given, when, then}`, never the string `[object Object]`.
5. **Ratifying an FRD while a PRD goal is unclaimed.** It is refused, and the page shows `Features: no features.goals names GOAL-…`.

---

### Task 1: Declaration v6 — the FRD as one document of features

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v6.yaml` (a copy of v5 with `version: 6` and the FRD below)
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`FieldType`, `Field`, `CreatedFrom`, the parent validation of `to`), `packages/meridian-core/src/meridian/application/docmodel/schema.py` and `instructions.py` (the `block` type), `template.py` if it switches on type, `packages/meridian-core/tests/unit/test_declaration_freeze.py` (`PINS[6]`), `packages/meridian-core/tests/unit/test_docmodel_v5.py` (`load_declaration(5)` where it means v5), `docs/REQUIREMENTS.md` (the FR-1.11 table becomes v6; the "To be amended" note becomes "Amended with declaration v6")
- Test: `packages/meridian-core/tests/unit/test_docmodel_v6.py`

**Interfaces:**
- **Produces:**
  - `FieldType = Literal["text", "tag", "ref", "shape", "mention", "block"]`.
    - A `block` field needs `to`, set to the parent document type id (for example `to: prd`), and the model validates that it equals `doc_type.parent`.
    - Its value is a block id of the parent revision.
  - `Field.covers` is now allowed on a dotted ref.
  - New `Field.stem: bool = False`. It is allowed only on a single (`many: false`) ref of an item whose `id_pattern` ends in `.N`, at most one per item. Otherwise the model raises `ValueError`.
  - `CreatedFrom = Literal["brief", "feature-node", "extraction"]`.
- **The v6 FRD, in this order:**

```yaml
  frd:
    title: Feature Requirements Document
    parent: prd
    created_from: extraction
    lane:
      belongs:
        - "the features of one product, each with its behaviours"
        - "how each behaviour is verified"
      does_not_belong:
        - {what: "product-wide context, goals and vocabulary", goes_to: prd}
        - {what: "how the features are built: components, technology, data design", goes_to: tdd}
    sections:
      - id: features
        title: Features
        part: structured
        required: true
        guidance: "One capability each, with its own acceptance criteria. Split when each part delivers value on its own or different roles own the work; merge when the requirements break without each other, complete one task together, or fit in one sentence."
        holds: list
        item:
          id_pattern: "FEAT-{prefix}-NN"
          fields:
            - {name: name, type: text, required: true}
            - {name: summary, type: text, required: true}
            - {name: goals, type: ref, to: prd.goals, many: true, required: true, covers: true}
            - {name: derived_from, type: block, to: prd, many: true, required: true}
      - id: parent-prd-link
        title: Parent PRD link
        part: structured
        required: true
        populated_by: system
        guidance: "The PRD this FRD was extracted from. Filled in by Meridian."
        holds: record
        item:
          fields:
            - {name: prd, type: text, required: true}
      - {id: user-stories, ...as v5}
      - id: functional-requirements   # as v5, plus:
            - {name: feature, type: ref, to: features, required: true, covers: true}
      - id: acceptance-criteria       # as v5; the requirement field gains stem: true
      - id: feature-nfrs
        title: Feature-specific NFRs
        part: structured
        required: false
        guidance: "Only targets specific to one feature, or tightenings of a PRD NFR, which is named by id and not restated."
        holds: list
        item:
          id_pattern: "NFR-{prefix}-NNN.N"
          fields:
            - {name: statement, type: text, required: true}
            - {name: target, type: text, required: true}
            - {name: feature, type: ref, to: features, required: true}
            - {name: tightens, type: ref, to: prd.nfrs, required: false, stem: true}
      - {id: dependencies, ...as v5}
      - id: out-of-scope
        title: Out of Scope
        part: structured
        required: false
        guidance: "What these features deliberately leave out, and where it goes instead."
        holds: list
        item:
          fields:
            - {name: statement, type: text, required: true}
            - {name: feature, type: ref, to: features, required: false}
      - {id: open-questions, ...as v5}
```

The PRD, the vocabulary, the ratings and the forced ratings are unchanged from v5. The FR-1.11 table rows: Features, Parent PRD link, User Stories, Functional Requirements, Acceptance Criteria, Feature-specific NFRs, Dependencies & Affected Components, Out of Scope, Open Questions. Each row gets a "What goes in it / Part / Consumed by" line in the style of the old rows.

- [ ] **Step 1: Failing tests** in `test_docmodel_v6.py`:
  - `load_declaration().version == 6`;
  - the FRD section ids are in the order above;
  - `created_from == "extraction"`;
  - `features.goals` has `covers` and `to == "prd.goals"`;
  - `derived_from` has type `block`;
  - `feature-nfrs` has `id_pattern == "NFR-{prefix}-NNN.N"`, and its `tightens.stem` is true;
  - `output_schema(D, "frd")` lists `derived_from` as an array of strings;
  - `format_instructions(D, "frd")` contains `the block id of a passage in the parent`.

  Model tests:
  - `stem` on a `many` ref raises `ValueError`;
  - two `stem` fields in one item raise `ValueError`;
  - `stem` on an undotted pattern raises `ValueError`;
  - a `block` field whose `to` is not the parent raises `ValueError`.
- [ ] **Step 2:** Run `uv run pytest packages/meridian-core/tests/unit -q`. The new tests FAIL.
- [ ] **Step 3:** Implement the model, `v6.yaml`, the schema and the instructions. The instruction line for a `block` field is `the block id of a passage in the parent (the id in its <!-- mdid:… --> marker)`. Add `PINS[6]` from the file's hash. Point the v5 tests at `load_declaration(5)`. Rewrite the FR-1.11 table.
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS, including `test_frd_sections_match_fr_1_11` and the generic-generators test.
- [ ] **Step 5:** Commit `feat(docmodel): declaration v6 -- one FRD of features (DEC-0021)`.

### Task 2: Stems — ids numbered under a flagged ref

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/authoring/changes.py` (`_number_items`, `_highest` if needed), `packages/meridian-core/src/meridian/application/docmodel/checks.py` (`_check_stem`, and the call from the dotted-ref branch of `_check_ref`)
- Test: `packages/meridian-core/tests/unit/test_first_draft_ids.py`, `packages/meridian-core/tests/unit/test_docmodel_checks.py`, `packages/meridian-core/tests/unit/test_revise_schema.py` (`to_change_ops`)

**Interfaces:**
- **Consumes:** `Field.stem` (Task 1).
- **Produces** (no new public names), with these rules:
  - **Numbering.** In a dotted section, the major number comes from the item's `stem` field when its item declares one. Otherwise it comes from the single `covers` ref, as before, so v1 to v5 keep their behaviour.
    - A `stem` field that is a parent ref takes the number of the id as written. Example: `tightens: NFR-ACME-001` gives `NFR-ACME-001.1`.
    - An empty `stem` field gives major `0`, written `000` in the pattern's width. Example: `NFR-ACME-000.1`.
  - **The stem check.** When an item declares a `stem` field, only that field is stem-checked, also when it is a parent ref. An empty value expects stem `000`. A mismatch is `ref-stem-mismatch` at the save level, with the message from Global Constraints. A same-document single ref that is not the stem field (for example the NFR's `feature`) is not stem-checked.

- [ ] **Step 1: Failing tests:**
  - A first FRD draft with NFR labels `N1` (`tightens: NFR-ACME-002`) and `N2` (no `tightens`) is numbered `NFR-ACME-002.1` and `NFR-ACME-000.1`.
  - `to_change_ops` inserting a second NFR that tightens `NFR-ACME-002`, on a base that already has `NFR-ACME-002.1`, gives `NFR-ACME-002.2`.
  - `check_document` on an item `NFR-ACME-002.1` whose `tightens` is `NFR-ACME-003` gives `ref-stem-mismatch` with the message `NFR-ACME-002.1 is numbered under 002 but tightens names NFR-ACME-003; to change tightens, remove NFR-ACME-002.1 and add a new one`.
  - The same item with `feature: FEAT-ACME-01` gives no stem finding for `feature`.
  - The existing AC stem tests stay green.
- [ ] **Step 2:** Run the three test files. They FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS.
- [ ] **Step 5:** Commit `feat(docmodel): ids numbered under a stem ref; tightens is fixed (M2, M-B)`.

### Task 3: The parent check

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (new function and `describe_checks` lines), `packages/meridian-core/src/meridian/application/docmodel/__init__.py` (export)
- Test: `packages/meridian-core/tests/unit/test_docmodel_parent_checks.py`

**Interfaces:**
- **Produces:** `check_against_parent(declaration: Declaration, content: DocumentContent, parent: StoredContent | None) -> list[DocFinding]`. It returns `[]` when `parent is None` or when the type declares no dotted ref and no `block` field.
  - **A dotted ref value** (for example `GOAL-ACME-009`) that is not an id in the parent's target section gives `ref-unresolved` on that item and field. Message: `{value} names no item in the parent's {Section title}`.
  - **A `block` value** that is not a block id of the parent (section headers, narrative blocks and structured items) gives `ref-unresolved`. Message: `{value} names no block of the parent`.
  - **A dotted `covers` ref** gives one `ref-uncovered` for each parent target id that no item names, on the referring section, with `item=None`. Message: `no {section}.{field} names {id}`. Example: `no features.goals names GOAL-ACME-002`.
  - `describe_checks` gains one line for each of the two parent rules, in the style of the existing lines.

- [ ] **Step 1: Failing tests:**
  - With the v6 declaration, an FRD content with one feature that claims `GOAL-ACME-001` and cites the PRD's first narrative block, against a PRD stored content with `GOAL-ACME-001` and `GOAL-ACME-002`, gives exactly `[ref-uncovered "no features.goals names GOAL-ACME-002"]`.
  - A claimed `GOAL-ACME-009` gives `ref-unresolved`.
  - A cited `deadbeef…` block gives `ref-unresolved`.
  - `parent=None` gives `[]`.
  - A PRD content (no dotted refs) gives `[]`.
- [ ] **Step 2:** Run. FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS.
- [ ] **Step 5:** Commit `feat(docmodel): references into the parent resolve; parent goals are covered`.

### Task 4: Migration 0005 and the store for one FRD per PRD

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0005-one-frd.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (remove `feature_node_id` from `NewDocument`/`DocumentRow`; new port methods), `packages/meridian-core/src/meridian/adapters/store/store.py`
- Test: `packages/meridian-core/tests/integration/test_store_extraction.py`

**Interfaces:**
- **Migration 0005**, with a working rollback:
  - drop the constraints `document_frd_feature_node` and `document_feature_node_fk`, the column `document.feature_node_id`, and the table `feature_node`;
  - `CREATE UNIQUE INDEX document_one_frd ON document (parent_id) WHERE doc_type = 'frd'`.
- **New errors in `ports.py`:** `ChildExists(ValueError)`, raised when the PRD already has an FRD.
- **New port and store methods:**
  - `child_of(parent_id: UUID) -> DocumentRow | None`.
  - `insert_extraction(document: NewDocument, revision: NewRevision, suggestions: Sequence[NewSuggestion], threads: Sequence[tuple[NewThread, NewThreadMessage]], *, run_id: UUID, attempts: int, usage: dict[str, object] | None) -> DocumentRow`. In one transaction:
    1. lock the parent and refuse a foreign run, as the other run writes do (`_lock`, `_refuse_foreign_run` with `allowed_run_id=run_id`, on `document.parent_id`);
    2. insert the document (a unique violation on `document_one_frd` raises `ChildExists`);
    3. insert revision 1 with its `save` review request, as every save does;
    4. insert the suggestions, with base revision 1;
    5. insert the threads, raised on revision 1;
    6. mark the run succeeded, with `attempts` and `usage`.

  Reuse the existing insert helpers. Do not copy their SQL.

- [ ] **Step 1: Failing tests** (Docker test DB):
  - The migration applies and rolls back.
  - `insert_extraction` writes all five parts, and the run is `succeeded`.
  - A second `insert_extraction` for the same parent raises `ChildExists` and writes nothing.
  - A call while another run holds the parent raises `RunInProgress`.
  - `child_of` returns the FRD, and returns `None` for a PRD without one.
- [ ] **Step 2:** Run. FAIL.
- [ ] **Step 3:** Implement. Remove every `feature_node_id` use (`ports.py`, `store.py`, the API's `_document_out`, if it reads it).
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS.
- [ ] **Step 5:** Commit `feat(store): one FRD per PRD; extraction writes in one transaction`.

### Task 5: The service — the FRD reads its PRD; extraction; coverage; ratify

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`, `packages/meridian-core/src/meridian/application/authoring/__init__.py` (exports)
- Test: `packages/meridian-core/tests/integration/test_frd.py`

**Interfaces:**
- **Consumes:**
  - `check_against_parent` (Task 3);
  - `store.child_of`, `store.insert_extraction` and `ChildExists` (Task 4);
  - `build_first_draft` and `to_change_ops` (existing).
- **Produces:**
  - `_STREAMS` gains `"frd": "requirements"`.
  - `AuthoringService.parent_content(document_id: UUID) -> StoredContent | None`: the content of the parent's latest ratified revision, or `None` for a document without a parent.
  - The save level everywhere (`save`, `submit_suggestions`, `accept_suggestion`, `_propose`) adds `_save_findings(check_against_parent(...))`. "New failures only" (`_new_failures`) applies to them too.
  - `gate()` adds the completeness-level parent findings as `"<Section title>: <message>"`.
  - `submit_extraction(prd_id: UUID, suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]], review_items: Sequence[ReviewItem], author: Actor, *, operator: Actor, run_id: UUID, attempts: int, usage: dict[str, object] | None) -> DocumentRow`:
    - It refuses with `ValueError("Extract needs the PRD's latest revision ratified")` and with `ChildExists`.
    - It builds the FRD skeleton with `build_first_draft` from an empty payload. Then it fills each system section: the Parent PRD link item is `{"block_id": <minted>, "authored_by": "engine:meridian", "prd": str(prd_id)}`.
    - It checks each suggestion against the skeleton exactly as `submit_suggestions` does, with the parent content. Move that per-suggestion check into one private helper that both methods call.
    - It runs the extraction-wide check (Global Constraints). It raises `ChecksFailed` with the `ref-uncovered` findings when the suggested features leave a goal unclaimed.
    - It adds the gap report and the agent's review items, both anchored on revision 1.
    - It calls `store.insert_extraction`. The FRD's title and prefix are the PRD's, and `created_by` and revision 1's `saved_by` are `operator`.
  - `coverage(document_id: UUID) -> list[Coverage]`: frozen dataclass `Coverage(target_id: str, target_fields: Mapping[str, object], claimed_by: tuple[str, ...])`. It has one entry for each parent target item of each dotted `covers` ref, in the parent's order, and returns `[]` for a document without a parent.
  - `ratify` for a document with a parent:
    - it passes the parent's latest ratification id as `parent_ratification_id`;
    - it raises `RatificationRefused("The PRD is not ratified")` when there is none. The text is fixed, because the only parent type in milestone 1 is the PRD.
  - `add_item(document_id: UUID, section_id: str, fields: Mapping[str, object], *, base_seq: int, actor: Actor) -> RevisionRow`: the operator adds one item by hand to a structured section that the agent fills. The owner asked for this: "I should also have the ability to add features that the agent might have missed".
    - It is an operator save: one `insert` change through `to_change_ops`, so Meridian assigns the id.
    - The save-level checks apply.
    - A wrong `base_seq` raises `StaleBase`.
    - It is refused while a run works (`RunInProgress`), and for a system section (`ValueError`).

- [ ] **Step 1: Failing tests:** use a ratified PRD with goals `G1` and `G2` (the `test_store_ratify.py` pattern):
  - `submit_extraction` with two feature suggestions that claim G1 and G2 creates the FRD. Its revision 1 has the Parent PRD link item. There are two waiting suggestions, and one open advisory `finding` with the verbatim gap text on the Features header.
  - With one feature that claims only G1, it raises `ChecksFailed` with `no features.goals names GOAL-ACME-002`.
  - On an unratified PRD it raises `ValueError`. A second call raises `ChildExists`.
  - Accepting both suggestions gives `FEAT-ACME-01` and `FEAT-ACME-02`.
  - An operator edit of a feature to `goals: [GOAL-ACME-009]` raises `ChecksFailed` (`ref-unresolved`).
  - `coverage()` lists G1 → (`FEAT-ACME-01`,) and G2 → (`FEAT-ACME-02`,).
  - `gate()` on the FRD with G2 unclaimed lists `Features: no features.goals names GOAL-ACME-002`.
  - FRD `ratify` stores `parent_ratification_id` = the PRD's latest ratification.
  - `add_item(frd, "features", {name, summary, goals: [GOAL-ACME-002], derived_from: [<block>]})` saves a revision with `FEAT-ACME-03`. `add_item` on `parent-prd-link` raises `ValueError`.
  - Two detail suggestions through `submit_suggestions`, one per feature, each a requirement (label `R1`, `feature: FEAT-ACME-0n`) with one acceptance criterion (`requirement: R1`). Accepted in turn, they give `REQ-ACME-001` with `AC-ACME-001.1`, and `REQ-ACME-002` with `AC-ACME-002.1` (Review Focus 3).
- [ ] **Step 2:** Run. FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS.
- [ ] **Step 5:** Commit `feat(core): extraction creates the FRD; the FRD reads its ratified PRD`.

### Task 6: The runner — extract, details, and the FRD's verbs

**Files:**
- Create in `packages/meridian-core/src/meridian/application/assistants/prompts/`:
  - `extract-system.md`;
  - `extract.md` (placeholder `$prd`);
  - `details.md` (placeholder `$feature`);
  - `no-parent.md` (`This document has no parent.`).
- Modify: `prompts/__init__.py`, `revise.md` and `review.md` (a `# The parent document` part with `$parent`, before the items), `packages/meridian-core/src/meridian/application/assistants/runner.py`
- Test: `packages/meridian-core/tests/integration/test_extract_runner.py`, `packages/meridian-core/tests/unit/test_prompts.py`, and the existing runner tests (prompt expectations)

**Interfaces:**
- **Consumes:** `submit_extraction`, `parent_content` (Task 5).
- **Produces:**
  - **Per-type verbs.** Revise, review and detail use `format_instructions(declaration, doc_type)` and `revise_schema` or `review_schema` for the document's own type, built once for each type and cached. Draft stays PRD-only.
  - **The parent in the prompts.** `revise_prompt(..., parent: str | None)` and `review_prompt(..., parent: str | None)` take the parent's rendered markdown (with block markers), or `None`, which renders `no-parent.md`. The runner passes `parent_content` rendered with `render_markdown`.
  - `DraftRunner.start_extract(prd_id: UUID, operator: Actor) -> RunRow`:
    - It refuses with `ValueError("Extract needs the PRD's latest revision ratified")`, with `ValueError("This PRD already has an FRD")`, and with `RunInProgress`.
    - The run is on the PRD, with verb `extract` and the PRD's latest revision as base.
    - The system prompt is `format_instructions(decl, "frd") + EXTRACT_SYSTEM`, and the schema is `revise_schema(decl, "frd")`.
    - The first prompt is `extract_prompt(prd_markdown_with_markers)`.
    - It submits with `submit_extraction(..., operator=operator)`. The repair loop applies.
  - `DraftRunner.start_details(document_id: UUID, feature_id: str) -> RunRow`:
    - It refuses with `ValueError(f"{feature_id} is not a feature of this document")` when no item of the features section has that id.
    - Otherwise it is a revise run with verb `detail` and note `details_note(feature_id)`. Reuse `start_revise` through one private helper that takes the verb.
  - `extract-system.md` content:
    - the role line: "You propose features. The owner decides.";
    - FR-1.14a: a feature has its own acceptance criteria;
    - DEC-0014's split and merge rules, in the owner's words;
    - one suggestion for each feature, each one `insert` into the Features section;
    - goals named by their PRD ids, and passages by block id from the markers;
    - every PRD goal claimed by at least one feature;
    - no requirements, acceptance criteria or NFRs yet;
    - an item raised only for a choice the PRD does not support.
  - `details.md` content: draft the requirements, acceptance criteria and NFRs of `$feature`. Each suggestion is one requirement with its acceptance criteria, and each NFR is its own suggestion. Every requirement and NFR names `$feature`. Suggest nothing for other features.

- [ ] **Step 1: Failing tests** (`FakeEngine`, copied from `test_revise_runner.py`):
  - `start_extract` on a ratified PRD with a scripted good output creates the FRD, and the run is `succeeded` with verb `extract`.
  - A first output that leaves G2 unclaimed is repaired on attempt 2, and the repair prompt contains `no features.goals names GOAL-ACME-002`.
  - `start_extract` on an unratified PRD raises `ValueError`, and after success it raises `ValueError("This PRD already has an FRD")`.
  - `start_details(frd, "FEAT-ACME-01")` runs with verb `detail`, and its prompt contains `FEAT-ACME-01` and the PRD's goal text under `# The parent document`.
  - `start_details(frd, "FEAT-ACME-99")` raises `ValueError`.
  - A PRD revise prompt contains `This document has no parent.`
  - Prompt unit tests: each new file loads, and its placeholders fill verbatim with `$` and `{}` text.
- [ ] **Step 2:** Run. FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `scripts/check.sh python`. It must PASS.
- [ ] **Step 5:** Commit `feat(agents): extract and draft-details runs; FRD prompts read the PRD`.

### Task 7: The API for slice 3

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py`, `schemas.py`, `apps/meridian-web/openapi.json` (regenerated), `apps/meridian-web/src/lib/generated/api.d.ts` (regenerated with `pnpm gen:api`)
- Test: `apps/meridian-api/tests/test_slice3.py`, `apps/meridian-api/tests/test_documents.py` (path list)

**Interfaces:**
- **Consumes:** `start_extract`, `start_details`, `coverage`, `child_of` (through the service; add a thin `AuthoringService.child_of` if needed).
- **Produces:**
  - `POST /documents/{document_id}/extract` → 202 `Started`. It passes `deps.operator`. `ChildExists` maps to 400.
  - `POST /documents/{document_id}/features/{feature_id}/details` → 202 `Started`.
  - `POST /documents/{document_id}/sections/{section_id}/items` with body `NewItemIn(fields: dict[str, Any], base_seq: int)` → 201 `Accepted(revision_seq)`. Its errors are the same as the block edit route's.
  - `DocumentOut.parent_id: UUID | None` and `DocumentSummary.parent_id: UUID | None`.
  - `DocumentDetail` gains:
    - `child_id: UUID | None`;
    - `can_extract: bool` (the PRD's latest revision is ratified, it has no FRD, and no run works);
    - `coverage: list[CoverageOut]`, with `CoverageOut(target_id: str, target_text: str, claimed_by: list[str])`. `target_text` is made by `_item_text`.
  - `SectionOut` gains:
    - `shape_fields: list[str]`: the names of the `shape` fields;
    - `has_details: bool`: true on the features section (Global Constraints).
  - `_item_text` renders a shape value as `behavioural — given: …; when: …; then: …`. Use the core's `render.py` `_value` style; do not write a second format.

- [ ] **Step 1: Failing tests:**
  - Over a ratified PRD (through the API, as in `test_slice2.py`), `POST /extract` with a scripted extract output → 202. After settle, the PRD detail has `child_id`, and `can_extract` is false.
  - The FRD detail has `parent_id`, two suggestions, the gap item, and `coverage` with the claims.
  - A second `POST /extract` → 400.
  - After both features are accepted, `POST /features/FEAT-ACME-01/details` → 202.
  - The acceptance-criteria section has `shape_fields == ["criterion"]`, and the features section has `has_details` true.
  - `POST /sections/features/items` with a valid feature → 201, and the detail shows `FEAT-ACME-03`. A wrong `base_seq` → 409.
  - Add the three paths to the path list in `test_documents.py`.
- [ ] **Step 2:** Run. FAIL.
- [ ] **Step 3:** Implement. Regenerate `openapi.json` with `uv run python -m meridian.adapters.api.openapi_dump > apps/meridian-web/openapi.json` and the types with `pnpm gen:api`.
- [ ] **Step 4:** Run `scripts/check.sh`. It must PASS.
- [ ] **Step 5:** Commit `feat(api): extract, draft details, coverage and shape fields`.

### Task 8: The pages for slice 3

**Files:**
- Modify: `apps/meridian-web/src/lib/edits.ts`, `apps/meridian-web/src/lib/runStatus.ts`, `apps/meridian-web/src/app/documents/[id]/page.tsx`, `apps/meridian-web/src/app/page.tsx`
- Test: `apps/meridian-web/src/lib/edits.test.ts`, `apps/meridian-web/src/lib/runStatus.test.ts`

**Interfaces:**
- **Consumes:** the Task 7 fields.
- **Produces:**
  - `fieldsToText(fields, shapeFields: string[] = [])`: a shape field becomes lines, `shape: behavioural` first, then one `name: value` line per sub-field in stored order.
  - `textToFields(text, listFields, shapeFields: string[] = [])`: parses those lines back to an object. Lines without `: ` are refused with an `Error` whose message the page shows.
  - A shape field is edited in a `<textarea>`.
  - `blockText` shows a shape as `behavioural — given: …; when: …; then: …`.
  - `runStatus` words: `extract` → "Extracting features", `detail` → "Drafting details".
  - **PRD page:**
    - **Extract features** (shown when `can_extract`; disabled while blocked);
    - **Open the FRD** (a link, when `child_id`).
  - **FRD page:**
    - **Parent PRD** (a link);
    - on each block of the `has_details` section, a **Draft details** button (disabled while blocked, with the existing reasons);
    - a **Goal coverage** section: one line per entry, `GOAL-… — <text>: FEAT-…, FEAT-…`, or `GOAL-… — <text>: no feature claims it (gap)`.
  - **Add an item:** under each structured section that is not system-filled, an **Add** button opens one text box per field, as the block editor does (list and shape fields included). Save calls the add-item route; Cancel closes it. While it is open it counts as an unsaved edit (DEC-0020 rule 4): the other acts are disabled with "Save or cancel your edit first."
  - **Home:** each FRD is listed under its PRD, indented.

- [ ] **Step 1: Failing tests:**
  - `fieldsToText({requirement: "REQ-A-001", criterion: {shape: "behavioural", given: "g", when: "w", then: "t"}}, ["criterion"])` gives `criterion: "shape: behavioural\ngiven: g\nwhen: w\nthen: t"`;
  - `textToFields` returns the same object;
  - a line without `: ` throws;
  - `runStatus` words for `extract` and `detail`.
- [ ] **Step 2:** Run `pnpm -C apps/meridian-web test`. FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `scripts/check.sh web`. It must PASS.
- [ ] **Step 5:** Commit `feat(web): extract, the FRD page, goal coverage and the shape editor`.

### Task 9: Live test and docs

**Files:**
- Create: `packages/meridian-core/tests/live/test_extract_live.py` (as `test_revise_live.py`: a real model, `MERIDIAN_RUN_AGENT_LIVE=1`, the cheapest model, `asyncio.timeout(300)`)
- Modify:
  - `docs/RUNBOOK.md`: how to extract and draft details on the page;
  - `CHANGELOG.md`;
  - `docs/components/prd-frd-journey.md`: a short "Built in slice 3" note that lists this plan's rulings: the features section is found by its dotted `covers` ref; the gap text; Draft details is a revise run with verb `detail`;
  - `docs/ARCHITECTURE.md` §5.2a, if it names `feature_node`.

- [ ] **Step 1:** Write the live test. Over a real ratified PRD made in the test (draft, accept, review stubbed through the service, ratify), `start_extract` succeeds. The FRD exists, at least one suggestion inserts into Features, and every PRD goal is claimed.
- [ ] **Step 2:** Run `uv run pytest packages/meridian-core/tests/live -q` without the env var. It must SKIP. Do not run it live: the owner runs it.
- [ ] **Step 3:** Update the docs.
- [ ] **Step 4:** Run `scripts/check.sh`. It must PASS.
- [ ] **Step 5:** Commit `docs: slice 3 runbook, changelog and journey notes; extract live test`.
