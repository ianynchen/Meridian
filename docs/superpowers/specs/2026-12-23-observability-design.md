# Observability: session history, traces and logs (MERIDIAN-242)

It covers two repositories: Tradewind (first) and Meridian. It builds on
`docs/components/prompt-versions.md`: each prompt file has a version and a hash, and a run on a
document records the files that it used.

## Intent

The owner wants to see what a run did, how long it took and what it cost, in OpenTelemetry (OTEL) and
in LangFuse. The larger goal is a system that improves its own prompts: agents change a prompt, rate
the versions and keep the better one. That is not built now, but this work must lead to it. A rating
needs history: which prompt versions each agent session used, and what came out.

Today a run on a document saves its prompt files and its token counts (`agent_run.usage`). A coding
run and a code review save neither; the coding run only writes its token counts to the log. There are
no traces.

## The owner's decisions (2026-12-23)

1. **Tradewind gets logging, OTEL and LangFuse too.**
2. **Both programs run correctly with no OTEL or LangFuse collector.**
3. **A trace names the prompts, each with its version, and holds no text:** no prompt, answer, tool
   input or tool result.
4. **Prompts stay in code for now.**
5. **The history of each agent session is saved in Meridian's database, and is also on the trace.**
   An evaluator must not need LangFuse.

## Goals

1. One row for each agent session of each run, coding and code review included.
2. One trace for each run: run, session, turn, tool. For development, one trace for each pass (below).
3. A log line can be matched to its run and its trace.
4. No collector, a collector that refuses, and a collector that never answers: the run ends as it
   does today, and `meridian serve` stops without a long wait.

## Not in this work

- Rating a prompt, changing a prompt, and prompts in the database: MERIDIAN-241 and later.
- A page in the portal for the sessions. LangFuse shows them; the table is for the evaluator.
- **Spans for HTTP requests of the API.** The ticket names the API. The portal polls, so these spans
  would bury the runs in LangFuse. A run has its own trace, whichever request started it.
- OTEL metrics, and logs sent through OTEL.

## Approaches

| | Trade-off |
|---|---|
| **OTEL API in both libraries, the OTEL SDK only in `meridian serve`** (chosen) | The API package does nothing when no SDK is set up. LangFuse accepts OTEL traces directly, so one exporter serves each collector. |
| The LangFuse library | It ties both projects to one product, and gives nothing that we need. |
| The telemetry of each engine (Claude, Codex, Cursor) | Each has its own format, and none knows a Meridian run or prompt. |

For the history: saved in the database (chosen); only on the trace (no collector, no history); or
later in MERIDIAN-241 (the coding and review sessions until then are lost).

## What a trace looks like

```
meridian.run      code review of WO-3                       6 min
├─ meridian.session   lens: spec    prompts: pr-lens-spec v1 adb6fd65a175, …
│  └─ tradewind.turn      claude, <model>    82k tokens   $0.40   end_turn
│     ├─ tradewind.tool       read_file      0.2 s
│     └─ tradewind.tool       run            41 s   error
└─ meridian.session   lens: security …
```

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
- **Tool span:** the tool's name, and whether the result is an error. A tool with no result when the
  turn ends is ended with the turn.
- **No text:** no `error` text either, because it can quote a prompt or a path. The span has the end
  reason; a failed turn has none, so its span has `error`.
- `execute()` is a generator. A span is made with an explicit parent and is never the "current" span
  across a `yield`; else it can leak into the caller's context.
- An error in `TurnTrace` never breaks a turn: it is logged, as for the `on_event` tap.
- Codex and Cursor report a call and its result together, so such a span has no real duration. That
  is accepted.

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
| `verb`, `step` | The verb of the session, and its part of the run: `lens:spec`, `verify`, `fix 2`. `step` is NULL when the verb says it all. |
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
PR fix and the brief, with waits for the owner and restarts between them. Each pass is one trace.
Each trace has the run's id, also as its LangFuse session, so LangFuse shows the passes together.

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
closes it at the end. The rest of Meridian uses only the OTEL API.

- **On only with an address:** when `OTEL_EXPORTER_OTLP_ENDPOINT` or
  `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is set. The exporter reads the standard OTEL variables itself,
  so there is no new table in `meridian.toml`, and no key in that file. LangFuse gives these lines to
  copy. Without an address there is no SDK, no thread and no network call.
- HTTP/protobuf only. LangFuse does not accept gRPC.
- **Only the spans of `meridian` and `tradewind` are sent.** The `mcp` package makes OTEL spans too,
  and we do not control what is in them.
- **A dead collector:** spans go out from a background thread with a bounded queue, and are dropped
  when it is full. Measured on 2026-12-23: 1,000 spans take less than 0.3 s with a collector that
  refuses and with one that never answers, but the SDK needs 7 s and 19 s to close. So `Telemetry`
  waits at most 2 s, then lets the process end. The exporter logs only its failed batches, not each
  retry.

**Logs.** `serve` sets one formatter for all lines. Each line has the run id, and the trace id when
there is a trace. `MERIDIAN_LOG_FORMAT=json` writes one JSON object for each line, with the `extra`
fields; the default stays text for a person at a terminal. No new package. The rule "no text" is for
traces, which can leave the machine. The log lines of today can hold check messages and web queries,
and they stay; the new lines hold none.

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
| No address set | No SDK. Rows and logs as normal; `trace_id` is NULL. |
| The address refuses, never answers, or gives 401 | Runs as normal. The log says that a batch failed. The stop waits at most 2 s. |
| A setting of the exporter is wrong, so the SDK cannot start | `serve` starts without traces and logs one warning. |
| A session is cancelled at the time cap | Its row has `stopped`, with the turns that ended. Its spans end. |
| `open_session` raises | No row: no session was made. The run span has the error status, with no text. |

## Tests

Test first, in each task.

- **Tradewind:** the in-memory exporter of the OTEL SDK (a development dependency). For each way that a
  turn ends: the spans, their parents and their attributes. A marker text in the prompt, the answer,
  the tool input, the tool result and the error is in no span and in no log line. All tests also pass
  with no SDK set up.
- **Meridian:** one row for each session of a document run, a coding run and a review with parallel
  lenses. Exact prompt lists: for each lens, for a review with its rating session, and for a fix round
  followed by a re-review. `usage["prompts"]` has the same files as before. A failing store does not
  fail a run. The marker text is in no span.
- **`serve` as a real process,** three times: no address, an address that refuses, an address that
  never answers. It answers requests and it stops within a few seconds.
- **The first step of the build:** two real turns in one Claude session, to see whether the engine's
  cost of the second turn includes the first. If it does, Tradewind reports the difference, because
  `TurnResult.cost_usd` is the cost of one turn.
- **By hand, before the PR:** one real run against a LangFuse on this machine, and one with none.

## Documentation

`docs/RUNBOOK.md`: how to send traces to LangFuse, what a trace holds and does not hold, and the log
format. `docs/components/prompt-versions.md`: the session history. Tradewind's `ARCHITECTURE.md` and
`RUNBOOK.md`.

## Left to the builder

The names of span attributes beyond the OTEL conventions, the place of the new modules within the
import contracts, and the text of the log lines.
