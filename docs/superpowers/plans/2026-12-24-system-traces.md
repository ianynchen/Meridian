# System traces, their metrics and the page load (MERIDIAN-248) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One trace shows a request from the portal through the API to the database, and the database, GitHub and Plane calls of a run lie under the step that made them. Grafana can graph the database, the outgoing calls and the load time of each page.

**Architecture:** The standard OpenTelemetry instrumentation makes every system span. Our code only turns it on, in one place for each process, and adds the one span that no package knows: `load document`. The portal sends standard OTLP to the Meridian API, which adds the key and passes it on.

**Tech Stack:** FastAPI's built-in telemetry; `opentelemetry-instrumentation-psycopg` and `opentelemetry-instrumentation-httpx` 0.67b2; in the portal `@opentelemetry/browser-sdk` 0.11 and `@opentelemetry/browser-instrumentation` 0.15 (both experimental, so pinned to the exact version) with `@opentelemetry/api` 1.10.

**Spec:** `docs/superpowers/specs/2026-12-23-observability-design.md`, sections "Meridian: traces and logs", "Errors and edge cases", "Tests"; `2026-12-24-telemetry-setup-design.md`; `2026-12-24-metrics-design.md`, section "Load time of a page".

**Starts** from main. Task 5 touches no file of #196, so it is built first, with a local stand-in for the API's `/telemetry`. Tasks 1 to 4 and 6 start when #196 is in main and main is merged into this branch.

## Global Constraints

- **Standard first.** A span, a batch, a retry, a header or a format that an OpenTelemetry package makes is never made by our code. If a package seems not to do something, look for its option or hook, then stop and report. Do not write a replacement.
- **The system address is `OTEL_EXPORTER_OTLP_ENDPOINT`.** With no system address: no instrumentation, no OTEL code in the portal, no relay; everything works as before. LangFuse alone does not turn system traces on.
- LangFuse gets no system span. Tradewind's setup does this already.
- **The names are the stable ones:** `serve` sets `OTEL_SEMCONV_STABILITY_OPT_IN` to `http,database` when it is not set, before the packages load. So `db.query.text`, `db.client.operation.duration`, `http.client.request.duration`.
- No id is on a metric or in the page name of a page-load event.
- Database spans have the SQL with its placeholders, never the values. The text of an error goes out only with `MERIDIAN_OTEL_TEXT=1`.
- An outgoing call's span has the host, not the path or the query.
- The browser never gets the key or the address of the collector.
- The instrumentation packages are imported only in `meridian-cli`, and only when the system address is set. Core uses `opentelemetry-api` only.
- Import contracts stay. Componentized design: one responsibility for each class and file.
- Test first. **Only databases whose name ends in `_test`.** Run no command that deletes. Read nothing under `~/.config`. No CI test uses a subscription or a real address.
- Read the official documents of the installed version, for the browser packages their README. Never mix them with the older `@opentelemetry/instrumentation-*` packages: each call would count twice.

## Review Focus

1. The collector is down while a page is open: the page works as before, and the log has one line for each failed batch, with no key (Task 4, 5).
2. `GET /telemetry` fails or the API restarts: the first API call of the page still goes out (Task 5).
3. A proxy in `HTTPS_PROXY`: GitHub and Plane calls still use it with instrumentation on (Task 1).
4. A run that starts in a request, and a run that starts inside another run: each request span has only its own run id (Task 2).
5. A very large or broken body to the relay: refused, not sent on (Task 4).
6. A person opens a page and goes on by links: each page view has its own pattern, not that of the first page (Task 5).

## Files

| File | Responsibility |
|---|---|
| `CLI/system_spans.py` (new) | Turns on the psycopg and httpx packages for our pool and our two clients |
| `CLI/portal_relay.py` (new) | Sends one OTLP batch of the portal to the system address |
| `CLI/serve.py` | Reads the address for the relay before `setup_telemetry` removes it; the wiring |
| `CORE/adapters/store/store.py` | `configure` for the pool |
| `CORE/application/authoring/reads.py` | The `load document` span |
| `CORE/application/assistants/run_scope.py`, `CORE/application/development/service.py` | Run ids on the request; the span of a poll |
| `API/app.py` | FastAPI's telemetry options, CORS |
| `API/telemetry.py` (new) | `GET /telemetry`, `POST /telemetry/v1/traces`, `POST /telemetry/v1/logs` |
| `WEB/src/lib/telemetry.ts` (new) | Asks the API if telemetry is on, once for each page load |
| `WEB/src/lib/telemetry-sdk.ts` (new) | Starts the standard browser SDK; loaded only when on |
| `WEB/src/lib/pagePattern.ts` (new) | `/documents/7f3a…` gives `/documents/[id]` |

`CORE` = `packages/meridian-core/src/meridian`, `CLI` = `apps/meridian-cli/src/meridian/adapters/cli`, `API` = `apps/meridian-api/src/meridian/adapters/api`, `WEB` = `apps/meridian-web`.

---

### Task 1: Database and outgoing calls

**Files:** create `CLI/system_spans.py`; modify `CORE/adapters/store/store.py`, `CLI/serve.py`, `apps/meridian-cli/pyproject.toml`, `CORE/application/development/service.py`; test `apps/meridian-cli/tests/test_system_spans.py`, `packages/meridian-core/tests/integration/test_development_gate.py`.

**Interfaces, produces:**

```python
# store.py
class MeridianStore:
    def __init__(self, dsn: str, schema_name: str = "meridian",
                 configure: Callable[[Conn], Awaitable[None]] | None = None) -> None: ...
# system_spans.py: this module imports the two packages
async def trace_connection(connection: psycopg.AsyncConnection[Any]) -> None: ...
def trace_client(client: httpx.AsyncClient) -> None: ...
# serve.py
async def prepare(..., system: bool = False) -> AppDeps: ...
```

- [ ] **Step 1: Failing tests**, with the SDK's `InMemorySpanExporter` and a local HTTP server:
  - `test_a_query_lies_under_the_current_span`: a store read inside a span `tool` gives a span whose parent is `tool` and whose `db.query.text` has `%s` and not the value.
  - `test_binnacle_on_the_same_pool_is_traced`.
  - `test_the_text_of_a_database_error_goes_out_only_with_the_switch`: a marker value in an invalid integer; a local server as the address, switch off and on.
  - `test_an_outgoing_call_names_only_its_host`: a call to `/repos/MARKER?x=MARKER` gives a span whose `url.full` is `http://127.0.0.1`; `MARKER` is nowhere in `span.to_json()`. The same for a call that fails to connect.
  - `test_an_instrumented_client_still_uses_the_proxy`: `HTTPS_PROXY` set to the local server; the server gets the `CONNECT`.
  - `test_langfuse_alone_or_no_address_instruments_nothing`: in a new process, as `test_with_no_address_there_is_no_sdk_and_no_thread`; `opentelemetry.instrumentation.psycopg` is not in `sys.modules`.
  - `test_the_database_and_the_calls_are_measured`: `db.client.operation.duration` with `db.operation.name` `SELECT`, and with `error.type` for a query that fails; `http.client.request.duration` with the status code; no path, no id and no SQL in the metric data.
  - `test_a_call_that_does_not_connect_is_counted`: exactly one measurement with `error.type` `ConnectError` (see "The gap in the httpx package").
  - `test_the_queries_of_a_poll_are_one_trace`: all spans of one `poll_once` have one root, `development poll`.
- [ ] **Step 2: Run them.** `uv run pytest -c apps/meridian-cli/pyproject.toml apps/meridian-cli/tests/test_system_spans.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `trace_connection` calls `PsycopgInstrumentor.instrument_connection`; the store gives `configure` to `AsyncConnectionPool`. `trace_client` calls `HTTPXClientInstrumentor.instrument_client(client, request_hook=...)`; the hook is `async` and replaces `url.full` with scheme and host. Both clients in `serve.py` (`_development`, `_tickets`) get it. `poll_once` runs in `start_as_current_span("development poll")`.
- [ ] **Step 4: Run them and the CLI and store tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: database and outgoing calls are on the trace`.

`traceparent` goes to GitHub and Plane: that is the standard behaviour, and it holds only random ids.

**The gap in the httpx package (the owner agreed to our lines, 2026-12-24).** Version 0.67b2 measures a call only when an answer arrives. A call that does not connect, or that reaches its time limit, is on the trace with its error, but it is not counted (seen in a trial, and in its source). A status such as 500 is counted. So a graph of the outgoing errors would miss an outage of GitHub. So `trace_client` also records these calls, about ten lines of ours, in the same standard histogram, with the same attributes. The test above demands exactly one measurement, so it fails when a later version of the package closes the gap, and then our lines go.

### Task 2: Requests

**Files:** modify `API/app.py`, `apps/meridian-api/pyproject.toml` (`fastapi>=0.162`), `CORE/application/assistants/run_scope.py`, `CORE/application/development/service.py`; test `apps/meridian-api/tests/test_request_traces.py` (new), `packages/meridian-core/tests/unit/test_run_scope.py`.

- [ ] **Step 1: Failing tests**
  - `test_a_request_continues_the_trace_of_the_portal`: a GET with `traceparent` gives exactly one API span, `GET /documents/{document_id}`, with that trace id and parent. No `fastapi.*` operation span.
  - `test_the_portal_may_send_traceparent`: a preflight with `Access-Control-Request-Headers: content-type,traceparent` gives 200 and makes no span.
  - `test_the_request_that_starts_a_run_has_its_id`: `meridian.run.id` on the request span; the run span is in another trace, with a link to the request.
  - `test_a_run_inside_a_run_does_not_change_the_outer_span`; `test_a_run_after_the_request_ended_logs_no_warning`.
  - `test_the_request_that_starts_a_wave_has_the_ids_of_its_runs`: `meridian.run.ids`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `FastAPI(telemetry={"operation_spans": False, "exclude": ...})`: exclude the method `OPTIONS` and each path under `/telemetry`. Add `traceparent` to `allow_headers`. In `run_scope`, before the `AgentSpan`: when `current_run()` is None and the current span records, set the id on it. In `DevelopmentService._start`, from the rows that `start_development` returns in state `waiting`.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: a request continues the trace of the portal and names its run`.

### Task 3: `load document`

**Files:** modify `CORE/application/authoring/reads.py`, `CORE/application/assistants/run_scope.py`; test `packages/meridian-core/tests/integration/test_run_traces.py`, `tests/unit/test_run_scope.py`.

- [ ] **Step 1: Failing tests**
  - `test_a_draft_shows_each_document_that_it_loads`: the draft of a TDD has `load document: tdd` and one `load document: <type>` for each parent, with `meridian.document.id`; the queries lie under them; no title or text is on them.
  - `test_the_place_of_a_run_loads_no_view`: at the start of a traced run `_place` uses one query for each document (`document`, not `document_view`).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** with `start_as_current_span("load document", attributes=...)` around the body of `document_view` and around each parent in the loop of `ancestors_of`; `update_name` when the type is known. The protocol `Projects` gets `document` in place of `document_view`.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: each loaded document is on the trace`.

### Task 4: The API passes on the portal's telemetry

**Files:** create `API/telemetry.py`, `CLI/portal_relay.py`; modify `API/app.py`, `API/documents.py` (`AppDeps`), `CLI/serve.py`, `WEB/openapi.json` and `api.d.ts` (generated); test `apps/meridian-api/tests/test_telemetry_api.py`, `apps/meridian-cli/tests/test_portal_relay.py`.

**Interfaces, produces:**

```python
# API/telemetry.py
type Signal = Literal["traces", "logs"]
class PortalTelemetry(Protocol):
    async def send(self, signal: Signal, batch: bytes) -> int:
        """The status of the collector; 502 when it cannot be reached."""
def telemetry_router(portal: PortalTelemetry | None) -> APIRouter: ...
class TelemetryOut(BaseModel): on: bool
# AppDeps
portal_telemetry: PortalTelemetry | None = None
# CLI/portal_relay.py
class PortalRelay:                      # implements PortalTelemetry
    def __init__(self, endpoint: str, headers: Mapping[str, str], client: httpx.AsyncClient) -> None: ...
```

- [ ] **Step 1: Failing tests**
  - `GET /telemetry` gives `{"on": true}` only with the system address; both `POST` paths give 404 without it.
  - A batch in OTLP/JSON, the format of the browser SDK, arrives at `<endpoint>/v1/traces` or `<endpoint>/v1/logs` byte for byte, with the headers of the system address, also when a header value is written with `%20`.
  - 415 for a content type other than `application/json` (this type forces a preflight, so CORS keeps other web pages out); 413 over 1 MiB, also without `content-length`; 400 when the body is no JSON object with the list `resourceSpans` or `resourceLogs`. The collector gets none of them.
  - A collector that refuses: 502, one warning, no key in the log. One that gives 401 or 429: the same status to the portal. A redirect: 502, and it is not followed. Each of these is one warning too. An address or a header value that httpx cannot use: 502 and one warning.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `serve` reads the endpoint and the headers before `setup_telemetry`, which removes them from the environment. The headers are read with `parse_env_headers` of `opentelemetry-api`. The relay has a client of its own, not instrumented, with a time limit of 3 s (the stop of `serve` waits for a batch in flight); it closes with the stack in `serve.py`.
- [ ] **Step 4: Generate** `openapi.json` and `api.d.ts` as the repository does it. Run the tests and `./scripts/check.sh web`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: the API passes the portal's telemetry on`.

### Task 5: The portal

**Files:** create `WEB/src/lib/telemetry.ts`, `WEB/src/lib/telemetry-sdk.ts`, `WEB/src/lib/pagePattern.ts`; modify `WEB/src/lib/generated/client.ts`, `WEB/package.json`, `pnpm-lock.yaml`; test `WEB/src/lib/telemetry.test.ts`, `WEB/src/lib/pagePattern.test.ts`.

Read `WEB/AGENTS.md` first. No visible part of a page changes.

**Interfaces, produces:** `telemetryReady(): Promise<void>` (one promise for each page load; never rejects; resolves at once outside a browser), `startTelemetry(apiUrl: string): void`, `pagePattern(path: string): string`.

- [ ] **Step 1: Failing tests**
  - Off, a failed `GET /telemetry`, and a failed load of the SDK: the call of `createApi()` still goes out; the SDK module is not imported in the first two.
  - On: the SDK starts before the first API call goes out, and only once for many calls.
  - `createApi(fetchImpl)` uses `fetchImpl` directly, as today.
  - `pagePattern`: `/documents/<uuid>` gives `/documents/[id]`; `/decisions/new` and `/projects/new` stay; `/projects/<id>/plans/work/<order>` gives `/projects/[id]/plans/work/[workOrder]`; an unknown path gives `other`. A test reads the folders of `src/app` and demands that each page has its pattern, so a new page cannot be forgotten.
- [ ] **Step 2: Run them.** `pnpm --filter meridian-web test`. Expected: FAIL.
- [ ] **Step 3: Implement.** `createApi` without `fetchImpl` uses a `fetch` that waits for `telemetryReady()` and then calls `globalThis.fetch`, because the package replaces that function. `startTelemetry` is only the call of `startBrowserSdk` with:
  - `serviceName` `meridian-web`, traces to `${apiUrl}/telemetry/v1/traces`, logs to `${apiUrl}/telemetry/v1/logs`;
  - `DocumentLoadInstrumentation`; `FetchInstrumentation` with `propagateTraceHeaderCorsUrls` for the API, `ignoreUrls` for `/telemetry`, and the page as the attribute `meridian.page`;
  - `WebVitalsInstrumentation` with `reportSoftNavs: true` and `sanitizeUrl` = the page pattern;
  - a `LogRecordProcessor`, the package's own hook, that puts `meridian.page` on each event: the pattern of `browser.web_vital.navigation_url` when it is there, else that of the page that was loaded.
- [ ] **Step 4: Run the tests, then look at it in a real browser** against a local collector: open a document, then go to another page by a link. Check: one trace has the portal's call, the request and its queries; a page load has its own trace; `lcp` arrives for each of the two pages with its own pattern and no id; with no address no OTEL file loads and the pages work as before. Put the list and the sizes of the loaded files in the report.
- [ ] **Step 5: Commit** `feat: the portal starts the trace and measures its pages`.

### Task 6: The whole path, documents, versions

**Files:** modify `apps/meridian-cli/tests/test_serve_process.py`, `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`, the versions of the changed packages.

- [ ] **Step 1: Extend the process test:** `serve` with no address, one that refuses, and one that never answers. It answers `GET /telemetry` and a document request, and stops within the present limit. With an address that answers, a request with `traceparent` has its query in the same trace.
- [ ] **Step 2: Documents.** The runbook says what each address now gets, how to go from a slow query to its run and back, and this limit: the relay does not use `OTEL_EXPORTER_OTLP_CERTIFICATE`, so an own collector with a private certificate gets nothing from the portal. It also gives the Grafana query for the 95% value of `lcp` for each page.
- [ ] **Step 3: Commit**, then the final branch review and the full gate `./scripts/check.sh`. Expected: exit 0.
- [ ] **Step 4: By hand, before the PR is ready** (spec, "Tests"): one real run with no address, and one against the owner's Grafana Cloud and LangFuse accounts. In Grafana: open a document in the portal and find its queries in one trace. Graphs: the database, the outgoing calls, and the load time of a page. In LangFuse: no system span.
