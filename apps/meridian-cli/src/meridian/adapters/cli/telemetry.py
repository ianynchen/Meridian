"""The telemetry of `serve`: on from its start to its end, when an address is set (MERIDIAN-247)."""

import logging
from typing import TYPE_CHECKING

from opentelemetry import trace

from meridian.adapters.cli.telemetry_settings import TelemetrySettings

if TYPE_CHECKING:
    from meridian.adapters.cli.trace_export import TraceExport

logger = logging.getLogger(__name__)


class Telemetry:
    def __init__(self, export: "TraceExport | None" = None) -> None:
        self._export = export

    @classmethod
    def start(cls, settings: TelemetrySettings) -> "Telemetry":
        """With no address, or when the SDK does not start, no span is recorded."""
        if not settings.addresses:
            logger.info("Telemetry: off")
            return cls()
        try:
            # imported here: with no address the SDK is not loaded
            from meridian.adapters.cli.trace_export import TraceExport

            export = TraceExport(settings.addresses)
        except Exception as error:  # noqa: BLE001 - `serve` starts without traces
            logger.warning(
                "Telemetry: off, the SDK did not start (%s)",
                type(error).__name__,  # its message can hold a key
            )
            return cls()
        trace.set_tracer_provider(export.provider)
        logger.info("Telemetry: %s", _summary(settings))
        return cls(export)

    def close(self, seconds: float = 2.0) -> None:
        """Send what is left, for at most `seconds`."""
        if self._export is not None:
            self._export.close(seconds)


def _summary(settings: TelemetrySettings) -> str:
    def on(value: bool) -> str:
        return "yes" if value else "no"

    return "; ".join(
        f"{a.name} to {a.place} (text: {on(a.text)}"
        + ("" if a.agents_only else f", logs: {on(settings.logs)}")
        + ")"
        for a in settings.addresses
    )
