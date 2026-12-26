"""One OpenTelemetry span of Meridian's agents, a run or a session (MERIDIAN-247). It uses only the
API: with no SDK set up each call does nothing. No text of a person or of an agent goes on it, and
an error of the tracing code never reaches the work."""

import logging
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Link, Span, StatusCode, format_trace_id
from opentelemetry.util.types import AttributeValue

logger = logging.getLogger(__name__)

#: The scope name of Meridian's agent spans (run and session). Tradewind's is "tradewind".
AGENT_SPANS = "meridian.agents"


@contextmanager
def harmless() -> Iterator[None]:
    """An error of the tracing code in the block is logged, with its type only."""
    try:
        yield
    except Exception as error:  # noqa: BLE001 - a trace never breaks a run
        logger.warning("A span is not complete: %s", type(error).__name__)


def mark_current_span(attributes: Mapping[str, AttributeValue]) -> None:
    """`attributes` on the span that is current (the request that makes the work), when it records."""
    with harmless():
        if (span := trace.get_current_span()).is_recording():
            span.set_attributes(attributes)


def mark_event(name: str, attributes: Mapping[str, AttributeValue]) -> None:
    """An event on the span that is current."""
    with harmless():
        trace.get_current_span().add_event(name, attributes)


def fail_current_span() -> None:
    """The error status, with no text, for the span that is current."""
    with harmless():
        trace.get_current_span().set_status(StatusCode.ERROR)


class AgentSpan:
    def __init__(
        self,
        name: str,
        attributes: Mapping[str, AttributeValue | None],
        *,
        root: bool,
        started_at: datetime | None = None,
    ) -> None:
        """`root`: a new trace, with a link to the span that is current (the request that started
        the work); else a child of that span."""
        self._span: Span = trace.INVALID_SPAN
        with harmless():
            caller = trace.get_current_span().get_span_context()
            linked = root and caller.is_valid
            self._span = trace.get_tracer(AGENT_SPANS).start_span(
                name,
                context=Context() if root else None,
                links=[Link(caller)] if linked else None,
                start_time=None if started_at is None else int(started_at.timestamp() * 1e9),
            )
            self.set(attributes)
            if linked:
                self.set({"meridian.request.trace_id": format_trace_id(caller.trace_id)})

    @property
    def otel(self) -> Span:
        return self._span

    @property
    def recording(self) -> bool:
        return self._span.is_recording()

    @property
    def trace_id(self) -> str | None:
        """None when no trace is made."""
        return format_trace_id(self._span.get_span_context().trace_id) if self.recording else None

    def rename(self, name: str) -> None:
        self._span.update_name(name)

    def set(self, attributes: Mapping[str, AttributeValue | None]) -> None:
        """An attribute with no value is left out."""
        self._span.set_attributes({k: v for k, v in attributes.items() if v is not None})

    def fail(self) -> None:
        """The error status, with no text."""
        self._span.set_status(StatusCode.ERROR)

    def current(self) -> AbstractContextManager[Span]:
        """The span is current in the block. An exception of the block leaves nothing on it."""
        return trace.use_span(
            self._span, end_on_exit=False, record_exception=False, set_status_on_exception=False
        )

    def end(self) -> None:
        with harmless():
            self._span.end()
