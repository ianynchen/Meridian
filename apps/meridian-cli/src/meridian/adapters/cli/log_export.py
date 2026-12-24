"""The log lines go to the OTEL address, with the OpenTelemetry SDK. Only `Telemetry` imports this
module, and only when `OTEL_LOGS_EXPORTER` is `otlp`."""

import json
import logging
from collections.abc import Sequence
from traceback import TracebackException
from typing import Any

from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.logs import SeverityNumber
from opentelemetry.sdk.logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk.logs.export import (
    BatchLogRecordProcessor,
    LogRecordExporter,
    LogRecordExportResult,
)

from meridian.adapters.cli.logs import RunContext, extra_fields
from meridian.adapters.cli.otlp import OtlpSender, service
from meridian.adapters.cli.telemetry_settings import Address

logger = logging.getLogger(__name__)


class LogExport(logging.Handler):
    """The handler of the root logger that sends each record. The SDK has none of its own. Its
    provider is not the global one: with that one FastAPI sends lines of its own."""

    def __init__(self, address: Address) -> None:
        super().__init__()
        self.addFilter(_no_line_of_the_export)
        self.addFilter(RunContext())
        self._queue = BatchLogRecordProcessor(_Exporter(address))
        self._provider = LoggerProvider(resource=service(), shutdown_on_exit=False)
        self._provider.add_log_record_processor(self._queue)

    def start(self) -> None:
        logging.getLogger().addHandler(self)

    def shutdown(self) -> None:
        logging.getLogger().removeHandler(self)
        self._queue.shutdown()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            fields = extra_fields(record) | {"run_id": vars(record)["run_id"]}
            if record.exc_info and record.exc_info[1]:
                error = TracebackException.from_exception(record.exc_info[1])
                fields["exception.type"] = error.exc_type_str
                fields["exception.message"] = str(error)
                fields["exception.stacktrace"] = "".join(error.format())
            body, attributes = _encodable([record.getMessage(), fields])
            self._provider.get_logger(record.name).emit(
                timestamp=int(record.created * 1e9),
                # 10, 20 ... 50 of `logging` are 5, 9 ... 21 of OpenTelemetry
                severity_number=SeverityNumber(min(record.levelno // 10, 5) * 4 + 1),
                severity_text=record.levelname,
                body=body,
                attributes={k: v for k, v in attributes.items() if v is not None},
            )
        except Exception:  # noqa: BLE001 - as each handler of `logging`: a line never breaks a run
            self.handleError(record)


def _encodable(plain: Any) -> Any:
    """`plain`, in the types of JSON, with "?" for each lone surrogate: the exporter would lose the
    attribute, or for a body the whole batch."""
    return json.loads(json.dumps(plain, ensure_ascii=False).encode("utf-8", "replace"))


def _no_line_of_the_export(record: logging.LogRecord) -> bool:
    """A line about a failed export would be the next export."""
    return record.name != __name__ and record.name.partition(".")[0] != "opentelemetry"


class _Exporter(LogRecordExporter):
    def __init__(self, address: Address) -> None:
        self._sender = OtlpSender(address, OTLPLogExporter)

    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        reason = self._sender.send(batch)
        if reason is None:
            return LogRecordExportResult.SUCCESS
        logger.warning("logs: %d lines were not sent (%s)", len(batch), reason)
        return LogRecordExportResult.FAILURE

    def shutdown(self, timeout_millis: float = 30_000, **_: Any) -> None:
        self._sender.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return True
