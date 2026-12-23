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
    DecisionIn,
    DecisionPageOut,
    DeferralOut,
    DiscardIn,
    ErrorOut,
    OptionOut,
    PassStateOut,
    PromotedOut,
    PromotedRowOut,
    PromotionIn,
    RelationTargetOut,
    RevisionIn,
    ScopeEntryOut,
    ScopeIn,
    UnpinnedOut,
    UnpinnedRowOut,
    WaitingOut,
)
from meridian.application.decisions.catalog import ScopeCatalog
from meridian.application.decisions.deferrals import Deferrals
from meridian.application.decisions.discard import Discarder
from meridian.application.decisions.model import (
    AlreadyRecorded,
    BadPromotion,
    NotInForce,
    Promotion,
)
from meridian.application.decisions.page import DecisionPages
from meridian.application.decisions.pin_pass import PinPass
from meridian.application.decisions.promoted import PromotedDecisions
from meridian.application.decisions.promotion import Promoter
from meridian.application.decisions.record import DecisionRecorder
from meridian.application.decisions.rescope import ScopeChanger
from meridian.application.decisions.revise import DecisionReviser
from meridian.application.decisions.statement import Revision, Statement
from meridian.application.decisions.waiting import WaitingDecisions
from meridian.application.development.service import DevelopmentService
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
    promoted: PromotedDecisions | None,
    pages: DecisionPages | None,
    rescope: ScopeChanger | None,
    reviser: DecisionReviser | None,
    recorder: DecisionRecorder | None,
    discarder: Discarder | None,
    pin_pass: PinPass | None,
    deferrals: Deferrals | None,
    development: DevelopmentService | None,
) -> APIRouter:
    """`development`: the check of the open PRs, which looks soon after a decision was changed."""
    router = APIRouter(tags=["decisions"], responses=_ERRORS)

    def need[T](service: T | None) -> T:
        if service is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Decisions are not set up")
        return service

    def changed() -> None:
        if development is not None:
            development.look_soon()

    # The fixed paths come first: `/decisions/{decision_id}/...` never matches them.
    @router.get("/decisions/waiting", summary="The decisions that wait for a person")
    async def list_waiting() -> list[WaitingOut]:
        return [WaitingOut.model_validate(w) for w in await need(waiting).listing()]

    @router.get("/decisions/scopes", summary="Everything, then the registered systems and modules")
    async def list_scopes() -> list[ScopeEntryOut]:
        return [ScopeEntryOut.model_validate(e) for e in await need(catalog).choices()]

    @router.get("/decisions/all", summary="The promoted decisions in force, newest first")
    async def list_promoted() -> list[PromotedRowOut]:
        return [PromotedRowOut.model_validate(r) for r in await need(promoted).listing()]

    @router.get("/decisions/unpinned", summary="The decisions in force that are not pinned")
    async def list_unpinned() -> UnpinnedOut:
        found, state = await need(pin_pass).view()
        rows = [UnpinnedRowOut.model_validate(r) for r in found]
        return UnpinnedOut.model_validate(
            {"rows": rows, "pass": PassStateOut.model_validate(state)}
        )

    @router.post(
        "/decisions/unpinned/propose",
        status_code=202,
        summary="Start the pass that proposes what each not-pinned decision applies to",
    )
    async def propose_unpinned() -> None:
        if not need(pin_pass).start():
            raise HTTPException(409, "The pass runs already.")

    @router.post("/decisions", summary="Record a new decision by hand")
    async def record(body: DecisionIn) -> PromotedOut:
        said = Statement(body.outcome, body.scenario, body.reasoning, body.applies(), body.domain)
        try:
            made = await need(recorder).record(said, operator)
        except AlreadyRecorded as e:
            raise HTTPException(409, "This decision is recorded already.") from e
        except BadPromotion as e:
            raise HTTPException(422, str(e)) from e
        changed()
        return PromotedOut(decision_id=made)

    @router.get("/decisions/{decision_id}", summary="One decision, its relations and its scope")
    async def decision_page(decision_id: UUID) -> DecisionPageOut:
        page = await need(pages).of(decision_id)  # LookupError: the global handler, 404
        return DecisionPageOut.model_validate(
            {
                **vars(page),
                "options": [OptionOut(option=o, why_not=w) for o, w in page.options],
            }
        )

    @router.post(
        "/decisions/{decision_id}/scope",
        summary="Change what a promoted decision applies to or who reads it (a new one replaces it)",
    )
    async def change_scope(decision_id: UUID, body: ScopeIn) -> PromotedOut:
        try:
            made = await need(rescope).change(decision_id, body.applies(), operator, body.domain)
        except NotInForce as e:
            raise HTTPException(
                409, "Only a promoted decision in force can change what it applies to."
            ) from e
        except BadPromotion as e:
            raise HTTPException(422, str(e)) from e
        changed()
        return PromotedOut(decision_id=made)

    @router.post(
        "/decisions/{decision_id}/revision",
        summary="Record a new decision that replaces, partly replaces or supplements this one",
    )
    async def revise(decision_id: UUID, body: RevisionIn) -> PromotedOut:
        said = Statement(
            outcome=body.outcome,
            scenario=body.scenario,
            reasoning=body.reasoning,
            applies=body.applies(),
            domain=body.domain,
        )
        revision = Revision(said, body.relation, body.part)
        try:
            made = await need(reviser).revise(decision_id, revision, operator)
        except NotInForce as e:
            raise HTTPException(409, "Only a promoted decision in force can be changed.") from e
        except AlreadyRecorded as e:
            raise HTTPException(409, "This decision is recorded already.") from e
        except BadPromotion as e:
            raise HTTPException(422, str(e)) from e
        changed()
        return PromotedOut(decision_id=made)

    @router.post(
        "/decisions/{decision_id}/discard",
        status_code=204,
        summary="Take a promoted decision out of force, with a reason",
    )
    async def discard(decision_id: UUID, body: DiscardIn) -> None:
        try:
            await need(discarder).discard(decision_id, body.reason, operator)
        except NotInForce as e:
            raise HTTPException(409, "Only a promoted decision in force can be discarded.") from e
        except BadPromotion as e:
            raise HTTPException(422, str(e)) from e
        changed()

    @router.get(
        "/decisions/{decision_id}/deferrals",
        summary="The open deferrals of a decision and of those it replaced, newest first",
    )
    async def list_deferrals(decision_id: UUID) -> list[DeferralOut]:
        rows = await need(deferrals).of_decision(decision_id)
        modules = await need(catalog).entries(r.module_id for r in rows if r.module_id)
        return [
            DeferralOut.model_validate(
                {**vars(r), "module": modules.get(r.module_id) if r.module_id else None}
            )
            for r in rows
        ]

    @router.post(
        "/deferrals/{deferral_id}/close",
        status_code=204,
        summary="End a deferral: the next check that touches the code reports it",
    )
    async def close_deferral(deferral_id: UUID) -> None:
        await need(deferrals).close(deferral_id)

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
            applies=body.applies(),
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
        changed()  # it can replace a decision, or supplement one
        return PromotedOut(decision_id=made)

    return router
