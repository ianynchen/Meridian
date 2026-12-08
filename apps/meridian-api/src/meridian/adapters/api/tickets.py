"""The tickets routes (MERIDIAN-145): the ticket of each work order of a TDD's work queue, and
the press that makes them.

Transport only: `TicketService` holds every rule and text; its refusals reach a status through
the app's handlers (`TicketsRefused` → 409; `ValueError` → 400; `LookupError` → 404).
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from meridian.adapters.api.schemas import ErrorOut, TicketsOut
from meridian.application.tickets.service import NO_QUEUE, TicketService

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut} for code in (400, 404, 409, 503)
}


def tickets_router(tickets: TicketService | None) -> APIRouter:
    router = APIRouter(prefix="/documents/{document_id}/tickets", responses=_ERRORS)

    def need() -> TicketService:
        if tickets is None:  # only the OpenAPI dump builds the app without it
            raise HTTPException(503, "Tickets are not set up")
        return tickets

    async def view(document_id: UUID) -> TicketsOut:
        found = await need().tickets_view(document_id)
        if found is None:
            raise LookupError(NO_QUEUE)
        return TicketsOut.model_validate(found, from_attributes=True)

    @router.get("", summary="The ticket of each wave work order, and the skipped ones")
    async def get_tickets(document_id: UUID) -> TicketsOut:
        return await view(document_id)

    @router.post("", status_code=202, summary="Make the tickets that are not made yet")
    async def make_tickets(document_id: UUID) -> TicketsOut:
        await need().start(document_id)
        return await view(document_id)

    return router
