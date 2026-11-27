# Design Review Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the TDD and low-level TDD loop converge with fewer, truer items: runs see slices,
Details is split, contracts and flows are structured, writing runs and reviews check coherence
groups, a stop rule ends the reviews, a builder pass finds planner questions early, and claims,
cites and quotes are checked by code.

**Architecture:** Code builds a ref graph of the stored content (`item_graph`). The slice, the
coherence groups, the narrow re-check and the changed set all read that one graph. Each new model
answer that code needs (`coherence`, `the calls-list group check (Task 11b)`, `builder_sort`, `claims`) is a list in the
output schema, one entry per entry that code listed, checked like `evidence_checks` today. Phases
and scopes come from the document state, as `_design_phase` does.

**Tech Stack:** Python 3.13, pydantic, asyncio, PostgreSQL (yoyo migrations), FastAPI, Next.js
(web), pytest with the fake engine of `tests/integration/test_draft_runner.py`.

**Spec:** `docs/components/design-review-loop.md` (with the owner rulings R1–R6 of 2026-11-27 at its
top: R1 B + the `rationale` rename, R2 B (operations are a nested list of records), R3 A, R4 C,
R5 A, R6 A).

## Global Constraints

- Ratings are `blocking` and `advisory` only.
- Every prompt `.md` keeps its frontmatter; `hash:` matches the body; ASD-STE100 style; examples
  from another domain than the PRD-import fixture.
- Migrations: yoyo, the `meridian` set, with rollback steps. Ids: `0018` `agent_run.item_id`,
  `0019` `review_request.reason` gains `full`, `0020` the verb `builder`.
- Tests: never use the `meridian-test-pg` container or any existing container; gate:
  `env -u MERIDIAN_TEST_DSN scripts/check.sh > log 2>&1 && uvx pre-commit run --all-files`.
- No live model runs in tests or the gate.
- Gates, phases, scopes and states are decided by code; the model only where code cannot.
- Each model answer that code lists (coherence groups, decision pairs, builder questions, claims,
  evidence markers) needs one entry in the output; a missing entry is a repair finding.
- One item for each answer run. No batch answer run.
- Reuse `_design_phase`, `_phase_verb`, `_check_scope`, `_phase_missing`, `_after`, `quoted`,
  `check_evidence`, `render_markdown`, `_markers`; do not add a second mechanism for one job.
- Declaration v15 is edited in place (not merged). Every schema-describing file changes with it
  (GUIDELINES §5.1): `v15.yaml`, `schema.py`, `instructions.py` output, the prompts, the specs.
- Config defaults: `[agents] prompt_chars = 300000`, `[agents] read_chars = 300000`.
- An operation is referenced as `<contract id>.<operation name>` (`CON-PRI-06.add_failed_cleanups`);
  an operation name matches `[a-z][a-z0-9_]*`. Every such reference is checked by code.
- New finding codes are kebab-case and named in the spec.
- Gate and commit are chained: `<gate> && git add … && git commit …`. No push.

## Review Focus

- An answer run on an item on a section header of a section with no item ids (Risks): the full
  set is the whole section, and the outline of other sections still renders. Test in Task 4.
- An item whose messages name a parent item (`CON-PRI-05` in a low-level item): that block goes
  to the parent part in full, and the scope check does not treat it as a child block. Test in
  Task 4.
- An owner's hand edit between a full review and a narrow re-check (no suggestion): the changed
  set holds it through the item hashes. Test in Task 13.
- Ratify right after a review that attached markers: the page reads the new revision seq, and
  Ratify on it passes the gate (the attach opens no review request). Test in Task 16.
- A quote with folded white space or emphasis marks: `quoted` normalizes it and the finding
  stays blocking. Test in Task 17.

---

### Task 1: The ref graph

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/graph.py`
- Modify: `packages/meridian-core/src/meridian/application/docmodel/__init__.py` (export)
- Test: `packages/meridian-core/tests/unit/test_item_graph.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class ItemGraph: names: Mapping[str, frozenset[str]]; named_by: Mapping[str, frozenset[str]]; ids: Mapping[str, str]` (block ids as nodes; `ids` maps item id to block id, the ancestors' items included)
  - `ItemGraph.hop(self, blocks: Collection[str]) -> frozenset[str]` (the blocks, plus each block they name and each block that names them)
  - `item_graph(declaration: Declaration, stored: StoredContent, ancestors: Mapping[str, StoredContent] | None = None) -> ItemGraph`

- [ ] **Step 1: Write the failing tests**

```python
def test_a_ref_field_is_an_edge():
    g = item_graph(DECL, lltdd_fixture())
    assert g.ids["CD-PRI4-02"] in g.names[g.ids["IS-PRI4-53"]]

def test_an_id_in_a_text_field_is_an_edge():
    g = item_graph(DECL, lltdd_fixture())  # IS-PRI4-53 expected: "... EH-PRI4-17 ..."
    assert g.ids["EH-PRI4-17"] in g.names[g.ids["IS-PRI4-53"]]
    assert g.ids["IS-PRI4-53"] in g.named_by[g.ids["EH-PRI4-17"]]

def test_a_prefix_of_an_id_is_not_an_edge():
    g = item_graph(DECL, content_with_text("see CON-PRI-0 and CON-PRI-05x"))
    assert g.names[...] == frozenset()

def test_an_ancestor_item_is_a_node():
    g = item_graph(DECL, lltdd_fixture(), {"tdd": tdd_fixture()})
    assert g.ids["CON-PRI-05"] in g.names[g.ids["CD-PRI4-02"]]

def test_an_operation_reference_is_an_edge_to_its_contract():
    g = item_graph(DECL, tdd_fixture())  # FLOW-PRI-02 uses: CON-PRI-06.add_failed_cleanups
    assert g.ids["CON-PRI-06"] in g.names[g.ids["FLOW-PRI-02"]]

def test_hop_is_one_step_both_ways():
    g = item_graph(DECL, lltdd_fixture())
    assert g.hop({g.ids["EH-PRI4-17"]}) >= {g.ids["EH-PRI4-17"], g.ids["IS-PRI4-53"]}
```

- [ ] **Step 2: Run them to verify they fail** — `uv run pytest packages/meridian-core/tests/unit/test_item_graph.py -v`; Expected: FAIL (import error).
- [ ] **Step 3: Implement `item_graph`** — ref fields from the declaration's `Field.type == "ref"`; text ids by one regex built from the id patterns of the type and its ancestors (`\b<ID>\b`, matched against `ids` keys); narrative blocks are nodes too.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `<gate> && git add … && git commit -m "feat: the ref graph of a document and its ancestors"`

### Task 2: The outline render and the size rule

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/render.py`
- Create: `packages/meridian-core/src/meridian/application/assistants/budget.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/config.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`, `packages/meridian-core/src/meridian/application/assistants/runner.py` (`DraftRunner.__init__`)
- Test: `packages/meridian-core/tests/unit/test_authoring_render.py`, `packages/meridian-core/tests/unit/test_prompt_budget.py`, the CLI config tests

**Interfaces:**
- Produces:
  - `render_markdown(declaration, title, stored, layer="authored", *, full: Collection[str] | None = None) -> str` — `None`: every block in full (today's output, unchanged); else a block outside `full` renders as `- id: <id>; <first field>: <first 100 chars>…` after its marker (a narrative block: its first 100 chars).
  - `fit(parts: Sequence[tuple[str, str | None]], budget: int) -> tuple[list[str], bool]` — parts in reduction order, each `(full, reduced or None)`; replaces `full` by `reduced` part by part until the total length fits; returns the texts in input order and whether it fits.
  - `DraftRunner(..., prompt_chars: int = 300_000, read_chars: int = 300_000)`; `AgentsConfig.prompt_chars`, `AgentsConfig.read_chars` (positive int; `ConfigError("[agents] prompt_chars: a positive integer is required")`).

- [ ] **Step 1: Write the failing tests**

```python
def test_a_block_outside_full_is_one_outline_line():
    md = render_markdown(DECL, "T", lltdd_fixture(), full={block_of("CD-PRI4-02")})
    assert "- id: DD-PRI4-13; question: " in md and "rationale:" not in line_of(md, "DD-PRI4-13")
    assert "contract: CON-PRI-05" in line_of(md, "CD-PRI4-02")

def test_full_none_is_todays_render():
    assert render_markdown(DECL, "T", s) == render_markdown(DECL, "T", s, full=None)

def test_fit_reduces_in_order_until_it_fits():
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 60)
    assert texts == ["a", "b", "c" * 50] and ok
    texts, ok = fit([("a" * 50, "a"), ("b" * 50, "b"), ("c" * 50, None)], 110)
    assert texts == ["a", "b" * 50, "c" * 50] and ok

def test_fit_reports_over_budget():
    assert fit([("c" * 50, None)], 10) == (["c" * 50], False)
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** the `full` parameter, `fit`, and the two config keys passed through `serve.py` to `DraftRunner`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: outline render and the prompt size rule"`

### Task 3: The read budget and the `read_items` tool

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/sources.py` (`SourceReads`)
- Create: `packages/meridian-core/src/meridian/application/assistants/item_reads.py`
- Modify: `runner.py` (`_attempts` gets `extra_tools`; the tool-limit item also when `budget_reached`)
- Test: `packages/meridian-core/tests/unit/test_sources.py`, `packages/meridian-core/tests/unit/test_item_reads.py`

**Interfaces:**
- Produces:
  - `SourceReads(..., read_chars: int | None = None)`; `SourceReads.budget_reached: bool`; after the budget each read returns `"the read budget is used; write your answer now"`.
  - `class ItemReads: __init__(self, declaration: Declaration, title: str, stored: StoredContent, ancestors: Mapping[str, StoredContent]); seen: set[str]; async def read_items(self, ids: list[str]) -> str; def tool(self) -> EngineTool` — ids may be item ids or block ids; unknown ids are named in the answer; `seen` holds the block ids returned.
  - `DraftRunner._attempts(run, first_prompt, submit, sources=None, web=None, extra_tools: Sequence[EngineTool] = ())`

- [ ] **Step 1: Write the failing tests** — `test_a_read_after_the_budget_is_refused` (two reads of 20 chars with `read_chars=30`: the second answers the budget text, `budget_reached` true); `test_read_items_returns_full_text_and_records_the_block`; `test_read_items_names_an_unknown_id`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; `_attempts` gives `sources.tools() + extra_tools`; `run_revise` and `run_review` add the tool-limit item when `session.tool_limit_reached or reads.budget_reached`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: read budget and the read_items tool"`

### Task 4: An answer run sees a slice

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0018-run-item.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (`RunRow.item_id`), `packages/meridian-core/src/meridian/adapters/store/store.py` (`start_run`), `service.py` (`start_run`), `runner.py` (`start_answer`, `run_revise`)
- Modify: `prompts/revise.md`, `prompts/revise-answer.md`
- Test: `packages/meridian-core/tests/integration/test_answer_slice.py`, `packages/meridian-core/tests/unit/test_answer_slice.py`

**Interfaces:**
- Consumes: `item_graph`, `ItemGraph.hop` (Task 1); `render_markdown(full=)`, `fit` (Task 2); `ItemReads` (Task 3).
- Produces:
  - `AuthoringService.start_run(document_id, verb, base_revision_id, item_id: UUID | None = None) -> RunRow`; `RunRow.item_id: UUID | None`
  - `_answer_full_set(graph: ItemGraph, stored: StoredContent, thread: ThreadRow, messages: Sequence[ThreadMessageRow]) -> frozenset[str]` (rules 1–3 of spec §1)
  - `_ALWAYS_FULL = ("non-goals", "constraints-assumptions", "nfrs", "feature-nfrs")` (ancestor sections in full)
  - `_unseen(changes: Sequence[Mapping[str, object]], allowed: Collection[str]) -> list[DocFinding]` — code `answer-unseen`, message `"read <id> with read_items before you change it"`

- [ ] **Step 1: Write the failing tests**

```python
def test_full_set_holds_the_block_its_named_items_and_one_hop(): ...
def test_full_set_of_a_header_item_is_the_whole_section():  # Risks, no item ids
    assert _answer_full_set(g, s, header_thread("risks"), []) >= all_blocks(s, "risks")
async def test_the_first_prompt_has_the_slice_and_outline_lines(service): ...
async def test_a_replace_of_an_outline_block_is_answer_unseen(service):
    # scripted turn 1: replace DD-PRI4-17's block -> repair with "answer-unseen"
async def test_the_same_replace_after_read_items_passes(service): ...
async def test_a_parent_item_named_in_the_messages_is_in_the_parent_part(service):
    # "CON-PRI-05" in a reply: its full text is in the parent part; no answer-unseen for it
async def test_the_items_part_holds_only_the_item_and_open_items_of_the_full_set(service): ...
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — migration with rollback (`DROP COLUMN item_id`); `start_answer` passes `thread.id`; `run_revise` with `run.item_id` builds the slice and the reduced parts, runs `fit`, adds the `ItemReads` tool, and checks `_unseen` before `submit_suggestions`. Prompts: say the document part is a slice, an outline line is not the full text, and `read_items` gives it; `revise-answer.md` adds "Change only a block that you have in full text."
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: an answer run sees a slice of the document"`

### Task 4b: Every agent limit is configurable, with a no-limit option (owner ruling)

**Files:** `apps/meridian-cli/src/meridian/adapters/cli/config.py` (MeridianConfig, `_positive`), `serve.py`,
`packages/meridian-core/src/meridian/application/assistants/runner.py` (`DESCRIBE_TIME_CAP`, `MAX_ATTEMPTS`,
`DraftRunner`), `tradewind_engine.py` (`TOOL_CAPS`, `TOOL_CAP`), `budget.py` (`fit`, `ReadBudget`), tests, RUNBOOK.

**Rule:** each agent limit is set in the config file; each value is a positive integer or the string `"none"`
(no limit); a key that is absent keeps today's default; any other value refuses the server start with a clear
message (`[agents] <key>: a positive integer or "none" is required`).
- `[agents]`: `time_cap_seconds` (default 1800), `tool_calls` (default: today's TOOL_CAP), `max_attempts`
  (default 3), `prompt_chars`, `read_chars` (today's defaults).
- Per verb, under the existing `[agents.verbs.<verb>]`: `time_cap_seconds`, `tool_calls`, `max_attempts`
  (today's per-verb TOOL_CAPS — describe, design, low-level-design 150 — become the shipped defaults).
- `"none"` means: no `asyncio.timeout`; no tool-call cap in `AllowOnly`; no attempt limit (the loop ends only on
  success, the time cap, or cancel); `fit` never reduces; `ReadBudget` never refuses.

**Steps:** failing tests first (config: each key accepts an int, "none", absent; refuses 0, -1, true, "fast";
per-verb override wins over `[agents]`; runner: "none" time cap gives no timeout, "none" max_attempts keeps
repairing until success in a fake engine with 5 bad turns; engine: "none" tool_calls gives no cap; fit/ReadBudget
with None never reduce/refuse). Implement. RUNBOOK: the keys, their defaults, and the risk line: with both
`max_attempts = "none"` and `time_cap_seconds = "none"`, a run whose output never passes repeats until cancelled.
Gate. Commit `feat: every agent limit is configurable, with a no-limit option`.

### Task 5: The size rule in every run's first prompt

**Files:**
- Modify: `runner.py` (`run_revise` without `item_id`, `run_review`, `_parent_markdown` gets a `full: Collection[str] | None` for the reduced form)
- Test: `packages/meridian-core/tests/integration/test_prompt_budget.py`

**Interfaces:**
- Consumes: `fit`, `render_markdown(full=)`, `item_graph`.
- Produces: `_items(threads, messages, changed, *, short: bool = False)` (`short`: a closed item keeps id, state, block and its first message cut to 200 chars).

- [ ] **Step 1: Write the failing tests** — with `prompt_chars` small: `test_closed_item_messages_go_first`, `test_grandparents_then_parent_go_to_outline`, `test_a_prompt_that_fits_is_unchanged`, `test_over_budget_logs_a_warning_and_runs` (caplog WARNING).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** the order of spec §1: items, grandparents, parent; the document is never reduced in a full review.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: the size rule for every first prompt"`

### Task 6: Split TDD Details

**Files:**
- Modify: `runner.py` (`_VERB_SECTIONS`, `_PHASE_SECTIONS`, `_details_refusal`, `run_revise` phase for `design-details`), `prompts/design.md`, `prompts/design-details.md`
- Test: `packages/meridian-core/tests/integration/test_design_runner.py`, `packages/meridian-core/tests/unit/test_low_level_phase.py`

**Interfaces:**
- Produces:
  - `_VERB_SECTIONS["design"] = ("design-summary", "components", "design-decisions", "key-flows", "contracts")` (the operations are inside Contracts, Task 7b)
  - `_VERB_SECTIONS["design-details-1"] = ("nfr-conformance", "cross-cutting-concerns", "risks", "design-decisions")`; `_VERB_SECTIONS["design-details-2"] = ("rollout", "architecture-delta")`; the key `"design-details"` is removed.
  - `_PHASE_SECTIONS["design"] = ("key-flows", "contracts")`, `_PHASE_SECTIONS["design-details-1"] = ("nfr-conformance", "cross-cutting-concerns", "risks")`, `_PHASE_SECTIONS["design-details-2"] = ("rollout", "architecture-delta")`
  - `_details_phase(structured: Mapping[str, Sequence[Mapping[str, object]]], narrative: Mapping[str, Sequence[object]]) -> Literal["details-1", "details-2"] | None` (None: refused "the details are drafted")

- [ ] **Step 1: Write the failing tests** — `test_design_without_contracts_is_design_missing`; `test_details_on_empty_cross_cutting_is_phase_1`; `test_phase_1_change_in_delta_is_design_details_1_scope`; `test_phase_2_after_phase_1`; `test_details_refused_after_phase_2`; `test_sextant_finding_only_in_phase_2`; `test_phase_2_without_rollout_is_missing` (narrative section counted by its blocks).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — the phase is read once in `first_prompt` ("Phase: details 1"); `_phase_missing` counts a narrative section by `after` narrative blocks; a details phase may raise only the Cross-cutting question item (details 1) or routed items. Prompts: `design.md` design phase writes Key Flows and Contracts; `design-details.md` has two parts by phase.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: split TDD Details into two phases by code"`

### Task 7: The `records` field type (owner ruling R2)

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`FieldType` gains `"records"`; `Field.fields: tuple[Field, ...] = ()`, `Field.key: str | None = None`)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/loader.py`, `checks.py` (item checks), `schema.py` (`_field_schema`), `instructions.py`, `packages/meridian-core/src/meridian/domain/authoring/model.py` (`canonical_form`, `item_hashes`), `normalize.py`, `packages/meridian-core/src/meridian/application/authoring/render.py` (`_item_line`, `quotable_texts`)
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx`, `apps/meridian-web/src/lib/readable.ts`, `apps/meridian-web/src/lib/edits.ts` (a records table under the item; edit rows with Add and Remove); `apps/meridian-web/src/lib/generated` (regenerate the API types)
- Test: `packages/meridian-core/tests/unit/test_docmodel_loader.py`, `test_docmodel_checks.py`, `test_docmodel_schema.py`, `test_docmodel_instructions.py`, `test_authoring_render.py`, `test_authoring_normalize.py`, `test_item_hashes.py`; `apps/meridian-web/src/lib/readable.test.ts`, `edits.test.ts`

**Interfaces:**
- Produces:
  - declaration form: `{name: operations, type: records, key: name, required: true, fields: [{name: name, type: text, required: true}, …]}`; a sub-field is `text`, `tag`, `ref` or `mention`; no `records` inside `records`
  - item-check codes `record-missing-field`, `record-key-repeated`, `record-key-form` (key value not `[a-z][a-z0-9_]*`)
  - schema: an array of closed objects with every sub-field (optional ones nullable)
  - render: each record on its own line under the item, `  - name: <v>; input: <v>; …`

- [ ] **Step 1: Write the failing tests** — `test_records_without_key_is_refused`; `test_records_inside_records_is_refused`; `test_a_record_missing_a_required_sub_field`; `test_a_repeated_key`; `test_a_key_with_a_dot_is_refused`; `test_schema_of_a_records_field`; `test_render_puts_one_record_on_each_line`; `test_quotable_texts_hold_each_sub_field`; `test_normalization_strips_emphasis_in_a_sub_field`; `test_item_hash_changes_when_one_record_changes`; web: `records table renders`, `edit adds and removes a row`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** in each file; a ref sub-field resolves as a ref field does.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: the records field type in the document model"`

### Task 7b: Structured contracts and flows (declaration, checks, prompts)

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/v15.yaml` (TDD `contracts`, `key-flows`; low-level `contract-details`)
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (op references, contract checks, `check_against_parent` for low-level op references)
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`_anchor` and `_routed`: an operation reference anchors on its contract)
- Modify: `runner.py` (`_phase_missing` finds the component's contracts by the `parties` ref; design 1 needs each operation named by a Contracts (detail) `operations` value)
- Modify: `prompts/design.md`, `prompts/low-level-design.md`, `prompts/review-system.md` (anchor an operation on its contract), `docs/components/high-level-tdd.md` (the section table)
- Test: `packages/meridian-core/tests/unit/test_docmodel_v15.py`, `packages/meridian-core/tests/unit/test_contract_checks.py`, `packages/meridian-core/tests/unit/test_low_level_phase.py`, `packages/meridian-core/tests/integration/test_parent_changes.py`, `packages/meridian-core/tests/integration/test_routing.py`

**Interfaces:**
- Consumes: the `records` type (Task 7).
- Produces (v15):
  - TDD `contracts` fields: `name`, `kind`, `op` (tag `add|change`, required), `parties` (ref `components`, many, required), `others` (mention, many, optional), `description`, `operations` (records, key `name`, required; sub-fields `name`, `input`, `output`, `errors` text required; `writes` ref `components` many optional; `outside_flows` text optional)
  - TDD `key-flows`: `id_pattern: "FLOW-{prefix}-NN"`; `uses` (ref `contracts.operations`, many, required)
  - low-level `contract-details`: `operations` (ref `tdd.contracts.operations`, many, required)
- Produces (checks): `op_refs(text: str, contract_ids: Collection[str]) -> list[tuple[str, str]]`; `check_contracts(declaration: Declaration, content: DocumentContent) -> list[DocFinding]` (from `check_document`, for a type whose contracts have `operations`); codes `op-ref-unknown`, `flow-op-unlisted`, `contract-op-unused`, `contract-writes-party`.

- [ ] **Step 1: Write the failing tests**

```python
def test_uses_names_an_operation_the_contract_does_not_have(): assert "op-ref-unknown" in codes(...)
def test_a_step_names_an_unknown_contract(): assert "op-ref-unknown" in codes(...)
def test_a_step_names_an_op_not_in_uses(): assert "flow-op-unlisted" in codes(...)
def test_an_operation_no_flow_uses_is_unused(): assert codes(check(t_unused_op)) == ["contract-op-unused"]
def test_outside_flows_clears_unused(): ...
def test_writes_a_non_party_is_refused(): assert "contract-writes-party" in codes(...)
def test_rename_of_an_operation_flags_each_flow_that_names_the_old_one(): ...
def test_good_fixture_has_no_contract_finding(): assert check_contracts(DECL, good) == []
def test_low_level_operation_not_in_the_parent_is_unknown(): ...  # check_against_parent
async def test_parent_ratify_raises_a_conflict_on_a_child_detail_that_names_a_deleted_operation(): ...
async def test_a_review_item_on_an_operation_anchors_on_its_contract(): ...
async def test_a_routed_item_on_an_operation_anchors_on_the_tdd_contract(): ...
def test_low_level_takes_a_contract_by_parties_ref_not_by_name():
    # description says "COMP-PRI-04", parties do not: no contract-details demand
def test_design_1_needs_each_operation_named_by_a_detail(): ...
```

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** the declaration edit, the checks, the anchor mapping (strip `.<name>` and keep the name in the note), the phase-check change, the prompts (examples from another domain, as spec §2a).
- [ ] **Step 4: Run them to verify they pass**, and the full unit suite (fixtures that hold TDD contracts change with v15).
- [ ] **Step 5: Gate and commit** — `-m "feat: structured contracts with operations, and flows that name them"`

### Task 8: Coherence groups

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/groups.py`
- Test: `packages/meridian-core/tests/unit/test_coherence_groups.py`

**Interfaces:**
- Consumes: `item_graph` (Task 1); the v15 refs and operation references (Tasks 7, 7b).
- Produces:
  - `@dataclass(frozen=True) class Group: id: str; kind: Literal["component", "contract", "choice", "summary", "contract-detail", "error"]; blocks: frozenset[str]`
  - `coherence_groups(declaration: Declaration, stored: StoredContent, ancestors: Mapping[str, StoredContent], graph: ItemGraph) -> list[Group]` (group ids: `COMP-…`, `CON-…`, `choice`, `summary`, `CD-…`, `EH-…`)
  - `groups_part(groups: Sequence[Group], graph: ItemGraph) -> str` (one line each: `- <id> (<kind>): <item ids>`)
  - `touched(groups: Sequence[Group], changed: Collection[str]) -> list[Group]`

- [ ] **Step 1: Write the failing tests** — `test_component_group_holds_its_contracts_and_the_flows_that_use_their_operations`; `test_component_group_holds_a_dd_that_names_it`; `test_choice_group_holds_the_chosen_option_summary_and_components`; `test_error_group_holds_the_scenario_that_refs_it`; `test_touched_returns_groups_with_a_changed_block`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** the table of spec §3.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: coherence groups from the ref graph"`

### Task 9: The self-check of a writing run

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/schema.py` (`revise_schema(..., coherence: bool = False)`)
- Modify: `runner.py` (`run_revise`: the groups part in the first prompt of design phases, details phases and answer runs; the check in `submit`)
- Modify: `prompts/design.md`, `prompts/design-details.md`, `prompts/low-level-design.md`, `prompts/revise-answer.md`
- Test: `packages/meridian-core/tests/integration/test_self_check.py`, `packages/meridian-core/tests/unit/test_revise_schema.py`

**Interfaces:**
- Consumes: `coherence_groups`, `groups_part`, `touched` (Task 8); `_after`.
- Produces: `_coherence_findings(groups: Sequence[Group], answers: Sequence[Mapping[str, object]], changed: Collection[str], *, may_raise: bool, items: Sequence[ReviewItem]) -> list[DocFinding]` — codes `coherence-unanswered`, `coherence-conflict`; `changed` holds the blocks of the output and the refs of its inserted items.

- [ ] **Step 1: Write the failing tests** — `test_answer_run_touching_two_groups_must_answer_both`; `test_answer_run_conflict_needs_a_conflict_item`; `test_design_phase_conflict_is_a_repair`; `test_a_round_that_asks_has_no_coherence_field`; `test_schema_has_coherence_only_when_asked`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; the check runs after `_check_scope` and before the save. Prompt line: "Before you answer, read each group that your change touches. Answer each in `coherence`."
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: writing runs check the coherence groups they touch"`

### Task 10: The coherence step of a review

**Files:**
- Modify: `schema.py` (`review_schema`: `coherence`), `runner.py` (`run_review`), `prompts/review-system.md`, `prompts/review.md`
- Test: `packages/meridian-core/tests/integration/test_review_coherence.py`

**Interfaces:**
- Consumes: Tasks 8 and 9 (`_coherence_findings` with `may_raise=True`).
- Produces: `run_review` lists every group (full review); Task 13 passes the touched ones.

- [ ] **Step 1: Write the failing tests** — `test_full_review_must_answer_every_group`; `test_conflict_answer_needs_a_conflict_finding_with_quotes_from_the_group`; `test_tdd_component_group_is_in_the_prompt_as_the_child_preview`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** `review-system.md`: a step "First read each group for disagreement; for a TDD component group, read it as the low-level parent check of that component would."
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: the review checks every coherence group"`

### Task 11: The decision check before the calls list

**Files:**
- Modify: `runner.py` (`run_revise` rounds), `schema.py` (`revise_schema(..., rounds=True)` gets `the calls-list group check (Task 11b)`), `service.py` or a store read for item hashes by revision, `prompts/design.md`, `prompts/low-level-design.md` (step 6)
- Test: `packages/meridian-core/tests/unit/test_decision_pairs.py`, `packages/meridian-core/tests/integration/test_design_round.py`

**Interfaces:**
- Produces:
  - `AuthoringService.revision_item_hashes(document_id: UUID) -> list[tuple[int, dict[str, str]]]` (seq, item hashes; read from the stored revisions)
  - `decided_together(revisions: Sequence[tuple[int, Mapping[str, str]]], latest: StoredContent) -> list[tuple[str, str]]` (pairs of decided DD ids whose hash changed in one revision)
  - codes `decision-check-missing`, `decision-check-conflict`

- [ ] **Step 1: Write the failing tests** — `test_two_dds_changed_in_one_revision_are_a_pair`; `test_a_pending_dd_is_not_in_a_pair`; `test_calls_item_with_a_missing_pair_answer_is_refused`; `test_calls_item_with_a_conflict_answer_is_refused`; `test_a_round_without_the_calls_item_needs_no_answers`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; the pairs part goes in the first prompt of a round ("Decided together; check these first"), the check runs when `_calls_item` returns an item.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: decided decisions are checked against each other before the calls list"`

### Task 11b: The calls-list round answers the choice/summary group (owner ruling; replaces the pair list)

**Rule (owner, 2026-11-26):** a conflict can involve more than two decisions, so a pair list does not cover
it. The round that raises "The agent's calls" (TDD `design` and `low-level-design`, phase rounds) must answer
the coherence check for the group that holds every Design Decision: `choice` (TDD; when no option is chosen
yet, answer it as soon as an option is chosen) and `summary` (low-level TDD). Reuse the Task 9 coherence
mechanism (`coherence` answers, `coherence-unanswered`). A `conflict` answer in that round must not come with
the calls item; the round raises a question item on the later Design Decision whose note quotes each decision
involved; code checks each quote occurs in a Design Decision of the group (`quoted`), at least two different
decisions quoted. Remove the Task 11 pair list: `decided_together` pairs, the `the calls-list group check (Task 11b)` schema field,
`_the calls-list group check (Task 11b)`, the pair part of the prompt and its lines in design.md / low-level-design.md (hashes). Keep
`service.revision_block_hashes` / `block_hashes` (Task 13 uses them). Tests: the calls-list round with no
group answer is a repair; a three-decision conflict is raised as a question quoting all three; a conflict
with the calls item is a repair; a round that does not raise the calls list needs no group answer.
Commit `fix: the calls-list round checks every decision together`.

### Task 12: The review scope and the owner's full review

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0019-full-review.py`
- Modify: `runner.py` (`review_scope`, `run_review` stores `usage["review_scope"]`, `usage["new_blocking"]`), `service.py` (`request_review(..., full: bool = False)`)
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py` (`review` takes `ReviewIn {full: bool = false}`), `schemas.py`, `apps/meridian-web/src/app/documents/[id]/page.tsx` (button **Full review** beside **Review**)
- Test: `packages/meridian-core/tests/unit/test_review_scope.py`, `apps/meridian-api/tests/test_documents.py`, the web test of the page

**Interfaces:**
- Produces: `review_scope(runs: Sequence[RunRow], requests: Sequence[ReviewRequestRow], threads: Sequence[ThreadRow]) -> Literal["full", "narrow"]` (the five rules of spec §4; a thread's `created_at` against the latest full review's `started_at`).

- [ ] **Step 1: Write the failing tests**

```python
def test_no_full_review_yet_is_full(): assert review_scope([], [], []) == "full"
def test_after_a_clean_full_review_is_narrow(): ...
def test_after_a_clean_narrow_review_is_narrow(): ...
def test_a_full_request_is_full(): ...
def test_a_parent_changed_request_is_full(): ...  # R5: a re-ratified parent makes the child's next review full
def test_a_blocking_item_since_the_full_review_is_full():  # raised by an answer run
def test_a_full_review_with_new_blocking_is_full(): ...
```
API: `test_review_full_writes_a_full_request`.

- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — migration recreates `review_request_reason_check` with `'full'` (rollback `NOT VALID` without it, as 0006); `review_scope` is pure; `run_review` records the scope it used (Task 13 builds the narrow prompt; until then `narrow` builds the full prompt).
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: review scope by code and the owner's full review"`

### Task 13: The narrow re-check and the fix-landed check

**Files:**
- Modify: `runner.py` (`run_review` narrow branch), `service.py` (`changed_since(document_id, revision_id) -> frozenset[str]`; `answer_fixes_since(document_id, started_at) -> list[tuple[SuggestionRow, ThreadRow]]`)
- Create: `packages/meridian-core/src/meridian/application/assistants/landed.py`
- Modify: `prompts/review.md` (the narrow part), `prompts/review-system.md`
- Test: `packages/meridian-core/tests/unit/test_landed.py`, `packages/meridian-core/tests/integration/test_narrow_review.py`

**Interfaces:**
- Consumes: `review_scope` (Task 12), `ItemGraph.hop`, `render_markdown(full=)`, `touched` (Tasks 1, 2, 8), `RunRow.item_id` (Task 4).
- Produces: `unlanded(fixes: Sequence[tuple[SuggestionRow, ThreadRow]], later: Sequence[SuggestionRow], latest: StoredContent, rules: Normalization) -> list[ReviewItem]` (blocking or advisory as the answered thread's rating; note `"the fix of item <ref> did not land: <id> <field> changed after it"`; class `missing`).

- [ ] **Step 1: Write the failing tests** — `test_a_field_changed_by_a_later_hand_save_did_not_land`; `test_a_field_changed_by_a_later_accepted_fix_is_not_reported`; `test_a_deleted_block_that_came_back_did_not_land`; integration: `test_narrow_prompt_has_changed_blocks_in_full_and_others_as_outline`; `test_owner_hand_edit_is_in_the_changed_set`; `test_narrow_review_answers_only_touched_groups`; `test_narrow_review_with_no_blocking_closes_the_request`; `test_result_line_counts_listed_advisory_items`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — changed set from item hashes (latest full review's `base_revision_id` against latest); slice = `hop(changed)` plus the blocks of open items; code findings from `unlanded` added to `new_items` as `_evidence_output` adds its findings.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: the narrow re-check with the fix-landed check"`

### Task 14: The builder pass before the first low-level review

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0020-builder-verb.py`
- Create: `prompts/builder-system.md`, `prompts/builder.md`; Modify: `prompts/__init__.py` (`builder_system()`, `builder_prompt(...)`), `prompts/review.md` (the planner's questions part)
- Modify: `runner.py` (`start_review` chains `run_builder`; `run_builder`; `run_review` sort check), `schema.py` (`builder_schema()`, `review_schema` gets `builder_sort` when a list is given)
- Test: `packages/meridian-core/tests/integration/test_builder_pass.py`

**Interfaces:**
- Produces:
  - `DraftRunner.run_builder(run: RunRow, sources: _Sources | None) -> RunRow` (output `{"questions": [{"question", "why", "block"}]}` stored in `usage["builder"]["questions"]`)
  - `builder_schema() -> dict[str, object]`
  - review output `builder_sort: [{"n": int, "pile": "answered" | "agent-call" | "owner", "quote": str | null, "call": str | null}]`; codes `builder-unsorted`, `builder-quote`

- [ ] **Step 1: Write the failing tests** — `test_first_review_of_a_low_level_tdd_runs_the_builder_first`; `test_the_review_starts_after_the_builder_run_ends` (run lock); `test_a_failed_builder_run_still_starts_the_review`; `test_a_second_review_runs_no_builder`; `test_a_tdd_review_runs_no_builder` (R6: low-level TDD only, a trial); `test_an_unsorted_question_is_a_repair`; `test_owner_pile_raises_a_blocking_plannable_item`; `test_answered_pile_with_a_bad_quote_is_a_repair`; `test_builder_counts_by_pile_in_usage`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — migration recreates `agent_run_verb_check` with `'builder'` (as 0012); the builder session gets no item threads.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: a builder pass before the first low-level review"`

### Task 15: Cites that code requires

**Files:**
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/model.py` (`Field.evidence`, `Field.evidence_when`), `v15.yaml`, `packages/meridian-core/src/meridian/application/docmodel/checks.py`
- Modify: `prompts/describe.md`, `prompts/design.md`, `prompts/design-details.md`, `prompts/low-level-design.md` (one line each on the required fields)
- Test: `packages/meridian-core/tests/unit/test_evidence_required.py`, `packages/meridian-core/tests/unit/test_docmodel_loader.py`

**Interfaces:**
- Produces:
  - `Field.evidence: Literal["required"] | None = None`; `Field.evidence_when: tuple[Condition, ...] = ()` with `class Condition(BaseModel): field: str | None = None; values: tuple[str, ...] = (); set: bool = False; mentions: str | None = None` (`mentions`: a section id; true when any text field of the item, its records included, holds a `#mention` of an entity of that section; any condition true, or none given, makes the cite required)
  - code `evidence-required`, message `"<section> <id> <field> states a fact about today: cite it with [evidence: …]"`
  - v15 marks: TDD `current-architecture.evidence` (required: true, `evidence: required`); `architecture-delta.from` both levels (`evidence_when: [{field: op, values: [change, remove]}]`); TDD `contracts.description` (R4: `evidence_when: [{field: op, values: [change]}, {field: others, set: true}, {mentions: current-architecture}]`); low-level `contract-details.detail` (code applies the TDD contract's rule: `check_against_parent`).

- [ ] **Step 1: Write the failing tests** — one per row of the spec §6 table; `test_a_contract_whose_operation_names_a_current_architecture_entity_needs_a_cite` (`#draft-runner` in an operation's `input`); `test_a_new_contract_with_no_others_and_no_mention_needs_no_cite`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** with the marker regex of `sources.evidence_in`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: code requires cites in fields about today's system"`

### Task 16: The claim list and code-attached markers

**Files:**
- Modify: `schema.py` (`review_schema`: `claims`), `runner.py` (`run_review` claims check; `_markers` re-reads every marker of a block), `service.py` (`attach_evidence`), `ports.py` and `store.py` (`attach_revision`: a revision with no review request), `prompts/review-system.md`, `prompts/review-evidence.md`
- Test: `packages/meridian-core/tests/integration/test_claims.py`, `packages/meridian-core/tests/integration/test_evidence_review.py`

**Interfaces:**
- Produces:
  - review output `claims: [{"quote": str, "verdict": "cited" | "true" | "false", "cite": str | null, "note": str}]`; codes `claim-quote`, `claim-cite`, `claim-unraised`
  - `AuthoringService.attach_evidence(document_id: UUID, run_id: UUID, attaches: Sequence[tuple[str, str, str]]) -> RevisionRow | None` (block id, quote, cite; one revision by `engine:meridian`, no review request; `saved_by` note "Meridian attached N evidence markers (review <run>)")
  - `_markers` rule: when a marker of a block is to read, every marker of that block is to read.

- [ ] **Step 1: Write the failing tests** — `test_true_claim_attaches_the_marker_after_the_sentence`; `test_attach_opens_no_review_request_and_ratify_on_the_new_seq_passes`; `test_attach_writes_a_verified_row_with_the_new_block_hash`; `test_true_claim_with_an_unread_file_is_a_repair`; `test_false_claim_without_a_finding_is_claim_unraised`; `test_one_changed_marker_sends_all_markers_of_its_block`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** — the attach (`_attach` in `runner.py`, then `attach_evidence` in `service.py`) runs after `apply_review` in the same run; the cite check reuses `check_evidence`.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: the claim list; code attaches a true cite"`

### Task 17: The quote rule and the duplicate rule

**Files:**
- Modify: `schema.py` (review `new_items` get `quote`, `quote_other`), `packages/meridian-core/src/meridian/domain/docmodel/content.py` (`ReviewItem.quote: str | None = None`, `quote_other: str | None = None`), `runner.py` (`_quote_rule`, the downgrade; `_group_quotes`), `prompts/review-system.md`
- Test: `packages/meridian-core/tests/integration/test_review_quotes.py`

**Interfaces:**
- Produces: in `_quote_rule` (`runner.py`, before `apply_review` stores the items), a non-engine new item whose `quote` is not `quoted` (public, `service.py`) in the latest revision (or a conflict whose `quote_other` is in neither the revision nor the parent) is stored `advisory` with its note starting "(quote not found) ".

- [ ] **Step 1: Write the failing tests** — `test_a_finding_with_a_bad_quote_is_stored_advisory`; `test_a_conflict_with_quote_other_from_the_parent_stays_blocking`; `test_a_quote_with_folded_white_space_and_emphasis_passes`; `test_a_code_finding_needs_no_quote`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement**; `review-system.md` adds the quote rule and "Two findings are one when one change to the document fixes both. When you are not sure, keep them apart."
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: every review finding quotes the document"`

### Task 18: Ratify is not finished until the decisions are recorded (R1)

**Files:**
- Modify: `service.py` (`gate`, `start_child`, `ratify` of a child), `runner.py` (`can_record_decisions` reused; `_DECISIONS_SCHEMA` and the `run_decisions` parser: `reasoning` becomes `rationale`), `prompts/decisions-system.md` (the field name and its example), `apps/meridian-api/src/meridian/adapters/api/documents.py`, `apps/meridian-web/src/app/documents/[id]/page.tsx` (the notice)
- Test: `packages/meridian-core/tests/integration/test_tdd_ratify.py`, `packages/meridian-core/tests/integration/test_decisions_runner.py`, `apps/meridian-api/tests/test_decisions.py`

**Interfaces:**
- Produces: `AuthoringService.decisions_pending(document_id: UUID) -> bool` (a deciding type, ratified, and the sweep has items left; the runner passes the sweep's answer through a callback set at wiring); reason text `"Ratify is not finished: the decisions are not recorded"` on the document's page notice, on Start of a child, and on a child's Ratify gate.

- [ ] **Step 1: Write the failing tests** — `test_a_failed_decisions_run_leaves_ratify_unfinished`; `test_child_start_is_refused_while_decisions_are_pending`; `test_child_ratify_is_refused_while_parent_decisions_are_pending`; `test_record_the_decisions_success_clears_it`; `test_decisions_output_uses_rationale_and_is_stored_as_the_record_reasoning`; `test_decisions_output_with_reasoning_is_refused_by_the_schema`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.** The output field `rationale` maps to `Draft.reasoning` in the parser (the Binnacle record keeps its field name). Bump the prompt's version and hash.
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "fix: Ratify is not finished until the decisions are recorded"`

### Task 19: A never-ratified child gets the parent check

**Files:**
- Modify: `service.py` (`ratify`, the child loop)
- Test: `packages/meridian-core/tests/integration/test_parent_changes.py`

- [ ] **Step 1: Write the failing test** — `test_a_never_ratified_low_level_child_gets_parent_changed_at_parent_ratify` (a revision, no ratification: one `parent_changed` request after the TDD Ratify); keep `test_a_ratified_child_with_no_cited_change_is_skipped`.
- [ ] **Step 2: Run it to verify it fails.**
- [ ] **Step 3: Implement** — skip a low-level child only when it has a ratification and `_went_draft` is false.
- [ ] **Step 4: Run it to verify it passes.**
- [ ] **Step 5: Gate and commit** — `-m "fix: a never-ratified child is checked at the parent Ratify"`

### Task 20: The `realizes` wording and the design-2 checks

**Files:**
- Modify: `runner.py` (`_phase_missing`, the design-1 prompt line), `prompts/low-level-design.md`
- Test: `packages/meridian-core/tests/unit/test_low_level_phase.py`, `packages/meridian-core/tests/integration/test_low_level_design_runner.py`

**Interfaces:**
- Produces: design-1 prompt line `"The TDD's item <COMP> realizes: <ids>. Copy these ids into Design Summary realizes."`; the `realizes` finding message names the ids; design-2 codes `low-level-design-2-missing` (FR without a positive or a negative scenario; a TDD delta entry of the component with no `parent_entry`) and `low-level-design-2-scenario` (a scenario with no contract and no error).

- [ ] **Step 1: Write the failing tests** — `test_realizes_finding_names_the_ids`; `test_design_1_prompt_lists_the_realized_ids`; `test_fr_without_a_negative_scenario_is_missing`; `test_an_ac_of_the_fr_counts_for_the_fr`; `test_scenario_with_no_contract_or_error_is_refused`; `test_tdd_delta_of_the_component_needs_a_parent_entry` (by the contract's `parties` ref, and by the subject naming the component).
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass.**
- [ ] **Step 5: Gate and commit** — `-m "feat: design 2 checks per FR scenarios, scenario refs and delta parent entries"`

### Task 21: Docs

**Files:**
- Modify: `docs/components/design-review-loop.md` (a "Built" section with the rulings made while building; status built), `docs/components/design-evidence.md` (known issue "a statement about today that has no cite" now points to the claim list), `docs/components/low-level-tdd.md` (design 2 checks, builder pass), `docs/components/high-level-tdd.md` (split Details, contract operations), `docs/RUNBOOK.md` (Details twice, Full review, narrow re-check, builder pass, attached markers, `[agents] prompt_chars`/`read_chars`, the Ratify notice), `CHANGELOG.md` ([Unreleased]), `packages/meridian-core/evals/README.md` (the trial-3 defects that are fixed)

- [ ] **Step 1: Write the docs** in ASD-STE100, with one example each.
- [ ] **Step 2: Gate and commit** — `-m "docs: the design review loop"`
