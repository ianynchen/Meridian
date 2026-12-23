"""The promoted decisions a run reads: those of its modules and systems (MERIDIAN-222)."""

from uuid import UUID

from binnacle_core import Decision

from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.scopes import DocumentScope, DocumentScopes
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService


def decision_line(d: Decision) -> str:
    """The line of one decision in a prompt."""
    return f"- {d.decision_id}: {d.outcome} (context: {d.scenario})"


class RunDecisions:
    """Selects the promoted decisions in force for a run: those with a subject in its scope (its
    systems and modules) and those with no system or module subject. Newest first, all pages.
    Keeps no state of a run."""

    def __init__(
        self,
        scopes: DocumentScopes,
        designs: AwaitingDesign,
        systems: SystemsService,
        sweep: DecisionSweep,
    ) -> None:
        self._scopes = scopes
        self._designs = designs
        self._systems = systems
        self._sweep = sweep

    async def for_document(self, document_id: UUID) -> list[Decision]:
        """A TDD (from its latest revision) or a low-level TDD: its own scope. A plan or an
        integration plan: the scope of its parent. A PRD or an FRD: the scope of the ratified
        TDD below it. No scope: only the decisions with no subject."""
        scope = await self._scopes.of_latest(document_id)
        if scope is None and (tdd := await self._designs.design_of(document_id)) is not None:
            scope = await self._scopes.of(tdd)
        return await self._read(scope)

    async def for_work_order(self, tdd_id: UUID, component: str) -> list[Decision]:
        """The work order of one component of a ratified TDD: the scope of that component."""
        return await self._read(await self._scopes.of_component(tdd_id, component))

    async def module_of(self, tdd_id: UUID, component: str) -> UUID | None:
        """The registered module of one component of a ratified TDD; None when none resolves."""
        scope = await self._scopes.of_component(tdd_id, component)
        return scope.modules[0].id if scope and scope.modules else None

    async def _read(self, scope: DocumentScope | None) -> list[Decision]:
        if scope is None:
            return await self._sweep.promoted_for(())
        systems = await self._systems.system_ids_of([m.id for m in scope.modules])
        return await self._sweep.promoted_for(scope.ids() | systems)
