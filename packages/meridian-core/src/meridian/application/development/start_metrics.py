"""The metrics and the log line of a start check (MERIDIAN-293). Only the API: with no SDK set up it
does nothing. No name of a repo, output or id goes out."""

import logging
from functools import cache
from typing import Literal

from opentelemetry import metrics

from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.run_metrics import BUCKETS

logger = logging.getLogger(__name__)


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _instruments() -> tuple[metrics.Counter, metrics.Histogram]:
    meter = metrics.get_meter(AGENT_SPANS)
    return (
        meter.create_counter("meridian.start_checks", unit="{check}", description="The start checks."),
        meter.create_histogram(
            "meridian.start_checks.duration",
            unit="s",
            description="The duration of a start check.",
            explicit_bucket_boundaries_advisory=BUCKETS,
        ),
    )  # fmt: skip


def start_ended(result: Literal["passed", "red"], seconds: float) -> None:
    """Log and count one check. An error here never reaches the check."""
    logger.info("Start check: %s, %.1f s", result, seconds)
    try:
        checks, duration = _instruments()
        checks.add(1, {"meridian.result": result})
        duration.record(seconds)
    except Exception as error:  # noqa: BLE001 - a metric never breaks a check
        logger.warning("The start check is not counted: %s", type(error).__name__)
