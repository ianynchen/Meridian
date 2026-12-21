# The promotion flow (MERIDIAN-231) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** At the sweep, the agent proposes what each decision of a TDD or low-level TDD applies to and its relation to a promoted decision; a person reviews the proposal in the "Waits on you" view of the Decisions page and promotes with one form.

**Architecture:** A new package `application/decisions` owns the review side: which scope a document offers, the list that waits, and the promotion act (one `promote_refined` call that carries scope, domain and relation). `DecisionSweep` stays the only code that records; it stores the agent's proposal through one port. The decisions run gets three more labels and two more checks. The web replaces the `/decisions` placeholder.

**Tech Stack:** Python 3.13, FastAPI, psycopg/yoyo, Binnacle 0.7.0 (`binnacle_core`), Next.js 16, vitest.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`, section "What a decision applies to, and promotion (piece 3)" and "The UI". Mockups: `docs/superpowers/specs/2026-12-20-systems-modules-decisions-mockups.html`. This plan is child 1 of 5 of piece 3; see "Not in this ticket".

## Global Constraints

- **Keep the componentized design: one responsibility for each class and file, state encapsulated, no deviation** (owner, 2026-12-20). A new responsibility gets its own file.
- **One transaction for a promotion** (owner, 2026-12-21): scope, domain and relation go in ONE `promote_refined` call. Never "promote, then link".
- Layers: adapters → application → domain. `uv run lint-imports --config packages/meridian-core/pyproject.toml` keeps all contracts. mypy strict. ruff clean.
- TDD: write the test first, see it fail, then the code. Integration tests use the real Binnacle and the real store (`MERIDIAN_TEST_DSN`), as `tests/integration/test_sweep_domains.py` does. A skipped test is not a pass.
- A subject reference is `Ref(role="subject", kind="system" | "module", identifier=str(<Meridian id>))`. The identifier is the id, never a name.
- Only a human `Actor` promotes (Binnacle refuses others). The portal uses `deps.operator`.
- The relation kinds are exactly: `new`, `replaces`, `partially_replaces`, `supplements`.
- Prompt files carry `version`, `updated`, `hash` in their front matter (`docs/components/prompt-versions.md`); `tests/unit/test_prompts.py` gives the new hash.
- After an API change: `uv run python apps/meridian-api/src/meridian/adapters/api/openapi_dump.py > apps/meridian-web/openapi.json`, then `pnpm --filter meridian-web gen:api`.
- Run no command that deletes (no `rm`, `git rm`, `git clean`, `git reset --hard`). Where this plan removes a file, the controller does it. Read nothing under `~/.config`. Never print the DSN.
- Commit trailer: `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Web work goes through the `impeccable` skill and a rendered check; the portal voice is in `apps/meridian-web/DESIGN.md`.

## Not in this ticket

- MERIDIAN-232: the "All" view, the page of one decision, "Change what it applies to".
- MERIDIAN-233: a PRD or FRD decision "waits for a design". Until it is merged, a PRD or FRD decision keeps today's Promote and Decline on its document page, and is not in "Waits on you".
- MERIDIAN-234: the one-time pass and "Not pinned". MERIDIAN-235: module choice for a component of an old TDD.

## Rulings of the planner (the owner approves them with the plan)

### Changed while building (2026-12-21)

Only a TDD and a low-level TDD yield swept decisions today; a PRD or FRD yields none. So there is
no interim "PRD/FRD keep Promote and Decline on the document page" and no `in_queue`: every waiting
decision is reviewed in Decisions, and the old route `POST /decisions/{id}/promote` and
`DecisionSweep.promote` are removed. `modules_of(place)` takes only the placement. MERIDIAN-233
must first make PRD and FRD decisions swept. The tasks below are not rewritten.

1. **A document "has a scope" when it is a TDD or a low-level TDD and at least one of its system and its component modules resolves to a registered row.** Only then the run asks for `APPLIES TO` and `RELATION`. A PRD, an FRD, and a TDD where nothing resolves get neither label.
2. **A low-level TDD offers its module and the system of its parent TDD.** The spec's table names only the module; a decision of a low-level TDD can be system-wide, and the person confirms each proposal.
3. **The relation targets that the agent and the form can select** are the promoted (`long_term`, `current`) decisions that have a subject reference to the document's system or one of its modules, plus those with no `system` or `module` subject at all (the spec's transition rule: a decision that is not pinned goes to each run).
4. **A decision that was swept before this change has no proposal.** It is in "Waits on you" with "no proposal"; the person fills in the form. No second sweep.
5. **A proposal is stored before its decision is recorded, and a second write replaces the first**, so a stop between the two loses nothing and the stored proposal belongs to the run that recorded the decision.
6. **The new act is a new route, `POST /decisions/{decision_id}/promotion`.** Today's `POST /decisions/{decision_id}/promote` stays for PRD and FRD decisions and is removed in MERIDIAN-233. It is not guarded against a TDD decision; the web does not offer it there.
7. **In the form, the person selects the relation target from the list of ruling 3.** A wider search is the "All" view (MERIDIAN-232).
8. **The Entities page is removed** (page, the bar entry, the home entry). The spec says so in "The pieces".
9. **The spec is corrected in this PR:** a partial replacement is a field of the promoted record (`partially_supersedes`), not an act after it; the "Binnacle" section names 0.7.0.
10. **A relation target** (ruling 3, changed in 993c6b68) is a promoted decision with a system or module subject in the document's scope OR in the scope that the stored proposal of the decision names, or one with no system or module subject.

## Review Focus

1. The agent writes `APPLIES TO: billing` when the document offers `api` and `worker` → the check fails and names what is offered; nothing is stored. (Task 4)
2. The agent writes `RELATION: replaces <id>` with an id that is not in the offered targets, or `partially replaces` with no `PART` → the check fails; nothing is stored. (Task 4)
3. A decision with no proposal row → listed with `proposal = None`; promoted with the person's values. (Task 5)
4. Promote with `partially_replaces` → one Binnacle call; the long-term decision has the subject references, the partial-replacement link with its `part`, the source is `promoted`, the target stays `current`. (Task 5)
5. The relation is refused by Binnacle (the target was superseded in the meantime) → 409; no long-term decision, the source still waits. (Task 5, Task 6)
6. Promote with no system and no module, or with an id that is not registered → 422; nothing is stored. (Task 5, Task 6)
7. Promote while the decision's domain proposal is open → 409 with today's text. (Task 5, Task 6)
8. A PRD decision is not in `GET /decisions/waiting` and keeps its buttons on the document page; a TDD decision is in the list and its document page shows a link. (Task 5, Task 8)
9. The run stops after the proposal is stored and before Binnacle records → the next run records the decision and its proposal replaces the first. (Task 3)
10. A TDD where no system and no module resolves → the run asks no new label and the run succeeds as before this change. (Task 4)

---

### Task 1: Binnacle 0.7.0 and the proposal store

**Files:**
- Modify: `pyproject.toml` (root): `binnacle-core` `rev = "9d8b07f9ca78aae4dbec4f4167485d8914af3993"`; `uv lock`
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0051-decision-proposals.py` (`__depends__ = {"0050-domain-proposals"}`)
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (next to `DomainProposalStore`)
- Modify: `packages/meridian-core/src/meridian/adapters/store/store.py`
- Test: `packages/meridian-core/tests/integration/test_store_decision_proposals.py`

**Interfaces — Produces (in `application/ports.py`):**

```python
RelationKind = Literal["new", "replaces", "partially_replaces", "supplements"]

@dataclass(frozen=True)
class ScopeProposal:
    """What the agent proposes for one swept decision."""
    systems: tuple[UUID, ...]
    modules: tuple[UUID, ...]
    relation: RelationKind = "new"
    target: UUID | None = None      # a long-term decision id; None only for "new"
    part: str | None = None         # only for "partially_replaces"

@dataclass(frozen=True)
class DecisionProposalRow:
    decision_id: UUID               # the short-term id
    proposal: ScopeProposal
    created_at: datetime

class DecisionProposalStore(Protocol):
    async def put_decision_proposal(self, decision_id: UUID, proposal: ScopeProposal) -> DecisionProposalRow: ...
    async def decision_proposals_of(self, decision_ids: Sequence[UUID]) -> dict[UUID, DecisionProposalRow]: ...
```

Table `decision_proposal`: `decision_id uuid PRIMARY KEY`, `systems uuid[] NOT NULL`, `modules uuid[] NOT NULL`, `relation text NOT NULL CHECK (relation IN ('new','replaces','partially_replaces','supplements'))`, `target uuid`, `part text`, `created_at timestamptz NOT NULL DEFAULT now()`. `put` is an upsert on `decision_id` (ruling 5). Follow the shape of `0050-domain-proposals.py` and of the domain-proposal methods in `store.py`.

- [ ] **Step 1:** Move the pin, `uv lock`, then run `tests/integration/test_sweep_binnacle.py`, `test_sweep_domains.py` and the ingestion tests with `MERIDIAN_TEST_DSN`. Expected: PASS (Binnacle 0.7.0 adds a field; no call here changes). If one fails, stop and report.
- [ ] **Step 2:** Write the failing tests: `test_put_then_read_back` (all fields equal), `test_second_put_replaces_the_first`, `test_proposals_of_returns_only_the_ids_that_have_one`, `test_a_relation_outside_the_four_kinds_is_refused_by_the_table`.
- [ ] **Step 3:** Run them. Expected: FAIL (no table, no method).
- [ ] **Step 4:** Add the migration, the types and the two store methods.
- [ ] **Step 5:** Run them. Expected: PASS. Run `lint-imports` and mypy.
- [ ] **Step 6:** Commit: `feat(core): Binnacle 0.7.0; store for the scope and relation proposal of a decision (MERIDIAN-231)`.

### Task 2: The scope that a document offers

**Files:**
- Create: `packages/meridian-core/src/meridian/application/decisions/__init__.py`, `decisions/scopes.py`
- Modify: `packages/meridian-core/pyproject.toml` (the exhaustive layers contract: a new row `"decisions"` between `"tickets | assistants | placement"` and `"authoring | systems | domains"`)
- Modify: `packages/meridian-core/src/meridian/application/systems/planned.py` (one new read; see below)
- Test: `packages/meridian-core/tests/integration/test_document_scopes.py`

**Interfaces — Consumes:** `DocumentReads.ratified_design(document_id) -> Ratified | None` (`authoring/reads.py`), `DocumentRow.parent_id`, `DocumentRow.component`, `Placement`, `Component` (`docmodel/placement.py`), `SystemsService.system_named`, and the name resolution that `SystemsService.with_repos` uses today. `TicketService.read` (`tickets/service.py:371-393`) is the one place that composes these today; read it first.

**Interfaces — Produces:**

```python
# systems/planned.py — the resolution `with_repos` does, with the rows kept
async def modules_of(self, place: Placement, ratification_id: UUID | None) -> dict[str, ModuleRow]:
    """Component id -> its module row, for each component whose module name resolves."""

# decisions/scopes.py
@dataclass(frozen=True)
class DocumentScope:
    system: SystemRow | None
    modules: tuple[ModuleRow, ...]          # document order, no duplicate
    def ids(self) -> frozenset[UUID]: ...

class DocumentScopes:
    def __init__(self, reads: DocumentReads, systems: SystemsService) -> None: ...
    async def of(self, document_id: UUID) -> DocumentScope | None:
        """None: the document has no scope (ruling 1)."""
```

`with_repos` must use `modules_of` (one resolution, not two). For a low-level TDD: the scope is the module of its component in the parent TDD's ratified design, and the parent's system (ruling 2).

- [ ] **Step 1:** Failing tests (real store): a ratified TDD with system `Portolan` and components on modules `api`, `worker` → `system.name == "Portolan"`, module names `("api", "worker")`; a low-level TDD of the `worker` component → modules `("worker",)` and the parent's system; a PRD → `None`; a TDD whose system and module names match no row → `None`; a TDD where only one component resolves → that one module.
- [ ] **Step 2:** Run. Expected: FAIL (no module `decisions`).
- [ ] **Step 3:** Add the layers row, `modules_of`, `DocumentScope`, `DocumentScopes`.
- [ ] **Step 4:** Run the new tests and the existing systems and tickets tests. Expected: PASS. `lint-imports`, mypy.
- [ ] **Step 5:** Commit: `feat(core): the scope a document offers to its decisions (MERIDIAN-231)`.

### Task 3: The sweep stores the proposal and reads the relation targets

**Files:**
- Modify: `packages/meridian-core/src/meridian/application/sweep.py`
- Modify: every construction of `DecisionSweep` (`apps/meridian-cli/src/meridian/adapters/cli/serve.py:160`; `tests/integration/test_sweep_domains.py`, `test_sweep_binnacle.py`, `test_decisions_runner.py`, `test_review_decisions.py`; `apps/meridian-api/tests/test_decisions.py`)
- Test: `packages/meridian-core/tests/integration/test_sweep_proposals.py`

**Interfaces — Consumes:** Task 1 (`ScopeProposal`, `DecisionProposalStore`).

**Interfaces — Produces (in `sweep.py`):**

```python
SYSTEM_KIND = "system"
MODULE_KIND = "module"

@dataclass(frozen=True)
class Draft:                      # one new field, last
    ...
    proposal: ScopeProposal | None = None

class DecisionSweep:
    def __init__(self, binnacle: Binnacle, domains: DecisionDomains, proposals: DecisionProposalStore) -> None: ...
    async def promoted_for(self, scope_ids: Collection[UUID]) -> list[Decision]:
        """Ruling 3. All pages, newest first, projection full."""

def copy_in(source: Decision, domain: str) -> NewDecision: ...   # today's `_copy_in`, made public for Task 5
```

`record` stores `draft.proposal` (when not None) with `put_decision_proposal` before `binnacle.record`, next to the domain proposal.

- [ ] **Step 1:** Failing tests: `test_record_stores_the_proposal` (a draft with a proposal → the row equals it); `test_a_draft_with_no_proposal_stores_no_row`; `test_a_second_run_replaces_the_proposal` (Review Focus 9: put a proposal for the id by hand, no decision in Binnacle, then `record` with another proposal → the row is the second one, the decision is recorded one time); `test_promoted_for` (four long-term decisions: subject module A, subject system S, subject module B, no system/module subject; `promoted_for({A, S})` → the first, the second and the fourth; a superseded decision and a short-term decision are not in it).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; update the constructions.
- [ ] **Step 4:** Run the sweep, decisions-runner and API decision tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(core): the sweep stores a decision's proposal and reads its relation targets (MERIDIAN-231)`.

### Task 4: The decisions run proposes applies-to and relation

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/decision_proposals.py` (the parse and the resolution of the three labels; pure functions)
- Modify: `packages/meridian-core/src/meridian/application/assistants/verbs.py` (`_RECORD_LABEL`, `_decision_records`, `_ShortRuns.__init__`, `run_decisions`)
- Modify: `packages/meridian-core/src/meridian/application/assistants/runner.py` and `serve.py` (pass `DocumentScopes` to `_ShortRuns`)
- Modify: `assistants/prompts/decisions-system.md` (version 6), `assistants/prompts/decisions.md` (version 3), `assistants/prompts/__init__.py` (`decisions_prompt` gets `scope_json`, `promoted_json`)
- Test: `packages/meridian-core/tests/unit/test_decision_proposals.py`, `tests/unit/test_prompts.py`, `tests/integration/test_decisions_runner.py`

**Interfaces — Consumes:** Task 2 (`DocumentScopes.of`), Task 3 (`Draft.proposal`, `DecisionSweep.promoted_for`).

**The labels** (one line each, in a RECORD; asked only when the document has a scope):

| Label | Value |
|---|---|
| `APPLIES TO` | `system`, or module names from the offered list, separated by `,` |
| `RELATION` | `new`, `replaces <id>`, `partially replaces <id>`, or `supplements <id>`; `<id>` is the id of an offered promoted decision |
| `PART` | required with `partially replaces`: the part of the earlier decision that is replaced; refused with the other kinds |

**Interfaces — Produces (in `decision_proposals.py`):**

```python
@dataclass(frozen=True)
class RawProposal:
    applies: str | None
    relation: str | None
    part: str | None

def resolve(raw: RawProposal, scope: DocumentScope, targets: Collection[UUID]) -> ScopeProposal | list[tuple[str, str]]:
    """The proposal, or the problems as (code, message). Codes: `decisions-applies`, `decisions-relation`."""
```

Messages (the item id is put in front by `verbs.py`, as for `decisions-domain`):
- ``APPLIES TO is missing; write `system` or one or more of: api, worker``
- ``APPLIES TO `billing` is not offered; write `system` or one or more of: api, worker`` (without ``` `system` or ``` when the scope has no system)
- ``RELATION is missing; write `new`, `replaces <id>`, `partially replaces <id>` or `supplements <id>` ``
- ``RELATION names `<id>`, which is not one of the promoted decisions given``
- ``RELATION `partially replaces` needs PART: the part of the earlier decision that is replaced``
- ``PART is only for `partially replaces` ``

When the document has no scope, a record that carries one of the three labels fails with `decisions-applies`: `this document has no scope; remove APPLIES TO, RELATION and PART`.

`first_prompt()` adds two inputs to `decisions.md`: `$scope` (`{"system": name | null, "modules": [names]}` or `null`) and `$promoted` (a list of `{"id", "decision", "applies_to": [names]}` from `promoted_for(scope.ids())`; `[]` with no scope). `decisions-system.md` describes the three labels and says: propose `new` unless a given promoted decision rules on the same question.

- [ ] **Step 1:** Failing unit tests for `resolve`: each message above; `system` → `systems == (scope.system.id,)`; `api, worker` → the two module ids in the order written; backticks around a value are stripped; `RELATION: New` (case) is accepted; a valid `partially replaces <id>` + `PART` → kind `partially_replaces`, target and part set.
- [ ] **Step 2:** Failing integration tests in `test_decisions_runner.py` (`FakeEngine`): a TDD run whose output has the three labels → the stored proposal row has the ids; an output with an unoffered module → a repair turn with the finding `decisions-applies`, nothing recorded; Review Focus 10 (no scope → today's output with no new label succeeds, no proposal row); a PRD run is unchanged.
- [ ] **Step 3:** Run. Expected: FAIL.
- [ ] **Step 4:** Implement; update the two prompt files and their hashes.
- [ ] **Step 5:** Run the unit and integration tests of the run and `test_prompts.py`. Expected: PASS. `lint-imports`, mypy.
- [ ] **Step 6:** Commit: `feat(core): the decisions run proposes what a decision applies to and its relation (MERIDIAN-231)`.

### Task 5: The list that waits and the promotion

**Files:**
- Create: `application/decisions/catalog.py`, `decisions/waiting.py`, `decisions/promotion.py`, `decisions/model.py`
- Test: `packages/meridian-core/tests/integration/test_decisions_waiting.py`, `test_decisions_promotion.py`

**Interfaces — Consumes:** Tasks 1–3; `DecisionDomains.targets`; `DomainOpen` (`sweep.py`); Binnacle `queue(kinds=["promote"])`, `get_many`, `promote_refined`; `NewDecision.partially_supersedes: list[DeclaredPartialReplacement(target, part)]` (Binnacle 0.7.0).

**Interfaces — Produces:**

```python
# model.py
@dataclass(frozen=True)
class ScopeEntry:
    id: UUID
    kind: Literal["system", "module"]
    name: str

@dataclass(frozen=True)
class RelationTarget:
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str
    applies: tuple[ScopeEntry, ...]

@dataclass(frozen=True)
class ProposalView:
    applies: tuple[ScopeEntry, ...]
    relation: RelationKind
    target: RelationTarget | None
    part: str | None

@dataclass(frozen=True)
class WaitingDecision:
    decision_id: UUID
    item: str
    outcome: str
    scenario: str
    document_id: UUID
    document: str                  # its title
    domain: str                    # as `SweptDecision.domain`
    proposed_domain: str | None
    domain_open: bool
    proposal: ProposalView | None

@dataclass(frozen=True)
class Promotion:
    systems: tuple[UUID, ...]
    modules: tuple[UUID, ...]
    domain: str
    relation: RelationKind = "new"
    target: UUID | None = None
    part: str | None = None

class BadPromotion(ValueError): ...

# catalog.py — the registered systems and modules, by id
class ScopeCatalog:
    def __init__(self, systems: SystemsService) -> None: ...
    async def all(self) -> list[ScopeEntry]: ...                               # systems by name, then modules by name
    async def entries(self, ids: Iterable[UUID]) -> dict[UUID, ScopeEntry]: ...  # an id with no row is absent

# waiting.py
class WaitingDecisions:
    def __init__(self, binnacle: Binnacle, sweep: DecisionSweep, proposals: DecisionProposalStore,
                 domains: DecisionDomains, scopes: DocumentScopes, catalog: ScopeCatalog) -> None: ...
    async def listing(self) -> list[WaitingDecision]: ...          # oldest request first
    async def targets(self, decision_id: UUID) -> list[RelationTarget]: ...   # ruling 3, for the decision's document
    async def in_queue(self, document_id: UUID) -> bool: ...       # the document has a scope type: TDD or low-level TDD

# promotion.py
class Promoter:
    def __init__(self, binnacle: Binnacle, domains: DecisionDomains, catalog: ScopeCatalog) -> None: ...
    async def promote(self, decision_id: UUID, promotion: Promotion, actor: Actor) -> UUID:
        """The id of the long-term decision. One `promote_refined` call."""
```

`listing`: each open `promote` item whose decision has a `DOCUMENT_KIND` evidence reference to a TDD or a low-level TDD (a PRD or FRD decision is not in it; ruling in "Not in this ticket"). `in_queue` is true for a TDD or low-level TDD whether or not its names resolve.

`promote`, in this order: `BadPromotion` when `systems + modules` is empty (`Select at least one system or module.`), when an id is not in the catalog, when the relation is not `new` and `target` is None, when `partially_replaces` has a blank `part`, when `part` is given for another kind; `DomainOpen` when the decision's domain proposal is open; `LookupError` when the decision is not found. Then `refined = copy_in(source, promotion.domain)` with `refs = source.refs + the subject references`, and `supersedes=[target]`, `supplements=[target]` or `partially_supersedes=[DeclaredPartialReplacement(target=target, part=part)]` by the kind. Binnacle's refusals pass through unchanged.

- [ ] **Step 1:** Failing tests for `listing` and `targets`: a TDD decision with a proposal (names resolved, target shown with its `applies`); Review Focus 3 (no proposal row → `proposal is None`); Review Focus 8 (a PRD decision is absent); a promoted or declined decision is absent; a proposal whose module was removed since → the entry is left out, the others stay; `domain_open` true while its domain proposal is open.
- [ ] **Step 2:** Failing tests for `promote`: `new` with one system and one module → the long-term decision has the two subject references with the ids and all evidence references of the source, the source is `promoted`, the decision leaves `listing`; `replaces` → the target is `superseded`; `supplements` → the target stays `current` with the link; Review Focus 4; Review Focus 5 (supersede the target first, then promote with `replaces` → Binnacle's `InvalidTransition`, `get_many` shows no new long-term decision, the source is still in `listing`); Review Focus 6 (each `BadPromotion` case; nothing stored); Review Focus 7; the person's domain differs from the recorded one → the long-term decision is in the person's domain.
- [ ] **Step 3:** Run. Expected: FAIL.
- [ ] **Step 4:** Implement the four files.
- [ ] **Step 5:** Run. Expected: PASS. `lint-imports`, mypy.
- [ ] **Step 6:** Commit: `feat(core): the decisions that wait and the promotion with scope, domain and relation (MERIDIAN-231)`.

### Task 6: The API

**Files:**
- Create: `apps/meridian-api/src/meridian/adapters/api/decisions.py` (`decisions_router(waiting: WaitingDecisions | None, promoter: Promoter | None, catalog: ScopeCatalog | None, operator: Actor) -> APIRouter`, shaped as `domains.py`)
- Modify: `adapters/api/schemas.py`, `adapters/api/documents.py` (`AppDeps`: `waiting`, `promoter`, `catalog`; `DecisionOut.in_queue`), `adapters/api/app.py`, `apps/meridian-cli/src/meridian/adapters/cli/serve.py`
- Modify: `apps/meridian-web/openapi.json`, `apps/meridian-web/src/lib/generated/api.d.ts` (generated)
- Test: `apps/meridian-api/tests/test_decisions_queue.py`

**Routes:**

| Route | Result |
|---|---|
| `GET /decisions/waiting` | `list[WaitingOut]` (the fields of `WaitingDecision`) |
| `GET /decisions/scopes` | `list[ScopeEntryOut]` (`ScopeCatalog.all()`) |
| `GET /decisions/{decision_id}/targets` | `list[RelationTargetOut]` |
| `POST /decisions/{decision_id}/promotion` | body `PromotionIn` (the fields of `Promotion`); 200 `PromotedOut{decision_id}` |

Codes: `BadPromotion` and Binnacle's `UnknownDomain` → 422 with the message; `DomainOpen` → 409 with today's text (`_domain_first`); `LookupError` / `DecisionNotFound` → 404; another `BinnacleError` → 409; no service (Binnacle absent) → 503, as `domains.py`. `GET /documents/{document_id}/decisions`: each `DecisionOut` gets `in_queue: bool` (`WaitingDecisions.in_queue(document_id)`).

- [ ] **Step 1:** Failing tests (the fixtures of `test_decisions.py`): the four routes on a TDD decision with a proposal; Review Focus 5, 6, 7 as HTTP codes; `in_queue` true for a TDD document and false for a PRD document; today's `POST /decisions/{id}/promote` still works for a PRD decision.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; wire `serve.py`; regenerate `openapi.json` and `api.d.ts`.
- [ ] **Step 4:** Run the API tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(api): the decisions that wait, their targets, and the promotion (MERIDIAN-231)`.

### Task 7: The view "Waits on you"

**Files:**
- Modify: `apps/meridian-web/src/app/decisions/page.tsx` (the placeholder goes), `decisions/Views.tsx` (a count for "Waits on you")
- Create: `decisions/WaitingRow.tsx`, `decisions/PromotionForm.tsx`, `src/lib/promotion.ts`
- Test: `decisions/WaitingRow.test.ts`, `decisions/PromotionForm.test.ts`, `src/lib/promotion.test.ts`, `decisions/Views.test.ts`

**Interfaces — Consumes:** Task 6's routes, `GET /domains`, `POST /decisions/{decision_id}/decline` (today's). The page pattern is `decisions/domains/page.tsx`: the page does all calls, one form open at a time, focus returns to the opener.

**Produces (in `lib/promotion.ts`, pure):**

```ts
type FormState = { applies: string[]; domain: string; relation: RelationKind; target: string | null; part: string };
initial(w: WaitingOut, domains: Domain[]): FormState      // the proposal checked; no proposal: nothing checked, relation "new"
problem(s: FormState): string | null                      // the text that stops Promote, or null
body(s: FormState, scopes: ScopeEntryOut[]): PromotionIn  // splits `applies` into systems and modules
```

The row and the form follow the spec's "The UI" and the mockups: the decision text (name before id), a muted line for its document (a link), a muted line for the proposal ("applies to api, worker · new", or "no proposal"), one "Review" button. The form has three rows — Applies to (a check list of `GET /decisions/scopes`), Domain (a select of the active domains; while `domain_open`: the text "Waits for the domain `x`" and the link "Open Domains", and Promote is off), Relation (four choices; for the three that name a decision: a select of `GET /decisions/{id}/targets`, loaded when the form opens, and the two decisions side by side with what each applies to; for "partially replaces": the field "Which part") — then Promote, and Decline with its reason field (today's rule: off while the reason is empty). An empty list says so in the portal voice.

- [ ] **Step 1:** Failing tests: `initial` (with and without a proposal), `problem` (nothing checked → `Select at least one system or module.`; a relation with no target; `partially_replaces` with a blank part; `null` for a complete state), `body` (ids split by kind); `WaitingRow` markup (the three lines; "no proposal"); `PromotionForm` markup (the proposal's entries are checked; the domain note when `domain_open`; the side-by-side part only for the three kinds); `Views` shows the count.
- [ ] **Step 2:** Run `pnpm --filter meridian-web test`. Expected: FAIL.
- [ ] **Step 3:** Implement with the `impeccable` skill; biome and the type check clean.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(web): Decisions — the view "Waits on you" with the promotion form (MERIDIAN-231)`.

### Task 8: The document page and the Entities page

**Files:**
- Modify: `apps/meridian-web/src/app/documents/[id]/page.tsx` (the "Decisions for Binnacle" list, ~1908-1950), `documents/[id]/DecisionActs.tsx`
- Modify: `apps/meridian-web/src/app/Nav.tsx` (the `/entities` entry goes), `src/app/page.tsx` (the Entities item goes; the "not built yet" tag of Decisions goes), `apps/meridian-web/README.md`
- Removed by the controller, not by the implementer: `apps/meridian-web/src/app/entities/page.tsx`
- Test: `documents/[id]/DecisionActs.test.ts`

A waiting decision with `in_queue` shows its state and the link "Review in Decisions" (`/decisions`) where the buttons were; with `in_queue` false it keeps today's Promote, reason and Decline.

- [ ] **Step 1:** Failing tests: `DecisionActs` with `in_queue: true` renders the link and no button; with `false` renders today's markup (the existing tests stay green).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; remove the Entities entries; report the file for the controller to remove.
- [ ] **Step 4:** Run the web tests, biome, the type check, the build. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(web): a TDD decision is reviewed in Decisions; the Entities page is removed (MERIDIAN-231)`.

### Task 9: Documents and versions

**Files:** the spec (ruling 9: the "Promotion" paragraph and the "Binnacle" section), `docs/components/` pages that describe the sweep, the decisions run and the portal pages (search for `decisions-domain` and `Waits on you`), the CHANGELOGs and versions of core (0.12.0 → 0.13.0), API (0.6.0 → 0.7.0), CLI (0.9.6 → 0.9.7), web (0.12.0 → 0.13.0), as Task 7 of `docs/superpowers/plans/2026-12-21-domains.md` did. The core CHANGELOG names the two prompt versions.

- [ ] **Step 1:** Update the documents; each sentence must agree with the code of Tasks 1–8 (read the code, not this plan).
- [ ] **Step 2:** Run the full gate: `env -u MERIDIAN_TEST_DSN ./scripts/check.sh`. Expected: exit 0.
- [ ] **Step 3:** Commit: `docs: the promotion flow; versions (MERIDIAN-231)`.
