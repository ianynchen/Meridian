# Observability: session history, traces and logs (MERIDIAN-242)

**Changed since:** the sending by `2026-12-24-telemetry-setup-design.md`; metrics are added by
`2026-12-24-metrics-design.md`.

It covers two repositories: Tradewind (first) and Meridian. It builds on
`docs/components/prompt-versions.md`: each prompt file has a version and a hash, and a run on a
document records the files that it used.

## Intent

There are two concerns. One is the system: which call was slow, which one failed, from the portal to
the database. The other is the agent: the prompt, the tool calls, their results, the answer. The owner
wants both, and wants to go from one to the other: "I see a slow database call, I can relate it to
loading the FRD in the agent flow".

The larger goal is a system that improves its own prompts: agents change a prompt, rate
the versions and keep the better one. That is not built now, but this work must lead to it. A rating
needs history: which prompt versions each agent session used, and what came out.

Today a run on a document saves its prompt files and its token counts (`agent_run.usage`). A coding
run and a code review save neither; the coding run only writes its token counts to the log. There are
no traces.

## The owner's decisions (2026-12-23)

1. **Tradewind gets logging, OTEL and LangFuse too.**
2. **Both programs run correctly with no OTEL or LangFuse collector.**
3. **Each session names its prompts, each with its version.** The text (prompt, answer, tool input,
   tool result) is on a trace only when a setting is on. The setting is off by default.
4. **Prompts stay in code for now.**
5. **The history of each agent session is saved in Meridian's database, and is also on the trace.**
   An evaluator must not need LangFuse.
6. **Both kinds of spans are in one trace.** Grafana gets the full trace, LangFuse the agent part, with
   the same trace id.
7. **Where the data goes, and what goes there, are settings, not code.** Today: the cloud accounts,
   separate and with no text. Later: the owner's own setup, with everything in one place.

## Goals

1. One row for each agent session of each run, coding and code review included.
2. One trace for each run, with its agent spans and its system spans. For development, one trace for
   each pass (below).
3. A log line can be matched to its run and its trace.
4. A trace from the portal through the API to the database for each request.
5. No collector, a collector that refuses, and a collector that never answers: the run ends as it
   does today, and `meridian serve` stops without a long wait.

## Not in this work

- Rating a prompt, changing a prompt, and prompts in the database: MERIDIAN-241 and later.
- A page in the portal for the sessions. LangFuse shows them; the table is for the evaluator.
- Metrics are in `2026-12-24-metrics-design.md` (MERIDIAN-253). The first version left them out.

## Approaches

| | Trade-off |
|---|---|
| **One set of spans, two exporters** (chosen) | Each span is made once. A database span lies under the agent step that caused it. Each address is optional. |
| Two separate sets of traces, with links | A slow database call has only a run id, not the step that caused it. |
| Everything to Grafana only | One account, but not the prompt and conversation tools of LangFuse. |
| Everything to LangFuse only | Database and HTTP spans bury the agent data and use up the limit of the account. |

LangFuse accepts OTEL traces directly, so its library is not needed. The telemetry of each engine
(Claude, Codex, Cursor) has its own format and knows no Meridian run or prompt.

For the history: saved in the database (chosen); only on the trace (no collector, no history); or
later in MERIDIAN-241 (the coding and review sessions until then are lost).

## What a trace looks like

```
run: draft TDD-4          PRD-12                                          both
├─ load document: FRD-3                                4.1 s              Grafana
│  └─ SELECT                                           4.0 s              Grafana
└─ session                prompts: design v3 9f3c0a1b2c3d, …              both
   └─ turn                claude, <model>, 82k tokens, $0.40, end_turn    both
      ├─ tool: read_items                              0.9 s              both
      │  └─ SELECT                                     0.8 s              Grafana
      └─ tool: read_file                               0.2 s              both
```

The agent spans are run, session, turn and tool. The parent of each is an agent span, so the part that
LangFuse gets has no gap.

**A request is its own trace:** portal, API, database. A request that starts a run ends in
milliseconds and the run goes on for minutes, so the run starts a new trace with a link to the
request. The run also has the request's trace id as an attribute, and the request has the run id.

**The PRD is the LangFuse session**, a group of traces: each run is one trace of it, with the ids of
its own document and work order. One trace for a whole PRD would not work: it can take weeks, and OTEL
sends a span only when it ends. A run with no PRD above it, such as a system review, has no session.

An attempt of a run is a turn: the second attempt is the second turn of the session, or the first
turn of a new session. There is no separate span for it.

## Tradewind

**One new component, `application/telemetry.py`: `TurnTrace`.** It receives the events of a turn and
makes the spans. `TurnRunner` creates one for each turn, gives it each event, and ends it where it
finalizes the turn, so that each way to end (completed, failed, interrupted, abandoned) ends the
spans. The backends do not change. Each sends `tool_use` and `tool_result` items, and Codex also
sends `command_execution`, `file_change` and `web_search` for its own tools; each becomes a tool
span. The name of such a span is the kind, never the command, the path or the query.

- **Turn span:** backend, model, session id, status, end reason, token counts and cost, with the names
  of the OTEL conventions for generative AI. `langfuse.observation.type` is `generation`, because
  LangFuse shows tokens and cost only on that type.
- **Tool span:** the tool's name, and whether the result is an error. There is one span for each call.
  For a caller's tool, `ToolHost` makes it around the handler, so the time is real and the spans that
  the handler makes, such as a database call, lie under it. For an engine's own tool it comes from the
  items. A tool with no result when the
  turn ends is ended with the turn.
- **The text is a setting of Tradewind, off by default** (`TradewindConfig`). When it is on, the turn
  span has the prompt and the answer, and the tool span its input and its result.
- **The error text counts as text**, because it can quote a prompt or a path. Without the setting the
  span has only the end reason; a failed turn has none, so its span has `error`.
- `execute()` is a generator. A span is made with an explicit parent and is never the "current" span
  across a `yield`; else it can leak into the caller's context.
- An error in `TurnTrace` never breaks a turn: it is logged, as for the `on_event` tap.
- Codex and Cursor report an engine tool's call and its result together, so such a span has no real
  duration. That is accepted.

**Dependency:** `opentelemetry-api` becomes a direct one. It is installed today through `mcp`.
Tradewind never sets up an SDK, an exporter or a log handler; that is the application's work.

**Logs:** one INFO line at the end of each turn, through the standard `logging`, with the session id,
the turn id, status, end reason, duration, tokens and cost as `extra` fields.

Then a new minor version. The tag needs the owner's word.

## Meridian: the session history

**Migration `0054-agent-session`**, one table. A row is one opening of an agent session.

| Column | |
|---|---|
| `id` | The row. A coding session can be opened again for a fix round, so `session_id` is not unique. |
| `session_id` | The id that Tradewind and the engine have. |
| `run_kind`, `run_id` | `document` with an `agent_run`, `development` with a `dev_run`, or both NULL (a session outside a run, such as the pin proposals). No foreign key: two tables. |
| `verb`, `step` | The verb of the session, and its part of the run: `lens: <name>`, `verify`, `fix 2`, `work order: <id>`. `step` is NULL when the verb says it all. |
| `backend`, `model`, `effort` | Of the profile. |
| `prompts` | A list of `{title, version, hash}`. |
| `turns`, `outcome` | `answered`: the last turn gave an output. `failed`: it did not. `stopped`: the session was cancelled, for example by the time cap. |
| `reason` | Why the last turn failed, as `agent_run.reason` has it. It can hold error text, so it stays in the database: the trace has only the end reason. |
| `usage`, `cost_usd` | The sums of the turns. The cost is NULL when no turn has one. A turn that the engine refused reports no tokens, so they are missing here, as in `agent_run.usage` today. |
| `started_at`, `ended_at` | |
| `trace_id` | NULL when no trace was made. |

`outcome` says whether the agent answered, not whether the answer was good. The evaluator gets that
through `run_id`: the failed attempts of a run on a document, and the findings of a review that the
verifier or the owner rejected.

**`RecordedEngine`** implements `AgentEngine` around another `AgentEngine`. Each session of Meridian
opens through that protocol, so this is the one place that sees all of them. It makes the session
span, adds up the turns, and writes the row when the session closes. `EngineTurn` gets `cost_usd`.

- A row that cannot be written is logged; the run goes on.
- When the process is killed, the rows of its open sessions are lost. That is accepted.

**`RunScope`**, a context variable, holds the run (kind and id) and the step. It is set in one place
for each kind of run, where the run's row is known and its work starts, and it makes the run span.
The parts of a run set only their step.

**Development works in passes.** One `dev_run` goes through coding, the review loop, the PR review, a
PR fix and the brief, with waits for the owner and restarts between them. Each pass is one trace, with
the run's id.

**The prompts of a session.** The record of `prompts/__init__.py` stays the source.

- The loader also reads `version` from the front matter. A session's list has the title (the file
  name without `.md`), the version and the hash. `agent_run.usage["prompts"]` keeps its form,
  `{file: hash}`, so old and new rows read the same.
- **A list holds exactly the files whose text the session received**; a rating is wrong without that.
  So each place that opens a session starts a new list before it makes the prompts. A file that was
  read earlier for a part of the prompt, such as the brief, is handed over by name. Without this rule
  each lens would list the files of all lenses, and a re-review would list those of the coder.
- Each read goes to the session's list and to the record of the run, so `usage["prompts"]` stays as
  complete as it is today. Coding runs and code reviews get their lists in `agent_session` only.
- The hash decides which text was used. The version is a label for people, and a person can forget to
  change it.

The review criteria come from the declaration YAML, not from a prompt file, so a list does not name
them. That is a known gap of `prompt-versions.md`; MERIDIAN-241 decides it.

## Meridian: traces and logs

**`Telemetry`**, a component of `meridian-cli`, sets up the OTEL SDK at the start of `serve` and
closes it at the end (`telemetry.py`). Its parts are files beside it: `telemetry_settings.py`,
`trace_export.py`, `span_text.py`, `otlp.py` and `log_export.py`; `logs.py` has the log format. The
rest of Meridian uses only the OTEL API. It has two exporters, each on only
when its address is set. With neither there is no SDK, no thread and no network call.

| | System traces (Grafana) | Agent traces (LangFuse) |
|---|---|---|
| Settings | `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` | `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` |
| Gets | Every span | Agent spans only |
| Text (default: no) | `MERIDIAN_OTEL_TEXT=1` | `MERIDIAN_LANGFUSE_TEXT=1` |
| Logs (default: no) | `OTEL_LOGS_EXPORTER=otlp` | LangFuse takes no logs |

"Text" is the prompts, the answers, the tool inputs and results, and the messages and stack traces of
errors. Each address has its own switch; the exporter of an address removes the text when its switch
is off.

**Everything in one place**, for example an own Grafana with Tempo for traces and Loki for logs: set
the OTEL address, `MERIDIAN_OTEL_TEXT=1` and `OTEL_LOGS_EXPORTER=otlp`, and leave the LangFuse
settings empty.

- These are the standard names of the two products, in the environment, so no key is in
  `meridian.toml`. The address is any server that accepts OTLP over HTTP: Grafana Cloud, an own
  Grafana with Tempo, or an OTEL collector; LangFuse in the cloud or an own one. A change needs a new
  start of `serve`.
- **With a text switch or the logs on and the address in the cloud, prompts, documents and code go to
  its servers.** Today's log lines can hold check messages and web queries. The runbook says so next to
  the settings. `serve` writes one line at its start: which
  addresses are on, and whether text and logs go there. Never a key.
- **The spans of `mcp` are not sent.** We do not control what is in them.
- **A dead collector:** spans go out from a background thread with a bounded queue, and are dropped
  when it is full. Measured on 2026-12-23: 1,000 spans take less than 0.3 s with a collector that
  refuses and with one that never answers, but the SDK needs 7 s and 19 s to close. So `Telemetry`
  waits at most 2 s, then lets the process end. The exporter logs only its failed batches, not each
  retry. One dead collector does not hold back the other.

**System spans** come from the OTEL instrumentation packages, not from our code: FastAPI (requests),
psycopg (database calls, which include Binnacle's, as it uses the same pool) and httpx (GitHub, Plane).
A database span has the SQL text with its placeholders, never the values. Checked on 2026-12-23 with
the async pool: the database span lies under the tool span that was current.
Our own code adds one kind of system span: `load document`, with the type and the id.

An exception on a system span always keeps its type. Its message and stack trace are text, because they
can quote a document. Without the switch, the log line with the same trace id has them.

**The portal** makes a span for each page load and each API call, and sends `traceparent`, so the
request in the API is part of the same trace. The browser must not have the key, so it sends its spans
to the Meridian API, which passes them on to the Grafana address. The OTEL code of the portal loads
only when the API says that system traces are on. The polling of the portal makes many small traces;
they go to Grafana only.

**Logs.** `serve` sets one formatter for all lines. Each line has the run id, and the trace id when
there is a trace. `MERIDIAN_LOG_FORMAT=json` writes one JSON object for each line, with the `extra`
fields; the default stays text for a person at a terminal. No new package. The new
lines hold no text of a prompt, an answer or a document; today's lines stay as they are.

## What leads to prompts that improve themselves

| Needed | State after this work |
|---|---|
| Which text made a result | Done: title, version and hash for each session |
| Results over time, with no LangFuse | Done: `agent_session`, joined to the run |
| A score | MERIDIAN-241 |
| Prompt versions that agents write, and which one is active | Later: the files are the first version, the database holds the others. All files load through `_load`, so that is the one place to change. |

## Errors and edge cases

| Case | Behaviour |
|---|---|
| No address set | No SDK, and no OTEL code in the portal. Rows and logs as normal; `trace_id` is NULL. |
| One address refuses, never answers, or gives 401 | Runs as normal. The log says that a batch failed. The stop waits at most 2 s. |
| A setting of the exporter is wrong, so the SDK cannot start | `serve` starts without traces and logs one warning. |
| A session is cancelled at the time cap | Its row has `stopped`, with the turns that ended. Its spans end. |
| `open_session` raises | No row: no session was made. The run span has the error status, with no text. |

## Tests

Test first, in each task.

- **Tradewind:** the in-memory exporter of the OTEL SDK (a development dependency). For each way that a
  turn ends: the spans, their parents and their attributes. A marker text in the prompt, the answer,
  the tool input, the tool result and the error is in no span and in no log line; with the text setting on
  it is in the text attributes only. All tests also pass
  with no SDK set up.
- **Meridian:** one row for each session of a document run, a coding run and a review with parallel
  lenses. Exact prompt lists: for each lens, for a review with its rating session, and for a fix round
  followed by a re-review. `usage["prompts"]` has the same files as before. A failing store does not
  fail a run. The marker text
  reaches an exporter only with the switch of that address on: all four combinations of the two
  switches. Logs go out only with their setting on. LangFuse gets
  no span whose parent it does not get. A database call in a tool lies under the tool.
- **`serve` as a real process,** three times: no address, an address that refuses, an address that
  never answers. It answers requests and it stops within a few seconds.
- **Measured on 2026-12-23:** the cost that Claude reports is the running total of its session, also
  across processes. Tradewind stores it as the cost of one turn, so the sum of a session counts money
  twice. MERIDIAN-246 corrects it: `TurnResult.cost_usd` is the cost of one turn.
- **By hand, before each Meridian PR:** one real run with no address, and one against the owner's Grafana Cloud
  and LangFuse accounts, looked at in both.

## Order of the work

Three PRs, each useful alone, each to main:

1. **Tradewind:** the turn and tool spans, the text setting, the log line. Then the tag.
2. **Meridian, agents:** the table, the run and session spans, the two exporters, the log format.
3. **Meridian, system:** requests, database, outgoing calls, `load document`, the portal. It needs the
   exporters of 2.

## Documentation

`docs/RUNBOOK.md`: how to send traces to Grafana and LangFuse (cloud or own), what each one gets,
how to go from one to the other, and the log format. `docs/components/prompt-versions.md`: the session history. Tradewind's `ARCHITECTURE.md` and
`RUNBOOK.md`.

## Left to the builder

The names of span attributes beyond the OTEL conventions, the place of the new modules within the
import contracts, and the text of the log lines.
