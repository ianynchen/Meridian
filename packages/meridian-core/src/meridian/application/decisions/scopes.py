"""The scope that a document offers to its decisions: its system and its modules."""

from dataclasses import dataclass
from typing import Final
from uuid import UUID

from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel.placement import Placement
from meridian.application.ports import ModuleRow, SystemRow
from meridian.application.systems.service import SystemsService

#: The documents of plan work.
PLAN_TYPES: Final = frozenset({"plan", "integration-plan"})


@dataclass(frozen=True)
class DocumentScope:
    system: SystemRow | None
    modules: tuple[ModuleRow, ...]  # document order, no duplicate

    def ids(self) -> frozenset[UUID]:
        return frozenset(m.id for m in self.modules) | (
            frozenset() if self.system is None else frozenset({self.system.id})
        )


class DocumentScopes:
    def __init__(self, reads: DocumentReads, systems: SystemsService) -> None:
        self._reads = reads
        self._systems = systems

    async def of(self, document_id: UUID) -> DocumentScope | None:
        """The scope of a TDD or a low-level TDD: its system and its component modules that
        are registered. A low-level TDD offers the module of its component and the system of
        its parent TDD. None: the document has no scope (no system and no module resolves)."""
        doc = await self._reads.document(document_id)
        if doc.doc_type == "low-level-tdd" and doc.parent_id is not None:
            design = await self._reads.ratified_design(doc.parent_id)
            only = doc.component
        else:
            design = (
                await self._reads.ratified_design(document_id) if doc.doc_type == "tdd" else None
            )
            only = None
        if design is None:
            return None
        return await self._scope(design.place, only)

    async def of_latest(self, document_id: UUID) -> DocumentScope | None:
        """The scope for a run that works on the document as it is now: a TDD from the
        placement of its latest revision (draft or not); a low-level TDD as `of`; a plan the
        scope of its low-level TDD and an integration plan that of its TDD (its parent's
        `of_latest`); any other document None. None also when nothing resolves."""
        doc = await self._reads.document(document_id)
        if doc.doc_type in PLAN_TYPES and doc.parent_id is not None:
            return await self.of_latest(doc.parent_id)
        if doc.doc_type != "tdd":
            return await self.of(document_id)
        place = await self._reads.latest_placement(document_id)
        return None if place is None else await self._scope(place, None)

    async def of_component(self, tdd_id: UUID, component: str) -> DocumentScope | None:
        """The scope of one component of a ratified TDD: its system and the module of that
        component. None: the TDD is not ratified, or nothing resolves."""
        design = await self._reads.ratified_design(tdd_id)
        return None if design is None else await self._scope(design.place, component)

    async def _scope(self, place: Placement, only: str | None) -> DocumentScope | None:
        found = await self._systems.modules_of(place)
        modules: dict[UUID, ModuleRow] = {}
        for component, row in found.items():
            if only is None or component == only:
                modules.setdefault(row.id, row)
        system = await self._systems.system_named(place.system) if place.system else None
        if system is None and not modules:
            return None
        return DocumentScope(None if system is None else system[0], tuple(modules.values()))
