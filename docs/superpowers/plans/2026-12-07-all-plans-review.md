# Review of All Plans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A button "Review all plans" starts one agent run (verb `system-review`) on a TDD's integration plan. Code builds its input per dependency between components, per system scenario and from each plan's work orders. The agent's findings become items on the documents that must change. A current review with no blocking item open is a condition of the integration plan's Ratify. Ids also link to items in every document above.

**Architecture:** Task 1 adds `item_places` (links to items of all ancestors) to the document reply. Migration 0033 adds the verb and `agent_run.sources`. A pure module `application/docmodel/system_review.py` builds the input from the TDD, the parts and the waves of `build_queue`. `AuthoringService` gets the TDD's item homes, the review status, the store of findings and the gate reasons. `DraftRunner` gets the start rule, the session and the end-of-run wait. API and web show it.

**Tech Stack:** Python 3.13, psycopg, yoyo, FastAPI, pydantic; Next.js 16 / React 19, vitest; impeccable for the pages.

**Spec:** `docs/superpowers/specs/2026-12-07-all-plans-review-design.md` (approved 2026-12-07; mockups in `docs/superpowers/specs/2026-12-07-all-plans-review/`)

## Global Constraints

- Verb `system-review`; page name "Review of all plans"; agent type `reviewer` (`VERB_TYPES`); in `RUN_VERBS`; run on the integration plan (`agent_run.document_id`).
- `agent_run.sources` jsonb, null for other verbs: `{"documents": {"<document id>": "<revision id>"}, "dependencies": <n>, "scenarios": <m>}`.
- `anchor_meta` of a finding's thread: `{"raised_by": "system-review", "run": "<run id>"}`; `origin_document_id` = the integration plan, none for an item on the integration plan itself.
- Start rule, in this order, refusal texts verbatim:
  1. the existing `integration_refusal` parts before the plan (TDD ratified, decisions recorded, every component plan's latest revision ratified), with their existing texts;
  2. `The low-level TDD of the <name> has a draft after its ratification`;
  3. `The integration plan has no work order yet` (also when there is no integration plan: `Write the integration plan first`);
  4. `The integration plan has a suggestion that waits on you: accept or reject it first`;
  5. `A run works on the <name> <type>; wait for it to finish`;
  6. `Nothing changed since this review`.
- End of run: wait (polling, within the run's time cap) until no other run works on a home document; then if any source document has a newer revision: store nothing, run `failed` with reason `A document changed while the review ran: review all plans again`.
- Gate reasons on the integration plan, verbatim: `The plans are not reviewed together: review all plans`; `The <name> <type> changed after the review of all plans: review all plans again` (one line; up to 3 documents joined by `, `, then ` and <k> more`); items raised elsewhere: `The <name> <type> has <n> open item(s) from this document` (one line per home).
- A reject of a thread with `anchor_meta.raised_by == "system-review"` opens no review request. The defer refusal text becomes `A blocking item from another document is answered or rejected, not deferred`.
- Finding output fields: `item`, `rating`, `class`, `note`, `call` (null allowed); stored as `ReviewItem(kind="finding")`; a non-null `call` appended to the note as `\n\nProposed change: <call>`. An unknown id or an id two documents hold → `review-anchor-unresolved`, one repair turn.
- Page copy, verbatim from the spec's "The pages": `Review of all plans`, its intro line, `Review all plans`, `Review all plans now?`, the two confirmation paragraphs (with the real counts), `Review` / `Cancel`, `The agent is reviewing all plans.`, `Reviewed <d Mon, HH:MM>`, `<n> block Ratify` / `no finding open`, `<k> findings open · <d> dependencies and <s> scenarios read`, `<n> closed findings`, `fixed` / `rejected`, `out of date`, `The integration plan can be ratified only after a new review.`, `Review all plans again`, `The last review failed: <reason>.`, `Nothing changed since this review.`; item: `From the review of all plans (<d Mon, HH:MM>). It holds the integration plan's Ratify until it is closed. A reject is final while nothing changes.`; "Before the work can start": `The plans are not reviewed together.` / `<n> findings of the review of all plans are open.`; Work queue readiness: the four `Not ready to start: …` lines.
- No section id literal in generic code (`tests/architecture`); find sections by shape, as `integration.py` does.
- Tests first, through the real path. DB tests use `_test` databases only (the controller's `withdb.sh`). Read nothing under `~/.config`.
- House look (DESIGN.md); every page change through impeccable with screenshots at 1440x900 and 390x844. TS types generated (`pnpm gen:api`).
- Version 0.6.0 (meridian-core, meridian-cli, meridian-web) in the last task only.
- If PR #143 merges first, `integration_refusal` takes `not_ready` as a second argument (rebase; keep one rule).

## Review Focus

1. **A finding on the TDD** (a gap in a contract): it counts once in the integration plan's gate, not twice (`raised_elsewhere` replaces `raised_on_parent` for the integration plan). Test in Task 4.
2. **The owner rejects a finding, then nothing changes**: the review stays current, no review request opens on the home document, the integration plan can be ratified. Test in Task 4.
3. **A coordinator review starts on a home document while the review runs**: the review waits and then stores; a home edited during the run: nothing stored, the run fails with its reason. Test in Task 5.
4. **An event contract**: the emitter is the provider in the dependency block. Test in Task 3.
5. **A component plan changed after the review**: the Plans page shows "out of date" with that plan named, and the integration plan's Ratify names it. Tests in Tasks 4 and 7.

---

### Task 1: Links to items in every document above

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (new `ancestor_item_places`), `apps/meridian-api/src/meridian/adapters/api/documents.py` and `schemas.py` (`DocumentDetail.item_places`), `apps/meridian-web/src/lib/blockText.ts` (`idTargets`), `apps/meridian-web/src/app/documents/[id]/page.tsx`
- Test: `packages/meridian-core/tests/integration/test_item_places.py`, `apps/meridian-api/tests/test_documents.py`, `apps/meridian-web/src/lib/blockText.test.ts`

**Interfaces:**
- Produces: `AuthoringService.ancestor_item_places(document_id: UUID) -> dict[str, tuple[UUID, UUID]]` (item id → (document id, block id)), nearest ancestor first, over `_ancestor_latest`; `ItemPlaceOut(document_id: UUID, block_id: UUID)`; `DocumentDetail.item_places: dict[str, ItemPlaceOut]`; `idTargets(sections, parentPassages, itemPlaces?)` returns a target with `documentId` for an id found only in `itemPlaces`.

- [ ] **Step 1: Write the failing tests**: core `test_places_reach_the_frd_from_an_integration_plan` (the integration fixture of `test_integration_plan_runner.py`: an FRD criterion id maps to the FRD's document and its block); `test_the_nearer_ancestor_wins`; API: the reply of an integration plan has `item_places[<AC id>].document_id == frd id`; vitest: an id only in `itemPlaces` links to `/documents/<id>#block-<block>`, an own id and a parent id keep their targets.
- [ ] **Step 2: Run them; they fail.**
- [ ] **Step 3: Implement** the method, the field, `idTargets` and the page's `idLink` branch for a target with `documentId` (a `Link`).
- [ ] **Step 4: Run them; they pass.** `pnpm gen:api` first for the web.
- [ ] **Step 5: Commit** `feat: ids link to items in every document above (MERIDIAN-132, MERIDIAN-136)`.

### Task 2: The verb, `agent_run.sources`, and the verb lists

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0033-system-review.py`
- Modify: `adapters/store/store.py` (`start_run` writes `sources`; `RunRow.sources`), `application/ports.py` (`RunRow.sources: dict[str, object] | None`, `NewRun`/`start_run` signature), `application/authoring/service.py` (`start_run(..., sources=None)`), `apps/meridian-cli/src/meridian/adapters/cli/config.py` (`RUN_VERBS`, `VERB_TYPES["system-review"] = "reviewer"`), `apps/meridian-web/src/lib/runStatus.ts` (`"system-review": "The agent is reviewing all plans."`), `apps/meridian-web/src/lib/settings.ts`
- Test: store integration test (pattern of `0032`'s), `apps/meridian-cli/tests/test_config.py`, `runStatus.test.ts`

**Interfaces:**
- Produces: `AuthoringService.start_run(document_id, verb, base_revision_id, *, sources: Mapping[str, object] | None = None) -> RunRow`; `RunRow.sources`.

- [ ] **Step 1: Failing tests**: a `system-review` run with `sources` is stored and read back equal; another verb's `sources` is None; the migration rolls back (pattern of 0030: `NOT VALID`); `VERB_TYPES["system-review"] == "reviewer"`; `runStatus` gives the words for the verb.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement** the migration (`_recreate_verb_check` with `'system-review'` added to 0032's list; `ALTER TABLE agent_run ADD COLUMN sources jsonb`), the field and the lists.
- [ ] **Step 4: Run; pass.**
- [ ] **Step 5: Commit** `feat: the system-review verb and agent_run.sources (MERIDIAN-132)`.

### Task 3: The review's input (pure docmodel)

**Files:**
- Create: `packages/meridian-core/src/meridian/application/docmodel/system_review.py`, `packages/meridian-core/tests/unit/test_system_review_input.py`

**Interfaces:**
- Consumes: `work_order_needs`, `providers`, `_sides` (dependencies.py), `build_queue` (queue.py), `ComponentDocs`, the integration plan's section finders (integration.py).
- Produces:
  - `@dataclass(frozen=True) Dependency(caller: str, provider: str, operation: str, contract_operation: Mapping[str, object], provider_details: tuple[Item, ...], provider_flows: tuple[Item, ...], caller_details: tuple[Item, ...], caller_steps: tuple[Item, ...], caller_work_orders: tuple[tuple[str, int], ...], provider_work_orders: tuple[tuple[str, int], ...])` (work orders as `(id, wave)`).
  - `@dataclass(frozen=True) WorkOrderBrief(component: str, id: str, title: str, goal: str, wave: int | None)`.
  - `@dataclass(frozen=True) ReviewInput(dependencies: tuple[Dependency, ...], work_orders: tuple[WorkOrderBrief, ...], scenarios: tuple[Item, ...])`.
  - `review_input(declaration: Declaration, tdd: Content, parts: Sequence[ComponentDocs], integration: Content, names: Mapping[str, str]) -> ReviewInput`. Waves from `build_queue` with every part `queued` (no `previous`); a work order that waits has wave None. A `Need` with a `gap` or `component == ""` gives no block. Each (caller, provider, operation) appears once; caller work orders are those whose needs name the operation.

- [ ] **Step 1: Failing tests** (build a 3-component content in the test, as `test_dependencies.py` does): `test_one_block_per_dependency_with_both_sides` (the block holds the TDD operation, the provider's contract detail naming it and its implementing flow, the caller's contract detail and its calling step, both work order lists with waves); `test_an_event_contract_has_its_emitter_as_provider`; `test_a_gap_gives_no_block`; `test_each_work_order_is_in_the_briefs_with_its_wave`; `test_the_scenarios_are_the_integration_plans`.
- [ ] **Step 2: Run; fail.** `uv run pytest tests/unit/test_system_review_input.py -q`
- [ ] **Step 3: Implement** `review_input` and the dataclasses; sections by shape only.
- [ ] **Step 4: Run; pass,** with `tests/architecture`.
- [ ] **Step 5: Commit** `feat: the review of all plans' input, per dependency (MERIDIAN-132)`.

### Task 4: Service: item homes, status, store, gate

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`, `application/ports.py` (if a store read is needed)
- Test: `packages/meridian-core/tests/integration/test_system_review_service.py`

**Interfaces:**
- Produces:
  - `tdd_item_homes(tdd_id: UUID) -> tuple[dict[str, tuple[UUID, UUID]], frozenset[str]]`: item id → (document id, block id) over the latest revisions of the TDD, its low-level TDDs, plans and integration plan; the second value holds the ids that two documents have.
  - `review_sources(tdd_id: UUID) -> dict[UUID, UUID]`: document id → latest revision id of the same documents.
  - `@dataclass(frozen=True) SystemReviewStatus(last: RunRow | None, failed: RunRow | None, current: bool, changed: tuple[UUID, ...])`; `system_review_status(integration_plan_id: UUID) -> SystemReviewStatus` (`last` = latest succeeded run; `failed` = a failed run newer than `last`; `changed` = documents whose revision differs from `last.sources`).
  - `store_system_review(run_id: UUID, findings: Sequence[tuple[str, ReviewItem]], author: Actor, *, attempts: int, usage: dict[str, object] | None) -> list[ThreadRow]`: item id → thread on its home at that block, with origin and `anchor_meta` per Global Constraints, run marked succeeded, one transaction; raises `SourcesChanged` (new exception in `service.py`) when `review_sources` differs from the run's `sources["documents"]`.
  - `raised_elsewhere(document_id) -> list[ThreadRow]` replaces `raised_on_parent` (keep the old name as the ancestors case inside); for an integration plan it reads every document under its TDD and the TDD.
  - `_gate` on an integration plan adds the two reasons; `reject_item` skips the review request for `raised_by == "system-review"`; the defer refusal text per Global Constraints.

- [ ] **Step 1: Failing tests** on the integration fixture: homes map a `CD-` id of another component's low-level TDD; a duplicated id is in the second value; store makes the thread there with origin and `anchor_meta`, that document stays ratified; `SourcesChanged` after a plan's new revision, nothing stored; the gate: no review → `The plans are not reviewed together: review all plans`; a blocking finding open on a low-level TDD → its line; a finding on the TDD → one line only (Review Focus 1); reject it → no review request opens, the gate has no review reason (Review Focus 2); a plan changed → the `changed after` line naming it (Review Focus 5); defer refusal text.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass,** and the existing routing and gate tests still pass.
- [ ] **Step 5: Commit** `feat: the review of all plans' findings, status and gate (MERIDIAN-132)`.

### Task 5: The run

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/prompts/system-review.md` (frontmatter with `hash`), `packages/meridian-core/src/meridian/application/assistants/system_review.py` (the run: start rule, prompt render, session, repair, wait, store)
- Modify: `application/assistants/runner.py` (`start_system_review`, `system_review_refusal`), `coordinator.py` (`start_system_review`), `sessions.py` (the verb's `_Verb`; `read_items` over the TDD's documents), `application/docmodel/schema.py` (`system_review_schema(declaration)`), `prompts/__init__.py` (`system_review_prompt(...)`)
- Test: `packages/meridian-core/tests/integration/test_system_review_runner.py` (FakeEngine, as `test_integration_plan_runner.py`), `tests/unit/test_prompts.py`

**Interfaces:**
- Consumes: Task 3 `review_input`, Task 4 service methods, Task 2 `start_run(sources=)`.
- Produces: `DraftRunner.system_review_refusal(tdd_id: UUID) -> str | None`; `DraftRunner.start_system_review(tdd_id: UUID) -> RunRow` (raises `ValueError(<refusal>)`); `RunCoordinator.start_system_review(tdd_id: UUID) -> RunRow`.

- [ ] **Step 1: Failing tests**: each of the six start refusals (texts verbatim); the prompt has one block per dependency with both sides and waves, the work order briefs, the scenarios, and the earlier findings with their reasons (a rejected one with its reason); a good output stores items on their homes and the run succeeds with `sources` set; an unknown id → one repair turn, a second bad output fails the run; a running review on a home document at the end → the run waits, then stores (Review Focus 3); a home's new revision during the run → nothing stored, run failed with the reason (Review Focus 3); `call` appended to the note.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.** The prompt names the three kinds of problem from the spec's Goals and says: an item id from the input or from `read_items`; no question; a gap is a finding on the document that must give the fact; do not raise a rejected finding again unless a text that it names changed. Shorten dependency item texts to outline lines past `prompt_chars` (as `fit_first`).
- [ ] **Step 4: Run; pass,** and `test_prompts.py` (hash).
- [ ] **Step 5: Commit** `feat: the review of all plans run (MERIDIAN-132)`.

### Task 6: API

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py`, `schemas.py`
- Test: `apps/meridian-api/tests/test_system_review.py`

**Interfaces:**
- Produces: `POST /documents/{tdd_id}/system-review` (202, `Started`; 400 with the refusal); `ComponentsOut.system_review: SystemReviewOut | None` (`state`: `none|running|done|out-of-date|failed`, `reviewed_at`, `dependencies`, `scenarios`, `open: list[FindingOut]`, `closed: list[FindingOut]`, `changed: list[DocRefOut]`, `failed_reason`); `FindingOut(document_id, document_name, document_type, document_state, block_id, item, rating, gates: bool, note, state, reason)`; `ComponentsOut.system_review_ready: ReadyOut(ready: bool, reason: str | None, dependencies: int, scenarios: int)`; `ItemOut.raised_by: str | None`.

- [ ] **Step 1: Failing tests** through the HTTP client after a fake run: the route refuses with each reason's text; `/components` gives each state; a finding lists its home and block; `raised_by` on the item; the counts.
- [ ] **Step 2: Run; fail.**  **Step 3: Implement.**  **Step 4: Run; pass;** `pnpm gen:api`.
- [ ] **Step 5: Commit** `feat(api): the review of all plans (MERIDIAN-132)`.

### Task 7: Web

**Files:**
- Create: `apps/meridian-web/src/app/projects/[id]/plans/SystemReview.tsx`, `apps/meridian-web/src/lib/systemReview.ts` (+ `.test.ts`)
- Modify: `plans/page.tsx` (the part in the Integration plan section; the line in "Before the work can start"), `plans/WorkQueue.tsx` (the readiness line), `documents/[id]/page.tsx` (the item's origin line by `raised_by`; hide "Reject: the parent is right, fix the child" for it), `lib/integrationPlan.ts` (`originText`)

**Interfaces:**
- Consumes: Task 6 shapes.
- Produces: `systemReviewLines(data: ComponentsOut)`, `readinessLine(data: ComponentsOut): string | null`, `reviewedAt(iso: string): string` (`7 Dec, 14:21`) in `lib/systemReview.ts`.

- [ ] **Step 1: Failing vitest tests**: each state's lines and tags (copy verbatim); the four readiness lines in order and none once the integration plan is ratified; the "Before the work can start" line; the origin text for `raised_by`.
- [ ] **Step 2: Run; fail.**  **Step 3: Implement** with impeccable, matching the mockups (`review.png`, `review-phone.png`, `item.png`); the confirmation in the page, not a modal; the off button's reason as its accessible description.
- [ ] **Step 4: Run; pass;** lint, types, build; screenshots at 1440x900 and 390x844 of each state on the integration fixture (controller's `scratchpad/integ`), checked against the mockups.
- [ ] **Step 5: Commit** `feat(web): the review of all plans on the Plans page (MERIDIAN-132)`.

### Task 8: Version and live run

**Files:**
- Modify: the three `pyproject.toml`/`package.json` versions to 0.6.0, `CHANGELOG` if the repo has one.

- [ ] **Step 1:** Set 0.6.0; run the gate (`scripts/check.sh`).
- [ ] **Step 2: Live run (controller, Claude subscription, not in CI)** on `meridian_integ_test`: plant a unit mismatch (a caller's flow step reads `size` as megabytes; the provider's contract detail gives `size_bytes`), ratify, press "Review all plans": the agent raises it on one of the two documents. Record the run's duration and findings in the PR text.
- [ ] **Step 3: Commit** `chore: version 0.6.0 (MERIDIAN-132)`.
