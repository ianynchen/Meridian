"""Response and request models of the REST surface.

Pydantic models rather than dicts so every shape appears in the OpenAPI document, from
which the portal's TypeScript types are generated (ARCHITECTURE §6).
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class RunOut(BaseModel):
    id: UUID
    verb: str
    state: str
    reason: str | None
    attempts: int
    started_at: datetime
    ended_at: datetime | None


class DocumentSummary(BaseModel):
    id: UUID
    doc_type: str
    title: str
    state: str
    running_run: RunOut | None


class DocumentOut(BaseModel):
    id: UUID
    doc_type: str
    prefix: str
    title: str
    brief_problem: str | None
    brief_proposal: str | None
    created_at: datetime
    updated_at: datetime


class RevisionOut(BaseModel):
    seq: int
    markdown: str


class SuggestionOut(BaseModel):
    id: UUID
    markdown: str


class ItemOut(BaseModel):
    id: UUID
    kind: str
    severity: str | None
    block_id: str
    text: str


class DocumentDetail(BaseModel):
    document: DocumentOut
    state: str
    revision: RevisionOut | None
    suggestion: SuggestionOut | None
    items: list[ItemOut]
    run: RunOut | None


class NewDocumentIn(BaseModel):
    title: str
    prefix: str
    brief_problem: str
    brief_proposal: str


class Created(BaseModel):
    document_id: UUID
    run: RunOut


class Started(BaseModel):
    run: RunOut


class AcceptIn(BaseModel):
    suggestion_id: UUID


class Accepted(BaseModel):
    revision_seq: int


class RejectIn(BaseModel):
    reason: str


class FindingOut(BaseModel):
    code: str
    section: str | None
    item: str | None
    field: str | None
    message: str


class ErrorOut(BaseModel):
    """Every error body: a message, and the check findings of a refused submission."""

    detail: str
    findings: list[FindingOut] | None = None
