# Slice 3c: Cross-cutting Concerns, and prompt versions — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The high-level TDD covers each quality area: the decide rounds ask the areas that have a real choice, design details writes one entry for each of the 12 areas, a code check makes all 12 required for Ratify, and the review judges them. In the same PR, each prompt file gets frontmatter and each run records the hash of each prompt file it used.

**Architecture:** A generic declaration feature: a tag field may take its values from the quality areas (`values_from: quality_areas`) and may be `covers: true` (every value must appear; a completeness finding). Declaration v14 adds the TDD section `cross-cutting-concerns` and the criterion `cross-cutting`. The design-details verb owns the new section; the round prompt walks the areas at level 4. Separately, the prompt loader strips frontmatter and records `{file: hash}` in a per-run context variable that `_attempts` writes to `usage["prompts"]`.

**Tech Stack:** Python 3.13, pydantic, psycopg (Postgres), pytest; Tradewind engine.

**Spec:** `docs/components/review-fitness.md` §2 and §2a (§2a wins where they differ), §3; `docs/components/prompt-versions.md`. Owner rulings of 2026-11-25: B (the rounds ask the areas), prompt record per file (C).

## Global Constraints

- Every prompt text is in ASD-STE100 style, as the existing prompts; no word from `tests/unit/test_prompt_domains.py`'s guard list in any prompt or generated criteria text.
- A merged declaration file is never edited: v14 is a new file, pinned in `test_declaration_freeze.py`.
- Live model runs and evals stay out of CI and out of `scripts/check.sh`.
- A question is not yes or no: options (2 or 3, and "do nothing" when reasonable), each with pros and cons; stakes with the cost to reverse; a recommendation with its reason and what it gives up.
- An area entry is the mechanism at the level of the whole design, or "Not affected: <reason>". It does not restate an NFR Conformance "how".
- Gate: run `scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files` before each commit.

## Review Focus

1. An old TDD (v13) saved again becomes v14 and must get a `missing`/completeness finding for the new section, and it must not crash the checks (Task 2 test on a v13-shaped content under v14).
2. A `covers` tag check must report each missing area by id, and an area listed twice must be a finding (Task 1 tests).
3. A cached verb or a prompt read in `start_*` must still be in each run's `usage["prompts"]` (Task 4: two design runs in sequence on one runner both record `design.md` and `revise-system.md`).
4. The frontmatter must never reach the model: every `_text` result starts with the body (Task 4 test over every prompt file).

---

### Task 1: Tags that take the quality areas and cover them

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`Field`: `values_from`, `covers` on tags; `Declaration`: fill the values)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (a `tag-uncovered` finding; add it to `COMPLETENESS_CODES`)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/instructions.py` (the line that tells the author every value must appear)
- Test: `packages/meridian-core/tests/unit/test_docmodel_model.py` (or the file that tests `Field` validation today), `tests/unit/test_docmodel_checks.py` (or the file that tests `ref-uncovered`)

**Interfaces:**
- Produces: `Field.values_from: Literal["quality_areas"] | None = None`. **Owner ruling A:** the loader (`application/docmodel/loader.py`, `parse_declaration`, before `model_validate`; the same bridge as `_inject_ids`) fills a tag's `values` from the raw `quality_areas` ids, in their declared order. The loader refuses, on the raw input, a tag with both `values` and `values_from`, and a `values_from` with no declared areas. The models are frozen and `Field._structural` needs `values` on a tag, so the model itself does not fill them; `Field` accepts a tag that has both `values_from` and the filled `values`.
- Produces: `covers: true` is valid on a `tag` (as on a `ref`). The save check gives one `tag-uncovered` finding for each value that no item of the section names, with the section id and a message that names the value, for example `area 'cost' has no entry`. `tag-uncovered` is in `COMPLETENESS_CODES`.
- A value named by two items of the same section is a finding too (`tag-duplicate`, not a completeness code).

- [ ] **Step 1: Write the failing tests.** Field: `values_from` without areas fails to load; `values` and `values_from` together fail; `covers` on a `text` still fails. Checks: a list section with a `covers` tag that names 11 of 12 values gives exactly one `tag-uncovered`; 12 of 12 gives none; a value twice gives `tag-duplicate`. Use a small test declaration (the pattern of the existing checks tests), not v14.
- [ ] **Step 2: Run** the two test files — Expected: FAIL.
- [ ] **Step 3: Implement.** Keep the existing `ref` covers path as it is; add the tag path next to it. Read the existing `_uncovered` and the `referenced` map before you write a second map; reuse the pattern. `_uncovered` runs only when `prefix_ok` (`checks.py` near line 233); the tag check does not use ids, so it runs outside that condition.
- [ ] **Step 4: Run** `uv run pytest packages/meridian-core/tests/unit -q` — Expected: PASS.
- [ ] **Step 5: Gate and commit** `feat(docmodel): a tag can take the quality areas and cover them`.

### Task 2: Declaration v14

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v14.yaml` (copy of v13)
- Create: `packages/meridian-core/tests/unit/test_docmodel_v14.py`
- Modify: `packages/meridian-core/tests/unit/test_docmodel_v13.py` (`D = load_declaration(13)`; rename the "is the default" test), `test_declaration_freeze.py` (PIN 14), `tests/unit/test_docmodel_v1.py` (14 → 15), `tests/unit/test_docmodel_v4.py:11` (add 14), `apps/meridian-cli/tests/test_docmodel_show_cli.py` (14 → 15). Grep for other version lists (`available_versions`, `== 13`) and update them.

**Interfaces:**
- Produces: `load_declaration()` is v14. TDD section `cross-cutting-concerns`, after `nfr-conformance`:

```yaml
      - id: cross-cutting-concerns
        title: Cross-cutting Concerns
        part: structured
        required: true
        guidance: "One entry for each quality area: the mechanism at the level of the whole design, and the components that carry it, or 'Not affected: <reason>'."
        holds: list
        item:
          fields:
            - {name: area, type: tag, values_from: quality_areas, required: true, covers: true}
            - {name: entry, type: text, required: true}
            - {name: components, type: ref, to: components, many: true, required: false}
```

- Produces: TDD criterion, after `fits`:
  `{id: cross-cutting, areas: true, question: "Is each area's entry sound for this design: does the named decision or component really carry it, and is each 'Not affected' reason true? Do not raise again a finding that another criterion already raised."}`

- [ ] **Step 1: Write the failing test** `test_docmodel_v14.py`: v14 is the default; v14 differs from v13 only by the new section and the new criterion (dump both, pop the listed parts, assert equal; the pattern of `test_docmodel_v13.py`); the `area` tag's values equal the 12 area ids in order; a TDD content in the v13 shape (no new section), checked under v14, gives a completeness finding for the section and does not raise.
- [ ] **Step 2: Run** it — Expected: FAIL.
- [ ] **Step 3: Write `v14.yaml`** as above.
- [ ] **Step 4: Update the version plumbing** (check that `apps/meridian-cli/tests/test_docmodel_show_cli.py` passes: `docmodel show` prints `values_from` and the filled values) and run `uv run pytest packages/meridian-core/tests apps/meridian-cli/tests -q` against the test DB as the gate does — Expected: PASS. Fixtures that build a full TDD (for example `ratified_tdd`, `test_tdd_ratify.py`) now need 12 area entries: add one shared helper that writes them, and use it.
- [ ] **Step 5: Gate and commit** `feat: declaration v14 (TDD Cross-cutting Concerns)`.

### Task 3: The rounds ask the areas; design details writes the entries

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (`_VERB_SECTIONS["design-details"]` gets `cross-cutting-concerns`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/design.md`, `design-details.md`
- Modify: `packages/meridian-core/src/meridian/application/docmodel/instructions.py` (`review_criteria_part(drafting=True)`: the area text for a type that has a `covers` area tag)
- Test: `packages/meridian-core/tests/unit/test_prompts_decide_first.py`, `tests/unit/test_docmodel_instructions.py`, `tests/integration/test_design_runner.py`

**Interfaces:**
- Consumes: Task 2's section and criterion.
- `design.md`, level 4 of "High level first": add "At level 4, walk the quality areas of the criteria. Ask an area as a normal question only when two reasonable owners could pick differently and the size test says it matters. Example: 'How long are uploaded files kept after the import?' An area with one clear answer is one of your calls. Do not ask an area that the design does not touch."
- `design-details.md`: the first line and the list name Cross-cutting Concerns; add: "In Cross-cutting Concerns, add one entry for each quality area. Take the mechanism from the decided Design Decisions and the components, and name the components that carry it. When the design does not touch an area, write 'Not affected: <reason>'. When an area needs a choice that no decision answers, raise a question item on Design Decisions and write no entry for that area. The owner's answer to that item starts an answer run, which writes the Design Decision and the area's entry." Keep the NFR Conformance line; add: "An area entry does not repeat an NFR Conformance 'how'."
- Drafting text: when the type has a section whose tag is `values_from: quality_areas` and `covers`, the area line in drafting mode is "The decide rounds ask an area with a real choice as a normal question. Design details writes one entry for each area." The PRD text stays as it is.

- [ ] **Step 1: Write the failing tests**: the prompt text tests for both prompts (the key sentences above); the drafting text for `tdd` and the unchanged text for `prd`; a design-details run (fake engine) whose suggestion writes the 12 entries succeeds, and one that writes Cross-cutting Concerns in a `design` run is repaired (the existing design-scope pattern); an answer run (`start_answer` on a design-details question item, fake engine) may write the Design Decision and the area entry in one suggestion.
- [ ] **Step 2: Run** them — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the meridian-core tests — Expected: PASS.
- [ ] **Step 5: Gate and commit** `feat: the rounds ask the areas; design details writes Cross-cutting Concerns`.

### Task 4: Prompt frontmatter and the per-run prompt record

**Files:**
- Modify: all 41 files in `packages/meridian-core/src/meridian/application/assistants/prompts/*.md` (frontmatter)
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` (`_text` strips and records; the 7 constants become functions)
- Modify: `runner.py` (`_attempts` starts the recorder and writes `usage["prompts"]`), `lookups.py`, and every caller of the 7 constants (grep `STE_SYSTEM|PRD_DRAFT_SYSTEM|REVISE_SYSTEM|REVIEW_SYSTEM|EXTRACT_SYSTEM|DECISIONS_SYSTEM|LOOKUP_SYSTEM`, about 60 uses, most in tests)
- Test: `packages/meridian-core/tests/unit/test_prompts.py`, `tests/integration/test_design_runner.py` (or the runner test that already checks `usage`)

**Interfaces:**
- Frontmatter (spec `prompt-versions.md` §1): `description` (one or two STE sentences, from what the file does), `version: 1`, `updated:` the date of the file's last commit (`git log -1 --format=%cs -- <file>`). There are 41 prompt files; the tests iterate over the directory, not a count.
- `_text(name)` is cached per file (body and `sha256(body)[:12]`); it returns the body only (no frontmatter, `rstrip("\n")` as today). Each call, cached or not, sets `record[name] = hash` when a record is open.
- The record: a `contextvars.ContextVar[dict[str, str] | None]`. `open_prompt_record() -> dict[str, str]` sets a new empty dict and returns it.
- **Owner design (2026-11-25):**
  1. Each `start_*` of `DraftRunner` (prd_draft, revise, details, describe, options, design, design_details, low_level_design, decisions, extract, answer, review, lookup; grep `async def start_`) calls `open_prompt_record()` on its first line. Prompts read in `start_*` (the notes) are recorded there; the task that `_schedule` creates copies the context and so writes to the same dict.
  2. `_Verb` gets `prompts: Mapping[str, str]`: the files read while the verb was built. Build each `_Verb` (in `__init__` and in `_verb`) inside a fresh record and store it. The 7 constants become cached functions (`STE_SYSTEM` → `ste_system()`, and so on) so that a build reads, and records, them.
  3. `_attempts`, before the first turn: `record.update(verb.prompts)` and `ste_system()`'s file, then `usage["prompts"] = record` (the live dict). `submit` and `_fail` save `usage`, so the saved list includes retry and repair prompts read later.
  4. `run_lookup` builds its verb in the task: it uses the record that `start_lookup` opened.
- [ ] **Step 1: Write the failing tests**: every prompt file has the three fields and `_text` of it does not start with `---`; a change to the frontmatter only does not change the hash; **for each verb** (parametrized, fake engine), a run records `ste.md`, its system file and its main prompt file (for example a design run records `design.md` and `revise-system.md`); **two design runs in sequence on one runner** both record `design.md` and `revise-system.md` (the verb cache must not hide them); a run with a repair turn records `repair.md` (or the verb's repair file); a failed run also has `usage["prompts"]`.
- [ ] **Step 2: Run** them — Expected: FAIL.
- [ ] **Step 3: Implement.** Write the 41 descriptions from each file's text; keep them short and in STE.
- [ ] **Step 4: Run** the meridian-core tests — Expected: PASS.
- [ ] **Step 5: Gate and commit** `feat: prompt frontmatter; each run records the prompt files it used`.

### Task 5: Docs

**Files:** `CHANGELOG.md` (Unreleased: v14, Cross-cutting Concerns, prompt record), `docs/components/high-level-tdd.md` (the new section and who writes it), `docs/components/review-fitness.md` §6 (mark slice 3c built), `docs/components/tdd-decide-first.md` §8 (3c done), `RUNBOOK.md` if it lists the TDD sections or the run `usage` keys.

- [ ] **Step 1:** Update them. **Step 2:** Gate and commit `docs: slice 3c and prompt versions`.

### Task 6: Eval, by hand (not CI; cap: 10 model runs in total)

- [ ] **Step 1: TDD fixture.** From the drive 2 TDD (`3f1ee36b-…` in the trial DB), on a copy: one live design-details run writes the section (1 run). Check that it wrote 12 entries.
- [ ] **Step 2: Plant defects** in the fixture (spec §5): an area marked "Not affected" with a false reason (privacy: "no personal data", while the import keeps document text), an entry that names a component that does not carry it, and a flow with no failure handling. Keep a clean copy.
- [ ] **Step 3: Review eval**, v14, on the planted and the clean copy (2 to 4 runs): count the planted defects found, the noise on the clean copy, and findings that question given input.
- [ ] **Step 4:** Record the results in `packages/meridian-core/evals/README.md`, with `usage["prompts"]` of the runs, and commit.
