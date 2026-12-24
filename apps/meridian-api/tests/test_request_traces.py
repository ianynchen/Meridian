"""A request continues the trace of the portal and names the run that it starts (MERIDIAN-248).
The global provider can be set only once in a process, so the test's own one stands in its place."""

# ruff: noqa: F811
from collections.abc import Iterator

import httpx
import pytest
from conftest import PORTAL, FakeEngine, good
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_development_api import client, dev_deps, ready, remotes  # noqa: F401
from test_documents import create, settle
from test_tickets_api import deps, gate  # noqa: F401

from meridian.adapters.api import AppDeps

TRACE_ID, PARENT_ID = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
TRACEPARENT = {"traceparent": f"00-{TRACE_ID}-{PARENT_ID}-01"}


class Recorded:
    def __init__(self) -> None:
        self.memory = InMemorySpanExporter()

    def spans(self) -> list[ReadableSpan]:
        return list(self.memory.get_finished_spans())

    def one(self, name: str) -> ReadableSpan:
        [span] = [s for s in self.spans() if s.name == name]
        return span


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorded]:
    recorded, provider = Recorded(), TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(recorded.memory))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    yield recorded


async def test_a_request_continues_the_trace_of_the_portal(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, recorded: Recorded
) -> None:
    engine.script = [good()]
    doc_id = (await create(client))["document_id"]
    await settle(deps)
    recorded.memory.clear()

    assert (await client.get(f"/documents/{doc_id}", headers=TRACEPARENT)).status_code == 200

    span = recorded.one("GET /documents/{document_id}")
    load = recorded.one("load document: prd")  # the request loads the document: a child span
    assert load.parent is not None and load.parent.span_id == span.context.span_id
    assert format(span.context.trace_id, "032x") == TRACE_ID
    assert span.parent is not None and format(span.parent.span_id, "016x") == PARENT_ID


async def test_the_portal_may_send_traceparent(
    client: httpx.AsyncClient, recorded: Recorded
) -> None:
    asked = await client.options(
        "/documents",
        headers={
            "Origin": PORTAL,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,traceparent",
        },
    )
    assert asked.status_code == 200
    assert recorded.spans() == []


async def test_a_telemetry_path_makes_no_span(
    client: httpx.AsyncClient, recorded: Recorded
) -> None:
    await client.get("/telemetry/anything", headers=TRACEPARENT)
    assert recorded.spans() == []


async def test_the_request_that_starts_a_run_has_its_id(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, recorded: Recorded
) -> None:
    engine.script = [good()]
    body = await create(client)
    await settle(deps)

    request = recorded.one("POST /documents")
    assert (request.attributes or {})["meridian.run.id"] == body["run"]["id"]
    [run] = [s for s in recorded.spans() if s.name.startswith("run: ")]
    assert run.context.trace_id != request.context.trace_id and run.parent is None
    assert [link.context for link in run.links] == [request.context]


async def test_the_request_that_starts_a_wave_has_the_ids_of_its_runs(
    client: httpx.AsyncClient,
    engine: FakeEngine,
    dev_deps: AppDeps,
    recorded: Recorded,
) -> None:
    tdd_id, ids = await ready(client, engine, dev_deps)
    recorded.memory.clear()

    started = await client.post(f"/documents/{tdd_id}/development/start", json={"wave": 1})
    assert started.status_code == 200, started.text
    wanted = {r["run_id"] for r in started.json()["runs"] if r["run_id"]}
    assert len(wanted) == 2 and ids

    request = recorded.one("POST /documents/{document_id}/development/start")
    attributes = request.attributes or {}
    assert set(attributes["meridian.run.ids"]) == wanted  # type: ignore[arg-type]
    assert "meridian.run.id" not in attributes
