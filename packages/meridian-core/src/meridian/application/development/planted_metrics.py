"""The metrics and the log line of the step that plants bugs (MERIDIAN-240). Only the API: with no
SDK set up it does nothing. No path, code or text of a tool goes out, and no id."""

import logging
from collections.abc import Sequence
from functools import cache

from opentelemetry import metrics

from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.run_metrics import BUCKETS
from meridian.application.development.plantedbugs import Stats

logger = logging.getLogger(__name__)


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _instruments() -> tuple[metrics.Counter, metrics.Counter, metrics.Histogram]:
    meter = metrics.get_meter(AGENT_SPANS)
    return (
        meter.create_counter(
            "meridian.planted_bugs", unit="{bug}", description="The planted bugs."
        ),
        meter.create_counter(
            "meridian.planted_bugs.steps",
            unit="{step}",
            description="The steps that plant bugs.",
        ),
        meter.create_histogram(
            "meridian.planted_bugs.duration",
            unit="s",
            description="The duration of a step that plants bugs.",
            explicit_bucket_boundaries_advisory=BUCKETS,
        ),
    )


def planted_ended(stats: Sequence[Stats]) -> None:
    """Log and count the numbers of one gate, one `Stats` for each language. An error here never
    reaches the gate."""
    for one in stats:
        result = "done" if one.done else str(one.reason)
        logger.info(
            "Planted bugs (%s): %s, %d caught, %d not caught, %d with no test, %.1f s",
            one.language, result, one.caught, one.not_caught, one.no_test, one.seconds,
        )  # fmt: skip
        language = {"meridian.language": one.language}
        try:
            bugs, steps, duration = _instruments()
            for name, count in (
                ("caught", one.caught),
                ("not_caught", one.not_caught),
                ("no_test", one.no_test),
            ):
                bugs.add(count, language | {"meridian.result": name})
            steps.add(1, language | {"meridian.result": result})
            if one.reason != "checks":  # it did not start: 0 s would lower the percentiles
                duration.record(one.seconds, language)
        except Exception as error:  # noqa: BLE001 - a metric never breaks a gate
            logger.warning("The planted bugs are not counted: %s", type(error).__name__)
