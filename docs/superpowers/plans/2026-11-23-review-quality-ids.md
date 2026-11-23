# Review Quality — Slice 2: Ids in Text and One Role per Prompt — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An agent's change list can no longer leave a draft label or an id of no item in text, and the review prompt no longer carries the writer's instructions.

**Architecture:** The label work stays where labels are already resolved: `domain/authoring/changes.py` (`build_first_draft`, `to_change_ops`). After the ids are assigned, a new step rewrites the change list's own labels in its text, then scans that text (and only that text) for leftover `NEW-<n>` tokens and for id-shaped tokens that name no item. A finding raises `LabelsInvalid`, which the service already turns into `ChecksFailed`, which the runner already sends back to the agent for repair. The prompt change is in `application/docmodel/instructions.py` and two prompt files.

**Tech Stack:** Python 3.13, `uv`, pytest, Postgres `_test` DB.

**Spec:** `docs/components/review-quality.md` §1, §2 (owner rulings in §8).

## Global Constraints

- FR-1.3a amendment, verbatim (spec §1): "A whole-word token that matches an id pattern of the declaration, or the label form `NEW-<n>`, is reference data. Checks may read such tokens in any text. They never read other wording."
- Label form: `NEW-<n>` (for example `NEW-1`). The agent is told to use it, unique across its whole output. Other label forms still work as today (old drafts, tests); only `NEW-<n>` tokens are checked as leftovers.
- The scan covers only text that the change list itself writes: narrative markdown it writes, and the `text` fields and `shape` clause strings of the items it inserts or replaces. Text already saved is never scanned, so an old stale id never blocks new work.
- Finding codes: a leftover `NEW-<n>` or an id that names no item is `ref-unresolved`; a label declared in two sections and used in text is `id-duplicate`. Both go in `LabelsInvalid`, as today's label findings do.
- Prompt role (spec §2): the review opening is "You are reviewing a …"; the rule "Raise a review item for each choice you made …" moves to `prd-draft-system.md` and `extract-system.md` only; the anchor rule (how to name a section, an item id, a label or `#n`) stays in `format_instructions` for every verb. Revise and the other verbs keep "You are writing a …".
- Do not change any other behaviour of label numbering, refs or anchors.
- `_test` DB only. Never read `~/.config/meridian/meridian.toml` or `~/.config/tradewind/live-tests.env`.
- Gate before commit, chained: `scripts/check.sh > /tmp/gate.log 2>&1 && git commit …` (never `;`, never a pipe). Also run `uvx pre-commit run --all-files` before the commit; CI runs it. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A label that is a prefix of another (`NEW-1` and `NEW-12`): `see NEW-12` must become the id of `NEW-12`, not the id of `NEW-1` followed by "2". Task 1 tests it.
2. A dotted id and its stem (`AC-ACME-001.2` and `REQ-ACME-001`): a token `AC-ACME-001.2` must be matched whole, not as `AC-ACME-001` plus ".2"; a sentence ending "REQ-ACME-001." must match `REQ-ACME-001`. Task 1 tests both.
3. A parent id in FRD text (`GOAL-ACME-001`) resolves against the parent; a typo (`GOAL-ACME-009`) fails. Task 1 tests it through `submit_suggestions`.
4. A suggestion that only deletes or only edits a ref field writes no text and must not fail on old text. Task 1 tests a delete next to old text holding a stale id.
5. A shape clause is a nested mapping (`given`, `when`, `then`, `always`, `metric`, `conditions`, …); every string value in it is text. Task 1 tests a `then` clause.

---

### Task 1: Labels and ids in the text a change list writes

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/authoring/changes.py` (`build_first_draft`, `to_change_ops`, one new private helper)
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (the `to_change_ops` and `build_first_draft` call sites pass the ancestors' ids)
- Modify: `docs/REQUIREMENTS.md` (FR-1.3a), `docs/components/document-model-declaration.md` (OQ-dm-2 note)
- Test: `packages/meridian-core/tests/unit/test_text_refs.py` (new), `packages/meridian-core/tests/integration/test_frd.py` (one test added)

**Interfaces:**
- Produces:
  - `to_change_ops(declaration, type_id, changes, base, known: frozenset[str] = frozenset())` and `build_first_draft(declaration, type_id, prefix, agent_payload, author, mint=mint_block_id, known: frozenset[str] = frozenset())`. `known` is the set of item ids of the ancestors; the default keeps every existing caller working.
  - One private helper that rewrites and scans the written text; its shape is the implementer's choice.
- The id scan uses `id_regex(pattern, None)` (`domain/docmodel/ids.py`) for every `id_pattern` of the document's type and of its ancestor types (walk `declaration.document_type(t).parent`). One combined regex, alternatives longest pattern first (dotted before undotted), each wrapped so that a token is whole: not preceded by a word character or `-`, not followed by a word character, `-`, or `.` plus a digit.
- An id is known when it is an id in `base` (any section), an id this change list assigns, or in `known`.
- Label rewrite: the labels this change list declares (from `_number_items` and the replaced items' labels), flattened over sections. A label declared in two sections is ambiguous: rewriting skips it, and if it appears in the written text that is `id-duplicate`. Match whole-word with the same boundaries as ids, longest label first.
- Service: at each `to_change_ops` / `build_first_draft` call, pass `frozenset(i for c in (await self._ancestors(doc)).values() for items in c.structured.values() for item in items if isinstance(i := item.get("id"), str))` (a small private helper `_ancestor_ids(doc)` is fine). The first PRD draft has no ancestors.

- [ ] **Step 1: Write the failing unit tests** in `test_text_refs.py`, on the declaration and payload helpers that `test_first_draft_ids.py` uses (read it first):
  - `test_a_label_in_a_requirement_statement_becomes_its_id`: a first-draft FRD payload whose requirement `NEW-2` has an AC whose `then` says "as NEW-2 states"; the stored `then` says "as REQ-ACME-001 states" (use the real id the numbering gives).
  - `test_a_longer_label_is_not_split`: labels `NEW-1` and `NEW-12`; text "see NEW-12" becomes the id of `NEW-12`.
  - `test_a_leftover_new_label_is_ref_unresolved`: text "see NEW-7" with no `NEW-7` declared raises `LabelsInvalid` with a `ref-unresolved` finding whose message names `NEW-7`.
  - `test_an_id_of_no_item_is_ref_unresolved`: text "see REQ-ACME-099" raises `LabelsInvalid` (`ref-unresolved`, names `REQ-ACME-099`).
  - `test_a_dotted_id_matches_whole`: base holds `AC-ACME-001.2`; text "see AC-ACME-001.2." passes; text "see AC-ACME-001.7" fails.
  - `test_a_known_parent_id_passes_and_a_wrong_one_fails`: with `known={"GOAL-ACME-001"}`, "GOAL-ACME-001" passes and "GOAL-ACME-009" fails.
  - `test_a_label_in_two_sections_used_in_text_is_id_duplicate`.
  - `test_a_delete_does_not_scan_old_text`: base has a saved item whose statement says "see REQ-ACME-099"; a change list that only deletes another block passes.
  - `test_narrative_markdown_is_rewritten_and_scanned`: a narrative paragraph "NEW-1 covers it" becomes "GOAL-ACME-001 covers it" in a first-draft PRD.
- [ ] **Step 2: Run them; expect FAIL.** `uv run pytest packages/meridian-core/tests/unit/test_text_refs.py -v`
- [ ] **Step 3: Implement** in `changes.py` as the Interfaces say. In `build_first_draft` the narrative blocks are built before `_assign_ids`; rewrite their markdown (and recompute `text` with `_block_text`) after the ids exist.
- [ ] **Step 4: Run them; expect PASS.** Then `uv run pytest packages/meridian-core/tests/unit/test_first_draft_ids.py packages/meridian-core/tests/unit -q` stays green.
- [ ] **Step 5: Service and the integration test.** Pass `known` at every call site. Add to `test_frd.py`: `test_a_details_suggestion_naming_a_goal_that_does_not_exist_is_refused`: after `extract` and `accept_all`, `submit_suggestions` with a requirement whose statement says "for GOAL-ACME-009" raises `ChecksFailed` with a `ref-unresolved` finding; the same with "GOAL-ACME-001" is stored. Run `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run pytest packages/meridian-core/tests/integration/test_frd.py -v`; expect PASS.
- [ ] **Step 6: Docs.** Replace the first sentence of FR-1.3a with: "Deterministic checks MUST operate on the structured part as **data**, never by parsing prose, with one exception: a whole-word token that matches an id pattern of the declaration, or the label form `NEW-<n>`, is reference data. Checks may read such tokens in any text. They never read other wording." Keep the rest of FR-1.3a. Under OQ-dm-2 add one line: "Still holds after the FR-1.3a amendment of 2026-11-23: a file path is not an id token."
- [ ] **Step 7: Gate and commit:** `git add -A packages/meridian-core docs/REQUIREMENTS.md docs/components/document-model-declaration.md docs/superpowers/plans/2026-11-23-review-quality-ids.md && scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit -m "feat(changes): labels and ids in an agent's text resolve, or the change list goes back for repair"`

### Task 2: The `NEW-<n>` label form and one role per prompt

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/instructions.py` (`format_instructions`, `_opening`, the label line, the closing block)
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (the review verb passes the review role)
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/prd-draft-system.md`, `extract-system.md`
- Test: `packages/meridian-core/tests/unit/test_docmodel_instructions.py`, and the assertions in `tests/integration/test_extract_runner.py:72,144`, `tests/integration/test_describe_runner.py:130` if they change

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `format_instructions(declaration, type_id, *, reviewing: bool = False) -> str`. With `reviewing=True` the opening is "You are reviewing a {title}." (and "Its parent is a {parent title}." as today); otherwise "You are writing a {title}." as today.

**Exact texts:**
- Label line (replaces "a short label of your own, such as G1; refer to items of this document by their label. Meridian assigns the real ids."): "label: NEW-1, NEW-2 and so on, each used once in your whole output. Refer to an item of this document by its label, also inside text. Meridian assigns the real ids and writes them in place of the labels."
- The closing block of `format_instructions` keeps only the anchor rule: "Name the section that holds the item, and the item by its id; an item with no id yet, in a first draft, by its label. In a section whose items have no id or label, name the first item #1, the second #2, and so on. For a review item about a whole section, give no item." It starts with "When you raise a review item, give its kind, its rating, the section and item it is about, and a short note."
- Add to `prd-draft-system.md` and `extract-system.md`, as the last paragraph of "## Your role": "Raise a review item for each choice you made that the operator's input does not support and that the operator should decide."

- [ ] **Step 1: Update the tests first.** In `test_docmodel_instructions.py`: the expected label lines use the new text; add `test_the_review_role_opens_with_reviewing`: `format_instructions(decl, "ballad", reviewing=True).startswith("You are reviewing a Ballad. Its parent is a Saga.")`; add `test_no_role_carries_the_choice_rule`: "for each choice you made" is not in `format_instructions(...)` for either role; add `test_the_choice_rule_is_in_the_draft_and_extract_prompts`: it is in `PRD_DRAFT_SYSTEM` and `EXTRACT_SYSTEM`, and not in `REVIEW_SYSTEM` or `REVISE_SYSTEM`.
- [ ] **Step 2: Run; expect FAIL.** `uv run pytest packages/meridian-core/tests/unit/test_docmodel_instructions.py -v`
- [ ] **Step 3: Implement.** In `runner.py` `_verb`, the review branch calls `format_instructions(self._declaration, doc_type, reviewing=True)`; every other call is unchanged.
- [ ] **Step 4: Run the unit tests and the three runner test files; expect PASS.** `MERIDIAN_TEST_DSN=postgresql://localhost/meridian_test uv run pytest packages/meridian-core/tests/unit packages/meridian-core/tests/integration/test_extract_runner.py packages/meridian-core/tests/integration/test_describe_runner.py packages/meridian-core/tests/integration/test_review_runner.py -q`
- [ ] **Step 5: Gate and commit:** `git add -A packages/meridian-core && scripts/check.sh > /tmp/gate.log 2>&1 && uvx pre-commit run --all-files > /tmp/pc.log 2>&1 && git commit -m "feat(prompts): NEW-n labels; the review prompt has the reviewer's role only"`

### Task 3: Evals after the slice (controller, not a subagent)

- [ ] **Step 1:** Run E1 `frd` and `frd-clean` (3 runs each) and E2 `frd` (3 runs) as in `evals/README.md`.
- [ ] **Step 2:** Add a row group "After slice 2 (2026-11-23)" under the baseline table in `evals/README.md`, with the same measures.
- [ ] **Step 3:** Gate, pre-commit, commit, push, open the PR with the before/after table in the body.
