"""The routes of the decisions that wait: the list, the scope catalog, the targets of a
relation, and the promotion (MERIDIAN-231).

Transport only: the core holds every rule and text. A refused promotion is named here, before
the global `ValueError` handler (a refusal that is not named is a 400, as everywhere).
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor, UnknownDomain
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    ErrorOut,
    PromotedOut,
    PromotionIn,
    RelationTargetOut,
    ScopeEntryOut,
    WaitingOut,
)
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.model import BadPromotion, Promotion
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.sweep import DomainOpen

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (404, 409, 422, 503)
}


def domain_first(e: DomainOpen) -> HTTPException:
    return HTTPException(409, f"Approve the domain `{e}` first, in Decisions, Domains.")


def decisions_router(
    waiting: WaitingDecisions | None,
    promoter: Promoter | None,
    catalog: ScopeCatalog | None,
    operator: Actor,
) -> APIRouter:
    router = APIRouter(tags=["decisions"], responses=_ERRORS)

    def need[T](service: T | None) -> T:
        if service is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Decisions are not set up")
        return service

    # The fixed paths come first: `/decisions/{decision_id}/...` never matches them.
    @router.get("/decisions/waiting", summary="The decisions that wait for a person")
    async def list_waiting() -> list[WaitingOut]:
        return [WaitingOut.model_validate(w) for w in await need(waiting).listing()]

    @router.get("/decisions/scopes", summary="The registered systems and modules")
    async def list_scopes() -> list[ScopeEntryOut]:
        return [ScopeEntryOut.model_validate(e) for e in await need(catalog).all()]

    @router.get(
        "/decisions/{decision_id}/targets",
        summary="The promoted decisions a relation of this decision can name",
    )
    async def targets(decision_id: UUID) -> list[RelationTargetOut]:
        return [
            RelationTargetOut.model_validate(t) for t in await need(waiting).targets(decision_id)
        ]

    @router.post(
        "/decisions/{decision_id}/promotion",
        summary="Promote a decision with its scope, domain and relation",
    )
    async def promote(decision_id: UUID, body: PromotionIn) -> PromotedOut:
        promotion = Promotion(
            systems=tuple(body.systems),
            modules=tuple(body.modules),
            domain=body.domain,
            relation=body.relation,
            target=body.target,
            part=body.part,
        )
        try:
            made = await need(promoter).promote(decision_id, promotion, operator)
        except DomainOpen as e:
            raise domain_first(e) from e
        except (BadPromotion, UnknownDomain) as e:
            raise HTTPException(422, str(e)) from e
        return PromotedOut(decision_id=made)

    return router
