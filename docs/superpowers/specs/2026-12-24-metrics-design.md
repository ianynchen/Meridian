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

Each one is a histogram. It gives three numbers at once: how many, how many with `error.type` (the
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
- Attributes of a turn: operation, provider, model, and `error.type` when it failed. Of a tool call: the
  tool's name, and `error.type` when it failed or was refused.
- `close` also sends the last metrics, in its own thread, within the same time.

## Meridian (in #196)

- `run_scope` records each run when it ends: operation `invoke_workflow`, the name of the step (`describe`,
  `review`, `coding`; no work order id), the kind of run and its end state.
- `error.type` is there only for a run that **failed**. A run that a person stopped, or that a restart of
  Meridian interrupted, is not an error; its state shows it.

**No id is ever an attribute of a metric.** Each different value makes a new series in Grafana, so run
and document ids stay on the traces. The baggage does not go on metrics.

## MERIDIAN-248 and MERIDIAN-252

- 248 turns on the httpx and psycopg packages as planned, and with them their metrics, in the stable names.
- 252 makes the dashboards from these metrics: requests, runs, agent turns and tools, database, outgoing
  calls. Each panel leads to the trace and the log lines. **No cost panel:** the subscription is fixed.

## Not in this work

| Left out | Effect |
|---|---|
| CPU and memory of the server | Grafana does not show if the machine is the cause. A standard package exists. |
| Measurements in the browser | The load time of a page as a person sees it is only on the traces of 248. |
| Alerts | Nobody gets a message when errors go up; a person must look. |

## Tests

- **Tradewind,** with a local OTLP server: one good and one failed turn give a count of 2, one with
  `error.type`; a tool call that works, one that fails and one that is refused; the example trace id is
  the turn's; `none` sends no metric; a dead address does not hold `close`; no text and no id in an attribute.
- **Meridian:** a run that succeeds, fails, is stopped; a request to the API arrives as a metric with its
  route; no id in an attribute.
- **By hand, in the owner's Grafana:** one graph for requests and one for runs, and the way from a point to
  its trace and to the log lines. This proves the example traces in Grafana Cloud.

## Order

1. Tradewind MERIDIAN-251: PR, merge.
2. Tradewind metrics (this design): PR, merge. Then one tag, v0.21.0, for both.
3. #196 uses the tag and adds the metrics of the runs. One run by hand for all of it, then the merge.
4. MERIDIAN-248, then MERIDIAN-252.
