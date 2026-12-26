"""The prompt routes (MERIDIAN-259): the improvements of the review prompt.

Transport only: `Improvements` holds every rule and text.
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    ErrorOut,
    ImprovementOut,
    ImprovementStartedOut,
    PromptOut,
    ReadinessOut,
)
from meridian.application.assistants.prompts import active_prompts
from meridian.application.improvement.improvements import Improvements, NotReady, NotRunning
from meridian.application.improvement.ports import ImprovementRuns

_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (404, 409, 503)}


def prompts_router(improvements: Improvements | None, operator: Actor) -> APIRouter:
    router = APIRouter(prefix="/prompts/review", tags=["prompts"], responses=_ERRORS)

    def need() -> Improvements:
        if improvements is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "The improvements are not set up")
        return improvements

    @router.get("", summary="The review prompt and its improvements")
    async def prompt() -> PromptOut:
        return PromptOut(
            version=next(p.version for p in active_prompts() if p.name == "review-system"),
            readiness=ReadinessOut.model_validate(await need().readiness()),
            improvements=[ImprovementOut.model_validate(row) for row in await need().list()],
        )

    @router.get("/readiness", summary="Whether an improvement can start")
    async def readiness() -> ReadinessOut:
        return ReadinessOut.model_validate(await need().readiness())

    @router.post("/improvements", status_code=201, summary="Start an improvement")
    async def start() -> ImprovementStartedOut:
        try:
            return ImprovementStartedOut(id=await need().start(operator))
        except (ImprovementRuns, NotReady) as e:
            raise HTTPException(409, str(e)) from e

    @router.post(
        "/improvements/{improvement_id}/stop", status_code=204, summary="Stop an improvement"
    )
    async def stop(improvement_id: UUID) -> None:
        try:
            await need().stop(improvement_id)  # LookupError: the global handler, 404
        except NotRunning as e:
            raise HTTPException(409, str(e)) from e

    return router
