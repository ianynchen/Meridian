# Decisions: the "All" view, the page of one decision, "Change what it applies to" (MERIDIAN-232) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person can list the promoted decisions, open one decision with its relations, and change what a promoted decision applies to (a new long-term record that replaces the old one, in one Binnacle transaction).

**Architecture:** Three new components in `application/decisions/`: `PromotedDecisions` (the list), `DecisionPages` (one decision with its relations, from Binnacle's `history`), `ScopeChanger` (one `record_long_term` call with `supersedes=[old]`). The API adds three routes to `adapters/api/decisions.py`. The web adds the view "All", the page `/decisions/[id]` and a scope form that reuses the "Applies to" field of the promotion form.

**Tech Stack:** Python 3.13, FastAPI, binnacle-core 0.7.0, Next.js 16, vitest, biome.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md` (piece 3: "A change after promotion", "Which id is which"; "The UI": the "All" view and the form are "Not drawn"); mockup 5 in `docs/superpowers/specs/2026-12-20-systems-modules-decisions-mockups.html`.

## Global Constraints

- **The componentized design is binding (the owner's rule).** One responsibility for each class and file. State stays behind the interface of its component. A reviewer rejects a task that breaks this.
- **One transaction (the owner's rule).** The change of scope is ONE `record_long_term` call whose `NewDecision` carries `supersedes=[<old id>]`. Never "record, then supersede".
- Layers: adapters -> application -> domain. `application/decisions` keeps its row in the `layers` list of `packages/meridian-core/pyproject.toml`. `lint-imports` and mypy strict stay clean.
- A subject reference is `Ref(role="subject", kind="system" | "module", identifier=str(<Meridian id>))` (`SYSTEM_KIND`, `MODULE_KIND` of `application/sweep.py`).
- Only a human `Actor` changes a scope (the API passes `operator`).
- No change in Binnacle. No new dependency. No new table.
- TDD: the failing test first, through the real path (Binnacle and the store on the test database, as `tests/integration/test_decisions_promotion.py` does).
- Web: the portal's design system (`apps/meridian-web/DESIGN.md`); labels, keyboard and focus as the promotion form; tables stack below 48rem as today. The page work goes through the impeccable skill and a rendered screenshot check (controller).
- After an API change: regenerate `apps/meridian-web/openapi.json` and the generated client.
- Texts in this plan are verbatim.

## Rulings of the planner (the owner approves them with the plan)

1. **"All" lists the decisions in force:** tier `long_term`, status `current`, newest first. A replaced decision is not in the list; a person reaches it through the Relations table of the decision that replaced it. Reason: each "Change what it applies to" makes one replaced copy, and the one-time pass (MERIDIAN-234) makes one for each approved decision; they would fill the list. The count on the view link is the number of rows.
2. **The filters (domain, system, module) work in the browser.** The API returns all rows. `shortcut:` fine for hundreds of decisions; move the filters to the server when the list is slow.
3. **A filter on a system shows the decisions with that system as a subject**, not those of its modules. A filter on a module shows the decisions with that module as a subject. A choice "Not pinned" is MERIDIAN-234.
4. **The page of one decision opens for each decision id** (long-term or short-term). Its state text: long-term `current` → "promoted"; long-term `superseded` → "replaced"; short-term `current` → "waiting", `promoted` → "promoted", `not_promoted` → "declined", other → the status as it is. "Change what it applies to" shows only for long-term `current`.
5. **The Relations table** has these rows, from Binnacle's `history`: "Replaces" (predecessors), "Replaced by" (successors), "Replaces in part" (outgoing `PARTIALLY_SUPERSEDES` links, with the part), "Replaced in part by" (`partial_replacers`, with the part), "Supplements" (outgoing `SUPPLEMENTS` links), "Supplemented by" (`supplements`). `PROMOTED_FROM` and `CONFLICTS_WITH` are not rows.
6. **The page shows the date of the record ("Promoted 19 Dec"), not "by you".** The portal has one operator.
7. **The section "Code that does not obey it" of mockup 5 is not in this ticket** (piece 5, the code review).
8. **The scope form has one field, "Applies to".** Domain and relation do not change here. Refusals: nothing selected → "Select at least one system or module."; an id that is not registered → "A selected system or module is not registered."; the same set as now → "The decision applies to this now."; a decision that is not long-term `current` → 409 "Only a promoted decision in force can change what it applies to."
9. **The new record** is the content of the old one (`copy_in(old, old.domain)`), with the old refs minus its `system`/`module` subject refs, plus the new subject refs, and `supersedes=[old.decision_id]`. Nothing else is copied (spec: a reader follows "replaced by").
10. **After the change the browser opens the page of the new decision.**

## Review Focus

1. Binnacle refuses or dedupes a record with the same text as the old one → the change must make a NEW id and the old one must be `superseded`. (Task 2 test, real Binnacle)
2. A decision id that is not a UUID or does not exist → 422 / 404, not 500. (Task 3)
3. A decision whose subject id has no row now (the module was removed) → the page shows the other entries; no crash. (Task 1)
4. Two fast clicks on "Change" → the second call finds the old decision `superseded` → 409 with ruling 8's text; one new record only. (Task 2)
5. A decision with no document reference (ingested `DEC-…`) → the page shows no "From" row. (Tasks 1, 5)
6. A filter that matches nothing → the text "No decision matches." (Task 4)

## File Structure

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/application/decisions/model.py` | + `PromotedRow`, `Relation`, `DecisionPage`, `NotInForce` |
| `…/decisions/promoted.py` (new) | `PromotedDecisions`: the list of the decisions in force |
| `…/decisions/page.py` (new) | `DecisionPages`: one decision with its relations |
| `…/decisions/rescope.py` (new) | `ScopeChanger`: the change of scope, one Binnacle call |
| `…/decisions/catalog.py` | + `ScopeCatalog.require(systems, modules)` (the check that `Promoter._check` has today, moved) |
| `apps/meridian-api/src/meridian/adapters/api/decisions.py`, `schemas.py`, `app.py`/deps, `apps/meridian-cli/.../serve.py` | routes, shapes, wiring |
| `apps/meridian-web/src/app/decisions/AppliesTo.tsx` (new) | the checkbox field, moved out of `PromotionForm.tsx` |
| `apps/meridian-web/src/app/decisions/all/page.tsx`, `AllTable.tsx` (new) | the view "All" |
| `apps/meridian-web/src/lib/decisionFilter.ts` (new) | the pure filter of the rows |
| `apps/meridian-web/src/app/decisions/[id]/page.tsx`, `Relations.tsx`, `ScopeForm.tsx` (new) | the page of one decision |

---

### Task 1: The list and the page in the core

**Files:** modify `decisions/model.py`; create `decisions/promoted.py`, `decisions/page.py`; test `packages/meridian-core/tests/integration/test_decisions_pages.py`.

**Interfaces:**
- Consumes: `Binnacle.relevant(tier="long_term", status=("current",), projection="full", limit, after)`, `Binnacle.history(id) -> HistoryRecord` (`decision`, `links`, `predecessors`, `successors`, `supplements`, `partial_replacers`), `Binnacle.get_many`, `ScopeCatalog.all()`, `DOCUMENT_KIND`, `SYSTEM_KIND`, `MODULE_KIND`.
- Produces:

```python
# model.py
RelationName = Literal["replaces", "replaced_by", "replaces_in_part", "replaced_in_part_by", "supplements", "supplemented_by"]

@dataclass(frozen=True)
class PromotedRow:
    decision_id: UUID
    outcome: str
    domain: str
    applies: tuple[ScopeEntry, ...]
    recorded_at: datetime

@dataclass(frozen=True)
class Relation:
    name: RelationName
    decision_id: UUID
    outcome: str
    applies: tuple[ScopeEntry, ...]
    state: str            # ruling 4
    part: str | None

@dataclass(frozen=True)
class DecisionPage:
    decision_id: UUID
    outcome: str
    scenario: str
    reasoning: str
    options: tuple[tuple[str, str], ...]   # (option, why not), from options_considered
    consequences: str | None
    domain: str
    state: str            # ruling 4
    in_force: bool        # long-term and current
    recorded_at: datetime
    applies: tuple[ScopeEntry, ...]
    document_id: UUID | None
    document: str         # its title, "" when none
    item: str             # metadata["item"], "" when none
    relations: tuple[Relation, ...]

# promoted.py
class PromotedDecisions:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None: ...
    async def listing(self) -> list[PromotedRow]: ...   # ruling 1; all pages

# page.py
class DecisionPages:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None: ...
    async def of(self, decision_id: UUID) -> DecisionPage: ...   # LookupError: no such decision
```

The state text of ruling 4 is one function `state_of(d: Decision) -> str` in `model.py` (the list page and the relations use it). The relations order is the order of ruling 5.

- [ ] **Step 1: Write the failing tests** (fixtures as `test_decisions_promotion.py`: a `World` with real Binnacle, store, one system `Shop`, modules `api`, `worker`):
  - `test_listing_has_the_decisions_in_force_newest_first`: two long-term records, then one that supersedes the first → the list is `[third, second]`; each row has its `applies` names.
  - `test_listing_reads_all_pages`: page constant set to 2 (monkeypatch), 5 records → 5 rows.
  - `test_page_of_a_promoted_decision`: a waiting decision from a document, promoted through `Promoter` → the page of the long-term id has `state == "promoted"`, `in_force`, the document id and title, `item`, `applies`.
  - `test_page_relations`: A; B replaces A; C supplements B; D partially replaces B with part "the cache" → page of B: `[("replaces", A), ("replaced_in_part_by", D, "the cache"), ("supplemented_by", C)]`; page of A: `[("replaced_by", B)]`, `state == "replaced"`, not `in_force`; page of C: `[("supplements", B)]`; page of D: `[("replaces_in_part", B, "the cache")]`.
  - `test_page_of_a_waiting_decision_says_waiting`; `test_page_of_an_unknown_id_raises_lookup_error`.
  - `test_a_subject_with_no_row_is_left_out` (Review Focus 3); `test_no_document_gives_no_from` (Review Focus 5).
- [ ] **Step 2: Run them, see them fail** (`ModuleNotFoundError` / `ImportError`).
- [ ] **Step 3: Write `PromotedDecisions`, `DecisionPages`, the model types.**
- [ ] **Step 4: Run the tests, ruff, mypy, lint-imports: all pass.**
- [ ] **Step 5: Commit** `feat(decisions): the list of promoted decisions and the page of one decision`.

### Task 2: The change of scope in the core

**Files:** create `decisions/rescope.py`; modify `decisions/catalog.py`, `decisions/promotion.py` (use `require`), `decisions/model.py` (`NotInForce`); test `tests/integration/test_decisions_rescope.py`.

**Interfaces:**
- Produces:

```python
# catalog.py
async def require(self, systems: Sequence[UUID], modules: Sequence[UUID]) -> None:
    """BadPromotion: nothing selected, or an id that is not a registered system / module."""

# model.py
class NotInForce(Exception):
    """The decision is not a promoted decision in force."""

# rescope.py
class ScopeChanger:
    def __init__(self, binnacle: Binnacle, catalog: ScopeCatalog) -> None: ...
    async def change(self, decision_id: UUID, systems: Sequence[UUID], modules: Sequence[UUID], actor: Actor) -> UUID:
        """The id of the new long-term decision, which replaces `decision_id`. One
        `record_long_term` call. LookupError, NotInForce, BadPromotion."""
```

`Promoter._check` keeps its relation checks and calls `catalog.require` for the first two (same texts, ruling 8).

- [ ] **Step 1: Write the failing tests:**
  - `test_change_makes_a_new_decision_that_replaces_the_old_one`: long-term X on `api`; `change(X, (), (worker,))` → new id Y ≠ X; Y is `long_term`, `current`, same outcome/scenario/reasoning/domain, subjects == `{("module", worker)}`, its other refs are X's other refs; X is `superseded`; `history(Y).predecessors == [X]`.
  - `test_change_is_one_binnacle_call`: a spy on the Binnacle object counts `record_long_term == 1`, `supersede == 0` (as the spy test of `test_decisions_promotion.py`).
  - `test_the_same_scope_is_refused` → `BadPromotion("The decision applies to this now.")`, nothing recorded.
  - `test_nothing_selected_is_refused`; `test_an_unregistered_id_is_refused`.
  - `test_a_replaced_decision_is_refused`: `change(X, …)` a second time → `NotInForce`; one successor only (Review Focus 4).
  - `test_a_waiting_decision_is_refused` → `NotInForce`; `test_unknown_id` → `LookupError`.
  - The promotion tests still pass (the moved check).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Write `ScopeCatalog.require`, `ScopeChanger`; `Promoter._check` uses `require`.**
- [ ] **Step 4: Run `test_decisions_rescope.py`, `test_decisions_promotion.py`, ruff, mypy, lint-imports.**
- [ ] **Step 5: Commit** `feat(decisions): change what a promoted decision applies to in one call`.

### Task 3: The API

**Files:** `apps/meridian-api/src/meridian/adapters/api/decisions.py`, `schemas.py`, the deps and `make_app`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`; tests `apps/meridian-api/tests/test_decisions_queue.py` (or a new `test_decisions_pages.py` beside it); `apps/meridian-web/openapi.json` and the generated client.

**Interfaces:**
- `GET /decisions/all` → `list[PromotedRowOut]` (fixed path, before the `{decision_id}` paths).
- `GET /decisions/{decision_id}` → `DecisionPageOut`; `LookupError` → 404.
- `POST /decisions/{decision_id}/scope`, body `ScopeIn {systems: list[UUID], modules: list[UUID]}` → `PromotedOut {decision_id}`; `BadPromotion` → 422; `NotInForce` → 409 "Only a promoted decision in force can change what it applies to."; `LookupError` → 404.
- `AppDeps.promoted: PromotedDecisions | None`, `.pages: DecisionPages | None`, `.rescope: ScopeChanger | None`; built in `serve.prepare` beside `waiting`.

- [ ] **Step 1: Write the failing HTTP tests:** the list; the page (with a relation); the page of an unknown id → 404; a path id that is not a UUID → 422; the scope change → 200 and the new id, then `GET` of the old id says "replaced"; the same scope → 422 with the text; a replaced decision → 409 with the text; `GET /decisions/all` is not read as an id.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Write the routes, the shapes, the wiring; regenerate `openapi.json` and the client.**
- [ ] **Step 4: Run the API tests (from `apps/meridian-api`), the OpenAPI freshness test, ruff, mypy.**
- [ ] **Step 5: Commit** `feat(api): the promoted decisions, the page of one decision, the change of scope`.

### Task 4: The view "All"

**Files:** create `src/app/decisions/all/page.tsx`, `src/app/decisions/AllTable.tsx`, `src/lib/decisionFilter.ts` (+ tests); modify `src/app/decisions/Views.tsx` (+ test).

**Interfaces:**
- `Views`: links "Waits on you", "All", "Domains" (this order); `View = "waits" | "all" | "domains"`; a count for "All" (`useAllCount()`, as `useWaitingCount`).
- `decisionFilter.ts`: `type Filter = { domain: string; system: string; module: string }` ("" = all); `filterRows(rows, filter)`; `choices(rows)` → the domains, systems and modules that the rows have, by name.
- `AllTable`: columns "Decision" (the outcome, a link to `/decisions/<id>`), "Domain", "Applies to" (names, comma; none → "not pinned"), "Promoted" (date). Three selects above it with labels "Domain", "System", "Module", first option "All".
- Texts: page lead "The promoted decisions that are in force."; no rows → "No decision is promoted yet."; a filter with no match → "No decision matches."; read failure → the page's usual error line.

- [ ] **Step 1: Write the failing vitest tests:** `filterRows` (each filter, two together, ruling 3); `choices`; `Views` shows three links and the count; `AllTable` renders the link, "not pinned", and both empty texts.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Build the page through the impeccable skill** (existing `.dec` rows / table styles of the portal; no new visual language).
- [ ] **Step 4: `pnpm --filter meridian-web test`, `tsc --noEmit`, biome, build.**
- [ ] **Step 5: Commit** `feat(web): the view All of the Decisions page`.

### Task 5: The page of one decision and the scope form

**Files:** create `src/app/decisions/[id]/page.tsx`, `src/app/decisions/Relations.tsx`, `src/app/decisions/ScopeForm.tsx`, `src/app/decisions/AppliesTo.tsx` (+ tests); modify `PromotionForm.tsx` (use `AppliesTo`), `WaitingRow.tsx` is not changed.

**Interfaces:**
- `AppliesTo({ scopes, unconfirmed, selected, onToggle, onFirst })`: the checkbox group that `PromotionForm.tsx` has today (the selectable rows, the disabled rows of unconfirmed modules and their hint, MERIDIAN-236), moved with no change of behaviour (its tests stay green). `ScopeForm` passes no unconfirmed entries.
- The page, top to bottom (mockup 5): view links (no current view); the outcome as the head with the state tag; rows "Applies to" (names; none → "not pinned"), "Domain", "Promoted <date>" (in force or replaced) ; the button "Change what it applies to" (only `in_force`); "Context" (scenario), "Decision" (outcome), "Reasoning", "Options not chosen" (only when there are options), "From" (a link to `/documents/<id>` with the title and the item; absent with no document); the table "Relations" (columns "Relation", "Decision" as a link, "Applies to", "State"; a part under the relation name; no relations → the table is absent).
- Relation names shown: "Replaces", "Replaced by", "Replaces in part", "Replaced in part by", "Supplements", "Supplemented by".
- `ScopeForm`: head "Change what it applies to"; the `AppliesTo` field checked with the current scope; hint "Meridian records a new decision with the same text. It replaces this one."; buttons "Change" and "Cancel"; "Change" is disabled while nothing is selected or the set is the same as now; a refusal shows the server's text; success → `router.push("/decisions/<new id>")`. Focus goes to the first checkbox on open and back to the button on Cancel.
- 404 → "No decision with this id."

- [ ] **Step 1: Write the failing vitest tests:** `Relations` (each name, a part, absent with none); `ScopeForm` (checked with the current scope; disabled for the same set and for none; the request body; a refusal text shown; one `onFirst` ref); the page parts that depend on data (no "From", no button when not in force, "not pinned").
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Build through the impeccable skill; move `AppliesTo`.**
- [ ] **Step 4: tests, `tsc --noEmit`, biome, build.**
- [ ] **Step 5: Commit** `feat(web): the page of one decision and the change of scope`.

### Task 6: Docs and versions

**Files:** `docs/components/promotion-flow.md` (or a new `docs/components/decisions-pages.md` if that page is only about promotion: the three routes, the rulings 1–10, the one call), `docs/RUNBOOK.md` (how to change a scope), the spec (the "Not drawn" paragraph: the "All" view and the form are now built as this plan says), CHANGELOGs and versions: core 0.13.1 → 0.14.0, API 0.7.1 → 0.8.0, CLI 0.9.7 → 0.9.8, web 0.13.1 → 0.14.0; `uv lock`.

- [ ] **Step 1: Write the docs; search `docs/` for "All" view / "Change what it applies to" lines that say "not built".**
- [ ] **Step 2: `uv lock --check`, the OpenAPI freshness test, the prompt-hash test.**
- [ ] **Step 3: Commit** `docs: the All view, the decision page and the change of scope (MERIDIAN-232)`.

## Not in this ticket

- "Not pinned" and the one-time pass (MERIDIAN-234). PRD/FRD decisions (MERIDIAN-233). The module choice for an old TDD (MERIDIAN-235).
- "Code that does not obey it" (piece 5). A cite that follows "replaced by" (where a document shows a cite).
- A change of the domain or of the text of a promoted decision.
- Links from the document page or from "Waits on you" to the page of one decision.

## Changed while building (2026-12-21)

- Ruling 5 named Binnacle's `predecessors` / `successors`, which are recursive chains. The Relations
  table shows DIRECT relations only: "Replaces" and "Replaced by" come from the `SUPERSEDES` links of
  the decision. Example: A is replaced by B, B is replaced by C: the page of C says "Replaces B" only.
- The page view is split into `Decision.tsx` (the read-only view) and `[id]/page.tsx` (the calls and
  the form state).
- A failed read of the scopes shows "The systems and modules could not be read. Reload the page."
  beside the button.
