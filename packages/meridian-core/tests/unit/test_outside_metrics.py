"""The metric and the log line of the outside problems (MERIDIAN-296)."""

import logging
from typing import Any

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics

from meridian.application.development import outside_metrics
from meridian.application.development.outside_metrics import outside_counted


def test_each_result_counts_with_its_source_only(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=outside_metrics.__name__)
    outside_counted("reported", "coder", 2)
    outside_counted("ticket", "gate:semgrep")
    outside_counted("dropped", "gate:audit")
    outside_counted("dropped", "reviewer:security")
    outside_counted("dropped", "reviewer")
    metric = measured.metrics()[0]["meridian.outside_problems"]
    assert metric.unit == "{problem}"
    points: list[Any] = list(metric.data.data_points)
    assert sorted((sorted(p.attributes.items()), p.value) for p in points) == [
        ([("meridian.result", "dropped"), ("meridian.source", "gate")], 1),
        ([("meridian.result", "dropped"), ("meridian.source", "reviewer")], 2),
        ([("meridian.result", "reported"), ("meridian.source", "coder")], 2),
        ([("meridian.result", "ticket"), ("meridian.source", "gate")], 1),
    ]
    assert [r.getMessage() for r in caplog.records][:2] == [
        "Outside problems: 2 reported, coder",
        "Outside problems: 1 ticket, gate",
    ]


def test_an_error_of_the_meter_never_goes_up(
    measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("secret")

    monkeypatch.setattr(metrics, "get_meter", fails)
    outside_counted("ticket", "coder")
    [line] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "RuntimeError" in line.getMessage() and "secret" not in caplog.text
