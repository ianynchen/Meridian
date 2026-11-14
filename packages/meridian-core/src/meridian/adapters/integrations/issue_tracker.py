"""The `IssueTracker` extension point, verbatim from ARCHITECTURE §5.5.

A work order becomes a ticket and the outcome comes back; Meridian never
supervises the execution itself (P-7, DEC-0002). The seam is declared before
any adapter exists so the first adapter is written against a fixed contract
rather than the contract being read off the first adapter.

Contract notes, per GUIDELINES §9 ("extension points additionally document
required invariants, ordering and idempotency expectations"):

* **Ordering.** `create` is called only after the caller has written the
  `ticket_link` row carrying `dedupe_key`, and the row is reconciled from the
  returned handle afterwards. That ordering is what makes a timeout unable to
  double-create (FR-4.1d) — it is the caller's obligation, not the adapter's.
* **Idempotency.** `dedupe_key` is supplied by the caller and is stable for a
  work order and tracker. An adapter that can ask the tracker to deduplicate
  should; one that cannot MUST still be safe to call twice with the same key,
  by finding the existing ticket and returning its handle rather than creating
  a second one.
* **Status is polled, never pushed.** `read_status` exists because MCP offers
  no subscriptions; adapters expose no callback surface.
* **Failure modes.** Every method may raise on transport or authorisation
  failure. An adapter raises rather than returning a sentinel: a work order
  silently not handed off is the FR-4.1 coverage gap this port exists to close.
"""

from typing import Protocol


class WorkOrderRef:
    """Identifies the work order being handed off.

    Opaque at this stage: its fields are specified with the work-order pipeline
    (FR-4.1) and the delta schema (OQ-3). Declared as a distinct type rather
    than as `str` so that an adapter cannot be written against an incidental
    representation.
    """


class TicketBody:
    """The rendered ticket content: title, description, and the AC and delta
    references the work order claims (FR-4.1a, FR-4.1c).

    Opaque at this stage; rendering is the caller's, so an adapter formats for
    its tracker but does not decide what the ticket says.
    """


class TicketHandle:
    """What the tracker gave back — external id and URL — as stored on
    `ticket_link` (ARCHITECTURE §4).

    Opaque at this stage.
    """


class BackLinks:
    """The Meridian-side references written onto the ticket so the two systems
    point at each other: the work order, its blueprint, its FRDs.

    Opaque at this stage.
    """


class TicketStatus:
    """The tracker's current status for a ticket, as polled by the per-adapter
    poller that drives `work_order_delta.outcome` (FR-4.3).

    Opaque at this stage.
    """


class IssueTracker(Protocol):
    """A tracker Meridian can push work orders into and read outcomes from."""

    async def create(
        self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str
    ) -> TicketHandle: ...

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None: ...

    async def read_status(self, handle: TicketHandle) -> TicketStatus: ...

    async def comment(self, handle: TicketHandle, text: str) -> None: ...
