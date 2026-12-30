"""The promoted decisions a run reads: those of its modules and systems (MERIDIAN-222) and of its
kind of work (MERIDIAN-239)."""

from typing import Final
from uuid import UUID

from binnacle_core import Decision

from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.scopes import PLAN_TYPES, DocumentScope, DocumentScopes
from meridian.application.docmodel.queue import INTEGRATION
from meridian.application.subjects import BOTH, Work, readers_of
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService

_DESIGN: Final[frozenset[Work]] = frozenset({"design"})
_CODE: Final[frozenset[Work]] = frozenset({"code"})


def decision_line(d: Decision) -> str:
    """The line of one decision in a prompt."""
    return f"- {d.decision_id}: {d.outcome} (context: {d.scenario})"


class RunDecisions:
    """Selects the promoted decisions in force for a run: those with a subject in its scope (its
    systems and modules) and those with no system or module subject, which includes those for
    everything; of these, the ones that its kind of work reads. Newest first, all pages. Keeps
    no state of a run."""

    def __init__(
        self,
        reads: DocumentReads,
        scopes: DocumentScopes,
        designs: AwaitingDesign,
        systems: SystemsService,
        sweep: DecisionSweep,
    ) -> None:
        self._reads = reads
        self._scopes = scopes
        self._designs = designs
        self._systems = systems
        self._sweep = sweep

    async def for_document(self, document_id: UUID) -> list[Decision]:
        """A TDD (from its latest revision) or a low-level TDD: its own scope. A plan or an
        integration plan: the scope of its parent. A PRD or an FRD: the scope of the ratified
        TDD below it. No scope: only the decisions with no system or module subject, which
        includes those for everything. Plan work reads the decisions for design and for code,
        each other document those for design."""
        doc = await self._reads.document(document_id)
        work = BOTH if doc.doc_type in PLAN_TYPES else _DESIGN
        return await self._read(await self._scope_of(document_id), work)

    async def for_plan_review(self, tdd_id: UUID) -> list[Decision]:
        """The review of all plans of a TDD: the scope of the TDD, read as plan work."""
        return await self._read(await self._scope_of(tdd_id), BOTH)

    async def for_work_order(self, tdd_id: UUID, component: str) -> list[Decision]:
        """The work order of one component of a ratified TDD: the scope of that
        component, the decisions for code. An integration work order: the scope of the whole
        TDD."""
        if component == INTEGRATION:
            return await self._read(await self._scopes.of(tdd_id), _CODE)
        return await self._read(await self._scopes.of_component(tdd_id, component), _CODE)

    async def module_of(self, tdd_id: UUID, component: str) -> UUID | None:
        """The registered module of one component of a ratified TDD; None when none resolves."""
        scope = await self._scopes.of_component(tdd_id, component)
        return scope.modules[0].id if scope and scope.modules else None

    async def _scope_of(self, document_id: UUID) -> DocumentScope | None:
        scope = await self._scopes.of_latest(document_id)
        if scope is None and (tdd := await self._designs.design_of(document_id)) is not None:
            scope = await self._scopes.of(tdd)
        return scope

    async def _read(self, scope: DocumentScope | None, work: frozenset[Work]) -> list[Decision]:
        ids: frozenset[UUID] = frozenset()
        if scope is not None:
            ids = scope.ids() | await self._systems.system_ids_of([m.id for m in scope.modules])
        return [d for d in await self._sweep.promoted_for(ids) if readers_of(d) & work]
