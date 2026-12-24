"""The run that the current work belongs to, and its step (MERIDIAN-247). It is a context
variable, so a task has the run of the task that started it."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

type RunKind = Literal["document", "development"]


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
