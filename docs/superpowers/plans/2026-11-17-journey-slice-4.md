# PRD → FRD journey, slice 4 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The PRD and its FRD stay consistent. A PRD save makes the FRD draft at once. A PRD ratification checks the FRD against the new PRD, raises a finding for each failure, and asks for a review that reads what changed in the PRD. The owner fixes the FRD and ratifies it again.

**Architecture:**
- Migration 0006 adds condition 3 to the derived `document_state` view, and the new review-request reason `parent_changed`.
- The service:
  - refuses FRD Ratify while the PRD is draft;
  - at each PRD ratification, raises the FRD's program-check failures as `engine:` findings and writes a `parent_changed` request;
  - refuses saves only for **new** failures, so known failures do not block other work.
- The review prompt gains the PRD diff when a `parent_changed` request is open.
- The FRD page shows "The PRD changed (revision N, not ratified)".

**Tech Stack:** as slice 3.

**Spec:**
- `docs/components/prd-frd-journey.md` §7 (all of it), and the §5 FRD page bullet "when the PRD has changed";
- DEC-0016 (a parent save makes children draft);
- FR-1.14f (a later PRD amendment raises advisory review items on the affected features).

Slice 3 (PR #34) must be merged first. This branch starts from `feat/journey-slice-3`, and its PR targets `main` only after #34 is on `main`.

## Global Constraints

- **The derived state (DEC-0016; §7):** an FRD is ratified only while all three conditions hold:
  1. its latest ratification covers its own latest revision;
  2. that ratification pins the PRD's latest ratification;
  3. that PRD ratification covers the PRD's latest revision.

  A PRD save therefore makes the FRD draft at once, and nothing is written to the FRD. A document without a parent keeps conditions 1 and 2 as today.
- **FRD Ratify** refuses while the PRD is draft. The gate reason, verbatim: `The PRD changed (revision N, not ratified)`, where N is the PRD's latest revision seq. It keeps `The PRD is not ratified` when the PRD has no ratification at all. Ratify pins the PRD's latest ratification.
- **At each PRD ratification**, for its FRD (when one exists):
  - Meridian checks the FRD's latest revision against the new PRD revision, at the save level. It raises each failure as an open item: kind `finding`, class `conflict`, rating `major`, author `engine:meridian`, anchored on the failing item's block (or on the section header when the finding has no item). Note text: the finding's message.
  - The same code on the same block is not raised twice while an open `engine:` finding for it exists.
  - Meridian writes a review request with reason `parent_changed` on the FRD's latest revision.
  - These are not agent output, so FR-1.15 does not apply.
  - The PRD ratification is refused while a run works on the FRD, with `The FRD has a run working; wait for it to finish`.
- **Known failures do not block other work (§7):** every save path refuses only for a failure that its base revision does not already have. `save` (block edit) and `add_item` now use `_new_failures`, as suggestions already do. Example: the FRD cites `GOAL-ACME-002`, which the new PRD removed; the owner edits an unrelated block, and the save succeeds.
- **The `parent_changed` review:**
  - It reads the PRD diff, as a unified diff of the rendered markdown (with block markers), between two revisions:
    - **from:** the PRD revision that the FRD's latest ratification pins, or, before any FRD ratification, the revision that the extract run read (the PRD's `extract` run's `base_revision_id`);
    - **to:** the PRD's latest ratified revision.
  - It raises judgement findings on the affected features, with the rating the agent gives (FR-1.14f).
  - When no `parent_changed` request is open, the prompt says so.
- **Rules from slices 2 and 3 that stay:**
  - one running run per document;
  - prompts only in Markdown files;
  - generic generators;
  - live tests are owner-run;
  - the gate is `scripts/check.sh`, chained with `&&`, never piped.

## Review Focus

1. **PRD save, then the FRD page.** The FRD shows draft and "The PRD changed (revision N, not ratified)". FRD Ratify is refused with that reason.
2. **PRD ratified again after a goal was removed.** The FRD gets one major `conflict` finding naming the goal. A second PRD ratification with the same failure raises no duplicate.
3. **An unrelated FRD edit while that finding is open.** It saves. An edit that adds a new unresolved reference is refused.
4. **Review on the FRD after the PRD change.** The prompt contains the PRD diff. The run completes the `parent_changed` request.
5. **PRD Ratify while the FRD has a Draft-details run working.** It is refused with the verbatim reason, and nothing changes.

---

### Task 1: Migration 0006 — condition 3 and `parent_changed`

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0006-parent-changed.py`
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (the reason literal, if one exists)
- Test: `packages/meridian-core/tests/integration/test_store_parent_state.py`

**Interfaces:**
- **Produces:**
  - `document_state` recreated with condition 3: when the latest ratification pins a parent ratification, that parent ratification must also cover the parent's latest revision.
  - `review_request.reason` CHECK gains `parent_changed`, following the pattern of migration 0004's reason change.
  - The rollback restores both.

- [ ] **Step 1: Failing tests** (store level, through the service helpers of `tests/integration/test_frd.py`):
  - An FRD ratified against a PRD ratification is `ratified`.
  - After a PRD block edit (a new PRD revision, not ratified) the FRD is `draft`.
  - After the PRD is ratified again, the FRD is still `draft`, because it pins the old ratification.
  - A PRD's own state is unchanged by the migration.
  - A `parent_changed` request can be inserted.
  - The migration rolls back and applies again.
- [ ] **Step 2:** Run. FAIL. **Step 3:** Implement. **Step 4:** `scripts/check.sh python` PASS.
- [ ] **Step 5:** Commit `feat(store): an FRD is draft while its PRD is draft; parent_changed requests`.

### Task 2: The service — FRD gate, PRD-ratification effects, known failures

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py`
- Test: `packages/meridian-core/tests/integration/test_parent_changes.py`

**Interfaces:**
- **Consumes:** Task 1.
- **Produces:**
  - `gate()` for a document with a parent adds `The PRD changed (revision N, not ratified)` when the parent's latest ratification does not cover its latest revision. `ratify` refuses with it.
  - `parent_status(document_id: UUID) -> ParentStatus | None`: frozen dataclass `ParentStatus(parent_id: UUID, latest_seq: int, ratified: bool)`, or `None` without a parent.
  - `ratify` of a document that has a child:
    - It refuses first, with `RatificationRefused("The FRD has a run working; wait for it to finish")`, when a run works on the child.
    - After the ratification, it raises the child's save-level failures against the new parent revision as Global Constraints says (kind, class, rating, author, anchor, no duplicates), and writes a `parent_changed` request on the child's latest revision.
    - When the child has no revision, there is nothing to check.
    - Use the store's existing raise and request paths. If the store cannot do the ratification and the child writes in one transaction without a large change, do them in sequence and add a `shortcut:` comment that names the failure window.
  - `save` (block edit) and `add_item` refuse only for `_new_failures(final, before, parent)` plus `_door_findings`, as suggestions do.
  - `parent_diff_base(document_id: UUID) -> UUID | None`: the PRD revision id the diff starts from (Global Constraints), or `None` without a parent.

- [ ] **Step 1: Failing tests**, over a ratified PRD (goals G1, G2) and an FRD with two accepted features that claim them, reviewed and ratified:
  - A PRD block edit → `gate(frd)` lists `The PRD changed (revision 2, not ratified)`, and FRD ratify raises it.
  - A PRD edit that deletes G2, then PRD review and ratify → the FRD has one open `finding`, class `conflict`, rating `major`, author `engine:meridian`, whose note names `GOAL-ACME-002`, on FEAT-ACME-02's block. It also has one open `parent_changed` request.
  - Ratifying the PRD again (after another edit, review and ratify that keep G2 deleted) raises no second finding for the same block.
  - With the finding open, a block edit of the FRD's first feature's name saves.
  - A block edit that sets a goal to `GOAL-ACME-009` raises `ChecksFailed`.
  - PRD ratify while a detail run works on the FRD raises `RatificationRefused` with the verbatim reason, and no new PRD ratification exists.
  - `parent_diff_base(frd)` is the revision the FRD's latest ratification pins, and before any FRD ratification it is the extract run's base revision.
  - `parent_status` reports `latest_seq` and `ratified`.
- [ ] **Step 2:** Run. FAIL. **Step 3:** Implement. **Step 4:** `scripts/check.sh python` PASS.
- [ ] **Step 5:** Commit `feat(core): a PRD ratification checks its FRD; known failures do not block saves`.

### Task 3: The review reads what changed in the PRD

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/review.md` (a `# What changed in the parent` part, `$parent_diff`), `review-system.md` (a `parent_changed` rule), `prompts/__init__.py`, `runner.py`
- Create: `prompts/no-parent-change.md` (`No review request asks about a change in the parent.`)
- Test: `packages/meridian-core/tests/integration/test_review_runner.py`, `packages/meridian-core/tests/unit/test_prompts.py`

**Interfaces:**
- **Consumes:** `parent_diff_base` (Task 2).
- **Produces:**
  - `review_prompt(..., parent_diff: str | None)`. `None` renders `no-parent-change.md`.
  - The runner passes a unified diff when an open request has reason `parent_changed`. The diff is `difflib.unified_diff` over the lines of `render_markdown` of the from and to PRD revisions, with `fromfile="PRD revision <seq>"` and `tofile="PRD revision <seq>"`. The to revision is the PRD's latest ratified revision.
  - `review-system.md` gains this rule:

    > A request of reason `parent_changed` means the parent changed. Read what changed. Raise a finding on each feature the change affects, with the rating you judge. Example: "FEAT-ACME-02 sends email alerts, but the PRD now says no email notifications." Do not raise a finding that an open `engine:` finding already states.

- [ ] **Step 1: Failing tests:**
  - The prompt test: placeholders are filled verbatim, and `None` gives the no-change text.
  - The runner test: after a PRD change and ratification (Task 2's helper), a review run on the FRD sends a prompt that contains `--- PRD revision 1` and the deleted goal's line with a leading `-`. A scripted review output completes the `parent_changed` request.
  - A PRD review prompt contains the no-change text.
- [ ] **Step 2:** Run. FAIL. **Step 3:** Implement. **Step 4:** `scripts/check.sh python` PASS.
- [ ] **Step 5:** Commit `feat(agents): the FRD review reads the PRD diff on parent_changed`.

### Task 4: API and page

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/documents.py`, `schemas.py`, the regenerated `openapi.json` and `api.d.ts`, `apps/meridian-web/src/app/documents/[id]/page.tsx`
- Test: `apps/meridian-api/tests/test_slice4.py`, `apps/meridian-api/tests/test_documents.py` (only if paths change; none are planned)

**Interfaces:**
- **Consumes:** `parent_status` (Task 2).
- **Produces:**
  - `DocumentDetail.parent_notice: str | None`: `The PRD changed (revision N, not ratified)` when the parent is draft, else `None`.
  - On the page, the FRD shows `parent_notice` in a `role="status"` paragraph under the Parent PRD link.
  - The item list already shows the engine findings. Their author shows as today.

- [ ] **Step 1: Failing test:**
  - Through the API: PRD ratified, extract, accept both features, review, ratify the FRD.
  - A PRD block edit → the FRD detail has `state == "draft"` and `parent_notice == "The PRD changed (revision 2, not ratified)"`.
  - FRD ratify → 409 with that text.
- [ ] **Step 2:** Run. FAIL. **Step 3:** Implement and regenerate the types. **Step 4:** `scripts/check.sh` PASS.
- [ ] **Step 5:** Commit `feat(api,web): the FRD page shows when its PRD changed`.

### Task 5: Docs

**Files:**
- Modify: `docs/RUNBOOK.md` (what happens to the FRD when you change and ratify the PRD; how to clear an engine finding by fixing the FRD), `CHANGELOG.md`, `docs/components/prd-frd-journey.md` ("Built in slice 4" note with this plan's rulings: class `conflict` and rating `major` for engine findings; known failures by base comparison instead of matching open engine findings; the diff base)

- [ ] **Step 1:** Update the docs in plain, short sentences.
- [ ] **Step 2:** `scripts/check.sh` PASS.
- [ ] **Step 3:** Commit `docs: slice 4 runbook, changelog and journey notes`.
