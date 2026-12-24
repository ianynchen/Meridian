"""Puts this directory on `sys.path` so tests and fixtures can `import dsn_guard`."""

from collections.abc import Iterator

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics, trace
from span_recorder import SpanRecorder

from meridian.application.assistants import run_metrics


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> SpanRecorder:
    """The spans of the test. The global provider can be set only once in a process, so the
    test's own one stands in its place."""
    recorder = SpanRecorder()
    monkeypatch.setattr(trace, "get_tracer", recorder.provider.get_tracer)
    return recorder


@pytest.fixture
def measured(monkeypatch: pytest.MonkeyPatch) -> Iterator[MetricRecorder]:
    """The run metric of the test, in the same way. The instrument is made once for the process,
    so none goes to the next test."""
    recorder = MetricRecorder()
    monkeypatch.setattr(metrics, "get_meter", recorder.provider.get_meter)
    run_metrics._duration.cache_clear()
    yield recorder
    run_metrics._duration.cache_clear()
    recorder.provider.shutdown()
