"""`meridian serve` as a real process: its telemetry reaches the two addresses, and a dead address
holds back neither a request nor the stop. The database is the test database, with schemas of its
own. A new process, because the tracer provider can be set only once in one."""

import gzip
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

#: The real command, with three changes: the schemas of the test, because `serve` has fixed names;
#: no drop of the scratch schemas, because those of other tests are at work; and one agent span,
#: because no agent runs. The request makes the span of the system address.
SERVE = """
import sys
from functools import partial
from opentelemetry import trace
from meridian.adapters.cli import main, serve
from meridian.adapters.store.scratch import ScratchSchemas
from meridian.application.assistants.agent_span import AGENT_SPANS

async def drop_left(self):
    return 0

ScratchSchemas.drop_left = drop_left
config, meridian, binnacle = sys.argv[1:]
real = partial(serve._serve, schema_name=meridian, binnacle_schema=binnacle)

async def with_a_span(*args, **options):
    agent = {"gen_ai.operation.name": "invoke_workflow"}
    trace.get_tracer(AGENT_SPANS).start_span("run", attributes=agent).end()
    await real(*args, **options)

serve._serve = with_a_span
sys.exit(main(["serve", "--config", config, "--port", "0"]))
"""
#: `serve` with another work in place of the server: `work`, which the test adds.
WORK = """
import json, logging, sys
from pathlib import Path
from types import SimpleNamespace
from meridian.adapters.cli import serve

def serve_with(work):
    serve._serve = work
    serve.serve(None, "127.0.0.1", 0)
"""
#: One run with one turn: all is real but the store and Tradewind's engine.
RUN = """
from uuid import UUID, uuid4
from tradewind.adapters.claude_backend import ClaudeBackend
from tradewind.domain.events import TurnCompleted, TurnStarted
from tradewind.domain.models import TurnResult
from meridian.application.assistants.engine import AgentProfile, EngineSettings
from meridian.application.assistants.prompts import session_prompts
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.run_scope import run_scope

run_id, prd, tdd = map(UUID, sys.argv[1:])
types = {prd: ("prd", None), tdd: ("tdd", prd)}

class Documents:
    async def document(self, document_id):
        doc_type, parent = types[document_id]
        return SimpleNamespace(id=document_id, doc_type=doc_type, parent_id=parent)

class Store:
    async def add_agent_session(self, row): ...

async def answer(self, ctx):
    yield TurnStarted(ctx.turn_id)
    yield TurnCompleted(TurnResult(
        turn_id=ctx.turn_id, status="completed", end_reason="end_turn", final_text="MARKER",
        usage={"input_tokens": 7, "output_tokens": 2}, cost_usd=0.25, structured_output={"a": 1},
    ))

ClaudeBackend.run = answer

async def work(*_args, make_engine, **_options):
    settings = EngineSettings(Path("scratch"), {"default": AgentProfile("claude", "m")})
    engine = RecordedEngine(make_engine(settings), settings, Store(), 56)
    async with run_scope(Documents(), "document", run_id, tdd, "run: draft", step="draft") as run:
        logging.getLogger("meridian.x").info("in the run")
        with session_prompts():
            session = await engine.open_session(
                session_id=str(uuid4()), system_prompt="MARKER", output_schema={"type": "object"}
            )
            assert (await session.turn("MARKER")).ok
            await session.close()
        run.ended("succeeded")
    logging.getLogger("meridian.x").info("after the run")
    await engine.aclose()

serve_with(work)
"""
#: One run and one request with an id in its path, to the server as `serve` makes it.
MEASURED = """
import asyncio
from uuid import UUID, uuid4
import httpx
from fastapi import FastAPI
from meridian.application.assistants.run_scope import run_scope

run_id, document_id = map(UUID, sys.argv[1:])
app = FastAPI()

@app.get("/documents/{document_id}")
async def page(document_id: UUID): ...

class Documents:
    async def document(self, document_id):
        return SimpleNamespace(id=document_id, doc_type="prd", parent_id=None)

async def work(*_args, **_options):
    async with run_scope(
        Documents(), "document", run_id, document_id, "run: draft", step="draft"
    ) as run:
        run.ended("succeeded")
    server = serve._uvicorn_server(app, "127.0.0.1", 0)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient() as client:
        await client.get(f"http://127.0.0.1:{port}/documents/{document_id}")
    server.should_exit = True
    await serving

serve_with(work)
"""
#: The API's own app: one request that carries the trace of a caller, and one preflight.
CONTINUED = """
import asyncio
import httpx
from meridian.adapters.api import make_app

async def work(*_args, **_options):
    server = serve._uvicorn_server(make_app(), "127.0.0.1", 0)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient() as client:
        await client.get(f"http://127.0.0.1:{port}/health", headers={"traceparent": sys.argv[1]})
        await client.options(f"http://127.0.0.1:{port}/health")
    server.should_exit = True
    await serving

serve_with(work)
"""
#: One request of an `httpx` client in a run and one after it; the setup can load LangFuse.
OUTGOING = """
import httpx
from uuid import UUID, uuid4
from meridian.application.assistants.run_scope import run_scope

async def work(*_args, **_options):
    answers = httpx.MockTransport(lambda _request: httpx.Response(200))
    async with httpx.AsyncClient(transport=answers) as client:
        async with run_scope(
            SimpleNamespace(), "document", UUID(sys.argv[1]), uuid4(), "run: draft", step="draft"
        ):
            await client.get("http://in.test/run")
        await client.get("http://after.test/run")

serve_with(work)
"""
#: The package that measures the machine fails.
BROKEN_MEASUREMENT = """
from opentelemetry.instrumentation.system_metrics import SystemMetricsInstrumentor

def broken(*_args, **_options):
    raise LookupError("MARKER")

SystemMetricsInstrumentor.instrument = broken

async def work(*_args, **_options):
    print("served")

serve_with(work)
"""
#: Is the package that measures the machine loaded while `serve` works?
LOADED = """
async def work(*_args, **_options):
    print("opentelemetry.instrumentation.system_metrics" in sys.modules)

serve_with(work)
"""
#: One request that raises, to the server as `serve` makes it.
BROKEN_REQUEST = """
import asyncio
import httpx
from fastapi import FastAPI

app = FastAPI()

@app.get("/broken")
async def broken():
    raise LookupError("why")

async def work(*_args, **_options):
    server = serve._uvicorn_server(app, "127.0.0.1", 0)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient() as client:
        await client.get(f"http://127.0.0.1:{port}/broken")
    server.should_exit = True
    await serving

serve_with(work)
"""


class Address:
    """A server that keeps what it gets."""

    def __init__(self) -> None:
        self.bodies: list[tuple[str, bytes]] = []
        self.authorizations: list[tuple[str, str | None]] = []  # of each body, with its path
        bodies, authorizations = self.bodies, self.authorizations

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.headers["Content-Encoding"] == "gzip":
                    body = gzip.decompress(body)
                bodies.append((self.path, body))
                authorizations.append((self.path, self.headers["Authorization"]))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_args: object) -> None: ...

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def spans(self) -> dict[str, Any]:
        return {
            span.name: span
            for path, body in self.bodies
            if path.endswith("/traces")
            for resource in ExportTraceServiceRequest.FromString(body).resource_spans
            for scope in resource.scope_spans
            for span in scope.spans
        }

    def metrics(self) -> dict[str, Any]:
        return {
            metric.name: metric
            for path, body in self.bodies
            if path == "/v1/metrics"
            for resource in ExportMetricsServiceRequest.FromString(body).resource_metrics
            for scope in resource.scope_metrics
            for metric in scope.metrics
        }

    def lines(self) -> list[tuple[str, Any]]:
        """Each log line, with the name of its logger."""
        return [
            (scope.scope.name, line)
            for path, body in self.bodies
            if path == "/v1/logs"
            for resource in ExportLogsServiceRequest.FromString(body).resource_logs
            for scope in resource.scope_logs
            for line in scope.log_records
        ]


def address() -> Iterator[Address]:
    it = Address()
    threading.Thread(target=it.server.serve_forever, daemon=True).start()
    yield it
    it.server.shutdown()
    it.server.server_close()


otlp = pytest.fixture(address, name="otlp")
langfuse = pytest.fixture(address, name="langfuse")


def attributes(sent: Any) -> dict[str, str]:
    return {a.key: a.value.string_value for a in sent.attributes}


def run_serve(code: str, tmp_path: Path, env: dict[str, str], *args: str) -> tuple[str, str]:
    """What the code printed, and its log lines."""
    clean = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}  # not the settings of the machine
    done = subprocess.run(
        [sys.executable, "-c", WORK + code, *args],
        check=False, capture_output=True, text=True, timeout=60, cwd=tmp_path, env=clean | env,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return done.stdout, done.stderr


def otlp_env(url: str) -> dict[str, str]:
    return {"OTEL_EXPORTER_OTLP_ENDPOINT": url, "OTEL_LOGS_EXPORTER": "otlp"}


def langfuse_env(url: str) -> dict[str, str]:
    return {
        "LANGFUSE_BASE_URL": url,
        "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
        "LANGFUSE_SECRET_KEY": "sk-lf-s3cret",
    }


def test_a_run_reaches_both_addresses(otlp: Address, langfuse: Address, tmp_path: Path) -> None:
    run_id, prd, tdd = str(uuid4()), str(uuid4()), str(uuid4())
    env = otlp_env(otlp.url) | langfuse_env(langfuse.url)
    run_serve(RUN, tmp_path, env, run_id, prd, tdd)
    entries = {
        "meridian.run.id": run_id,
        "meridian.run.kind": "document",
        "langfuse.session.id": prd,
        "langfuse.trace.name": "run: draft tdd",
    }
    for at in (otlp, langfuse):
        spans = at.spans()
        assert set(spans) == {"run: draft tdd", "session", "turn"}
        run, session, turn = (spans[name] for name in ("run: draft tdd", "session", "turn"))
        assert run.parent_span_id == b""
        assert (session.parent_span_id, turn.parent_span_id) == (run.span_id, session.span_id)
        assert {run.trace_id, session.trace_id, turn.trace_id} == {run.trace_id}
        for span in spans.values():
            assert entries.items() <= attributes(span).items()
        assert not any(b"MARKER" in body for _, body in at.bodies)
    turn = attributes(langfuse.spans()["turn"])
    assert json.loads(turn["langfuse.observation.cost_details"])["total"] == 0.25
    assert "gen_ai.operation.name" not in turn  # with it LangFuse ignores the cost

    lines = {line.body.string_value: line for name, line in otlp.lines() if name == "meridian.x"}
    inside, after = lines["in the run"], lines["after the run"]
    assert attributes(inside)["run_id"] == run_id
    assert inside.trace_id == otlp.spans()["run: draft tdd"].trace_id
    assert (attributes(after)["run_id"], after.trace_id) == ("", b"")
    assert {path for path, _ in langfuse.bodies} == {"/api/public/otel/v1/traces"}


def test_serve_sends_its_metrics(otlp: Address, tmp_path: Path) -> None:
    run_id, document_id = str(uuid4()), str(uuid4())
    run_serve(MEASURED, tmp_path, otlp_env(otlp.url), run_id, document_id)
    sent = otlp.metrics()
    [request] = sent["http.server.request.duration"].histogram.data_points
    assert request.count == 1
    assert attributes(request)["http.route"] == "/documents/{document_id}"
    [run] = sent["gen_ai.invoke_agent.duration"].histogram.data_points
    assert run.count == 1
    assert attributes(run) == {
        "gen_ai.operation.name": "invoke_workflow",
        "gen_ai.agent.name": "draft",
        "meridian.run.kind": "document",
        "meridian.run.state": "succeeded",
    }
    [example] = run.exemplars
    assert example.trace_id == otlp.spans()["run: draft prd"].trace_id

    prompts = [attributes(p) for p in sent["meridian.prompt.info"].gauge.data_points]
    assert {"review-find", "ste"} < {p["gen_ai.prompt.name"] for p in prompts}

    load = {name: m for name, m in sent.items() if name.startswith(("system.", "process."))}
    parts = {
        name: {attributes(p).get("state") for p in m.gauge.data_points or m.sum.data_points}
        for name, m in load.items()
    }
    assert parts == {
        "system.cpu.utilization": {"idle", "user", "system"},
        "system.memory.usage": {"used", "free"},
        "system.memory.utilization": {"used", "free"},
        "process.cpu.utilization": {None},
        "process.memory.usage": {None},
    }
    bodies = b"".join(body for path, body in otlp.bodies if path == "/v1/metrics")
    assert run_id.encode() not in bodies and document_id.encode() not in bodies


def test_a_request_continues_the_trace_of_its_caller(otlp: Address, tmp_path: Path) -> None:
    caller, parent = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
    run_serve(CONTINUED, tmp_path, otlp_env(otlp.url), f"00-{caller}-{parent}-01")
    [request] = [s for name, s in otlp.spans().items() if name.startswith(("GET", "OPTIONS"))]
    assert (request.trace_id.hex(), request.parent_span_id.hex()) == (caller, parent)
    assert set(otlp.spans()) == {"GET /health"}  # no operation span, no span of the preflight
    [duration] = otlp.metrics()["http.server.request.duration"].histogram.data_points
    assert duration.count == 1  # the preflight is not counted


def test_serve_without_an_address_measures_nothing(otlp: Address, tmp_path: Path) -> None:
    """Also with an address, when the standard variable switches the metrics off."""
    with_address = otlp_env(otlp.url)
    assert run_serve(LOADED, tmp_path, {})[0] == "False\n"
    off = with_address | {"OTEL_METRICS_EXPORTER": "none"}
    assert run_serve(LOADED, tmp_path, off)[0] == "False\n"
    run_serve(MEASURED, tmp_path, off, str(uuid4()), str(uuid4()))
    assert otlp.spans()
    assert otlp.metrics() == {}
    assert run_serve(LOADED, tmp_path, with_address)[0] == "True\n"


def test_an_error_of_the_measurement_never_stops_serve(otlp: Address, tmp_path: Path) -> None:
    printed, log = run_serve(BROKEN_MEASUREMENT, tmp_path, otlp_env(otlp.url))
    assert printed == "served\n"
    [warning] = [line for line in log.splitlines() if line.startswith("WARNING:")]
    assert "LookupError" in warning
    assert "MARKER" not in log and "Traceback" not in log


@pytest.mark.parametrize("with_otlp", [False, True])
def test_a_request_of_httpx_has_one_line_also_with_langfuse(
    otlp: Address, langfuse: Address, tmp_path: Path, with_otlp: bool
) -> None:
    run_id = str(uuid4())
    env = langfuse_env(langfuse.url) | (otlp_env(otlp.url) if with_otlp else {})
    _, log = run_serve(OUTGOING, tmp_path, env, run_id)
    inside, after = [line for line in log.splitlines() if "HTTP Request:" in line]
    assert inside.startswith("INFO:httpx:HTTP Request: GET http://in.test/run")
    assert f" run={run_id} trace=" in inside
    assert after.startswith("INFO:httpx:HTTP Request: GET http://after.test/run")
    assert "run=" not in after
    sent = [attributes(line)["run_id"] for name, line in otlp.lines() if name == "httpx"]
    assert sent == ([run_id, ""] if with_otlp else [])


@pytest.mark.parametrize(
    ("switches", "said"),
    [
        ({}, []),
        ({"MERIDIAN_OTEL_TEXT": "0", "MERIDIAN_LANGFUSE_TEXT": ""}, []),
        ({"MERIDIAN_LANGFUSE_TEXT": "1"}, ["INFO text goes out: MERIDIAN_LANGFUSE_TEXT"]),
        (
            {"MERIDIAN_OTEL_TEXT": "1", "MERIDIAN_LANGFUSE_TEXT": "1"},
            ["INFO text goes out: MERIDIAN_OTEL_TEXT, MERIDIAN_LANGFUSE_TEXT"],
        ),
        (
            {"MERIDIAN_OTEL_TEXT": "s3cret", "MERIDIAN_LANGFUSE_TEXT": "1"},
            [
                "WARNING MERIDIAN_OTEL_TEXT is not 1; only 1 switches it on",
                "INFO text goes out: MERIDIAN_LANGFUSE_TEXT",
            ],
        ),
    ],
)
def test_serve_says_which_text_goes_out(
    otlp: Address, langfuse: Address, tmp_path: Path, switches: dict[str, str], said: list[str]
) -> None:
    env = otlp_env(otlp.url) | langfuse_env(langfuse.url) | switches
    _, log = run_serve(LOADED, tmp_path, env)
    lines = re.findall(r"^(INFO|WARNING):meridian\.\S*?:(.*)$", log, re.MULTILINE)
    assert [f"{level} {message}" for level, message in lines] == said
    assert "s3cret" not in log


def test_a_text_switch_with_no_address_says_nothing(tmp_path: Path) -> None:
    _, log = run_serve(LOADED, tmp_path, {"MERIDIAN_OTEL_TEXT": "1"})
    assert log == ""


def test_a_request_error_goes_out_once(otlp: Address, tmp_path: Path) -> None:
    run_serve(BROKEN_REQUEST, tmp_path, otlp_env(otlp.url))
    lines = otlp.lines()
    [(name, error)] = [(name, line) for name, line in lines if line.severity_text == "ERROR"]
    assert name == "uvicorn.error"
    assert attributes(error)["exception.type"] == "LookupError"
    assert [name for name, _ in lines].count("uvicorn.access") == 1


@pytest.fixture
def refusing() -> str:
    """An address where nothing listens: its port was free a moment ago."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        return f"http://127.0.0.1:{server.getsockname()[1]}"


@pytest.fixture
def silent() -> Iterator[str]:
    """An address that accepts and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"


def write_config(tmp_path: Path, test_dsn: str) -> tuple[Path, Path]:
    """The config of `serve` on the test database, and the file for its log."""
    config = tmp_path / "meridian.toml"
    config.write_text(
        f'dsn = "{test_dsn}"\noperator = "human:tester"\nscratch_dir = "{tmp_path / "scratch"}"\n'
        '[agents.profiles.default]\nbackend = "claude"\nmodel = "m"\n'
        '[agents.verbs]\ndefault = "default"\n'
    )
    return config, tmp_path / "serve.log"


def wait_for_url(process: subprocess.Popen[bytes], log: Path) -> str:
    deadline = time.monotonic() + 60
    while process.poll() is None and time.monotonic() < deadline:
        if found := re.search(r"Uvicorn running on (http://\S+)", log.read_text()):
            return found[1]
        time.sleep(0.05)
    pytest.fail(f"serve did not start:\n{log.read_text()}")


def post_and_do_not_wait(url: str) -> socket.socket:
    """A batch of the portal, sent to `serve`; the answer is not read."""
    host, port = url.removeprefix("http://").split(":")
    portal = socket.create_connection((host, int(port)), timeout=5)
    batch = b'{"resourceSpans": []}'
    portal.sendall(
        b"POST /telemetry/v1/traces HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(batch), batch)
    )
    return portal


@pytest.mark.parametrize("address", ["none", "refuses", "never answers"])
def test_serve_answers_and_stops_with_no_address_and_with_a_dead_one(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    refusing: str,
    silent: str,
    address: str,
) -> None:
    config, log = write_config(tmp_path, test_dsn)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}  # not the settings of the machine
    url = {"none": "", "refuses": refusing, "never answers": silent}[address]
    if url:
        env |= otlp_env(url) | langfuse_env(url)
        env["OTEL_BSP_SCHEDULE_DELAY"] = "600000"  # ms: each span waits until the stop
    if address == "refuses":  # no time for a second try. LangFuse has its own 5 s
        env["OTEL_EXPORTER_OTLP_TIMEOUT"] = "0.5"
    command = [sys.executable, "-c", SERVE, str(config), scratch_schema, binnacle_schema]
    with log.open("wb") as out:
        process = subprocess.Popen(command, env=env, cwd=tmp_path, stdout=out, stderr=out)
    try:
        url_of_serve = wait_for_url(process, log)
        assert httpx.get(url_of_serve + "/health").status_code == 200
        assert httpx.get(url_of_serve + "/telemetry").json() == {"on": bool(url)}
        # a document request: it queries the database, and no dead address holds it back
        assert httpx.get(f"{url_of_serve}/documents/{uuid4()}", timeout=10).status_code == 404
        if address == "never answers":
            portal = post_and_do_not_wait(url_of_serve)
            # the server took this later request, so it works on the batch
            assert httpx.get(url_of_serve + "/health").status_code == 200
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        assert process.wait(30) == 0
        stopped_in = time.monotonic() - started
        if address == "never answers":
            # the batch in flight got its 3 s, then `close` gave the rest its 2 s: 5.7 s measured
            assert 4 < stopped_in < 7
            with portal:
                assert portal.recv(100).startswith(b"HTTP/1.1 502")
        else:
            assert stopped_in < 5
    finally:
        process.kill()
        process.wait()

    lines = log.read_text()
    start = re.findall(r"telemetry: (.*)", lines)
    if url:
        assert start == [
            "on: traces to OTLP, metrics to OTLP, log lines to OTLP, traces to LangFuse"
        ]
    else:
        assert (start, "WARNING:" in lines) == ([], False)
    if address == "refuses":
        # a span waited for this address: the SDK's own line for the failed batch
        assert "http.trace_exporter:" in lines
    assert "s3cret" not in lines and "Traceback" not in lines


def test_the_portal_telemetry_goes_through_the_real_serve_to_the_system_address(
    otlp: Address,
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
) -> None:
    """The real start order: the key is read before the setup removes it from the environment."""
    config, log = write_config(tmp_path, test_dsn)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)} | otlp_env(otlp.url)
    env["OTEL_EXPORTER_OTLP_HEADERS"] = "authorization=Basic%20s3cret-key"
    command = [sys.executable, "-c", SERVE, str(config), scratch_schema, binnacle_schema]
    batch = b'{"resourceSpans": [{"scopeSpans": []}]}'
    with log.open("wb") as out:
        process = subprocess.Popen(command, env=env, cwd=tmp_path, stdout=out, stderr=out)
    try:
        url = wait_for_url(process, log)
        assert httpx.get(url + "/telemetry").json() == {"on": True}
        sent = httpx.post(
            url + "/telemetry/v1/traces",
            content=batch,
            headers={"content-type": "application/json"},
        )
        assert sent.status_code == 200
        process.send_signal(signal.SIGTERM)
        assert process.wait(30) == 0
    finally:
        process.kill()
        process.wait()
    assert ("/v1/traces", batch) in otlp.bodies
    assert ("/v1/traces", "Basic s3cret-key") in otlp.authorizations
    assert "s3cret-key" not in log.read_text()


def test_a_query_is_on_the_trace_of_its_request_in_the_real_serve(
    otlp: Address, test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config, log = write_config(tmp_path, test_dsn)
    caller, parent = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)} | otlp_env(otlp.url)
    command = [sys.executable, "-c", SERVE, str(config), scratch_schema, binnacle_schema]
    with log.open("wb") as out:
        process = subprocess.Popen(command, env=env, cwd=tmp_path, stdout=out, stderr=out)
    try:
        url = wait_for_url(process, log)
        asked = httpx.get(
            f"{url}/documents/{uuid4()}",
            headers={"traceparent": f"00-{caller}-{parent}-01"},
            timeout=10,
        )
        assert asked.status_code == 404
        process.send_signal(signal.SIGTERM)
        assert process.wait(30) == 0
    finally:
        process.kill()
        process.wait()
    spans = [
        span
        for path, body in otlp.bodies
        if path.endswith("/traces")
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans
        for scope in resource.scope_spans
        for span in scope.spans
    ]
    [request] = [s for s in spans if s.name == "GET /documents/{document_id}"]
    [query] = [
        s for s in spans if attributes(s).get("db.query.text", "").endswith("WHERE d.id = %s")
    ]
    assert request.trace_id.hex() == query.trace_id.hex() == caller
    assert attributes(query)["db.system.name"] == "postgresql"
    assert "db.client.operation.duration" in otlp.metrics()
