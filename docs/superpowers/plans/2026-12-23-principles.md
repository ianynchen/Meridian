# Principles (MERIDIAN-239) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person writes a decision by hand, says that it applies to everything, and says which kind of work reads it.

**Architecture:** One value object, `Applies`, holds what a person declares (everything or systems and modules, and the readers). It writes and reads the subject references of a Binnacle decision; each act that puts a decision in force takes it. `RunDecisions` filters by reader. A new component, `DecisionRecorder`, records a decision that has no relation.

**Tech Stack:** Python 3.13, binnacle-core 0.8.0 (no change), FastAPI, Next.js, vitest. No migration.

**Spec:** `docs/superpowers/specs/2026-12-23-principles-design.md` (read it first; it wins over this plan).

## Global Constraints

- Componentized design: one responsibility for each class and file, encapsulated state. No copy of a rule in two callers.
- Layers adapters -> application -> domain; `uv run lint-imports` (from `packages/meridian-core`), mypy strict, `ruff check` and `ruff format --check` stay clean.
- TDD: write the failing test from the intent, through the real path, see it red, then the code.
- References (role `subject`): kind `everything`, identifier `everything`; kind `work`, identifier `design` or `code`. Read by both = no `work` reference.
- Texts, exact: `Select Everything, or at least one system or module.` / `Select who reads it.` / `This decision is recorded already.` / `Everything excludes systems and modules.` (the last one: API only; the form cannot send it).
- Everything that involves an earlier decision stays one Binnacle call.
- A prompt body that changes gets `version` + 1 (once against origin/main), `updated: 2026-12-23` and the new `hash` (`tests/unit/test_prompts.py` prints it).
- Versions: core 0.21.0, API 0.13.0, CLI 0.9.14, web 0.19.0 (Task 7 only).
- DB tests: `MERIDIAN_TEST_DSN="$(cat <given path>)" uv run pytest …` from `packages/meridian-core`; never print the DSN.
- Core tasks also run `tests/architecture`, `tests/unit` and, for the API, the whole suite of `apps/meridian-api/tests` (it guards the list of routes).
- Run no command that deletes. Read nothing under `~/.config`. Do not push.
- UI: `apps/meridian-web/DESIGN.md`, the skill impeccable, and a rendered screenshot check, wide and narrow.

## Review Focus

1. An imported decision with a subject of another kind (`component:c1`) gets "Everything": it leaves "Not pinned" and keeps that subject. (Task 1)
2. A request with no `readers`: refused with 422. It never turns a "design only" decision into one for both. (Task 1)
3. The agent proposed two modules and the person selects "Everything": the request has no module. (Task 5)
4. No system and no module is registered: "Everything" can be selected and takes the focus. (Task 5)
5. "Record" is pressed two times, or again after a lost answer: one decision, and the second gets "This decision is recorded already." (Task 4)

---

### Task 1: What a person declares

Paths are under `packages/meridian-core/src/meridian/application/` unless they start with `apps/`.

**Files:**
- Modify: `subjects.py`, `decisions/declared.py`, `decisions/catalog.py`, `decisions/model.py`, `decisions/promotion.py`, `decisions/rescope.py`, `decisions/revise.py`, `decisions/unpinned.py`
- Create: `decisions/statement.py`
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py`, `apps/meridian-api/src/meridian/adapters/api/decisions.py`
- Test: new `tests/unit/test_applies.py`; `tests/integration/test_decisions_promotion.py`, `test_decisions_rescope.py`, `test_decisions_revise.py`, `test_unpinned_decisions.py`; `apps/meridian-api/tests/test_decisions.py`, `test_decisions_pages.py`

**Interfaces (produces):**
- `subjects.py`: `EVERYTHING_KIND`, `WORK_KIND`; `Work = Literal["design", "code"]`; `BOTH: Final[frozenset[Work]]`; `is_subject(r)` unchanged (system or module); `is_declared(r: Ref) -> bool` (role `subject` and one of the four kinds); `is_pinned(d)` = a system, a module or everything; `readers_of(d: Decision) -> frozenset[Work]` (its `work` references, else `BOTH`).
- `declared.py`: replaces `subject_refs`:

```python
@dataclass(frozen=True)
class Applies:
    """What a decision applies to, and who reads it."""
    systems: frozenset[UUID] = frozenset()
    modules: frozenset[UUID] = frozenset()
    everything: bool = False
    readers: frozenset[Work] = BOTH

    def refs(self) -> list[Ref]: ...          # everything, systems, modules (each sorted), then work; no work for BOTH
    @classmethod
    def of(cls, d: Decision) -> "Applies": ...
```

- `catalog.py`: `EVERYTHING: Final = ScopeEntry(UUID(int=0), "everything", "everything")`; `ScopeCatalog.choices() -> list[ScopeEntry]` = `[EVERYTHING, *await self.all()]` (`all()` stays: the pin pass must not offer it to the agent); `require(applies: Applies) -> None` with the texts of Global Constraints, then today's checks.
- `model.py`: `ScopeEntry.kind` gets `"everything"`; `Promotion(applies: Applies, domain, relation, target, part)`; `Revision(statement: Statement, relation, part)`.
- `statement.py`: `Statement(outcome, scenario, reasoning, applies: Applies, domain)`, frozen: `stripped() -> Statement`; `require_complete() -> None` (`BadPromotion("Write the decision, its context and its reasoning.")`); `said_by(d: Decision) -> bool` (texts, domain and `Applies.of(d)`); `new() -> NewDecision` (source `SOURCE`, refs `applies.refs()`). It takes `_stripped` and `_says` out of `revise.py`. `model.py` must not import `statement.py` in a cycle: put `Revision` in `statement.py` if it does.
- `ScopeChanger.change(decision_id: UUID, applies: Applies, actor: Actor, domain: str | None = None) -> UUID`: removes each `is_declared` reference, keeps the others, adds `applies.refs()`; "The decision applies to this now." when `Applies.of(old) == applies` and the domain is the same.
- `unpinned.py` `_hint`: a subject that is not `is_declared`.
- `schemas.py`: `ScopeEntryOut.kind` + `everything`; a base `AppliesIn` with `systems: list[UUID] = []`, `modules: list[UUID] = []`, `everything: bool = False`, `readers: list[Work]` (required) and `applies() -> Applies`; `PromotionIn`, `ScopeIn`, `RevisionIn` extend it.
- `GET /decisions/scopes` gives `choices()`.

- [ ] **Step 1: Write the failing tests.**

```python
# test_applies.py
def test_both_readers_make_no_reference():
    assert Applies(everything=True).refs() == [Ref(role="subject", kind="everything", identifier="everything")]
def test_one_reader_is_a_reference():
    assert Applies(modules=frozenset({M}), readers=frozenset({"design"})).refs() == [
        Ref(role="subject", kind="module", identifier=str(M)),
        Ref(role="subject", kind="work", identifier="design"),
    ]
@pytest.mark.parametrize("a", [Applies(everything=True), Applies(systems=frozenset({S}), modules=frozenset({M})),
                               Applies(everything=True, readers=frozenset({"code"}))])
def test_a_decision_gives_back_what_was_declared(a): assert Applies.of(decision(refs=a.refs())) == a
```

  Integration: `test_promote_for_everything_and_design` (the refs of the long-term decision); `test_nothing_selected_is_refused`, `test_no_reader_is_refused`, `test_everything_with_a_module_is_refused` (exact texts); `test_from_everything_to_a_module_and_back_keeps_the_other_references` (the decision has evidence and `component:c1`); `test_a_change_of_the_readers_only_is_accepted`; `test_the_same_choice_is_refused`; `test_a_revision_with_other_readers_only_is_accepted`; `test_a_decision_for_everything_is_not_in_not_pinned` (with `component:c1`, which stays). API: `test_a_scope_change_with_no_readers_is_422`, `test_the_scopes_start_with_everything`. Change the calls of the existing tests to `Applies(...)`.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the files above, `tests/unit`, `tests/architecture`, `test_pin_pass.py`, `test_decision_links.py`, `test_development_prdecisions.py`, `test_awaiting_design.py` and the API suite: pass.**
- [ ] **Step 5: Commit** `feat: a decision applies to everything and names its readers`

---

### Task 2: What the lists and pages show

**Files:**
- Modify: `decisions/refs.py`, `decisions/model.py`, `decisions/promoted.py`, `decisions/page.py`, `decisions/waiting.py` (core); `schemas.py` (API)
- Test: `tests/integration/test_decisions_pages.py`, `test_decisions_waiting.py`, `tests/unit/test_decision_view.py`; `apps/meridian-api/tests/test_decisions_pages.py`

**Interfaces:**
- Consumes: `EVERYTHING`, `EVERYTHING_KIND`, `readers_of`.
- Produces: `applies_of(d, entries)` gives `(EVERYTHING,)` for a decision with that reference; `readers: tuple[Work, ...]` (order `design`, `code`) on `PromotedRow`, `RelationTarget`, `Relation`, `DecisionPage`, and `readers: list[Work]` on `PromotedRowOut`, `RelationTargetOut`, `RelationOut`, `DecisionPageOut`.

- [ ] **Step 1: Write the failing tests:** `test_the_list_shows_everything_and_the_readers` (`[e.name for e in row.applies] == ["everything"]`, `row.readers == ("design",)`), `test_an_old_decision_has_both_readers`, `test_the_page_and_its_relations_show_the_readers`, `test_a_relation_target_shows_the_readers`; the same row through the API.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the files above and the API suite: pass.**
- [ ] **Step 5: Commit** `feat: the views of a decision show everything and the readers`

---

### Task 3: Each run reads the decisions of its kind

**Files:**
- Modify: `decisions/for_run.py`, `decisions/scopes.py`, `assistants/system_review.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (the constructor)
- Modify: `assistants/prompts/system-review.md`, `plan.md`, `plan-fix.md`, `plan-parent-items.md`, `integration-plan.md`, `review-executor.md`
- Test: `tests/integration/test_run_decisions.py`, `test_system_review_runner.py`, `test_development_decisions.py`, `test_development_prdecisions.py`; the other tests that build `RunDecisions`

**Interfaces:**
- Consumes: `readers_of`, `BOTH`, `Work`.
- Produces: `RunDecisions(reads: DocumentReads, scopes, designs, systems, sweep)`; `for_document(document_id)`: plan work (a `plan` or an `integration-plan`) reads both kinds, each other document `design`; `for_plan_review(tdd_id: UUID) -> list[Decision]`: the scope of the TDD, both kinds (`system_review.py` calls it); `for_work_order(tdd_id, component)`: `code`. `scopes.py`: `PLAN_TYPES: Final = frozenset({"plan", "integration-plan"})`, used by both files. `DecisionSweep.promoted_for` does not change.
- The rule in one private method: keep `d` when `readers_of(d) & work`.

**Prompts:** in each of the six files, where a finding (or the `call` of a `parent` entry) is about an item that does not obey a decision in force, add one sentence with this meaning: "Name the decision by its id and write the text of its rule: the run that corrects the document may not have it." In `system-review.md` it replaces "`note` names the decision by its id."

- [ ] **Step 1: Write the failing tests** with three decisions on module Api: `design`, `code`, and one with no `work` reference (`world.long_term("d", ("module", world.api.id), ("work", "design"))`; widen the type of its `subjects`):
  - `test_a_tdd_and_a_low_level_tdd_read_design_and_both`, `test_a_prd_does_not_read_a_code_only_principle` (subject `everything`)
  - `test_a_plan_and_an_integration_plan_read_both_kinds`
  - `test_a_work_order_reads_code_and_both`
  - `test_a_plan_run_prompt_has_the_code_only_line_and_a_tdd_run_prompt_does_not` (as `authoring_prompt`)
  - `test_a_tdd_review_prompt_does_not_have_the_code_only_line` (as `review_prompt`)
  - `test_everything_is_read_by_a_run_with_no_scope`
  - in `test_system_review_runner.py`: `test_the_review_of_all_plans_reads_both_kinds`, and `test_the_text_of_a_code_only_rule_reaches_the_fix_of_the_tdd` (the scripted finding's `note` has the rule; the next fix run of the TDD has it in its prompt)
  - in `test_development_decisions.py`: the coding brief and the list of the check have the code-only line and not the design-only one
  - in `test_development_prdecisions.py`: `test_a_decision_that_becomes_design_only_closes_its_finding` (by `ScopeChanger`, as the re-scope test at line 446)
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement; update versions and hashes of the prompts.**
- [ ] **Step 4: Run the files above, `test_review_decisions.py`, `test_research_runner.py`, `tests/unit`, `tests/architecture` and the CLI tests: pass.**
- [ ] **Step 5: Commit** `feat: a run reads the decisions of its kind of work`

---

### Task 4: Record a new decision

**Files:**
- Create: `decisions/record.py` (`DecisionRecorder`), `decisions/inforce.py` (`all_in_force`)
- Modify: `decisions/promoted.py`, `decisions/unpinned.py` (they use `all_in_force` in place of their own loops)
- Modify: `apps/meridian-api/.../schemas.py`, `decisions.py`, `documents.py` (`AppDeps`), `app.py`; `apps/meridian-cli/.../serve.py`
- Test: new `tests/integration/test_decisions_record.py`; `apps/meridian-api/tests/test_decisions.py`

**Interfaces:**
- Consumes: `Statement`, `ScopeCatalog.require`, `AlreadyRecorded`, `AppliesIn`.
- Produces: `async all_in_force(binnacle: Binnacle) -> list[Decision]` (long-term, `current`, all pages, newest first); `DecisionRecorder(binnacle, catalog).record(statement: Statement, actor: Actor) -> UUID`: strip, `require_complete`, `require`, refuse with `AlreadyRecorded(<id of that one>)` when a decision in force says the same, then one `record_long_term`; an unknown domain is `BadPromotion("The domain is not registered.")`. The read and the write are under one `asyncio.Lock`, as in `DecisionReviser`.
- `POST /decisions` with `DecisionIn(AppliesIn)`: `outcome`, `scenario`, `reasoning`, `domain`; gives `PromotedOut`; 422 for `BadPromotion`, 409 `This decision is recorded already.`

- [ ] **Step 1: Write the failing tests:** `test_a_new_decision_is_in_force_at_once` (tier `long_term`, status `current`, the actor, no relation, `document_of` is None, its refs), `test_a_run_reads_it` (`RunDecisions.for_document` of a PRD with no design gets one for everything), `test_a_missing_text_is_refused` (each of the three, blank too), `test_the_same_decision_is_refused`, `test_two_at_the_same_time_make_one` (`asyncio.gather`), `test_the_same_text_for_other_readers_is_recorded`, `test_an_unknown_domain_is_refused`; API: 200, 409, 422, and its page.
- [ ] **Step 2: Run them, see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the files above, `test_decisions_pages.py`, `test_unpinned_decisions.py`, `tests/architecture`, the API suite and the CLI tests: pass.**
- [ ] **Step 5: Commit** `feat: record a decision by hand`

---

### Task 5: The fields in the four forms, and the lists

Paths are under `apps/meridian-web/`.

**Files:**
- Regenerate: `openapi.json` (find the dump command by `grep -rn "openapi.json" --include='*.py' --include='*.md' .` from the root), then `pnpm gen:api`
- Create: `src/lib/applies.ts`, `src/lib/applies.test.ts`, `src/app/decisions/Readers.tsx`
- Modify: `src/app/decisions/AppliesTo.tsx`, `ScopeForm.tsx`, `ReviseForm.tsx`, `PromotionForm.tsx`, `AllTable.tsx`, `Decision.tsx`, `Relations.tsx`, `page.tsx`, `unpinned/page.tsx`, `[id]/page.tsx`; `src/lib/promotion.ts`, `scopeChange.ts`, `revision.ts`, `unpinned.ts`; their tests

**Interfaces (produces, `lib/applies.ts`):**

```ts
export type Work = "design" | "code";
/** What a form declares: ids of entries of the catalog, and the readers. */
export type Choice = { applies: string[]; readers: Work[] };
export const BOTH: Work[];
/** Everything takes the others out. */
export function toggled(c: Choice, scopes: Scope[], id: string, on: boolean): Choice;
/** The text that stops the submit, or null. */
export function choiceProblem(c: Choice): string | null;
export function sameChoice(a: Choice, b: Choice): boolean;
/** { everything, systems, modules, readers } */
export function choiceBody(c: Choice, scopes: Scope[]): AppliesBody;
/** "Shop, api", "everything · design only", "not pinned" */
export function scopeText(applies: { name: string }[], readers: Work[]): string;
```

- `splitByKind`, `scopeBody` and `scopeProblem` go into these; no second copy stays. `FormState`, `RevisionState`, `OldDecision` and the `Box` of "Not pinned" carry `applies` and `readers`.
- `AppliesTo`: the entry of kind `everything` first, with the label "Everything" and no kind text; while it is selected, the other checkboxes are disabled and clear. "No systems or modules yet. …" still shows when only that entry exists. `onFirst` goes to it.
- `Readers`: a fieldset "Who reads it": `Design` with "research, documents and their reviews", `Code` with "coding runs and code reviews", and the hint "Plans read both."
- Start values: Promote and "Not pinned": both readers; the forms of a decision in force: its values. `approveBody` sends both readers.
- `appliesTo` of `lib/promotion.ts` (the comparison in the promotion form) adds the readers of the target.
- The lead of "Not pinned" stays true: change "what it applies to" only if a sentence is wrong now.

- [ ] **Step 1: Write the failing tests** in `applies.test.ts` (`toggled` on: `applies` is `["e"]`, with modules before; off: `[]`; both problem texts, Applies first; `choiceBody` for everything has empty lists; `scopeText` for the three examples above and for "code only") and in the form and list tests: Everything selected disables the modules; with no system the Everything box is there; a proposal with two modules, then Everything, sends no module; a change of only the readers turns Change on; the values of the decision are filled in; the lists show `everything · design only`.
- [ ] **Step 2: Run `pnpm test`, see them fail.**
- [ ] **Step 3: Implement with the skill impeccable (DESIGN.md: reuse `fieldset.opts`, `.hint`, `.sys-meta`; no new style unless needed).**
- [ ] **Step 4: `pnpm test`, `pnpm lint`, `pnpm typecheck`, `pnpm build`: pass.**
- [ ] **Step 5: Commit** `feat: Everything and Who reads it in the forms of a decision`

---

### Task 6: The page "New decision"

**Files:**
- Create: `src/app/decisions/new/page.tsx`, `src/app/decisions/NewDecisionForm.tsx`, `src/app/decisions/StatementFields.tsx`, `src/lib/newDecision.ts`; tests for the form and the lib
- Modify: `ReviseForm.tsx` (uses `StatementFields`), `page.tsx`, `all/page.tsx`

**Interfaces:**
- Consumes: `Choice`, `choiceProblem`, `choiceBody`, `AppliesTo`, `Readers`, `POST /decisions`.
- Produces: `StatementFields`: the fields Decision, Context, Reasoning, Applies to, Who reads it and Domain, with no state; `ReviseForm` and `NewDecisionForm` both use it. `newDecisionProblem(s): string | null` (the text problem first, then `choiceProblem`, then the domain) and `newDecisionBody(s, scopes)`.
- "New decision" is a link in the head of "Waits on you" and of "All" (`<div className="act">`, as in the other page heads) to `/decisions/new`.
- The form starts empty: nothing in Applies to, both readers, the first active domain. The first text takes the focus. The submit is "Record", then the page of the new decision opens; on a refusal the text shows and the entries stay. "Cancel" goes to `/decisions/all`. With no active domain: a line with a link to Domains, and Record is off.

- [ ] **Step 1: Write the failing tests:** the problems in order, the body, the stop text next to a disabled Record, the refusal text with the entries kept, the link in both heads; the tests of `ReviseForm` stay green with no change of their expectations.
- [ ] **Step 2: Run `pnpm test`, see them fail.**
- [ ] **Step 3: Implement with the skill impeccable.**
- [ ] **Step 4: `pnpm test`, `pnpm lint`, `pnpm typecheck`, `pnpm build`: pass.**
- [ ] **Step 5: Commit** `feat: the page New decision`

---

### Task 7: Docs and versions

**Files:** `docs/components/decisions-pages.md` (Everything, Who reads it, New decision, the meaning of "Not pinned"), `docs/components/decision-check.md` (the list has the decisions for code), `docs/ARCHITECTURE.md` and `docs/RUNBOOK.md` where they say who reads a decision, `CHANGELOG.md`, the versions of Global Constraints, `uv.lock`, and `openapi.json` with `api.d.ts` when the version is in it.

- [ ] **Step 1: Write them; the doc and version tests are green.**
- [ ] **Step 2: Commit** `docs: principles, readers and New decision (MERIDIAN-239)`

After the last task: the final review of the whole branch, one fix wave, the screenshots of the forms, the list, the page of a decision and "New decision" (wide and narrow), and the full gate.
