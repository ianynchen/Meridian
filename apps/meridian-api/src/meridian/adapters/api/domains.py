"""The decision domain routes (MERIDIAN-220): the domains, their open proposals, and the
three ways to settle one.

Transport only: `DomainsService` holds every rule and text. The specific refusals come before
the generic `ValueError` (a refusal that is not named is a 400, as everywhere).
"""

from collections.abc import Awaitable
from typing import Any
from uuid import UUID

from binnacle_core import Actor, UnknownDomain
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    ApproveIn,
    DomainOut,
    DomainsOut,
    ErrorOut,
    ProposalOut,
    ProposedForOut,
    RedefineIn,
    UseExistingIn,
)
from meridian.application.domains.model import BadName, NotOpen, UnknownDomainName
from meridian.application.domains.service import DomainsService
from meridian.application.ports import NameTaken

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (404, 409, 422, 503)
}


def domains_router(domains: DomainsService | None, operator: Actor) -> APIRouter:
    router = APIRouter(tags=["domains"], responses=_ERRORS)

    def need() -> DomainsService:
        if domains is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Domains are not set up")
        return domains

    async def shown() -> DomainsOut:
        service = need()
        return DomainsOut(
            domains=[
                DomainOut(
                    name=d.name,
                    definition=d.description,
                    active=d.active,
                    decisions=d.decision_count,
                )
                for d in await service.listing()
            ],
            proposals=[
                ProposalOut(
                    id=v.row.id,
                    name=v.row.name,
                    definition=v.row.definition,
                    reason=v.row.reason,
                    decisions=[
                        ProposedForOut(
                            decision_id=p.decision_id, outcome=p.outcome, document=p.document
                        )
                        for p in v.decisions
                    ],
                )
                for v in await service.proposals()
            ],
        )

    async def settle(write: Awaitable[object]) -> DomainsOut:
        try:
            await write
        except (NotOpen, NameTaken) as e:
            raise HTTPException(409, str(e)) from e
        except (BadName, UnknownDomainName, ValueError) as e:
            raise HTTPException(422, str(e)) from e
        except (LookupError, UnknownDomain) as e:
            raise HTTPException(404, str(e)) from e
        return await shown()

    @router.get("/domains", summary="The decision domains and the open proposals for new ones")
    async def list_domains() -> DomainsOut:
        return await shown()

    @router.post(
        "/domains/proposals/{proposal_id}/approve", summary="Approve a proposal as a new domain"
    )
    async def approve(proposal_id: UUID, body: ApproveIn) -> DomainsOut:
        return await settle(need().approve(proposal_id, body.name, body.definition, operator))

    @router.post(
        "/domains/proposals/{proposal_id}/use-existing",
        summary="Settle a proposal with a domain that exists",
    )
    async def use_existing(proposal_id: UUID, body: UseExistingIn) -> DomainsOut:
        return await settle(need().use_existing(proposal_id, body.domain, operator))

    @router.put("/domains/{name}", summary="Change a domain's definition")
    async def redefine(name: str, body: RedefineIn) -> DomainsOut:
        return await settle(need().redefine(name, body.definition, operator))

    return router
