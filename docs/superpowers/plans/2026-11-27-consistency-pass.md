# The consistency pass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On the owner's Review of a low-level TDD, run one cheap pass that finds the blocks the
round's accepted changes made stale, and offer one fix suggestion before the review.

**Architecture:** A new run verb `consistency` (text output, parsed by code) chained before the
review in `DraftRunner.start_review`, as the builder pass is. When it names blocks, code starts
a `revise` run with a code-written note and a fix scope (replace only the named blocks, raise no
item). Accepting that run's suggestion starts the review.

**Tech Stack:** Python 3.13, asyncio, Postgres (yoyo migrations), pytest with the scripted
`FakeEngine`, TypeScript (vitest) for one web helper.

**Spec:** `docs/components/consistency-pass.md`

## Global Constraints

- Low-level TDD only. Every other document type reviews as today.
- The pass output is one text field (`{"records": string}`): never an array of objects (MERIDIAN-86).
- Records: `BLOCK:`, `TEXT:`, `WHY:`; or `NONE`. Markdown around a label and label case are allowed (as `_RECORD_LABEL`).
- The pass runs only when: the document has a succeeded review (any scope); the latest revision differs from that review's base revision in at least one block (`service.changed_since`); no `consistency` run started since that review started.
- A failed pass (any reason) never blocks the review: code starts the review.
- The fix may only `replace` a named block: an insert, a delete, or a replace of another block is finding `consistency-outside`; any review item from the model is finding `consistency-item` (the runner's own tool-limit item is allowed).
- The fix run's usage holds `consistency_fix: {"blocks": [block ids], "pass_run": "<run id>"}`; the pass run's usage holds `consistency: {"stale": [labels], "changed": n}`.
- Accepting a suggestion whose run usage has `consistency_fix` starts the review when a review request is open and no review run started after that fix run started.
- `[agents] consistency_pass` (bool, default `true`); `false` turns the pass off.
- Verb `consistency`: no tools, no web, the time cap of every run.
- Prompt files carry frontmatter `description`, `version: 1`, `updated: 2026-11-27`, `hash` (the gate test gives the value). ASD-STE100 wording; examples from another domain.

## Review Focus

- The owner presses Review while the fix suggestion still waits: the review runs (the pass does not run twice). Test in Task 4.
- The owner accepts an ordinary answer suggestion: no review starts. Test in Task 4.
- The pass names a label that is not a block, or a block the round changed: a repair turn, not a stored record. Test in Task 2.
- The fix run tries an insert after a named block: refused as `consistency-outside`. Test in Task 4.
- The switch is off, or the round changed nothing (owner pressed Review twice): the review runs at once with no pass. Test in Task 3.

---

### Task 1: The verb, the switch and the web label

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0022-consistency-verb.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`RUN_VERBS`; `MeridianConfig.consistency_pass: bool = True`; read `[agents] consistency_pass`, a bool, else `ConfigError`)
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (pass `consistency_pass=config.consistency_pass` to `DraftRunner`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` (`DraftRunner.__init__(..., consistency_pass: bool = True)` stored as `self._consistency_pass`)
- Modify: `apps/meridian-web/src/lib/runStatus.ts` (`WORDS.consistency = ["checking the round's changes against the document", "consistency pass"]`; `keepsPolling` true for `verb === "consistency"` as for `builder`)
- Test: `apps/meridian-cli/tests/test_config.py`, `apps/meridian-web/src/lib/runStatus.test.ts`, the migration test pattern of `packages/meridian-core/tests/integration/test_two_ratings_migration.py`

**Interfaces:**
- Produces: run verb `"consistency"` accepted by the store; `DraftRunner(consistency_pass=...)`; `MeridianConfig.consistency_pass`.

- [ ] **Step 1: Write the failing tests**
  - `test_consistency_pass_defaults_to_true_and_reads_false` (config): no key → `True`; `consistency_pass = false` → `False`; `consistency_pass = "no"` → `ConfigError` naming `[agents] consistency_pass`.
  - `test_a_consistency_verb_table_is_accepted` (config): `[agents.verbs.consistency] time_cap_seconds = 600` loads.
  - `test_the_store_records_a_consistency_run` (integration): `service.start_run(doc_id, "consistency", rev_id)` succeeds after migrating.
  - `runStatus.test.ts`: `runStatusText(run("running", { verb: "consistency" }))` is `"The agent is checking the round's changes against the document…"`; `keepsPolling(run("succeeded", { verb: "consistency" }))` is `true`.
- [ ] **Step 2: Run them; they fail.** `uv run --all-packages pytest apps/meridian-cli/tests/test_config.py -q` and `npm --prefix apps/meridian-web test -- runStatus`.
- [ ] **Step 3: Implement.** The migration copies `0020-builder-verb.py`, with `__depends__ = {"0021-engine-revision"}` and `_OLD` holding every verb of 0020 plus `'builder'`; the step adds `'consistency'`.
- [ ] **Step 4: Run the tests; they pass.**
- [ ] **Step 5: Commit** (`feat: the consistency verb and its switch`).

### Task 2: The prompts and the parser

**Files:**
- Create: `prompts/consistency-system.md`, `prompts/consistency.md` (placeholders `$changes`, `$document`, `$labels`), `prompts/consistency-retry.md` (`$reason`), `prompts/consistency-repair.md` (`$findings`), `prompts/consistency-fix.md` (`$records`) under `packages/meridian-core/src/meridian/application/assistants/prompts/`
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py`
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py`
- Test: `packages/meridian-core/tests/unit/test_consistency_records.py`, `packages/meridian-core/tests/unit/test_prompts.py` (hash test covers the new files)

**Interfaces:**
- Produces (prompts): `consistency_system() -> str`, `consistency_prompt(changes: str, document: str, labels: str) -> str`, `consistency_retry_prompt(reason: str) -> str`, `consistency_repair_prompt(findings: list[DocFinding]) -> str`, `consistency_fix_note(records: str) -> str`.
- Produces (runner): `@dataclass(frozen=True) class Stale: block_id: str; label: str; text: str; why: str`; `_CONSISTENCY_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["records"], "properties": {"records": _TEXT}}`; `_block_labels(declaration: Declaration, stored: StoredContent, ids: Mapping[str, str]) -> dict[str, str]` (label → block id: the item id when the block has one, else `"<section>: <first field value>"`, else `"<section> paragraph <n>"` for a narrative block); `_stale_records(text: str, labels: Mapping[str, str], changed: Collection[str]) -> tuple[list[Stale], list[DocFinding]]`.

- [ ] **Step 1: Write the failing tests** (`test_consistency_records.py`, labels `{"CD-ACME3-01": "b1", "internal-structure: Assembler": "b2", "IS-ACME3-04": "b3"}`, changed `{"b1"}`):
  - `test_none_means_no_stale_block`: `"NONE"` → `([], [])`; `"**NONE**"` → `([], [])`.
  - `test_records_parse_to_stale_blocks`: two records (`BLOCK: internal-structure: Assembler` / `TEXT: assemble(parts)` / `WHY: CD-ACME3-01 added fmt`, and `**Block:** IS-ACME3-04` …) → `[Stale("b2", "internal-structure: Assembler", "assemble(parts)", "CD-ACME3-01 added fmt"), Stale("b3", …)]`, no findings.
  - `test_an_unknown_label_is_a_finding`: `BLOCK: Splitter` → finding code `consistency-format`, message `"Splitter is not a block label of the list"`.
  - `test_a_changed_block_is_a_finding`: `BLOCK: CD-ACME3-01` → finding `consistency-format`, message `"CD-ACME3-01 is a block that the changes changed; name only other blocks"`.
  - `test_a_record_without_why_is_a_finding`: message `"IS-ACME3-04 has no WHY"`.
  - `test_the_same_block_twice_is_one_stale_block`: two records for b2 → one `Stale`, TEXT and WHY of both joined with a line break.
  - `test_no_record_and_no_none_is_a_finding`: `"All good."` → finding `"the output has no BLOCK: line and no NONE"`.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Write the prompt files and implement** `_stale_records` with a label regex in the style of `_RECORD_LABEL` (labels `BLOCK|TEXT|WHY`), and `_block_labels`. `consistency.md` tells the model: the changes (`$changes`), the document (`$document`), the exact labels to use (`$labels`), the task of spec §4.2, and the format; `consistency-fix.md` is the note of spec §4.3 with `$records` (one `BLOCK/TEXT/WHY` group per stale block). Set each `hash:` to the value the prompt test reports.
- [ ] **Step 4: Run the unit tests and `tests/unit/test_prompts.py`; they pass.**
- [ ] **Step 5: Commit** (`feat: the consistency prompts and the stale-block parser`).

### Task 3: The pass before the review

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py`
- Test: `packages/meridian-core/tests/integration/test_consistency_pass.py` (fixtures from `test_builder_pass.py`: `first_review`, `built`, `reviewed`; change a block with `test_tdd_ratify.add`)

**Interfaces:**
- Consumes: Task 1 verb and switch; Task 2 `_CONSISTENCY_SCHEMA`, `_stale_records`, `_block_labels`, prompt functions.
- Produces: `_latest_review(runs: Sequence[RunRow]) -> RunRow | None` (latest succeeded `review`, any scope); `consistency_due(runs: Sequence[RunRow], changed: frozenset[str]) -> bool` (module function, the three run conditions of the Global Constraints); `DraftRunner.run_consistency(self, run: RunRow) -> list[Stale] | None` (None when the run failed; on success stores the usage of the Global Constraints and marks the run succeeded); `DraftRunner._consistency_then(self, run: RunRow, sources: _Sources | None) -> RunRow` (the chain: no stale or failed → starts and runs the review as `_build_then_review` does; stale → Task 4's `_start_fix`).

- [ ] **Step 1: Write the failing tests:**
  - `test_consistency_due` (unit, in `tests/unit/test_consistency_due.py`): no review → False; changed empty → False; a consistency run started after the latest review → False; else True.
  - `test_a_second_review_with_changes_runs_the_pass_first`: first review; `add` one Risks item; Review → `started.verb == "consistency"`; script `turn({"records": "NONE"}), reviewed()` → verbs `["consistency", "review"]`, both succeeded, pass usage `consistency.stale == []`.
  - `test_the_pass_sees_the_changes_and_the_labels`: the pass prompt (`fake.sessions[i][3].prompts[0]`) holds the added Risks item's text and the label list.
  - `test_no_change_since_the_review_runs_no_pass`: Review twice with no save between → second run's verb is `review`.
  - `test_the_switch_off_runs_no_pass`: `DraftRunner(..., consistency_pass=False)` → `review`.
  - `test_a_tdd_runs_no_pass`: a TDD second review with a change → `review`.
  - `test_a_failed_pass_still_starts_the_review`: three unusable turns → pass `failed`, then the review runs and succeeds.
  - `test_a_bad_label_gets_a_repair_turn`: first turn `BLOCK: Nothing`, second `NONE` → pass succeeded with 2 attempts; the repair prompt holds `consistency-format`.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement.** In `start_review`, after the builder branch: for a `low-level-tdd`, when `self._consistency_pass` and `consistency_due(runs, await self._service.changed_since(doc, latest_review.base_revision_id))`, start a `consistency` run on the latest revision and schedule `_consistency_then`. `run_consistency` uses `_attempts` with no sources and no web; its first prompt renders the changes (each changed block before and after, as JSON, named by its label; a removed block "removed", an added block "added") and `render_markdown` of the latest revision.
- [ ] **Step 4: Run them; they pass.** Also run `tests/integration/test_builder_pass.py` and `test_narrow_review.py` (no change in behaviour).
- [ ] **Step 5: Commit** (`feat: the consistency pass runs before a low-level review`).

### Task 4: The fix, and the review after its Accept

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py`
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py` (the `/suggestions/{suggestion_id}/accept` route)
- Test: `packages/meridian-core/tests/integration/test_consistency_pass.py`, `apps/meridian-api/tests/test_consistency.py`

**Interfaces:**
- Consumes: Task 3 chain and `Stale`.
- Produces: `DraftRunner._start_fix(self, document_id: UUID, stale: Sequence[Stale], pass_run: RunRow) -> RunRow` (a `revise` run, note `consistency_fix_note(...)`, scope `fix = frozenset(s.block_id for s in stale)`); `run_revise(..., fix: frozenset[str] | None = None)` adds the two checks of the Global Constraints and the `consistency_fix` usage; `DraftRunner.review_after_fix(self, suggestion_id: UUID) -> RunRow | None`.

- [ ] **Step 1: Write the failing tests:**
  - `test_stale_blocks_start_a_fix_run`: pass names one block → a `revise` run with no item; its note holds the BLOCK, TEXT and WHY; its suggestion replaces that block; usage `consistency_fix.blocks == [that block id]`; no review run yet; the review request is still open.
  - `test_the_fix_may_not_insert_or_change_another_block`: fix turn 1 inserts after the named block → repair with `consistency-outside`; turn 2 replaces only the named block → succeeded.
  - `test_the_fix_raises_no_item`: fix turn 1 has a review item → repair with `consistency-item`.
  - `test_accepting_the_fix_starts_the_review`: `accept_suggestion` then `review_after_fix(id)` → a `review` run, and no second `consistency` run.
  - `test_review_while_the_fix_waits_runs_the_review`: Review with the fix still waiting → verb `review`; then accepting the fix → `review_after_fix` returns None.
  - `test_accepting_an_answer_suggestion_starts_no_review`: `review_after_fix` on an answer run's suggestion → None.
  - API `test_accept_of_a_fix_suggestion_starts_the_review` (`apps/meridian-api/tests/test_consistency.py`): `POST /suggestions/{id}/accept` returns as today and a `review` run is running or done after it.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement.** `review_after_fix`: the suggestion's run usage has `consistency_fix`, an open review request exists, and no `review` run started after the fix run started → `start_review`; else None. The API route calls it after a successful accept and ignores `RunInProgress`.
- [ ] **Step 4: Run them; they pass.**
- [ ] **Step 5: Commit** (`feat: the consistency fix and the review after its Accept`).

### Task 5: Docs

**Files:**
- Modify: `CHANGELOG.md` (Added: the consistency pass, low-level TDD only, `[agents] consistency_pass`, migration 0022)
- Modify: `docs/components/consistency-pass.md` (add "## Built" with the commits and anything the build settled)
- Modify: `docs/RUNBOOK.md` (the config key next to the other `[agents]` keys)

- [ ] **Step 1: Write the three entries.**
- [ ] **Step 2: Run the full gate:** `env -u MERIDIAN_TEST_DSN scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files`; it passes.
- [ ] **Step 3: Commit** (`docs: the consistency pass is built`).
