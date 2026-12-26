"""The metric of the scores of an improvement (MERIDIAN-259)."""

import logging
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

import pytest
from metric_recorder import MetricRecorder

from meridian.application.assistants import review_score
from meridian.application.improvement import telemetry
from meridian.application.improvement.cases import control_cases
from meridian.application.improvement.replay import ReplayFailed
from meridian.application.improvement.score import ReviewScore
from meridian.application.improvement.telemetry import improvement_run, traced

CASE = control_cases()[0]
START, NEW = {"part.md": "MARKER-START"}, {"part.md": "MARKER-NEW"}


async def scored(*reviews: tuple[Mapping[str, str], str, float]) -> None:
    """One improvement with these replays: the texts, the step and the score of each."""
    async with improvement_run(uuid4(), "review", START):
        for texts, step, value in reviews:

            async def review(*_: object, value: float = value) -> ReviewScore:
                return ReviewScore(value, 0, 0, 0, 0, 0, frozenset(), (), None)

            await traced(review)(CASE, dict(texts), step)


def points(measured: MetricRecorder) -> list[Any]:
    return list(measured.metrics()[0]["meridian.evaluation.score"].data.data_points)


async def test_each_scored_replay_is_one_measurement(measured: MetricRecorder) -> None:
    await scored((NEW, "round 3", 0.25), (NEW, "round 4", 0.75))
    [point] = points(measured)
    assert (point.count, point.sum) == (2, 1.0)
    assert point.explicit_bounds == (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
    assert point.attributes == {
        "gen_ai.evaluation.name": "review",
        "meridian.improvement.step": "learn",
        "meridian.improvement.text": "new",
        "meridian.improvement.case": CASE.name,
    }
    found, sent = measured.metrics()
    assert found["meridian.evaluation.score"].unit == "1"
    assert "MARKER" not in sent


async def test_a_replay_with_no_score_is_not_measured(measured: MetricRecorder) -> None:
    async def fails(*_: object) -> ReviewScore:
        raise ReplayFailed("no answer")

    async with improvement_run(uuid4(), "review", START):
        with pytest.raises(ReplayFailed):
            await traced(fails)(CASE, START, "repeat")
    assert "meridian.evaluation.score" not in measured.metrics()[0]


async def test_the_start_text_is_current_in_each_step(measured: MetricRecorder) -> None:
    steps = {"round 0": "learn", "repeat": "repeat", "final check": "final"}
    await scored(*((texts, step, 0.5) for step in steps for texts in (START, NEW)))
    found = {
        (p.attributes["meridian.improvement.step"], p.attributes["meridian.improvement.text"])
        for p in points(measured)
    }
    assert found == {(step, text) for step in steps.values() for text in ("current", "new")}


async def test_an_unknown_step_is_not_counted_as_learning(
    measured: MetricRecorder, caplog: pytest.LogCaptureFixture
) -> None:
    await scored((NEW, "other", 0.5))
    assert "meridian.evaluation.score" not in measured.metrics()[0]
    [line] = [r for r in caplog.records if r.name == telemetry.__name__]
    assert line.levelno == logging.WARNING


async def test_an_error_of_the_metric_never_breaks_a_replay(
    measured: MetricRecorder, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object, **__: object) -> None:
        raise RuntimeError("MARKER")

    monkeypatch.setattr("opentelemetry.sdk.metrics.Histogram.record", fails)
    await scored((START, "repeat", 0.5))
    lines = [r for r in caplog.records if r.name == telemetry.__name__]
    assert [r.levelno for r in lines] == [logging.WARNING]
    assert "MARKER" not in caplog.text


async def test_no_sdk_no_metric() -> None:
    """With no provider the API keeps each meter that it gives, for ever: only one is made."""
    review_score._scores.cache_clear()
    await scored(*[(START, "repeat", 0.5)] * 3)
    assert review_score._scores.cache_info().misses == 1
