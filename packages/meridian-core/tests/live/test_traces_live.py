"""A real run writes the row of its session and sends its trace to both addresses, with no text.
The first draft of Current Architecture (describe): the draft of a PRD has no tool."""

import asyncio
import gzip
import threading
from collections import defaultdict
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from source_repo import make_repo
from test_describe_live import DESCRIBE_TIME_CAP_SECONDS, ratified_frd
from tradewind import TEXT_ATTRIBUTES, setup_telemetry

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.engine import DEFAULT_PROFILE, AgentProfile, EngineSettings
from meridian.application.assistants.recorded_engine import RecordedEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.tradewind_engine import TradewindEngine
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

SYSTEM, AGENTS = "/v1/traces", "/api/public/otel/v1/traces"


class Collector(ThreadingHTTPServer):
    """A local OTLP server: the body of each request, by path."""

    def __init__(self) -> None:
        self.bodies: defaultdict[str, list[bytes]] = defaultdict(list)
        super().__init__(("127.0.0.1", 0), _Handler)

    def spans(self, path: str) -> list[Any]:
        return [
            span
            for body in self.bodies[path]
            for resource in ExportTraceServiceRequest.FromString(body).resource_spans
            for scope in resource.scope_spans
            for span in scope.spans
        ]


class _Handler(BaseHTTPRequestHandler):
    server: Collector

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers["Content-Encoding"] == "gzip":
            body = gzip.decompress(body)
        self.server.bodies[self.path].append(body)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None: ...


@pytest.fixture
def collector() -> Iterator[Collector]:
    with Collector() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


async def test_a_real_run_has_its_row_and_its_trace_with_no_text(
    live_store: MeridianStore,
    collector: Collector,
    scratch_dir: Path,
    live_model: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = f"http://127.0.0.1:{collector.server_port}"
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    monkeypatch.setenv("LANGFUSE_BASE_URL", url)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-1")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-1")
    telemetry = setup_telemetry(service_name="meridian")
    settings = EngineSettings(
        scratch_dir=scratch_dir,
        profiles={DEFAULT_PROFILE: AgentProfile("claude", live_model)},
        delete_transcripts=True,
    )
    declaration = load_declaration()
    engine = RecordedEngine(TradewindEngine(settings), settings, live_store, declaration.version)
    try:
        async with asyncio.timeout(DESCRIBE_TIME_CAP_SECONDS):
            service = AuthoringService(live_store, declaration)
            repo, _, _ = make_repo(tmp_path)
            runner = DraftRunner(service, declaration, engine, sources={"shop": repo})
            tdd = await service.start_child(await ratified_frd(service, live_store), operator())
            run = await runner.start_describe(tdd.id, ["shop"])
            await runner.wait_idle()
    finally:
        await engine.aclose()
        telemetry.close()

    done = await service.get_run(run.id)
    assert done.state == "succeeded", done.reason
    [row] = await live_store.agent_sessions(run.id)
    names = [f"{span.name}" for span in collector.spans(AGENTS)]
    print(f"\n{row.model}: {row.turns} turns, {row.usage}, ${row.cost_usd}, {row.prompts}\n{names}")
    assert (row.verb, row.outcome) == ("describe", "answered")
    assert row.cost_usd is not None and row.cost_usd > 0
    assert any(isinstance(count, int) and count > 0 for count in row.usage.values())
    assert "describe" in {prompt["title"] for prompt in row.prompts}

    for path in (SYSTEM, AGENTS):
        spans = [s for s in collector.spans(path) if s.trace_id.hex() == row.trace_id]
        by_id = {span.span_id: span for span in spans}
        [tool, *_] = [s for s in spans if s.name in ("tool: read_file", "tool: list_files")]
        turn = by_id[tool.parent_span_id]
        session = by_id[turn.parent_span_id]
        root = by_id[session.parent_span_id]
        assert (turn.name, session.name, root.name) == ("turn", "session", "run: describe tdd")
        assert root.parent_span_id == b""
        names = {a.key for a in turn.attributes}
        assert "langfuse.observation.cost_details" in names
        # with this name LangFuse ignores the cost
        assert ("gen_ai.operation.name" in names) is (path == SYSTEM)
        assert not {a.key for span in spans for a in span.attributes} & TEXT_ATTRIBUTES
        sent = b"".join(collector.bodies[path])
        for text in (b"Order Tracker", b"Clerks", b"sqlite3", b"all_orders"):
            assert text not in sent
