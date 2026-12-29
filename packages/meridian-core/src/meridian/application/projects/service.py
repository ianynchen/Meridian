"""The acts of a person on a project; `overview` has the reads."""

from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from typing import Protocol
from uuid import UUID

from binnacle_core import Actor

from meridian.application.authoring.reads import DocumentReads
from meridian.application.development.service import DevelopmentRefused
from meridian.application.identity import require_human
from meridian.application.ports import DocumentRow, NewDocument, RunRow
from meridian.application.projects.overview import ProjectsOverview, Queues, WorkingRuns
from meridian.application.projects.ports import Circle, Mark, NewProject, ProjectStore
from meridian.application.projects.system import ProjectSystems, project_documents, root_of
from meridian.application.systems.service import system_name

OPEN_FIRST = "Open the project again first."
WORKING = "An agent works on this project"


class ProjectRefused(Exception):
    """An act that the state of the project does not permit."""


class DocumentRuns(WorkingRuns, Protocol):
    async def runs_of(self, document_ids: Sequence[UUID]) -> list[RunRow]: ...


class Development(Queues, Protocol):
    async def halt(self, tdd_id: UUID) -> None: ...


class ProjectsService:
    def __init__(
        self,
        store: ProjectStore,
        reads: DocumentReads,
        runs: DocumentRuns,
        systems: ProjectSystems,
        development: Development,
    ) -> None:
        self._store = store
        self._reads = reads
        self._runs = runs
        self._systems = systems
        self._development = development
        self.overview = ProjectsOverview(store, reads, runs, systems.names, development)

    def creation(
        self, system_id: UUID | None, new_system: str | None
    ) -> Callable[[NewDocument], Awaitable[DocumentRow]]:
        """The write of a new project, for `AuthoringService.create_document`. Raises
        `ValueError` for a blank new name, or for both values."""
        if new_system is not None:
            new_system = system_name(new_system)
        return partial(self._store.create_project, project=NewProject(system_id, new_system))

    async def choose_system(self, project_id: UUID, system_id: UUID | None, actor: Actor) -> None:
        require_human(actor, "choose the system of a project")
        if (await self._systems.of(project_id)).source == "tdd":
            raise ProjectRefused("The TDD names the system. Change it there.")
        await self._store.set_system(project_id, system_id)

    async def depend(self, project_id: UUID, needs: UUID, actor: Actor) -> None:
        require_human(actor, "add a dependency")
        try:
            await self._store.add_dependency(project_id, needs)
        except Circle as circle:
            titles = [(await self._reads.document(i)).title for i in circle.path]
            raise ProjectRefused(" → ".join(titles)) from None

    async def release(self, project_id: UUID, needs: UUID, actor: Actor) -> None:
        require_human(actor, "remove a dependency")
        await self._store.remove_dependency(project_id, needs)

    async def mark(self, project_id: UUID, mark: Mark, actor: Actor) -> None:
        require_human(actor, "mark a project")
        documents = await project_documents(self._reads, project_id)
        runs = await self._runs.runs_of([project_id, *(d.id for d in documents)])
        if any(run.state == "running" for run in runs):
            raise ProjectRefused(WORKING)
        # shortcut: a document run, or a press on the Plans page, that begins between these steps is
        # not seen; upgrade to one lock for the project when more than one person works on it
        for doc in documents:
            if doc.doc_type == "tdd":
                try:
                    await self._development.halt(doc.id)
                except DevelopmentRefused:
                    raise ProjectRefused(WORKING) from None
        await self._store.set_mark(project_id, mark, actor.as_str())

    async def reopen(self, project_id: UUID, actor: Actor) -> None:
        require_human(actor, "open a project again")
        await self._store.set_mark(project_id, None, actor.as_str())

    async def hold(self, document_id: UUID) -> str | None:
        """Why no development of the document's project must start now, or None."""
        root = await root_of(self._reads, document_id)
        marked = any(r.id == root.id and r.mark for r in await self._store.projects())
        return OPEN_FIRST if marked else None
