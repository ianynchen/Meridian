# Agent sessions, traces and logs (MERIDIAN-247) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Meridian saves one row for each agent session with the exact prompt versions it received, sends each run as a trace to the addresses in the settings, and puts the run id on each log line.

**Architecture:** `RecordedEngine` wraps the `AgentEngine` of Meridian: it is the one place that sees all sessions, so it writes the row and makes the session span. `RunScope`, a context variable set where the work of a run starts, says which run and step a session belongs to and makes the run span. `Telemetry` in `meridian-cli` is the only code that knows the OTEL SDK, the addresses and the text switches.

**Tech Stack:** Python 3.13, psycopg 3, yoyo, `opentelemetry-api` (core), `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` 1.46 (CLI), Tradewind with `trace_text`.

**Spec:** `docs/superpowers/specs/2026-12-23-observability-design.md`, sections "Meridian: the session history", "Meridian: traces and logs", "Errors and edge cases", "Tests". This plan is PR 2 of its "Order of the work". Requests, database, httpx, `load document` and portal spans are PR 3 (MERIDIAN-248), not here.

## Global Constraints

- "A list holds exactly the files whose text the session received; a rating is wrong without that."
- `agent_run.usage["prompts"]` keeps its form `{file: hash}` and the same files as today.
- "A row that cannot be written is logged; the run goes on." An error in our span code never breaks a run.
- With no address: no SDK, no thread, no network call; rows and logs as normal; `trace_id` is NULL.
- Text (prompt, answer, tool input and result, message and stack trace of an error) goes to an address only when the switch of that address is on. Default: off. The new log lines hold no text.
- Never a key in a log line, an error, a row or an agent's environment.
- `Telemetry` waits at most 2 s at the stop.
- The OTEL SDK and the exporters are imported only in `apps/meridian-cli/src/meridian/adapters/cli/telemetry.py`; all other code uses `opentelemetry-api`.
- The import contracts stay; componentized design: one responsibility for each class and file, its state private.
- Test first. Only `_test` databases. No command that deletes. No CI test uses a subscription or a real address.
- For OTEL and LangFuse details read the official documents of the installed version; do not use memory.

## Review Focus

1. An API refusal in the middle of a run: two sessions, two rows, and the second list does not have the files of the first one's repair turns (Task 1, 3).
2. A settings save during a run: the new engines write rows too (Task 3).
3. `LANGFUSE_BASE_URL` with a slash at its end, only one of the two LangFuse keys, or an address with a password in it: works, or one clear warning, and never a key in the log (Task 5).
4. The Grafana headers in `OTEL_EXPORTER_OTLP_HEADERS` must not go to LangFuse, nor the LangFuse key to Grafana (Task 5).
5. Two runs at the same time, and a run that starts another run: each row, span and log line has its own run id (Task 4).

## Files

| File | Responsibility |
|---|---|
| `packages/meridian-core/src/meridian/application/assistants/prompts/__init__.py` | + the prompt list of a session |
| `…/adapters/store/migrations/0054-agent-session.py`, `…/adapters/store/store.py`, `…/application/ports.py` | The table, its row and its two store methods |
| `…/application/assistants/recorded_engine.py` (new) | `RecordedEngine` and its session: row and session span |
| `…/application/assistants/run_scope.py` (new) | `RunScope`, the run span, the step |
| `apps/meridian-cli/src/meridian/adapters/cli/telemetry.py` (new) | SDK, addresses, text switches, stop |
| `apps/meridian-cli/src/meridian/adapters/cli/logs.py` (new) | One formatter for all lines |

Paths below that start with `assistants/` or `development/` are under `packages/meridian-core/src/meridian/application/`.

---

### Task 1: The prompt list of each session

**Files:**
- Modify: `assistants/prompts/__init__.py`, `assistants/sessions.py`, `assistants/passes.py`, `assistants/research_check.py`, `assistants/research_run.py`, `assistants/pin_propose.py`, `assistants/check_propose.py`, `development/reviewsession.py`, `development/review.py`, `development/decisioncheck.py`, `development/coding.py`, `development/brief.py`
- Test: `packages/meridian-core/tests/unit/test_prompts.py`, new `packages/meridian-core/tests/integration/test_session_prompts.py`

**Interfaces — produces** (in `assistants/prompts/__init__.py`):

```python
class PromptFile(NamedTuple):
    body: str
    digest: str
    version: int

def open_session_prompts(*parts: Mapping[str, str]) -> dict[str, str]:
    """Start the list of the next session in the current context, with the files of `parts`
    (read earlier for a part of its prompt); each file read after this is added to it."""

@contextmanager
def session_prompts(*parts: Mapping[str, str]) -> Iterator[dict[str, str]]:
    """`open_session_prompts` for the block; the list that was open before is open again after it."""

def current_session_prompts() -> dict[str, str] | None:
    """The live list, or None when no place opened one."""

def named_prompts(files: Mapping[str, str]) -> list[dict[str, object]]:
    """`[{"title": "design", "version": 3, "hash": "9f3c0a1b2c3d"}, …]`, sorted by title."""
```

`_parse` and `_load` return `PromptFile`; a file with no `version:` raises the same kind of `ValueError` as one with no `hash:`. `_text` adds the file to the run's record and to the session's list. `open_prompt_record` also closes the open session list, so a new run and `_built` never write to the list of another session.

- [ ] **Step 1: Failing unit tests** in `test_prompts.py`:
  - `test_a_session_list_has_only_what_was_read_for_it`: open the run record, read `design_note()`, then in `session_prompts({"a.md": "x"})` read `ste_system()`: the list is `{"a.md": "x", "ste.md": …}`, the record has the files of both reads and not `a.md`.
  - `test_a_nested_list_gives_the_outer_one_back`; `test_parallel_tasks_have_their_own_lists` (two tasks under `asyncio.gather`); `test_building_a_verb_adds_nothing_to_an_open_list` (`_built`).
  - `test_named_prompts_have_title_version_and_hash`: values against the front matter of `design.md`.
- [ ] **Step 2: Failing integration tests** in `test_session_prompts.py`. A test engine wraps the existing fakes and keeps `current_session_prompts()` at each `open_session`; compare the sets of names at the end of the run. **Write each expected set by hand from the prompts that the fake session received, not from the code.** Cases:
  - a first draft with one failed check: its files with `repair.md`, no more;
  - a run whose first turn is refused by the API (`session_lost`) after an earlier repair turn: the second list has the first prompt, the system prompt and the retry file, not the repair file;
  - a review with its completeness, rating, explain and owner brief sessions: five lists, each with its own files;
  - a research run with two subjects and the join: three lists;
  - a coding run with decisions in force: `code.md`, `code-system.md` and `decisions-code.md`, because the agent reads the brief;
  - fix round 1 (resumed): the fix prompt and the system prompt, **not** the fresh prompt; fix round 3 (fresh): the fresh prompt, the system prompt and the brief's file; then the re-review: only its own files;
  - a PR review with two lenses: each list has its own `pr_lens` file and not that of the other;
  - the pin proposal and the check proposal: their two files each.
  - In every document case also: `usage["prompts"]` equals the set that main gives today (write it by hand once, run it against the code before the change).
- [ ] **Step 3: Run both; they fail** because the functions do not exist.
- [ ] **Step 4: Implement.** What the code does not tell you:
  - `attempts`: open the list at the start with the run's record so far (`start_*` read those files for the note) and `verb.prompts`. Before the retry prompt of a lost session is made, open a new list from the files of the first prompt and the system prompt. `submit` and side sessions use `session_prompts`, so their files do not land in the main list.
  - `_side_session`: the block starts with `spec.prompts`, before `first()`.
  - Research: read the shared parts (brief part, decisions) in their own `session_prompts` block, and give that list to each subject's block. The join gets `join_verb.prompts`.
  - `ReviewSessions.open` takes `system: Callable[[], str]` and opens the list itself; `Reviewer._ask` takes the prompt as a `Callable[[], str]`, so both texts are read inside the block.
  - `Brief` gets `prompts: Mapping[str, str]`, the files read for its text. `CodingRun` hands it to each session that gets the brief. In `fix` make the fresh prompt only when it is used.
- [ ] **Step 5: Run** `uv run pytest tests/unit tests/integration/test_session_prompts.py -q` and the integration tests of the changed modules. Expected: PASS.
- [ ] **Step 6: Commit** `feat: each agent session knows the prompt files it received`

---

### Task 2: The table `agent_session`

**Files:**
- Create: `packages/meridian-core/src/meridian/adapters/store/migrations/0054-agent-session.py`
- Modify: `…/adapters/store/store.py`, `…/application/ports.py`, `docs/ARCHITECTURE.md` (the schema part)
- Test: new `packages/meridian-core/tests/integration/test_store_agent_sessions.py`

**Interfaces — produces** (in `application/ports.py`):

```python
type SessionOutcome = Literal["answered", "failed", "stopped"]

@dataclass(frozen=True)
class AgentSessionRow:
    id: UUID
    session_id: str
    run_kind: Literal["document", "development"] | None
    run_id: UUID | None
    verb: str | None
    step: str | None
    backend: str
    model: str
    effort: str | None
    prompts: list[dict[str, object]]
    turns: int
    outcome: SessionOutcome
    reason: str | None
    usage: dict[str, object]
    cost_usd: float | None
    started_at: datetime
    ended_at: datetime
    trace_id: str | None

class AgentSessionStore(Protocol):
    async def add_agent_session(self, row: AgentSessionRow) -> None: ...
    async def agent_sessions(self, run_id: UUID) -> list[AgentSessionRow]: ...  # by started_at, id
```

- [ ] **Step 1: Failing tests:** a row goes in and comes back equal (with NULLs, and with all fields); two rows with the same `session_id` are both kept; `run_kind` without `run_id` is refused, and an unknown outcome; the migration goes down and up again.
- [ ] **Step 2: Run; they fail** (no table).
- [ ] **Step 3: Migration.** The columns as in the row, in the style of `0053`: `CHECK` on `run_kind`, `outcome`, `turns >= 0` and `(run_kind IS NULL) = (run_id IS NULL)`; `cost_usd double precision`; `usage` and `prompts` `jsonb NOT NULL`; no foreign key, with the reason in the docstring; an index on `run_id`. `add_agent_session` uses `_tx`, `agent_sessions` is a `@cached_read`.
- [ ] **Step 4: Run; PASS**, with `tests/architecture` and `test_store_indexes.py`.
- [ ] **Step 5: Commit** `feat: the table agent_session`

---

### Task 3: `RecordedEngine` writes the rows

**Files:**
- Create: `assistants/run_scope.py` (the values only; Task 4 adds the spans), `assistants/recorded_engine.py`
- Modify: `assistants/engine.py` (`EngineTurn.cost_usd: float | None = None`), `assistants/tradewind_engine.py` (`turn` gives `result.cost_usd` on each result), `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (`_engine` and its callers)
- Test: new `packages/meridian-core/tests/unit/test_recorded_engine.py`, `tests/unit/test_tradewind_engine.py`, `apps/meridian-cli/tests/test_serve.py`

**Interfaces — consumes:** Task 1 `current_session_prompts`, `named_prompts`; Task 2 `AgentSessionRow`, `AgentSessionStore`.

**Produces:**

```python
# run_scope.py
type RunKind = Literal["document", "development"]

@dataclass(frozen=True)
class RunScope:
    kind: RunKind
    run_id: UUID
    step: str | None = None

def current_run() -> RunScope | None: ...

@contextmanager
def run_step(step: str) -> Iterator[None]:
    """The step of the sessions opened in the block. Outside a run it does nothing."""

# recorded_engine.py
class RecordedEngine:
    def __init__(self, inner: ClosableEngine, settings: EngineSettings, store: AgentSessionStore) -> None: ...
    # open_session, capabilities and aclose, as `AgentEngine`
```

- [ ] **Step 1: Failing unit tests** with a fake inner engine and a fake store:
  - two good turns: one row at `close`, `turns` 2, usage summed with `add_usage`, cost summed, `answered`, no reason, the backend, model and effort of the profile that the call used (the verb's, `profile=`, and the one of the `workspace`);
  - last turn with no output: `failed` with its reason; a good turn after a failed one: `answered`, no reason;
  - the turn is cancelled: `stopped`, the turns that ended are counted, and `CancelledError` goes on; a turn that raises: `failed`, and the error goes on;
  - no turn has a cost: `cost_usd` is None; one of two has: that one;
  - the list is read at the close, so a file of a later turn is in it; no open list: `[]` and one warning that names the verb;
  - the store raises: one logged error, `close` returns; the inner `close` raises: the row is written and the error goes on; two calls of `close`: one row;
  - `open_session` raises: no row, the error goes on;
  - every other member of the session (`tool_limit_reached`, `web_calls`, `refusals`, `pages`) goes to the inner session.
- [ ] **Step 2: Run; they fail.** **Step 3: Implement.** The session's class is private to the module.
- [ ] **Step 4: Failing test in `test_serve.py`:** after a settings save the runner, development, the check proposer and the pin proposer all have a `RecordedEngine` around the engine of `make_engine`, and the shutdown still closes each inner engine once. Then wire `_engine(config, make_engine, store)`; `build_runner` gets the store.
- [ ] **Step 5: Run** both packages' tests for these files. PASS. **Commit** `feat: one row for each agent session`

---

### Task 4: The run scope, the run span and the session span

**Files:**
- Modify: `assistants/run_scope.py`, `assistants/recorded_engine.py`, `assistants/runner.py`, `assistants/system_review.py`, `assistants/passes.py`, `assistants/research_run.py`, `development/service.py`, `development/reviewsession.py`, `development/review.py`, `development/decisioncheck.py`, `development/coding.py`, `packages/meridian-core/pyproject.toml` (`opentelemetry-api>=1.46,<2`; the SDK in the dev group)
- Test: new `packages/meridian-core/tests/unit/test_run_scope.py`, new `packages/meridian-core/tests/integration/test_run_traces.py`, `tests/architecture/test_no_otel_sdk.py` (as Tradewind's)

**Interfaces — produces** (in `run_scope.py`):

```python
#: The scope name of Meridian's agent spans (run and session). Tradewind's is "tradewind".
AGENT_SPANS = "meridian.agents"
#: The attributes of a run span that each span below it gets too (Task 5 copies them).
RUN_ATTRIBUTES = ("meridian.run.id", "meridian.run.kind", "langfuse.session.id")

class RunSpan:
    def ended(self, state: str) -> None:
        """The state of the run; `failed` gives the span the error status, with no text."""

class Projects(Protocol):  # AuthoringService and DevelopmentDocuments have it
    async def document_view(self, document_id: UUID) -> DocumentView: ...

@asynccontextmanager
async def run_scope(
    documents: Projects, kind: RunKind, run_id: UUID, document_id: UUID, name: str,
    attributes: Mapping[str, str] = {},
) -> AsyncIterator[RunSpan]: ...
```

- [ ] **Step 1: Failing unit tests** with the in-memory exporter of the SDK, on a provider given to the test (never the global one):
  - the run span has no parent, also inside another span; then it has a link to that span and `meridian.request.trace_id`;
  - it has the run id, the kind, the document id and `langfuse.session.id` = the id of the root document when its type is `prd`; no `langfuse.session.id` when the root is another type; a failed read of the documents is logged and the run goes on; **with no SDK the documents are not read**;
  - after the block `current_run()` is what it was before; `run_step` gives the same run with the step;
  - an exception in the block: error status, only the type of the exception, no message and no event with a stack trace, and the exception goes on;
  - the session span lies under the run span, is current during `inner.turn` and not between turns, has verb, step, backend, model, outcome, turns, cost and the prompts as `design v3 9f3c0a1b2c3d`, and its trace id is in the row; a refused `open_session` gives the run span the error status and makes no session span; a marker in a turn's reason is in no span.
- [ ] **Step 2: Failing integration tests** (`test_run_traces.py`, real test database, fake engines of the existing test files). Rows by `agent_sessions(run_id)`:
  - a review of a document with its side sessions: each row has the id of that run and its own verb; then a chain of review, fix and next review: three runs, three traces, each row on its own run;
  - research with two subjects: steps `subject: <name>` and `join`;
  - development: a coding pass, the review loop with one fix round, and a PR review with parallel lenses. Kinds `development`, one run id, one trace for each pass. Steps: NULL for coding, `fix 1`, `review`, `re-review`, `lens: <name>`, `verify`, `decisions`, `brief`, `answer`;
  - two development runs at the same time, and two document runs: no row has the id of the other;
  - the pin proposal: `run_kind` and `run_id` NULL, no run span;
  - a run at its time cap: `stopped`, and every span has ended.
- [ ] **Step 3: Implement.** The places:
  - Documents: one wrapper in `DraftRunner` around each `run_*` that gets a `RunRow` and returns one (the nine assigned in `__init__`, `run_builder`, `run_executor`, and the work of the system review). Name: `run: <verb> <doc_type>`, for example `run: draft tdd`. The spec's example has `TDD-4`, but a document has no number; its id is an attribute. **Never the title or the prefix: a person writes them.** The state of the returned row goes to `RunSpan.ended`.
  - Development: `DevelopmentService._run` around its `try` body, not around `_fill_soon`. Name: `run: <state> <work order>`, attribute `meridian.work_order`; the document is the run's TDD. `ended` gets the state of the outcome where the pass has one.
  - The span of a session starts at the time before `inner.open_session` and is made after it. Use `trace.use_span(…, end_on_exit=False, record_exception=False, set_status_on_exception=False)` around `inner.turn` only.
  - LangFuse: read its document of OTEL attributes for the type of these spans and for the name of the trace.
- [ ] **Step 4: Run** the new tests, then all of `tests/integration`. PASS. **Commit** `feat: one trace for each run, with its sessions`

---

### Task 5: `Telemetry`: the two addresses

**Depends on:** Tradewind's telemetry in its main branch. Until the tag exists, pin the commit with `rev =` in `/pyproject.toml`; the tag replaces it before the PR.

**Files:**
- Create: `apps/meridian-cli/src/meridian/adapters/cli/telemetry.py`
- Modify: `/pyproject.toml` (the pin), `apps/meridian-cli/pyproject.toml`, `uv.lock`, `assistants/engine.py` (`EngineSettings.trace_text: bool = False`), `assistants/tradewind_engine.py` (`build_config`), `apps/meridian-cli/src/meridian/adapters/cli/serve.py`
- Test: new `apps/meridian-cli/tests/test_telemetry.py`

**Interfaces — consumes:** Task 4 `AGENT_SPANS`, `RUN_ATTRIBUTES`; `tradewind.TEXT_ATTRIBUTES`.

**Produces:**

```python
@dataclass(frozen=True)
class Address:
    name: Literal["system traces", "agent traces"]
    url: str
    headers: Mapping[str, str] = field(repr=False)
    text: bool
    agents_only: bool

@dataclass(frozen=True)
class TelemetrySettings:
    addresses: tuple[Address, ...]
    logs: bool

    @property
    def text(self) -> bool: ...  # some address gets text: Tradewind must put it on its spans

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TelemetrySettings": ...  # ValueError: a wrong setting

class Telemetry:
    @classmethod
    def start(cls, settings: TelemetrySettings) -> "Telemetry": ...
    def close(self, seconds: float = 2.0) -> None: ...
```

- [ ] **Step 1: Failing tests of the settings.** The variables are `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`, `MERIDIAN_OTEL_TEXT`, `OTEL_LOGS_EXPORTER`, `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `MERIDIAN_LANGFUSE_TEXT`. Cases: none; each alone; both; a slash at the end; a path in the OTEL address; a switch that is not `1`; one LangFuse key missing is a `ValueError` that names the variable and no value; the logs on with no OTEL address is a `ValueError`; `repr` shows no key.
- [ ] **Step 2: Failing tests of the export,** with a real local HTTP server that decodes OTLP (`opentelemetry-proto` comes with the exporter):
  - a run with a session, Tradewind's turn and tool, a database-like span under the tool, a span of scope `mcp`, and an exception on a system span. The OTEL address gets all but `mcp`; LangFuse gets run, session, turn, tool, and **each parent id in it is in it too**;
  - the four combinations of the two switches: the marker text is in an address only when its switch is on. The markers are in all of `TEXT_ATTRIBUTES`, in the exception's message and stack trace, and in the status description. The type of the exception is always there;
  - each span below the run span has the `RUN_ATTRIBUTES` of its parent;
  - the headers: each address gets its own and none of the other's;
  - one address that refuses or never answers: the other gets all its spans; `close` returns within 3 s; the log has one line for a failed batch and none for a retry; no line has a key;
  - the settings are wrong or the SDK raises: `start` logs one warning, and spans are not recorded;
  - no address: no thread is started, and `opentelemetry.sdk` is not imported (check in a new process).
- [ ] **Step 3: Implement.** What the tests do not decide:
  - One provider with `shutdown_on_exit=False`, the service name `meridian` unless `OTEL_SERVICE_NAME` is set, and for each address one batch processor with its own exporter. SDK and exporter are imported inside `start`.
  - A span that has ended is shared by the exporters: an address without text sends a **copy** without the text. Tradewind's RUNBOOK, "Telemetry", has a tested example.
  - The run attributes come from the parent span at the start of a span, not from `RunScope`.
  - `close` shuts down in a daemon thread and waits for it at most `seconds`.
  - `serve` makes the settings from `os.environ`, starts before `asyncio.run`, closes after it in a `finally`, and gives `_serve` a `make_engine` with `trace_text=settings.text`. One INFO line at the start: `Telemetry: system traces to https://… (text: no, logs: no); agent traces to https://… (text: no)`, or `Telemetry: off`; user name and password in an address are taken out.
- [ ] **Step 4: Failing test, then code:** the environment that a coding session and a check command get has none of the variables above (`ENV_ALLOW` does it today; the test keeps it so).
- [ ] **Step 5: Run; PASS. Commit** `feat: traces go to Grafana and LangFuse when their addresses are set`

---

### Task 6: One log format

**Files:**
- Create: `apps/meridian-cli/src/meridian/adapters/cli/logs.py`
- Modify: `apps/meridian-cli/src/meridian/adapters/cli/serve.py` (uvicorn gets `log_config=None`, so its lines go through the same handler), `telemetry.py` (the logs exporter)
- Test: new `apps/meridian-cli/tests/test_logs.py`, `test_telemetry.py`

**Interfaces — produces:** `def set_up_logs(env: Mapping[str, str]) -> None`; `class RunContext(logging.Filter)`, which puts `run_id` and `trace_id` on each record (None when there is none).

- [ ] **Step 1: Failing tests:**
  - text (default): `INFO:meridian.x:hello` outside a run, as today; in a run ` run=<id>` at the end, and ` trace=<id>` when there is a trace;
  - `MERIDIAN_LOG_FORMAT=json`: one JSON object for each line with `time` (UTC, ISO 8601), `level`, `logger`, `message`, `run_id`, `trace_id`, the `extra` fields of Tradewind's turn line, and `error` with the stack trace for `exc_info`; a message with a line break is still one line; an `extra` that JSON cannot hold is written with `str`; another value of the variable: one warning and the text format;
  - uvicorn's access and error lines have the same format, and each is written once;
  - `OTEL_LOGS_EXPORTER=otlp`: the local server gets the line with its run id and trace id; without the setting it gets no log request; a failed export makes no new export (the lines of `opentelemetry` do not go to the exporter); `close` stays within 3 s.
- [ ] **Step 2: Run; they fail. Step 3: Implement.** The SDK's own `LoggingHandler` is deprecated in some versions: use what the document of the installed version says. The run id comes from `current_run()`.
- [ ] **Step 4: PASS. Commit** `feat: each log line has its run and its trace`

---

### Task 7: The real process, the live test and the documents

**Files:**
- Test: new `apps/meridian-cli/tests/test_serve_process.py`, new `packages/meridian-core/tests/live/test_traces_live.py`
- Modify: `docs/RUNBOOK.md`, `docs/components/prompt-versions.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the versions (core 0.22.0, CLI 0.10.0) with `uv.lock`

- [ ] **Step 1: `serve` as a real process** on a `_test` database, three times: no address; an address that refuses; an address that accepts and never answers (both variables sets). Each time `GET /health` answers 200, a span waits in the queue, SIGTERM ends the process with exit 0 within 5 s, and the start line is as in Task 5.
- [ ] **Step 2: Live test** (not in CI, skipped without its own switch as the other live tests): one real first draft on Claude, with a local OTLP server as both addresses. The row has tokens, a cost above 0, the prompts and the trace id; the trace has run, session, turn and a tool span; no text with the switches off.
- [ ] **Step 3: Documents.** RUNBOOK: the settings table, the cloud set-up of Grafana and LangFuse, the own set-up with everything in one place, the warning that text and logs go to the servers of the address, the log format, and two SQL examples: the sessions of a run, and the sessions that used a prompt version. `prompt-versions.md`: the list of a session, "one row is one opening" (a resumed fix round lists only what that opening received; its earlier texts are in the rows with the same `session_id`). `ARCHITECTURE.md`: the three new components and the import rule.
- [ ] **Step 4:** the full gate `scripts/check.sh`, then commit `docs: session history, traces and logs`.

## After the tasks (the controller)

1. The final review of the whole branch, one fix wave, the gate.
2. The pin goes to the Tradewind tag, when the owner has allowed it.
3. By hand: one real run with no address, and one with the owner's Grafana Cloud and LangFuse accounts, looked at in both. The keys come through a secret card, never through the chat.
4. The PR. The owner merges.
