"""Puts this directory on `sys.path` so tests and fixtures can `import dsn_guard`."""

from collections.abc import Iterator

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics, trace
from span_recorder import SpanRecorder

from meridian.application.assistants import prompts, review_score, run_metrics
from meridian.application.authoring import example_metrics
from meridian.application.development import (
    earlier_metrics,
    outside_metrics,
    planted_metrics,
    start_metrics,
)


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
    instruments = (
        run_metrics._duration, review_score._scores, planted_metrics._instruments,
        start_metrics._instruments, earlier_metrics._counter, example_metrics._counter,
        outside_metrics._counter,
    )  # fmt: skip
    for instrument in instruments:
        instrument.cache_clear()
    yield recorder
    for instrument in instruments:
        instrument.cache_clear()
    recorder.provider.shutdown()


@pytest.fixture(autouse=True)
def files_in_use() -> Iterator[None]:
    """A version of the review prompt is for the process; none goes to the next test."""
    yield
    prompts.use_version(None)
