# PRD and FRD Decisions Wait for a Design (MERIDIAN-233) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A PRD and an FRD hold their decisions in a "Decisions" section; ratification records them; they wait, with no scope, until the project's TDD is ratified, and then the TDD's decisions run proposes what each one applies to.

**Architecture:** Document model v30 gives the PRD and the FRD a `decisions` section with the `settle` rule of the TDD's `design-decisions`. `is_deciding` reads the model, so the sweep that exists records these items with no code change in the sweep. One new component, `AwaitingDesign`, knows which recorded decisions wait for a design and which TDD ends the wait. The TDD's decisions run gets one more input part and one more output record kind.

**Tech Stack:** Python 3.13 (meridian-core, FastAPI), PostgreSQL, binnacle-core 0.7.0, Next.js 16 / vitest / biome.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`, piece 3, the paragraph "A decision of a PRD or FRD". Owner decision 2026-12-21: option A (a new section with a `settle` rule).

## Global Constraints

- One responsibility per class and per file; state stays private to its class. No new method on `DraftRunner` or `AuthoringService` that holds decision logic: it goes in `application/decisions/`.
- Layers: adapters → application → domain. `uv run lint-imports --config packages/meridian-core/pyproject.toml` stays green. mypy strict.
- TDD: write the test first, run it, see it fail for the right reason, then write the code. The report of each task shows the red run.
- Run the WHOLE API suite (`apps/meridian-api`, under 2 minutes) before the report, not only the files of the task: `test_documents.py::test_the_paths` and `tests/test_page_queries.py` list each route.
- Text that a person sees is in plain English. The state name is exactly `Waits for a design`.
- `v29.yaml` does not change. A ratified document is never re-checked against v30.
- No migration is necessary. The last migration stays `0051-decision-proposals`.
- Run no command that deletes. Read nothing under `~/.config`. Never print the DSN.
- Versions: core 0.15.0, API 0.9.0, web 0.15.0, CLI 0.9.9. `CHANGELOG.md` gets one entry.

## Review Focus

1. A PRD ratified under v29 has no `decisions` section: its page, its gate and its review run must work as before (no decisions run, no error).
2. A TDD whose scope does not resolve (no registered system, no module): the waiting PRD/FRD decisions get no proposal, the run must not stay "pending" for ever, and a person can then review them by hand.
3. A PRD gets a new decision after the TDD was ratified, and the TDD has no changed item: the next TDD ratification must still start a decisions run for the waiting decision.
4. The agent writes a `WAITING:` record for an id that was not offered, or two records for one id, or none: the run repairs, and nothing is stored from a bad output.
5. The gate of a PRD must not show the two "Sextant is absent" notes (`NOT_CHECKED`), which are about a design.

---

### Task 1: Document model v30 and the authoring rule

**Files:**
- Create: `packages/meridian-core/src/meridian/domain/docmodel/v30.yaml` (a copy of `v29.yaml` with the changes below)
- Modify: `packages/meridian-core/src/meridian/application/assistants/prompts/revise-system.md` (and its header `version`, `updated`, `hash`, as the other prompt changes do)
- Modify: `packages/meridian-core/src/meridian/application/authoring/service.py` (`gate`, the `NOT_CHECKED` line)
- Test: `packages/meridian-core/tests/unit/test_docmodel_v30.py`, the gate test file that covers `not_checked`

**Interfaces:**
- Produces: section id `decisions` in the types `prd` and `frd`; `is_deciding(prd)` and `is_deciding(frd)` are True under v30.

- [ ] **Step 1: Failing tests**

```python
def test_prd_and_frd_decide_in_v30():
    decl = load_declaration(30)
    for type_id, pattern in (("prd", "PD-{prefix}-NN"), ("frd", "FD-{prefix}-NN")):
        doc_type = decl.document_type(type_id)
        section = settle_section(doc_type)
        assert section is not None and section.id == "decisions"
        assert section.item.id_pattern == pattern
        assert is_deciding(doc_type)

def test_v29_prd_does_not_decide():
    assert not is_deciding(load_declaration(29).document_type("prd"))
```

Gate test: the gate status of a PRD has `not_checked == ()`; the gate status of a TDD keeps the two notes.

- [ ] **Step 2: Run, see the failure** (`version 30: not found`).

- [ ] **Step 3: `v30.yaml`.** In `prd` (before `open-questions`) and in `frd` (before `open-questions`) add:

```yaml
      - id: decisions
        title: Decisions
        part: structured
        required: false
        guidance: "Each choice that the owner made about what the product does: a business rule, a limit, a refusal. Give the question, the alternatives with why each was rejected, the choice and the rationale. A choice about how the product is built belongs in the TDD."
        holds: list
        settle: {field: state, open: pending, settled: decided, needs: [choice, rationale]}
        item:
          id_pattern: "PD-{prefix}-NN"   # FD-{prefix}-NN in the FRD
          fields:
            - {name: question, type: text, required: true}
            - {name: state, type: tag, values: [pending, decided], required: true}
            - {name: alternatives, type: text, required: true}
            - {name: choice, type: text, required: false}
            - {name: rationale, type: text, required: false}
```

- [ ] **Step 4: The gate.** In `AuthoringService.gate` the `NOT_CHECKED` notes go on a deciding document of the `design` stream only (`doc.stream == "design"`).

- [ ] **Step 5: The authoring rule.** In `revise-system.md`, section "Choices" and section "When the owner leaves it to you": when the owner's answer settles a choice, the suggestion that writes the answer and deletes the Open Questions entry also adds one item to Decisions with `state: decided`, the question, the alternatives with why each was rejected, the choice and the rationale in the owner's words. Add a test through the real revise path (FakeEngine): an output that adds a `decisions` item to a PRD is saved, and `settle-open` refuses ratification while an item is `pending`.

- [ ] **Step 6: Fix each test that pins version 29 as "the highest"** (3 places in the test trees), run the core unit suite, commit.

### Task 2: Ratification records the decisions of a PRD and an FRD

**Files:**
- Test: `packages/meridian-core/tests/` next to the tests of `run_decisions` and of `_DecisionsPart`
- Modify: only what the tests show to be wrong

**Interfaces:**
- Consumes: Task 1.
- Produces: a ratified PRD/FRD with a decided item gets a decisions run; each recorded decision has a domain proposal and NO scope proposal (`decision_proposals_of` has no row for it).

- [ ] **Step 1: Failing tests, through the real path (store + FakeEngine):**
  - `test_a_ratified_prd_records_its_decision`: ratify a PRD with `PD-X-01` decided → `can_record_decisions` is True → the run succeeds → Binnacle holds one short-term decision with `metadata["item"] == "PD-X-01"`, and no proposal row.
  - `test_a_prd_record_with_applies_to_is_refused`: the output has `APPLIES TO` → problem code `decisions-applies` (the rule in `decision_proposals.resolve` for a document with no scope).
  - `test_an_frd_waits_for_the_prd_decisions`: the FRD's gate has the reason `DECISIONS_PENDING` while the PRD's decisions are not recorded.
  - `test_a_prd_review_gets_the_decisions_part`: a review run of a PRD under v30 succeeds.
  - `test_a_v29_prd_starts_no_decisions_run` (Review Focus 1).
- [ ] **Step 2: Run; fix the causes that the red tests show; run the core suite; commit.**

### Task 3: `AwaitingDesign` and the state "Waits for a design"

**Files:**
- Create: `packages/meridian-core/src/meridian/application/decisions/awaiting.py`
- Modify: `application/decisions/model.py` (`WaitingDecision.waits_for_design: bool = False`), `application/decisions/waiting.py` (fill it), `application/decisions/promotion.py` (refuse), `apps/meridian-api/src/meridian/adapters/api/schemas.py` + `decisions.py` (the field), the composition root that builds `WaitingDecisions` and `Promoter`
- Test: `packages/meridian-core/tests/.../test_awaiting_design.py`, `apps/meridian-api/tests/test_decisions.py`

**Interfaces:**
- Produces:

```python
class AwaitingDesign:
    def __init__(self, reads: DocumentReads, binnacle: Binnacle, proposals: DecisionProposalStore) -> None: ...

    async def design_of(self, document_id: UUID) -> UUID | None:
        """The ratified TDD below a PRD or an FRD (PRD → FRD → TDD); None when there is none,
        and None for a document of the design stream."""

    async def waits(self, decision: Decision) -> bool:
        """True: the decision came from a PRD or an FRD, has no scope proposal, and
        `design_of` its document is None."""

    async def waiting_for(self, tdd_id: UUID) -> list[Decision]:
        """The short-term decisions with an open `promote` request that came from the FRD
        and the PRD above this TDD and have no scope proposal, oldest request first."""
```

- `Promoter` raises `BadPromotion("This decision waits for a design.")` when `waits` is True (API: 422).
- `GET /decisions/waiting` rows carry `waits_for_design`.

- [ ] **Step 1: Failing tests:** `design_of` (no FRD; FRD with a draft TDD; FRD with a ratified TDD; a TDD id → None); `waits` (PRD decision with no TDD → True; after the TDD is ratified → False; a TDD decision with no proposal → False); `waiting_for` (takes PRD and FRD decisions, leaves one that has a proposal, leaves a declined one); the promotion is refused with the exact message; the API row has the field.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Whole API suite + core suite. Step 5: Regenerate `openapi.json` and `api.d.ts` as the repo does; commit.**

### Task 4: The TDD's decisions run proposes the scope of the waiting decisions

**Files:**
- Modify: `application/assistants/decision_proposals.py` (parser + input), `application/assistants/prompts/decisions.md` and `decisions-system.md` (+ headers), `application/assistants/verbs.py` (`run_decisions`), `application/assistants/runner.py` (`_to_record`, `start_decisions`)
- Test: next to the tests of `decision_proposals` and of `run_decisions`

**Interfaces:**
- Consumes: `AwaitingDesign.waiting_for`, `DocumentScopes.of`, `resolve(raw, scope, targets)`, `DecisionProposalStore.put_decision_proposal`.
- Produces in `decision_proposals.py`:

```python
def waiting_input(decisions: Sequence[Decision]) -> list[dict[str, str]]:
    """[{"id": <decision id>, "document": <title>, "scenario": ..., "decision": ...}]"""

def split_waiting(text: str) -> tuple[str, str]:
    """(the text before the first line that starts with `WAITING:`, the text from it)."""

def waiting_records(text: str) -> tuple[dict[UUID, RawProposal], list[tuple[str, str | None, str]]]:
    """One record per `WAITING: <id>` line, with the labels APPLIES TO, RELATION and PART;
    problems as (code, id, message), code `decisions-waiting`."""
```

- The prompt gets the part `# The decisions that wait for this design` (`$waiting`). The system prompt says: for each of them write, after the last RECORD, a `WAITING: <id>` record with APPLIES TO (the modules of the components that realize what the decision is about, from each component's `realizes`; the system when no single component does), RELATION and PART; write nothing else for it.
- Run checks, each a repair problem: a waiting id with no record → `decisions-waiting-missing`; a record for an id that was not offered → `decisions-waiting-unknown`; two records → `decisions-waiting-twice`; `resolve` problems as they are.
- The waiting decisions are offered only when the TDD's scope is not None (Review Focus 2). Then `AwaitingDesign.waits` is False for them already, because the TDD is ratified, so a person can review them by hand.
- `_to_record` also returns work when the document is a TDD, its scope is not None and `waiting_for` is not empty (Review Focus 3). Its result gets the waiting list as a third element; `run_decisions(run, items, sources, waiting=())`.
- The proposals are stored after the sweep recorded the items of the run, one `put_decision_proposal` each. A second run offers only the decisions that still have no proposal, so a retry is safe.

- [ ] **Step 1: Failing tests:** parser cases (good record; unknown label text; no id; bad id); `test_the_tdd_run_proposes_scope_for_a_prd_decision` (store + FakeEngine: PRD decision recorded, TDD ratified with a registered module, output has one RECORD and one WAITING → the PRD decision has a proposal row with that module, and `GET /decisions/waiting` shows `waits_for_design == False` and the proposal); the three check codes; `test_no_scope_offers_no_waiting_and_ends`; `test_a_new_prd_decision_starts_a_run_with_no_item`.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Core suite + whole API suite. Step 5: Commit.**

### Task 5: Web

**Files:**
- Modify: `apps/meridian-web/src/app/decisions/WaitingRow.tsx` (+ test), `apps/meridian-web/src/app/documents/[id]/DecisionActs.tsx` and its caller (+ tests), `apps/meridian-web/DESIGN.md` if a new element appears
- Use the impeccable skill; check the rendered page at 1280 and 390 before the report.

- [ ] **Step 1: Failing tests (vitest):** a row with `waits_for_design` shows the text `Waits for a design` and the line "It gets what it applies to when the design of its project is ratified.", and has no Review button; the page of a PRD and of an FRD shows no Promote and no Decline button (the interim buttons that MERIDIAN-231 kept); a TDD page is as before.
- [ ] **Step 2: Run, fail. Step 3: Implement with the components that exist (the status element of `WaitingRow`). Step 4: `pnpm test`, `pnpm exec biome check`, rendered check. Step 5: Commit.**

### Task 6: Documents and versions

- [ ] `docs/components/promotion-flow.md` and `docs/components/decisions-pages.md`: the state "Waits for a design", `AwaitingDesign`, the `WAITING:` record. The spec's sentence "Today a PRD or FRD yields no swept decision; MERIDIAN-233 adds that." becomes the fact. `docs/ARCHITECTURE.md`: model v30.
- [ ] Versions and `CHANGELOG.md` as in Global Constraints. Commit.

## Not in this plan

- A `research` ref on a PRD/FRD decision item (the TDD's item has one). Add it when a research claim must be traced to a business rule.
- What a PRD or FRD run reads of the standing decisions (spec, "A PRD or FRD run has no module"): MERIDIAN-222.
- Acceptance-criterion coverage by work orders: MERIDIAN-237.

## Changed while building

- MERIDIAN-231 had already removed the interim Promote and Decline buttons, so Task 5 changed only `WaitingRow`.
- `AwaitingDesign` also has `waiting_ids` (the batch form of `waits`) and `propose` (stores the scope proposals).
- The loop over the open `promote` requests moved to `decisions/queued.py` (`open_promotions`), shared by `WaitingDecisions` and `AwaitingDesign`.
- The review prompt of a PRD and an FRD drops the "cannot check" design lines.
- `Promoter` reads the decision first and checks the wait only for a decision that exists; the "No decision" refusal stays after the domain check.
