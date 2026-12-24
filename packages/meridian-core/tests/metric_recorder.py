"""Records the run metric of a test, in memory and on a provider of its own."""

from typing import Any

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import HistogramDataPoint, InMemoryMetricReader


class MetricRecorder:
    def __init__(self) -> None:
        self._reader = InMemoryMetricReader()
        self.provider = MeterProvider(metric_readers=[self._reader], shutdown_on_exit=False)

    def runs(self) -> tuple[list[HistogramDataPoint], str]:
        """The points of the one metric, one for each set of attributes, and all that an exporter
        would send. A read takes the example traces out of the SDK."""
        data = self._reader.get_metrics_data()
        assert data is not None
        [metric] = [
            m for r in data.resource_metrics for s in r.scope_metrics for m in s.metrics
        ]  # fmt: skip
        assert (metric.name, metric.unit) == ("gen_ai.invoke_agent.duration", "s")
        points: list[Any] = list(metric.data.data_points)
        return points, data.to_json()

    def counts(self) -> dict[tuple[object, ...], int]:
        """How many runs of each kind, step, state and error."""
        names = ("meridian.run.kind", "gen_ai.agent.name", "meridian.run.state", "error.type")
        return {
            tuple((p.attributes or {}).get(name) for name in names): p.count for p in self.runs()[0]
        }
