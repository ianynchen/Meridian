# Metrics (MERIDIAN-253, change to the MERIDIAN-242 design)

It changes `2026-12-23-observability-design.md`, which left metrics out without asking the owner, and
`2026-12-24-telemetry-setup-design.md`.

## Why

Grafana is for reading latency, errors and successes, and then going to the trace and the log lines to
find the cause (owner, 2026-12-24). A search through traces and log lines gives samples; samples do not
represent the whole. Metrics count everything.

## What a person can read

| Question | Metric (standard name) | Made by |
|---|---|---|
| How many page requests, how slow, how many fail? | `http.server.request.duration`, for each route and status code | FastAPI, built in |
| How many runs end well or fail, and how long do they take? | `gen_ai.invoke_agent.duration`, operation `invoke_workflow` | Meridian |
| How many agent turns fail, for each model, and how long do they take? | `gen_ai.invoke_agent.duration`, operation `invoke_agent` | Tradewind |
| Which tool of the agents is slow or fails? | `gen_ai.execute_tool.duration`, for each tool | Tradewind |
| How slow is the database, and does it fail? | `db.client.operation.duration` | the psycopg package, MERIDIAN-248 |
| How slow are GitHub and Plane, and do they fail? | `http.client.request.duration` | the httpx package, MERIDIAN-248 |
| Is the machine at its limit? | `system.cpu.utilization`, `system.memory.usage`, `system.memory.utilization` | the system-metrics package |
| Does `serve` itself use too much processor or memory? | `process.cpu.utilization`, `process.memory.usage` | the system-metrics package |
| How long does a page take to load for the person? | `browser.web_vital` (an event, see below) | the web-vitals package, MERIDIAN-248 |

Each duration is a histogram. It gives three numbers at once: how many, how many with `error.type` (the
errors), and the latency (for example, 95 of 100 requests are faster than 0.4 s).

**From a number to its cause.** The OTEL SDK puts the id of an example trace on a histogram (an
exemplar). A click on it in Grafana opens the trace, and the trace id leads to the log lines.

## Approaches

| | Trade-off |
|---|---|
| **Standard OTEL metrics, sent by `setup_telemetry`** (chosen) | Counts everything, keeps history, works with each OTLP server. Two small measurements of ours, with the standard's names. |
| Grafana makes the metrics from the traces | No code. Off by default in Grafana Cloud; its direct queries cover 24 hours; wrong as soon as traces are sampled; another server needs the same set-up. |
| `opentelemetry-util-genai` makes the agent metrics | It has these two metrics. It is beta, would go into the base install of Tradewind, and cannot make our calls with no length (trial of 2026-12-24). |

## Tradewind

- `setup_telemetry` makes the standard `MeterProvider` with `PeriodicExportingMetricReader` and
  `OTLPMetricExporter`, and makes it the global one. FastAPI and the other packages then use it.
- **Setting:** metrics go to the OTLP address when it is set. `OTEL_METRICS_EXPORTER=none`, the standard
  variable, switches them off. LangFuse gets none.
- `TurnTrace` records the turn and each tool call where it ends their spans, with the same duration and
  with the span as context, so that the example trace is the right one. It uses `opentelemetry-api` only;
  with no SDK it does nothing.
- Attributes of a turn: operation, provider, model, `tradewind.end_reason` (seven values), and
  `error.type` when it failed. A turn that reached its time limit is not `failed`; its end reason
  `timeout` shows it. Of a tool call: the tool's name, and `error.type` when it failed or was refused.
- **Limit:** Codex reports its own tools (command, file change, web search) only when they end. They count,
  but their duration is 0, as on their spans.
- `close` also sends the last metrics, in its own thread, within the same time.

## Meridian (in #196)

- `run_scope` records each run when it ends: operation `invoke_workflow`, the name of the step (`describe`,
  `review`, `coding`; no work order id), the kind of run and its end state.
- `error.type` is there only for a run that **failed**, or whose code raised an exception. A run that a
  restart of Meridian cancels is not an error: it counts with no state, because the state `interrupted` is
  written later, at the next start. `stopped` is a coding agent that found a gap in the design.

**No id is ever an attribute of a metric.** Each different value makes a new series in Grafana, so run
and document ids stay on the traces. The baggage does not go on metrics.

## Processor and memory (in #196; added by the owner, 2026-12-24)

- `serve` turns on the standard package `opentelemetry-instrumentation-system-metrics` (beta, as the other
  OTEL packages of this kind) with the five metrics of the table. Its other metrics (disk, network,
  garbage collection) stay off: nobody asked for them, and each one is more series.
- **The agents are other processes.** Their load is in the numbers of the machine, not in those of `serve`.
  Example: `system.cpu.utilization` is 95% and `process.cpu.utilization` is 2%: the agents or their builds
  use the processor, not Meridian. Which agent it is, no metric shows.

## Load time of a page (in MERIDIAN-248; added by the owner, 2026-12-24)

- The portal uses the standard `WebVitalsInstrumentation` of `@opentelemetry/browser-instrumentation`,
  which uses Google's `web-vitals` library. For each page view it gives, among others: **LCP**, the time
  until the main content is visible (this is "the load time"), and **TTFB**, the time until the first
  byte arrives. LCP minus TTFB is thus the part of the browser and of the data calls.
- **The standard makes this an event, not a metric.** It arrives in Grafana as a log line with a number.
  Grafana draws the same graph from it: the 95% value for each page. The browser sends each page view, with
  no sampling, so the graph represents all of them.
- Each event has the page as a pattern (`/documents/[id]`), never with the id.
- It goes through the API of Meridian, as the traces of 248 do. The browser never gets the key.
- A click on a link in the portal does not load a new document. Chrome and Edge measure these too
  (`reportSoftNavs`); Safari and Firefox measure only the first page of a visit.
- The OTEL package is experimental: its names can change with a new version. The version is pinned.

| Other ways | Why not |
|---|---|
| A histogram in the browser (`sdk-metrics`) | OTEL's browser SDK leaves metrics out. Each open tab would be its own set of series, and we would write the measurement and its name ourselves. |
| The spans of 248 | They show one page view in detail. A graph over them has the limits of the table "Approaches". |
| Grafana Faro | It works, but only with Grafana. |

## MERIDIAN-248 and MERIDIAN-252

- 248 turns on the httpx and psycopg packages as planned, and with them their metrics, in the stable names.
- 252 makes the dashboards from these metrics: requests, runs, agent turns and tools, database, outgoing
  calls, processor and memory, page load. Each panel leads to the trace and the log lines. **No cost
  panel:** the subscription is fixed. The alerts are also in 252.

## Not in this work

| Left out | Effect |
|---|---|
| Processor and memory of each agent | Grafana shows that the machine is full, not which agent fills it. |
| Disk and network of the machine | A slow disk shows only as slow requests and runs. The same package can give it later. |

## Tests

- **Tradewind,** with a local OTLP server: one good and one failed turn give a count of 2, one with
  `error.type`; a tool call that works, one that fails and one that is refused; the example trace id is
  the turn's; `none` sends no metric; a dead address does not hold `close`; no text and no id in an attribute.
- **Meridian:** a run that succeeds, fails, is stopped; a request to the API arrives as a metric with its
  route; no id in an attribute.
- **`serve`:** the five numbers arrive at a local OTLP server; with no address the package is not on.
- **Portal (248):** a page view in a real browser gives an LCP event with the page's pattern and no id.
- **By hand, in the owner's Grafana:** one graph each for requests, runs and memory, and the way from a point to
  its trace and to the log lines. This proves the example traces in Grafana Cloud.

## Order

1. Tradewind MERIDIAN-251: merged, v0.21.0 (2026-12-24).
2. Tradewind metrics (this design): PR, merge, then a tag (v0.22.0) at the owner's word.
3. #196 uses `setup_telemetry` now, and gets the metrics of the runs, the processor and the memory with
   the second tag. One run by hand for all of it, then the merge.
4. MERIDIAN-248 with the page load, then MERIDIAN-252.
