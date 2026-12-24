# Meridian Uses `setup_telemetry` Implementation Plan (MERIDIAN-247, change #196)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Meridian sends its traces and log lines with Tradewind's `setup_telemetry`, and its own sending code goes.

**Architecture:** `serve` calls `setup_telemetry` once and closes it at the end. A run puts its ids in the OTEL baggage, and Tradewind copies each entry to each span without knowing its name. Meridian keeps only what is about its own work: the run and session spans, the session history, and the format of the log lines.

**Tech Stack:** Python 3.13, `opentelemetry-api`, `tradewind[telemetry]` v0.21.0.

**Spec:** `docs/superpowers/specs/2026-12-24-telemetry-setup-design.md`, on top of `2026-12-23-observability-design.md`.

## Global Constraints

- Standard libraries first: no code of ours for what an OTEL or LangFuse package does.
- `meridian-core` and `meridian-api` import only `opentelemetry-api`.
- The baggage holds ids and the name of the run, no text of a person or of an agent.
- An error of the tracing code never breaks a run.
- With no address: no span, no baggage, no read of a document for telemetry.
- Only `_test` databases. No real address in a test.
- The only files that an implementer may take out are the eight that Task 2 names, with `git rm`.

## Review Focus

1. A run that ends, then the next run in the same task: the second has none of the entries of the first (Task 1).
2. Two runs at the same time: each span has the entries of its own run (Task 1).
3. A root document that is no PRD, or a failed read: the run goes on, with its id and with no session group (Task 1).
4. A wrong address in the environment: `serve` starts, with one warning and no value in the log (Task 2).
5. A log line in a run still has the run's id at the OTLP address (Task 2).

---

### Task 1: The run's entries travel in the baggage

It needs nothing of the new Tradewind version, so it can start before the tag.

**Files:** modify `packages/meridian-core/src/meridian/application/assistants/run_scope.py`, `recorded_engine.py`; tests `packages/meridian-core/tests/span_recorder.py`, `tests/unit/test_run_scope.py`, `tests/integration/test_run_traces.py`; `packages/meridian-core/pyproject.toml` or the root dev group for `opentelemetry-processor-baggage>=0.67b2,<1` (tests only).

**Interfaces:** `run_scope` and `RunSpan` keep their signatures. `RUN_ATTRIBUTES` stays until Task 2, which takes out its last reader.

- [ ] **Step 1: Failing tests.** `SpanRecorder` gets the standard `BaggageSpanProcessor(ALLOW_ALL_BAGGAGE_KEYS)` in place of a copy of our own processor.
  - `test_each_span_below_a_run_has_its_entries`: a span inside the block has `meridian.run.id`, `meridian.run.kind`, `langfuse.session.id` (the PRD) and `langfuse.trace.name` (the final name of the run, `run: describe tdd`).
  - `test_no_entry_stays_after_the_run`, also after an exception and a cancel; `test_parallel_runs_and_steps_do_not_mix` gets the entries too.
  - `test_with_no_sdk_the_run_works_and_reads_no_document` also asserts an empty baggage.
  - The run span has `gen_ai.operation.name` = `invoke_workflow`, the session span `invoke_agent`.
- [ ] **Step 2: Run them.** `uv run pytest tests/unit/test_run_scope.py -q` in `packages/meridian-core`. Expected: FAIL.
- [ ] **Step 3: Implement.** After `_place`, when the span records, attach a context with the entries (`opentelemetry.baggage.set_baggage`), and detach it at the end of the block. The run span itself gets its ids directly, as now: it starts before the entries are known.
- [ ] **Step 4: Run** the unit tests and `tests/integration/test_run_traces.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the ids of a run travel in the OTEL baggage`.

### Task 2: `serve` uses `setup_telemetry`

It starts when Tradewind v0.21.0 is tagged.

**Files:**
- Modify: the root `pyproject.toml` (tag `v0.21.0`), `apps/meridian-cli/pyproject.toml` (`tradewind[telemetry]` in place of the SDK and the exporter), `uv.lock`, `serve.py`, `tests/test_serve.py`, `tests/test_serve_process.py`, `packages/meridian-core/tests/live/test_traces_live.py`, `run_scope.py` (`RUN_ATTRIBUTES` goes), `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`.
- Take out: `telemetry.py`, `telemetry_settings.py`, `trace_export.py`, `span_text.py`, `otlp.py`, `log_export.py` of `apps/meridian-cli/src/meridian/adapters/cli/`, and `test_telemetry.py`, `test_telemetry_settings.py` of its tests.

**Interfaces, consumes:** `setup_telemetry(*, service_name, otel_text, langfuse_text) -> Telemetry`, `Telemetry.text`, `Telemetry.close(seconds=2.0)`, from `tradewind`.

- [ ] **Step 1: Failing tests,** with a local server in place of an address:
  - `test_serve_has_telemetry_from_its_start_to_its_end`: `trace_text` of the engine is `Telemetry.text`; `close` runs also after an error; only the value `1` switches `MERIDIAN_OTEL_TEXT` and `MERIDIAN_LANGFUSE_TEXT` on; the service name is `OTEL_SERVICE_NAME`, else `meridian`.
  - `test_serve_runs_with_a_wrong_telemetry_setting`: it starts, and the value is not in the log.
  - `test_the_engine_of_a_document_session_gets_no_telemetry_variable` stays.
  - `test_a_run_reaches_both_addresses`, in a new process, one run with a fake engine: run, session and a turn span arrive at both with their entries, and a log line of the run arrives at the OTLP address with its run id and trace id.
  - `test_a_request_error_goes_out_once` moves from `test_telemetry.py`: uvicorn's lines are Meridian's own concern.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** In `serve`: `set_up_logs`, then `setup_telemetry`, then the run, then `close`. Compare each test of the two files that go with Tradewind's tests, and list in the report where each behaviour is now tested, or why it is no longer ours.
- [ ] **Step 4: Documents.** The runbook: LangFuse's `LANGFUSE_PUBLIC_KEY` is the project ID, and a key with the permission "Application" is enough; the new start line; the SDK's own lines for a failed batch; a wrong header can put a key in the local log. The architecture: the row of `Telemetry` and the rule on the SDK.
- [ ] **Step 5: Run** both test suites, mypy and ruff. Expected: PASS.
- [ ] **Step 6: Commit** `refactor: Tradewind sends the telemetry of serve`.

### Task 3: The metrics of the runs, the processor and the memory

It starts when Tradewind v0.22.0 is tagged. Design: `docs/superpowers/specs/2026-12-24-metrics-design.md`, sections "Meridian" and "Processor and memory".

**Files:**
- Create: `packages/meridian-core/src/meridian/application/assistants/run_metrics.py`, `packages/meridian-core/tests/unit/test_run_metrics.py`
- Modify: `run_scope.py`, its two callers (`assistants/runner.py`, `development/service.py`), `serve.py`, `tests/test_serve.py`, `tests/test_serve_process.py`, the root `pyproject.toml` (tag `v0.22.0`), `apps/meridian-cli/pyproject.toml` (`opentelemetry-instrumentation-system-metrics>=0.67b2,<1`), `uv.lock`, `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`

**Interfaces, produces:**
- `run_ended(span: trace.Span, seconds: float, *, step: str, kind: RunKind, state: str | None, error_type: str | None) -> None` in `run_metrics.py`. It fills the standard histogram `gen_ai.invoke_agent.duration`, with the standard's buckets and the run span as context.
- `run_scope(...)` gets the parameter `step: str`: `run.verb` for a document run, `run.state` for a development run. No work order.

| Attribute | Value |
|---|---|
| `gen_ai.operation.name` | `invoke_workflow` |
| `gen_ai.agent.name` | the step, for example `describe`, `review`, `coding` |
| `meridian.run.kind` | `document` or `development` |
| `meridian.run.state` | the state that `RunSpan.ended` got; absent when the pass had no outcome of its own |
| `error.type` | the type of the exception that left the block, else `_OTHER` for the state `failed`; else absent |

- `serve` calls `SystemMetricsInstrumentor(config=…).instrument()` after `setup_telemetry`, only when metrics go out, with `system.cpu.utilization` (idle, user, system), `system.memory.usage` and `system.memory.utilization` (used, free), `process.cpu.utilization`, `process.memory.usage`.

- [ ] **Step 1: Failing tests:**
  - `test_a_run_counts_once_with_its_step_kind_and_state`: succeeded, failed, stopped, interrupted; only `failed` has `error.type`.
  - `test_a_run_that_raises_counts_as_an_error`: the exception's type name; a cancelled run counts without `error.type`.
  - `test_no_id_is_on_a_metric`: run id, document id and work order are not in the metric data.
  - `test_an_error_of_the_metrics_never_breaks_a_run`.
  - `test_serve_sends_its_metrics`, in a new process, with a local server as the OTLP address: `http.server.request.duration` with the route pattern, one `invoke_workflow`, and the five numbers of the machine and the process.
  - `test_serve_without_an_address_measures_nothing`: the package is not loaded.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Documents:** the table of metrics, and that the load of the agents is in `system.*`, not in `process.*`.
- [ ] **Step 5: Run** both test suites, mypy and ruff. Expected: PASS.
- [ ] **Step 6: Commit** `feat: metrics of the runs, the processor and the memory`.

The hand run also shows: a graph of requests, of runs and of memory, and from a point of a graph to its trace and its log lines.

### Then

1. The final review of the whole change, and the full gate.
2. **By hand, with the owner's two accounts,** two runs of one PRD, text off:

   | Look at | Expected |
   |---|---|
   | LangFuse, the `turn` | model, tokens, cost |
   | LangFuse, the table | each row has the trace name |
   | LangFuse, Sessions | the two runs are one session |
   | Grafana, the trace | run, session, turn, tools; the turn has the model and the tokens; no prompt text |
   | Grafana, the logs | the lines of the run, with its id |
3. #196 gets a new description and is ready. The owner merges.
