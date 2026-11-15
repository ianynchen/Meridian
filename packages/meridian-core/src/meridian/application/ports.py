"""Ports the application layer depends on; adapters implement them."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from meridian.domain.registry import Source


class RecordSource(Protocol):
    """Where decision-record text comes from. The filesystem adapter is the first."""

    def discover(self, source: Source) -> Iterable[tuple[str, str]]:
        """Yield `(origin, text)` for every record file of `source`."""
        ...

    def read_bytes(self, origin: str) -> bytes:
        """Return the bytes on disk of the record file `origin`, as yielded by `discover`.

        `discover` decodes and normalises text; this does not. Raises `ValueError` when
        `origin` lies outside the source's root, and `OSError` when it cannot be read.
        """
        ...

    def siblings_with_decisions(self) -> Iterable[str]:
        """Yield names of sibling repos with a top-level `docs/decisions` or `docs/adr`."""
        ...


class EmbedderError(RuntimeError):
    """The embedder could not produce valid vectors.

    Raised when the embedding library is absent, the model cannot be loaded, or
    the model returns the wrong number of vectors or a vector of the wrong
    length. Callers catch this one type; nothing wider.
    """


type Json = Any  # a JSON value as the driver hands it back: dict, list, str, number or None


class StaleBase(ValueError):
    """A save named a base revision that is no longer the document's latest."""


class StaleRevision(ValueError):
    """A ratification named a revision that is no longer the document's latest."""


class ProposalNotLive(ValueError):
    """The proposal acted on is not the document's live proposal."""


class ProposalPending(Exception):
    """A save named no proposal while one is live (the DEC-0012 lock): save the live
    proposal by naming it -- edits may ride on top -- or reject it first."""


class StaleThreads(ValueError):
    """A ratification's items snapshot no longer matches the document's threads."""


class LiveProposal(ValueError):
    """A ratification was attempted while the document has a live proposal."""


class DocumentNotFound(LookupError):
    """No document with that id."""


class ThreadNotFound(LookupError):
    """No thread with that id."""


@dataclass(frozen=True)
class NewDocument:
    id: UUID
    doc_type: str
    stream: str
    prefix: str
    title: str
    created_by: str
    parent_id: UUID | None = None
    feature_node_id: UUID | None = None
    brief_problem: str | None = None
    brief_proposal: str | None = None


@dataclass(frozen=True)
class DocumentRow:
    """A document; `state` is the derived `document_state` view's reading (spec §3)."""

    id: UUID
    doc_type: str
    stream: str
    parent_id: UUID | None
    prefix: str
    feature_node_id: UUID | None
    title: str
    brief_problem: str | None
    brief_proposal: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    state: str


@dataclass(frozen=True)
class NewRevision:
    """A save. `base_seq` is the latest seq the saver saw (None: the first revision)."""

    id: UUID
    document_id: UUID
    base_seq: int | None
    content: Json
    content_hash: str
    declaration_version: int
    saved_by: str


@dataclass(frozen=True)
class RevisionRow:
    id: UUID
    document_id: UUID
    seq: int
    content: Json
    content_hash: str
    declaration_version: int
    saved_by: str
    created_at: datetime


@dataclass(frozen=True)
class NewProposal:
    id: UUID
    document_id: UUID
    base_revision_id: UUID | None
    content: Json
    authored_by: str
    change_list: Json = None


@dataclass(frozen=True)
class ProposalRow:
    id: UUID
    document_id: UUID
    base_revision_id: UUID | None
    content: Json
    change_list: Json
    authored_by: str
    state: str
    state_reason: str | None
    saved_revision_id: UUID | None
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class ThreadClose:
    """Move a thread to `state` with `reason`; `decided_on` is the deciding revision."""

    thread_id: UUID
    state: str
    reason: str | None
    decided_on: UUID | None


@dataclass(frozen=True)
class ThreadReanchor:
    """Move an open thread to `block_id`: the successor carrying its deleted block's
    normalized content (document-storage §5). `note` is the engine's message naming the
    old and new block ids, written with the move so the original anchor is never lost."""

    thread_id: UUID
    block_id: str
    note: "NewThreadMessage"


@dataclass(frozen=True)
class NewThread:
    id: UUID
    document_id: UUID
    block_id: str
    kind: str
    severity: str | None = None
    class_: str | None = None
    raised_against: str | None = None
    raised_on_proposal: UUID | None = None
    raised_on_revision: UUID | None = None
    anchor_meta: Json = None


@dataclass(frozen=True)
class ThreadRow:
    id: UUID
    document_id: UUID
    block_id: str
    kind: str
    severity: str | None
    class_: str | None
    raised_against: str | None
    state: str
    state_reason: str | None
    raised_on_proposal: UUID | None
    raised_on_revision: UUID | None
    decided_on_revision: UUID | None
    anchor_meta: Json
    created_at: datetime


@dataclass(frozen=True)
class NewThreadMessage:
    id: UUID
    thread_id: UUID
    body: str
    author: str


@dataclass(frozen=True)
class ThreadMessageRow:
    id: UUID
    thread_id: UUID
    body: str
    author: str
    created_at: datetime


@dataclass(frozen=True)
class NewRatification:
    id: UUID
    document_id: UUID
    revision_id: UUID
    content_hash: str
    ratified_by: str
    ratified_at: datetime
    items_snapshot: Json
    majors_acknowledged_by: str | None = None
    majors_acknowledged_at: datetime | None = None
    parent_ratification_id: UUID | None = None


@dataclass(frozen=True)
class RatificationRow:
    id: UUID
    document_id: UUID
    revision_id: UUID
    content_hash: str
    ratified_by: str
    ratified_at: datetime
    items_snapshot: Json
    majors_acknowledged_by: str | None
    majors_acknowledged_at: datetime | None
    parent_ratification_id: UUID | None


def items_snapshot(threads: Sequence[ThreadRow]) -> list[dict[str, object]]:
    """A ratification's record of `threads` (every thread, open or closed, oldest first):
    id, kind, severity, state and block id each. One home for the shape, because the
    service builds it and the store verifies it inside the recording transaction."""
    return [
        {
            "id": str(t.id),
            "kind": t.kind,
            "severity": t.severity,
            "state": t.state,
            "block_id": t.block_id,
        }
        for t in threads
    ]


class DocumentStore(Protocol):
    """Documents, revisions, proposals, threads, ratifications. Each method is one
    transaction; the composites carry spec §4-§6's same-transaction rules.

    Constraint violations surface as the driver's integrity errors (human-only saves and
    ratifications, one live proposal, the PRD brief rule): the services check first, the
    schema is the backstop.
    """

    async def create_document(self, row: NewDocument) -> DocumentRow: ...

    async def get_document(self, document_id: UUID) -> DocumentRow | None: ...

    async def insert_proposal(
        self,
        proposal: NewProposal,
        withdraw_orphans: Sequence[ThreadClose],
        threads: Sequence[tuple[NewThread, NewThreadMessage]] = (),
        reanchors: Sequence[ThreadReanchor] = (),
    ) -> ProposalRow:
        """Supersede any live proposal, withdraw `withdraw_orphans`, move `reanchors`, insert
        `proposal`, and insert `threads` (each with its first message) -- all in one
        transaction, so a crash
        never leaves a proposal without the review items that came with it. The pairs are
        passed alongside rather than as a `NewThread` field because a message needs its own
        id and author; `insert_threads`/`add_message` stay for standalone comments.
        An orphan already settled since the closes were computed keeps its settlement.
        Raises `DocumentNotFound`, or `ThreadNotFound` for an unknown orphan thread."""
        ...

    async def reject_proposal(
        self, proposal_id: UUID, reason: str, orphan_closes: Sequence[ThreadClose]
    ) -> None:
        """Raises `ProposalNotLive` when the proposal is not live. An orphan already settled
        since the closes were computed keeps its settlement."""
        ...

    async def live_proposal(self, document_id: UUID) -> ProposalRow | None: ...

    async def save_revision(
        self,
        revision: NewRevision,
        saved_proposal_id: UUID | None,
        thread_closes: Sequence[ThreadClose],
        thread_reanchors: Sequence[ThreadReanchor] = (),
    ) -> RevisionRow:
        """Moves `thread_reanchors` (each with its note), then applies `thread_closes`,
        with the revision. A thread settled meanwhile is not moved and gets no note. Raises `StaleBase` unless `revision.base_seq`
        is the latest seq, `ProposalNotLive` when `saved_proposal_id` is not the live
        proposal, `ProposalPending` when it is None and a proposal is live (the DEC-0012
        lock, checked under the document lock so it is never raced),
        `DocumentNotFound`, and `ThreadNotFound` for an unknown thread close. A thread
        settled since the closes were computed keeps its settlement (it is skipped)."""
        ...

    async def latest_revision(self, document_id: UUID) -> RevisionRow | None: ...

    async def revision(self, document_id: UUID, seq: int) -> RevisionRow | None: ...

    async def insert_threads(
        self, threads: Sequence[NewThread], messages: Sequence[NewThreadMessage] = ()
    ) -> list[ThreadRow]:
        """Insert `threads`, then `messages` (their first messages, if any), in one
        transaction."""
        ...

    async def add_message(self, message: NewThreadMessage) -> ThreadMessageRow: ...

    async def set_thread_state(
        self, thread_id: UUID, state: str, reason: str | None, decided_on: UUID | None
    ) -> None:
        """Raises `ThreadNotFound`."""
        ...

    async def open_threads(self, document_id: UUID) -> list[ThreadRow]: ...

    async def threads(self, document_id: UUID) -> list[ThreadRow]:
        """Every thread of the document, open or closed, oldest first."""
        ...

    async def get_thread(self, thread_id: UUID) -> ThreadRow | None: ...

    async def record_ratification(
        self, ratification: NewRatification, outbox_payload: Json
    ) -> RatificationRow:
        """Inserts the ratification and its `document_ratified` outbox row (occurred_at =
        ratified_at). Raises `StaleRevision` unless the revision is still the latest,
        `LiveProposal` while the document has a live proposal, `StaleThreads` unless
        `items_snapshot` is `items_snapshot(threads)` as read inside the transaction --
        the rows are share-locked until commit, so the snapshot is exactly the threads
        the ratification stands on -- and `DocumentNotFound`."""
        ...

    async def ratifications(self, document_id: UUID) -> list[RatificationRow]: ...
