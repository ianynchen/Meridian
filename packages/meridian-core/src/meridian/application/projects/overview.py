"""All projects with their progress (projects dashboard design, sections 3 to 6): the reads, the
order of the page, and what a dependency says. The rules of the progress are in `progress`."""

import asyncio
import logging
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from meridian.application.authoring.reads import DocumentReads
from meridian.application.development.standing import Standing
from meridian.application.ports import RunRow, SystemRow
from meridian.application.projects.ports import (
    Mark,
    ProjectRow,
    ProjectStore,
    StoredDocument,
    TddContent,
)
from meridian.application.projects.progress import Facts, Progress, State, progress
from meridian.application.projects.stored import by_project, components, doc_fact, ratified_system
from meridian.application.projects.system import ProjectSystem, SystemNames, root_of, system_of

logger = logging.getLogger(__name__)

NOT_READ = "progress not read"
_STANDINGS = 4  # work queues that are read at the same time
_ORDER: tuple[State, ...] = ("in_progress", "not_started", "done", "stopped")


class WorkingRuns(Protocol):
    async def running_runs(self) -> list[RunRow]: ...


class Queues(Protocol):
    async def standing(self, tdd_id: UUID) -> Standing | None: ...

    def refresh_tickets_soon(self, tdd_ids: Sequence[UUID]) -> None: ...


@dataclass(frozen=True)
class Need:
    """A project that this one needs; `not_complete`: why it is not complete, or None."""

    id: UUID
    title: str
    state: State
    not_complete: str | None


@dataclass(frozen=True)
class Warned:
    """A needed project that is not complete. The line is its title, then `text`."""

    id: UUID
    title: str
    text: str


@dataclass(frozen=True)
class ProjectLink:
    id: UUID
    title: str


@dataclass(frozen=True)
class MarkView:
    kind: Mark
    by: str
    at: datetime


@dataclass(frozen=True)
class ProjectView:
    """`error`: the progress could not be read, and `progress` holds nothing but the state."""

    id: UUID
    title: str
    system: ProjectSystem
    progress: Progress
    needs: tuple[Need, ...]
    needed_by: tuple[ProjectLink, ...]
    mark: MarkView | None
    error: str | None


@dataclass(frozen=True)
class _Read:
    """The parts that all projects have."""

    rows: Mapping[UUID, ProjectRow]
    documents: Mapping[UUID, list[StoredDocument]]  # of each project, the PRD first
    contents: Mapping[UUID, list[TddContent]]
    running: frozenset[UUID]
    systems: Sequence[SystemRow]
    pairs: Sequence[tuple[UUID, UUID]]


@dataclass(frozen=True)
class _Reading:
    progress: Progress
    error: str | None = None


def counts(views: Iterable[ProjectView]) -> dict[str, int]:
    """The projects in each state, those that wait for the owner, and those ready to start."""
    found = [v.progress for v in views]
    states = Counter(p.state for p in found)
    return {
        **{state: states[state] for state in _ORDER},
        "waits": sum(p.waiting > 0 for p in found),
        "ready": sum(p.ready is not None for p in found),
    }


class ProjectsOverview:
    def __init__(
        self,
        store: ProjectStore,
        reads: DocumentReads,
        runs: WorkingRuns,
        names: SystemNames,
        development: Queues,
    ) -> None:
        self._store = store
        self._reads = reads
        self._runs = runs
        self._names = names
        self._development = development
        self._slots = asyncio.Semaphore(_STANDINGS)

    async def all(self) -> list[ProjectView]:
        """Every project, in the order of the page."""
        read = await self._read(await self._store.dependencies())
        return await self._views(read, list(read.rows))

    async def one(self, project_id: UUID) -> ProjectView:
        """Raises `LookupError` for a document that is no root PRD."""
        read = await self._read(await self._store.dependencies())
        if project_id not in read.rows:
            raise LookupError(f"no project {project_id}")
        [view] = await self._views(read, [project_id])
        return view

    async def of_system(self, system_id: UUID) -> list[ProjectView]:
        read = await self._read(await self._store.dependencies())
        return await self._views(read, [i for i in read.rows if _system(read, i).id == system_id])

    async def warnings(self, document_id: UUID) -> list[Warned]:
        """What the owner must know before coding starts: one for each project that the
        document's project needs and that is not complete."""
        root = await root_of(self._reads, document_id)
        pairs = await self._store.dependencies()
        if not any(project == root.id for project, _ in pairs):
            return []
        read = await self._read(pairs)
        needed = [n for project, n in pairs if project == root.id and n in read.rows]
        return [
            Warned(
                n.id,
                n.title,
                f"was {n.not_complete}."
                if n.state == "stopped"
                else f"is not complete: {n.not_complete}.",
            )
            for n in _needs(read, root.id, await self._progress(read, needed))
            if n.not_complete is not None
        ]

    async def _read(self, pairs: Sequence[tuple[UUID, UUID]]) -> _Read:
        rows = {r.id: r for r in await self._store.projects()}
        stored = await self._store.facts()
        documents = by_project(stored)
        contents: dict[UUID, list[TddContent]] = {}
        for content in stored.contents:
            contents.setdefault(content.tdd_id, []).append(content)
        return _Read(
            # a project that began between the two reads comes with the next one
            {i: row for i, row in rows.items() if i in documents},
            documents,
            contents,
            frozenset(r.document_id for r in await self._runs.running_runs()),
            await self._names.systems(),
            pairs,
        )

    async def _views(self, read: _Read, ids: Sequence[UUID]) -> list[ProjectView]:
        needed = [n for project, n in read.pairs if project in ids and n in read.rows]
        found = await self._progress(read, list(dict.fromkeys([*ids, *needed])))
        return sorted((_view(read, i, found) for i in ids), key=_place)

    async def _progress(self, read: _Read, ids: Sequence[UUID]) -> dict[UUID, _Reading]:
        """It waits for no tracker: the tickets of `ids` are read again in the background, for the
        next read."""
        found = await asyncio.gather(*(self._one(read, i) for i in ids))
        open_ = [d for i in ids if not read.rows[i].mark for d in read.documents[i]]
        self._development.refresh_tickets_soon([d.id for d in open_ if d.queued])
        return dict(zip(ids, found, strict=True))

    async def _one(self, read: _Read, project_id: UUID) -> _Reading:
        mark = read.rows[project_id].mark
        try:
            return _Reading(progress(await self._facts(read, project_id, mark)))
        except Exception:  # one project that is not read must not hide the others
            logger.exception("the progress of project %s was not read", project_id)
            return _Reading(_not_read(mark), NOT_READ)

    async def _facts(self, read: _Read, project_id: UUID, mark: Mark | None) -> Facts:
        documents = read.documents[project_id]
        tdd = next((d for d in documents if d.doc_type == "tdd"), None)
        standing = None
        if tdd is not None and tdd.queued:
            async with self._slots:
                standing = await self._development.standing(tdd.id)
        return Facts(
            documents=tuple(doc_fact(d, d.id in read.running) for d in documents),
            components=None if tdd is None else components(read.contents.get(tdd.id, ())),
            standing=standing,
            mark=mark,
        )


def _system(read: _Read, project_id: UUID) -> ProjectSystem:
    named = [ratified_system(read.contents.get(d.id, ())) for d in read.documents[project_id]]
    return system_of(named, read.rows[project_id].system_id, read.systems)


def _not_read(mark: Mark | None) -> Progress:
    return Progress(
        state=mark or "in_progress", stages=(), where=(), more=0, waits=(), waiting=0, ready=None,
        agent_working=False, paused=False, orders_done=0, orders=0, by_component=(),
        not_complete=None if mark == "done" else "stopped" if mark else "its progress was not read",
    )  # fmt: skip


def _needs(read: _Read, project_id: UUID, found: Mapping[UUID, _Reading]) -> tuple[Need, ...]:
    needs = [
        Need(n, read.documents[n][0].title, found[n].progress.state, found[n].progress.not_complete)
        for project, n in read.pairs
        if project == project_id and n in found
    ]
    return tuple(sorted(needs, key=lambda n: n.title.casefold()))


def _view(read: _Read, project_id: UUID, found: Mapping[UUID, _Reading]) -> ProjectView:
    row, reading = read.rows[project_id], found[project_id]
    mark = None
    if row.mark is not None and row.marked_by is not None and row.marked_at is not None:
        mark = MarkView(row.mark, row.marked_by, row.marked_at)
    by = [
        ProjectLink(project, read.documents[project][0].title)
        for project, needed in read.pairs
        if needed == project_id and project in read.rows
    ]
    return ProjectView(
        id=project_id,
        title=read.documents[project_id][0].title,
        system=_system(read, project_id),
        progress=reading.progress,
        needs=_needs(read, project_id, found),
        needed_by=tuple(sorted(by, key=lambda p: p.title.casefold())),
        mark=mark,
        error=reading.error,
    )


def _place(view: ProjectView) -> tuple[bool, str, int]:
    """The systems by name, "Not known yet" last; in a system: waits for the owner, ready to
    start, then by the state."""
    p, name = view.progress, view.system.name
    rank = 0 if p.waiting else 1 if p.ready else 2 + _ORDER.index(p.state)
    return name is None, (name or "").casefold(), rank
