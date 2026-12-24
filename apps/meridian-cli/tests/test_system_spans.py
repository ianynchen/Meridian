"""The queries of the database and the calls to GitHub and Plane are on the trace and are measured,
with the standard packages. Most tests run here, with the SDK's in-memory exporters; the ones about
the text of an error and about the start run `serve` as a process."""

import socket
import threading
from collections.abc import Iterator
from contextlib import AsyncExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import Histogram, MeterProvider
from opentelemetry.sdk.metrics.export import AggregationTemporality, InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_serve_process import (
    Address,
    langfuse_env,
    otlp_env,
    run_serve,
)
from test_serve_process import langfuse as _langfuse  # noqa: F401 - fixtures of the other module
from test_serve_process import otlp as _otlp  # noqa: F401

from meridian.adapters.cli.config import MeridianConfig
from meridian.adapters.cli.serve import prepare
from meridian.adapters.cli.system_spans import trace_client, trace_connection
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import AgentProfile

SPANS = InMemorySpanExporter()
READER = InMemoryMetricReader(preferred_temporality={Histogram: AggregationTemporality.DELTA})
PROVIDER = TracerProvider()
PROVIDER.add_span_processor(SimpleSpanProcessor(SPANS))


@pytest.fixture(autouse=True, scope="module")
def providers() -> None:
    """Set once, when this module starts: a provider is set only once in a process, and the other
    modules must meet none."""
    trace.set_tracer_provider(PROVIDER)
    metrics.set_meter_provider(MeterProvider(metric_readers=[READER]))


@pytest.fixture(autouse=True)
def clean() -> None:
    assert trace.get_tracer_provider() is PROVIDER, "another test set the tracer provider first"
    SPANS.clear()
    READER.get_metrics_data()  # a read starts the next one empty (delta)


def measured() -> dict[str, list[Any]]:
    """The points of each metric since the last read."""
    data = READER.get_metrics_data()
    points: dict[str, list[Any]] = {}
    for resource in data.resource_metrics if data else []:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                points.setdefault(metric.name, []).extend(metric.data.data_points)
    return points


class Local:
    """A server of this machine: it answers 200 and keeps the first line of each request."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        lines = self.lines

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                lines.append(self.requestline)
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_CONNECT(self) -> None:
                lines.append(self.requestline)
                self.send_error(502)

            def log_message(self, *_args: object) -> None: ...

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def local() -> Iterator[Local]:
    it = Local()
    threading.Thread(target=it.server.serve_forever, daemon=True).start()
    yield it
    it.server.shutdown()
    it.server.server_close()


@pytest.fixture
def store(test_dsn: str) -> Iterator[MeridianStore]:
    yield MeridianStore(test_dsn, configure=trace_connection)


def finished(name: str) -> list[ReadableSpan]:
    return [span for span in SPANS.get_finished_spans() if span.name == name]


async def test_a_query_lies_under_the_current_span(store: MeridianStore) -> None:
    value = f"MARKER-{uuid4()}"
    try:
        with trace.get_tracer("test").start_as_current_span("tool") as tool:
            await store.pool.open()
            async with store.pool.connection() as conn:
                await conn.execute("SELECT %s::text", (value,))
    finally:
        await store.aclose()
    [query] = [s for s in SPANS.get_finished_spans() if s.name != "tool"]
    assert query.parent is not None and query.parent.span_id == tool.get_span_context().span_id
    text = (query.attributes or {})["db.query.text"]
    assert "%s" in str(text) and value not in query.to_json()


async def test_binnacle_on_the_same_pool_is_traced(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config(test_dsn, tmp_path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            system=True,
        )
        SPANS.clear()
        with trace.get_tracer("test").start_as_current_span("tool"):
            assert deps.sweep is not None
            await deps.sweep.listing(uuid4())
            queries = [
                s for s in SPANS.get_finished_spans() if (s.attributes or {}).get("db.query.text")
            ]
    assert any(binnacle_schema in str(q.attributes) for q in queries)


def config(dsn: str, tmp_path: Path) -> MeridianConfig:
    return MeridianConfig(
        dsn=dsn,
        operator="human:tester",
        scratch_dir=tmp_path / "scratch",
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
    )


async def test_the_queries_of_a_poll_are_one_trace(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config(test_dsn, tmp_path),
            stack,
            schema_name=scratch_schema,
            binnacle_schema=binnacle_schema,
            system=True,
        )
        SPANS.clear()
        assert deps.development is not None
        await deps.development.poll_once()
        spans = SPANS.get_finished_spans()
    assert len(spans) > 1
    assert {s.context.trace_id for s in spans} == {spans[0].context.trace_id}
    [root] = [s for s in spans if s.parent is None]
    assert root.name == "development poll"


async def test_an_outgoing_call_names_only_its_host(local: Local) -> None:
    async with httpx.AsyncClient() as client:
        trace_client(client)
        await client.get(f"{local.url}/repos/MARKER?x=MARKER")
        [refused] = [await free_port()]
        with pytest.raises(httpx.ConnectError):
            await client.get(f"http://127.0.0.1:{refused}/repos/MARKER?x=MARKER")
    spans = SPANS.get_finished_spans()
    assert len(spans) == 2
    for span in spans:
        assert (span.attributes or {})["url.full"] == "http://127.0.0.1"
        assert "MARKER" not in span.to_json()


async def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return int(server.getsockname()[1])


async def test_an_instrumented_client_still_uses_the_proxy(
    local: Local, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", local.url)
    async with httpx.AsyncClient() as client:
        trace_client(client)
        with pytest.raises(httpx.ProxyError):
            await client.get("https://github.test/x")
    assert [line.split()[0] for line in local.lines] == ["CONNECT"]


async def test_the_database_and_the_calls_are_measured(store: MeridianStore, local: Local) -> None:
    try:
        await store.pool.open()
        async with store.pool.connection() as conn:
            await conn.execute("SELECT 1")
            with pytest.raises(Exception):  # noqa: B017 - any database error
                await conn.execute("SELECT %s::int", ("MARKER",))
    finally:
        await store.aclose()
    async with httpx.AsyncClient() as client:
        trace_client(client)
        await client.get(f"{local.url}/repos/MARKER")
    sent = measured()
    queries = sent["db.client.operation.duration"]
    assert {attributes_of(p).get("db.operation.name") for p in queries} >= {"SELECT"}
    assert any("error.type" in attributes_of(p) for p in queries)
    [call] = sent["http.client.request.duration"]
    assert attributes_of(call)["http.response.status_code"] == 200
    everything = str([attributes_of(p) for p in queries + [call]])
    assert "MARKER" not in everything and "repos" not in everything and "SELECT 1" not in everything


def attributes_of(point: Any) -> dict[str, Any]:
    return dict(point.attributes)


async def test_a_call_that_does_not_connect_is_counted() -> None:
    port = await free_port()
    async with httpx.AsyncClient() as client:
        trace_client(client)
        with pytest.raises(httpx.ConnectError):
            await client.get(f"http://127.0.0.1:{port}/x")
    [call] = measured()["http.client.request.duration"]
    assert attributes_of(call)["error.type"] == "ConnectError"
    assert call.count == 1


#: `serve` in a new process with another work: the database query that fails has a marker value.
FAILING_QUERY = """
import psycopg
from meridian.adapters.cli.system_spans import trace_connection
from meridian.adapters.store import MeridianStore

async def work(*_args, **_options):
    store = MeridianStore(sys.argv[1], configure=trace_connection)
    try:
        await store.pool.open()
        async with store.pool.connection() as conn:
            await conn.execute("SELECT %s::int", ("MARKER",))
    except psycopg.Error:
        pass
    await store.aclose()

serve_with(work)
"""
#: What `serve` hands to `_serve`, and which packages it loaded.
STARTED = """
async def work(*_args, system, **_options):
    print(system, "opentelemetry.instrumentation.psycopg" in sys.modules)

serve_with(work)
"""


@pytest.mark.parametrize("text", ["0", "1"])
def test_the_text_of_a_database_error_goes_out_only_with_the_switch(
    test_dsn: str, otlp: Address, tmp_path: Path, text: str
) -> None:
    env = otlp_env(otlp.url) | {"MERIDIAN_OTEL_TEXT": text}
    run_serve(FAILING_QUERY, tmp_path, env, test_dsn)
    sent = b"".join(body for path, body in otlp.bodies if path == "/v1/traces")
    assert b"psycopg" in sent
    assert (b"MARKER" in sent) is (text == "1")


def test_langfuse_alone_or_no_address_instruments_nothing(
    otlp: Address, langfuse: Address, tmp_path: Path
) -> None:
    assert run_serve(STARTED, tmp_path, {})[0] == "False False\n"
    assert run_serve(STARTED, tmp_path, langfuse_env(langfuse.url))[0] == "False False\n"
    assert run_serve(STARTED, tmp_path, otlp_env(otlp.url))[0] == "True False\n"
