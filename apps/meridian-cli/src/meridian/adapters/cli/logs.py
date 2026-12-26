"""The format of each line of `serve`, with the run and the trace that it belongs to
(MERIDIAN-247)."""

import json
import logging
import sys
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
    """One handler on the root logger, for the lines of all libraries and the warnings of Python.
    `setup_telemetry` adds its handler after it, so the lines that go out have the run id too."""
    name = env.get(_FORMAT, "").strip() or "text"
    handler = logging.StreamHandler()
    handler.addFilter(RunContext())
    handler.setFormatter(_JsonLine() if name == "json" else _TextLine(logging.BASIC_FORMAT))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.captureWarnings(True)
    # three lines for each migration, and an improvement makes about 200 schemas; the store has a line
    logging.getLogger("yoyo").setLevel(logging.WARNING)
    if name not in ("json", "text"):
        logger.warning("%s is not json or text; the format is text", _FORMAT)


def take_over_library_logs() -> None:
    """For after the import of a library that writes its lines to the terminal itself: they go to
    the root logger, once. The levels stay, and a logger with no such handler stays as it is: a
    library can keep its lines back on purpose."""
    for library in list(logging.root.manager.loggerDict.values()):
        if not isinstance(library, logging.Logger):
            continue
        for handler in library.handlers[:]:
            # not by its class: the one of torch is no StreamHandler
            if getattr(handler, "stream", None) in (sys.stdout, sys.stderr):
                library.removeHandler(handler)
                library.propagate = True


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
        # a warning of Python ends with a line break
        return super().formatMessage(record).rstrip("\n") + "".join(
            f" {k}={v}" for k, v in ids if v
        )


class _JsonLine(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fixed: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "run_id": vars(record)["run_id"],
            "trace_id": vars(record)["trace_id"],
        }
        line = fixed | extra_fields(record) | fixed
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        if record.stack_info:
            line["stack"] = self.formatStack(record.stack_info)
        return json.dumps(line)
