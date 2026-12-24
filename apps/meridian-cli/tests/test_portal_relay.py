"""The relay of the portal's batches: the address, the headers and the failures, with no network."""

import logging
from collections.abc import Callable

import httpx
import pytest

from meridian.adapters.cli.portal_relay import PortalRelay, portal_relay

KEY = "s3cret-key"
BATCH = b'{"resourceSpans": [{"a": "b"}]}'


def relay(
    handler: Callable[[httpx.Request], httpx.Response], endpoint: str = "http://in.test:4318"
) -> PortalRelay:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return PortalRelay(endpoint, {"authorization": f"Basic {KEY}"}, client)


async def test_a_batch_arrives_as_it_is_with_the_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    assert await relay(handler, "http://in.test:4318/").send("traces", BATCH) == 200
    assert await relay(handler, "http://in.test:4318").send("logs", BATCH) == 200
    assert [str(r.url) for r in seen] == [
        "http://in.test:4318/v1/traces",
        "http://in.test:4318/v1/logs",
    ]
    assert all(r.content == BATCH for r in seen)
    assert all(r.headers["authorization"] == f"Basic {KEY}" for r in seen)
    assert all(r.headers["content-type"] == "application/json" for r in seen)


@pytest.mark.parametrize("status", [401, 429])
async def test_a_refusal_of_the_collector_keeps_its_status(status: int) -> None:
    assert await relay(lambda _: httpx.Response(status)).send("traces", BATCH) == status


async def test_a_redirect_is_not_followed(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://other.test/v1/traces"})

    with caplog.at_level(logging.WARNING):
        assert await relay(handler).send("traces", BATCH) == 502
    assert calls == ["http://in.test:4318/v1/traces"]
    assert len(caplog.records) == 1


async def test_a_collector_that_cannot_be_reached_is_one_warning_without_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"no route for {request.headers['authorization']}")

    with caplog.at_level(logging.WARNING):
        assert await relay(down, "http://in.test:4318/path").send("logs", BATCH) == 502
    [record] = caplog.records
    text = record.getMessage()
    assert "in.test" in text and "/path" not in text
    assert KEY not in text and "resourceSpans" not in text and record.exc_info is None


def test_the_address_and_the_headers_come_from_the_standard_variables() -> None:
    assert portal_relay({}) is None
    env = {
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://in.test:4318",
        "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Basic%20abc, x-other=1",
    }
    found = portal_relay(env)
    assert found is not None
    assert (found.endpoint, dict(found.headers)) == (
        "http://in.test:4318",
        {"authorization": "Basic abc", "x-other": "1"},
    )
