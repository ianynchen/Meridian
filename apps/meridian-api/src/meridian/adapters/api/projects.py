"""The project routes (MERIDIAN-277).

Transport only: `ProjectsService` holds every rule and text; `ProjectRefused` is a 409.
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter

from meridian.adapters.api.schemas import ErrorOut, MarkIn, NeedIn, SystemChoiceIn
from meridian.application.projects.service import ProjectsService

_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (400, 404, 409)}


def projects_router(projects: ProjectsService, operator: Actor) -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}", responses=_ERRORS)

    @router.put("/system", status_code=204, summary="Choose the system of a project, or none")
    async def choose_system(project_id: UUID, body: SystemChoiceIn) -> None:
        await projects.choose_system(project_id, body.system_id, operator)

    @router.post("/needs", status_code=204, summary="Add a project that this one needs")
    async def depend(project_id: UUID, body: NeedIn) -> None:
        await projects.depend(project_id, body.project_id, operator)

    @router.delete("/needs/{needs_id}", status_code=204, summary="Remove a dependency")
    async def release(project_id: UUID, needs_id: UUID) -> None:
        await projects.release(project_id, needs_id, operator)

    @router.post("/mark", status_code=204, summary="Mark a project as done or stopped")
    async def mark(project_id: UUID, body: MarkIn) -> None:
        await projects.mark(project_id, body.mark, operator)

    @router.post("/reopen", status_code=204, summary="Take the mark away")
    async def reopen(project_id: UUID) -> None:
        await projects.reopen(project_id, operator)

    return router
