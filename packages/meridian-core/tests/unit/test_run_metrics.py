"""The metric of a run (MERIDIAN-253): how many runs, how long, and which failed."""

import asyncio
import logging
from typing import Any
from uuid import uuid4

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics
from span_recorder import SpanRecorder
from test_run_scope import MARKER, Documents

from meridian.application.assistants import run_metrics
from meridian.application.assistants.run_scope import RunKind, run_scope


def scope(kind: RunKind = "document", step: str = "describe") -> Any:
    documents = Documents("prd", "tdd")
    return run_scope(documents, kind, uuid4(), documents.ids[-1], f"run: {step}", step=step)


@pytest.mark.parametrize(
    ("kind", "step", "state"),
    [
        ("document", "describe", "succeeded"),
        ("document", "review", "failed"),
        ("development", "coding", "failed"),
        ("development", "coding", "stopped"),
        ("development", "review", "interrupted"),
        ("development", "fixing", None),
    ],
)
async def test_a_run_counts_once_with_its_step_kind_and_state(
    spans: SpanRecorder, measured: MetricRecorder, kind: RunKind, step: str, state: str | None
) -> None:
    async with scope(kind, step) as run:
        await asyncio.sleep(0.02)
        if state is not None:
            run.ended(state)
    [point], _ = measured.runs()
    expected = {
        "gen_ai.operation.name": "invoke_workflow",
        "gen_ai.agent.name": step,
        "meridian.run.kind": kind,
    }
    if state is not None:
        expected["meridian.run.state"] = state
    if state == "failed":
        expected["error.type"] = "_OTHER"
    assert dict(point.attributes or {}) == expected
    assert point.count == 1 and 0.02 <= point.sum < 5
    # the buckets of the standard, from 0.1 s to a day
    assert (point.explicit_bounds[0], point.explicit_bounds[-1]) == (0.1, 86400)
    assert len(point.explicit_bounds) == 18
    [example], [span] = point.exemplars, spans.runs()
    assert (example.trace_id, example.span_id) == (span.context.trace_id, span.context.span_id)


async def test_a_run_that_raises_counts_as_an_error(measured: MetricRecorder) -> None:
    with pytest.raises(LookupError):
        async with scope():
            raise LookupError(MARKER)
    with pytest.raises(asyncio.CancelledError):
        async with scope(step="review"):
            raise asyncio.CancelledError
    points, sent = measured.runs()
    errors = {
        (p.attributes or {})["gen_ai.agent.name"]: (p.attributes or {}).get("error.type")
        for p in points
    }
    assert errors == {"describe": "LookupError", "review": None}
    assert [p.count for p in points] == [1, 1]
    assert all("meridian.run.state" not in (p.attributes or {}) for p in points)
    assert MARKER not in sent


async def test_no_id_is_on_a_metric(spans: SpanRecorder, measured: MetricRecorder) -> None:
    documents, run_id = Documents("prd", "tdd"), uuid4()
    async with run_scope(
        documents, "development", run_id, documents.ids[-1], "run: coding WO-77",
        {"meridian.work_order": "WO-77"}, step="coding",
    ) as run:  # fmt: skip
        run.ended("pr_open")
    [_], sent = measured.runs()
    assert "coding" in sent
    for value in (run_id, *documents.ids, "WO-77"):
        assert str(value) not in sent


@pytest.mark.parametrize("broken", ["start", "record"])
async def test_an_error_of_the_metrics_never_breaks_a_run(
    spans: SpanRecorder,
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
    async with scope() as run:
        run.ended("succeeded")
    assert [s.name for s in spans.ended] == ["run: describe tdd"]  # the span ends too
    [line] = caplog.records
    assert line.levelno == logging.WARNING and "RuntimeError" in line.getMessage()
    assert MARKER not in caplog.text


async def test_many_runs_with_no_provider_make_one_instrument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no provider the API keeps each meter that it gives, for ever."""
    made: list[str] = []
    real = metrics.get_meter
    monkeypatch.setattr(metrics, "get_meter", lambda name: made.append(name) or real(name))
    run_metrics._duration.cache_clear()
    for _ in range(3):
        async with scope():
            pass
    assert made == ["meridian.agents"]
