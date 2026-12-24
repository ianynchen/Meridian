"""Records the spans of a test, in memory and on a provider of its own."""

from opentelemetry.context import Context
from opentelemetry.processor.baggage import ALLOW_ALL_BAGGAGE_KEYS, BaggageSpanProcessor
from opentelemetry.sdk.trace import ReadableSpan, Span, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


class SpanRecorder(SimpleSpanProcessor):
    def __init__(self) -> None:
        self._memory = InMemorySpanExporter()
        super().__init__(self._memory)
        self.started: list[str] = []
        self.provider = TracerProvider(shutdown_on_exit=False)
        self.provider.add_span_processor(BaggageSpanProcessor(ALLOW_ALL_BAGGAGE_KEYS))
        self.provider.add_span_processor(self)

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        self.started.append(span.name)

    @property
    def ended(self) -> list[ReadableSpan]:
        return list(self._memory.get_finished_spans())

    def one(self, name: str) -> ReadableSpan:
        [span] = [s for s in self.ended if s.name == name]
        return span

    def runs(self) -> list[ReadableSpan]:
        return [s for s in self.ended if s.name.startswith("run: ")]

    def sessions(self, run: ReadableSpan) -> list[ReadableSpan]:
        """The sessions right under `run`."""
        return [
            s for s in self.ended
            if s.name == "session" and s.parent and s.parent.span_id == run.context.span_id
        ]  # fmt: skip

    def text(self) -> str:
        """All that an exporter would send."""
        return "\n".join(s.to_json() for s in self.ended)
