"""The store of the development runs: one `dev_run` for each work order that a coding agent works
on, and its append-only `dev_event` trail."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.docmodel.queue import Tier
from meridian.application.ports import Json

RunState = Literal[
    "waiting", "coding", "coded", "stopped", "failed", "interrupted", "merged", "closed"
]
EventKind = Literal[
    "started", "commit", "refused", "coded", "stopped", "failed", "interrupted", "again"
]


@dataclass(frozen=True)
class NewRun:
    """What the caller knows when the run starts; `tier` is both `tier_start` and `tier_now`."""

    plan_id: UUID
    plan_revision_id: UUID
    component: str
    work_order: str
    title: str
    repo_id: UUID
    branch: str
    base_ref: str
    tier: Tier


@dataclass(frozen=True)
class NewEvent:
    actor: str
    kind: EventKind
    sha: str | None = None
    detail: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DevRunRow:
    id: UUID
    tdd_id: UUID
    plan_id: UUID
    plan_revision_id: UUID
    component: str
    work_order: str
    title: str
    repo_id: UUID
    branch: str
    base_ref: str
    base_sha: str | None
    head_sha: str | None
    state: RunState
    tier_start: Tier
    tier_now: Tier
    session_id: str | None
    report: Json
    gap_document_id: UUID | None
    gap_thread_id: UUID | None
    stop_reason: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class DevEventRow:
    id: int
    run_id: UUID
    at: datetime
    actor: str
    kind: EventKind
    sha: str | None
    detail: Mapping[str, object]


@dataclass(frozen=True)
class DevQueueRow:
    tdd_id: UUID
    started_from_wave: int
    paused: bool


class DevelopmentStore(Protocol):
    async def start_development(
        self, tdd_id: UUID, wave: int, runs: Sequence[NewRun], event: NewEvent | None = None
    ) -> list[DevRunRow]:
        """One transaction: the queue row (made, or unpaused with its first wave kept) and a
        `waiting` run for each work order with no active run, with `event` on each run that it
        makes. Returns the active run of each work order, so a second call makes no second
        run and no second event."""
        ...

    async def dev_queue(self, tdd_id: UUID) -> DevQueueRow | None: ...

    async def started_queues(self) -> list[DevQueueRow]: ...

    async def set_paused(self, tdd_id: UUID, paused: bool) -> None: ...

    async def dev_runs(self, tdd_id: UUID) -> list[DevRunRow]: ...

    async def dev_run(self, run_id: UUID) -> DevRunRow | None: ...

    async def take_waiting(self, parallel: int) -> DevRunRow | None:
        """The oldest `waiting` run of a queue that is not paused becomes `coding`, when fewer
        than `parallel` runs (of all queues) are `coding`. Two callers never take one run or
        pass the limit."""
        ...

    async def change_run(
        self, run_id: UUID, expect: RunState, state: RunState, event: NewEvent, **fields: object
    ) -> bool:
        """The state, `fields` (a fixed set of columns; another name is a `ValueError`) and the
        event in one transaction. False when the state is not `expect`."""
        ...

    async def add_event(self, run_id: UUID, event: NewEvent) -> None: ...

    async def dev_events(self, run_id: UUID) -> list[DevEventRow]: ...

    async def interrupt_runs(self, reason: str) -> int:
        """Each `coding` run becomes `interrupted`, with an event; returns how many."""
        ...

    async def lock_development(self) -> Callable[[], Awaitable[None]] | None:
        """Take the development lock of this store, held until the release that it returns;
        None when another process holds it."""
        ...
