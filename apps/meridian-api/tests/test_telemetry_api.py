"""The portal's telemetry relay over HTTP: what it refuses before the collector, and what it
passes on. No store: the routes read nothing from the other dependencies."""

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.api.telemetry import Signal

JSON = {"content-type": "application/json"}
SPANS = json.dumps({"resourceSpans": []}).encode()
LOGS = json.dumps({"resourceLogs": []}).encode()


class Collector:
    """Keeps what it gets; answers with `status`."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.sent: list[tuple[Signal, bytes]] = []

    async def send(self, signal: Signal, batch: bytes) -> int:
        self.sent.append((signal, batch))
        return self.status


def client(portal: Collector | None) -> httpx.AsyncClient:
    deps = AppDeps(None, None, None, None, "http://portal.test", None, portal_telemetry=portal)  # type: ignore[arg-type]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app(deps)), base_url="http://t")


@pytest.fixture
async def collector() -> Collector:
    return Collector()


@pytest.fixture
async def api(collector: Collector) -> AsyncIterator[httpx.AsyncClient]:
    async with client(collector) as it:
        yield it


async def test_telemetry_is_on_only_with_the_system_address(api: httpx.AsyncClient) -> None:
    assert (await api.get("/telemetry")).json() == {"on": True}
    async with client(None) as off:
        assert (await off.get("/telemetry")).json() == {"on": False}
        for path in ("/telemetry/v1/traces", "/telemetry/v1/logs"):
            assert (await off.post(path, content=SPANS, headers=JSON)).status_code == 404


@pytest.mark.parametrize(
    ("path", "signal", "batch"),
    [("/telemetry/v1/traces", "traces", SPANS), ("/telemetry/v1/logs", "logs", LOGS)],
)
async def test_a_batch_goes_on_as_it_came(
    api: httpx.AsyncClient, collector: Collector, path: str, signal: str, batch: bytes
) -> None:
    sent = await api.post(
        path, content=batch, headers={"content-type": "application/json; charset=utf-8"}
    )
    assert sent.status_code == 200
    assert collector.sent == [(signal, batch)]


async def test_a_batch_that_is_not_ours_is_refused(
    api: httpx.AsyncClient, collector: Collector
) -> None:
    path = "/telemetry/v1/traces"
    assert (
        await api.post(path, content=SPANS, headers={"content-type": "text/plain"})
    ).status_code == 415
    assert (await api.post(path, content=SPANS)).status_code == 415
    big = b'{"resourceSpans": []}' + b" " * (1024 * 1024)
    assert (await api.post(path, content=big, headers=JSON)).status_code == 413

    async def chunks() -> AsyncIterator[bytes]:  # no content-length
        for _ in range(3):
            yield b" " * (512 * 1024)

    assert (await api.post(path, content=chunks(), headers=JSON)).status_code == 413
    for body in (b"nope", b"[]", b"{}", LOGS, b'{"resourceSpans": 1}'):
        assert (await api.post(path, content=body, headers=JSON)).status_code == 400
    assert (await api.post("/telemetry/v1/logs", content=SPANS, headers=JSON)).status_code == 400
    assert collector.sent == []


@pytest.mark.parametrize("status", [401, 429, 502])
async def test_the_status_of_the_collector_reaches_the_portal(
    collector: Collector, status: int
) -> None:
    collector.status = status
    async with client(collector) as api:
        sent = await api.post("/telemetry/v1/traces", content=SPANS, headers=JSON)
    assert sent.status_code == status
