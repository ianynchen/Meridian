"""The metric and the log line of the surprising examples (MERIDIAN-295)."""

import logging

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics

from meridian.application.authoring.example_metrics import example_counted


def test_each_result_is_counted_and_has_one_log_line(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    example_counted("raised", 3)
    for result in ("correct", "changed", "not_useful", "withdrawn"):
        example_counted(result)  # type: ignore[arg-type]
    metric = measured.metrics()[0]["meridian.examples"]
    assert metric.unit == "{example}"
    points = metric.data.data_points
    assert {tuple(dict(p.attributes or {}).items()): p.value for p in points} == {  # type: ignore[union-attr]
        (("meridian.result", "raised"),): 3,
        (("meridian.result", "correct"),): 1,
        (("meridian.result", "changed"),): 1,
        (("meridian.result", "not_useful"),): 1,
        (("meridian.result", "withdrawn"),): 1,
    }
    assert [r.getMessage() for r in caplog.records] == [
        "Surprising examples: 3 raised",
        "Surprising examples: 1 correct",
        "Surprising examples: 1 changed",
        "Surprising examples: 1 not useful",
        "Surprising examples: 1 withdrawn",
    ]


def test_no_example_counts_nothing(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    example_counted("raised", 0)
    assert "meridian.examples" not in measured.metrics()[0]
    assert caplog.records == []


def test_an_error_of_the_metric_never_goes_up(
    measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("secret")

    monkeypatch.setattr(metrics, "get_meter", fails)
    example_counted("correct")
    [line] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "RuntimeError" in line.getMessage() and "secret" not in caplog.text
