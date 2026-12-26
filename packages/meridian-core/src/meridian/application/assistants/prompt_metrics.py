"""The metric of the prompts that are in use (MERIDIAN-259): one series for each, with its version
and hash. It uses only the API: with no SDK set up it does nothing."""

import logging
from collections.abc import Callable, Iterable

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation

from meridian.application.assistants.agent_span import AGENT_SPANS
from meridian.application.assistants.prompts import ActivePrompt

logger = logging.getLogger(__name__)


def measure_prompts(active: Callable[[], Iterable[ActivePrompt]]) -> None:
    """Show the prompts that `active` gives, which is asked each time that the metrics are sent.
    Call it once, after the set-up of the metrics. An error here never reaches the caller."""

    def observed(_: CallbackOptions) -> Iterable[Observation]:
        for prompt in active():
            yield Observation(
                1,
                {
                    "gen_ai.prompt.name": prompt.name,
                    "meridian.prompt.version": prompt.version,
                    "meridian.prompt.hash": prompt.digest,
                },
            )

    try:
        metrics.get_meter(AGENT_SPANS).create_observable_gauge(
            "meridian.prompt.info",
            callbacks=[observed],
            description="1 for each prompt that is in use.",
        )
    except Exception as error:  # noqa: BLE001 - `serve` goes on without this metric
        logger.warning("The prompts in use are not measured: %s", type(error).__name__)
