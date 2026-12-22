"""Domain proposals and the only writes to Binnacle's domain registry (MERIDIAN-220)."""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from binnacle_core import Actor, DomainSummary

from meridian.application.domains.model import (
    BadName,
    NotOpen,
    ProposalView,
    ProposedFor,
    UnknownDomainName,
    name_problem,
)
from meridian.application.domains.ports import DomainBinnacle
from meridian.application.ports import (
    DomainProposalRow,
    DomainProposalState,
    DomainProposalStore,
    DomainTarget,
    NameTaken,
    NewDomain,
)


class DomainsService:
    def __init__(self, store: DomainProposalStore, binnacle: DomainBinnacle) -> None:
        self._store = store
        self._binnacle = binnacle

    async def listing(self) -> list[DomainSummary]:
        return await self._binnacle.domain_summary()

    async def known(self) -> list[tuple[str, str]]:
        return sorted((d.name, d.description) for d in await self._binnacle.domains() if d.active)

    async def propose(self, new: NewDomain, decision_id: UUID) -> None:
        await self._store.add_domain_proposal(
            name=new.name, definition=new.definition, reason=new.reason, decision_id=decision_id
        )

    async def targets(self, decision_ids: Sequence[UUID]) -> dict[UUID, DomainTarget]:
        rows = await self._store.domain_proposals_of(decision_ids)
        return {
            i: DomainTarget(open=r.state == "open", proposed=r.name, domain=r.domain)
            for i, r in rows.items()
        }

    async def proposals(self, state: DomainProposalState | None = "open") -> list[ProposalView]:
        """An open proposal names no discarded decision, and it is left out when all its
        decisions are discarded: nobody can settle it for them (MERIDIAN-238)."""
        rows = await self._store.domain_proposals(state)
        found = {
            d.decision_id: d
            for d in await self._binnacle.get_many([i for r in rows for i in r.decisions])
        }
        discarded = {i for i, d in found.items() if d.status == "retired"}
        views: list[ProposalView] = []
        for r in rows:
            gone = discarded if r.state == "open" else set()
            if r.decisions and gone.issuperset(r.decisions):
                continue
            views.append(
                ProposalView(
                    r,
                    tuple(
                        ProposedFor(i, found[i].outcome, str(found[i].metadata.get("document", "")))
                        for i in r.decisions
                        # a proposal is stored before its decision is recorded
                        if i in found and i not in gone
                    ),
                )
            )
        return views

    async def approve(
        self, proposal_id: UUID, name: str, definition: str, actor: Actor
    ) -> DomainProposalRow:
        await self._open(proposal_id)
        if name_problem(name, ()) == "bad":
            raise BadName
        if not definition.strip():
            raise ValueError("Give a definition")
        # add_domain is an upsert: refuse a registered name (any case, active or not) first
        if name_problem(name, [d.name for d in await self._binnacle.domains()]) == "taken":
            raise NameTaken(
                f'A domain named {name} exists already. Choose "Use an existing domain".'
            )
        await self._binnacle.add_domain(name, definition, actor)
        return await self._settle(proposal_id, "approved", name, name, definition)

    async def use_existing(self, proposal_id: UUID, domain: str, actor: Actor) -> DomainProposalRow:
        row = await self._open(proposal_id)
        if domain not in {d.name for d in await self._binnacle.domains() if d.active}:
            raise UnknownDomainName(domain)
        return await self._settle(proposal_id, "replaced", domain, row.name, row.definition)

    async def redefine(self, name: str, definition: str, actor: Actor) -> None:
        if not definition.strip():
            raise ValueError("Give a definition")
        await self._binnacle.update_domain(name, definition, actor)

    async def _open(self, proposal_id: UUID) -> DomainProposalRow:
        row = await self._store.domain_proposal(proposal_id)
        if row is None:
            raise LookupError(f"No proposal {proposal_id}")
        if row.state != "open":
            raise NotOpen
        return row

    async def _settle(
        self,
        proposal_id: UUID,
        state: Literal["approved", "replaced"],
        domain: str,
        name: str,
        definition: str,
    ) -> DomainProposalRow:
        row = await self._store.settle_domain_proposal(
            proposal_id,
            state=state,
            domain=domain,
            name=name,
            definition=definition,
        )
        if row is None:  # settled by another request since the check
            raise NotOpen
        return row
