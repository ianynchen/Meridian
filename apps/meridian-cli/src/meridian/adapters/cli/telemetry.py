"""The start of the telemetry of `serve`: Tradewind sends it, and this reads Meridian's switches,
says which text goes out and measures the machine and the prompts in use."""

import logging
import os
from collections.abc import Mapping

from opentelemetry import metrics
from tradewind import Telemetry, setup_telemetry

from meridian.adapters.cli.logs import take_over_library_logs
from meridian.application.assistants.prompt_metrics import measure_prompts
from meridian.application.assistants.prompts import active_prompts

logger = logging.getLogger(__name__)

_OTEL_TEXT, _LANGFUSE_TEXT = "MERIDIAN_OTEL_TEXT", "MERIDIAN_LANGFUSE_TEXT"


def start_telemetry(env: Mapping[str, str]) -> Telemetry:
    """Call it after `set_up_logs`; the caller closes what it gives."""
    if env.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        # the first package that measures reads this, for the whole process: the stable names
        # (`db.query.text`, `http.client.request.duration`) of the system spans
        os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http,database")
    no_metrics = metrics.get_meter_provider()
    httpx_logger = logging.getLogger("httpx")
    httpx_level = httpx_logger.level
    telemetry = setup_telemetry(
        service_name=env.get("OTEL_SERVICE_NAME") or "meridian",
        otel_text=env.get(_OTEL_TEXT) == "1",
        langfuse_text=env.get(_LANGFUSE_TEXT) == "1",
    )
    # the import of LangFuse sets this level and adds a handler of its own
    httpx_logger.setLevel(httpx_level)
    take_over_library_logs()
    _name_the_text(env, telemetry)
    if metrics.get_meter_provider() is not no_metrics:  # the setup set one: metrics go out
        _measure_the_machine()
        measure_prompts(active_prompts)
    return telemetry


def _name_the_text(env: Mapping[str, str], telemetry: Telemetry) -> None:
    switches = (_OTEL_TEXT, _LANGFUSE_TEXT)
    for name in switches:
        if env.get(name, "") not in ("", "0", "1"):
            logger.warning("%s is not 1; only 1 switches it on", name)
    if telemetry.text:
        on = ", ".join(name for name in switches if env.get(name) == "1")
        logger.info("text goes out: %s", on)


def _measure_the_machine() -> None:
    """The load of the machine, which has that of the agents, and of this process."""
    memory = ["used", "free"]
    try:
        # imported here: it loads only when metrics go out
        from opentelemetry.instrumentation.system_metrics import SystemMetricsInstrumentor

        SystemMetricsInstrumentor(
            config={
                "system.cpu.utilization": ["idle", "user", "system"],
                "system.memory.usage": memory,
                "system.memory.utilization": memory,
                "process.cpu.utilization": None,
                "process.memory.usage": None,
            }
        ).instrument()
    except Exception as error:  # noqa: BLE001 - `serve` goes on without these numbers
        logger.warning("The machine is not measured: %s", type(error).__name__)
