# The One-Time Pass and the "Not pinned" View (MERIDIAN-234) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person sees each promoted decision that has no system and no module, gets an agent's proposal for what it applies to and for its domain, and approves or changes it row by row.

**Architecture:** Three new components in `application/decisions/`: `UnpinnedDecisions` (the list), `PinPass` (the background pass: batches, state, storage of the proposals) and, in `application/assistants/`, `PinProposer` (one agent session for one batch, in the form of `CheckProposer`). The proposals reuse the `decision_proposal` table and the domain proposals of the sweep. Approve and Change reuse `ScopeChanger` and the form "Change what it applies to", which both get a domain.

**Tech Stack:** Python 3.13 (meridian-core, FastAPI), PostgreSQL, binnacle-core 0.7.0, Next.js 16 / vitest / biome.

**Spec:** `docs/superpowers/specs/2026-12-20-systems-modules-decisions-design.md`: owner decision 11, "The one-time pass", "Transition", and mockup 6 in `2026-12-20-systems-modules-decisions-mockups.html`.

**Owner decisions 2026-12-22 that change the spec's row buttons:**
- **No Skip button.** A row that the person does not act on stays in the list. Cancel in an open form closes the form.
- **Discard** is the act `retire` of Binnacle (BINNACLE-2). It is NOT in this plan: it is its own ticket, which waits for BINNACLE-2.

## Global Constraints

- One responsibility per class and per file; state stays private to its class. No decision logic in `DraftRunner` or `AuthoringService`.
- **One transaction:** Approve and Change are ONE `record_long_term` call whose NewDecision has `supersedes=[<old id>]` (`ScopeChanger`). Never "record, then link".
- Layers adapters → application → domain; `uv run lint-imports --config packages/meridian-core/pyproject.toml` green; mypy strict.
- A decision is "not pinned" when it is long-term, `current`, and has no reference with role `subject` and kind `system` or `module`. This rule is in ONE place (`application/decisions/refs.py`); `DecisionSweep.promoted_for` uses the same helper.
- The agent proposes; code checks each proposal (ids, names, domain) before it is stored. Nothing of a refused output is stored.
- The pass never changes a decision in Binnacle. Only a person's Approve or Change does.
- Page texts are verbatim from this plan. The view name is exactly `Not pinned`.
- TDD: failing test first, through the real path; the report shows each red run. Run the WHOLE API suite before each report (`test_documents.py::test_the_paths` and `tests/test_page_queries.py` list each route). A new constructor parameter of `DraftRunner` must be added to `tests/unit/test_runner_settings.py` (not expected here).
- Run no command that deletes. Read nothing under `~/.config`. Never print the DSN.
- Versions: core 0.16.0, API 0.10.0, web 0.16.0, CLI 0.9.10. Migration `0052-pin-proposals`.

## Review Focus

1. The pass runs two times (a second press, or a restart in the middle): a decision that has a proposal is not sent again, and no proposal is overwritten.
2. The agent names a system or module that is not registered, an unknown decision id, or a domain that is not registered: the batch gets one repair turn; a second bad answer fails the batch and stores nothing of it; the other batches still run.
3. A person approves a row whose proposed domain is a new domain that nobody approved yet: refused with the text of the promotion flow for an open domain proposal; nothing is recorded.
4. A person approves a row and the decision was replaced a moment before (two tabs): 409 "Only a promoted decision in force can change what it applies to."; the list then no longer has the row.
5. An ingested decision with a free-text subject (`component:…`): it is in the list, the agent gets the free text as a hint, and Approve keeps that reference on the new decision.

---

### Task 1: The proposal carries a domain and a reason

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0052-pin-proposals.py` (`ALTER TABLE decision_proposal ADD COLUMN domain text, ADD COLUMN reason text`; rollback drops both; `__depends__ = {"0051-decision-proposals"}`)
- Modify: `packages/meridian-core/src/meridian/application/ports.py` (`ScopeProposal.domain: str | None = None`, `ScopeProposal.reason: str | None = None`, last fields), `adapters/store/store.py` (read and write both)
- Test: the store tests of decision proposals

- [ ] Failing test: a proposal with `domain="architecture"`, `reason="It names two services."` and empty `systems`/`modules` is read back equal; a proposal written by the sweep (no domain, no reason) still reads with both None. Run, fail, implement, run, commit.

### Task 2: `UnpinnedDecisions` and `GET /decisions/unpinned`

**Files:**
- Create: `packages/meridian-core/src/meridian/application/decisions/unpinned.py`
- Modify: `application/decisions/refs.py` (`is_pinned(d: Decision) -> bool`), `application/sweep.py` (`promoted_for` uses it), `application/decisions/model.py`, `apps/meridian-api/.../decisions.py` + `schemas.py`, the composition roots, the two route-list guard tests
- Test: `tests/integration/test_unpinned_decisions.py`, `apps/meridian-api/tests/test_decisions.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class PinProposalView:
    applies: tuple[ScopeEntry, ...]   # () = the agent found nothing that this is about
    domain: str                       # as `domain_view`: the approved proposal's domain, else the proposed one, else the decision's own
    proposed_domain: str | None
    domain_open: bool
    reason: str

@dataclass(frozen=True)
class UnpinnedRow:
    decision_id: UUID
    outcome: str
    scenario: str
    domain: str                       # the decision's own domain today
    source: str                       # what a person knows it by, e.g. "meridian:DEC-0016"; "" when it has none
    hints: tuple[str, ...]            # its subject references that are not a system or a module, as "kind:identifier"
    proposal: PinProposalView | None  # None = the pass did not reach it yet

class UnpinnedDecisions:
    def __init__(self, binnacle: Binnacle, proposals: DecisionProposalStore, domains: DecisionDomains, catalog: ScopeCatalog) -> None: ...
    async def listing(self) -> list[UnpinnedRow]: ...   # all pages, newest first
```

- `GET /decisions/unpinned` → `{"rows": [...], "pass": {"state": "idle"}}` (Task 4 fills `pass`).
- `source`: read how the ingested decisions carry their key (the decision's `source` and its metadata; see how the sweep and the ingest write them) and give `"<source>:<key>"`.

- [ ] Failing tests: a long-term current decision with no subject is listed; one with a module subject is not; a superseded one is not; a short-term one is not; one with a `component:` subject is listed with the hint; a row with a stored proposal gives the view (names from the catalog, unconfirmed modules too); `promoted_for` still passes its tests. API: the route answers, and it is in both guard lists. Run, fail, implement, whole API suite, regenerate `openapi.json` and `api.d.ts`, commit.

### Task 3: Approve and Change set the domain too

**Files:**
- Modify: `application/decisions/rescope.py` (`ScopeChanger.change(..., domain: str | None = None)`), `apps/meridian-api/.../schemas.py` (`ScopeIn.domain: str | None = None`), `decisions.py`
- Test: the tests of `ScopeChanger` and of `POST /decisions/{id}/scope`

**Interfaces:**
- `change(decision_id, systems, modules, actor, domain=None)`: `domain` None keeps the old domain. A domain that is not registered → `BadPromotion("The domain is not registered.")`. The refusal "The decision applies to this now." is given only when the scope AND the domain are both unchanged. Still ONE `record_long_term` with `copy_in(old, domain or old.domain)`.
- A reference of the old decision that is not a `system`/`module` subject stays on the new one (Review Focus 5; already so: keep it, test it).

- [ ] Failing tests: scope + new domain → the new decision has both, the old is `superseded`; same scope, new domain → accepted; unknown domain → 422 with the text; `component:` reference kept. Run, fail, implement, whole API suite, commit.

### Task 4: `PinProposer` and `PinPass`

**Files:**
- Create: `application/assistants/pin_propose.py` (`PinProposer`), `application/assistants/prompts/pin-propose.md` and `pin-propose-system.md` (+ functions in `prompts/__init__.py`), `application/decisions/pin_pass.py` (`PinPass`), `application/decisions/pin_checks.py` (the pure checks of one batch answer)
- Modify: `apps/meridian-api/.../decisions.py` + `schemas.py`, composition roots, guard tests
- Test: `tests/unit/test_pin_checks.py`, `tests/integration/test_pin_pass.py`, API tests

**Interfaces:**
- Produces:

```python
# pin_checks.py
@dataclass(frozen=True)
class PinAnswer:              # one decision of the agent's answer, as written
    id: str
    systems: tuple[str, ...]  # names
    modules: tuple[str, ...]  # names
    domain: str               # a registered name, or "" with new_domain
    new_domain: NewDomain | None
    reason: str

def check(answers: Sequence[PinAnswer], wanted: Collection[UUID], entries: Sequence[ScopeEntry],
          domains: Collection[str]) -> dict[UUID, tuple[ScopeProposal, NewDomain | None]] | list[str]:
    """The proposals by decision id, or the problems as sentences for the repair turn: an id
    that was not sent, a decision with no answer or two, a name that is no system or module, a
    domain that is not registered, both or none of domain / new_domain, an empty reason."""

# pin_propose.py — the form of CheckProposer: one session, no tools, a JSON output schema,
# the first turn and ONE repair turn, a time cap of 300 s.
class PinProposer:
    def __init__(self, engine: AgentEngine) -> None: ...
    async def __call__(self, batch: Sequence[UnpinnedRow], entries: Sequence[ScopeEntry],
                       domains: Sequence[tuple[str, str]]) -> dict[UUID, tuple[ScopeProposal, NewDomain | None]]: ...

# pin_pass.py
@dataclass(frozen=True)
class PassState:
    state: Literal["idle", "running"]
    left: int                 # decisions with no proposal yet
    error: str | None         # the last failed batch, in plain words

class PinPass:
    BATCH: Final = 20
    def __init__(self, unpinned: UnpinnedDecisions, propose: Proposer, proposals: DecisionProposalStore,
                 domains: DecisionDomains, catalog: ScopeCatalog) -> None: ...
    def start(self) -> bool:  # False: it runs already. Schedules one task; never raises.
    async def state(self) -> PassState: ...
    async def aclose(self) -> None: ...
```

- The pass takes the rows whose `proposal` is None, in batches of 20, one batch after the other. For each good batch it stores each proposal (`put_decision_proposal`, with `relation="new"`, the domain and the reason) and tells `DecisionDomains.propose` for a new domain. A failed batch sets `error` and the pass goes on with the next batch.
- The prompt gives: the decisions of the batch (id, decision, context, domain today, hints), each system and module (name, kind, the system of a module), each domain with its definition. The system prompt says: choose the modules that the decision is about, or the system when it is about more than one of its modules or about a rule between them; choose nothing when it is about no system and no module, and say why; one domain from the list, a new one only when none fits; one sentence of reason.
- API: `POST /decisions/unpinned/propose` → 202, or 409 "The pass runs already."; `GET /decisions/unpinned` gives `pass` = `{state, left, error}`.

- [ ] Failing tests: each problem of `check`; a pass over 45 decisions with FakeEngine makes 3 sessions and stores 45 proposals; a second `start` sends nothing (Review Focus 1); a batch with a bad answer two times stores nothing of it and the next batch is stored (Review Focus 2); a new domain is proposed once for the decision; `start` while running gives False; the two routes; guard lists. Run, fail, implement, whole API suite + CLI `serve` tests, regenerate OpenAPI, commit.

### Task 5: The view "Not pinned"

**Files:**
- Create: `apps/meridian-web/src/app/decisions/unpinned/page.tsx`, `UnpinnedGroups.tsx`, `UnpinnedRow.tsx`, `src/lib/unpinned.ts` (grouping; pure) with tests
- Modify: `apps/meridian-web/src/app/decisions/Views.tsx` (the link `Not pinned` between All and Domains, with its count), `ScopeForm.tsx` (a domain select, used by Change and Choose), `DESIGN.md` if a new element appears
- Use the impeccable skill; rendered check at 1280 and 390.

**Texts (verbatim):**
- Intro: `These decisions were promoted before a decision had to say what it applies to. Each still goes to every agent run. When you approve a row, a copy with what it applies to replaces the old decision.`
- Group heading: `Proposed: applies to <names>` with `<n> decisions`; the group `No proposal`; the group `Not read yet` (rows with no proposal from the pass).
- Row: the decision, its source in the id style, then `Proposed: domain <domain>. "<reason>"`.
- Buttons: a row with a proposal has `Approve` and `Change`; a row in `No proposal` or `Not read yet` has `Choose`. No Skip. (Discard comes with its own ticket.)
- Pass: the button `Propose for <left> decisions` while `left > 0` and the state is idle; `The agent reads the decisions…` while it runs; the error line when `error` is set.
- An empty list: `Each decision says what it applies to. The transition is over.`

**Rules:**
- Groups: by the set of proposed names, the largest group first; then `No proposal`, then `Not read yet`.
- Approve posts the proposal to `POST /decisions/{id}/scope` (systems, modules, domain). On success the row leaves the list and the counts change; focus goes to the next row's first button. A refusal shows its text at the row.
- Change and Choose open `ScopeForm` under the row, filled with the proposal when there is one; Cancel closes it and returns focus to the button.
- A row whose proposed domain is open shows `Waits for the domain <name>.` with the link `Open Domains`, and Approve is disabled with that reason (`aria-describedby`).
- While the pass runs the page reads `GET /decisions/unpinned` again every 5 seconds, and stops when the state is idle.

- [ ] Failing tests (vitest, the repo's form): grouping and order; the texts; the buttons of each kind of row; the disabled Approve; the Views link and count. Run, fail, implement, `pnpm test`, `pnpm lint`, `pnpm typecheck`, rendered check, commit.

### Task 6: Documents and versions

- [ ] `docs/components/decisions-pages.md` (the view, the components, the routes), the spec ("each row has Approve, Change and Skip" → the owner's decisions of 2026-12-22: no Skip; Discard = Binnacle `retire`, its own ticket), `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the versions of Global Constraints. Commit.

## Not in this plan

- **Discard** (retire a decision): its own ticket; it waits for BINNACLE-2.
- The count "not pinned" in a place other than the Decisions views.
- What a run reads during the transition (spec piece 4): MERIDIAN-222.
- A second proposal for a row that has one ("propose again").
