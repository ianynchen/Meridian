# Work Order Tier Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each work order of a component plan has a tier with a reason, set by the plan agent; the owner sees it in the work queue and can change it.

**Architecture:** Declaration v28 adds two optional fields to a work order. The build of the work queue copies them into the queue entry, as it copies the title. The owner's change is stored on the queue entry and survives a rebuild, as a move does. No plan revision changes.

**Tech Stack:** Python, psycopg, yoyo, FastAPI, Next.js.

**Spec:** `docs/superpowers/specs/2026-12-09-development-stage-design.md`, Part 1 "The tier" (ticket MERIDIAN-152).

## Global Constraints

- The tiers are `small`, `standard`, `complex`. No model name is in a plan, a queue entry or this page: the settings map a tier to a profile later (MERIDIAN-153).
- The plan agent gives the tier; no code rule raises or lowers it.
- A component work order with no tier, or with a value that is not a tier, is `standard` with no reason. An integration work order has no tier (None), and the owner cannot give it one.
- The owner's choice survives a rebuild while the work order is in the queue. A choice that equals the plan's tier is no longer "set by you".
- A change of the tier never changes a wave, a rank or `moved`, and a move never changes the tier.
- A merged declaration version is frozen: v28 is a new file, v27 does not change.
- Each prompt file keeps its front matter: `version` plus 1, `updated: 2026-12-10`, and `hash` = the first 12 hex of the sha256 of the body without the trailing newline.
- All text on the page is STE. Page work goes through impeccable, with rendered screenshots at desk and phone width. Tests use only `_test` databases.

## Decisions

- The migration is `0038-work-order-tier` and depends on `0036-ticket-link`: `0037-check-command` is on another open branch, and the two do not touch the same table.
- A queue built before this migration shows `standard` with no reason until its next build.

## Review Focus

1. A queue stored before the migration: the page reads it, and a move on it works. Task 1.
2. The owner sets `complex`, then the plan gets a new revision whose agent says `small`, and the owner rebuilds: the tier is `complex`, "set by you", with no agent reason that contradicts it. Task 1.
3. The queue was rebuilt in another tab before the owner changes a tier: refused with the text that a move gives. Task 1.
4. A plan under v27 opens, saves and ratifies as before under v28. Task 1.

---

### Task 1: Declaration v28, the prompts, the queue, the store and the API

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v28.yaml`, `packages/meridian-core/src/meridian/adapters/store/migrations/0038-work-order-tier.py`, `packages/meridian-core/tests/unit/test_docmodel_v28.py`
- Modify: `application/docmodel/queue.py`, `application/ports.py` (`QueueEntryRow`), `adapters/store/store.py` (`_write_entries`, `queue`), `application/authoring/service.py` (`_queue_entry`, `_queue_entry_row`, a new `set_queue_tier`), `application/assistants/prompts/plan.md`, `prompts/__init__.py` (the `plan_rules` of the component plan), `apps/meridian-api/src/meridian/adapters/api/schemas.py` and `documents.py`, the generated web client (as the repo does it), `docs/components/document-model-declaration.md`, `docs/components/plan.md`, `CHANGELOG.md`
- Test: `tests/unit/test_work_queue.py`, `tests/unit/test_declaration_freeze.py` (the pin of v28), `tests/integration/test_work_queue_store.py`, the service and API tests of the queue

**Interfaces (produces):**

```python
# v28.yaml, plan / work-orders, after `depends_on`:
- {name: tier, type: tag, values: [small, standard, complex], required: false}  # the model that starts it
- {name: tier_reason, type: text, required: false}

# queue.py
Tier = Literal["small", "standard", "complex"]
# Entry gains, with defaults so that older calls stay valid:
tier: Tier | None = None          # None: an integration work order
tier_reason: str | None = None    # the plan's reason; None when the owner set the tier
tier_set: bool = False            # set by the owner

# service.py
async def set_queue_tier(self, tdd_id: UUID, plan_id: UUID, work_order: str, tier: str) -> QueueView

# API
POST /documents/{document_id}/queue/tier   body TierIn {plan_id, work_order, tier: Literal[...]}  -> QueueOut
# QueueEntryOut gains: tier: Literal["small", "standard", "complex"] | None, tier_reason: str | None, tier_set: bool
```

`work_queue_entry` gains `tier text NULL`, `tier_reason text NULL`, `tier_set boolean NOT NULL DEFAULT false`. The migration sets `tier = 'standard'` on each existing row whose component is not `integration`.

When the owner sets the tier back to the value of the plan, the entry is as the plan gives it: `tier_set` false and the plan's reason again. The plan's tier and reason are read from the plan revision of the entry (`plan_revision_id`), so they are not stored a second time.

The guidance of `work-orders` in v28 gets one more sentence at its end: "`tier` says how much the coding agent must still work out (`small`, `standard` or `complex`), and `tier_reason` says in one sentence what decides it."

The new section of `plan.md`, between "Gaps" and "The steps":

```markdown
## The tier

For each work order, give `tier` and `tier_reason`. The tier sets the model that starts the
work order. Judge how much the coding agent must still work out after it has read the work
order and the items that it names. Do not judge the size: a large work order that the design
settles is `standard`.

- `standard` is the default. The low-level TDD settles what to build, and the agent has to
  fit it into the code.
- `complex`: one of these is true.
  - The way to build it is still open: the design gives the result, and the agent must find
    an algorithm or a structure that is not obvious.
  - It changes the behaviour of a contract that existing code already calls. A new contract,
    or a new operation that the low-level TDD writes out, is not this case.
  - Its correct result depends on timing or on recovery: two actors at the same time, a
    cancel during the work, a retry that keeps state, a clean-up after a part failure. An
    ending that only refuses an input or returns a fixed error is not this case.
- `small`: a mechanical change in one place. The agent has nothing to decide, and the same
  kind of code is already in the repository. Example: one more refusal in an operation that
  already refuses other inputs.

When you are not sure between two tiers, give `standard`. Meridian moves a work order up one
tier when two fix rounds fail.

`tier_reason` is one sentence for the owner. It names the thing that decides the tier.
Example: "Two people can accept the same block at the same time."
```

"The steps", step 5, gets the sentence: "Then give its `tier` and `tier_reason` (\"The tier\")." The `plan_rules` of the component plan get: "a work order has a `tier` and a `tier_reason`, and a new or changed work order gets its own".

- [ ] **Step 1: Write the failing tests.** Declaration: v28 is the default and differs from v27 only by the two fields and the sentence. Queue: the tier and the reason of the plan; a missing and an unknown value give `standard`; an integration entry has None; an owner tier survives a rebuild, and is dropped when the plan now gives the same tier; `move` keeps the tier fields. Store: the three fields round-trip; the migration on a row made before it. Service: set, set back to the plan's tier, an integration work order refused ("An integration work order has no tier"), a work order that is not in the queue, a rebuilt queue. API: the route, the fields, 422 on an unknown tier.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement**, then run the tests and the gate (`scripts/check.sh python && scripts/check.sh web`). Expected: PASS.
- [ ] **Step 4: Commit** `feat: a work order has a tier (declaration v28)`

### Task 2: The Plans page

**Files:**
- Modify: the `WorkQueue.tsx` of the Plans page, `apps/meridian-web/src/lib/workQueue.ts`, `apps/meridian-web/src/app/globals.css`
- Test: `apps/meridian-web/src/lib/workQueue.test.ts`

**Interfaces:** Consumes `tier`, `tier_reason`, `tier_set` and `POST /documents/{document_id}/queue/tier`.

In the first cell of a wave row, under the title: the tier as a compact native `select` (label for a screen reader: "Tier of <work order>") and the reason after it in the muted line style. When `tier_set`, the tag "set by you" (the style of "moved by you") is in place of the reason. An entry with `tier` null has no such line. While a request runs, the control is off; a refusal shows in the page's alert and the queue is read again, as after a refused move. The focus stays on the control after a change. The lead text over the table gets one sentence: "The tier sets the model that starts a work order."

- [ ] **Step 1: Write the failing test** for the text function that gives the line (reason, "set by you", nothing).
- [ ] **Step 2:** Run it. Expected: FAIL. **Step 3: Implement**, then the gate. Expected: PASS.
- [ ] **Step 4: Render** the page with a stub API at 1280 px, 800 px and 390 px: the three tiers, a long reason, "moved by you" and "set by you" together, an integration work order, a refusal. Check the contrast, the focus ring and the keyboard.
- [ ] **Step 5: Commit** `feat: the work queue shows the tier, and the owner can change it`
