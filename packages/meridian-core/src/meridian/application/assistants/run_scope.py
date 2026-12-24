"""The run that the current work belongs to, its step and its span (MERIDIAN-247). The scope is a
context variable, so a task has the run of the task that started it."""

import logging
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.assistants.agent_span import AGENT_SPANS, AgentSpan, harmless
from meridian.application.authoring.reads import DocumentView

__all__ = [
    "AGENT_SPANS",
    "RUN_ATTRIBUTES",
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

_RUN_ID, _RUN_KIND, _PROJECT = "meridian.run.id", "meridian.run.kind", "langfuse.session.id"
#: The attributes of a run span that each span below it gets too.
RUN_ATTRIBUTES = (_RUN_ID, _RUN_KIND, _PROJECT)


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


class RunSpan:
    def __init__(self, span: AgentSpan) -> None:
        self._span = span

    def ended(self, state: str) -> None:
        """The state of the run; `failed` gives the span the error status, with no text."""
        with harmless():
            self._span.set({"meridian.run.state": state})
            if state == "failed":
                self._span.fail()


class Projects(Protocol):
    """The documents, to find the project of a run."""

    async def document_view(self, document_id: UUID) -> DocumentView: ...


async def _place(
    span: AgentSpan, documents: Projects, kind: RunKind, document_id: UUID, name: str
) -> None:
    """What the span says of the documents of its run: the type of the document in the name of a
    `document` run, and the PRD at the root, which groups the traces of a project in LangFuse."""
    try:
        document = (await documents.document_view(document_id)).document
        if kind == "document":
            span.rename(f"{name} {document.doc_type}")
        while document.parent_id is not None:
            document = (await documents.document_view(document.parent_id)).document
        if document.doc_type == "prd":
            span.set({_PROJECT: str(document.id)})
    except Exception as error:  # noqa: BLE001 - the run goes on without them
        logger.warning("A run span has no project: %s", type(error).__name__)


@asynccontextmanager
async def run_scope(
    documents: Projects,
    kind: RunKind,
    run_id: UUID,
    document_id: UUID,
    name: str,
    attributes: Mapping[str, str] = {},
) -> AsyncIterator[RunSpan]:
    """The block is the work of the run: it is the current run, with a trace of its own. `name` and
    `attributes` hold no text of a person. The type of the document follows the `name` of a
    `document` run. With no SDK set up no document is read."""
    span = AgentSpan(
        name,
        {
            _RUN_ID: str(run_id),
            _RUN_KIND: kind,
            "meridian.document.id": str(document_id),
            "langfuse.observation.type": "chain",
            **attributes,
        },
        root=True,
    )
    try:
        with _scope(RunScope(kind, run_id)), span.current():
            if span.recording:
                await _place(span, documents, kind, document_id, name)
            yield RunSpan(span)
    except Exception as error:
        with harmless():
            span.set({"error.type": type(error).__name__})
            span.fail()
        raise
    finally:
        span.end()
