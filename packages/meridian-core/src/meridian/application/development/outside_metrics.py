"""The metric and the log line of the problems outside the task (MERIDIAN-296). Only the API: with
no SDK set up it does nothing. No path, id or text goes out."""

import logging
from functools import cache
from typing import Literal

from opentelemetry import metrics

from meridian.application.assistants.agent_span import AGENT_SPANS

logger = logging.getLogger(__name__)


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _counter() -> metrics.Counter:
    return metrics.get_meter(AGENT_SPANS).create_counter(
        "meridian.outside_problems",
        unit="{problem}",
        description="The reported and decided problems outside a task.",
    )


def outside_counted(
    result: Literal["reported", "ticket", "dropped"], source: str, n: int = 1
) -> None:
    """Log and count `n` problems of the source of a finding: `gate:semgrep` counts as `gate`. An
    error here never reaches the caller."""
    kind = source.split(":", 1)[0]
    logger.info("Outside problems: %d %s, %s", n, result, kind)
    try:
        _counter().add(n, {"meridian.result": result, "meridian.source": kind})
    except Exception as error:  # noqa: BLE001 - a metric never breaks a press or a check
        logger.warning("The outside problems are not counted: %s", type(error).__name__)
