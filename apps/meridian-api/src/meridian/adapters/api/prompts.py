"""The prompt routes (MERIDIAN-259, -260): the improvements of the review prompt and its versions.

Transport only: `Improvements` and `PromptVersions` hold every rule and text.
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    ApprovedOut,
    ErrorOut,
    ImprovementOut,
    ImprovementStartedOut,
    PromptOut,
    PromptVersionOut,
    ReadinessOut,
    RefuseIn,
    VersionIn,
)
from meridian.application.assistants.prompts import review_prompt_version
from meridian.application.improvement.improvements import Improvements, NotReady, NotRunning
from meridian.application.improvement.ports import ImprovedText, ImprovementRuns
from meridian.application.improvement.versions import NotPossible, PromptVersions, Shown

_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (404, 409, 503)}


def prompts_router(
    improvements: Improvements | None, versions: PromptVersions | None, operator: Actor
) -> APIRouter:
    router = APIRouter(prefix="/prompts/review", tags=["prompts"], responses=_ERRORS)

    def need() -> Improvements:
        if improvements is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "The improvements are not set up")
        return improvements

    def need_versions() -> PromptVersions:
        if versions is None:  # as above
            raise HTTPException(503, "The improvements are not set up")
        return versions

    @router.get("", summary="The review prompt and its improvements")
    async def prompt() -> PromptOut:
        found: list[Shown] = []

        async def offered() -> ImprovedText | None:
            found.append(await need_versions().shown())
            return found[0].offer

        # one read of the history, and after that of the running one: an end makes the offer
        readiness = ReadinessOut.model_validate(await need().readiness(offered))
        rows = await need().list()
        [shown] = found
        return PromptOut(
            version=review_prompt_version(),
            readiness=readiness,
            improvements=[ImprovementOut.model_validate(row) for row in rows],
            versions=[PromptVersionOut.model_validate(one) for one in shown.versions],
            left=shown.left,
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

    # In the three below, LookupError goes to the global handler: 404.
    @router.post("/improvements/{improvement_id}/approve", summary="Use the text of an improvement")
    async def approve(improvement_id: UUID) -> ApprovedOut:
        try:
            return ApprovedOut(version=await need_versions().approve(improvement_id, operator))
        except NotPossible as e:
            raise HTTPException(409, str(e)) from e

    @router.post(
        "/improvements/{improvement_id}/refuse",
        status_code=204,
        summary="Refuse the text of an improvement",
    )
    async def refuse(improvement_id: UUID, body: RefuseIn) -> None:
        try:
            await need_versions().refuse(improvement_id, body.reason, operator)
        except NotPossible as e:
            raise HTTPException(409, str(e)) from e

    @router.post("/version", status_code=204, summary="Choose the version in use")
    async def choose(body: VersionIn) -> None:
        try:
            await need_versions().use(body.improvement_id, operator)
        except NotPossible as e:
            raise HTTPException(409, str(e)) from e

    return router
