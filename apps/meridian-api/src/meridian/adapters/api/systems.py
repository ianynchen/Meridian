"""The systems routes (MERIDIAN-139): systems, their repos, the scan, the scanned documents.

Transport only: `SystemsService` holds every rule and text; its refusals reach a status
through the app's handlers (`ScanActive`, `ScanRefused` → 409; `ValueError` → 400;
`LookupError` → 404).
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import (
    CheckIn,
    CheckOut,
    ErrorOut,
    RepoIn,
    RepoLastScanOut,
    RepoOut,
    RepoRowOut,
    ScanButtonOut,
    ScanOut,
    ScanQueuedOut,
    SystemDetailOut,
    SystemDocumentInfoOut,
    SystemDocumentOut,
    SystemIn,
    SystemOut,
    SystemOverviewOut,
    TagOut,
)
from meridian.application.ports import ScanRow
from meridian.application.systems.service import RepoView, SystemOverview, SystemsService

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (400, 404, 409, 503)
}


def _scan(row: ScanRow | None) -> ScanOut | None:
    return None if row is None else ScanOut.model_validate(row, from_attributes=True)


def _overview(view: SystemOverview) -> SystemOverviewOut:
    return SystemOverviewOut(
        **SystemOut.model_validate(view.system, from_attributes=True).model_dump(),
        repos=[
            RepoLastScanOut(
                **RepoRowOut.model_validate(row.repo, from_attributes=True).model_dump(),
                last_scan=_scan(row.last),
            )
            for row in view.repos
        ],
        tags=[TagOut.model_validate(tag, from_attributes=True) for tag in view.tags],
        last_scan_at=view.last_scan_at,
    )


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


def systems_router(systems: SystemsService | None) -> APIRouter:
    router = APIRouter(prefix="/systems", tags=["systems"], responses=_ERRORS)

    def need() -> SystemsService:
        if systems is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Systems are not set up")
        return systems

    @router.get("", summary="The systems, each repo with its last scan")
    async def list_systems() -> list[SystemOverviewOut]:
        return [_overview(view) for view in await need().systems_overview()]

    @router.post("", status_code=201, summary="Add a system")
    async def create_system(body: SystemIn) -> SystemOut:
        row = await need().create_system(body.name, body.issues_url)
        return SystemOut.model_validate(row, from_attributes=True)

    @router.get("/{system_id}", summary="A system: its repos, their states and documents")
    async def get_system(system_id: UUID) -> SystemDetailOut:
        detail = await need().system_detail(system_id)
        return SystemDetailOut(
            system=SystemOut.model_validate(detail.system, from_attributes=True),
            repos=[_repo(view) for view in detail.repos],
            sextant_version=detail.sextant_version,
            scan_button=ScanButtonOut.model_validate(detail.scan_button, from_attributes=True),
        )

    @router.put("/{system_id}", summary="Change a system's name or issues link")
    async def update_system(system_id: UUID, body: SystemIn) -> SystemOut:
        row = await need().update_system(system_id, body.name, body.issues_url)
        return SystemOut.model_validate(row, from_attributes=True)

    @router.delete("/{system_id}", status_code=204, summary="Delete a system and its repos")
    async def delete_system(system_id: UUID) -> None:
        await need().delete_system(system_id)

    @router.post("/{system_id}/repos", status_code=201, summary="Add a repo to a system")
    async def add_repo(system_id: UUID, body: RepoIn) -> RepoRowOut:
        row = await need().add_repo(system_id, body.url, body.branch, body.issues_url, body.name)
        return RepoRowOut.model_validate(row, from_attributes=True)

    @router.put("/{system_id}/repos/{repo_id}", summary="Change a repo")
    async def update_repo(system_id: UUID, repo_id: UUID, body: RepoIn) -> RepoRowOut:
        row = await need().update_repo(
            system_id, repo_id, body.url, body.branch, body.issues_url, body.name
        )
        return RepoRowOut.model_validate(row, from_attributes=True)

    @router.put("/{system_id}/repos/{repo_id}/check", summary="Confirm a repo's check command")
    async def confirm_check(system_id: UUID, repo_id: UUID, body: CheckIn) -> RepoRowOut:
        row = await need().confirm_check(system_id, repo_id, body.command, body.has_ci)
        return RepoRowOut.model_validate(row, from_attributes=True)

    @router.delete("/{system_id}/repos/{repo_id}", status_code=204, summary="Remove a repo")
    async def remove_repo(system_id: UUID, repo_id: UUID) -> None:
        await need().remove_repo(system_id, repo_id)

    @router.post("/{system_id}/scan", status_code=202, summary="Scan the repos that need it")
    async def scan(system_id: UUID) -> ScanQueuedOut:
        return ScanQueuedOut(queued=[repo.url for repo in await need().start_scan(system_id)])

    @router.get(
        "/{system_id}/repos/{repo_id}/documents/{doc_id}",
        summary="One scanned document: its Markdown, commit and Sextant version",
    )
    async def get_document(system_id: UUID, repo_id: UUID, doc_id: UUID) -> SystemDocumentOut:
        system, repo, found = await need().document(system_id, repo_id, doc_id)
        return SystemDocumentOut(
            name=found.info.name,
            markdown=found.markdown,
            commit=found.commit,
            sextant_version=found.sextant_version,
            scanned_at=found.finished_at,
            system_name=system.name,
            repo_url=repo.url,
            branch=repo.branch,
        )

    return router
