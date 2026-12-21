"""The `IssueTracker` extension point (ARCHITECTURE §5.5; MERIDIAN-145 adds `find`, `block`
and `close`).

`TicketDocuments` is what the ticket service reads of the documents. The rest is the tracker.

A work order becomes a ticket and the outcome comes back; Meridian never
supervises the execution itself (P-7, DEC-0002). The port lives in the
application layer so the ticket service can use it; the adapters (Plane,
GitHub) live in `meridian.adapters.integrations`.

Contract notes, per GUIDELINES §9 ("extension points additionally document
required invariants, ordering and idempotency expectations"):

* **Ordering.** `create` is called only after the caller has written the
  `ticket_link` row carrying `dedupe_key`, and the row is reconciled from the
  returned handle afterwards. That ordering is what makes a timeout unable to
  double-create (FR-4.1d) — it is the caller's obligation, not the adapter's.
* **Idempotency.** `dedupe_key` is supplied by the caller and is stable for a
  work order and tracker. `find` returns the ticket made with that key, so a
  caller whose `create` reply was lost finds the ticket rather than making a
  second one.
* **Status is polled, never pushed.** `read_status` exists because MCP offers
  no subscriptions; adapters expose no callback surface.
* **Failure modes.** Every method raises `TrackerError` on a transport,
  authorisation or tracker failure, with a one-line text that never holds the
  token. An adapter raises rather than returning a sentinel: a work order
  silently not handed off is the FR-4.1 coverage gap this port exists to close.
"""

from dataclasses import dataclass
from typing import Final, Literal, Protocol
from uuid import UUID

from meridian.application.authoring import DocumentView
from meridian.application.docmodel.placement import Ratified
from meridian.application.ports import RevisionRow
from meridian.domain.authoring import StoredContent

#: The last line of a ticket's body is this and the dedupe key; GitHub's `find` matches it.
KEY_LINE: Final = "meridian-key: "


class TrackerError(RuntimeError):
    """A tracker call failed. The text is one line for the page and never holds the token."""


@dataclass(frozen=True)
class WorkOrderRef:
    """Identifies the work order being handed off."""

    tdd_id: str
    plan_id: str
    work_order: str


@dataclass(frozen=True)
class TicketBody:
    """The rendered ticket: rendering is the caller's, so an adapter formats for
    its tracker but does not decide what the ticket says (FR-4.1a, FR-4.1c)."""

    title: str
    markdown: str


@dataclass(frozen=True)
class TicketHandle:
    """What the tracker gave back, as stored on `ticket_link`: the REST id
    (`external_id`) and the number shown (`#12`, `BILL-12`)."""

    host: str
    target: str
    external_id: str
    number: str
    url: str


class BackLinks:
    """The Meridian-side references written onto the ticket so the two systems
    point at each other: the work order, its TDD, its FRDs.

    Opaque: `link_back` stays declared and unused in MERIDIAN-145.
    """


type TicketStatus = Literal["not_started", "started", "done"]
"""The tracker's current status for a ticket (FR-4.3)."""


class TicketDocuments(Protocol):
    """What the ticket service reads of the documents."""

    async def document_view(self, document_id: UUID) -> DocumentView:
        """The document with its latest revision, live proposal and open threads."""
        ...

    async def stored_revision(self, revision_id: UUID) -> StoredContent:
        """The content of one revision."""
        ...

    async def ratified_revision(self, document_id: UUID) -> RevisionRow | None:
        """The revision of the document's latest ratification, or None."""
        ...

    async def ratified_design(self, tdd_id: UUID) -> Ratified | None:
        """The TDD at its latest ratification, with the placement of that revision; None
        before one."""
        ...


class IssueTracker(Protocol):
    """A tracker Meridian can push work orders into and read outcomes from."""

    async def create(
        self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str
    ) -> TicketHandle: ...

    async def find(self, dedupe_key: str) -> TicketHandle | None: ...

    async def block(self, ticket: TicketHandle, blocked_by: TicketHandle) -> bool:
        """Make `ticket` blocked by `blocked_by`; False when the tracker cannot link them
        natively (the caller then writes a text link)."""
        ...

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None: ...

    async def read_status(self, handle: TicketHandle) -> TicketStatus: ...

    async def comment(self, handle: TicketHandle, text: str) -> None: ...

    async def start(self, handle: TicketHandle) -> None:
        """Move the ticket to a started state when it is not started yet; leave a started or
        finished one alone. A tracker with no such state does nothing."""
        ...

    async def close(self, handle: TicketHandle, text: str) -> None:
        """Comment `text`, then close the ticket as not planned."""
        ...

    async def complete(self, handle: TicketHandle, text: str) -> None:
        """Comment `text`, then move the ticket to the finished state (GitHub: closed as
        completed; Plane: the first state of the completed group)."""
        ...
