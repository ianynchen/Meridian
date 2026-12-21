"""The decisions that wait for a person, and what a relation can name."""

from collections.abc import Sequence
from uuid import UUID

from binnacle_core import Binnacle, Decision, Ref

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import (
    ProposalView,
    RelationTarget,
    ScopeEntry,
    WaitingDecision,
)
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.ports import DecisionDomains, DecisionProposalStore, ScopeProposal
from meridian.application.sweep import (
    DOCUMENT_KIND,
    MODULE_KIND,
    SYSTEM_KIND,
    DecisionSweep,
    domain_view,
)

_PAGE = 50


def _document(d: Decision) -> UUID | None:
    return next((UUID(r.identifier) for r in d.refs if r.kind == DOCUMENT_KIND), None)


class WaitingDecisions:
    def __init__(
        self,
        binnacle: Binnacle,
        sweep: DecisionSweep,
        proposals: DecisionProposalStore,
        domains: DecisionDomains,
        scopes: DocumentScopes,
        catalog: ScopeCatalog,
    ) -> None:
        self._binnacle = binnacle
        self._sweep = sweep
        self._proposals = proposals
        self._domains = domains
        self._scopes = scopes
        self._catalog = catalog

    async def _queued(self) -> list[UUID]:
        """The decisions with an open `promote` request, oldest first."""
        out: list[UUID] = []
        cursor: str | None = None
        while True:
            page = await self._binnacle.queue(kinds=["promote"], limit=_PAGE, after=cursor)
            out.extend(v.item.decision_id for v in page.items)
            cursor = page.next_cursor
            if cursor is None:
                return out

    async def listing(self) -> list[WaitingDecision]:
        """Each open `promote` item whose decision came from a document, oldest request first."""
        queued = await self._queued()
        found = {d.decision_id: d for d in await self._binnacle.get_many(queued)}
        ordered = [d for i in queued if (d := found.get(i)) and _document(d)]
        ids = [d.decision_id for d in ordered]
        rows = await self._proposals.decision_proposals_of(ids)
        domains = await self._domains.targets(ids)
        views = {r.proposal for r in rows.values()}
        proposed = await self._catalog.entries(i for p in views for i in (*p.systems, *p.modules))
        named = await self._binnacle.get_many([p.target for p in views if p.target is not None])
        targets = {t.decision_id: t for t in await self._relation_targets(named)}
        out: list[WaitingDecision] = []
        for d in ordered:
            domain, proposed_domain, is_open = domain_view(d.domain, domains.get(d.decision_id))
            row = rows.get(d.decision_id)
            document = _document(d)
            assert document is not None
            out.append(
                WaitingDecision(
                    decision_id=d.decision_id,
                    item=str(d.metadata.get("item", "")),
                    outcome=d.outcome,
                    scenario=d.scenario,
                    document_id=document,
                    document=str(d.metadata.get("document", "")),
                    domain=domain,
                    proposed_domain=proposed_domain,
                    domain_open=is_open,
                    proposal=None if row is None else _view(row.proposal, proposed, targets),
                )
            )
        return out

    async def targets(self, decision_id: UUID) -> list[RelationTarget]:
        """The promoted decisions a relation of this decision can name: those of its document's
        scope, and those with no system or module subject. `LookupError`: no such decision."""
        found = await self._binnacle.get_many([decision_id])
        if not found:
            raise LookupError(f"No decision {decision_id}")
        document = _document(found[0])
        scope = None if document is None else await self._scopes.of(document)
        promoted = await self._sweep.promoted_for(frozenset() if scope is None else scope.ids())
        return await self._relation_targets(promoted)

    async def _relation_targets(self, decisions: Sequence[Decision]) -> list[RelationTarget]:
        entries = await self._catalog.entries(
            UUID(r.identifier) for d in decisions for r in _subjects(d)
        )
        return [
            RelationTarget(
                decision_id=d.decision_id,
                outcome=d.outcome,
                scenario=d.scenario,
                domain=d.domain,
                applies=tuple(
                    e for r in _subjects(d) if (e := entries.get(UUID(r.identifier))) is not None
                ),
            )
            for d in decisions
        ]


def _subjects(d: Decision) -> list[Ref]:
    return [r for r in d.refs if r.role == "subject" and r.kind in (SYSTEM_KIND, MODULE_KIND)]


def _view(
    p: ScopeProposal, entries: dict[UUID, ScopeEntry], targets: dict[UUID, RelationTarget]
) -> ProposalView:
    return ProposalView(
        applies=tuple(entries[i] for i in (*p.systems, *p.modules) if i in entries),
        relation=p.relation,
        target=None if p.target is None else targets.get(p.target),
        part=p.part,
    )
