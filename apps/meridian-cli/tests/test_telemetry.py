"""The traces go to the two addresses, here local servers that decode OTLP. No test sets the
global tracer provider of this process: `start` gives its provider to `installed`."""

import asyncio
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Link, Status, StatusCode, Tracer
from requests.adapters import HTTPAdapter
from tradewind import TEXT_ATTRIBUTES

from meridian.adapters.cli.serve import _uvicorn_server
from meridian.adapters.cli.telemetry import Telemetry
from meridian.adapters.cli.telemetry_settings import TelemetrySettings
from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.run_scope import RUN_ATTRIBUTES, run_scope

MARKER = "marker-text"
KEYS = ("graf-k3y", "pk-lf-1", "sk-lf-s3cret", "cGstbGYtMTpzay1sZi1zM2NyZXQ")
AGENT_NAMES = {"run", "session", "turn", "tool"}


class Collector:
    """An OTLP server on a local port. It answers `status`; None: it never answers."""

    def __init__(self, status: int | None) -> None:
        self.spans: dict[str, Any] = {}
        self.scopes: set[str] = set()
        self.logs: list[Any] = []
        self.resource: dict[str, str] = {}
        self.headers: list[dict[str, str]] = []
        self.paths: set[str] = set()
        self.body = b""
        self._release = threading.Event()
        collector = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                collector.headers.append({k.lower(): v for k, v in self.headers.items()})
                collector.paths.add(self.path)
                if status is None:
                    collector._release.wait(30)
                    return
                if status == 200:
                    keep = collector._keep_logs if "/logs" in self.path else collector._keep
                    keep(body)
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args: object) -> None: ...

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._server.block_on_close = False
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _keep(self, body: bytes) -> None:
        self.body += body
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans:
            self.resource = {a.key: a.value.string_value for a in resource.resource.attributes}
            for scope in resource.scope_spans:
                self.scopes.add(scope.scope.name)
                self.spans |= {span.name: span for span in scope.spans}

    def _keep_logs(self, body: bytes) -> None:
        for resource in ExportLogsServiceRequest.FromString(body).resource_logs:
            self.resource = {a.key: a.value.string_value for a in resource.resource.attributes}
            for scope in resource.scope_logs:
                self.logs += [(scope.scope.name, record) for record in scope.log_records]

    def close(self) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()


type MakeCollector = Callable[[int | None], Collector]


@pytest.fixture
def collector() -> Iterator[MakeCollector]:
    made: list[Collector] = []

    def make(status: int | None = 200) -> Collector:
        made.append(Collector(status))
        return made[-1]

    yield make
    for each in made:
        each.close()
    for thread in threading.enumerate():  # a late line of this test is not one of the next
        if thread.name.startswith("close "):
            thread.join(15)


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> list[TracerProvider]:
    """The provider that `start` would make the global one."""
    providers: list[TracerProvider] = []
    monkeypatch.setattr(trace, "set_tracer_provider", providers.append)
    return providers


def environment(
    monkeypatch: pytest.MonkeyPatch, system: str = "", agents: str = "", **more: str
) -> dict[str, str]:
    """Also in `os.environ`, as in a real start: the exporter of the SDK reads it too."""
    env = {
        "OTEL_EXPORTER_OTLP_ENDPOINT": system,
        "OTEL_EXPORTER_OTLP_HEADERS": "x-scope-orgid=graf-k3y",
        "LANGFUSE_BASE_URL": agents,
        "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
        "LANGFUSE_SECRET_KEY": "sk-lf-s3cret",
        **more,
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return env


@contextmanager
def current(tracer: Tracer, name: str, **options: Any) -> Iterator[trace.Span]:
    with tracer.start_as_current_span(name, **options) as span:
        yield span


def a_run(provider: TracerProvider) -> None:
    """A run as Meridian makes it, with the marker text wherever a span can hold text."""
    agents, tradewind = provider.get_tracer(AGENT_SPANS), provider.get_tracer("tradewind")
    system, mcp = provider.get_tracer("psycopg"), provider.get_tracer("mcp-python-sdk")
    text = dict.fromkeys(TEXT_ATTRIBUTES, MARKER)
    with current(system, "request"):
        request = trace.get_current_span().get_span_context()
    with current(agents, "run", context=Context(), links=[Link(request, {"a": MARKER})]) as run:
        run.set_attributes(dict.fromkeys(RUN_ATTRIBUTES, "r1"))
        with current(agents, "session"), current(tradewind, "turn", attributes=text) as turn:
            turn.set_status(Status(StatusCode.ERROR, MARKER))
            with current(tradewind, "tool", attributes=text), current(system, "SELECT"):
                pass
            with current(mcp, "tools/call"):
                pass
        with pytest.raises(LookupError), current(system, "load") as load:
            load.set_attributes({"exception.message": MARKER, "db.query.text": "SELECT %s"})
            load.add_event("note", {"a": MARKER})
            raise LookupError(MARKER)


def attributes(span: Any) -> dict[str, str]:
    return {a.key: a.value.string_value for a in span.attributes}


def trace_run(env: dict[str, str], installed: list[TracerProvider]) -> None:
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    a_run(installed[-1])
    telemetry.close()


def test_the_system_address_gets_each_span_and_langfuse_the_agent_part_with_no_gap(
    collector: MakeCollector, installed: list[TracerProvider], monkeypatch: pytest.MonkeyPatch
) -> None:
    system, agents = collector(200), collector(200)
    trace_run(environment(monkeypatch, system.url, agents.url), installed)
    assert set(system.spans) == AGENT_NAMES | {"request", "SELECT", "load"}
    assert set(agents.spans) == AGENT_NAMES
    ids = {span.span_id for span in agents.spans.values()}
    parents = {name: span.parent_span_id for name, span in agents.spans.items()}
    assert parents.pop("run") == b"" and set(parents.values()) <= ids
    assert {s.trace_id for s in agents.spans.values()} == {system.spans["SELECT"].trace_id}
    assert system.paths == {"/v1/traces"} and agents.paths == {"/api/public/otel/v1/traces"}


def test_the_spans_of_the_real_mcp_library_are_not_sent(
    collector: MakeCollector, installed: list[TracerProvider], monkeypatch: pytest.MonkeyPatch
) -> None:
    from mcp.shared import _otel

    system = collector(200)
    telemetry = Telemetry.start(TelemetrySettings.from_env(environment(monkeypatch, system.url)))
    # its own tracer waits for the global provider, which this process does not get
    scope = _otel._tracer._instrumenting_module_name  # type: ignore[attr-defined]
    with current(installed[-1].get_tracer(scope), "tools/call"):
        pass
    with current(installed[-1].get_tracer("psycopg"), "SELECT"):
        pass
    telemetry.close()
    assert set(system.spans) == {"SELECT"}


@pytest.mark.parametrize("system_text", [False, True])
@pytest.mark.parametrize("agents_text", [False, True])
def test_the_text_goes_only_to_an_address_with_its_switch_on(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    system_text: bool,
    agents_text: bool,
) -> None:
    system, agents = collector(200), collector(200)
    env = environment(
        monkeypatch,
        system.url,
        agents.url,
        MERIDIAN_OTEL_TEXT=str(int(system_text)),
        MERIDIAN_LANGFUSE_TEXT=str(int(agents_text)),
    )
    trace_run(env, installed)
    for address, on in ((system, system_text), (agents, agents_text)):
        assert (MARKER.encode() in address.body) is on
        turn = address.spans["turn"]
        assert (TEXT_ATTRIBUTES <= set(attributes(turn))) is on
        assert (turn.status.code, turn.status.message) == (2, MARKER if on else "")
        assert len(address.spans["run"].links) == 1
    load = system.spans["load"]
    assert load.status.code == 2
    assert attributes(load)["db.query.text"] == "SELECT %s"
    [error] = [event for event in load.events if event.name == "exception"]
    assert attributes(error)["exception.type"] == "LookupError"
    assert ("exception.stacktrace" in attributes(error)) is system_text


def test_each_span_below_a_run_has_the_attributes_of_the_run(
    collector: MakeCollector, installed: list[TracerProvider], monkeypatch: pytest.MonkeyPatch
) -> None:
    system = collector(200)
    trace_run(environment(monkeypatch, system.url), installed)
    of_the_run = {
        name
        for name, span in system.spans.items()
        if dict.fromkeys(RUN_ATTRIBUTES, "r1").items() <= attributes(span).items()
    }
    assert of_the_run == set(system.spans) - {"request"}


@pytest.mark.parametrize(("given", "name"), [("", "meridian"), ("mine", "mine")])
def test_the_service_name(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    given: str,
    name: str,
) -> None:
    system = collector(200)
    trace_run(environment(monkeypatch, system.url, OTEL_SERVICE_NAME=given), installed)
    assert system.resource["service.name"] == name


def test_each_address_gets_its_own_headers_only(
    collector: MakeCollector, installed: list[TracerProvider], monkeypatch: pytest.MonkeyPatch
) -> None:
    system, agents = collector(200), collector(200)
    trace_run(environment(monkeypatch, system.url, agents.url), installed)
    [to_system], [to_agents] = system.headers, agents.headers
    assert to_system["x-scope-orgid"] == "graf-k3y" and "x-scope-orgid" not in to_agents
    assert to_agents["authorization"].startswith("Basic ") and "authorization" not in to_system
    assert to_agents["x-langfuse-ingestion-version"] == "4"


def test_the_certificates_of_the_otel_address_are_not_for_langfuse(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    system, agents = collector(200), collector(200)
    used: dict[str, tuple[object, object]] = {}
    send = HTTPAdapter.send

    def record(self: HTTPAdapter, request: Any, *args: Any, **options: Any) -> Any:
        used[request.url.removesuffix(request.path_url)] = (options["verify"], options["cert"])
        return send(self, request, *args, **options)

    monkeypatch.setattr(HTTPAdapter, "send", record)
    for name in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(name, raising=False)
    files = {name: str(tmp_path / name) for name in ("ca", "key", "certificate")}
    for file in files.values():
        Path(file).touch()
    env = environment(
        monkeypatch,
        system.url,
        agents.url,
        OTEL_EXPORTER_OTLP_CERTIFICATE=files["ca"],
        OTEL_EXPORTER_OTLP_CLIENT_KEY=files["key"],
        OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE=files["certificate"],
    )
    trace_run(env, installed)
    assert used == {
        system.url: (files["ca"], (files["certificate"], files["key"])),
        agents.url: (True, None),
    }


def lines(caplog: pytest.LogCaptureFixture, level: int = logging.WARNING) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= level]


@pytest.mark.parametrize("dead", ["system", "agents"])
@pytest.mark.parametrize("answers", ["refuses", "never"])
def test_a_dead_address_holds_back_neither_the_other_nor_the_stop(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    dead: str,
    answers: str,
) -> None:
    alive = collector(200)
    closed = "http://127.0.0.1:9"  # the discard port: nothing listens
    url = closed if answers == "refuses" else collector(None).url
    urls = {"system": alive.url, "agents": alive.url, dead: url}
    # longer than the stop waits. Only for the OTEL address: a dead LangFuse has its own 10 s
    env = environment(monkeypatch, **urls, OTEL_EXPORTER_OTLP_TIMEOUT="2.5")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    a_run(installed[-1])
    started = time.monotonic()
    telemetry.close()
    assert time.monotonic() - started < 3
    assert AGENT_NAMES <= set(alive.spans)
    [line] = lines(caplog)
    assert line.startswith("system traces" if dead == "system" else "agent traces")
    assert not any(key in caplog.text for key in KEYS)


@pytest.mark.parametrize(
    ("status", "requests"),
    [(401, 1), (301, 1), (503, 2)],  # only 503 is tried again
)
def test_a_failed_batch_is_one_line_and_a_retry_is_none(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    requests: int,
) -> None:
    caplog.set_level(logging.INFO)
    system = collector(status)
    env = environment(monkeypatch, system.url + "?key=graf-k3y", OTEL_EXPORTER_OTLP_TIMEOUT="1.5")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    a_run(installed[-1])
    telemetry.close(5)
    assert len(system.headers) == requests
    [line] = lines(caplog)
    assert line == f"system traces: 7 spans were not sent (HTTP {status})"
    assert not any(key in caplog.text for key in KEYS)


@pytest.mark.parametrize(
    ("fault", "error"),
    [("tls", "SSLError"), ("refused", "ConnectionError"), ("encoding", "UnicodeEncodeError")],
)
def test_a_failed_batch_with_no_status_names_the_type_of_its_error(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fault: str,
    error: str,
) -> None:
    url = {
        "tls": collector(200).url.replace("http:", "https:"),
        "refused": "http://127.0.0.1:9",
        "encoding": collector(200).url,
    }[fault]
    env = environment(monkeypatch, url + "?key=graf-k3y", OTEL_EXPORTER_OTLP_TIMEOUT="1.5")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    name = "graf-k3y \ud800" if fault == "encoding" else "x"
    installed[-1].get_tracer("x").start_span(name).end()
    telemetry.close(5)
    assert lines(caplog) == [f"system traces: 1 spans were not sent ({error})"]
    assert not any(key in caplog.text for key in KEYS)


def test_the_start_says_where_the_traces_go(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    system, agents = collector(200).url, collector(200).url
    url = system.replace("//", "//user:graf-k3y@")
    env = environment(monkeypatch, url, agents, MERIDIAN_OTEL_TEXT="1", OTEL_LOGS_EXPORTER="otlp")
    Telemetry.start(TelemetrySettings.from_env(env)).close()
    [line] = lines(caplog, logging.INFO)
    assert line == (
        f"Telemetry: system traces to {system}/v1/traces (text: yes, logs: yes);"
        f" agent traces to {agents}/api/public/otel/v1/traces (text: no)"
    )


def test_an_sdk_that_cannot_start_is_one_warning_and_no_span(
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(*_args: object, **_options: object) -> None:
        raise RuntimeError("graf-k3y")

    monkeypatch.setattr("opentelemetry.sdk.trace.TracerProvider.__init__", broken)
    env = environment(monkeypatch, "http://127.0.0.1:9")
    Telemetry.start(TelemetrySettings.from_env(env)).close()
    assert installed == []
    assert lines(caplog) == ["Telemetry: off, the SDK did not start (RuntimeError)"]


def in_a_new_process(code: str) -> None:
    done = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr


def test_with_no_address_there_is_no_sdk_and_no_thread() -> None:
    in_a_new_process(
        # not by an import of `serve`: LangSmith, below Tradewind, loads an installed SDK itself
        "import sys, threading\n"
        "from meridian.adapters.cli.telemetry import Telemetry\n"
        "from meridian.adapters.cli.telemetry_settings import TelemetrySettings\n"
        "Telemetry.start(TelemetrySettings.from_env({})).close()\n"
        "assert threading.active_count() == 1\n"
        "found = [m for m in sys.modules if m.startswith(('opentelemetry.sdk',"
        " 'opentelemetry.exporter'))]\n"
        "assert not found, found\n"
    )


def test_the_start_sets_the_provider_that_the_api_uses(collector: MakeCollector) -> None:
    system = collector(200)
    in_a_new_process(
        "from opentelemetry import trace\n"
        "from meridian.adapters.cli.telemetry import Telemetry\n"
        "from meridian.adapters.cli.telemetry_settings import TelemetrySettings\n"
        f"env = {{'OTEL_EXPORTER_OTLP_ENDPOINT': '{system.url}'}}\n"
        "telemetry = Telemetry.start(TelemetrySettings.from_env(env))\n"
        "trace.get_tracer('x').start_span('hello').end()\n"
        "telemetry.close()\n"
    )
    assert set(system.spans) == {"hello"}


@pytest.fixture
def info_lines() -> Iterator[None]:
    """The level that `serve` sets. A test that fails leaves no exporter on the root logger."""
    root = logging.getLogger()
    level = root.level
    root.setLevel(logging.INFO)
    yield
    root.setLevel(level)
    for handler in root.handlers[:]:
        if type(handler).__name__ == "LogExport":
            root.removeHandler(handler)


async def test_the_lines_go_to_the_otel_address_with_their_run_and_their_trace(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    info_lines: None,
) -> None:
    system, agents = collector(200), collector(200)
    env = environment(monkeypatch, system.url, agents.url, OTEL_LOGS_EXPORTER="otlp")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    log, run_id = logging.getLogger("x"), uuid4()
    async with run_scope(SimpleNamespace(), "document", run_id, uuid4(), "draft"):  # type: ignore[arg-type]
        with current(installed[-1].get_tracer("x"), "load"):
            try:
                raise LookupError("why \ud800")
            except LookupError:
                extra = {
                    "tokens_input": 7,
                    "id": run_id,
                    "cost_usd": None,
                    "paths": ["\ud800"],
                }
                log.exception("failed %s", "\ud800", extra=extra)
    log.info("outside")
    telemetry.close()
    log.info("after the stop")
    failed, outside = [record for name, record in system.logs if name == "x"]
    assert failed.body.string_value == "failed ?" and failed.severity_number == 17
    assert failed.trace_id == system.spans["load"].trace_id
    assert failed.span_id == system.spans["load"].span_id
    fields = attributes(failed)
    assert fields["run_id"] == fields["id"] == str(run_id)
    assert fields["exception.type"] == "LookupError" and fields["exception.message"] == "why ?"
    assert fields["exception.stacktrace"].endswith("LookupError: why ?\n")
    [paths] = [a.value.array_value.values for a in failed.attributes if a.key == "paths"]
    assert [path.string_value for path in paths] == ["?"]
    assert {a.key: a.value.int_value for a in failed.attributes}["tokens_input"] == 7
    assert "cost_usd" not in fields
    assert (outside.body.string_value, outside.severity_number) == ("outside", 9)
    assert outside.trace_id == b"" and "run_id" not in attributes(outside)
    assert system.resource["service.name"] == "meridian"
    assert system.paths == {"/v1/traces", "/v1/logs"}
    assert all(headers["x-scope-orgid"] == "graf-k3y" for headers in system.headers)
    assert agents.paths <= {"/api/public/otel/v1/traces"}


def test_with_no_setting_no_line_goes_out(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    info_lines: None,
) -> None:
    system = collector(200)
    env = environment(monkeypatch, system.url)
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    logging.getLogger("x").warning("hello")
    a_run(installed[-1])
    telemetry.close()
    assert system.paths == {"/v1/traces"}


async def test_an_error_of_a_request_goes_out_once(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    info_lines: None,
) -> None:
    app = FastAPI()

    @app.get("/broken")
    async def broken() -> None:
        raise LookupError("why")

    for name in ("uvicorn", "uvicorn.access"):  # another test can leave uvicorn's own set-up
        monkeypatch.setattr(logging.getLogger(name), "propagate", True)
    system = collector(200)
    env = environment(monkeypatch, system.url, OTEL_LOGS_EXPORTER="otlp")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    server = _uvicorn_server(app, "127.0.0.1", 0)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient() as client:
        await client.get(f"http://127.0.0.1:{port}/broken")
    server.should_exit = True
    await serving
    telemetry.close()
    assert [name for name, record in system.logs if record.severity_number == 17] == [
        "uvicorn.error"
    ]
    assert [name for name, _ in system.logs].count("uvicorn.access") == 1


@pytest.mark.parametrize(
    ("status", "reason"), [(401, "HTTP 401"), (301, "HTTP 301"), (0, "ConnectionError")]
)
def test_a_failed_export_of_lines_is_one_line_and_no_new_export(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    info_lines: None,
    status: int,
    reason: str,
) -> None:
    monkeypatch.setenv("OTEL_BLRP_SCHEDULE_DELAY", "50")
    system = collector(status)
    url = system.url if status else "http://127.0.0.1:9"
    env = environment(monkeypatch, url, OTEL_LOGS_EXPORTER="otlp", OTEL_EXPORTER_OTLP_TIMEOUT="1.5")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    logging.getLogger("opentelemetry.x").warning("not for the exporter")
    deadline = time.monotonic() + 10
    while not any("not sent" in line for line in lines(caplog)):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    time.sleep(0.5)  # ten more times of the queue
    telemetry.close()
    sent = [line for line in lines(caplog) if "not sent" in line]
    assert sent == [f"logs: 1 lines were not sent ({reason})"]  # the line of the start
    assert len(system.headers) == (1 if status else 0)
    assert not any(key in caplog.text for key in KEYS)


def test_a_dead_address_of_the_lines_does_not_hold_the_stop(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    info_lines: None,
) -> None:
    env = environment(
        monkeypatch,
        collector(None).url,
        OTEL_LOGS_EXPORTER="otlp",
        OTEL_EXPORTER_OTLP_TIMEOUT="2.5",
    )
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    a_run(installed[-1])
    started = time.monotonic()
    telemetry.close()
    assert time.monotonic() - started < 3
    assert sorted(line.partition(":")[0] for line in lines(caplog)) == ["logs", "system traces"]


def test_a_line_that_cannot_be_sent_does_not_reach_the_caller(
    collector: MakeCollector,
    installed: list[TracerProvider],
    monkeypatch: pytest.MonkeyPatch,
    info_lines: None,
) -> None:
    class Bad:
        def __str__(self) -> str:
            raise RuntimeError

    system = collector(200)
    env = environment(monkeypatch, system.url, OTEL_LOGS_EXPORTER="otlp")
    telemetry = Telemetry.start(TelemetrySettings.from_env(env))
    logging.getLogger("x").info("bad", extra={"bad": Bad()})
    logging.getLogger("x").info("good")
    telemetry.close()
    assert [record.body.string_value for name, record in system.logs if name == "x"] == ["good"]
