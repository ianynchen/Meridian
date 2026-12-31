"""The systems routes (MERIDIAN-139, MERIDIAN-219): systems and their modules, repos and the
scan, the scanned documents, the modules of the repos.

Transport only: `SystemsService` holds every rule and text; its refusals reach a status
through the app's handlers (`ScanActive`, `ScanRefused` → 409; `ValueError` → 400;
`LookupError` → 404).
"""

import dataclasses
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    AddableOut,
    CheckIn,
    CheckOut,
    DocRef,
    ErrorOut,
    MemberOut,
    ModuleAddIn,
    ModuleConfirmIn,
    ModuleEditIn,
    ModuleLinkIn,
    ModuleOut,
    ModuleRepoIn,
    ModulesIn,
    RepoIn,
    RepoModulesOut,
    RepoOut,
    RepoRowOut,
    ReposOut,
    ScanButtonOut,
    ScanOut,
    ScanQueuedOut,
    SystemDetailOut,
    SystemDocumentInfoOut,
    SystemDocumentOut,
    SystemIn,
    SystemOut,
    SystemOverviewOut,
    SystemProjectOut,
    TagOut,
)
from meridian.application.authoring import AuthoringService
from meridian.application.ports import DocumentNotFound, ScanRow
from meridian.application.projects.service import ProjectsService
from meridian.application.systems.modules import RepoModules
from meridian.application.systems.service import RepoView, SystemsService

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (400, 404, 409, 503)
}


def _scan(row: ScanRow | None) -> ScanOut | None:
    return None if row is None else ScanOut.model_validate(row, from_attributes=True)


def _repo(view: RepoView) -> RepoOut:
    return RepoOut(
        **RepoRowOut.model_validate(view.repo, from_attributes=True).model_dump(),
        main_now=view.main_now,
        read_error=view.read_error,
        need=view.need.reason if view.need else None,
        state=view.state,
        tag=TagOut.model_validate(view.tag, from_attributes=True),
        last_ok=_scan(view.last_ok),
        last=_scan(view.last),
        documents=[
            SystemDocumentInfoOut.model_validate(doc, from_attributes=True)
            for doc in view.documents
        ],
        install_error=view.install_error,
        enrich=view.enrich,
        nothing_read=view.nothing_read,
        documents_from=view.documents_from,
        check=CheckOut.model_validate(view.check, from_attributes=True),
    )


def _repo_modules(view: RepoModules) -> dict[str, Any]:
    return {
        "repo": view.repo,
        "scanned_at": view.last_ok.finished_at if view.last_ok else None,
        "commit": view.last_ok.commit if view.last_ok else None,
        "modules": view.modules,
    }


def _row(row: object) -> RepoRowOut:
    return RepoRowOut.model_validate(row, from_attributes=True)


def _planned_by(view: object) -> set[UUID]:
    """The `planned_by` ids that a view holds (its rows are nested in dataclasses and lists)."""
    if dataclasses.is_dataclass(view) and not isinstance(view, type):
        found: set[UUID] = set()
        for field in dataclasses.fields(view):
            value = getattr(view, field.name)
            if field.name == "planned_by":
                if value is not None:
                    found.add(value)
            else:
                found |= _planned_by(value)
        return found
    if isinstance(view, list | tuple):
        return set().union(*map(_planned_by, view))
    return set()


def systems_router(
    systems: SystemsService | None,
    authoring: AuthoringService,
    projects: ProjectsService | None = None,
) -> APIRouter:
    router = APIRouter(tags=["systems"], responses=_ERRORS)

    def need() -> SystemsService:
        if systems is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Systems are not set up")
        return systems

    async def refs(*views: object) -> dict[str, Any]:
        """The validation context that gives each `planned_by` its title. One read for each
        different document; a document that does not exist has no entry."""
        docs: dict[UUID, DocRef] = {}
        for doc_id in set().union(*map(_planned_by, views)):
            try:
                docs[doc_id] = DocRef(id=doc_id, title=(await authoring.document(doc_id)).title)
            except DocumentNotFound:
                pass
        return {"docs": docs}

    async def system_out(row: object) -> SystemOut:
        return SystemOut.model_validate(row, from_attributes=True, context=await refs(row))

    async def module_out(row: object) -> ModuleOut:
        return ModuleOut.model_validate(row, from_attributes=True, context=await refs(row))

    # -- systems and their members

    @router.get("/systems", summary="The systems, each with its modules")
    async def list_systems() -> list[SystemOverviewOut]:
        views = await need().systems_overview()
        context = await refs(views)
        return [
            SystemOverviewOut.model_validate(view, from_attributes=True, context=context)
            for view in views
        ]

    @router.post("/systems", status_code=201, summary="Add a system")
    async def create_system(body: SystemIn) -> SystemOut:
        return await system_out(await need().create_system(body.name, body.issues_url))

    @router.get("/systems/{system_id}", summary="A system: its modules, and the ones to add")
    async def get_system(system_id: UUID) -> SystemDetailOut:
        detail = await need().system_detail(system_id)
        context = await refs(detail)
        views = [] if projects is None else await projects.overview.of_system(system_id)
        return SystemDetailOut(
            system=SystemOut.model_validate(detail.system, from_attributes=True, context=context),
            members=[
                MemberOut.model_validate(m, from_attributes=True, context=context)
                for m in detail.members
            ],
            addable=[
                AddableOut.model_validate(
                    {"module": m, "repo": r}, from_attributes=True, context=context
                )
                for m, r in detail.addable
            ],
            add_why=detail.add_why,
            projects=[
                SystemProjectOut(id=v.id, title=v.title, state=v.progress.state) for v in views
            ],
        )

    @router.put("/systems/{system_id}", summary="Change a system's name or issues link")
    async def update_system(system_id: UUID, body: SystemIn) -> SystemOut:
        return await system_out(await need().update_system(system_id, body.name, body.issues_url))

    @router.post("/systems/{system_id}/confirm", summary="Confirm a planned system")
    async def confirm_system(system_id: UUID) -> SystemOut:
        return await system_out(await need().confirm_system(system_id))

    @router.delete("/systems/{system_id}", status_code=204, summary="Delete a system")
    async def delete_system(system_id: UUID) -> None:
        await need().delete_system(system_id)

    @router.post("/systems/{system_id}/modules", status_code=204, summary="Add modules")
    async def add_modules(system_id: UUID, body: ModulesIn) -> None:
        await need().add_modules(system_id, body.module_ids)

    @router.delete(
        "/systems/{system_id}/modules/{module_id}", status_code=204, summary="Remove a module"
    )
    async def remove_module(system_id: UUID, module_id: UUID) -> None:
        await need().remove_module(system_id, module_id)

    # -- repos

    @router.get("/repos", summary="The repos, their states and documents")
    async def list_repos() -> ReposOut:
        view = await need().repos_view()
        return ReposOut(
            repos=[_repo(v) for v in view.repos],
            sextant_version=view.sextant_version,
            scan_button=ScanButtonOut.model_validate(view.scan_button, from_attributes=True),
        )

    @router.post("/repos", status_code=201, summary="Add a repo")
    async def add_repo(body: RepoIn) -> RepoRowOut:
        return _row(await need().add_repo(body.url, body.branch, body.issues_url, body.name))

    @router.put("/repos/{repo_id}", summary="Change a repo")
    async def update_repo(repo_id: UUID, body: RepoIn) -> RepoRowOut:
        row = await need().update_repo(repo_id, body.url, body.branch, body.issues_url, body.name)
        return _row(row)

    @router.put("/repos/{repo_id}/check", summary="Confirm a repo's check and start commands")
    async def confirm_check(repo_id: UUID, body: CheckIn) -> RepoRowOut:
        return _row(
            await need().confirm_check(repo_id, body.command, body.has_ci, body.start_command)
        )

    @router.delete("/repos/{repo_id}", status_code=204, summary="Remove a repo")
    async def remove_repo(repo_id: UUID) -> None:
        await need().remove_repo(repo_id)

    @router.post("/repos/scan", status_code=202, summary="Scan the repos that need it")
    async def scan() -> ScanQueuedOut:
        return ScanQueuedOut(queued=[repo.url for repo in await need().start_scan()])

    @router.get(
        "/repos/{repo_id}/documents/{doc_id}",
        summary="One scanned document: its Markdown, commit and Sextant version",
    )
    async def get_document(repo_id: UUID, doc_id: UUID) -> SystemDocumentOut:
        repo, found = await need().document(repo_id, doc_id)
        return SystemDocumentOut(
            name=found.info.name,
            markdown=found.markdown,
            commit=found.commit,
            sextant_version=found.sextant_version,
            scanned_at=found.finished_at,
            repo_url=repo.url,
            repo_name=repo.name,
            branch=repo.branch,
        )

    # -- modules

    @router.get("/modules", summary="The modules of each repo")
    async def list_modules() -> list[RepoModulesOut]:
        views = await need().modules_view()
        context = await refs(views)
        return [
            RepoModulesOut.model_validate(_repo_modules(v), from_attributes=True, context=context)
            for v in views
        ]

    @router.post("/modules", status_code=201, summary="Add a module by hand")
    async def add_module(body: ModuleAddIn) -> ModuleOut:
        return await module_out(
            await need().add_module(body.repo_id, body.name, body.path, body.kind)
        )

    @router.put("/modules/{module_id}", summary="Change a module's name or kind")
    async def update_module(module_id: UUID, body: ModuleEditIn) -> ModuleOut:
        return await module_out(await need().update_module(module_id, body.name, body.kind))

    @router.put("/modules/{module_id}/repo", summary="Give a planned module its repo")
    async def give_repo(module_id: UUID, body: ModuleRepoIn) -> ModuleOut:
        return await module_out(await need().give_repo(module_id, body.repo_id))

    @router.post("/modules/{module_id}/confirm", summary="Confirm a proposed module")
    async def confirm_module(module_id: UUID, body: ModuleConfirmIn) -> ModuleOut:
        return await module_out(await need().confirm_module(module_id, body.name))

    @router.post("/modules/{module_id}/ignore", status_code=204, summary="Ignore a module")
    async def ignore_module(module_id: UUID) -> None:
        await need().ignore_module(module_id)

    @router.post("/modules/{module_id}/retire", status_code=204, summary="Retire a module")
    async def retire_module(module_id: UUID) -> None:
        await need().retire_module(module_id)

    @router.post("/modules/{module_id}/link", summary="Link a module not found to a proposed one")
    async def link_module(module_id: UUID, body: ModuleLinkIn) -> ModuleOut:
        return await module_out(await need().link_module(module_id, body.to))

    return router
