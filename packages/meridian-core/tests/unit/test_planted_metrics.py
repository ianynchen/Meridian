"""The metrics and the log line of the step that plants bugs (MERIDIAN-240)."""

import logging
from typing import Any

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics

from meridian.application.development import planted_metrics
from meridian.application.development.planted_metrics import planted_ended
from meridian.application.development.plantedbugs import Stats

DONE = Stats("python", True, None, 71, 3, 2, 42.5)
NOT_DONE = Stats("typescript", False, "time", 0, 0, 0, 600.0)
MARKER = "src/secret.py"


def points(measured: MetricRecorder, name: str, unit: str) -> list[tuple[dict[str, Any], Any]]:
    metric = measured.metrics()[0][name]
    assert metric.unit == unit
    data: list[Any] = list(metric.data.data_points)
    return [(dict(p.attributes or {}), p) for p in data]


def test_each_language_counts_its_bugs_its_result_and_its_time(measured: MetricRecorder) -> None:
    planted_ended([DONE, NOT_DONE])
    bugs = points(measured, "meridian.planted_bugs", "{bug}")
    assert {
        (a["meridian.language"], a["meridian.result"]): p.value for a, p in bugs if p.value
    } == {("python", "caught"): 71, ("python", "not_caught"): 3, ("python", "no_test"): 2}
    assert all(a.keys() == {"meridian.language", "meridian.result"} for a, _ in bugs)

    steps = points(measured, "meridian.planted_bugs.steps", "{step}")
    assert [(a, p.value) for a, p in steps] == [
        ({"meridian.language": "python", "meridian.result": "done"}, 1),
        ({"meridian.language": "typescript", "meridian.result": "time"}, 1),
    ]

    times = points(measured, "meridian.planted_bugs.duration", "s")
    assert [(a, p.count, p.sum) for a, p in times] == [
        ({"meridian.language": "python"}, 1, 42.5),
        ({"meridian.language": "typescript"}, 1, 600.0),
    ]
    bounds = times[0][1].explicit_bounds
    assert (bounds[0], bounds[-1], len(bounds)) == (0.1, 86400, 18)


def test_a_step_that_failing_checks_stop_counts_and_has_no_duration(
    measured: MetricRecorder,
) -> None:
    planted_ended([DONE, Stats("typescript", False, "checks", 0, 0, 0, 0.0)])
    steps = points(measured, "meridian.planted_bugs.steps", "{step}")
    assert [(a["meridian.language"], a["meridian.result"], p.value) for a, p in steps] == [
        ("python", "done", 1),
        ("typescript", "checks", 1),
    ]
    times = points(measured, "meridian.planted_bugs.duration", "s")
    assert [(a, p.count) for a, p in times] == [({"meridian.language": "python"}, 1)]


def test_each_language_has_one_log_line_with_the_numbers(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=planted_metrics.__name__)
    planted_ended([DONE, NOT_DONE])
    assert [r.getMessage() for r in caplog.records] == [
        "Planted bugs (python): done, 71 caught, 3 not caught, 2 with no test, 42.5 s",
        "Planted bugs (typescript): time, 0 caught, 0 not caught, 0 with no test, 600.0 s",
    ]


@pytest.mark.parametrize("broken", ["start", "record"])
def test_an_error_of_the_metrics_never_goes_up(
    measured: MetricRecorder,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    broken: str,
) -> None:
    def fails(*_: object, **__: object) -> None:
        raise RuntimeError(MARKER)

    if broken == "start":
        monkeypatch.setattr(metrics, "get_meter", fails)
    else:
        monkeypatch.setattr("opentelemetry.sdk.metrics.Histogram.record", fails)
    planted_ended([DONE])
    [line] = caplog.records
    assert line.levelno == logging.WARNING and "RuntimeError" in line.getMessage()
    assert MARKER not in caplog.text
