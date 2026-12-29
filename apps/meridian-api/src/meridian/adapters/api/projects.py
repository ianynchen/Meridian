"""The project routes (MERIDIAN-277).

Transport only: `ProjectsService` holds every rule and text; `ProjectRefused` is a 409.
"""

from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    ErrorOut,
    MarkIn,
    NeedIn,
    ProjectCountsOut,
    ProjectOut,
    ProjectsOut,
    SystemChoiceIn,
)
from meridian.application.projects.overview import ProjectView, counts
from meridian.application.projects.service import ProjectsService

_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (400, 404, 409)}


def _project_out(view: ProjectView) -> ProjectOut:
    return ProjectOut.model_validate({**vars(view.progress), **vars(view)}, from_attributes=True)


def projects_router(projects: ProjectsService | None, operator: Actor) -> APIRouter:
    router = APIRouter(prefix="/projects", responses=_ERRORS)

    def need() -> ProjectsService:
        if projects is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Projects are not set up")
        return projects

    @router.get("", summary="All projects with their progress, in the order of the page")
    async def list_projects() -> ProjectsOut:
        views = await need().overview.all()
        return ProjectsOut(
            counts=ProjectCountsOut(**counts(views)), projects=[_project_out(v) for v in views]
        )

    @router.get("/{project_id}", summary="A project with its progress")
    async def get_project(project_id: UUID) -> ProjectOut:
        return _project_out(await need().overview.one(project_id))

    @router.put(
        "/{project_id}/system", status_code=204, summary="Choose the system of a project, or none"
    )
    async def choose_system(project_id: UUID, body: SystemChoiceIn) -> None:
        await need().choose_system(project_id, body.system_id, operator)

    @router.post(
        "/{project_id}/needs", status_code=204, summary="Add a project that this one needs"
    )
    async def depend(project_id: UUID, body: NeedIn) -> None:
        await need().depend(project_id, body.project_id, operator)

    @router.delete("/{project_id}/needs/{needs_id}", status_code=204, summary="Remove a dependency")
    async def release(project_id: UUID, needs_id: UUID) -> None:
        await need().release(project_id, needs_id, operator)

    @router.post("/{project_id}/mark", status_code=204, summary="Mark a project as done or stopped")
    async def mark(project_id: UUID, body: MarkIn) -> None:
        await need().mark(project_id, body.mark, operator)

    @router.post("/{project_id}/reopen", status_code=204, summary="Take the mark away")
    async def reopen(project_id: UUID) -> None:
        await need().reopen(project_id, operator)

    return router
