"""The system of a project. It is calculated when it is read and never stored: the system of the
ratified TDD, if Systems has that name, else the chosen one, else none."""

import logging
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from meridian.application.authoring.reads import DocumentReads
from meridian.application.ports import DocumentRow, SystemRow
from meridian.application.projects.ports import ProjectStore

logger = logging.getLogger(__name__)


class SystemNames(Protocol):
    async def systems(self) -> list[SystemRow]: ...


@dataclass(frozen=True)
class ProjectSystem:
    id: UUID | None
    name: str | None
    source: Literal["tdd", "chosen", "none"]


async def project_documents(reads: DocumentReads, project_id: UUID) -> list[DocumentRow]:
    """The documents below the root PRD."""
    found = await reads.children_of(project_id)
    for doc in found:  # grows while it is read
        found += await reads.children_of(doc.id)
    return found


async def root_of(reads: DocumentReads, document_id: UUID) -> DocumentRow:
    """The top document above `document_id`, or itself."""
    doc = await reads.document(document_id)
    while doc.parent_id is not None:
        doc = await reads.document(doc.parent_id)
    return doc


class ProjectSystems:
    def __init__(self, store: ProjectStore, reads: DocumentReads, names: SystemNames) -> None:
        self._store = store
        self._reads = reads
        self._names = names

    async def of(self, project_id: UUID) -> ProjectSystem:
        """Raises `LookupError` for a document that is no root PRD."""
        row = next((r for r in await self._store.projects() if r.id == project_id), None)
        if row is None:
            raise LookupError(f"no project {project_id}")
        systems = await self._names.systems()
        for doc in await project_documents(self._reads, project_id):
            if doc.doc_type != "tdd":
                continue
            try:
                design = await self._reads.ratified_design(doc.id)
            except Exception:  # the chosen system then stands: a run does not fail for a name
                logger.warning("the ratified TDD %s was not read", doc.id, exc_info=True)
                continue
            named = None if design is None else design.place.system
            if found := next((s for s in systems if s.name == named), None):
                return ProjectSystem(found.id, found.name, "tdd")
        if found := next((s for s in systems if s.id == row.system_id), None):
            return ProjectSystem(found.id, found.name, "chosen")
        return ProjectSystem(None, None, "none")

    async def name_for_document(self, document_id: UUID) -> str | None:
        """The system name of the project that the document is in; None for a document that
        is in no project."""
        doc = await root_of(self._reads, document_id)
        try:
            return (await self.of(doc.id)).name
        except LookupError:  # the top document is no root PRD
            logger.warning("the system of %s was not found", document_id, exc_info=True)
            return None
