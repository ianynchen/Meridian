# PRD → FRD journey, slice 2 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner works a PRD to ratification: edit blocks, ask the agent to revise (suggestions accepted one by one), run reviews, settle items (with reopen and overrule), and ratify when the gate allows.

**Architecture:** The core gains two check levels, declaration v5 (the `finding` kind), a `suggestion` table with accept-saves-at-once, the balance acts on items, and two new agent verbs (revise, review) that store their whole result and finish their run in one transaction. The API exposes blocks, suggestions, items, review and ratify; the document page becomes blocks by section with per-block Edit.

**Tech Stack:** as slice 1 (Python 3.13, FastAPI, psycopg 3, yoyo, Tradewind v0.14.0, Next.js 16, openapi-fetch).

**Spec:** `docs/components/prd-frd-journey.md` (§2 "Accepting a suggestion", "Two levels of checks", "Meridian assigns every item id", repair loop; §3 revise and review rows and bullets; §4; §5), DEC-0019, DEC-0020.

## Global Constraints

- Completeness level = finding codes `section-missing` and `ref-uncovered`. Every other code is save level. Saves, accepted suggestions, agent output and raised items run the save level only; Ratify also runs the completeness level and refuses on any completeness finding (DEC-0020 rule 8).
- Raising items runs only the item checks (`review-kind-unknown`, `review-rating-unknown`, `review-anchor-unresolved`, `rating-forced`), never document checks (third-review M-A).
- The document is always a saved revision except during the operator's own edit; accepting a suggestion applies it to the latest revision and saves in one transaction (DEC-0020 rules 1–3).
- A suggestion is one item with the items that belong to it; a split or merge is one suggestion (DEC-0020 rule 2). A suggestion whose read blocks changed after the run made it is **out of date** and cannot be accepted (rule 7); each suggestion records the hash of every block it reads.
- An accepted suggestion does not close items as `edited`; only the operator's own edit does (storage decision 16).
- Ratify refuses while any suggestion waits, while a review request is open, while a blocking or major item is open, and on any completeness finding.
- Review requests: written by every save (`save`), by a rejection or deferral of a blocking or major item (`rejection`, `deferral`), and by the Review button when none is open (`requested`). A review completes every open request on the same or an earlier revision requested no later than the run started.
- DEC-0019: a review may reopen a rejected or deferred blocking/major item **once** (`thread.reopened_at`), with its evidence as a reply; a reopened item offers only **Accept the point** and **Overrule** (reason, closes `overruled`, final). The ratification snapshot keeps each item's reason and replies.
- The review closes an item `answered` only with a quote of the text that answers it.
- Meridian assigns every item id; the agent writes labels for new items (as slice 1).
- One running run per document; a revise or review run's own writes carry its `run_id` and finish the run in the same transaction.
- Repair loop: at most 3 attempts in one session; only failures the base does not already have count.
- Prompt text lives in Markdown files in `meridian/application/assistants/prompts/` (one file per prompt, `$name` placeholders), loaded by that package's `__init__.py`; no prompt text in Python code (owner, 2026-11-17).
- Live tests: `MERIDIAN_RUN_AGENT_LIVE=1`, owner-run, cheapest model, whole body under `asyncio.timeout(300)`.

## Review Focus

1. **Accepting two suggestions that touch different blocks, in either order** — both save; the second is applied to the revision the first made.
2. **A suggestion whose target block the operator just edited** — shown "out of date", Accept refused with 409, nothing saved.
3. **Pressing Review twice** — the second press is refused (run lock, 409), and one review completes every open request.
4. **Rejecting a reopened item again** — refused; only Accept the point or Overrule are allowed.
5. **Ratify with a section the agent left empty** — refused with the completeness reason shown on the page, not a 500.

---

### Task 1: Two check levels and the gate read

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/checks.py` (export the level split), `.../application/authoring/service.py` (`_propose`, `save`, `raise_items`, `ratify`)
- Test: `packages/meridian-core/tests/integration/test_check_levels.py`

**Interfaces:**
- Produces: `COMPLETENESS_CODES: frozenset[str] = frozenset({"section-missing", "ref-uncovered"})` and `ITEM_CODES: frozenset[str] = frozenset({"review-kind-unknown", "review-rating-unknown", "review-anchor-unresolved", "rating-forced"})` in `checks.py`.
- `AuthoringService.gate(document_id: UUID) -> GateStatus` — frozen dataclass `GateStatus(can_ratify: bool, reasons: tuple[str, ...], revision_seq: int | None)`. Reasons, in this order and wording: `"No saved revision yet"`, `"A suggestion is waiting"`, `"Review needed"`, `"N blocking or major item(s) open"`, then one `"<section>: <message>"` per completeness finding. `ratify` uses the same function and raises `RatificationRefused(reason)` with the first reason.
- Save level is applied in `_propose`, `save`; `raise_items` keeps only `ITEM_CODES`.

- [ ] **Step 1: Failing tests:** a save that leaves a required section empty succeeds; `gate()` then lists `"<Section title>: …"`; ratify raises `RatificationRefused` naming it; `raise_items` on a document with an empty required section succeeds; an always-must-hold failure (`id-duplicate`) still refuses a save; `gate()` on a clean, reviewed document returns `can_ratify=True, reasons=()`.
- [ ] **Step 2:** Run — FAIL. **Step 3:** Implement. **Step 4:** Run core suite — PASS.
- [ ] **Step 5:** Commit `feat(core): two check levels; the gate read`.

### Task 2: Declaration v5 — the `finding` kind

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v5.yaml` (copy of v4 with `version: 5` and the changes below)
- Modify: `packages/meridian-core/src/meridian/domain/docmodel/content.py` (`ReviewItem` gains `class_: str | None = Field(None, alias="class")`), the service's thread creation (store `class`), `tests/unit/test_declaration_freeze.py` (`PINS[5]`), `tests/unit/test_docmodel_v4.py` (version expectations)
- Test: `packages/meridian-core/tests/unit/test_docmodel_v5.py`

**Interfaces:**
- v5 `item_kinds` adds `finding: "A problem in text that exists: ambiguous, conflicting or missing (FR-2.2)."` and a declared class list `finding_classes: [ambiguous, conflict, missing]` (loader and `Declaration` model gain `finding_classes: tuple[str, ...] = ()`).
- Check: a `finding` without a class, or with a class not in `finding_classes` → new code `review-class-invalid` (save level and item level; add it to `ITEM_CODES`). Other kinds must not carry a class (same code).
- The output schema for review items allows `class` (enum of `finding_classes`) as an optional property.
- v1–v4 stay byte-identical.

- [ ] **Step 1: Failing tests:** v5 loads, is the default; `finding` with `class="conflict"` passes `check_document`; missing or unknown class → `review-class-invalid`; a `question` with a class → `review-class-invalid`; `raise_items` with a finding stores `class` on the thread.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** Core suite PASS (freeze test pins v5).
- [ ] **Step 5:** Commit `feat(docmodel): declaration v5 with the finding kind (FR-2.2)`.

### Task 3: Migration 0004 and the balance acts

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0004-suggestions-and-balance.py` (this task's part: thread and review_request changes; Task 5 adds the suggestion table to the same migration file)
- Modify: `ports.py`, `store.py`, `service.py` (`_settle`, new acts), `items_snapshot`
- Test: `packages/meridian-core/tests/integration/test_balance.py`

Migration (this task):
```sql
ALTER TABLE thread ADD COLUMN reopened_at timestamptz;
ALTER TABLE thread DROP CONSTRAINT <state check>;  -- find the name in pg_constraint, as 0002 did
ALTER TABLE thread ADD CONSTRAINT thread_state_check CHECK (state IN
  ('open','accepted','rejected','edited','answered','addressed','withdrawn','deferred','overruled'));
ALTER TABLE review_request DROP CONSTRAINT <reason check>, DROP CONSTRAINT <reason/thread check>;
ALTER TABLE review_request ADD CONSTRAINT review_request_reason_check
  CHECK (reason IN ('save','rejection','deferral','requested'));
ALTER TABLE review_request ADD CONSTRAINT review_request_thread_check
  CHECK ((reason IN ('rejection','deferral')) = (thread_id IS NOT NULL));
```
(`parent_changed` comes with slice 4.)

**Interfaces:**
- `defer_item` on a blocking or major item writes a `deferral` request (same rule as `rejection` in `_settle`).
- `AuthoringService.request_review(document_id, actor) -> ReviewRequestRow` — human only; writes a `requested` request on the latest revision when none is open, else returns the oldest open one.
- `AuthoringService.reopen_item(thread_id, evidence: str, actor) -> ThreadRow` — engine/agent only; allowed only on a `rejected` or `deferred` blocking/major item with `reopened_at IS NULL`; sets `state='open'`, `reopened_at=now()`, adds `evidence` as a reply. Else `ValueError`.
- `AuthoringService.overrule_item(thread_id, reason: str, actor) -> ThreadRow` — human only; allowed only on an open item with `reopened_at` set; closes `overruled` with `reason`.
- On a reopened open item, `reject_item` and `defer_item` raise `ValueError("A reopened item can only be accepted or overruled")`; `accept_item` is allowed for every kind (questions included).
- `items_snapshot` adds `state_reason` and `replies: list[str]` (message bodies in order).

- [ ] **Step 1: Failing tests:** deferral of a major item writes a `deferral` request; advisory deferral writes none; `request_review` writes one `requested` request and a second call returns it; `reopen_item` reopens once and a second reopen raises; reject/defer on a reopened item raise; overrule closes `overruled` and the gate no longer counts it; overrule on a never-reopened item raises; the ratification snapshot holds reasons and replies.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(core): deferral and requested reviews; reopen once; overrule (DEC-0019)`.

### Task 4: The revise output schema and its validation

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/docmodel/schema.py`, `.../docmodel/instructions.py`, `packages/meridian-core/src/meridian/domain/authoring/changes.py` (label assignment for inserted items, reusing the first-draft numbering)
- Test: `packages/meridian-core/tests/unit/test_revise_schema.py`

**Interfaces:**
- `revise_schema(declaration, type_id) -> dict[str, object]` — vendor-strict JSON Schema: `{"suggestions": [{"reason": string, "changes": [change]}], "review_items": [review item]}`, where `change` is an `anyOf` with one variant per section and action:
  - narrative: `{"section": const, "action": "replace"|"delete"|"insert", "block_id": string|null, "after": string|null, "markdown": string}`
  - structured: `{"section": const, "action": ..., "block_id": string|null, "after": string|null, "item": <the section's first-draft item schema, with "label">}`
  Generic: built from the declaration like `output_schema`, no type-specific code.
- `to_change_ops(declaration, type_id, changes: Sequence[Mapping[str, object]], base: StoredContent) -> tuple[ChangeOp, ...]` — maps the agent's changes to `ReplaceBlock`/`InsertAfter`/`DeleteBlock`; inserted items get ids by the "highest number ever used plus one" rule (scan the base and every earlier revision is not needed: use the highest in the base plus one, and record the shortcut); same-suggestion labels resolve to the new ids; an unknown `block_id` → `UnknownBlock`.
- Instructions: a revise block in `instructions.py`: "Each suggestion is one item with the items that belong to it; a split or merge is one suggestion. Refer to existing blocks by their block id; give new items a label."

- [ ] **Step 1: Failing tests:** the PRD revise schema validates a sample with one narrative replace and one goal insert; `to_change_ops` turns them into ops; the inserted goal gets `GOAL-<prefix>-00(N+1)`; a ref to the new goal by label resolves; an unknown block id raises `UnknownBlock`; the generic-generators test still passes.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(docmodel): the revise schema and change mapping`.

### Task 5: Suggestions — store, accept, reject, out of date

**Files:**
- Modify: `0004-suggestions-and-balance.py` (add the table), `ports.py`, `store.py`, `service.py`
- Create: `packages/meridian-core/src/meridian/domain/authoring/suggestions.py`
- Test: `packages/meridian-core/tests/integration/test_suggestions.py`

Table:
```sql
CREATE TABLE suggestion (
  id uuid PRIMARY KEY,
  document_id uuid NOT NULL REFERENCES document(id),
  run_id uuid NOT NULL REFERENCES agent_run(id),
  base_revision_id uuid NOT NULL REFERENCES revision(id),
  ordinal int NOT NULL,
  reason text NOT NULL,                -- the agent's one-line why, citing the note
  changes jsonb NOT NULL,              -- the agent's changes as written (labels, not ids), applied together
  read_hashes jsonb NOT NULL,          -- {block_id: normalized-text hash} of every block the changes read
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','accepted','rejected')),
  state_reason text,
  accepted_revision_id uuid REFERENCES revision(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  decided_at timestamptz,
  CHECK (state <> 'rejected' OR state_reason IS NOT NULL),
  CHECK ((state = 'accepted') = (accepted_revision_id IS NOT NULL))
);
CREATE INDEX suggestion_waiting_idx ON suggestion (document_id) WHERE state = 'waiting';
```
"Out of date" is derived, not stored: a waiting suggestion whose `read_hashes` differ from the latest revision (a block changed or is gone).

**Interfaces:**
- Domain (`suggestions.py`): `read_hashes(base: StoredContent, changes: Sequence[Mapping[str, object]]) -> dict[str, str]` (every `block_id` a change targets, plus the `after` anchor of inserts); `is_out_of_date(read: Mapping[str, str], latest: StoredContent) -> bool`.
- `SuggestionRow` (ports): `id, document_id, run_id, base_revision_id, ordinal, reason, changes, read_hashes, state, state_reason, accepted_revision_id, created_at, decided_at`.
- `AuthoringService.suggestions(document_id) -> list[SuggestionView]` — `SuggestionView(row: SuggestionRow, out_of_date: bool)`, waiting first by ordinal.
- `AuthoringService.accept_suggestion(suggestion_id, actor) -> RevisionRow` — human only; refuses (`SuggestionOutOfDate(ValueError)`) when out of date; converts the stored changes with `to_change_ops(declaration, type, changes, latest)` (Task 4) **at accept time**, so new item ids are the next free ids of the latest revision and two waiting suggestions never take the same id, then applies them with `apply_changes`, runs the save-level checks (only new failures vs the latest revision count), saves the next revision (`saved_by` the operator, blocks `authored_by` the agent), writes a `save` review request, marks the suggestion accepted — **one transaction**, under the document lock and the run lock. No `edited` closes. Items anchored to deleted blocks close `withdrawn` as in save.
- `AuthoringService.reject_suggestion(suggestion_id, reason, actor) -> None` — human only; reason required.
- The gate (Task 1) gets its "A suggestion is waiting" reason from here.

- [ ] **Step 1: Failing tests** (insert suggestions directly through a store test helper with a finished run): two waiting suggestions that each insert a goal get different ids when both are accepted; accept applies and makes revision N+1 with a `save` request; two suggestions on different blocks accept in either order; a suggestion on a block edited after it was made is out of date and accept raises `SuggestionOutOfDate`, nothing saved; reject needs a reason; accept while a run works raises `RunInProgress`; an accepted suggestion does not close an open item on its block; the gate says "A suggestion is waiting" until it is decided.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(core): suggestions — accept saves at once; reject; out of date (DEC-0020)`.

### Task 6: The revise run

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py`, `.../assistants/prompts.py`, `ports.py`/`store.py`/`service.py` (`submit_suggestions`)
- Test: `packages/meridian-core/tests/integration/test_revise_runner.py`

**Interfaces:**
- `AuthoringService.submit_suggestions(document_id, suggestions: Sequence[tuple[str, Sequence[Mapping[str, object]]]], review_items, author, *, run_id: UUID, attempts: int, usage) -> list[SuggestionRow]` — base = the latest revision; each suggestion (reason, the agent's changes) is converted with `to_change_ops` and checked alone against the base (save level, only new failures), then stored as written with its `read_hashes`; review items are checked at the item level and anchored to the base; stores all suggestions, raises the items, and marks the run succeeded — one transaction, exempt from its own run lock.
- `DraftRunner.start_revise(document_id, note: str) -> RunRow` — refuses when there is no revision, or the note is blank; `start_run(document_id, "revise", latest.id)`.
- Prompt `revise_prompt(markdown_with_markers: str, items: str, waiting: str, note: str) -> str`: the full saved document **with** its `<!-- mdid:… -->` markers (so the agent can name block ids), every item with kind, rating, state, reason and replies, the waiting suggestions' reasons, and the note verbatim. System prompt = `format_instructions` + the revise block.
- Repair loop as the draft: failures of `to_change_ops` (`UnknownBlock`, `IllegalOp`) and `ChecksFailed` go back as findings.

- [ ] **Step 1: Failing tests** (fake engine): a good revise stores 2 suggestions and one item, run succeeded; the note reaches the prompt verbatim; a suggestion naming an unknown block goes back and the second attempt succeeds; three failures fail the run and store nothing; revise with no revision raises; the prompt contains the block markers.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(assistants): the revise run`.

### Task 7: The review run

**Files:**
- Modify: `schema.py` (`review_schema`), `runner.py`, `prompts.py`, `service.py`/`store.py` (`apply_review`)
- Test: `packages/meridian-core/tests/integration/test_review_runner.py`

**Interfaces:**
- `review_schema(declaration, type_id) -> dict` — `{"new_items": [review item with kind "finding" and "class"], "replies": [{"item": thread-id string, "body": string}], "answered": [{"item": string, "quote": string}], "judgements": [{"item": string, "verdict": "reason_answers" | "reopen", "evidence": string}]}`.
- `AuthoringService.apply_review(document_id, output, author, *, run_id, attempts, usage, started_at) -> None` — one transaction: raise the new items (item level, anchored to the latest revision); add replies; close each `answered` item `answered` with reason `"Answered by: “<quote>”"` (the quote must occur in the latest revision's normalized text, else a finding for the repair loop); for each judgement on an item named by an open `rejection`/`deferral` request: `reason_answers` → nothing, `reopen` → `reopen_item` (Task 3); complete every open request on the latest revision or earlier requested no later than `started_at` (engine actor); mark the run succeeded. Illegal targets (unknown thread, second reopen, reopen of an advisory item, answered on a closed item) are findings for the repair loop, checked before anything is stored.
- `DraftRunner.start_review(document_id) -> RunRow` — refuses when no review request is open; `start_run(document_id, "review", latest.id)`.
- Prompt: the full latest revision with markers; every item with kind, rating, state, reason, replies and `reopened_at`; the open requests (which name the rejected/deferred items); the rules of piece 4 (never raise a rejected item again while its block is unchanged; judge a rejection's reason; reopen at most once; close an item as answered only with a quote).

- [ ] **Step 1: Failing tests** (fake engine): a review raises a finding with a class, replies, closes a question `answered` with its quote, completes all open requests and succeeds; a quote not in the text goes back and the second attempt succeeds; `reopen` on a rejected major item reopens it with the evidence as a reply; a second reopen of the same item is a finding; the gate no longer says "Review needed" after success; a request written after the run started stays open.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(assistants): the review run`.

### Task 8: The API for slice 2

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py`, `.../schemas.py`, `apps/meridian-web/openapi.json` (regenerate)
- Test: `apps/meridian-api/tests/test_slice2.py`

**Interfaces:**
- `GET /documents/{id}` adds: `sections: [{id, title, part, blocks: [{block_id, markdown | null, fields: {} | null, label: string}]}]` (rendered from the latest revision; `label` is the item id or "" for narrative), `suggestions: [{id, reason, out_of_date, changes_markdown}]`, items gain `state`, `reason`, `replies`, `reopened`, and `gate: {can_ratify, reasons}`. Keep `revision.markdown` for the first-draft view.
- Routes:
  - `PUT /documents/{id}/blocks/{block_id}` `{markdown | fields, base_seq}` → `save(edits=[BlockEdit])`; `200 {revision_seq}`
  - `POST /suggestions/{id}/accept` → `{revision_seq}`; `POST /suggestions/{id}/reject` `{reason}`
  - `POST /documents/{id}/revise` `{note}` → `202 {run}`
  - `POST /documents/{id}/review` → `request_review` then `start_review`; `202 {run}`
  - `POST /items/{id}/accept`, `/reject {reason}`, `/defer {reason}`, `/overrule {reason}`, `/reply {body}`
  - `POST /documents/{id}/ratify` `{revision_seq}` → `200 {ratification_id}`; refused → 409 with the gate reason
- Fix: the first-draft accept route passes `base_seq` = the latest seq (it sent `None`).
- Errors: `SuggestionOutOfDate` → 409 "This suggestion is out of date: its block changed. Ask again with Revise."; `RatificationRefused` → 409 with its reason; others as slice 1.

- [ ] **Step 1: Failing tests:** each route's happy path and its main refusal (out-of-date accept 409; overrule on a non-reopened item 400; review while running 409; ratify refused with reason; block edit with a stale `base_seq` 409); the OpenAPI file is fresh.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(api): blocks, suggestions, revise, review, items, ratify`.

### Task 9: The document page for slice 2

**Files:**
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx`, `src/lib/generated/api.d.ts` (regenerate)
- Create: `src/lib/edits.ts` (the field-text conversions), `src/lib/edits.test.ts`

**Interfaces:**
- Blocks by section (narrative as wrapped text; items as `label — field: value; …`), each with **Edit**: narrative → one textarea; an item → one text box per field (lists comma-separated; tags as a `<select>` of the declared values when the API gives them, else text). Save sends `PUT …/blocks/{id}` with the current `revision.seq`; Cancel discards.
- While any Edit box is open: Accept (suggestions), Revise, Review and Ratify are disabled, with "Save or cancel your edit first."
- **Revise** box (note) → `POST …/revise`. **Suggestions** list: reason, the change as text, Accept / Reject (reason), "out of date" shown and Accept disabled.
- **Items**: kind, class, rating, state, text, replies; open: Accept (not for questions), Reject (reason), Defer (reason), Reply; reopened: only Accept the point and Overrule (reason).
- **Review** button; **Ratify** button disabled with `gate.reasons` listed when `can_ratify` is false.
- `fieldsToText(fields) -> Record<string,string>` and `textToFields(text, listFields: string[]) -> Record<string, string | string[]>` in `edits.ts`.

- [ ] **Step 1: Failing tests:** `textToFields` splits list fields on commas and trims; `fieldsToText` joins lists with ", ".
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** `bash scripts/check.sh web` PASS.
- [ ] **Step 5:** Commit `feat(web): blocks with Edit, suggestions, items, review, ratify`.

### Task 10: Live tests and docs

**Files:**
- Create: `packages/meridian-core/tests/live/test_revise_live.py`, `.../test_review_live.py`
- Modify: `docs/RUNBOOK.md` (slice 2 use), `docs/PROJECT.md`, `CHANGELOG.md`

- [ ] **Step 1: Tests** (skipped without the flag; whole body under `asyncio.timeout(TIME_CAP_SECONDS)`):
  - revise: draft → accept → revise with the note "Make every goal's success metric a number." → at least one suggestion stored; accept one → a new revision.
  - review: after a save, `request_review` → review run succeeds → every open request completed; every new item has kind `finding` and a valid class.
- [ ] **Step 2:** Without the flag: collected and skipped. The owner runs them.
- [ ] **Step 3:** Docs. **Step 4:** `bash scripts/check.sh` PASS.
- [ ] **Step 5:** Commit `test(live): revise and review; docs for slice 2`.

## Rulings made in this plan

- The first draft stays a `proposal` (slice 1); revise output uses the new `suggestion` table. Cost if wrong: two shapes for one concept until the FRD slice, when the first draft can move too.
- New item ids in a revise use "highest in the base plus one", not "highest ever used": a deleted id could be reused once. `shortcut:` comment in the code. Cost if wrong: a reused id after a delete; upgrade when TDDs cite ids (slice after milestone 1).
- `parent_changed` is not added in this migration; it comes with slice 4.
- Completeness level is two codes now (`section-missing`, `ref-uncovered`); the goal and feature coverage codes join with slice 3.
