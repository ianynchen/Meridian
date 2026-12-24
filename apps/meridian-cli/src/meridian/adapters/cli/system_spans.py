"""The database queries and the calls to GitHub and Plane, on the trace and measured, by the
standard OpenTelemetry packages. Only `serve` with a system address loads this module."""

from functools import cache
from typing import Any, cast

import httpx
import psycopg
from opentelemetry import metrics, trace
from opentelemetry.instrumentation._semconv import HTTP_DURATION_HISTOGRAM_BUCKETS_NEW
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor, RequestInfo
from opentelemetry.instrumentation.httpx.version import __version__
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.semconv.metrics.http_metrics import HTTP_CLIENT_REQUEST_DURATION
from opentelemetry.semconv.schemas import Schemas
from opentelemetry.trace import Span

_HTTPX = "opentelemetry.instrumentation.httpx"
_ATTRIBUTES = ("error.type", "http.request.method", "server.address", "server.port")


async def trace_connection(connection: psycopg.AsyncConnection[Any]) -> None:
    """For `AsyncConnectionPool(configure=...)`: each query of the connection is a span."""
    PsycopgInstrumentor.instrument_connection(connection)


def trace_client(client: httpx.AsyncClient) -> None:
    """Each call of `client` is a span and a measurement, with the host and not the path."""
    HTTPXClientInstrumentor.instrument_client(client, request_hook=_name_only_the_host)
    _count_unanswered_calls(trace.get_tracer_provider())


async def _name_only_the_host(span: Span, request: RequestInfo) -> None:
    url = cast(httpx.URL, request.url)  # the tuple form is of httpx before 0.20
    span.set_attribute("url.full", f"{url.scheme}://{url.host}")


class _Unanswered(SpanProcessor):
    """The package measures a call only when an answer comes. A call that does not connect, or that
    reaches its time limit, gets no measurement: this records it in the package's histogram (the
    same name, unit, description and boundaries as the package's, so it is the same instrument
    whichever is made first). With a sampler that drops spans, it counts only the calls that are sampled."""

    def __init__(self) -> None:
        meter = metrics.get_meter(_HTTPX, __version__, schema_url=Schemas.V1_21_0.value)
        self._duration = meter.create_histogram(
            HTTP_CLIENT_REQUEST_DURATION,
            unit="s",
            description="Duration of HTTP client requests.",
            explicit_bucket_boundaries_advisory=HTTP_DURATION_HISTOGRAM_BUCKETS_NEW,
        )

    def on_end(self, span: ReadableSpan) -> None:
        attributes = span.attributes or {}
        scope = span.instrumentation_scope
        if (
            scope
            and scope.name == _HTTPX
            and "error.type" in attributes
            and "http.response.status_code" not in attributes
        ):
            kept = {key: attributes[key] for key in _ATTRIBUTES if key in attributes}
            self._duration.record(((span.end_time or 0) - (span.start_time or 0)) / 1e9, kept)


@cache
def _count_unanswered_calls(provider: object) -> None:
    if isinstance(provider, TracerProvider):  # no SDK, no telemetry: nothing to count
        provider.add_span_processor(_Unanswered())
