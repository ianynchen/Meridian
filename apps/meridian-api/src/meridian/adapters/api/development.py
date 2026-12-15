"""The development routes: the coding runs of a TDD's work queue, and their presses.

Transport only: `DevelopmentService` holds every rule and text; its refusals reach a status
through the app's handlers (`DevelopmentRefused` → 409; `ValueError` → 400; `LookupError` → 404).
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import DevelopmentOut, ErrorOut, StartIn, WorkOrderOut
from meridian.application.development.service import DevelopmentService
from meridian.application.tickets.service import NO_QUEUE

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (400, 404, 409, 503)
}


def development_router(development: DevelopmentService | None, actor: Actor) -> APIRouter:
    router = APIRouter(prefix="/documents/{document_id}/development", responses=_ERRORS)

    def need() -> DevelopmentService:
        if development is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Development is not set up")
        return development

    async def view(document_id: UUID) -> DevelopmentOut:
        found = await need().view(document_id)
        if found is None:
            raise LookupError(NO_QUEUE)
        return DevelopmentOut.model_validate(found, from_attributes=True)

    @router.get("", summary="The runs of a TDD's work orders, and the presses")
    async def get_development(document_id: UUID) -> DevelopmentOut:
        return await view(document_id)

    @router.get("/work/{work_order}", summary="One work order's run: the page's read")
    async def get_work_order(document_id: UUID, work_order: str) -> WorkOrderOut:
        found = await need().work_order(document_id, work_order)
        if found is None:
            raise LookupError(f"no run of {work_order}")
        return WorkOrderOut.model_validate(found, from_attributes=True)

    @router.post("/start", summary="Start a wave")
    async def start_wave(document_id: UUID, body: StartIn) -> DevelopmentOut:
        await need().start_wave(document_id, body.wave, actor)
        return await view(document_id)

    @router.post("/pause", summary="Start no new run of the TDD")
    async def pause(document_id: UUID) -> DevelopmentOut:
        await need().pause(document_id, actor)
        return await view(document_id)

    @router.post("/resume", summary="Let the runs of the TDD start again")
    async def resume(document_id: UUID) -> DevelopmentOut:
        await need().resume(document_id, actor)
        return await view(document_id)

    @router.post("/runs/{run_id}/again", summary="Start a stopped, failed or interrupted run again")
    async def start_again(document_id: UUID, run_id: UUID) -> DevelopmentOut:
        before = await view(document_id)
        if not any(r.run_id == run_id for r in before.runs):
            raise LookupError(f"no run {run_id}")  # a run of another document is not found
        await need().start_again(run_id, actor)
        return await view(document_id)

    return router
