"""The decisions of a PRD or an FRD that wait for the TDD of their project (MERIDIAN-233)."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from binnacle_core import Binnacle, Decision

from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.queued import open_promotions
from meridian.application.decisions.refs import document_of
from meridian.application.decisions.scopes import DocumentScope
from meridian.application.ports import DecisionProposalStore, DocumentRow, ScopeProposal


class AwaitingDesign:
    def __init__(
        self, reads: DocumentReads, binnacle: Binnacle, proposals: DecisionProposalStore
    ) -> None:
        self._reads = reads
        self._binnacle = binnacle
        self._proposals = proposals

    async def design_of(self, document_id: UUID) -> UUID | None:
        """The ratified TDD below a PRD or an FRD (PRD -> FRD -> TDD); None when there is none,
        and None for a document of the design stream."""
        return await self._below(await self._reads.document(document_id))

    async def _below(self, doc: DocumentRow) -> UUID | None:
        if doc.stream == "design":
            return None
        for child in await self._reads.children_of(doc.id):
            if child.doc_type == "tdd":
                if child.state == "ratified":
                    return child.id
            elif (found := await self._below(child)) is not None:
                return found
        return None

    async def waits(self, decision: Decision) -> bool:
        """True: the decision came from a PRD or an FRD, has no scope proposal, and
        `design_of` its document is None."""
        return decision.decision_id in await self.waiting_ids([decision])

    async def waiting_ids(self, decisions: Sequence[Decision]) -> set[UUID]:
        """The ids of those decisions for which `waits` is True; one read of the design of each
        document, not of each decision."""
        proposed = await self._proposals.decision_proposals_of([d.decision_id for d in decisions])
        by_document: dict[UUID, list[UUID]] = {}
        for d in decisions:
            if d.decision_id not in proposed and (document := document_of(d)) is not None:
                by_document.setdefault(document, []).append(d.decision_id)
        waiting: set[UUID] = set()
        for document, ids in by_document.items():
            doc = await self._reads.document(document)
            if doc.stream != "design" and await self._below(doc) is None:
                waiting.update(ids)
        return waiting

    async def offered(self, document_id: UUID, scope: DocumentScope | None) -> list[Decision]:
        """The decisions to offer to the decisions run of this document: those of
        `waiting_for` for a document of type `tdd` that has a scope, none for any other. The
        one place that decides when they are offered."""
        if scope is None or (await self._reads.document(document_id)).doc_type != "tdd":
            return []
        return await self.waiting_for(document_id)

    async def waiting_for(self, tdd_id: UUID) -> list[Decision]:
        """The short-term decisions with an open `promote` request that came from the FRD
        and the PRD above this TDD and have no scope proposal, oldest request first."""
        above: set[UUID] = set()
        parent = (await self._reads.document(tdd_id)).parent_id
        while parent is not None:
            above.add(parent)
            parent = (await self._reads.document(parent)).parent_id
        queued = await open_promotions(self._binnacle)
        found = {d.decision_id: d for d in await self._binnacle.get_many(queued)}
        mine = [
            d
            for i in queued
            if (d := found.get(i)) and d.tier == "short_term" and document_of(d) in above
        ]
        proposed = await self._proposals.decision_proposals_of([d.decision_id for d in mine])
        return [d for d in mine if d.decision_id not in proposed]

    async def propose(self, proposals: Mapping[UUID, ScopeProposal]) -> None:
        """Store the scope proposal of each waiting decision; a decision that has one is
        replaced (a run that stopped after this call and ran again)."""
        for decision_id, proposal in proposals.items():
            await self._proposals.put_decision_proposal(decision_id, proposal)
