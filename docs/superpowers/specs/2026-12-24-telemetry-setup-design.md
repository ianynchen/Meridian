# Telemetry setup moves to Tradewind (change to the MERIDIAN-242 design)

It changes `2026-12-23-observability-design.md`. What is not named here stays: the session history, the
prompt versions, the run and session spans, what each address gets, and the two text switches.

## Why

Most agent and tool calls happen in Tradewind, so the setup for them belongs there, once, for each
program that uses it. The first build put the sending in Meridian and wrote again what LangFuse's library
and two OTEL packages already do.

## The owner's decisions (2026-12-24)

1. **Standard libraries first.** We write no replacement for one.
2. **Tradewind gets one small setup function.** It uses LangFuse's library for LangFuse and the standard
   OTEL exporter for any other OTLP address.
3. **Tradewind depends on no other project of the fleet,** and has no specific knowledge of one: no
   import, no setting, no name of a context entry. It copies the entries of the context without knowing
   which ones are there.

## Approaches

| | Trade-off |
|---|---|
| **Setup function in Tradewind, called by the application** (chosen) | One place. The application still decides if and when, so a process has one OTEL setup. |
| Setup stays in each application | Meridian and Sextant each write the same code. |
| Tradewind sets up OTEL by itself at import | A library that takes over the process; it breaks an application with its own setup. |

## Tradewind

```python
telemetry = setup_telemetry(service_name="my-app", otel_text=False, langfuse_text=False)
config = TradewindConfig(trace_text=telemetry.text, ...)
...
telemetry.close(seconds=2)
```

It only connects these parts:

| Work | Done by |
|---|---|
| Traces to Grafana or any OTLP address | `OTLPSpanExporter`, `BatchSpanProcessor` |
| Traces to LangFuse: address, sign-in, filter, removal of text | `langfuse.Langfuse(tracer_provider=…, should_export_span=…, mask_otel_spans=…)` |
| The caller's context entries on each span | `BaggageSpanProcessor(ALLOW_ALL_BAGGAGE_KEYS)` |
| Log lines to the OTLP address | `LoggingHandler` of `opentelemetry-instrumentation-logging`, `OTLPLogExporter` |

- **Settings** are the standard variables: `OTEL_EXPORTER_OTLP_*`, `OTEL_LOGS_EXPORTER`, `LANGFUSE_BASE_URL`,
  `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`. The libraries read them. With no address the function
  loads no SDK, starts no thread, and gives an object that does nothing.
- **Keys:** it makes the OTLP exporters, removes `OTEL_EXPORTER_OTLP_*` from the environment, makes the
  LangFuse client, and removes `LANGFUSE_*`. Without this order the headers of the OTLP address also go
  to LangFuse (measured). An engine that starts later also cannot read the keys.
- **What LangFuse gets:** its library's default filter, which takes each span with a `gen_ai.*` attribute.
  One exception: the spans of the `mcp` library, a dependency of Tradewind, which would show each tool
  call twice.
- **Text:** LangFuse's `mask_otel_spans` removes `TEXT_ATTRIBUTES`. The OTEL SDK has no such option, so a
  small `SpanExporter` around the OTLP exporter does it, and also removes the messages and stack traces
  of errors. This moves from Meridian; it is the one part with no standard package.
- **Baggage stays inside the process:** the setup sets W3C Trace Context as the only propagator. Else
  each outgoing call sends the entries to the other company.
- **The stop:** `close` runs the shutdown of LangFuse and of the provider side by side and waits at most
  `seconds`. Measured with an address that refuses and with one that never answers: 2 s, and the process
  then ends.
- **An error in the setup** is one warning with the type of the error, and the program runs without
  telemetry.

**Packaging:** an optional extra, `tradewind[telemetry]`. The base install keeps only `opentelemetry-api`.
A call without the extra gives an error that names it. The setup is one module; the import contract
lets only that module import the SDK and `langfuse`.

**The rule is checked:** a contract forbids imports of `meridian`, `sextant`, `binnacle`, `portolan` and
`waypoint`. A test puts entries with made-up names in the baggage and finds them on the spans.

**First step, a trial of `opentelemetry-util-genai`** for making the turn and tool spans. It replaces our
span code only if all of today's tests of `TurnTrace` still pass, apart from changed standard names:
parents, tokens, cost, the text switch, and a database span under its tool. If not, the reason is
written down and the present code stays.

## Meridian

- `serve` calls `setup_telemetry` once and closes it at the end. `MERIDIAN_OTEL_TEXT` and
  `MERIDIAN_LANGFUSE_TEXT` stay and become the two arguments.
- `run_scope` puts its entries in the baggage: the run's id and kind, and `langfuse.session.id` with the id
  of the PRD. LangFuse documents that this name wins over `gen_ai.conversation.id`, which Tradewind sets.
  The entries hold ids only, no text.
- The run and session spans get `gen_ai.operation.name`, so that LangFuse's default filter takes them and
  its part of the trace has no gap.
- **These files go:** `telemetry.py`, `telemetry_settings.py`, `trace_export.py`, `span_text.py`, `otlp.py`,
  `log_export.py` (483 lines) and their tests. `logs.py`, the format of the lines, stays.

## What is different for a person

- A failed batch gives the SDK's own log lines, several for each failure, in place of our one line.
- A header in `OTEL_EXPORTER_OTLP_HEADERS` with a wrong format is written to the local log by the SDK,
  so perhaps with a key. The runbook says so. Our own reader, which hid it, goes.
- LangFuse's library runs three more threads, for uploads and scores.

## Tests

- **Tradewind,** with two local servers: each address gets its own spans and only its own headers; the four
  combinations of the text switches; made-up baggage names; no baggage in an outgoing header; no
  address: no SDK, no thread; an address that refuses and one that never answers: `close` within its time
  and the process ends; no key in the environment after the setup.
- **Meridian:** today's tests of runs, sessions and history stay. `serve` as a real process, three times, stays.
- **By hand, with the owner's accounts:** one real run, looked at in both. The runs of one PRD are one
  session in LangFuse. LangFuse's web page shows a Bearer sign-in and its library uses Basic; this run
  proves it.

## Order

1. **Tradewind:** the trial, the setup function. PR, then a new version; the tag needs the owner's word.
2. **Meridian #196,** changed on its branch: the new version, the baggage, the files that go. Then the run
   with the accounts, and the merge.
3. **MERIDIAN-248:** its plan is changed to this setup, then approved again.
