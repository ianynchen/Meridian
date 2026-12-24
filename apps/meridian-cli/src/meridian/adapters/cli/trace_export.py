"""The spans go to each address, with the OpenTelemetry SDK. Only `Telemetry` imports this module,
and only when an address is set."""

import logging
from collections.abc import Sequence

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

from meridian.adapters.cli.otlp import OtlpSender, service
from meridian.adapters.cli.span_text import without_text
from meridian.adapters.cli.telemetry_settings import Address
from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.run_scope import RUN_ATTRIBUTES

logger = logging.getLogger(__name__)

_AGENT_SCOPES = frozenset({AGENT_SPANS, "tradewind"})
#: The spans of the `mcp` library go nowhere: we do not control what is in them.
_NEVER_SENT = "mcp-python-sdk"


class TraceExport:
    def __init__(self, addresses: Sequence[Address]) -> None:
        exporters = [(address, _Exporter(address)) for address in addresses]
        self.provider = TracerProvider(resource=service(), shutdown_on_exit=False)
        self.provider.add_span_processor(_RunAttributes())
        self.queues: dict[str, _Queue] = {
            address.name: _Queue(address, exporter) for address, exporter in exporters
        }
        for queue in self.queues.values():
            self.provider.add_span_processor(queue)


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
        self._sender = OtlpSender(address, OTLPSpanExporter)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        reason = self._sender.send(spans if self._text else [without_text(s) for s in spans])
        if reason is None:
            return SpanExportResult.SUCCESS
        logger.warning("%s: %d spans were not sent (%s)", self._name, len(spans), reason)
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        self._sender.shutdown()
