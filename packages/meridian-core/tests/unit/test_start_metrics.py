"""The metrics and the log line of a start check (MERIDIAN-293)."""

import logging

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics

from meridian.application.development import start_metrics
from meridian.application.development.start_metrics import start_ended


def test_a_check_has_one_log_line_with_its_result_and_its_time(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=start_metrics.__name__)
    start_ended("red", 42.5)
    assert [r.getMessage() for r in caplog.records] == ["Start check: red, 42.5 s"]
    found, _ = measured.metrics()
    assert found["meridian.start_checks"].unit == "{check}"
    assert found["meridian.start_checks.duration"].unit == "s"


def test_an_error_of_the_metrics_never_goes_up(
    measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("secret")

    monkeypatch.setattr(metrics, "get_meter", fails)
    start_ended("passed", 1.0)
    [line] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "RuntimeError" in line.getMessage() and "secret" not in caplog.text
