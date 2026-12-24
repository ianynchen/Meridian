"""What is text on a span, and a copy of the span without it. Only `trace_export` imports this
module: it loads the OpenTelemetry SDK."""

from collections.abc import Mapping

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.trace import Link, Status
from opentelemetry.util.types import AnyValue
from tradewind import TEXT_ATTRIBUTES

#: The message and the stack trace of an error can quote a document.
_TEXT = TEXT_ATTRIBUTES | {"exception.message", "exception.stacktrace", "error.message"}


def without_text(span: ReadableSpan) -> ReadableSpan:
    """A copy, because all exporters share an ended span. The codes, the times and the type of an
    exception stay. Another event, or an attribute of a link, can hold any text, so none stays."""
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_kept(span.attributes),
        events=[
            Event(e.name, {"exception.type": e.attributes["exception.type"]}, e.timestamp)
            for e in span.events
            if e.attributes and "exception.type" in e.attributes
        ],
        links=[Link(link.context) for link in span.links],
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def _kept(attributes: Mapping[str, AnyValue]) -> dict[str, AnyValue]:
    return {key: value for key, value in attributes.items() if key not in _TEXT}
