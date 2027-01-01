"""The development routes: the coding runs of a TDD's work queue, and their presses.

Transport only: `DevelopmentService` holds every rule and text; its refusals reach a status
through the app's handlers (`DevelopmentRefused` → 409; `ValueError` → 400; `LookupError` → 404).
"""

import logging
from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    AgainIn,
    CloseIn,
    DeferIn,
    DevelopmentOut,
    ErrorOut,
    MergeIn,
    NoteIn,
    StartIn,
    WarnedOut,
    WorkOrderOut,
)
from meridian.application.development.service import DevelopmentService
from meridian.application.projects.service import ProjectsService
from meridian.application.tickets.service import NO_QUEUE

logger = logging.getLogger(__name__)

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (400, 404, 409, 503)
}


def development_router(
    development: DevelopmentService | None, actor: Actor, projects: ProjectsService | None = None
) -> APIRouter:
    router = APIRouter(prefix="/documents/{document_id}/development", responses=_ERRORS)

    def need() -> DevelopmentService:
        if development is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Development is not set up")
        return development

    async def view(document_id: UUID) -> DevelopmentOut:
        found = await need().view(document_id)
        if found is None:
            raise LookupError(NO_QUEUE)
        out = DevelopmentOut.model_validate(found, from_attributes=True)
        if projects is not None and found.start.on:  # they are for the question of "Start wave"
            try:
                found_needs = await projects.overview.warnings(document_id)
                out.needs = [WarnedOut.model_validate(n, from_attributes=True) for n in found_needs]
            except Exception:  # a press that worked must not answer with an error
                logger.exception("the needs of %s were not read", document_id)
        return out

    async def page(document_id: UUID, work_order: str) -> WorkOrderOut:
        found = await need().work_order(document_id, work_order)
        if found is None:
            raise LookupError(f"no run of {work_order}")
        return WorkOrderOut.model_validate(found, from_attributes=True)

    @router.get("", summary="The runs of a TDD's work orders, and the presses")
    async def get_development(document_id: UUID) -> DevelopmentOut:
        return await view(document_id)

    @router.get("/work/{work_order}", summary="One work order's run: the page's read")
    async def get_work_order(document_id: UUID, work_order: str) -> WorkOrderOut:
        return await page(document_id, work_order)

    @router.post("/work/{work_order}/merge", summary="Squash-merge the PR at the head shown")
    async def merge(document_id: UUID, work_order: str, body: MergeIn) -> WorkOrderOut:
        await need().merge(
            document_id, work_order, sha=body.sha, overrule=body.overrule, actor=actor
        )
        return await page(document_id, work_order)

    @router.post("/work/{work_order}/note", summary="Tell the agent what must change in the PR")
    async def add_note(document_id: UUID, work_order: str, body: NoteIn) -> WorkOrderOut:
        await need().add_note(document_id, work_order, body.text, actor)
        return await page(document_id, work_order)

    @router.post("/work/{work_order}/retry", summary="One more round for a conflict or red CI")
    async def retry(document_id: UUID, work_order: str) -> WorkOrderOut:
        await need().retry(document_id, work_order, actor)
        return await page(document_id, work_order)

    @router.post("/work/{work_order}/close", summary="Close the PR without a merge")
    async def close_pr(document_id: UUID, work_order: str, body: CloseIn) -> WorkOrderOut:
        await need().close_pr(document_id, work_order, body.reason, actor)
        return await page(document_id, work_order)

    @router.post(
        "/work/{work_order}/decisions/check",
        summary="Check against the decisions again, after a check that failed",
    )
    async def check_again(document_id: UUID, work_order: str) -> WorkOrderOut:
        await need().check_again(document_id, work_order, actor)
        return await page(document_id, work_order)

    @router.post(
        "/work/{work_order}/decisions/{finding_id}/send-back",
        summary="Refuse the exception: the agent fixes the code",
    )
    async def send_back(document_id: UUID, work_order: str, finding_id: UUID) -> WorkOrderOut:
        await need().send_back(document_id, work_order, finding_id, actor)
        return await page(document_id, work_order)

    @router.post(
        "/work/{work_order}/decisions/{finding_id}/defer",
        summary="Permit this one difference from a decision, with a reason",
    )
    async def defer(
        document_id: UUID, work_order: str, finding_id: UUID, body: DeferIn
    ) -> WorkOrderOut:
        await need().defer(document_id, work_order, finding_id, body.reason, actor)
        return await page(document_id, work_order)

    @router.post(
        "/work/{work_order}/problems/{finding_id}/ticket",
        summary="Make a ticket for a problem outside the task",
    )
    async def problem_ticket(document_id: UUID, work_order: str, finding_id: UUID) -> WorkOrderOut:
        await need().make_problem_ticket(document_id, work_order, finding_id, actor)
        return await page(document_id, work_order)

    @router.post(
        "/work/{work_order}/problems/{finding_id}/drop",
        summary="Drop a problem outside the task",
    )
    async def problem_drop(document_id: UUID, work_order: str, finding_id: UUID) -> WorkOrderOut:
        await need().drop_problem(document_id, work_order, finding_id, actor)
        return await page(document_id, work_order)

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
    async def start_again(
        document_id: UUID, run_id: UUID, body: AgainIn | None = None
    ) -> DevelopmentOut:
        before = await view(document_id)
        if not any(r.run_id == run_id for r in before.runs):
            raise LookupError(f"no run {run_id}")  # a run of another document is not found
        await need().start_again(run_id, actor, skip_check=body is not None and body.skip_check)
        return await view(document_id)

    @router.post(
        "/start-checks/{check_id}/again", summary="Start the app of a red start check again"
    )
    async def check_start_again(document_id: UUID, check_id: UUID) -> DevelopmentOut:
        await need().check_start_again(document_id, check_id, actor)
        return await view(document_id)

    @router.post("/start-checks/{check_id}/skip", summary="Continue without a red start check")
    async def skip_start(document_id: UUID, check_id: UUID) -> DevelopmentOut:
        await need().skip_start(document_id, check_id, actor)
        return await view(document_id)

    return router
