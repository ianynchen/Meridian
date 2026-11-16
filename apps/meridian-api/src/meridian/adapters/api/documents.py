"""The slice-1 routes: documents, the suggestion decision, runs (journey §1, §5).

Transport only: every rule lives in `AuthoringService` and `DraftRunner`; a refusal they
raise is mapped to a status by `install_error_handlers`.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from binnacle_core import Actor
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from meridian.adapters.api.schemas import (
    Accepted,
    AcceptIn,
    Created,
    DocumentDetail,
    DocumentOut,
    DocumentSummary,
    ErrorOut,
    ItemOut,
    NewDocumentIn,
    RejectIn,
    RevisionOut,
    RunOut,
    Started,
    SuggestionOut,
)
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import AuthoringService, ChecksFailed, render_markdown
from meridian.application.ports import DocumentRow, ProposalPending, RunInProgress, RunRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration


@dataclass(frozen=True)
class AppDeps:
    """What the app is built around (injected, never global)."""

    service: AuthoringService
    runner: DraftRunner
    declaration: Declaration
    operator: Actor
    portal_origin: str


_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorOut} for code in (400, 404, 409)}


#: A save re-checks the content it stores, so accept can answer 422 with the findings.
_SAVE_ERRORS: dict[int | str, dict[str, Any]] = {**_ERRORS, 422: {"model": ErrorOut}}


def _run_out(run: RunRow) -> RunOut:
    return RunOut(
        id=run.id,
        verb=run.verb,
        state=run.state,
        reason=run.reason,
        attempts=run.attempts,
        started_at=run.started_at,
        ended_at=run.ended_at,
    )


def _document_out(doc: DocumentRow) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        doc_type=doc.doc_type,
        prefix=doc.prefix,
        title=doc.title,
        brief_problem=doc.brief_problem,
        brief_proposal=doc.brief_proposal,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def install_error_handlers(app: FastAPI) -> None:
    """Map the core's refusals to statuses (most specific class wins)."""

    def reply(
        status: int, detail: str, findings: list[dict[str, object]] | None = None
    ) -> Response:
        body: dict[str, object] = {"detail": detail}
        if findings is not None:
            body["findings"] = findings
        return JSONResponse(body, status_code=status)

    @app.exception_handler(RunInProgress)
    async def _in_progress(_: Request, exc: RunInProgress) -> Response:
        return reply(409, "A run is already working on this document")

    @app.exception_handler(ProposalPending)
    async def _pending(_: Request, exc: ProposalPending) -> Response:
        return reply(409, "A suggestion is waiting; accept or reject it first.")

    @app.exception_handler(ChecksFailed)
    async def _checks(_: Request, exc: ChecksFailed) -> Response:
        return reply(422, str(exc), [f.model_dump() for f in exc.findings])

    @app.exception_handler(LookupError)
    async def _missing(_: Request, exc: LookupError) -> Response:
        return reply(404, str(exc) or "Not found")

    @app.exception_handler(ValueError)
    async def _refused(_: Request, exc: ValueError) -> Response:
        return reply(400, str(exc))


def documents_router(deps: AppDeps) -> APIRouter:
    router = APIRouter()
    service = deps.service

    async def running_run(document_id: UUID) -> RunRow | None:
        runs = await service.runs_for(document_id)
        return runs[0] if runs and runs[0].state == "running" else None

    async def refuse_while_running(document_id: UUID) -> None:
        """A decision made while a run works answers 409, not "no live suggestion": the
        store's run lock refuses the write too, but only after it looked for the proposal."""
        if await running_run(document_id) is not None:
            raise RunInProgress(str(document_id))

    @router.get("/documents", summary="List documents, newest first")
    async def list_documents() -> list[DocumentSummary]:
        out = []
        for doc in await service.list_documents():
            running = await running_run(doc.id)
            out.append(
                DocumentSummary(
                    id=doc.id,
                    doc_type=doc.doc_type,
                    title=doc.title,
                    state=doc.state,
                    running_run=None if running is None else _run_out(running),
                )
            )
        return out

    @router.post(
        "/documents", status_code=201, responses=_ERRORS, summary="Create a PRD and start its draft"
    )
    async def create_document(body: NewDocumentIn) -> Created:
        doc = await service.create_document(
            doc_type="prd",
            title=body.title,
            prefix=body.prefix,
            brief_problem=body.brief_problem,
            brief_proposal=body.brief_proposal,
            actor=deps.operator,
        )
        run = await deps.runner.start_prd_draft(doc.id)
        return Created(document_id=doc.id, run=_run_out(run))

    @router.get("/documents/{document_id}", responses=_ERRORS, summary="One document in full")
    async def get_document(document_id: UUID) -> DocumentDetail:
        view = await service.document_view(document_id)
        doc = view.document

        def markdown(content: object) -> str:
            return render_markdown(
                deps.declaration, doc.title, StoredContent.model_validate(content)
            )

        texts: dict[UUID, str] = {}
        for message in await service.thread_messages(document_id):
            texts.setdefault(message.thread_id, message.body)
        runs = await service.runs_for(document_id)
        rev, live = view.latest_revision, view.live_proposal
        return DocumentDetail(
            document=_document_out(doc),
            state=doc.state,
            revision=None
            if rev is None
            else RevisionOut(seq=rev.seq, markdown=markdown(rev.content)),
            suggestion=None
            if live is None
            else SuggestionOut(id=live.id, markdown=markdown(live.content)),
            items=[
                ItemOut(
                    id=t.id,
                    kind=t.kind,
                    severity=t.severity,
                    block_id=t.block_id,
                    text=texts.get(t.id, ""),
                )
                for t in view.open_threads
            ],
            run=_run_out(runs[0]) if runs else None,
        )

    @router.post(
        "/documents/{document_id}/suggestion/accept",
        responses=_SAVE_ERRORS,
        summary="Accept the suggestion as the next revision",
    )
    async def accept(document_id: UUID, body: AcceptIn) -> Accepted:
        await refuse_while_running(document_id)
        revision = await service.save(
            document_id, base_seq=None, proposal_id=body.suggestion_id, actor=deps.operator
        )
        return Accepted(revision_seq=revision.seq)

    @router.post(
        "/documents/{document_id}/suggestion/reject",
        status_code=204,
        responses=_ERRORS,
        summary="Reject the suggestion with a reason",
    )
    async def reject(document_id: UUID, body: RejectIn) -> Response:
        await refuse_while_running(document_id)
        await service.reject_proposal(document_id, body.reason, deps.operator)
        return Response(status_code=204)

    @router.post(
        "/documents/{document_id}/draft",
        status_code=202,
        responses=_ERRORS,
        summary="Start the first draft again",
    )
    async def draft(document_id: UUID) -> Started:
        return Started(run=_run_out(await deps.runner.start_prd_draft(document_id)))

    @router.get("/runs/{run_id}", responses=_ERRORS, summary="One agent run")
    async def get_run(run_id: UUID) -> RunOut:
        return _run_out(await service.get_run(run_id))

    return router
