# One Entry for Each Action: Implementation Plan (MERIDIAN-200)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new writing action is one entry in one table; the shared run code knows no action name.

**Architecture:** A new package `assistants/actions/` holds the table `ACTIONS`. An `Action` is data; a `WritingAction` also has the steps that `_ReviseRuns.run_revise` calls. The CLI, the limits, the API and the service read the names, limits and words from the table.

**Tech Stack:** Python 3.13, psycopg, yoyo, pytest on a real Postgres, import-linter, Next.js/TypeScript (vitest).

**Spec:** `docs/superpowers/specs/2026-12-16-action-entries-design.md` (approved by the owner on 2026-12-16, with a patch version bump).

## Global Constraints

- No change of prompts, checks, settings keys, routes or stored runs. Visible changes: the words of a `lookup` run, and one order of findings (Task 7, step 4).
- Names and settings keys stay: `verb`, `[agents.verbs.<verb>]`.
- Import order (import-linter, `runner chain`): `runner` → `review | revise | consistency | verbs` → `passes` → `sessions` → `actions.table` → the entry modules → `actions.rounds` → `actions.content` → `actions.base`. `actions/__init__.py` has only a docstring, so that `actions.base` can be imported without the table. Nothing in `actions/` imports `sessions`, `passes`, `revise` or `runner` at run time.
- No assertion on behaviour changes in a present test. A test may change an import, a moved private name, or a `RunOut` factory that lacks the new fields.
- Gate: `./scripts/check.sh` with `MERIDIAN_TEST_DSN` unset. Never pipe it in a way that hides its exit code.
- Tests use only databases whose name ends in `_test`. Run no command that deletes files. Read nothing under `~/.config`. Never print a DSN.
- Commits: Conventional Commits, `(MERIDIAN-200)` in the subject, trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **A run row whose action was removed later:** the document page shows the name as its words and does not fail (Task 3).
2. **Sizes set on the runner, not per action** (`prompt_chars`, `read_chars`): they still apply to `design` and `describe`, which have shipped limits. `size_for` must not see a shipped entry (Task 2).
3. **The owner answers a question while a design round runs:** the recorded-answers check reads the threads again at the check, not from the first prompt (Task 7).
4. **A settings change while a run works** (`RunCoordinator.swap`): the new runner gives the names to the same service again, and the running run ends normally (Task 4).
5. **Rollback of migration 0047** on a database that holds a row with a new name (Task 4).

## File Structure

| File (under `packages/meridian-core/src/meridian/application/assistants/`) | Holds |
|---|---|
| `actions/base.py` | `Action`, `WritingAction`, `RunContext`, `Answer`, `StartContext` |
| `actions/content.py` | Pure helpers and section names that the entries and `revise.py` share: `after`, `content_after`, `header_finding`, `scope_sections`, `phase_missing`, `DESCRIBE_SECTION` |
| `actions/writing.py` | `revise`, `detail`, `describe`, `options` |
| `actions/plans.py` | `plan`, `plan-fix`, with the rules of the integration plan |
| `actions/details.py` | `design-details` |
| `actions/rounds.py` | `RoundAction`: what `design` and `low-level-design` share |
| `actions/design.py`, `actions/low_level.py` | the two round actions |
| `actions/table.py` | `ACTIONS`, the data entries of the other names, and the lookups |

---

### Task 1: The record of the prompts

The design asks for a record of each prompt before any move. The present runner tests already drive each action through its phases, its answer runs and its repair turns. So a pytest plugin records every session of those tests. This covers more than nine hand-written cases, the repair prompts included.

The plugin and its record are tools of this branch. They live in the plan's git-ignored workspace, not in the repository, because a stored copy of each prompt would fail at each later prompt change.

**Files:**
- Create: `<workspace>/prompt_record.py` (the directory that `scripts/sdd-workspace` prints)

**Interfaces:**
- Produces: `PROMPT_RECORD=write|check PROMPT_RECORD_DIR=<dir> uv run pytest -p prompt_record …` with the workspace on `PYTHONPATH`.

- [ ] **Step 1: Write the plugin.** It wraps `FakeEngine.open_session` and `FakeSession.turn` of `tests/integration/test_draft_runner.py`. For each test id it stores a JSON list of sessions: `verb`, `web`, `tools` (names), `system`, `schema`, `prompts`. Before it stores a text, it replaces each UUID by `<uuid-n>` and each 40-hex commit by `<sha-n>` (n = order of first use in the test; an 8-character prefix of a known UUID gets `<uuid-n:8>`), the pytest temp path by `<tmp>`, and an ISO date or time by `<time>`. `check` fails the test at teardown with a unified diff of the first difference.
- [ ] **Step 2: Record.** Run with `write` on `packages/meridian-core/tests/integration`. Then run `check` with no code change.
  Expected: PASS. If a test is not stable for another reason, normalise that cause. If that is not possible, list the test by name in the report.
- [ ] **Step 3: Prove that the record covers the actions.** Print the count of recorded sessions per verb.
  Expected: at least one session for each of `revise`, `detail`, `describe`, `options`, `design`, `design-details`, `low-level-design`, `plan`, `plan-fix`, and both the round and each design phase of the three design actions (the line `Phase:` in the prompt). If one is missing, add a normal test for it to the test file of that action, commit it, and record again.
- [ ] **Step 4: Prove that the check can fail.** Change one word in a prompt part of `revise.py`, run `check` (expected: FAIL with the diff), and put it back.

### Task 2: The table with the data; the limits and the CLI read it

**Files:**
- Create: `actions/__init__.py`, `actions/base.py`, `actions/table.py`
- Modify: `assistants/budget.py` (remove `SHIPPED_LIMITS` and `limits_for`) and each importer of `limits_for`; `apps/meridian-cli/src/meridian/adapters/cli/config.py`, `settings.py`; `packages/meridian-core/pyproject.toml` (the `runner chain`)
- Test: `packages/meridian-core/tests/unit/test_action_table.py`, `apps/meridian-cli/tests/test_config.py`, `test_settings_file.py`

**Interfaces:**
- Produces, in `actions/base.py`:

```python
Kind = Literal["run", "session", "development"]

@dataclass(frozen=True, kw_only=True)
class Action:
    name: str
    agent_type: str
    kind: Kind = "run"
    doing: str = ""          # "The agent is <doing>…"
    noun: str = ""           # "The <noun> failed: …"
    limits: Limits = Limits()
    next_follows: bool = False   # the runner starts the next run by itself
    configurable: bool = True    # False: `[agents.verbs.<name>]` is refused
```

- Produces, in `actions/table.py`:

```python
ACTIONS: dict[str, Action]
def limits_for(table: Mapping[str, Limits], verb: str | None) -> Limits
def run_names() -> frozenset[str]        # configurable, kind "run" or "development"
def session_names() -> frozenset[str]    # kind "session"
def agent_types() -> dict[str, str]      # name -> agent type, of both sets above
```

  They are functions, not constants, so that a test that adds an entry sees it.

- [ ] **Step 1: Write the failing tests** in `test_action_table.py`:

```python
def test_the_names_are_the_ones_of_the_cli_before():
    assert run_names() == {
        "draft", "revise", "review", "extract", "detail", "describe", "options", "design",
        "design-details", "low-level-design", "decisions", "lookup", "builder", "consistency",
        "plan", "plan-fix", "research", "research-skip", "system-review", "code",
    }
    assert session_names() == {
        "rate", "explain", "complete", "owner_brief", "executor", "check-propose",
    }

def test_each_run_has_its_words():
    assert [a.name for a in ACTIONS.values() if a.kind == "run" and not (a.doing and a.noun)] == []

def test_each_key_is_the_name_of_its_entry():
    assert all(key == action.name for key, action in ACTIONS.items())

def test_the_shipped_limits():
    for name in ("describe", "design", "low-level-design", "code-review"):
        assert limits_for({}, name) == Limits(tool_calls=150)
    assert limits_for({}, "code") == Limits(time_cap_seconds=3600.0, tool_calls=400)
    assert limits_for({}, "revise") == limits_for({}, None) == Limits()

def test_a_shipped_limit_does_not_hide_the_size_of_the_runner():
    assert size_for({}, "design", "prompt_chars", 1000) == 1000
```

- [ ] **Step 2: Run them.** `uv run pytest packages/meridian-core/tests/unit/test_action_table.py`. Expected: FAIL, no module `actions`.
- [ ] **Step 3: Write `base.py` and `table.py`.** Agent types come from `VERB_TYPES` as it is. The words come from `WORDS` in `apps/meridian-web/src/lib/runStatus.ts` as they are. New words: `lookup` → `("looking up a fact", "lookup")`. `next_follows` is true for `builder` and `consistency`. `code-review` is `kind="development"`, `agent_type="reviewer"`, `configurable=False`. Use the constants of `authoring.service` for the names that have one.
- [ ] **Step 4: Move the readers.** `limits_for` goes to `table.py`; `size_for` stays in `budget.py`. `config.py` and `settings.py` lose `RUN_VERBS`, `SESSION_VERBS`, `VERB_TYPES` and `AGENT_TYPES` and call the functions. The tests that import these constants call the functions. The message `[agents.verbs]: unknown verb 'x'` stays.
- [ ] **Step 5: Put `actions.table` below `sessions` in the `runner chain`** and run `uv run lint-imports` from `packages/meridian-core`. Expected: all contracts kept.
- [ ] **Step 6: Run** the new tests, `apps/meridian-cli/tests`, and the record check of Task 1. Expected: PASS.
- [ ] **Step 7: Commit** `refactor: one table of the agent's actions (MERIDIAN-200)`.

### Task 3: The status words come from the API

**Files:**
- Modify: `apps/meridian-api/src/meridian/adapters/api/schemas.py` (`RunOut`), `documents.py` (`_run_out`), `actions/table.py`; `apps/meridian-web/openapi.json`, `src/lib/generated/api.d.ts`, `src/lib/runStatus.ts`
- Test: `apps/meridian-api/tests/test_documents.py`, `test_action_table.py`, `apps/meridian-web/src/lib/runStatus.test.ts`

**Interfaces:**
- Produces: `words(verb: str) -> tuple[str, str]` and `next_follows(verb: str) -> bool` in `table.py`. `RunOut` gets the required fields `doing: str`, `noun: str`, `next_follows: bool`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_name_with_no_entry_is_its_own_words():
    assert words("old-action") == ("working (old action)", "old action")
    assert next_follows("old-action") is False
```

  In `test_documents.py`: a document with a running `lookup` run gives `doing == "looking up a fact"`, `noun == "lookup"`, `next_follows is False`; one with a `builder` run gives `next_follows is True`. In `runStatus.test.ts`: the factory gets `doing: "drafting"`, `noun: "draft"`, `next_follows: false`, and the tests for other actions give the words of their entry; a run with `doing: "looking up a fact"` shows `The agent is looking up a fact…`; `keepsPolling` is true for a succeeded run with `next_follows: true`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `runStatus.ts` loses `WORDS` and compares no `run.verb`. Write `openapi.json` the way the gate checks it (`scripts/check.sh` names the command), then `pnpm --filter meridian-web gen:api`.
- [ ] **Step 4: Run** the API tests, `pnpm --filter meridian-web test` and `pnpm --filter meridian-web exec tsc --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit** `fix: a lookup run has its own status words (MERIDIAN-200)`.

### Task 4: The database list goes; the service checks the name

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0047-no-verb-list.py`
- Modify: `application/authoring/service.py` (`start_run`, `use_actions`), `assistants/runner.py` (`DraftRunner.__init__`), `docs/ARCHITECTURE.md` (the DDL of `agent_run`)
- Test: `packages/meridian-core/tests/integration/test_action_names.py`

**Interfaces:**
- Produces: `AuthoringService.use_actions(names: Collection[str]) -> None`. `DraftRunner.__init__` calls `service.use_actions(ACTIONS)` with the live dict.

- [ ] **Step 1: Write the failing tests** (real Postgres, fixtures of `test_draft_runner.py`):

```python
async def test_an_unknown_action_is_refused_before_the_row(service):
    doc_id = await new_prd(service)
    runner(service, FakeEngine([]))
    with pytest.raises(ValueError, match="unknown action 'simplfy'"):
        await service.start_run(doc_id, "simplfy", None)
    assert await service.runs_for(doc_id) == []

async def test_the_database_takes_a_name_that_no_migration_knows(service, monkeypatch):
    monkeypatch.setitem(ACTIONS, "simplify", Action(name="simplify", agent_type="editor"))
    doc_id = await new_prd(service)
    runner(service, FakeEngine([]))
    assert (await service.start_run(doc_id, "simplify", None)).verb == "simplify"
```

  A third test, in the style of the present rollback tests in `tests/integration`: with a `simplify` row in the table, roll `0047` back (it passes, and the CHECK is back and not validated), then apply it again.
- [ ] **Step 2: Run them.** Expected: FAIL; the second one with `CheckViolation`.
- [ ] **Step 3: Implement.** The migration depends on `0046-read-indexes`. It drops the constraint with the loop of `0033-system-review.py`. Its rollback creates `agent_run_verb_check` as `NOT VALID` with the 19 names of `0033`. `start_run` checks only after `use_actions` was called; its docstring says so.
- [ ] **Step 4: Run** the new tests, `apps/meridian-cli/tests/test_serve.py` and the coordinator's swap tests. Expected: PASS.
- [ ] **Step 5: Commit** `refactor: the service checks an action's name, not the database (MERIDIAN-200)`.

### Task 5: The steps, with `revise`, `detail`, `describe` and `options`

After this task `run_revise` calls the steps for these four. The branches of the other five stay until Tasks 6 and 7.

**Files:**
- Create: `actions/content.py`, `actions/writing.py`
- Modify: `actions/base.py`, `actions/table.py`, `assistants/revise.py`, `assistants/sessions.py` (the parameter of `_Sessions.verb` is named `form`; `DESCRIBE_SECTION` moves to `content.py`)
- Test: `packages/meridian-core/tests/unit/test_writing_actions.py`

**Interfaces:**
- Produces, in `actions/base.py`:

```python
type Suggestion = tuple[str, Sequence[Mapping[str, object]]]   # (reason, changes)

@dataclass
class RunContext:
    """One writing run, as its first prompt read it. The run lock keeps the revision."""
    service: AuthoringService
    declaration: Declaration
    run: RunRow
    document: DocumentRow
    doc_type: DocumentType
    stored: StoredContent
    parent_items: Callable[[], Awaitable[str]]   # `_Sessions.parent_items` of the document
    phase: str = ""                              # "" for an action with no phases
    threads: Sequence[ThreadRow] = ()
    decision_group: Group | None = None          # a round sets it

@dataclass
class Answer:
    output: Mapping[str, object]
    suggestions: list[Suggestion]
    items: list[ReviewItem]
    calls: ReviewItem | None = None              # the list "The agent's calls"

@dataclass(frozen=True, kw_only=True)
class WritingAction(Action):
    note: Callable[[], str] | None = None        # None: the caller gives the note
    scope: tuple[str, ...] | None = None         # None: every section
    form: Literal["revise", "design"] = "revise" # the output schema of the session
    web: bool = False                            # the open web search of the session
    sources_part: bool = True                    # the sources part in the prompt
    evidence_required: bool = False              # `check_evidence(describe=…)`
    gap_codes: frozenset[str] = frozenset()      # the save's findings that `check` already named

    def phase_of(self, ctx: RunContext) -> str: ...                    # default ""
    async def prompt_parts(self, ctx: RunContext, groups: list[str]) -> list[str]: ...
    def scope_key(self, ctx: RunContext) -> str: ...                   # default self.name
    def sections(self, ctx: RunContext) -> tuple[str, ...] | None: ... # default self.scope
    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]: ...
    async def own_items(self, ctx: RunContext) -> list[ReviewItem]: ...
    async def save(self, ctx: RunContext, answer: Answer, attempt: int, usage: dict[str, object]) -> object: ...
```

  Defaults: `prompt_parts` returns `groups` (the shared part "Coherence groups", empty when the run has none). `check` returns `scope_findings(ctx, answer)` when `sections(ctx)` is not None. `own_items` returns `[]`. `save` calls `submit_suggestions`.
- Produces, in `content.py`: `scope_findings(ctx, sections, key, suggestions) -> list[DocFinding]` (the present `_check_scope`), `after`, `content_after`, `header_finding`.
- Produces, in `table.py`: `writing(verb: str) -> WritingAction` (raises `ValueError` `"<verb> is not a writing action"`).

- [ ] **Step 1: Write the failing tests** in `test_writing_actions.py`: `writing("options").sections(ctx)` is the choice section of a TDD; `writing("describe")` has `evidence_required` and no `sources_part`; `writing("review")` raises; a change outside the scope gives the code `options-scope` and the present message.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement, and change `run_revise` to this order.** First prompt: read the document → `phase_of` → the sources part (if `sources_part`) → the Systems list → the shared groups (an answer run, or a phase that is not `""` and not `"rounds"`) → `prompt_parts(ctx, groups)`. Submit: the unseen blocks of an answer run → `action.check` → the shared coherence check (if it applies and `decision_group` is None) → `own_items` → the evidence → the consistency fix → the save's own findings without `gap_codes` → the chosen conflicts, the tool limit and the asks → `action.save`. The usage marks `consistency_fix` and `_NO_CHANGE` stay in the shared code, before `save`.
- [ ] **Step 4: Move the rules** of the four actions into `writing.py`, with `_NO_CURRENT_NOTE` and `_check_options`.
- [ ] **Step 5: Run** the record check of Task 1 on all integration tests, and the unit tests. Expected: PASS, no difference.
- [ ] **Step 6: Commit** `refactor: revise, detail, describe and options hold their own steps (MERIDIAN-200)`.

### Task 6: `plan` and `plan-fix`

**Files:**
- Create: `actions/plans.py`
- Modify: `assistants/revise.py`, `actions/table.py`
- Test: `packages/meridian-core/tests/unit/test_plan_actions.py`

**Interfaces:**
- Consumes: the steps of Task 5.
- Produces: `PLAN`, `PLAN_FIX` in `plans.py`. Both have `gap_codes = frozenset({"work-order-cycle-across", *INTEGRATION_CODES})`.

- [ ] **Step 1: Write the failing tests.** `writing("plan").sections(ctx)` is `("work-orders", "clarifications")` on a plan, and `("system-scenarios", "integration-work-orders")` on an integration plan; the same for `plan-fix`. An answer with one question and one suggestion leaves `answer.suggestions == []` after `check` on a plan.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Move the rules:** the part "Answered questions" (after the groups; not on an integration plan), `_plan_answers`, `_plan_unrecorded`, `_plan_gaps`, the `_PLAN_*`, `_INTEGRATION_*` and `_FIX_ONE_SUGGESTION` findings, `_HOME`, and the three result texts. `save` of `plan` uses `submit_round` when `answer.calls` is not None. `save` of `plan-fix` sets `FIX_PENDING`, or the result "The fix run changed nothing.". The order of the findings stays as it is.
- [ ] **Step 4: Run** the record check and the tests named `*plan*`. Expected: PASS, no difference.
- [ ] **Step 5: Commit** `refactor: the plan actions hold their own steps (MERIDIAN-200)`.

### Task 7: `design-details`, `design` and `low-level-design`

**Files:**
- Create: `actions/details.py`, `actions/rounds.py`, `actions/design.py`, `actions/low_level.py`
- Modify: `assistants/revise.py`, `assistants/runner.py` (the imports of moved names), `actions/content.py` (`phase_missing`), `actions/table.py`
- Test: `packages/meridian-core/tests/unit/test_round_actions.py`; `test_low_level_phase.py` (the imports only)

**Interfaces:**
- Consumes: the steps of Task 5.
- Produces: `class RoundAction(WritingAction)` with the fields `one_suggestion_in_round: bool`, `own_lane: bool`, and the hooks `settled(doc_type, stored) -> frozenset[str]` (default empty; `design` overrides it), `phase_key(phase) -> str`, `phase_line(phase) -> str`, `opening_parts(ctx) -> list[str]`. `design.py` and `low_level.py` set these and their `PHASES` (sections that may change, sections that must have an item).

- [ ] **Step 1: Write the failing tests.** `phase_key`: `design` gives `design-round` and `design`; `low-level-design` gives `low-level-round`, `low-level-design-1` and `low-level-design-2`; `scope_key` of `design-details` gives `design-details-1` and `design-details-2`. For each key, the sections are equal to the present `_VERB_SECTIONS` and `_PHASE_SECTIONS` (write the tuples out in the test).
- [ ] **Step 2: Write a test for Review Focus 3** in `test_design_round.py`, if none is there: the fake session accepts a question of the owner during its turn, and the answer does not record it. Expected: the repair turn names `design-decision-missing`. It must pass before and after the move.
- [ ] **Step 3: Move the rules.** The parts keep their order: the parent's items (low-level), the phase line, the `realizes` line (low-level, design 1), the groups, the decision group, the open questions, the accepted questions with no decision. `RoundAction.check` reads the threads again for the recorded answers.
- [ ] **Step 4: One permitted difference.** `_bare_options` ("no 'Conflicts:'") ran after the evidence check. It is now the last finding of `RoundAction.check`, so it comes before an evidence finding when an answer has both. The set of findings is the same.
- [ ] **Step 5: Check that `revise.py` compares no action name.** `rg -n 'verb *(==|!=|in |not in )' packages/meridian-core/src/meridian/application/assistants/revise.py`. Expected: no line.
- [ ] **Step 6: Run** the record check, and all unit and integration tests of `meridian-core`. Expected: PASS; the only permitted difference is that of step 4, and the report names each test that shows it.
- [ ] **Step 7: Commit** `refactor: the design actions hold their own steps (MERIDIAN-200)`.

### Task 8: One start for the writing actions

**Files:**
- Modify: `actions/base.py`, the entry modules, `assistants/runner.py`
- Test: `packages/meridian-core/tests/integration/test_start_action.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class StartContext:
    service: AuthoringService
    declaration: Declaration
    document: DocumentRow
    doc_type: DocumentType
    stored: StoredContent | None
    routed_items: Callable[[], Awaitable[str]]
    integration_refusal: Callable[[UUID], Awaitable[str | None]]

# WritingAction
async def refusal(self, start: StartContext) -> str | None: ...   # default None
async def start_note(self, start: StartContext) -> str: ...       # default self.note()

# DraftRunner
async def start_action(self, document_id: UUID, name: str) -> RunRow
```

- [ ] **Step 1: Write the failing tests.** `start_action(doc, "design")` on a TDD with no chosen option raises the present text of `_design_refusal`; `start_action(doc, "revise")` raises `ValueError` `"revise needs a note"`, because it has neither a note nor its own `start_note`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** The refusals and notes of `options`, `design`, `design-details`, `low-level-design` and `plan` move to their entries. Each of their `start_*` methods becomes one call of `start_action`. `can_design` and `can_design_details` call the same refusal function as the entry. `start_describe` and `start_details` stay. The order of the refusals of each action stays.
- [ ] **Step 4: Run** the record check and the tests of `meridian-core` and `meridian-api`. Expected: PASS.
- [ ] **Step 5: Commit** `refactor: one start for the writing actions (MERIDIAN-200)`.

### Task 9: The proof, the documents and the version

**Files:**
- Create: `packages/meridian-core/tests/architecture/test_action_names.py`, `apps/meridian-cli/tests/test_made_up_action.py`, `docs/decisions/DEC-0028-action-entries.md`
- Modify: `application/ports.py` (`RunRow.is_a`); the history questions in `coordinator.py`, `runner.py`, `consistency.py`, `review.py`, `authoring/service.py`, `api/documents.py`; `docs/ARCHITECTURE.md`, `CHANGELOG.md`; the versions

**Interfaces:**
- Produces: `RunRow.is_a(self, verb: str) -> bool`, for questions about past runs.

- [ ] **Step 1: Write the architecture test.** It reads `packages/*/src` and `apps/*/src` with `ast`, without `actions/`, the migrations and `RunRow.is_a`. It reports a comparison (`==`, `!=`, `in`, `not in`) or a `match` case in which one side is a name or attribute `verb` and the other side is a name of `ACTIONS`, a `*_VERB` constant, or a collection that holds one. Samples that it must report: `if run.verb == "plan": ...`, `if verb in ("plan", FIX_VERB): ...`. Samples that it must not: `if verb != "default": ...`, `run.is_a("review")`.
- [ ] **Step 2: Run it.** Expected: FAIL with the history questions only. A line in the run code is a fault of Tasks 5 to 8.
- [ ] **Step 3: Add `is_a`** and use it for the history questions. Run the test. Expected: PASS.
- [ ] **Step 4: Write the made-up action** in `test_made_up_action.py`. `monkeypatch.setitem(ACTIONS, "simplify", …)` is its only product input. The entry is a subclass of `WritingAction` with `agent_type="editor"`, `doing="simplifying the text"`, `noun="simplification"`, a note, a scope of one section, and a `check` that adds the finding `simplify-longer` when the new text is not shorter. With a real service, a real `_test` Postgres and a fake engine, the test asserts:
  1. A settings file with `[agents.verbs.simplify]` and `max_attempts = 2` loads, and the run gets that limit.
  2. `start_action(doc_id, "simplify")` sends the note and the document in the prompt.
  3. The first answer is longer: the repair prompt has `simplify-longer`. The second answer is shorter: one waiting suggestion is stored, and the run succeeded with 2 attempts.
  4. The document route of the API gives `verb == "simplify"`, `doing == "simplifying the text"`, `noun == "simplification"`.
- [ ] **Step 5: Run it.** Expected: PASS. If it needs a product change, that change is a missing part of this plan: make it general, not for `simplify`.
- [ ] **Step 6: Write the documents.** DEC-0028 (context, the two decisions of the owner, options, consequences: how to add an action, in five lines); `ARCHITECTURE.md` (the agent runner, the `runner chain` row, a row for the new test); `CHANGELOG.md` (Changed: the table and the migration; Fixed: the words of `lookup`).
- [ ] **Step 7: Bump** 0.9.0 → 0.9.1 in `packages/meridian-core/pyproject.toml`, `apps/meridian-cli/pyproject.toml` and `apps/meridian-web/package.json`; 0.3.0 → 0.3.1 in `apps/meridian-api/pyproject.toml`; `uv lock`.
- [ ] **Step 8: Look at the page.** Render the document page with a running `lookup` run and check the line "The agent is looking up a fact…" in a screenshot.
- [ ] **Step 9: Run the full gate.** Expected: exit 0.
- [ ] **Step 10: Commit** `test: a made-up action needs one entry only (MERIDIAN-200)`.

No live run with a real model is planned: the record shows equal prompts, schemas and tools.
