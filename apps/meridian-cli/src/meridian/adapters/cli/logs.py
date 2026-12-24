"""The format of each line of `serve`, with the run and the trace that it belongs to
(MERIDIAN-247)."""

import json
import logging
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.trace import format_trace_id

from meridian.application.assistants.run_scope import current_run

logger = logging.getLogger(__name__)

_FORMAT = "MERIDIAN_LOG_FORMAT"
#: What each record has. `color_message` is uvicorn's copy of its message for a terminal.
_NOT_EXTRA = frozenset(vars(logging.makeLogRecord({}))) | {
    "message", "asctime", "color_message", "run_id", "trace_id",
}  # fmt: skip


def set_up_logs(env: Mapping[str, str]) -> None:
    """One handler on the root logger, for the lines of all libraries too."""
    name = env.get(_FORMAT, "").strip() or "text"
    handler = logging.StreamHandler()
    handler.addFilter(RunContext())
    handler.setFormatter(_JsonLine() if name == "json" else _TextLine(logging.BASIC_FORMAT))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    if name not in ("json", "text"):
        logger.warning("%s is not json or text; the format is text", _FORMAT)


class RunContext(logging.Filter):
    """Puts `run_id` and `trace_id` on each record, None when there is none. It is for a handler:
    a logger does not filter the records of its children."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = record.trace_id = None
        with suppress(Exception):  # a line never breaks a run
            if run := current_run():
                record.run_id = str(run.run_id)
            span = trace.get_current_span().get_span_context()
            if span.is_valid:
                record.trace_id = format_trace_id(span.trace_id)
        return True


def extra_fields(record: logging.LogRecord) -> dict[str, object]:
    """The `extra` of the record, in the types that JSON has."""
    return {name: _plain(value) for name, value in vars(record).items() if name not in _NOT_EXTRA}


def _plain(value: object) -> object:
    try:
        plain: object = json.loads(json.dumps(value, default=str, allow_nan=False))
    except (TypeError, ValueError):  # a key that is no text, a ring, NaN
        return str(value)
    return plain


class _TextLine(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        ids = (("run", vars(record)["run_id"]), ("trace", vars(record)["trace_id"]))
        return super().formatMessage(record) + "".join(f" {k}={v}" for k, v in ids if v)


class _JsonLine(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = extra_fields(record) | {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "run_id": vars(record)["run_id"],
            "trace_id": vars(record)["trace_id"],
        }
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line)
