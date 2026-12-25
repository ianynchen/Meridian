"""The run that the current work belongs to, its step and its span (MERIDIAN-247). The scope is a
context variable, so a task has the run of the task that started it."""

import logging
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal, Protocol
from uuid import UUID

from opentelemetry import baggage, context

from meridian.application.assistants.agent_span import AgentSpan, harmless, mark_current_span
from meridian.application.assistants.run_metrics import run_ended
from meridian.application.ports import DocumentRow

__all__ = [
    "RUN_ID",
    "Projects",
    "RunKind",
    "RunScope",
    "RunSpan",
    "current_run",
    "run_scope",
    "run_step",
]

logger = logging.getLogger(__name__)

type RunKind = Literal["document", "development"]

RUN_ID, _RUN_KIND, _PROJECT = "meridian.run.id", "meridian.run.kind", "langfuse.session.id"
_TRACE_NAME = "langfuse.trace.name"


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


class RunSpan:
    def __init__(self, span: AgentSpan) -> None:
        self._span = span
        self.state: str | None = None  #: None until the run has an outcome of its own

    def ended(self, state: str) -> None:
        """The state of the run; `failed` gives the span the error status, with no text."""
        self.state = state
        with harmless():
            self._span.set({"meridian.run.state": state})
            if state == "failed":
                self._span.fail()


class Projects(Protocol):
    """The documents, to find the project of a run."""

    async def document(self, document_id: UUID) -> DocumentRow: ...


async def _place(
    span: AgentSpan, documents: Projects, kind: RunKind, document_id: UUID, name: str
) -> dict[str, str]:
    """What the span says of the documents of its run: the type of the document in the name of a
    `document` run, and the PRD at the root, which groups the traces of a project in LangFuse.
    It gives the entries that each span below the run gets too: the final name and the PRD."""
    found = {_TRACE_NAME: name}
    try:
        document = await documents.document(document_id)
        if kind == "document":
            found[_TRACE_NAME] = f"{name} {document.doc_type}"
            span.rename(found[_TRACE_NAME])
        while document.parent_id is not None:
            document = await documents.document(document.parent_id)
        if document.doc_type == "prd":
            found[_PROJECT] = str(document.id)
    except Exception as error:  # noqa: BLE001 - the run goes on without them
        logger.warning("A run span has no project: %s", type(error).__name__)
    with harmless():
        span.set(found)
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
    started = time.perf_counter()
    ids = {RUN_ID: str(run_id), _RUN_KIND: kind}
    if kind == "document" and _current.get() is None:  # a development run is named by its press
        mark_current_span({RUN_ID: ids[RUN_ID]})
    span = AgentSpan(
        name,
        {
            **ids,
            "meridian.document.id": str(document_id),
            "langfuse.observation.type": "chain",
            "gen_ai.operation.name": "invoke_workflow",
            **attributes,
        },
        root=True,
    )
    run, error_type = RunSpan(span), None
    try:
        with _scope(RunScope(kind, run_id)), span.current():
            below: AbstractContextManager[None] = nullcontext()
            if span.recording:
                below = _baggage(ids | await _place(span, documents, kind, document_id, name))
            with below:
                yield run
    except Exception as error:
        error_type = type(error).__name__
        with harmless():
            span.set({"error.type": error_type})
            span.fail()
        raise
    finally:
        seconds = time.perf_counter() - started
        run_ended(span.otel, seconds, step=step, kind=kind, state=run.state, error_type=error_type)
        span.end()
