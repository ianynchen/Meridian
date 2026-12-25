"""The database queries and the calls to GitHub and Plane, on the trace and measured, by the
standard OpenTelemetry packages. Only `serve` with a system address loads this module."""

from timeit import default_timer
from typing import Any, cast

import httpx
import psycopg
from opentelemetry import metrics
from opentelemetry.instrumentation._semconv import HTTP_DURATION_HISTOGRAM_BUCKETS_NEW
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor, RequestInfo
from opentelemetry.instrumentation.httpx.version import __version__
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.semconv.metrics.http_metrics import HTTP_CLIENT_REQUEST_DURATION
from opentelemetry.semconv.schemas import Schemas
from opentelemetry.trace import Span
from opentelemetry.util.http import sanitize_method

_HTTPX = "opentelemetry.instrumentation.httpx"


async def trace_connection(connection: psycopg.AsyncConnection[Any]) -> None:
    """For `AsyncConnectionPool(configure=...)`: each query of the connection is a span."""
    PsycopgInstrumentor.instrument_connection(connection)


def trace_client(client: httpx.AsyncClient) -> None:
    """Each call of `client` is a span and a measurement, with the host and not the path."""
    HTTPXClientInstrumentor.instrument_client(client, request_hook=_name_only_the_host)
    for transport in (client._transport, *client._mounts.values()):
        _count_unanswered(transport)


async def _name_only_the_host(span: Span, request: RequestInfo) -> None:
    url = cast(httpx.URL, request.url)  # the tuple form is of httpx before 0.20
    span.set_attribute("url.full", f"{url.scheme}://{url.host}")


def _count_unanswered(transport: Any) -> None:
    """The package measures a call only when an answer comes. A call that does not connect, or that
    reaches its time limit, gets no measurement: this records it in the package's histogram (the
    same name, unit, description and boundaries, so it is the same instrument), with the
    attributes that the package gives. It wraps the package's wrapper, so it sees the error."""
    if not hasattr(transport, "handle_async_request"):
        return  # a mount that is None bypasses the proxy
    meter = metrics.get_meter(_HTTPX, __version__, schema_url=Schemas.V1_21_0.value)
    duration = meter.create_histogram(
        HTTP_CLIENT_REQUEST_DURATION,
        unit="s",
        description="Duration of HTTP client requests.",
        explicit_bucket_boundaries_advisory=HTTP_DURATION_HISTOGRAM_BUCKETS_NEW,
    )
    handle = transport.handle_async_request

    async def counted(request: httpx.Request) -> httpx.Response:
        start = default_timer()
        try:
            return cast(httpx.Response, await handle(request))
        except Exception as error:
            attributes: dict[str, str | int] = {
                "error.type": type(error).__qualname__,
                "http.request.method": sanitize_method(request.method.strip()),
            }
            if request.url.host:
                attributes["server.address"] = request.url.host
            if request.url.port:  # none for the port of the scheme, as in the package
                attributes["server.port"] = request.url.port
            duration.record(default_timer() - start, attributes)
            raise

    transport.handle_async_request = counted
