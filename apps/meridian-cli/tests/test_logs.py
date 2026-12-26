"""Each line of `serve` has one format, with the run and the trace that it belongs to."""

import asyncio
import io
import json
import logging
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import format_trace_id

from meridian.adapters.cli import logs
from meridian.adapters.cli.logs import set_up_logs
from meridian.adapters.cli.serve import _embedder, _uvicorn_server
from meridian.adapters.store import MeridianStore
from meridian.application.assistants.run_scope import run_scope

UVICORN = ("uvicorn", "uvicorn.error", "uvicorn.access")


@contextmanager
def lines_of_serve(env: dict[str, str]) -> Iterator[io.StringIO]:
    """What `serve` writes, in a process with no log set-up, as at its start. No fixture: pytest
    puts its own handlers on the root logger after the fixtures."""
    root = logging.getLogger()
    loggers = [root, *map(logging.getLogger, [*UVICORN, "yoyo"])]
    before = [(each, each.handlers[:], each.level, each.propagate) for each in loggers]
    for each in loggers:
        each.handlers[:], each.propagate = [], True
        each.setLevel(logging.NOTSET)
    written = io.StringIO()
    try:
        with redirect_stderr(written):
            set_up_logs(env)
            yield written
    finally:
        logging.captureWarnings(False)
        for each, handlers, level, propagate in before:
            each.handlers[:], each.propagate = handlers, propagate
            each.setLevel(level)


def json_line(stderr: io.StringIO) -> dict[str, object]:
    [line] = stderr.getvalue().splitlines()
    fields: dict[str, object] = json.loads(line)
    return fields


async def log_in_a_run(run_id: UUID) -> None:
    async with run_scope(SimpleNamespace(), "document", run_id, uuid4(), "draft", step="draft"):  # type: ignore[arg-type]
        logging.getLogger("meridian.x").info("hello")


@pytest.mark.parametrize("env", [{}, {"MERIDIAN_LOG_FORMAT": "text"}, {"MERIDIAN_LOG_FORMAT": ""}])
async def test_a_text_line_ends_with_its_run_and_its_trace(env: dict[str, str]) -> None:
    with lines_of_serve(env) as stderr:
        logging.getLogger("meridian.x").info("hello")
        run_id = uuid4()
        await log_in_a_run(run_id)
        with TracerProvider().get_tracer("t").start_as_current_span("s") as span:
            trace_id = format_trace_id(span.get_span_context().trace_id)
            try:
                raise LookupError("why")
            except LookupError:
                logging.getLogger("meridian.x").exception("failed")
        lines = stderr.getvalue().splitlines()
        assert lines[:2] == ["INFO:meridian.x:hello", f"INFO:meridian.x:hello run={run_id}"]
        assert lines[2] == f"ERROR:meridian.x:failed trace={trace_id}"
        assert lines[3].startswith("Traceback") and lines[-1] == "LookupError: why"


async def test_a_line_in_a_traced_run_has_both() -> None:
    with lines_of_serve({}) as stderr:
        run_id = uuid4()
        async with run_scope(SimpleNamespace(), "document", run_id, uuid4(), "draft", step="draft"):  # type: ignore[arg-type]
            with TracerProvider().get_tracer("t").start_as_current_span("s") as span:
                logging.getLogger("meridian.x").info("hello")
        trace_id = format_trace_id(span.get_span_context().trace_id)
        assert stderr.getvalue() == f"INFO:meridian.x:hello run={run_id} trace={trace_id}\n"


async def test_a_json_line_has_the_run_and_the_fields_of_the_turn_line() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        before = datetime.now(UTC)
        run_id = uuid4()
        extra = {"session_id": "s1", "duration_s": 1.5, "tokens_input": 7, "cost_usd": None}
        async with run_scope(SimpleNamespace(), "document", run_id, uuid4(), "draft", step="draft"):  # type: ignore[arg-type]
            with TracerProvider().get_tracer("t").start_as_current_span("s") as span:
                logging.getLogger("tradewind").info("turn %s\nended", "t1", extra=extra)
        line = json_line(stderr)
        time = datetime.fromisoformat(str(line.pop("time")))
        assert time.utcoffset() is not None and before <= time <= datetime.now(UTC)
        assert line == {
            "level": "INFO",
            "logger": "tradewind",
            "message": "turn t1\nended",
            "run_id": str(run_id),
            "trace_id": format_trace_id(span.get_span_context().trace_id),
            **extra,
        }


def test_a_json_line_outside_a_run_has_no_ids_and_has_the_stack_trace() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        try:
            raise LookupError("why")
        except LookupError:
            logging.getLogger("x").exception("failed")
        line = json_line(stderr)
        assert (line["run_id"], line["trace_id"], line["level"]) == (None, None, "ERROR")
        error = str(line["error"])
        assert error.startswith("Traceback") and error.endswith("LookupError: why")


def test_an_extra_that_json_cannot_hold_is_text() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        ring: list[object] = []
        ring.append(ring)
        one = uuid4()
        extra = {"id": one, "ids": [one], "nan": float("nan"), "keys": {(1, 2): 3}, "ring": ring}
        logging.getLogger("x").info("hello", extra=extra)
        line = json_line(stderr)
        assert {name: line[name] for name in extra} == {
            "id": str(one),
            "ids": [str(one)],
            "nan": "nan",
            "keys": "{(1, 2): 3}",
            "ring": "[[...]]",
        }


def test_another_format_is_one_warning_and_text() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "xml"}) as stderr:
        logging.getLogger("x").info("hello")
        warning, line = stderr.getvalue().splitlines()
        assert warning.startswith("WARNING:meridian.adapters.cli.logs:MERIDIAN_LOG_FORMAT")
        assert line == "INFO:x:hello"


def test_a_failure_of_the_ids_keeps_the_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> None:
        raise RuntimeError

    with lines_of_serve({}) as stderr:
        monkeypatch.setattr(logs, "current_run", broken)
        logging.getLogger("x").info("hello")
        assert stderr.getvalue() == "INFO:x:hello\n"


async def test_a_failure_of_the_format_does_not_reach_the_caller() -> None:
    class Bad:
        def __str__(self) -> str:
            raise RuntimeError

    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        logging.getLogger("x").info("hello", extra={"bad": Bad()})
    assert "--- Logging error ---" in stderr.getvalue()


def test_the_debug_lines_stay_quiet() -> None:
    with lines_of_serve({}) as stderr:
        logging.getLogger("httpx").debug("quiet")
        assert stderr.getvalue() == ""


async def test_the_lines_of_uvicorn_have_the_same_format_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = FastAPI()

    @app.get("/broken")
    async def broken() -> None:
        raise LookupError("why")

    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        await serve_two_requests(app)
        lines = [json.loads(line) for line in stderr.getvalue().splitlines()]
        access = [line for line in lines if line["logger"] == "uvicorn.access"]
        assert [line["message"].partition(" - ")[2] for line in access] == [
            '"GET /openapi.json HTTP/1.1" 200',
            '"GET /broken HTTP/1.1" 500',
        ]
        [error] = [line for line in lines if line["level"] == "ERROR"]
        assert error["logger"] == "uvicorn.error" and error["error"].endswith("LookupError: why")
        assert not any("color_message" in line for line in lines)
        assert capsys.readouterr().out == ""


async def serve_two_requests(app: FastAPI) -> None:
    server = _uvicorn_server(app, "127.0.0.1", 0)
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
        assert (await client.get("/openapi.json")).status_code == 200
        assert (await client.get("/broken")).status_code == 500
    server.should_exit = True
    await serving


FAKE_LIBRARY = """
import logging, sys

def logger(name, *, handler=None, level=logging.NOTSET, propagate=False):
    made = logging.getLogger("fakelib." + name)
    made.propagate, made.level = propagate, level
    if handler:
        made.addHandler(handler)
    return made

class LaterFile(logging.StreamHandler):  # as torch's trace: no stream until it is needed
    def __init__(self):
        super().__init__()
        self.stream = None
    def emit(self, record): ...

class Stderr(logging.Handler):  # as torch's: no StreamHandler
    stream = property(lambda self: sys.stderr)
    def emit(self, record):
        self.stream.write("raw " + record.getMessage())

LOUD = [
    logger("twice", handler=logging.StreamHandler(), level=logging.WARNING, propagate=True),
    logger("raw", handler=logging.StreamHandler(sys.stdout), level=logging.WARNING),
    logger("raw.child", handler=Stderr()),
]
QUIET = [
    logger("silent", level=logging.DEBUG),
    logger("null", handler=logging.NullHandler(), level=logging.DEBUG),
    logger("trace", handler=LaterFile(), level=logging.DEBUG),
]

class SentenceTransformer:
    def __init__(self, *_args, **_options):
        self.log("load")
    def encode(self, texts, **_options):
        self.log("encode")
        return [[0.0] * 1024 for _ in texts]
    def log(self, message):
        for each in LOUD + QUIET:
            each.info("too loud")
        for each in LOUD:
            each.warning(message)
"""


async def test_the_lines_of_a_model_library_have_the_same_format_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "sentence_transformers.py").write_text(FAKE_LIBRARY)
    monkeypatch.syspath_prepend(tmp_path)
    with monkeypatch.context() as patch, lines_of_serve({}) as stderr:
        patch.delitem(sys.modules, "sentence_transformers", raising=False)
        await _embedder().embed(["a text"])
        sys.modules.pop("sentence_transformers")
    assert stderr.getvalue().splitlines() == [
        f"WARNING:fakelib.{name}:{message}"
        for message in ("load", "encode")
        for name in ("twice", "raw", "raw.child")
    ]
    assert capsys.readouterr().out == ""


def test_a_json_line_starts_with_the_fixed_fields_and_they_win() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        logging.getLogger("x").info("hello", extra={"a": 1, "level": "mine", "time": "mine"})
    line = json_line(stderr)
    assert list(line) == ["time", "level", "logger", "message", "run_id", "trace_id", "a"]
    assert line["level"] == "INFO" and line["time"] != "mine"


def test_a_json_line_has_the_stack_that_was_asked_for() -> None:
    with lines_of_serve({"MERIDIAN_LOG_FORMAT": "json"}) as stderr:
        logging.getLogger("x").info("hello", stack_info=True)
    line = json_line(stderr)
    assert str(line["stack"]).startswith("Stack (most recent call last)") and "error" not in line


def test_a_python_warning_is_a_line_of_the_log() -> None:
    with lines_of_serve({}) as stderr, warnings.catch_warnings():
        warnings.simplefilter("always")
        with TracerProvider().get_tracer("t").start_as_current_span("s"):
            warnings.warn("old", stacklevel=1)
    lines = stderr.getvalue().splitlines()
    assert lines[0].startswith("WARNING:py.warnings:") and "UserWarning: old" in lines[0]
    assert " trace=" in lines[-1] and lines[-1].strip().startswith("warnings.warn(")


async def test_a_new_schema_is_one_line_and_not_one_for_each_migration(
    test_dsn: str, scratch_schema: str
) -> None:
    """An improvement makes about 200 schemas."""
    store = MeridianStore(test_dsn, scratch_schema)
    try:
        with lines_of_serve({}) as stderr:
            await store.apply_migrations()
            await store.apply_migrations()  # nothing to do, so no line
    finally:
        await store.aclose()
    [line] = stderr.getvalue().splitlines()
    assert line.startswith("INFO:meridian.adapters.store.store:Applied ")
    assert scratch_schema in line
