"""The telemetry of `serve`: on from its start to its end, when an address is set (MERIDIAN-247)."""

import logging
import threading
import time
from collections.abc import Mapping
from typing import Protocol

from opentelemetry import trace

from meridian.adapters.cli.telemetry_settings import TelemetrySettings

logger = logging.getLogger(__name__)


class Queue(Protocol):
    """What waits to go to one address."""

    def shutdown(self) -> None:
        """Send it. It can wait long for a dead address."""


class Telemetry:
    def __init__(self, queues: Mapping[str, Queue] = {}) -> None:
        self._queues = queues

    @classmethod
    def start(cls, settings: TelemetrySettings) -> "Telemetry":
        """With no address, or when the SDK does not start, no span is recorded and no line goes
        out."""
        if not settings.addresses:
            logger.info("Telemetry: off")
            return cls()
        try:
            # imported here: with no address the SDK is not loaded
            from meridian.adapters.cli.trace_export import TraceExport

            traces = TraceExport(settings.addresses)
            queues: dict[str, Queue] = {**traces.queues}
            if settings.logs is not None:
                from meridian.adapters.cli.log_export import LogExport

                queues[settings.logs.name] = logs = LogExport(settings.logs)
                logs.start()
        except Exception as error:  # noqa: BLE001 - `serve` starts without telemetry
            logger.warning(
                "Telemetry: off, the SDK did not start (%s)",
                type(error).__name__,  # its message can hold a key
            )
            return cls()
        trace.set_tracer_provider(traces.provider)
        logger.info("Telemetry: %s", _summary(settings))
        return cls(queues)

    def close(self, seconds: float = 2.0) -> None:
        """Send what is left, for at most `seconds`: all addresses at the same time, because a
        dead one waits. A daemon thread does not hold the end of the process."""
        deadline = time.monotonic() + seconds
        closing = {
            name: threading.Thread(target=queue.shutdown, name=f"close {name}", daemon=True)
            for name, queue in self._queues.items()
        }
        for thread in closing.values():
            thread.start()
        for name, thread in closing.items():
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                logger.warning("%s: not all were sent before the stop", name)


def _summary(settings: TelemetrySettings) -> str:
    def on(value: bool) -> str:
        return "yes" if value else "no"

    return "; ".join(
        f"{a.name} to {a.place} (text: {on(a.text)}"
        + ("" if a.agents_only else f", logs: {on(settings.logs is not None)}")
        + ")"
        for a in settings.addresses
    )
