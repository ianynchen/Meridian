"""The spans go to each address, with the OpenTelemetry SDK. Only `Telemetry` imports this module,
and only when an address is set."""

import logging
import os
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from threading import Thread
from typing import Any

import requests
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

from meridian.adapters.cli.span_text import without_text
from meridian.adapters.cli.telemetry_settings import Address
from meridian.application.assistants.run_scope import AGENT_SPANS, RUN_ATTRIBUTES

logger = logging.getLogger(__name__)

_AGENT_SCOPES = frozenset({AGENT_SPANS, "tradewind"})
#: The spans of the `mcp` library go nowhere: we do not control what is in them.
_NEVER_SENT = "mcp-python-sdk"


class TraceExport:
    def __init__(self, addresses: Sequence[Address]) -> None:
        # Its lines name no address, are also there for a retry, and can hold a key of the URL.
        logging.getLogger(OTLPSpanExporter.__module__).setLevel(logging.CRITICAL + 1)
        with _no_header_variables():
            exporters = [(address, _Exporter(address)) for address in addresses]
        self.provider = TracerProvider(
            resource=Resource.create(
                {"service.name": os.environ.get("OTEL_SERVICE_NAME") or "meridian"}
            ),
            shutdown_on_exit=False,
        )
        self.provider.add_span_processor(_RunAttributes())
        self._queues = {address.name: _Queue(address, exporter) for address, exporter in exporters}
        for queue in self._queues.values():
            self.provider.add_span_processor(queue)

    def close(self, seconds: float) -> None:
        """All addresses at the same time: the provider's own shutdown does one after the other,
        and waits for a dead one. A daemon thread does not hold the end of the process."""
        deadline = time.monotonic() + seconds
        closing = {
            name: Thread(target=queue.shutdown, name=f"close {name}", daemon=True)
            for name, queue in self._queues.items()
        }
        for thread in closing.values():
            thread.start()
        for name, thread in closing.items():
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                logger.warning("%s: the last spans were not sent before the stop", name)


class _RunAttributes(SpanProcessor):
    """A span gets the attributes of its run from its parent: LangFuse groups by them, and wants
    them on each span."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        parent = trace.get_current_span(parent_context)
        if isinstance(parent, ReadableSpan):
            of_the_run = parent.attributes
            span.set_attributes({k: of_the_run[k] for k in RUN_ATTRIBUTES if k in of_the_run})


class _Queue(BatchSpanProcessor):
    """The queue and the thread of one address. A span that the address does not get takes no
    place in the queue."""

    def __init__(self, address: Address, exporter: SpanExporter) -> None:
        super().__init__(exporter)
        self._agents_only = address.agents_only

    def on_end(self, span: ReadableSpan) -> None:
        scope = span.instrumentation_scope.name if span.instrumentation_scope else ""
        if scope in _AGENT_SCOPES if self._agents_only else scope != _NEVER_SENT:
            super().on_end(span)


class _Exporter(SpanExporter):
    """Sends the batches of one address, with its text or without, and logs each failed one."""

    def __init__(self, address: Address) -> None:
        self._name = address.name
        self._text = address.text
        self._status: int | None = None
        session = requests.Session()
        session.hooks["response"].append(self._answered)
        self._otlp = OTLPSpanExporter(
            endpoint=address.url, headers=address.headers, session=session
        )

    def _answered(self, response: requests.Response, **_: Any) -> None:
        self._status = response.status_code

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self._status = None
        self._otlp.export(spans if self._text else [without_text(span) for span in spans])
        # not the exporter's own result: for it a redirect, which it does not follow, is a success
        if self._status is not None and 200 <= self._status < 300:
            return SpanExportResult.SUCCESS
        reason = "no answer" if self._status is None else f"HTTP {self._status}"
        logger.warning("%s: %d spans were not sent (%s)", self._name, len(spans), reason)
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        self._otlp.shutdown()  # type: ignore[no-untyped-call]


@contextmanager
def _no_header_variables() -> Iterator[None]:
    """The exporter adds the headers of these variables to its own, so the key of one address
    would go to the other. An `Address` has all its headers."""
    names = ("OTEL_EXPORTER_OTLP_HEADERS", "OTEL_EXPORTER_OTLP_TRACES_HEADERS")
    hidden = {name: os.environ.pop(name) for name in names if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(hidden)
