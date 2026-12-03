# Chosen-option conflicts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When an answer chooses a design option whose "Conflicts:" names ids, code raises one blocking conflict item on each named id, in the document that holds it, and the answer is still written.

**Architecture:** Task 1 lets a review item reach any ancestor (today only the parent). Task 2 adds pure functions that read the chosen option from a reply and its conflict ids. Task 3 makes the answer run add the items at submit, with a fixed note that names the user, and updates the docs.

**Tech Stack:** Python 3.13, pytest (integration tests need `MERIDIAN_TEST_DSN` on a `_test` database), meridian-core.

**Spec:** `docs/superpowers/specs/2026-12-02-chosen-option-conflicts-design.md`

## Global Constraints

- The answer never fails because of this rule: no repair turn, no refused output (spec, Anti-goals).
- No item when the chosen option says "Conflicts: none found".
- The item: kind `finding`, class `conflict`, rating `blocking`.
- The note, verbatim shape: `<user name> chose option <letter> of "<question title>" (<question place>), which names this conflict: <the option's Conflicts text>. Change <id> so that it agrees with the choice, or ask <user name> to choose again.` For a conflict with no id: `... Change the design or the code rule, or ask <user name> to choose again.`
- `<user name>` is the id part of the reply's author: `human:ianynchen` gives `ianynchen`. Never the word "owner".
- Free-text replies that name no option: no item from this rule.
- Test DSN: `postgresql://postgres:postgres@127.0.0.1:$(cat <scratchpad>/devpg.port)/meridian_test`; the gate is `env -u MERIDIAN_TEST_DSN scripts/check.sh`.

## Review Focus

1. A reply that is the letter alone ("B") or in lower case ("b: …") names option B; each gets a test in Task 2.
2. A Conflicts text whose only id-like token is not an item anywhere (a typo, "REQ-PRI-999") falls back to one local item on the question, not a routing error; test in Task 3.
3. An id that is in an ancestor's ratified revision but not in its latest one must not reach routing (routing raises `ChecksFailed`, which would fail the answer): targets come from `ancestor_item_homes`, the same latest revisions that routing reads; test in Task 1.
4. A question asked before check 1 (no "Conflicts:" in the chosen option) raises nothing; test in Task 2.
5. A second answer run on the same item does not duplicate an item that is still open; test in Task 3.

---

### Task 1: An item can be raised on any ancestor

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`_routed` ~L2742, `raised_on_parent` ~L1695)
- Modify: `packages/meridian-core/src/meridian/application/assistants/sessions.py` (`routed_items` ~L452)
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/content.py` (the `ReviewItem` docstring: `parent_item` names an item of an ancestor's latest revision)
- Test: `packages/meridian-core/tests/integration/test_routing.py`

**Interfaces:**
- Produces: `AuthoringService.ancestor_item_homes(document_id: UUID) -> dict[str, UUID]`: each item id of each ancestor's latest revision, mapped to that ancestor's document id; parent first, so an id that two ancestors hold maps to the nearer one.
- Produces: `_routed` routes `parent_item` to the ancestor that `ancestor_item_homes` names; its unresolved message becomes `no ancestor's latest revision has item <id>`.
- Produces: `raised_on_parent(document_id)` returns the open items the document raised on any ancestor (name kept; docstring says ancestors).

- [ ] **Step 1: Write the failing tests** in `test_routing.py` (reuse its fixtures that make a PRD → FRD → TDD → low-level TDD chain):
  - `test_a_low_level_tdd_raises_an_item_on_an_frd_requirement`: submit a review item with `parent_item` = an FRD requirement id from the low-level TDD; assert the thread is on the FRD (`thread.document_id == frd_id`), anchored on that item, `origin_document_id == low_id`; `await service.raised_on_parent(low_id)` holds it; the low-level TDD's gate lists it when it is blocking.
  - `test_an_id_only_in_a_ratified_ancestor_revision_is_not_a_home`: after the FRD's latest revision removes an item, `ancestor_item_homes(low_id)` has no entry for it.
- [ ] **Step 2: Run them to verify they fail.** Run: `uv run pytest -q -p no:cacheprovider packages/meridian-core/tests/integration/test_routing.py -k "frd_requirement or not_a_home"`. Expected: FAIL (`the parent's latest revision has no item`, `ancestor_item_homes` missing).
- [ ] **Step 3: Implement** `ancestor_item_homes` (walk `parent_id` up, read each latest revision), use it in `_routed` (one `_item_threads` call per ancestor document), extend `raised_on_parent` to the open threads of every ancestor with `origin_document_id == document_id`, and make `sessions.routed_items` read the messages of each item's own document.
- [ ] **Step 4: Run** `test_routing.py`, `test_plan_runner.py`, `test_plan_executor.py` and the review tests that use `raised_on_parent`. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 2: Read the chosen option and its conflict ids

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/revise.py` (next to `options_without_conflicts`)
- Test: `packages/meridian-core/tests/unit/test_option_conflicts.py`

**Interfaces:**
- Consumes: `_OPTION` (the option-line regex) from the existing code.
- Produces: `option_texts(text: str) -> dict[str, str]`: letter → the option's text (from its line to the next option or the recommendation), markup kept; `options_without_conflicts` is rewritten on top of it, with the same results.
- Produces: `chosen_options(question: str, reply: str) -> list[str]`: the letters that the reply names: a reply line that starts with the letter (either case) followed by `.`, `:`, `)` or the end of the line, or a reply line that equals an option's text with `*`, `>`, `-` and the leading letter removed (compared case- and space-insensitive). Order of the options; no duplicates; `[]` when the question has fewer than two options.
- Produces: `conflicts_text(option: str) -> str | None`: the text after `Conflicts:` in the option, stripped; None when there is none.

- [ ] **Step 1: Write the failing tests:**
  - `chosen_options(Q, "B: only the lists") == ["B"]`, `== ["B"]` for `"B"`, `"b) the lists"`, and for the reply equal to option B's line text (`"In a new table. Pros: no migration. Cons: two tables. Conflicts: REQ-ACME-001 (…)"`).
  - `chosen_options(Q, "Both look wrong to me.") == []`, `chosen_options(Q, "A\nB") == ["A", "B"]`, `chosen_options("Which market?", "B") == []`.
  - `conflicts_text(option_texts(Q)["B"]) == "REQ-ACME-001 (the table needs a document)."`; `conflicts_text` of an option with no `Conflicts:` is None (a question from before check 1).
  - The three existing `options_without_conflicts` tests still pass.
- [ ] **Step 2: Run** `uv run pytest -q -p no:cacheprovider packages/meridian-core/tests/unit/test_option_conflicts.py`. Expected: FAIL (names not defined).
- [ ] **Step 3: Implement** the three functions in `revise.py`.
- [ ] **Step 4: Run** the same file. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: The answer run raises the items; docs

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/revise.py` (`submit` of the revise runner, after `if found: raise ChecksFailed(found)` and before `no_change` is computed)
- Modify: `docs/components/research.md` (§17 point 2: check 2 was a prompt rule and failed the live check; add §18 for this rule), `CHANGELOG.md`
- Test: `packages/meridian-core/tests/integration/test_answer_slice.py` (or a new `test_chosen_conflicts.py` beside it, reusing its answer-run fixtures)

**Interfaces:**
- Consumes: `option_texts`, `chosen_options`, `conflicts_text` (Task 2); `AuthoringService.ancestor_item_homes`, routing to any ancestor (Task 1).
- Produces: `async def _chosen_conflicts(self, run: RunRow, stored: StoredContent) -> list[ReviewItem]` on the revise runner: `[]` unless `run.item_id` is set and the item is a `question` with options. Reads the question (first message of the thread) and the latest reply whose author starts with `human:`. For each chosen letter with a non-None `conflicts_text` that is not `none found` (case-insensitive): each id-like token (`\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b`) that is an id of `stored` gives a local item anchored on that item; one that is a key of `ancestor_item_homes` gives an item with `parent_item` = the id; when no token is a known id, one local item on the question's block (its section, and its item id when the block is a structured item). Skips an item whose note equals the first message of an open thread of the same document (dedupe). The note and fields are the Global Constraints'.
- `submit` calls it for answer runs and extends `items` with the result; it never raises (a failure inside it is logged and gives `[]`).

- [ ] **Step 1: Write the failing tests** (each through a real answer run with the fake engine):
  - `test_a_chosen_option_that_breaks_a_parent_requirement_raises_an_item_there`: question with options A/B, B's Conflicts names a parent item id; reply `"B: …"` by `operator()`; the answer run succeeds with its suggestion; one blocking `conflict` thread on the parent, anchored on that id, whose note starts with `"ianynchen chose option B of"` and contains `"Change <id> so that it agrees with the choice"`.
  - `test_the_item_reaches_the_grandparent`: a low-level TDD question whose B names an FRD requirement; the thread is on the FRD.
  - `test_the_portal_reply_of_an_option_raises_the_same_item`: reply = option B's line text.
  - `test_none_found_and_free_text_raise_nothing`.
  - `test_a_conflict_with_no_known_id_is_one_item_on_the_question`: Conflicts names `REQ-ACME-999` (no such item) and a migration; one local item on the question's section, note ends with `"Change the design or the code rule, or ask ianynchen to choose again."`
  - `test_an_id_of_this_document_is_a_local_item`: B's Conflicts names an item of the same document; the item is local, anchored on it.
  - `test_rejecting_the_suggestion_withdraws_the_items`.
  - `test_a_second_answer_run_raises_no_duplicate`.
- [ ] **Step 2: Run them to verify they fail.** Expected: FAIL (no item raised).
- [ ] **Step 3: Implement** `_chosen_conflicts` and the call in `submit`.
- [ ] **Step 4: Run** the new tests, `test_answer_slice.py`, `test_design_runner.py`, `test_low_level_design_runner.py`. Expected: PASS.
- [ ] **Step 5: Docs:** research.md §17 point 2 says that the prompt rule did not catch a conflict that the user chose knowingly (live check 2026-12-02); new §18 states this rule (the spec's design, short); CHANGELOG entry under Added.
- [ ] **Step 6: Gate and commit:** `env -u MERIDIAN_TEST_DSN scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files > log2 2>&1 && git add <explicit paths> && git commit -m "feat: a chosen option that breaks a requirement raises an item where it lives (research.md §18)"`.
