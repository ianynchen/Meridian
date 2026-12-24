"""Puts this directory on `sys.path` so tests and fixtures can `import dsn_guard`."""

import pytest
from opentelemetry import trace
from span_recorder import SpanRecorder


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> SpanRecorder:
    """The spans of the test. The global provider can be set only once in a process, so the
    test's own one stands in its place."""
    recorder = SpanRecorder()
    monkeypatch.setattr(trace, "get_tracer", recorder.provider.get_tracer)
    return recorder
