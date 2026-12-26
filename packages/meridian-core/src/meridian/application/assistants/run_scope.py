"""The run that the current work belongs to, its step and its span (MERIDIAN-247). The scope is a
context variable, so a task has the run of the task that started it."""

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal, Protocol
from uuid import UUID

from opentelemetry import baggage, context
from opentelemetry.util.types import AttributeValue

from meridian.application.assistants.agent_span import AgentSpan, harmless, mark_current_span
from meridian.application.assistants.run_metrics import run_ended
from meridian.application.ports import DocumentRow

__all__ = [
    "LANGFUSE_SESSION",
    "RUN_ID",
    "TRACE_NAME",
    "Projects",
    "RunKind",
    "RunScope",
    "RunSpan",
    "current_run",
    "in_replay",
    "marked_runs",
    "own_run",
    "run_scope",
    "run_step",
]

logger = logging.getLogger(__name__)

type RunKind = Literal["document", "development", "improvement", "replay"]

RUN_ID, _RUN_KIND = "meridian.run.id", "meridian.run.kind"
LANGFUSE_SESSION, TRACE_NAME = "langfuse.session.id", "langfuse.trace.name"


@dataclass(frozen=True)
class RunScope:
    kind: RunKind
    run_id: UUID
    step: str | None = None


_current: ContextVar[RunScope | None] = ContextVar("run_scope", default=None)


def current_run() -> RunScope | None:
    return _current.get()


@contextmanager
def _scope(scope: RunScope) -> Iterator[None]:
    """`scope` for the block; the one before it is back after it."""
    token = _current.set(scope)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def run_step(step: str) -> Iterator[None]:
    """The step of the sessions opened in the block. Outside a run it does nothing."""
    run = _current.get()
    if run is None:
        yield
        return
    with _scope(replace(run, step=step)):
        yield


@contextmanager
def _baggage(entries: Mapping[str, str]) -> Iterator[None]:
    """`entries`, and no other ones, are the OpenTelemetry baggage of the block: a span processor
    of the application copies them to each span that starts in it."""
    token = None
    with harmless():
        own = baggage.clear()  # a run is a trace of its own: nothing of its caller
        for key, value in entries.items():
            own = baggage.set_baggage(key, value, own)
        token = context.attach(own)
    try:
        yield
    finally:
        if token is not None:
            context.detach(token)


@dataclass(frozen=True)
class _Mark:
    kind: RunKind
    entries: Mapping[str, str]


_mark: ContextVar[_Mark | None] = ContextVar("run_mark", default=None)


@contextmanager
def marked_runs(kind: RunKind, entries: Mapping[str, str]) -> Iterator[None]:
    """The runs on a document that start in the block are a part of the caller: their spans are
    below the one that is current and have `kind` in place of their own, and they do not count on
    the metric. `entries` are on each span of them, in place of those of the run with the same
    name."""
    token = _mark.set(_Mark(kind, entries))
    try:
        yield
    finally:
        _mark.reset(token)


def in_replay() -> bool:
    """Whether the current work is in a replay of an improvement."""
    mark = _mark.get()
    return mark is not None and mark.kind == "replay"


class RunSpan:
    def __init__(self, span: AgentSpan) -> None:
        self._span = span
        self.state: str | None = None  #: None until the run has an outcome of its own
        self.error_type: str | None = None

    def ended(self, state: str, error_type: str | None = None) -> None:
        """The state of the run; `failed` gives the span the error status, with no text.
        `error_type`: the class of the error that ended it."""
        self.state, self.error_type = state, error_type
        with harmless():
            self._span.set({"meridian.run.state": state, "error.type": error_type})
            if state == "failed":
                self._span.fail()

    def set(self, attributes: Mapping[str, AttributeValue | None]) -> None:
        """Results of the run: numbers and names, no text of a person or of an agent."""
        with harmless():
            self._span.set(attributes)


class Projects(Protocol):
    """The documents, to find the project of a run."""

    async def document(self, document_id: UUID) -> DocumentRow: ...


async def _place(
    span: AgentSpan, documents: Projects, kind: RunKind, document_id: UUID, name: str
) -> dict[str, str]:
    """What the spans say of the documents of the run: the type of the document in the name of a
    `document` run, and the PRD at the root, which groups the traces of a project in LangFuse.
    It gives the entries that each span below the run gets too: the final name and the PRD."""
    found = {TRACE_NAME: name}
    try:
        document = await documents.document(document_id)
        if kind == "document":
            found[TRACE_NAME] = f"{name} {document.doc_type}"
            span.rename(found[TRACE_NAME])
        while document.parent_id is not None:
            document = await documents.document(document.parent_id)
        if document.doc_type == "prd":
            found[LANGFUSE_SESSION] = str(document.id)
    except Exception as error:  # noqa: BLE001 - the run goes on without them
        logger.warning("A run span has no project: %s", type(error).__name__)
    return found


@asynccontextmanager
async def run_scope(
    documents: Projects,
    kind: RunKind,
    run_id: UUID,
    document_id: UUID,
    name: str,
    attributes: Mapping[str, str] = {},
    *,
    step: str,
) -> AsyncIterator[RunSpan]:
    """The block is the work of the run: it is the current run, with a trace of its own. `name` and
    `attributes` hold no text of a person. The type of the document follows the `name` of a
    `document` run. `step` is the step of the run on its metric, with no id. The span of the
    request that starts a document run gets the run id. With no SDK set up no document is read."""
    mark = _mark.get()

    async def place(span: AgentSpan) -> dict[str, str]:
        found = await _place(span, documents, kind, document_id, name)
        return found if mark is None else found | dict(mark.entries)

    async with _work(
        RunScope(kind, run_id),
        name,
        {"meridian.document.id": str(document_id), **attributes},
        place,
        shown=kind if mark is None else mark.kind,
        root=mark is None,
        step=step if mark is None else None,
    ) as run:
        yield run


@asynccontextmanager
async def own_run(
    kind: RunKind, run_id: UUID, name: str, entries: Mapping[str, str], *, step: str | None = None
) -> AsyncIterator[RunSpan]:
    """The block is work that is on no document of the owner: it is the current run, with a trace
    of its own. `entries` are on its span and on each span below it. With a `step` it counts on
    the metric of the runs."""

    async def place(_: AgentSpan) -> dict[str, str]:
        return {TRACE_NAME: name, **entries}

    async with _work(
        RunScope(kind, run_id), name, {}, place, shown=kind, root=True, step=step
    ) as run:
        yield run


@asynccontextmanager
async def _work(
    scope: RunScope,
    name: str,
    attributes: Mapping[str, str],
    place: Callable[[AgentSpan], Awaitable[dict[str, str]]],
    *,
    shown: RunKind,
    root: bool,
    step: str | None,
) -> AsyncIterator[RunSpan]:
    """The span, the scope and the metric of a run. `shown` is its kind in the telemetry. `place`
    gives the entries for its span and each span below; no span: it is not called. No `step`: no
    metric."""
    started = time.perf_counter()
    ids = {RUN_ID: str(scope.run_id), _RUN_KIND: shown}
    # a development run is named by its press
    if scope.kind != "development" and _current.get() is None:
        mark_current_span({RUN_ID: ids[RUN_ID]})
    span = AgentSpan(
        name,
        {
            **ids,
            "langfuse.observation.type": "chain",
            "gen_ai.operation.name": "invoke_workflow",
            **attributes,
        },
        root=root,
    )
    run, error_type = RunSpan(span), None
    try:
        with _scope(scope), span.current():
            below: AbstractContextManager[None] = nullcontext()
            if span.recording:
                entries = await place(span)
                with harmless():
                    span.set(entries)
                below = _baggage(ids | entries)
            with below:
                yield run
    except Exception as error:
        error_type = type(error).__name__
        with harmless():
            span.set({"error.type": error_type})
            span.fail()
        raise
    finally:
        if step is not None:
            seconds = time.perf_counter() - started
            run_ended(
                span.otel,
                seconds,
                step=step,
                kind=shown,
                state=run.state,
                error_type=error_type or run.error_type,
            )
        span.end()
