"""Puts this directory on `sys.path` so tests and fixtures can `import dsn_guard`."""

from collections.abc import Iterator

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics, trace
from span_recorder import SpanRecorder

from meridian.application.assistants import run_metrics
from meridian.application.improvement import telemetry


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> SpanRecorder:
    """The spans of the test. The global provider can be set only once in a process, so the
    test's own one stands in its place."""
    recorder = SpanRecorder()
    monkeypatch.setattr(trace, "get_tracer", recorder.provider.get_tracer)
    return recorder


@pytest.fixture
def measured(monkeypatch: pytest.MonkeyPatch) -> Iterator[MetricRecorder]:
    """The metrics of the test, in the same way. An instrument is made once for the process, so
    none goes to the next test."""
    recorder = MetricRecorder()
    monkeypatch.setattr(metrics, "get_meter", recorder.provider.get_meter)
    instruments = (run_metrics._duration, telemetry._scores)
    for instrument in instruments:
        instrument.cache_clear()
    yield recorder
    for instrument in instruments:
        instrument.cache_clear()
    recorder.provider.shutdown()
