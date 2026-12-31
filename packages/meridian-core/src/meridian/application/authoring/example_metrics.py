"""The metric and the log line of the surprising examples (MERIDIAN-295). Only the API: with no
SDK set up it does nothing. No text, id or path goes out."""

import logging
from collections.abc import Mapping
from functools import cache
from typing import Final, Literal

from opentelemetry import metrics

logger = logging.getLogger(__name__)

type ExampleResult = Literal["raised", "correct", "changed", "not_useful", "withdrawn"]

#: What the state of a closed example says about it.
RESULT_OF_STATE: Final[Mapping[str, ExampleResult]] = {
    "accepted": "correct",
    "answered": "changed",
    "rejected": "not_useful",
    "withdrawn": "withdrawn",
}

#: `assistants.agent_span.AGENT_SPANS`, the scope of the other metrics: `authoring` does not
#: import `assistants`.
_SCOPE: Final = "meridian.agents"


@cache  # with no provider set, the API keeps each meter that it gives, for ever
def _counter() -> metrics.Counter:
    return metrics.get_meter(_SCOPE).create_counter(
        "meridian.examples",
        unit="{example}",
        description="The surprising examples, by what became of them.",
    )


def example_counted(result: ExampleResult, n: int = 1) -> None:
    """Log and count `n` examples with `result`. An error here never reaches the caller."""
    if n < 1:
        return
    logger.info("Surprising examples: %d %s", n, result.replace("_", " "))
    try:
        _counter().add(n, {"meridian.result": result})
    except Exception as error:  # noqa: BLE001 - a metric never breaks an answer
        logger.warning("The examples are not counted: %s", type(error).__name__)
