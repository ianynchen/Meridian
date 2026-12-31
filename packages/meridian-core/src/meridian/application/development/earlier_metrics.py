"""The metric and the log line of the check of the earlier tests (MERIDIAN-294). Only the API: with
no SDK set up it does nothing. No path, id or text goes out."""

import logging
from collections import Counter
from collections.abc import Sequence
from functools import cache

from opentelemetry import metrics

from meridian.application.assistants.agent_span import AGENT_SPANS

logger = logging.getLogger(__name__)

_RESULTS = ("held", "fails", "proves", "other_rule", "no_test", "no_answer")


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _counter() -> metrics.Counter:
    return metrics.get_meter(AGENT_SPANS).create_counter(
        "meridian.earlier_tests",
        unit="{test}",
        description="The checked tests of earlier scenarios.",
    )


def earlier_ended(results: Sequence[str]) -> None:
    """Log and count the results of one check. An error here never reaches the check."""
    if not results:
        return
    counts = Counter(results)
    found = [(r, counts[r]) for r in _RESULTS if counts[r]]
    said = ", ".join(f"{n} {r.replace('_', ' ')}" for r, n in found)
    logger.info("Earlier tests: %d checked, %s", len(results), said)
    try:
        for result, n in found:
            _counter().add(n, {"meridian.result": result})
    except Exception as error:  # noqa: BLE001 - a metric never breaks a check
        logger.warning("The earlier tests are not counted: %s", type(error).__name__)
