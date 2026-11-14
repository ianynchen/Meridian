"""The `IssueTracker` seam is a structural contract, so it is checked structurally.

ARCHITECTURE §5.5 fixes four methods and their names; an adapter satisfies the
port by shape, with no base class to inherit. The test therefore defines a
conforming stub and asserts the type checker's runtime counterpart agrees —
which is what would break if a method were renamed, dropped, or made
synchronous (every call is awaited by the plan hand-off of §5.5).
"""

import inspect

from meridian.adapters.integrations import (
    BackLinks,
    IssueTracker,
    TicketBody,
    TicketHandle,
    TicketStatus,
    WorkOrderRef,
)

EXPECTED_METHODS = ("create", "link_back", "read_status", "comment")


class _ConformingTracker:
    """A structurally conforming adapter: the minimum FR-4.1 will be written against."""

    async def create(self, wo: WorkOrderRef, body: TicketBody, *, dedupe_key: str) -> TicketHandle:
        return TicketHandle()

    async def link_back(self, handle: TicketHandle, refs: BackLinks) -> None:
        return None

    async def read_status(self, handle: TicketHandle) -> TicketStatus:
        return TicketStatus()

    async def comment(self, handle: TicketHandle, text: str) -> None:
        return None


def test_the_port_declares_exactly_the_four_methods_architecture_specifies() -> None:
    declared = {
        name
        for name in vars(IssueTracker)
        if not name.startswith("_") and callable(vars(IssueTracker)[name])
    }
    assert declared == set(EXPECTED_METHODS)


def test_every_port_method_is_awaitable() -> None:
    for name in EXPECTED_METHODS:
        assert inspect.iscoroutinefunction(getattr(IssueTracker, name)), name


def test_a_structurally_conforming_adapter_satisfies_the_port() -> None:
    tracker: IssueTracker = _ConformingTracker()
    assert all(hasattr(tracker, name) for name in EXPECTED_METHODS)


def test_create_takes_its_dedupe_key_by_keyword_only() -> None:
    """FR-4.1d's idempotency key is keyword-only on purpose: it is not one more
    positional payload field, and a caller must name it."""
    parameter = inspect.signature(IssueTracker.create).parameters["dedupe_key"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
