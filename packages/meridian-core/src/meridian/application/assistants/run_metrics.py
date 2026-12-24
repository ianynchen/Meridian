"""The metric of a run: how long it took, and whether it failed (MERIDIAN-253). Name, unit and
buckets are those of OpenTelemetry's GenAI conventions. It uses only the API: with no SDK set up it
does nothing. No id is an attribute: each value would be a new series."""

import logging
from functools import cache
from typing import TYPE_CHECKING

from opentelemetry import metrics, trace

from meridian.application.assistants.agent_span import AGENT_SPANS

if TYPE_CHECKING:
    from meridian.application.assistants.run_scope import RunKind

logger = logging.getLogger(__name__)

_BUCKETS = (
    *(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0),
    *(1800.0, 3600.0, 7200.0, 21600.0, 43200.0, 86400.0),
)


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _duration() -> metrics.Histogram:
    return metrics.get_meter(AGENT_SPANS).create_histogram(
        "gen_ai.invoke_agent.duration",
        unit="s",
        description="The duration of a run.",
        explicit_bucket_boundaries_advisory=_BUCKETS,
    )


def run_ended(
    span: trace.Span,
    seconds: float,
    *,
    step: str,
    kind: "RunKind",
    state: str | None,
    error_type: str | None,
) -> None:
    """Count a run that took `seconds`; `span` gives the measurement its example trace.
    `error_type` is the exception that ended the run. An error here never reaches the run."""
    attributes = {
        "gen_ai.operation.name": "invoke_workflow",
        "gen_ai.agent.name": step,
        "meridian.run.kind": kind,
    }
    if state is not None:
        attributes["meridian.run.state"] = state
    if error_type is None and state == "failed":
        error_type = "_OTHER"
    if error_type is not None:
        attributes["error.type"] = error_type
    try:
        _duration().record(seconds, attributes, context=trace.set_span_in_context(span))
    except Exception as error:  # noqa: BLE001 - a metric never breaks a run
        logger.warning("A run is not counted: %s", type(error).__name__)
