"""The decisions that wait for a person, and what a relation can name."""

from collections.abc import Sequence
from uuid import UUID

from binnacle_core import Binnacle, Decision

from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import (
    ProposalView,
    RelationTarget,
    ScopeEntry,
    WaitingDecision,
)
from meridian.application.decisions.refs import applies_of, document_of
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.ports import DecisionDomains, DecisionProposalStore, ScopeProposal
from meridian.application.sweep import DecisionSweep, domain_view

_PAGE = 50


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
        ordered = [
            (d, document)
            for i in queued
            if (d := found.get(i)) and (document := document_of(d)) is not None
        ]
        ids = [d.decision_id for d, _ in ordered]
        rows = await self._proposals.decision_proposals_of(ids)
        domains = await self._domains.targets(ids)
        views = {r.proposal for r in rows.values()}
        catalog = {e.id: e for e in await self._catalog.with_unconfirmed()}
        named = await self._binnacle.get_many([p.target for p in views if p.target is not None])
        targets = {t.decision_id: t for t in _relation_targets(named, catalog)}
        out: list[WaitingDecision] = []
        for d, document in ordered:
            domain, proposed_domain, is_open = domain_view(d.domain, domains.get(d.decision_id))
            row = rows.get(d.decision_id)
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
                    proposal=None if row is None else _view(row.proposal, catalog, targets),
                )
            )
        return out

    async def targets(self, decision_id: UUID) -> list[RelationTarget]:
        """The promoted decisions a relation of this decision can name: those of its document's
        scope and of its proposal's scope (the document's names can change after the sweep), and
        those with no system or module subject. `LookupError`: no such decision."""
        found = await self._binnacle.get_many([decision_id])
        if not found:
            raise LookupError(f"No decision {decision_id}")
        document = document_of(found[0])
        scope = None if document is None else await self._scopes.of(document)
        row = (await self._proposals.decision_proposals_of([decision_id])).get(decision_id)
        proposed = () if row is None else (*row.proposal.systems, *row.proposal.modules)
        ids = frozenset(proposed) | (frozenset() if scope is None else scope.ids())
        promoted = await self._sweep.promoted_for(ids)
        return _relation_targets(promoted, {e.id: e for e in await self._catalog.all()})


def _relation_targets(
    decisions: Sequence[Decision], entries: dict[UUID, ScopeEntry]
) -> list[RelationTarget]:
    return [
        RelationTarget(
            decision_id=d.decision_id,
            outcome=d.outcome,
            scenario=d.scenario,
            domain=d.domain,
            applies=applies_of(d, entries),
        )
        for d in decisions
    ]


def _view(
    p: ScopeProposal, entries: dict[UUID, ScopeEntry], targets: dict[UUID, RelationTarget]
) -> ProposalView:
    return ProposalView(
        applies=tuple(entries[i] for i in (*p.systems, *p.modules) if i in entries),
        relation=p.relation,
        target=None if p.target is None else targets.get(p.target),
        part=p.part,
    )
